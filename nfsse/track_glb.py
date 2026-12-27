"""Track model exporter: TRI terrain chunks, fences and props + FAM textures -> glb, laid out like the track glb made
with AndyGura's converter (nfs-resources-converter / tailslab, OBJ) and Blender (glTF export), which NFSSE Reloaded
used before.

Parts of this file are derived from that converter, https://github.com/AndyGura/nfs-resources-converter (by AndyGura,
Apache License 2.0, LICENSES/Apache-2.0.txt; read at commit 28381ed): the terrain, lane split / merge, tunnel strip,
prop placement, naming and texture coordinate rules follow it closely, quirks included. Changed: rewritten
for the standard library, glb written directly (no OBJ / Blender; glb_write.py, which holds the axis and uv rules of
that pipeline), and the differences below. The rest of the toolkit's MIT licence applies to our own parts. Deliberate
differences: terrain strips the game does not draw (their texture id names a shape the FAM lacks, EXE rule in
drawn_by_game) are left out; the converter's glb has them as untextured (white) surfaces. The fence rules (side,
terrain column, height, texture) come from the game's EXE (docs/EXE.md "Fences"), not from the converter.
Terrain triangles that overlap the terrain of a far-away road part are cut along its outline into extra meshes
'<strip>_over<k>' (track_overlaps.py; export only, for NFSSE Reloaded's per-leg display). Painted shadows (darker
copies of open-road textures under bridges and arches, listed in painted_shadows.json) and painted sides (walls and
verges with the shade painted in, painted_sides.json) get their bright twin's picture in the glb (painted_shadows.py,
fam.unpaint; export only, compare lists them).

Modules: track_glb.py (this file: terrain, fences, props, export, the command line), glb_write.py (glb writer and
reader), track_overlaps.py (overlap split), painted_shadows.py (painted shadow search), track_compare.py (compare,
shapes, famdiff).

  python3 track_glb.py export  <track.TRI> <track.FAM> <out.glb> [--no-textures]
                                   terrain strips, fences and props as glb; textures embedded when numpy and Pillow
                                   are available (fam.textures), else materials without a texture
  python3 track_glb.py compare <track.TRI> <track.FAM> <reference.glb> [--textures]
                                   our model against the converter's glb, node by node: names, material, triangle
                                   count, corner positions, UVs, winding, normals; --textures: embedded textures
                                   pixel by pixel (numpy, Pillow); the left-out strips are listed as intended;
                                   fences (EXE rule against the converter's) are listed by chunk and side, not
                                   compared node by node; the overlap split of export is checked by plan area
                                   (overlap_changes); exit 1 on any other difference
  python3 track_glb.py overlaps <track.TRI> <track.FAM> [<out.json>]
                                   the meshes over the terrain of far-away road parts (CL3, AL2 / AL22), see
                                   track_overlaps.py; as JSON for NFSSE Reloaded (gamedata/tracks/<T>/<T>_overlaps.json)
  python3 track_glb.py shadows <SIMDATA dir> [<out.json> | --write]
                                   painted shadows (darker copies of open-road textures under roofs) of every track
                                   and FAM (001, T01, R01), see painted_shadows.py; --write updates the reviewed list
                                   painted_shadows.json (keeps hand-made entries), which export follows
  python3 track_glb.py sides   <SIMDATA dir>
                                   painted sides: checks the hand-made list painted_sides.json (export follows it too)
                                   against the FAMs and prints candidates not looked at yet; writes nothing
  python3 track_glb.py shapes  <track.TRI> <track.FAM>
                                   the terrain materials against the FAM's part 0 shapes (which ones do not exist)
  python3 track_glb.py famdiff <a.FAM> <b.FAM>
                                   part 0 shape names, sizes and pixels of two families

Geometry only needs the standard library. Output holds EA-derived data: keep it out of any repository.

glb layout (as the converter + Blender): one node and one mesh per strip, both named
terrain_chunk_<chunk>_<strip>_background/<group>/<shape> (fences terrain_chunk_<chunk>_<left|right>fence_<material>),
material background/<group>/<shape>; props: prop_<i> (i = index of the placed-prop record) for bitmaps,
prop_<i>_2 for the second side of a two-sided bitmap (materials foreground/<slot>/0000, circuits
foreground/0/<slot>00), prop_<i>_<submesh> for 3D models (FAM part 3 ORIP, materials props/<entry>/0/assets/<shape>);
flat normals, every node rotated +90 degrees about y, vertices baked in place (no node translation). Mesh vertices are
(x, y, -z) of the TRI coordinates, so the world position after the node rotation is (-z, y, -x).
"""
import math, os, struct, sys

if __name__ == '__main__':
    sys.modules.setdefault('track_glb', sys.modules['__main__'])    # the helper modules import this one by name

import tri
import track_overlaps
from glb_write import Glb, flat_mesh

TERRAIN_CHUNK = 0x120           # 'TRKD' record
ROWS, COLS = 4, 11              # one row per node, 11 points: A0, A1..A5 to the right, A6..A10 to the left
FIX7 = 128.0                    # terrain offsets: i16 with 7 fraction bits, metres
FIX16 = 65536.0
# node modes that move the first strip (converter names: 7 right_tunnel_A9_A2, 9 left_tunnel_A4_A7,
# 12 left_tunnel_A4_A8, 13 left_tunnel_A5_A8): (column of the outer edge, column of the inner edge) in matrix order
STRIP0_COLUMNS = {7: (1, 7), 9: (9, 3), 12: (9, 2), 13: (10, 2)}
LANE_SPLIT, LANE_MERGE = 0, 2


def terrain_offset(d):
    """file offset of the first terrain chunk: behind the props block"""
    nd, npr = struct.unpack_from('<II', d, tri.PROPS)
    return tri.PROPS + 20 + tri.PROP * (nd + npr)


def chunks(d):
    """terrain chunks of a TRI: [{'fence': byte, 'textures': [10 ids], 'rows': [4][11] (x, y, z) offsets}]"""
    n = struct.unpack_from('<I', d, 6)[0]
    o = terrain_offset(d)
    # the chunks end the file, except AL22: a 12-byte trailer 'CB+D', u32 12, u32 0xce9 (meaning unknown)
    assert o + n * TERRAIN_CHUNK <= len(d), 'terrain chunks run past the end of the file'
    out = []
    for c in range(n):
        b = o + c * TERRAIN_CHUNK
        assert d[b:b + 4] == b'TRKD', (c, d[b:b + 4])
        size, number = struct.unpack_from('<II', d, b + 4)
        assert size == TERRAIN_CHUNK - 12 and number == 0 and d[b + 12] == 0, (c, size, number, d[b + 12])
        v = struct.unpack_from('<%dh' % (ROWS * COLS * 3), d, b + 24)
        rows = [[tuple(v[(r * COLS + k) * 3 + a] / FIX7 for a in range(3)) for k in range(COLS)] for r in range(ROWS)]
        out.append({'fence': d[b + 13], 'textures': list(d[b + 14:b + 24]), 'rows': rows})
    return out


def texture_name(tid, closed):
    """material of a terrain texture id (converter rule): open roads 'background/<id // 3>/<A|B|C>000',
    circuits 'background/0/<id // 3 two digits><A|B|C>0'"""
    letter = 'ABC'[tid % 3]
    if closed: return 'background/0/%02d%s0' % (tid // 3, letter)
    return 'background/%d/%s000' % (tid // 3, letter)


# ---- fences (EXE rules, docs/EXE.md "Fences") ----
# chunk fence byte (TRKD +0x0d): bit 7 left fence, bit 6 right fence, bit 5 low (0.9 m) / clear high (2.0 m),
# bits 0-4 texture id - 0x20. The fence is a vertical strip of quads along one terrain point column per row.

FENCE_HIGH, FENCE_LOW = 2.0, 0.9        # 0x592a8: 0x20000, 0x592af: 0xe666 (16.16 metres), added to y
# terrain point of the fence per row (game rows 0..3 of the chunk, 4 = row 0 of the next chunk) by the node mode of the
# chunk's first node: read from the high-detail vertex structures (data 0xf61bc, picked by the detail table 0xd284).
# A2 / A7 / A8 = points of the 11-point row (A1..A5 right, A6..A10 left); None = no fence at high detail.
_A7 = ('A7',) * 5
_A8 = ('A8',) * 5
FENCE_LEFT = {0: ('A7', 'A8', 'A8', 'A8', 'A8'), 1: _A8, 2: ('A8', 'A8', 'A8', 'A8', 'A7'), 3: _A7, 4: _A7, 5: _A7,
              6: _A7, 7: None, 8: _A7, 9: None, 10: _A7, 11: _A7, 12: None, 13: None, 14: _A8, 15: _A8, 16: _A8,
              17: _A8, 18: _A8, 19: _A7}
FENCE_RIGHT = {m: (None if v is None else ('A2',) * 5) for m, v in FENCE_LEFT.items()}
# matrix column of a row point (matrix order: A10 ... A6, A0, A1 ... A5)
POINT_COLUMN = {'A2': 7, 'A7': 3, 'A8': 2}


def fence_texture_id(f): return 0x20 + (f & 0x1f)


def fence_height(f): return FENCE_LOW if f & 0x20 else FENCE_HIGH


def fence_material(f, closed, header28, shapes=None, track=''):
    """EXE: texture id 0x20 + (f & 0x1f), the terrain texture table. Circuits: the loader (0x5b505) puts the shapes
    ga00, ga10, ga20 (if present) on the ids base, base + 1, base + 2 with base = TRI header +0x28 // 3 * 3; any other
    id is the circuit terrain texture '<id // 3><letter>0'. shapes (fam_shapes) decide the case of the ga name (the
    loader tries upper case first); without them TR3 / TR4 / TR5 use GA00 (their FAMs)."""
    tid = fence_texture_id(f)
    k = tid - header28 // 3 * 3
    if closed and 0 <= k < 3:
        nm = 'ga%d0' % k
        if shapes is None:
            if k == 0: return 'background/0/' + (nm.upper() if track in ('TR3', 'TR4', 'TR5') else nm)
        elif (0, nm.upper()) in shapes: return 'background/0/' + nm.upper()
        elif (0, nm) in shapes: return 'background/0/' + nm
    return texture_name(tid, closed)



def _add(a, b): return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _dist(a, b): return math.sqrt(sum((a[k] - b[k]) ** 2 for k in range(3)))


def _lane_shift(build_row, remove, dup, com_row):
    """lane split / merge (converter rule): the build row loses point `remove` and doubles point `dup` (the copy
    nudged 1 % towards its left neighbour, so no triangle is degenerate); in the connecting row com_row, point
    `remove` is moved onto the line between its neighbours (no hole at the chunk border). Returns the new build row;
    com_row is changed in place."""
    row = build_row[:remove] + build_row[remove + 1:dup + 1] + build_row[dup:]
    a, b = row[dup - 1], row[dup - 2]
    row[dup - 1] = tuple(a[k] * 0.99 + b[k] * 0.01 for k in range(3))
    l, m, r = com_row[remove - 1], com_row[remove], com_row[remove + 1]
    dl, dr = _dist(m, l), _dist(m, r)
    f = dl / (dl + dr)
    com_row[remove] = tuple(l[k] * (1 - f) + r[k] * f for k in range(3))
    return row


class Chunk:
    """one terrain chunk as world points. matrix[r][k]: r = 0 is the chunk's last node (4c + 3) ... 3 its first
    (4c), k = 0 ... 10 from the left edge to the right edge (A10 ... A6, A0, A1 ... A5)."""

    def __init__(self, rec, nodes):
        self.rec, self.nodes = rec, nodes
        self.matrix = [None] * ROWS
        for r in range(ROWS):
            pts = rec['rows'][r]
            a0 = _add(pts[0], nodes[r]['pos'])
            right, left = [], []
            for k in range(5):
                right.append(_add(pts[1 + k], right[-1] if k else a0))
                left.append(_add(pts[6 + k], left[-1] if k else a0))
            self.matrix[3 - r] = left[::-1] + [a0] + right
        self.build = [list(row) for row in self.matrix]
        self.merge = False
        for r in range(ROWS):
            mode = nodes[r]['mode']
            if mode == LANE_SPLIT:
                self.build[3 - r] = _lane_shift(self.build[3 - r], 2, 6, self.matrix[3 - r])
            elif mode == LANE_MERGE:
                assert r == 0, 'lane merge not at the first node of a chunk'
                self.merge = True


def _strip_meshes(c, chunk, nxt, closed, track, header28=0, shapes=None):
    """the converter's 10 terrain strips (and fences) of one chunk -> [(name, material, positions, uvs, triangles)]
    in TRI coordinates"""
    m = [list(r) for r in chunk.build]
    if nxt is not None:
        top = nxt.matrix[-1]
        if chunk.merge: top = _lane_shift(top, 3, 6, nxt.build[3])
        m = [top] + m
    rows = len(m)
    names = [texture_name(t, closed) for t in chunk.rec['textures']]
    out = []
    for s in range(10):
        pos = [m[r][s] for r in range(rows)] + [m[r][s + 1] for r in range(rows)]
        if s == 0:
            for j in range(rows):
                cols = STRIP0_COLUMNS.get(chunk.nodes[min(j, 3)]['mode'])
                if cols:
                    pos[j] = m[j][cols[0]]
                    pos[j + rows] = m[j][cols[1]]
        tris = []
        for k in range(rows - 1):
            tris += [(k, rows + k, k + 1), (rows + k, rows + k + 1, k + 1)]
        # v: 0 / 1 per side; the converter compares the strip index (not the vertex) with the row count here,
        # so in a 4-row chunk (the last one of an open road) strip 4 gets the v of the right half
        uvs = [((x % rows) / 2, (0 if x < rows else 1) if s < rows else (1 if x < rows else 0)) for x in range(2 * rows)]
        mat = names[s - 5 if s >= 5 else 9 - s]
        out.append(('terrain_chunk_%d_%d_%s' % (c, s, mat), mat, pos, uvs, tris))
    out += _fences(c, chunk, nxt, closed, track, header28, shapes)
    return out


def _fences(c, chunk, nxt, closed, track, header28, shapes=None):
    """the fence strips of one chunk -> [(name, material, positions, uvs, triangles)]: one quad per row pair, bottom
    at the row's fence point, top straight above it (+ height in y); uv u = row, v 1 at the bottom, 0 at the top
    (one texture per segment, docs/EXE.md "Fences")"""
    f = chunk.rec['fence']
    fm = [list(r) for r in chunk.matrix]
    if nxt is not None: fm = [nxt.matrix[-1]] + fm
    rows = len(fm)
    if not f & 0xc0: return []
    mat, h = fence_material(f, closed, header28, shapes, track), fence_height(f)
    mode = chunk.nodes[0]['mode']
    sides = []
    for side, bit, table in (('left', 0x80, FENCE_LEFT), ('right', 0x40, FENCE_RIGHT)):
        pts = table.get(mode)
        if not f & bit or pts is None: continue
        # fm[j] is game row 4 - j (row 4 = the next chunk's row 0); without a next chunk fm[j] is row 3 - j
        off = 4 if nxt is not None else 3
        sides.append((side, [POINT_COLUMN[pts[off - j]] for j in range(rows)]))
    out = []
    for side, cols in sides:
        pos = []
        for r in range(rows):
            p = fm[r][cols[r]]
            pos += [p, (p[0], p[1] + h, p[2])]
        tris = []
        for r in range(rows - 1):
            tris += [(r * 2, r * 2 + 1, r * 2 + 3), (r * 2 + 2, r * 2, r * 2 + 3)]
        uvs = [(x // 2, 0 if x % 2 else 1) for x in range(len(pos))]
        out.append(('terrain_chunk_%d_%sfence_%s' % (c, side, mat), mat, pos, uvs, tris))
    return out


def terrain(d, track, shapes=None, omitted=None):
    """all terrain meshes of a TRI: [(name, material, positions (TRI x, y, z), uvs, triangles)]. With shapes
    (fam_shapes of the FAM): strips the game does not draw (drawn_by_game) are left out and their names appended to
    omitted (a list), as the converter's model has them (untextured) and ours does not."""
    t = tri.parse(d)
    recs = chunks(d)
    nodes = t['nodes']
    cs = [Chunk(r, nodes[4 * i:4 * i + 4]) for i, r in enumerate(recs)]
    out = []
    for i, ch in enumerate(cs):
        nxt = cs[i + 1] if i + 1 < len(cs) else (cs[0] if t['closed'] else None)
        for m in _strip_meshes(i, ch, nxt, t['closed'], track, t['fence_texture'], shapes):
            if shapes is not None and not drawn_by_game(shapes, m[1]):
                if omitted is not None: omitted.append(m[0])
                continue
            out.append(m)
    return out


def drawn_by_game(shapes, material):
    """does the game draw a terrain strip of this material (background/<group>/<shape>)? EXE (static reading,
    docs/EXE.md "Terrain textures"): the loader 0x5b34c fills the texture table [0x60cd8] (8 pointers per terrain
    texture id: the mip levels) by looking up '<letter>000' (circuits '<nn><letter>0') and the 7 names with the last
    character counted up in part 0 entry <group>, upper case first, then lower case (0x5b1dc); a name it does not
    find leaves level 0 NULL (later levels copy the one before). Every terrain draw site (0x593df, 0x59f27, 0x5a404,
    0x5a738, 0x5ac47) skips a polygon whose pointer is NULL. So: drawn if any of the 8 levels exists."""
    _bg, g, nm = material.split('/')
    names = {k[1] for k in shapes if k[0] == int(g)}
    for lv in range(8):
        n = nm[:-1] + chr(ord(nm[-1]) + lv)
        if n.upper() in names or n.lower() in names: return True
    return False


# ---- props ----

TWO_PI = math.pi * 2


def _angle14(v): return ((v & 0x3fff) / 0x4000) * TWO_PI      # node orientation as the converter reads it (0..2 pi)


def prop_tables(d):
    """(descriptions, placed props) of a TRI as raw records; placed props: every record of the count (the list ends
    with node -1 entries, which fall outside the node range and are skipped)"""
    nd, npr = struct.unpack_from('<II', d, tri.PROPS)
    o = tri.PROPS + 20
    descr = []
    for i in range(nd):
        b = o + tri.PROP * i
        flags, typ, r1, r2 = d[b:b + 4]
        w, w2, h = struct.unpack_from('<3i', d, b + 4)
        descr.append({'flags': flags, 'type': typ, 'res': r1, 'res2': r2, 'width': w / FIX16, 'width2': w2 / FIX16,
                      'height': h / FIX16, 'frames': d[b + 8], 'delay': d[b + 9]})
    o += tri.PROP * nd
    props = []
    for i in range(npr):
        b = o + tri.PROP * i
        node, di, rot = struct.unpack_from('<iBB', d, b)
        x, y, z = struct.unpack_from('<3h', d, b + 0xa)
        props.append({'node': node, 'descr': di, 'rotation': (rot / 256) * TWO_PI, 'offset': (x / 256, y / 256, z / 256)})
    return descr, props


def sprite_texture(res, closed):
    """material of a sprite texture byte (slot = byte / 4): open roads foreground/<slot>/0000, circuits
    foreground/0/<slot two digits>00"""
    s = res // 4
    return 'foreground/0/%02d00' % s if closed else 'foreground/%d/0000' % s


def _wwww(d, b, end):
    """[(start, end) or None] of the entries of the 'wwww' at b"""
    assert d[b:b + 4] == b'wwww', d[b:b + 4]
    n = struct.unpack_from('<I', d, b + 4)[0]
    o = [b + x for x in struct.unpack_from('<%dI' % n, d, b + 8)]
    out = []
    for i in range(n):
        if o[i] <= b or o[i] >= end: out.append(None); continue
        out.append((o[i], min([x for x in o[i + 1:] if x > o[i]] + [end])))
    return out


def _fam(d):
    if d[:4] != b'wwww':
        import qfs
        d = qfs.unpack(d)
    n = struct.unpack_from('<I', d, 4)[0]
    return d, list(struct.unpack_from('<%dI' % n, d, 8)) + [len(d)]


def _shpi(d, b):
    """[(name, w, h)] of an FSH directory, names with trailing NULs removed (as the converter's aliases)"""
    k = struct.unpack_from('<I', d, b + 8)[0]
    out = []
    for i in range(k):
        nm = d[b + 16 + 8 * i:b + 20 + 8 * i].decode('latin1').rstrip('\0')
        o = b + struct.unpack_from('<I', d, b + 20 + 8 * i)[0]
        out.append((nm, d[o], struct.unpack_from('<2H', d, o + 4)))
    return out



def orip(d, b):
    """the parts of an ORIP the converter's model export uses: vertices (x, y, z) / 16 m (4 fraction bits on
    tracks), uvs (integer texels), polygons, texture names, labels, effect polygons, vmap"""
    assert d[b:b + 4] == b'ORIP', d[b:b + 4]
    h = struct.unpack_from('<25I', d, b)
    size, nv, vp, nuv, uvp, npo, pp = h[1], h[4], h[6], h[7], h[8], h[9], h[10]
    ntex, texp, vmp, nfx, fxp, nlb, lbp = h[14], h[15], h[20], h[21], h[22], h[23], h[24]
    named = lambda p, n: [(d[b + p + 12 * i:b + p + 12 * i + 8].split(b'\0')[0].decode('utf-8', 'ignore'), struct.unpack_from('<I', d, b + p + 12 * i + 8)[0])
                          for i in range(n)]
    return {'vertices': [tuple(v / 16 for v in struct.unpack_from('<3i', d, b + vp + 12 * i)) for i in range(nv)],
            'uvs': [struct.unpack_from('<2i', d, b + uvp + 8 * i) for i in range(nuv)],
            'polygons': [struct.unpack_from('<4B2I', d, b + pp + 12 * i) for i in range(npo)],
            'textures': [d[b + texp + 20 * i + 8:b + texp + 20 * i + 12].decode('latin1').rstrip('\0') for i in range(ntex)],
            'labels': named(lbp, nlb), 'fx': named(fxp, nfx),
            'vmap': list(struct.unpack_from('<%di' % ((size - vmp) // 4), d, b + vmp))}


def fam_models(fam_bytes):
    """{entry of FAM part 3: (orip dict, [(shape name, type, (w, h))] of its FSH)}"""
    d, offs = _fam(fam_bytes)
    out = {}
    for i, e in enumerate(_wwww(d, offs[3], offs[4])):
        if e is None or d[e[0]:e[0] + 4] != b'wwww': continue
        sub = _wwww(d, e[0], e[1])
        if not sub or sub[0] is None or d[sub[0][0]:sub[0][0] + 4] != b'ORIP': continue
        sh = _shpi(d, sub[1][0]) if len(sub) > 1 and sub[1] and d[sub[1][0]:sub[1][0] + 4] == b'SHPI' else []
        out[i] = (orip(d, sub[0][0]), sh)
    return out


DEFAULT_UVS = [(0, 0), (1, 0), (1, 1), (0, 1)]


def model_submeshes(o, shapes):
    """the converter's split of an ORIP: one submesh per (label, effect, texture) -> [(name, texture, points, uvs,
    triangles)], points in its OBJ axes (x, z, y) before placing. A vertex is shared per vmap index within a
    submesh (its first uv wins); two-sided polygons twice, flip_normal reversed; type 2 polygons left out."""
    labels = {}; fx = {}
    for nm, pi in o['labels']: labels.setdefault(pi, nm)
    for nm, pi in o['fx']: fx.setdefault(pi, nm)
    size = {nm: wh for nm, _t, wh in shapes}
    subs = {}
    for pi, (ptype, flags, ti, _u, o3, o2) in enumerate(o['polygons']):
        tex = o['textures'][ti]
        parts = (['lbl__' + labels[pi]] if pi in labels else []) + (['fx__' + fx[pi]] if pi in fx else []) + \
                ([tex] if tex else [])
        key = '__'.join(parts)
        if key not in subs: subs[key] = {'tex': tex, 'pts': [], 'uvs': [], 'tris': [], 'map': {}, 'faces': set()}
        sm = subs[key]
        mu, mv = 1, 1
        if sm['tex'] and sm['tex'] in size:
            w, h = size[sm['tex']]; mu, mv = 1 / w, 1 / h

        def vert(k):
            i3 = o3 + k
            if i3 in sm['map']: return sm['map'][i3]
            x, y, z = o['vertices'][o['vmap'][i3]]
            sm['pts'].append((x, z, y))
            if flags & 0x10:
                u, v = o['uvs'][o['vmap'][o2 + k]]; sm['uvs'].append((u * mu, v * mv))
            else: sm['uvs'].append(DEFAULT_UVS[k])
            sm['map'][i3] = len(sm['pts']) - 1
            return sm['map'][i3]

        n = ptype & 7
        two, flip = flags & 1, flags & 2
        if n == 3: fw, bw = [(0, 1, 2)], [(0, 2, 1)]
        elif n == 4: fw, bw = [(0, 1, 2), (0, 2, 3)], [(0, 2, 1), (0, 3, 2)]
        elif ptype == 2: continue
        else: raise ValueError('polygon type %d' % ptype)
        for t in (fw if two or not flip else []) + (bw if two or flip else []):
            tr = tuple(vert(k) for k in t)
            # Blender's OBJ import drops a face whose vertices form an existing face (the back side of a
            # two-sided polygon shares the front's vertices)
            if frozenset(tr) in sm['faces']: continue
            sm['faces'].add(frozenset(tr)); sm['tris'].append(tr)
    return [(k, s['tex'], s['pts'], s['uvs'], s['tris']) for k, s in subs.items()]


def _place(pts, angle, pos):
    """converter: rotate about the vertical by -angle in OBJ axes, then move to pos (OBJ axes) -> TRI points"""
    c, s = math.cos(-angle), math.sin(-angle)
    piv = tuple(0 - p for p in pos)
    out = []
    for p in pts:
        q = (p[0] * c - p[1] * s, p[0] * s + p[1] * c, p[2])
        x, y, z = (q[k] - piv[k] for k in range(3))
        out.append((x, z, y))          # OBJ (x, z_tri, y_tri) -> TRI
    return out


def props(d, fam_bytes, closed):
    """the converter's prop meshes: bitmaps 'prop_<i>' (two-sided: plus 'prop_<i>_2'), 3D models
    'prop_<i>_<submesh>' -> [(name, material, TRI points, uvs, triangles)]"""
    t = tri.parse(d)
    nodes = t['nodes']; n = len(nodes)
    descr, placed = prop_tables(d)
    raw = [struct.unpack_from('<H', d, tri.NODES + i * tri.NODE + 0x18)[0] for i in range(n)]
    models = fam_models(fam_bytes) if fam_bytes is not None else {}
    quad = [(0, 2, 3), (0, 1, 2)]
    out = []
    for i, p in enumerate(placed):
        if not 0 <= p['node'] < n: continue
        ds = descr[p['descr']]
        nd = nodes[p['node']]['pos']
        pos = (p['offset'][0] + nd[0], p['offset'][2] + nd[2], p['offset'][1] + nd[1])
        ang = p['rotation'] + _angle14(raw[p['node']])
        if ds['type'] in (4, 6):
            w, h = ds['width'], ds['height']
            pts = [(-w / 2, 0, h), (w / 2, 0, h), (w / 2, 0, 0), (-w / 2, 0, 0)]
            out.append(('prop_%d' % i, sprite_texture(ds['res'], closed), _place(pts, ang, pos), DEFAULT_UVS, quad))
            if ds['type'] == 6:
                w2 = ds['width2']
                pts = [(w / 2, 0, h), (w / 2, w2, h), (w / 2, w2, 0), (w / 2, 0, 0)]
                out.append(('prop_%d_2' % i, sprite_texture(ds['res2'], closed), _place(pts, ang, pos), DEFAULT_UVS, quad))
        else:
            if ds['res'] not in models: raise ValueError('prop %d: no model %d in FAM part 3' % (i, ds['res']))
            o, shapes = models[ds['res']]
            for name, tex, pts, uvs, tris in model_submeshes(o, shapes):
                # Blender strips trailing blanks from the OBJ object and material names
                out.append(('prop_%d_%s' % (i, name.rstrip()), ('props/%d/0/assets/%s' % (ds['res'], tex)).rstrip(),
                            _place(pts, ang, pos), uvs, tris))
    return out


def track_meshes(tri_path, fam_path, omitted=None):
    """terrain and fences (without the strips the game does not draw, see drawn_by_game; their names go to omitted)
    and props of a track"""
    d = open(tri_path, 'rb').read()
    closed = struct.unpack_from('<H', d, 4)[0] != 0
    fam_bytes = open(fam_path, 'rb').read() if fam_path else None
    shapes = fam_shapes(fam_bytes) if fam_bytes is not None else None
    return terrain(d, track_name(tri_path), shapes, omitted) + props(d, fam_bytes, closed)


def track_meshes_split(tri_path, fam_path):
    """track_meshes split by track_overlaps.overlaps() -> (meshes, entries)"""
    d = open(tri_path, 'rb').read()
    t = tri.parse(d)
    _descr, placed = prop_tables(d)
    pn = {i: p['node'] for i, p in enumerate(placed) if 0 <= p['node'] < len(t['nodes'])}
    return track_overlaps.overlaps(track_meshes(tri_path, fam_path), len(t['nodes']), t['closed'], pn)


def overlaps_export(tri_path, fam_path, out_path):
    """the overlap entries as JSON for NFSSE Reloaded (gamedata/tracks/<T>/<T>_overlaps.json, next to the glb)"""
    return track_overlaps.export_json(os.path.basename(tri_path).split('.')[0].upper(),
                                      track_meshes_split(tri_path, fam_path)[1], out_path)


def track_name(path):
    return os.path.basename(path).split('.')[0].upper()[:3]


def _pngs(fam_bytes, fam_name=''):
    """{material: PNG bytes} of the FAM's textures (needs numpy and Pillow), or None; fam_name: the FAM's file name
    (fam.LISTED_PAL; the painted shadows and sides listed for it get their bright twin, fam.unpaint)"""
    try:
        import io
        import fam
        from PIL import Image
    except ImportError:
        return None
    out = {}
    tx = fam.textures(fam_bytes, listed=fam.LISTED_PAL.get(fam_name.upper(), ()))
    for k, (a, _src) in fam.unpaint(tx, fam_name).items():      # painted shadows and sides: the bright twin
        b = io.BytesIO(); Image.fromarray(a).save(b, 'PNG'); out[k] = b.getvalue()
    return out


def export(tri_path, fam_path, out_path, textures=True):
    meshes = track_meshes_split(tri_path, fam_path)[0]
    pngs = _pngs(open(fam_path, 'rb').read(), os.path.basename(fam_path)) if textures and fam_path else None
    g = Glb()
    for name, mat, pos, uvs, tris in sorted(meshes, key=lambda m: m[0]):
        png = pngs.get(mat) if pngs else None
        mi = g.material(mat, png, mat.rsplit('/', 1)[-1])
        g.mesh_node(name, mi, *flat_mesh(pos, uvs, tris))
    g.write(out_path)
    return len(meshes), len(g.mats), pngs is not None


# ---- FAM part 0 shapes (standard library only) ----

def fam_shapes(d):
    """{(group, shape name): (type, w, h, pixel bytes)} of FAM part 0 ('wwww' of FSH)"""
    if d[:4] != b'wwww':
        import qfs
        d = qfs.unpack(d)
    n = struct.unpack_from('<I', d, 4)[0]
    parts = list(struct.unpack_from('<%dI' % n, d, 8)) + [len(d)]
    b, end = parts[0], parts[1]
    assert d[b:b + 4] == b'wwww'
    m = struct.unpack_from('<I', d, b + 4)[0]
    offs = [b + x for x in struct.unpack_from('<%dI' % m, d, b + 8)]
    out = {}
    for g, e in enumerate(offs):
        if e <= b or e >= end or d[e:e + 4] != b'SHPI': continue
        k = struct.unpack_from('<I', d, e + 8)[0]
        for i in range(k):
            nm = d[e + 16 + 8 * i:e + 20 + 8 * i].decode('latin1').rstrip(' \0')
            o = e + struct.unpack_from('<I', d, e + 20 + 8 * i)[0]
            w, h = struct.unpack_from('<2H', d, o + 4)
            px = d[o + 16:o + 16 + w * h] if d[o] == 0x7b else b''
            out.setdefault((g, nm), (d[o], w, h, px))
    return out


def main(a):
    if len(a) >= 4 and a[0] == 'export':
        n, nm, tex = export(a[1], a[2], a[3], '--no-textures' not in a)
        print('%s: %d meshes, %d materials, textures %s' % (a[3], n, nm, 'embedded' if tex else 'not embedded'))
    elif len(a) >= 4 and a[0] == 'compare':
        from track_compare import compare
        r = compare(a[1], a[2], a[3], '--textures' in a)
        print('%s vs %s: %d / %d meshes (%d props), %d triangles compared' % (
            os.path.basename(a[1]), os.path.basename(a[3]), r['ours'], r['ref'], r['props'], r['triangles']))
        om = {}
        for k in r['omitted']: om[k.split('_', 4)[4]] = om.get(k.split('_', 4)[4], 0) + 1
        print('  %-14s %d (intended: strips the game does not draw, untextured in the reference) %s' % (
            'omitted', len(r['omitted']), ' '.join('%s %d' % kv for kv in sorted(om.items()))))
        fc = r['fences']
        print('  %-14s %d ours (EXE rules) / %d reference (converter rule), not compared node by node (intended): '
              'same chunk and side %d (other material %d), only ours %d, only reference %d, not drawn %d' % (
                  'fences', fc['ours'], fc['ref'], fc['both'], fc['material'], fc['only_ours'], fc['only_ref'],
                  fc['not_drawn']))
        sp = r['split']
        print('  %-14s %d strips cut into %d far-overlap pieces, %d fences and %d props listed (intended, export '
              'only; compared above unsplit), plan area max difference %.2g m2' % (
                  'overlaps', sp['strips'], sp['pieces'], sp['fences'], sp['props'], sp['area_max']))
        up = r['unpaint']
        print('  %-14s %d listed (intended, export only: painted_shadows.json and painted_sides.json, their bright twin embedded; '
              'compared above as the FAM has them) %s' % ('painted shadow', len(up), ' '.join(
                  '%s<-%s' % (k.split('/', 1)[1], v.split('/', 1)[1]) for k, v in sorted(up.items()))))
        for k in ('only_ours', 'only_ref', 'mesh_name', 'material', 'rotation', 'tri_count', 'winding'):
            print('  %-14s %d %s' % (k, len(r[k]), r[k][:5] if r[k] else ''))
        print('  position max deviation %.3g m (%s)' % (r['pos_max'], r['pos_where']))
        print('  uv max deviation       %.3g (%s)' % (r['uv_max'], r['uv_where']))
        print('  normal max deviation   %.3g' % r['nrm_max'])
        print('  triangles with rotated corner order %d, meshes with another vertex count %d' % (
            r['rotated_corners'], r['vertex_count_differs']))
        if r['tex']:
            t = r['tex']
            print('  textures: %d pixel-identical, differ %s, only in ref %s, only ours %s' % (
                t['same'], t['differ'] or '-', t['only_ref'] or '-', t['only_ours'] or '-'))
        print('  ->', ('IDENTICAL' if not r['omitted'] else 'IDENTICAL apart from %d left-out strips' % len(r['omitted']))
              if r['ok'] else 'DIFFERENT')
        sys.exit(0 if r['ok'] else 1)
    elif len(a) >= 3 and a[0] == 'overlaps':
        if len(a) >= 4: es = overlaps_export(a[1], a[2], a[3])['meshes']
        else: es = track_meshes_split(a[1], a[2])[1]
        kinds = {}
        for e in es:
            k = 'fence' if 'fence_' in e['name'] else 'prop' if e['name'].startswith('prop_') else 'terrain piece'
            kinds[k] = kinds.get(k, 0) + 1
        print('%s: %d meshes shown only with their own road part %s' % (os.path.basename(a[1]), len(es), kinds))
        for e in es:
            print('  %-52s nodes %4d..%-4d partners %s' % (e['name'], e['nodes'][0], e['nodes'][1],
                                                           ' '.join('%d..%d' % tuple(p) for p in e['partners'])))
    elif len(a) >= 2 and a[0] == 'shadows':
        import fam
        from painted_shadows import shadows_list
        out = a[2] if len(a) >= 3 else None
        js = shadows_list(a[1], fam.SHADOWS_PATH if out == '--write' else out)
        for name, es in js['fams'].items():
            print('%s: %d painted shadows' % (name, len(es)))
            for e in es:
                print('  %-20s <- %-20s ids %3d <- %-3d k %.3f r %.4f covered %.2f %3d strips chunks %s%s' % (
                    e['dark'], e['bright'], e['ids'][0], e['ids'][1], e['k'], e['r'] or 0, e['covered'], e['strips'],
                    ' '.join(map(str, e['chunks'][:8])) + (' ...' if len(e['chunks']) > 8 else ''),
                    ('  MANUAL: ' + e['manual'] if e.get('manual') else '') +
                    ('  inherited from ' + e['inherited'] if e.get('inherited') else '')))
    elif len(a) >= 2 and a[0] == 'sides':
        from painted_shadows import sides_report
        lines, ok = sides_report(a[1])
        print('\n'.join(lines))
        sys.exit(0 if ok else 1)
    elif len(a) >= 3 and a[0] == 'shapes':
        from track_compare import shapes_report
        shapes_report(a[1], a[2])
    elif len(a) >= 3 and a[0] == 'famdiff':
        from track_compare import famdiff
        sys.exit(0 if famdiff(a[1], a[2]) else 1)
    else:
        print(__doc__)


if __name__ == '__main__':
    main(sys.argv[1:])
