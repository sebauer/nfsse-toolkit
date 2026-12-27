"""Painted shadows (docs/FORMATS.md "Painted shadows"), used by track_glb.py (command `shadows`).

The game draws unlit, so the tracks paint a roof's shadow into the textures under it: the road (and walls) under a
bridge, an arch or in a tunnel use their own texture ids whose pictures are darker copies of the open road's. With
real sun shadow and light (NFSSE Reloaded) the painted copy shows as a second dark band beside the real shadow.
shadows() finds them per FAM; the reviewed list is fam.SHADOWS_PATH (painted_shadows.json), which export and the
variant texture export (fam.unpaint) follow. Rule, from the data of all 16 tracks x 001 / T01 / R01:
  - the dark texture lies mainly on covered nodes: at least SHADOW_COVERED of the nodes of the chunks using it have
    a tunnel mode (4, 7, 9, 12, 13; bridges, arches, galleries and tunnels all carry one), its twin at most
    SHADOW_OPEN (open road). Open-road textures are never replaced; darker copies on open road (shaded slopes of
    AL2, AL3, CL3, CY2, CY3) are left alone by this.
  - same size and opaque mask, RGB correlation r >= SHADOW_R, brightness k = least-squares factor dark ~ k x bright
    below SHADOW_K. Data (001): the clear copies r 0.93 ... 0.99 (CY1, CY2, TR1, TR5); strongly darkened long-tunnel
    copies lose correlation to the palette steps (AL1 0.904 / 0.941, AL3 0.928, CL2 0.879, k 0.27 ... 0.66); the
    best non-copies (other pictures: light shafts, repaints) reach 0.856 (CY2 3/A000), 0.830 (TR1 13A0, other size),
    0.825 (TR5 09C0), 0.80 (AL3 6/B000).
  - several twins: the highest r, then the most used.
  - long tunnels keep their painting ("keep" in the list, by hand, 2026-12-07): AL1, AL3 and CL2 paint walls and
    ceiling dark too, so the bright road under them looked wrong (AL3 seg 612); the rule cannot tell them from
    bridges (runs of 12 tunnel nodes on AL1 and on CY2), so it stays a reviewed list entry.

Painted sides (same section of FORMATS.md): the game also paints sun and shade into the walls and verges of the open
road (CY1 ... CY3, AL1 ... AL3, CL2, CL3, TR6; CL2 and CL3 keep it). Which of those get their bright twin is chosen by hand in fam.SIDES_PATH
(painted_sides.json), apart from the rule and the list above; sides_report() (command `sides`) checks that list and
prints further candidates. The candidate search does not find tree walls (cut-out, their bright picture shifted in u:
listed with "shift_u", shifted_fit) nor copies with only a small dark part (k near 1: AL3 4/A000, 4/C000) or with a
large shade band and few identical pixels (AL1 11/B000).

Needs numpy and Pillow (fam.textures).
"""
import json, os

import fam
import tri
from track_glb import chunks, texture_name

SHADOW_R = 0.87
SHADOW_K = 0.9
SHADOW_COVERED = 0.4
SHADOW_OPEN = 0.3
SHADOW_MODES = (4, 7, 9, 12, 13)
SHADOW_FAMS = (('ETRACKFM', '001'), ('NTRACKFM', 'T01'), ('NTRACKFM', 'R01'))
SHADOW_TRACKS = ('AL1', 'AL2', 'AL3', 'CL1', 'CL2', 'CL3', 'CY1', 'CY2', 'CY3', 'TR1', 'TR2', 'TR3', 'TR4', 'TR5',
                 'TR6', 'TR7')
SIDE_R = 0.78           # sides_report: darker copy (the weakest one of CY1 ... CY3: CY2 15/B000, 0.789)
SIDE_BAND = 0.4         # or a shade band: at least this share of the pixels identical (CY1 7/B000 0.52)
SIDE_MASK = 0.95        # shifted_fit: at least this share of the pixels opaque in both or in neither (tree walls 0.99)


def texture_id(material, closed):
    """terrain texture id of a material name (inverse of texture_name)"""
    nm = material.split('/')[-1]
    if closed: return int(nm[:2]) * 3 + 'ABC'.index(nm[2])
    return int(material.split('/')[1]) * 3 + 'ABC'.index(nm[0])


def shadow_fit(dark, bright):
    """(k, r) of two RGBA arrays (numpy): dark ~ k x bright over the pixels opaque in both, r = correlation of the
    RGB values; None if the sizes or the opaque masks differ (less than 90 % opaque in both)"""
    import numpy as np
    if dark.shape != bright.shape: return None
    op = (dark[..., 3] > 0) & (bright[..., 3] > 0)
    if op.mean() < 0.9: return None
    return _fit(dark, bright, op)


def _fit(dark, bright, op):
    """(k, r) over the pixels op (shadow_fit); None for a picture of one value"""
    import numpy as np
    y, x = dark[..., :3][op].astype(float).ravel(), bright[..., :3][op].astype(float).ravel()
    if x.std() == 0 or y.std() == 0: return None
    return float((x * y).sum() / (x * x).sum()), float(np.corrcoef(x, y)[0, 1])


def shifted_fit(dark, bright, shift):
    """(k, r) as shadow_fit for a list entry with "shift_u" (tree walls: cut-out pictures, too transparent for
    shadow_fit, the bright one drawn `shift` pixels further left): bright moved right by shift (wrapping round), over
    the pixels opaque in both; None if the sizes or, once shifted, the outlines differ (SIDE_MASK). Only for the
    check: fam.unpaint does not shift."""
    import numpy as np
    if dark.shape != bright.shape: return None
    b = np.roll(bright, shift, 1)
    if ((dark[..., 3] > 0) == (b[..., 3] > 0)).mean() < SIDE_MASK: return None
    return _fit(dark, b, (dark[..., 3] > 0) & (b[..., 3] > 0))


def shadows(tri_path, fam_path):
    """painted shadow pairs of a FAM on its track (rule above) -> [{dark, bright, ids, k, r, covered, strips, chunks}]"""
    d = open(tri_path, 'rb').read()
    t = tri.parse(d)
    modes = [n['mode'] for n in t['nodes']]
    n = len(modes)
    use = {}
    for c, rec in enumerate(chunks(d)):
        for tid in rec['textures']: use.setdefault(texture_name(tid, t['closed']), []).append(c)
    cov = {m: sum(sum(modes[(4 * c + j) % n] in SHADOW_MODES for j in range(4)) / 4 for c in cs) / len(cs)
           for m, cs in use.items()}
    tx = {k: a for k, (a, _s) in fam.textures(open(fam_path, 'rb').read()).items() if k in use}
    out = []
    for dk in sorted(tx):
        if cov[dk] < SHADOW_COVERED: continue
        best = None
        for bk in sorted(tx):
            if bk == dk or cov[bk] > SHADOW_OPEN: continue
            f = shadow_fit(tx[dk], tx[bk])
            if f is None or f[0] >= SHADOW_K or f[1] < SHADOW_R: continue
            key = (round(f[1], 4), len(use[bk]))
            if best is None or key > best[0]: best = (key, bk, f)
        if best:
            _key, bk, (k, r) = best
            out.append({'dark': dk, 'bright': bk, 'ids': [texture_id(dk, t['closed']), texture_id(bk, t['closed'])],
                        'k': round(k, 3), 'r': round(r, 4), 'covered': round(cov[dk], 2), 'strips': len(use[dk]),
                        'chunks': sorted(set(use[dk]))})
    return out


def _inherited(pairs, fam_path, have, std):
    """the 001 pairs for a variant FAM whose own copies the rule misses: the variants repaint the open road (T: evening
    colours, R: without lines) and the dark copy separately, so their dark one is often no longer a pixel copy of
    their bright one (r 0.02 ... 0.84). Kept when both pictures exist and the dark one is darker (k < SHADOW_K):
    under the roof the variant's own open road then shows, as in 001. Marked 'inherited'."""
    tx = {k: a for k, (a, _s) in fam.textures(open(fam_path, 'rb').read()).items()}
    out = []
    for e in pairs:
        if e['dark'] in have or e['dark'] not in tx or e['bright'] not in tx: continue
        a, b = tx[e['dark']], tx[e['bright']]
        k = float(a[..., :3][a[..., 3] > 0].mean() / max(b[..., :3][b[..., 3] > 0].mean(), 1))
        if k >= SHADOW_K: continue
        f = shadow_fit(a, b)
        x = dict(e, k=round(f[0] if f else k, 3), r=round(f[1], 4) if f else None, inherited=std)
        x.pop('manual', None)           # the reason stays with the 001 entry
        out.append(x)
    return out


def shadows_list(simdata, out_path=None):
    """shadows() of every track (SHADOW_TRACKS) and FAM (SHADOW_FAMS; 001 from ETRACKFM, else GTRACKFM) under
    `simdata` -> the list (dict); written to out_path keeping its hand-made entries ('manual': reason)"""
    js = {'about': 'painted shadows: per FAM file, terrain textures that are darker copies of an open-road texture, '
                   'used under roofs (bridges, arches, tunnels); export and the variant textures give the dark one '
                   'the bright twin\'s picture. Made by track_glb.py shadows (rule: SHADOW_* in painted_shadows.py, docs/FORMATS.md '
                   '"Painted shadows"); reviewed by hand: entries with "keep" (reason) keep their painted copy (export '
                   'ignores them), entries with "manual" were added by hand; both survive a rerun; "inherited" = a variant entry taken from the 001 pair '
                   '(the variant repainted both pictures, its own copy is not detected). ids = TRI terrain texture ids [dark, bright], '
                   'k = brightness factor dark ~ k x bright, r = RGB correlation, covered = share of tunnel-mode '
                   'nodes in the chunks using the dark one, strips / chunks = its terrain strips.',
          'thresholds': {'r_min': SHADOW_R, 'k_max': SHADOW_K, 'covered_min': SHADOW_COVERED,
                         'twin_covered_max': SHADOW_OPEN, 'modes': list(SHADOW_MODES)},
          'fams': {}}
    old = json.load(open(out_path)) if out_path and os.path.exists(out_path) else {}
    for tr in SHADOW_TRACKS:
        tri_p = os.path.join(simdata, 'MISC', tr + '.TRI')
        for folder, v in SHADOW_FAMS:
            name = '%s_%s.FAM' % (tr, v)
            fp = os.path.join(simdata, folder, name)
            if v == '001' and not os.path.exists(fp): fp = os.path.join(simdata, 'GTRACKFM', name)
            if not os.path.exists(fp): continue
            es = shadows(tri_p, fp)
            have = {e['dark'] for e in es}
            if v != '001':
                es += _inherited(js['fams'].get('%s_001.FAM' % tr, []), fp, have, '%s_001.FAM' % tr)
                have = {e['dark'] for e in es}
            es += [e for e in old.get('fams', {}).get(name, []) if e.get('manual') and e['dark'] not in have]
            keep = {e['dark']: e['keep'] for e in old.get('fams', {}).get(name, []) if e.get('keep')}
            es = [dict(e, keep=keep[e['dark']]) if e['dark'] in keep else e for e in es]
            if es: js['fams'][name] = sorted(es, key=lambda e: e['dark'])
    if out_path:
        with open(out_path, 'w') as f: f.write(_shadows_json(js))
    return js


def _shadows_json(js):
    """the list as JSON with one line per pair (reviewable diffs)"""
    lines = ['{', ' "about": %s,' % json.dumps(js['about']), ' "thresholds": %s,' % json.dumps(js['thresholds']),
             ' "fams": {']
    fams = list(js['fams'].items())
    for i, (name, es) in enumerate(fams):
        lines.append('  %s: [' % json.dumps(name))
        lines += ['   %s%s' % (json.dumps(e), ',' if j + 1 < len(es) else '') for j, e in enumerate(es)]
        lines.append('  ]%s' % (',' if i + 1 < len(fams) else ''))
    return '\n'.join(lines + [' }', '}', ''])


def _mean(a):
    return float(a[..., :3][a[..., 3] > 0].mean())


def side_fit(dark, bright):
    """(k, r, flip, same) of the best of bright as it is, 'flip u' and 'flip v' (shadow_fit), same = share of identical
    pixels unflipped; None if the sizes or masks differ"""
    fits = [(f, nm) for f, nm in ((shadow_fit(dark, bright), ''), (shadow_fit(dark, bright[:, ::-1]), 'flip u'),
                                  (shadow_fit(dark, bright[::-1]), 'flip v')) if f]
    if not fits: return None
    (k, r), flip = max(fits, key=lambda x: x[0][1])
    return k, r, flip, float((dark[..., :3] == bright[..., :3]).all(2).mean())


def sides_report(simdata):
    """read only: per track painted_sides.json against every FAM it applies to (error: a picture missing, or the dark
    one not darker; an entry with "shift_u" by shifted_fit) and, from 001, the open candidates: a darker copy
    (r >= SIDE_R, k < SHADOW_K) or a picture with a shade band (SIDE_BAND) of an open-road texture, its dark one in
    neither list; only the best twin each. -> the lines, whether there was no error"""
    out, ok = [], True
    for tr in SHADOW_TRACKS:
        fams = [(v, p) for v, p in ((v, os.path.join(simdata, folder, '%s_%s.FAM' % (tr, v))) for folder, v in
                                    SHADOW_FAMS + (('GTRACKFM', '001'),)) if os.path.exists(p)]
        if not any(v == '001' for v, _p in fams): continue
        fams = list({v: (v, p) for v, p in reversed(fams)}.values())        # 001: ETRACKFM before GTRACKFM
        tx = {v: {k: a for k, (a, _s) in fam.textures(open(p, 'rb').read()).items()} for v, p in fams}
        es = fam.side_entries('%s_001.FAM' % tr)
        for e in es:
            vals = []
            for v in sorted(tx):
                if not fam.side_entries('%s_%s.FAM' % (tr, v)): continue
                a, b = tx[v].get(e['dark']), tx[v].get(e['bright'])
                f = None
                if a is not None and b is not None:
                    s = e.get('shift_u')
                    f = shifted_fit(a, b, s) if s else side_fit(a, b)
                    if f and s: f = f + ('shift u %d' % s,)
                if f is None or _mean(a) >= _mean(b): ok = False
                vals.append('%s %s' % (v, 'k %.3f r %.4f%s' % (f[0], f[1], ' ' + f[2] if f[2] else '') if f else 'MISSING'))
            out.append('%s %-8s %-18s <- %-18s %s' % (tr, 'rejected' if e.get('rejected') else 'listed', e['dark'],
                                                      e['bright'], ' | '.join(vals)))
        d = open(os.path.join(simdata, 'MISC', tr + '.TRI'), 'rb').read()
        t = tri.parse(d)
        modes = [n['mode'] for n in t['nodes']]
        use = {}
        for c, rec in enumerate(chunks(d)):
            for tid in rec['textures']: use.setdefault(texture_name(tid, t['closed']), []).append(c)
        cov = {m: sum(modes[(4 * c + j) % len(modes)] in SHADOW_MODES for c in cs for j in range(4)) / (4 * len(cs))
               for m, cs in use.items()}
        done = {e['dark'] for e in es} | {e['dark'] for e in json.load(open(fam.SHADOWS_PATH))['fams'].get(
            '%s_001.FAM' % tr, [])}
        x = tx['001']
        for dk in sorted(k for k in use if k in x and k not in done):
            best = None
            for bk in sorted(k for k in use if k in x and k != dk and cov[k] <= SHADOW_OPEN):
                f = side_fit(x[dk], x[bk])
                if f is None or f[0] >= SHADOW_K or _mean(x[dk]) >= _mean(x[bk]): continue
                if (f[1] >= SIDE_R or f[3] >= SIDE_BAND) and (best is None or f[1] > best[0][1]): best = (f, bk)
            if best:
                (k, r, flip, same), bk = best
                out.append('%s %-8s %-18s <- %-18s k %.3f r %.4f %s identical %.2f, covered %.2f, %d strips' % (
                    tr, 'new', dk, bk, k, r, flip, same, cov[dk], len(use[dk])))
    return out, ok
