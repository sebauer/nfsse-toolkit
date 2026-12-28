"""Car material maps for NFSSE Reloaded: which texel of a car texture is paint, glass, trim, chrome, rubber or light.

The game's car models are split only by texture; paint, windows, black trim and lamps are painted into the same
pictures. A material map gives every texel of every body texture a material class, so that the renderer can light
each one as what it shows (clear-coated paint, glass, matt plastic, chrome, rubber, lamps). Format:
docs/FORMATS.md "Car material maps". The maps hold class letters and UV rectangles/polygons only, no pixels of
the game, so they can live in a repository (NFSSE Reloaded: data/materials/<CAR>.json).

  python3 car_materials.py suggest <car model dir> <out.json>         first proposal by colour heuristics
                                                                     (an existing <out.json> keeps its 'paint' field)
  python3 car_materials.py preview <car model dir> <map.json> <out.png> [scale]
                                                                     the textures with the classes tinted in
  python3 car_materials.py check   <map.json> [<car model dir>]       validate (letters, sizes, regions)
  python3 car_materials.py fine    <car model dir> <map.json> <out.json> [scale]
                                                                     the finer class maps (default 4 x the textures)
  --no-low (any command): leave the low-poly model out, also when the export holds it

<car model dir> = the export of cfm.py (<dir>/<CAR>.json + the texture PNGs), e.g. nfsse-reloaded/gamedata/cars/model/F512TR.
The heuristic (classify()) is a proposal only: correct it by hand in the JSON (edit the grid letters, or better
add 'regions' rectangles/polygons in UV coordinates, which are applied on top of the grid).
"""
import base64, hashlib, io, json, os, sys
import numpy as np
from PIL import Image

FORMAT = 'nfsse-car-materials/1'
# class letter -> (name, preview colour); the order is the class id (NFSSE Reloaded car_mesh.gd MAT_CLASSES)
CLASSES = [('p', 'paint', (40, 110, 255)), ('g', 'glass', (0, 230, 230)), ('t', 'trim', (255, 140, 0)),
           ('c', 'chrome', (255, 255, 255)), ('r', 'rubber', (120, 60, 20)), ('l', 'light', (255, 0, 200))]
LETTERS = ''.join(c[0] for c in CLASSES)
NAME = {c[0]: c[1] for c in CLASSES}
LETTER = {c[1]: c[0] for c in CLASSES}
# textures that are one class as a whole (by shape name), and textures that are not body textures at all
WHOLE = {'bott': 't', 'BTM1': 't', 'shad': 't', 'circ': 'r', 'tire': 'r', 'tir2': 'r', 'TIRE': 'r'}
SKIP_PREFIX = ('tyr', 'rty', '!')
TRIM_V = 0.10           # darker than this (value): trim, whatever the hue
TRIM_GREY_V = 0.18      # grey (saturation < 0.35) and darker than this: trim, lighter: glass
ACHROMATIC_SHARE = 0.15 # fewer saturated texels than this share: a white, silver or black car


def load_model(d):
    """(car name, model json) of a cfm.py export directory."""
    car = os.path.basename(os.path.normpath(d))
    with open(os.path.join(d, car + '.json')) as f: return car, json.load(f)


def body_textures(js, low=True):
    """Key -> file entry of every texture a body submesh of the high or (with `low`) low model uses (no tyre pictures: the
    renderer draws the tyres itself), plus the shapeless '@' slots (flat colour, e.g. F512TR '@red', entry None).
    Key = the PNG's name without '.png' (the low model's textures are 'low_<name>': both models may have a
    'frnt'), the '@' slots by their name."""
    out = {}
    for k, m in js['models'].items():
        if k == 'low' and not low: continue
        files = m.get('texture_files', {})
        for s in m['submeshes']:
            t = s.get('texture')
            if t is None or s['part'].startswith('wheel_') or t.startswith(SKIP_PREFIX): continue
            if t.startswith('@'): out[t] = None
            elif t in files: out[os.path.splitext(files[t]['file'])[0]] = files[t]
    return out


def _base(key):
    return key[4:] if key.startswith('low_') else key


def hsv(rgb):
    """rgb float array (..., 3) in 0..1 -> hue in degrees, saturation, value."""
    mx = rgb.max(-1); mn = rgb.min(-1); c = mx - mn
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    with np.errstate(divide='ignore', invalid='ignore'):
        h = np.where(mx == r, ((g - b) / c) % 6, np.where(mx == g, (b - r) / c + 2, (r - g) / c + 4)) * 60.0
        s = np.where(mx > 0, c / mx, 0.0)
    return np.nan_to_num(h), s, mx


def hue_dist(a, b):
    d = np.abs(a - b) % 360.0
    return np.minimum(d, 360.0 - d)


def paint_colour(images):
    """(hue, value) of the car's paint. Hue: the peak of the hue histogram of the saturated texels of all body
    textures; None for an achromatic car (white, silver, black: fewer than ACHROMATIC_SHARE of the lit texels
    saturated). Value: for an achromatic car the 70th percentile of the value of its grey texels that are not near black."""
    hist = np.zeros(36); sat = 0; lit = 0; greys = []
    for rgba in images:
        h, s, v = hsv(rgba[..., :3])
        op = (rgba[..., 3] > 0.5) & (v > TRIM_V)
        m = op & (s > 0.35) & (v > 0.15)
        sat += m.sum(); lit += op.sum()
        greys.append(v[op & (s < 0.35)])
        hist += np.bincount((h[m] // 10).astype(int) % 36, minlength=36)[:36]
    if sat < ACHROMATIC_SHARE * max(lit, 1):
        g = np.concatenate(greys)
        return None, float(np.percentile(g, 70)) if g.size else 0.5
    k = int(np.argmax(np.convolve(np.r_[hist[-1:], hist, hist[:1]], [1, 2, 1], 'valid')))
    return k * 10.0 + 5.0, None


def classify(rgba, tail, hue_p, paint_v=None):
    """Class letter per texel (array of 1-char strings) by colour: tail-light mask -> light; near black -> trim;
    saturated red/orange/yellow away from the paint hue -> light; bright and grey -> chrome; saturated near the
    paint hue -> paint; grey -> trim when dark, glass when mid; the rest paint. An achromatic car (hue_p None,
    paint value paint_v): grey around paint_v is paint, darker grey glass (light cars only) or trim, grey well
    above it chrome; glass of a dark car cannot be told from its paint (correct by hand). Then a 3x3 majority
    filter drops single stray texels."""
    h, s, v = hsv(rgba[..., :3])
    out = np.full(v.shape, 'p')
    grey = s < 0.35
    if hue_p is None:
        lo = max(TRIM_GREY_V, paint_v * 0.6)
        if paint_v > 0.5: out[grey & (v < paint_v * 0.6)] = "g"
        out[(v < TRIM_V) | (grey & (v < (TRIM_GREY_V if paint_v > 0.5 else lo)))] = 't'
        out[grey & (v > max(0.9, paint_v + 0.15)) & (s < 0.2)] = 'c'
        warm = ((h < 60.0) | (h > 340.0)) & (s > 0.5) & (v > 0.35)
        out[warm] = 'l'
    else:
        paint = (s > 0.3) & (hue_dist(h, hue_p) < 35.0)
        out[grey] = 'g'
        out[(v < TRIM_V) | (grey & (v < TRIM_GREY_V))] = 't'
        out[grey & (v > 0.72) & (s < 0.2)] = 'c'
        warm = ((h < 60.0) | (h > 340.0)) & (s > 0.5) & (v > 0.35) & (hue_dist(h, hue_p) > 25.0)
        out[warm] = 'l'
        out[paint & (v >= 0.06)] = 'p'
    out = _majority(out)
    if tail is not None: out[tail] = 'l'
    out[rgba[..., 3] <= 0.5] = 'p'
    return out


def _majority(a):
    """3x3 majority filter on a letter array: a texel takes the most frequent class of its neighbourhood if
    that class covers at least 6 of the 9 texels."""
    H, W = a.shape
    ids = np.vectorize(LETTERS.index)(a)
    pad = np.pad(ids, 1, mode='edge')
    cnt = np.zeros((len(LETTERS), H, W), int)
    for dy in range(3):
        for dx in range(3):
            win = pad[dy:dy + H, dx:dx + W]
            for k in range(len(LETTERS)): cnt[k] += win == k
    best = cnt.argmax(0)
    keep = cnt.max(0) < 6
    res = np.where(keep, ids, best)
    return np.array(list(LETTERS))[res]


def suggest(d, low=True):
    """The heuristic map of the car exported to `d`."""
    car, js = load_model(d)
    tex = body_textures(js, low)
    imgs = {}
    for n, f in tex.items():
        if f is None: continue
        imgs[n] = np.asarray(Image.open(os.path.join(d, f['file'])).convert('RGBA'), dtype=np.float32) / 255.0
    hue_p, paint_v = paint_colour([imgs[n] for n in imgs if _base(n) not in WHOLE])
    out = {'format': FORMAT, 'car': car, 'source': 'heuristic (car_materials.py suggest), not corrected by hand',
           'paint_hue_deg': hue_p, 'textures': {}}
    if hue_p is None: out['paint_grey_value'] = round(paint_v, 3)
    for n in sorted(tex):
        f = tex[n]
        if f is None:
            out['textures'][n] = {'default': 'light' if n in ('@red',) else 'paint'}
            continue
        if _base(n) in WHOLE:
            out['textures'][n] = {'size': f['size'], 'default': NAME[WHOLE[_base(n)]]}
            continue
        tail = None
        if f.get('tail_mask'):
            tail = np.asarray(Image.open(os.path.join(d, f['tail_mask'])).convert('L')) > 127
        g = classify(imgs[n], tail, hue_p, paint_v)
        out['textures'][n] = {'size': f['size'], 'default': 'paint', 'grid': [''.join(r) for r in g], 'regions': []}
    return out


def keep_paint(m, path):
    """Map `m` with the top-level field 'paint' (set by hand, e.g. "solid") of the map already at `path`, right after
    'car'; `m` unchanged when there is no such file or field."""
    if not os.path.exists(path): return m
    with open(path, encoding='utf-8') as f: old = json.load(f)
    if 'paint' not in old: return m
    out = {}
    for k, v in m.items():
        out[k] = v
        if k == 'car': out['paint'] = old['paint']
    return out


def rasterize(entry, size=None):
    """Class letters (H x W array) of one texture entry: default, then the grid (scaled nearest to `size`),
    then the regions in order. Regions: {'class': name, 'rect': [u0, v0, u1, v1]} or {'class': name,
    'poly': [[u, v], ...]} in UV coordinates (0..1, v down as in the picture), or with 'px': true in texels of
    the entry's 'size' (x right, y down; easier to read off a zoomed picture); a texel belongs to a region if
    its centre lies inside. 'note' is free text."""
    w, h = size or entry.get('size') or [1, 1]
    a = np.full((h, w), LETTER[entry.get('default', 'paint')])
    grid = entry.get('grid')
    if grid:
        g = np.array([list(r) for r in grid])
        ys = (np.arange(h) * g.shape[0] // h); xs = (np.arange(w) * g.shape[1] // w)
        a = g[ys][:, xs]
    u = (np.arange(w) + 0.5) / w; v = (np.arange(h) + 0.5) / h
    U, V = np.meshgrid(u, v)
    sw, sh = entry.get('size') or [w, h]
    for r in entry.get('regions', []):
        c = LETTER[r['class']]
        k = (1.0 / sw, 1.0 / sh) if r.get('px') else (1.0, 1.0)     # texel coordinates of 'size' -> UV
        if 'rect' in r:
            u0, v0, u1, v1 = r['rect'][0] * k[0], r['rect'][1] * k[1], r['rect'][2] * k[0], r['rect'][3] * k[1]
            m = (U >= min(u0, u1)) & (U <= max(u0, u1)) & (V >= min(v0, v1)) & (V <= max(v0, v1))
        else:
            m = _in_poly(U, V, [[p[0] * k[0], p[1] * k[1]] for p in r['poly']])
        a[m] = c
    return a


def _in_poly(U, V, poly):
    inside = np.zeros(U.shape, bool)
    n = len(poly)
    for i in range(n):
        (x0, y0), (x1, y1) = poly[i], poly[(i + 1) % n]
        cross = ((y0 > V) != (y1 > V)) & (U < (x1 - x0) * (V - y0) / ((y1 - y0) or 1e-12) + x0)
        inside ^= cross
    return inside


# Finer class maps (refine): smoothing of the upsampled class masks (gaussian sigma in texels), the pull of the
# texture's colour towards the class whose local mean colour it matches (weight; colour distance scale in 0 ... 1 RGB;
# the local means over a gaussian of MEAN_SIGMA texels)
FINE_SCALE = 4
FINE_FORMAT = 'nfsse-car-materials-fine/1'
SMOOTH_SIGMA = 0.35
COLOUR_PULL = 0.5
COLOUR_SCALE = 0.15
MEAN_SIGMA = 1.5


def ids_of(letters):
    """Class ids (uint8, the order of CLASSES) of a letter array."""
    lut = np.zeros(128, np.uint8)
    for i, c in enumerate(LETTERS): lut[ord(c)] = i
    return lut[np.vectorize(ord)(letters)]


def _blur(a, sigma):
    """Separable gaussian blur of a 2D (or H x W x C) array, edges clamped."""
    if sigma <= 0: return a
    r = max(1, int(np.ceil(3 * sigma)))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2); k /= k.sum()
    for ax in (0, 1):
        pad = [(0, 0)] * a.ndim; pad[ax] = (r, r)
        p = np.pad(a, pad, mode='edge')
        out = np.zeros_like(a, dtype=np.float32)
        for i, kv in enumerate(k):
            sl = [slice(None)] * a.ndim; sl[ax] = slice(i, i + a.shape[ax])
            out += kv * p[tuple(sl)]
        a = out
    return a


def _up(a, scale):
    """Bilinear upsampling by `scale` (2D or H x W x C), sample centres as a GPU samples (texel centres at +0.5),
    edges clamped: what a bilinear texture lookup shows at the finer texels' centres."""
    h, w = a.shape[:2]
    y = (np.arange(h * scale) + 0.5) / scale - 0.5; x = (np.arange(w * scale) + 0.5) / scale - 0.5
    y0 = np.clip(np.floor(y).astype(int), 0, h - 1); x0 = np.clip(np.floor(x).astype(int), 0, w - 1)
    y1 = np.clip(y0 + 1, 0, h - 1); x1 = np.clip(x0 + 1, 0, w - 1)
    fy = np.clip(y - np.floor(y), 0, 1); fx = np.clip(x - np.floor(x), 0, 1)
    if a.ndim == 3: fy = fy[:, None, None]; fx = fx[None, :, None]
    else: fy = fy[:, None]; fx = fx[None, :]
    top = a[y0][:, x0] * (1 - fx) + a[y0][:, x1] * fx
    bot = a[y1][:, x0] * (1 - fx) + a[y1][:, x1] * fx
    return (top * (1 - fy) + bot * fy).astype(np.float32)


def refine(entry, size, rgb=None, scale=FINE_SCALE):
    """The class ids (uint8, H*scale x W*scale) of one texture entry at `scale` times the texture's size, with smooth
    borders instead of texel steps: default + grid as one mask per class, upsampled bilinearly and smoothed
    (SMOOTH_SIGMA), with the texture's colour `rgb` (H x W x 3, 0 ... 1, optional) as a guide: each class's score
    gets COLOUR_PULL × the closeness of the bilinear texture colour to the class's local mean colour, so a border
    follows the visible colour edge where the classes differ in colour; then the class with the highest score. The
    regions (UV vectors) are rasterised at the finer resolution on top, in order (exact edges). Last, every texel of
    the normal raster (rasterize) keeps its class: where its class is missing from its scale x scale block, the
    block's middle takes it (thin lines and single texels survive)."""
    w, h = size
    full = ids_of(rasterize(entry, size))
    base = ids_of(rasterize({k: v for k, v in entry.items() if k != 'regions'}, size))
    present = sorted(set(np.unique(base).tolist()))
    H, W = h * scale, w * scale
    if len(present) == 1:
        out = np.full((H, W), present[0], np.uint8)
    else:
        score = np.zeros((len(present), H, W), np.float32)
        tex = _up(rgb.astype(np.float32), scale) if rgb is not None else None
        for i, c in enumerate(present):
            m = (base == c).astype(np.float32)
            score[i] = _blur(_up(m, scale), SMOOTH_SIGMA * scale)
            if tex is not None:
                wm = _blur(m, MEAN_SIGMA)
                mean = _blur(rgb * m[:, :, None], MEAN_SIGMA) / np.maximum(wm, 1e-4)[:, :, None]
                near = _up(wm, scale) > 0.02
                d = np.sqrt(((tex - _up(mean, scale)) ** 2).sum(-1))
                score[i] += COLOUR_PULL * near * np.exp(-0.5 * (d / COLOUR_SCALE) ** 2)
        out = np.array(present, np.uint8)[score.argmax(0)]
    u = (np.arange(W) + 0.5) / W; v = (np.arange(H) + 0.5) / H
    U, V = np.meshgrid(u, v)
    sw, sh = entry.get('size') or [w, h]
    for r in entry.get('regions', []):
        c = LETTERS.index(LETTER[r['class']])
        k = (1.0 / sw, 1.0 / sh) if r.get('px') else (1.0, 1.0)
        if 'rect' in r:
            u0, v0, u1, v1 = r['rect'][0] * k[0], r['rect'][1] * k[1], r['rect'][2] * k[0], r['rect'][3] * k[1]
            msk = (U >= min(u0, u1)) & (U <= max(u0, u1)) & (V >= min(v0, v1)) & (V <= max(v0, v1))
        else:
            msk = _in_poly(U, V, [[p[0] * k[0], p[1] * k[1]] for p in r['poly']])
        out[msk] = c
    blocks = out.reshape(h, scale, w, scale).transpose(0, 2, 1, 3).reshape(h, w, scale * scale)
    miss = ~(blocks == full[:, :, None]).any(-1)
    a, b = scale // 2 - (1 if scale > 1 else 0), scale // 2 + 1
    for y, x in zip(*np.nonzero(miss)):
        out[y * scale + a:y * scale + b, x * scale + a:x * scale + b] = full[y, x]
    return out


def raster_md5(entry, size):
    """MD5 (hex) of the normal raster's class ids (rasterize, uint8, row major): what a fine map was made from."""
    return hashlib.md5(ids_of(rasterize(entry, size)).tobytes()).hexdigest()


def fine(d, m, scale=FINE_SCALE, low=True):
    """The fine class maps of map `m` for the car exported to `d`: every texture entry of more than one class."""
    car, js = load_model(d)
    tex = body_textures(js, low)
    out = {'format': FINE_FORMAT, 'car': car, 'scale': scale, 'textures': {}}
    for n in sorted(m['textures']):
        e = m['textures'][n]; f = tex.get(n)
        if f is None: continue
        size = list(f['size'])
        if len(set(np.unique(ids_of(rasterize(e, size))).tolist())) < 2: continue
        rgb = np.asarray(Image.open(os.path.join(d, f['file'])).convert('RGB'), dtype=np.float32) / 255.0
        ids = refine(e, size, rgb, scale)
        buf = io.BytesIO(); Image.fromarray(ids, 'L').save(buf, 'PNG', optimize=True)
        out['textures'][n] = {'size': [size[0] * scale, size[1] * scale], 'src': raster_md5(e, size),
                              'png': base64.b64encode(buf.getvalue()).decode('ascii')}
    return out


def check(m, d=None, low=True):
    """A list of problems of map `m` (empty = valid); with `d` also against the car's textures."""
    err = []
    if m.get('format') != FORMAT: err.append('format is not %s' % FORMAT)
    if m.get('paint', 'solid') != 'solid': err.append('paint: unknown value %r (drawn as metallic)' % (m['paint'],))
    tx = m.get('textures')
    if not isinstance(tx, dict) or not tx: return err + ['no textures']
    for n, e in tx.items():
        if e.get('default', 'paint') not in LETTER: err.append('%s: unknown default class %r' % (n, e.get('default')))
        g = e.get('grid')
        if g:
            if len({len(r) for r in g}) != 1: err.append('%s: grid rows differ in length' % n)
            bad = set(''.join(g)) - set(LETTERS)
            if bad: err.append('%s: unknown grid letters %s' % (n, ''.join(sorted(bad))))
            if e.get('size') and [len(g[0]), len(g)] != list(e['size']):
                err.append('%s: grid %dx%d differs from size %s (scaled nearest)' % (n, len(g[0]), len(g), e['size']))
        for r in e.get('regions', []):
            if r.get('class') not in LETTER: err.append('%s: region with unknown class %r' % (n, r.get('class')))
            if ('rect' in r) == ('poly' in r): err.append('%s: a region needs rect or poly' % n)
            elif 'rect' in r and len(r['rect']) != 4: err.append('%s: rect needs 4 numbers' % n)
            elif 'poly' in r and len(r['poly']) < 3: err.append('%s: poly needs 3 points or more' % n)
    for name, p in m.get('classes', {}).items():
        if name not in LETTER: err.append('classes: unknown class %r' % name)
    if d:
        _, js = load_model(d)
        tex = body_textures(js, low)
        for n in tex:
            if n not in tx: err.append('%s: texture of the model without an entry (drawn as paint)' % n)
        for n in tx:
            if n not in tex: err.append('%s: entry for a texture the model does not use' % n)
            elif tex[n] and tx[n].get('size') and list(tx[n]['size']) != list(tex[n]['size']):
                err.append('%s: size %s, the texture is %s' % (n, tx[n]['size'], tex[n]['size']))
    return err


def preview(d, m, scale=4, low=True):
    """A sheet of the car's body textures, each texel tinted with its class colour (half and half), class
    legend on top."""
    from PIL import ImageDraw
    _, js = load_model(d)
    tex = body_textures(js, low)
    col = {c[0]: c[2] for c in CLASSES}
    tiles = []
    for n in sorted(tex):
        f = tex[n]
        if f is None or n not in m['textures']: continue
        im = np.asarray(Image.open(os.path.join(d, f['file'])).convert('RGB'), dtype=np.float32)
        a = rasterize(m['textures'][n], [im.shape[1], im.shape[0]])
        tint = np.array([[col[c] for c in row] for row in a], dtype=np.float32)
        mix = (im * 0.45 + tint * 0.55).astype(np.uint8)
        pic = Image.fromarray(mix).resize((im.shape[1] * scale, im.shape[0] * scale), Image.NEAREST)
        tiles.append((n, pic))
    W = max([t.width for _, t in tiles] + [600]); H = 24 + sum(t.height + 18 for _, t in tiles)
    out = Image.new('RGB', (W, H), (40, 40, 40)); dr = ImageDraw.Draw(out)
    x = 4
    for c in CLASSES:
        dr.rectangle([x, 4, x + 14, 18], fill=c[2]); dr.text((x + 18, 5), c[1], fill=(230, 230, 230)); x += 90
    y = 24
    for n, t in tiles:
        dr.text((4, y + 3), n, fill=(230, 230, 230)); y += 18; out.paste(t, (0, y)); y += t.height
    return out


def main(a):
    low = '--no-low' not in a
    a = [x for x in a if x != '--no-low']
    if len(a) >= 3 and a[0] == 'suggest':
        m = keep_paint(suggest(a[1], low), a[2])
        _write(m, a[2])
        for n, e in m['textures'].items():
            if e.get('grid'):
                s = ''.join(e['grid'])
                print('%-6s ' % n + '  '.join('%s %4.1f%%' % (NAME[c], 100.0 * s.count(c) / len(s)) for c in LETTERS if s.count(c)))
    elif len(a) >= 4 and a[0] == 'preview':
        with open(a[2]) as f: m = json.load(f)
        preview(a[1], m, int(a[4]) if len(a) > 4 else 4, low).save(a[3])
    elif len(a) >= 4 and a[0] == 'fine':
        with open(a[2]) as f: m = json.load(f)
        fm = fine(a[1], m, int(a[4]) if len(a) > 4 else FINE_SCALE, low)
        _write(fm, a[3])
        print('%s: %d textures at %d x' % (fm['car'], len(fm['textures']), fm['scale']))
    elif len(a) >= 2 and a[0] == 'check':
        with open(a[1]) as f: m = json.load(f)
        err = check(m, a[2] if len(a) > 2 else None, low)
        for e in err: print(e)
        print('OK' if not err else '%d problem(s)' % len(err))
        return 1 if err else 0
    else:
        print(__doc__); return 2
    return 0


def _write(m, path):
    """JSON with one grid row per line (indent=1 puts every list item on its own line: diffable, editable)."""
    def val(v, ind):
        if isinstance(v, dict) and v:
            items = ['%s"%s": %s' % (' ' * (ind + 1), k, val(x, ind + 1)) for k, x in v.items()]
            return '{\n' + ',\n'.join(items) + '\n' + ' ' * ind + '}'
        if isinstance(v, list) and v and all(isinstance(x, (str, dict)) for x in v):
            items = [' ' * (ind + 1) + json.dumps(x) for x in v]      # grid rows, regions: one per line
            return '[\n' + ',\n'.join(items) + '\n' + ' ' * ind + ']'
        return json.dumps(v)
    with open(path, 'w', newline='\n') as f: f.write(val(m, 0) + '\n')


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
