"""Terrain of far-away road parts that overlaps (both legs of a hairpin), for NFSSE Reloaded's per-leg display.

The game draws only a window of blocks from the viewer's block forward (docs/EXE.md "Track rendering internals"), so
it never shows two terrain strips of far-apart road parts at once. Reloaded draws everything; where such strips
overlap in plan view (CL3's lighthouse hairpin, AL2 1652-1680 / 1740-1772) they cut through each other or float over
the other leg's ground. overlaps() splits every terrain triangle of such a pair along the other one's outline (in
plan): the overlapped piece goes to a mesh '<strip name>_over<k>' that NFSSE Reloaded shows only while the camera is
nearer (in nodes) to the strip's chunk than to every chunk it overlaps; the rest keeps the strip's name and is always
shown. So at every point exactly one leg's terrain is drawn and none is missing (no holes). Fences and props that
stand over another leg's terrain get the same rule as a whole.

Used by track_glb.py (export, and the command `overlaps`, which writes the entries as JSON:
gamedata/tracks/<T>/<T>_overlaps.json in NFSSE Reloaded, track_overlaps.gd there). Standard library only.
"""
import json, math

OVERLAP_FAR = 24        # nodes between the two chunks' node ranges (4c ... 4c + 4); nearer pairs are one leg
OVERLAP_HMAX = 30.0     # m: a pair counts when the height difference somewhere in the overlap is below this (or the
                        # two cross). Data: CL3 has pairs up to 20 m, then 124-141 m (strip 0 of chunks 229-231 far
                        # above the road of 1824-1836, left alone); AL2 up to 29 m, then 44 m and more
OVERLAP_MIN_AREA = 0.01 # m2 of plan overlap of a triangle pair
OVERLAP_CELL = 16.0     # grid cell (m) of the triangle search


def _range_dist(a, b, count, closed):
    """node distance between the node ranges a = (lo, hi) and b (circuits wrap)"""
    def d(x, y):
        v = abs(x - y)
        return min(v, count - v) if closed else v
    if closed:
        ins = lambda n, r: (n - r[0]) % count <= (r[1] - r[0])
    else:
        ins = lambda n, r: r[0] <= n <= r[1]
    if ins(a[0], b) or ins(a[1], b) or ins(b[0], a): return 0
    return min(d(x, y) for x in a for y in b)


def _clip(poly, a, b, keep_left=True):
    """convex polygon (plan points) cut by the line a -> b; keeps the left side (or the right one)"""
    out = []
    n = len(poly)
    for i in range(n):
        p, q = poly[i], poly[(i + 1) % n]
        sp = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
        sq = (b[0] - a[0]) * (q[1] - a[1]) - (b[1] - a[1]) * (q[0] - a[0])
        if not keep_left: sp, sq = -sp, -sq
        if sp >= 0: out.append(p)
        if (sp >= 0) != (sq >= 0):
            t = sp / (sp - sq)
            out.append((p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t))
    return out


def _area2(poly):
    """signed plan area (counter-clockwise positive in (x, z))"""
    n = len(poly)
    return 0.5 * sum(poly[i][0] * poly[(i + 1) % n][1] - poly[(i + 1) % n][0] * poly[i][1] for i in range(n))


class _Tri:
    """one terrain triangle in plan view: ccw plan corners, plane y = a x + b z + c, barycentric map"""

    def __init__(s, c, s_, k, pts, uvs):
        s.chunk, s.strip, s.k, s.pts, s.uvs = c, s_, k, pts, uvs
        s.p2 = [(p[0], p[2]) for p in pts]
        s.area = _area2(s.p2)
        s.flip = s.area < 0
        s.ccw = s.p2[::-1] if s.flip else s.p2
        (x1, z1), (x2, z2), (x3, z3) = s.p2
        s.den = (z2 - z3) * (x1 - x3) + (x3 - x2) * (z1 - z3)
        xs = [p[0] for p in s.p2]; zs = [p[1] for p in s.p2]
        s.bb = (min(xs), max(xs), min(zs), max(zs))

    def bary(s, x, z):
        (x1, z1), (x2, z2), (x3, z3) = s.p2
        l1 = ((z2 - z3) * (x - x3) + (x3 - x2) * (z - z3)) / s.den
        l2 = ((z3 - z1) * (x - x3) + (x1 - x3) * (z - z3)) / s.den
        return l1, l2, 1 - l1 - l2

    def at(s, x, z):
        """3D point and uv of the plan point (x, z) on the triangle"""
        w = s.bary(x, z)
        y = sum(w[i] * s.pts[i][1] for i in range(3))
        return (x, y, z), tuple(sum(w[i] * s.uvs[i][q] for i in range(3)) for q in range(2))

    def height(s, x, z):
        w = s.bary(x, z)
        return sum(w[i] * s.pts[i][1] for i in range(3))


def _overlap_pairs(ts, count, closed):
    """triangle pairs (i, j) of far-apart chunks that overlap in plan with less than OVERLAP_HMAX height difference
    somewhere in the overlap (or crossing)"""
    grid = {}
    for k, t in enumerate(ts):
        if abs(t.area) < 1e-3: continue          # (near) vertical: not split
        for gx in range(math.floor(t.bb[0] / OVERLAP_CELL), math.floor(t.bb[1] / OVERLAP_CELL) + 1):
            for gz in range(math.floor(t.bb[2] / OVERLAP_CELL), math.floor(t.bb[3] / OVERLAP_CELL) + 1):
                grid.setdefault((gx, gz), []).append(k)
    far, seen, out = {}, set(), []
    for ks in grid.values():
        for x in range(len(ks)):
            for y in range(x + 1, len(ks)):
                i, j = ks[x], ks[y]
                if (i, j) in seen: continue
                seen.add((i, j))
                a, b = ts[i], ts[j]
                cc = (a.chunk, b.chunk)
                if cc not in far:
                    far[cc] = _range_dist((4 * a.chunk, 4 * a.chunk + 4), (4 * b.chunk, 4 * b.chunk + 4),
                                          count, closed) > OVERLAP_FAR
                if not far[cc]: continue
                if a.bb[1] < b.bb[0] or b.bb[1] < a.bb[0] or a.bb[3] < b.bb[2] or b.bb[3] < a.bb[2]: continue
                poly = a.ccw
                for e in range(3):
                    poly = _clip(poly, b.ccw[e], b.ccw[(e + 1) % 3])
                    if len(poly) < 3: break
                if len(poly) < 3 or _area2(poly) < OVERLAP_MIN_AREA: continue
                dh = [b.height(*p) - a.height(*p) for p in poly]
                if min(dh) <= 0 <= max(dh) or min(abs(h) for h in dh) < OVERLAP_HMAX: out.append((i, j))
    return out


def _split(t, others):
    """convex plan pieces of triangle t, each with the set of chunks of the triangles in `others` covering it"""
    pieces = [(t.ccw, frozenset())]
    for o in others:
        nxt = []
        for poly, ps in pieces:
            rem = poly
            for e in range(3):
                a, b = o.ccw[e], o.ccw[(e + 1) % 3]
                out = _clip(rem, a, b, keep_left=False)
                if len(out) >= 3 and _area2(out) > 1e-6: nxt.append((out, ps))
                rem = _clip(rem, a, b)
                if len(rem) < 3: break
            if len(rem) >= 3 and _area2(rem) > 1e-6: nxt.append((rem, ps | {o.chunk}))
        pieces = nxt
    return pieces


def _covered_by(pts2, ts, grid, own, count, closed, base_y):
    """chunks of far terrain triangles under any of the plan points (height within OVERLAP_HMAX of base_y)"""
    out = set()
    for (x, z), y0 in zip(pts2, base_y):
        for k in grid.get((math.floor(x / OVERLAP_CELL), math.floor(z / OVERLAP_CELL)), ()):
            t = ts[k]
            if t.chunk in out or abs(t.area) < 1e-3: continue
            if min(t.bary(x, z)) < -1e-6: continue
            if abs(t.height(x, z) - y0) >= OVERLAP_HMAX: continue
            if _range_dist(own, (4 * t.chunk, 4 * t.chunk + 4), count, closed) > OVERLAP_FAR: out.add(t.chunk)
    return out


def overlaps(meshes, count, closed, prop_node=None):
    """split the terrain strips of `meshes` (track_glb.track_meshes) where far-apart road parts overlap (see above).
    -> (new mesh list, entries [{name, chunk, nodes [lo, hi], partners [[lo, hi], ...]}]). Terrain: one entry per
    '_over<k>' piece (the chunks it overlaps); fences and props (prop_node {prop index: node}) as a whole when a
    point of their foot lies over far terrain. A mesh is shown while the camera node is nearer to `nodes` than to
    every partner range (equal: the lower range wins); without an entry always."""
    ts, owner = [], []
    for mi, (name, mat, pos, uvs, tris) in enumerate(meshes):
        if not name.startswith('terrain_chunk_') or 'fence_' in name: continue
        c, s = (int(x) for x in name.split('_')[2:4])
        for k, tr in enumerate(tris):
            ts.append(_Tri(c, s, k, [pos[i] for i in tr], [uvs[i] for i in tr])); owner.append(mi)
    others = {}
    for i, j in _overlap_pairs(ts, count, closed):
        others.setdefault(i, []).append(ts[j]); others.setdefault(j, []).append(ts[i])
    split = {}                                  # mesh index -> {triangle index: pieces}
    for i, os_ in others.items():
        split.setdefault(owner[i], {})[ts[i].k] = _split(ts[i], os_)
    out, entries = [], []
    for mi, m in enumerate(meshes):
        if mi not in split: out.append(m); continue
        name, mat, pos, uvs, tris = m
        c = int(name.split('_')[2])
        groups = {frozenset(): ([], [], [])}     # partner chunks -> positions, uvs, triangles
        for k, tr in enumerate(tris):
            if k not in split[mi]:
                g = groups[frozenset()]
                for i in tr: g[0].append(pos[i]); g[1].append(uvs[i])
                n = len(g[0]); g[2].append((n - 3, n - 2, n - 1))
                continue
            t = _Tri(c, 0, k, [pos[i] for i in tr], [uvs[i] for i in tr])
            for poly, ps in split[mi][k]:
                g = groups.setdefault(ps, ([], [], []))
                base = len(g[0])
                for x, z in poly:
                    p, uv = t.at(x, z); g[0].append(p); g[1].append(uv)
                for q in range(1, len(poly) - 1):
                    g[2].append((base, base + q + 1, base + q) if t.flip else (base, base + q, base + q + 1))
        for n, ps in enumerate(sorted(groups, key=lambda p: sorted(p))):
            gp, gu, gt = groups[ps]
            if not gt: continue
            nm = name if not ps else '%s_over%d' % (name, n)
            out.append((nm, mat, gp, gu, gt))
            if ps:
                entries.append({'name': nm, 'chunk': c, 'nodes': [4 * c, 4 * c + 4],
                                'partners': [[4 * p, 4 * p + 4] for p in sorted(ps)]})
    # fences and props over far terrain: shown with their chunk's leg
    grid = {}
    for k, t in enumerate(ts):
        for gx in range(math.floor(t.bb[0] / OVERLAP_CELL), math.floor(t.bb[1] / OVERLAP_CELL) + 1):
            for gz in range(math.floor(t.bb[2] / OVERLAP_CELL), math.floor(t.bb[3] / OVERLAP_CELL) + 1):
                grid.setdefault((gx, gz), []).append(k)
    feet = {}                                    # entry name -> (chunk, points)
    for name, mat, pos, uvs, tris in out:
        if name.startswith('terrain_chunk_') and 'fence_' in name:
            feet[name] = (int(name.split('_')[2]), pos[0::2])      # bottom points (pos: bottom, top per row)
        elif name.startswith('prop_') and prop_node is not None:
            i = int(name.split('_')[1])         # a prop as a whole: prop_<i>, prop_<i>_2, prop_<i>_<submesh>
            if i in prop_node: feet.setdefault('prop_%d' % i, (prop_node[i] // 4, []))[1].extend(pos)
    for name, (c, pts) in feet.items():
        if name.startswith('prop_'):
            y0 = min(p[1] for p in pts)
            pts = [p for p in pts if p[1] < y0 + 0.5]
        own = (4 * c, 4 * c + 4)
        ps = _covered_by([(p[0], p[2]) for p in pts], ts, grid, own, count, closed, [p[1] for p in pts])
        if ps:
            entries.append({'name': name, 'chunk': c, 'nodes': list(own),
                            'partners': [[4 * p, 4 * p + 4] for p in sorted(ps)]})
    return out, entries


def export_json(track, entries, out_path):
    """the overlaps() entries as JSON for NFSSE Reloaded (gamedata/tracks/<T>/<T>_overlaps.json, next to the glb)"""
    js = {'track': track,
          'rule': 'meshes over the terrain of road parts more than %d nodes away (height difference below %g m '
                  'somewhere): show a mesh only while the camera node is nearer to its `nodes` than to each of '
                  'its `partners` (equal distance: the lower range wins)' % (OVERLAP_FAR, OVERLAP_HMAX),
          'meshes': entries}
    with open(out_path, 'w') as f: json.dump(js, f, indent=1)
    return js
