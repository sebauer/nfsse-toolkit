"""Track model exporter: TRI terrain chunks, fences and props + FAM textures -> glb, laid out like the track glb made
with AndyGura's converter (nfs-resources-converter / tailslab, OBJ) and Blender (glTF export), which NFSSE Reloaded
used before.

Parts of this file are derived from that converter, https://github.com/AndyGura/nfs-resources-converter (by AndyGura,
Apache License 2.0, LICENSES/Apache-2.0.txt; read at commit 28381ed): the terrain, lane split / merge, tunnel strip,
prop placement, naming and texture coordinate rules follow it closely, quirks included. Changed: rewritten
for the standard library, glb written directly (no OBJ / Blender), and the differences below. The rest of the toolkit's
MIT licence applies to our own parts. Deliberate differences: terrain strips the game does not draw (their texture id
names a shape the FAM lacks, EXE rule in drawn_by_game) are left out; the converter's glb has them as untextured
(white) surfaces. The fence rules (side, terrain column, height, texture) come from the game's EXE (docs/EXE.md
"Fences"), not from the converter; its fence rule is kept only as the reference for `compare` (fence_rule='converter').
Terrain triangles that overlap the terrain of a far-away road part are cut along its outline into extra meshes
'<strip>_over<k>' (overlaps(); export only, for NFSSE Reloaded's per-leg display). Painted shadows (darker copies of
open-road textures under bridges, arches and in tunnels, listed in painted_shadows.json) get their bright twin's
picture in the glb (shadows(), fam.unpaint; export only, compare lists them).

  python3 track_glb.py export  <track.TRI> <track.FAM> <out.glb> [--no-textures]
                                   terrain strips, fences and props as glb; textures embedded when numpy and Pillow
                                   are available (fam.textures), else materials without a texture
  python3 track_glb.py compare <track.TRI> <track.FAM> <reference.glb> [--textures]
                                   our model against the converter's glb, node by node: names, material, triangle
                                   count, corner positions, UVs, winding, normals; --textures: embedded textures
                                   pixel by pixel (numpy, Pillow); the left-out strips are listed as intended;
                                   fences are compared in the converter's rule and the EXE rule's changes are
                                   counted as intended; the overlap split of export is checked by plan area
                                   (overlap_changes); exit 1 on any other difference
  python3 track_glb.py intrusions <track.TRI> <track.FAM> [<out.json>]
                                   the meshes over the terrain of far-away road parts (CL3, AL2 / AL22), see
                                   overlaps(); as JSON for NFSSE Reloaded (tracks/<T>/<T>_intrusions.json)
  python3 track_glb.py shadows <SIMDATA dir> [<out.json> | --write]
                                   painted shadows (darker copies of open-road textures under roofs) of every track
                                   and FAM (001, T01, R01), see shadows(); --write updates the reviewed list
                                   painted_shadows.json (keeps hand-made entries), which export follows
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
import json, math, os, struct, sys

import tri

TERRAIN_CHUNK = 0x120           # 'TRKD' record
ROWS, COLS = 4, 11              # one row per node, 11 points: A0, A1..A5 to the right, A6..A10 to the left
FIX7 = 128.0                    # terrain offsets: i16 with 7 fraction bits, metres
FIX16 = 65536.0
# node rotation of the converter's glb (Blender: OBJ imported Forward X / Up Z, exported +Y up), float32 values
NODE_ROTATION = [0, 0.7071067094802856, 0, 0.7071068286895752]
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


def converter_fence(track, f, closed):
    """the converter's fence rule, only the reference for compare: (material, height, left column, right column,
    inward shift in m) or None. Side from bits 7 / 6, columns A7 (TR3 A8) and A2, height fixed per track, texture
    f & 0x3f (AL1 16 -> 48), circuits ga00, TR7 0.2 m towards the road."""
    if not (f & 0x3f or f & 0xc0): return None
    if closed: mat = 'background/0/GA00' if track in ('TR3', 'TR4', 'TR5') else 'background/0/ga00'
    else: mat = texture_name((f & 0x3f) * (3 if track == 'AL1' and f & 0x3f == 16 else 1), closed)
    h = {'TR1': 1, 'TR3': 1, 'AL1': 2, 'TR2': 2, 'TR6': 2, 'TR7': 1.5}.get(track, 1)
    return mat, h, 2 if track == 'TR3' else 3, 7, 0.2 if track == 'TR7' else 0.0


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


def _strip_meshes(c, chunk, nxt, closed, track, header28=0, shapes=None, fence_rule='exe'):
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
    out += _fences(c, chunk, nxt, closed, track, header28, shapes, fence_rule)
    return out


def _fences(c, chunk, nxt, closed, track, header28, shapes=None, fence_rule='exe'):
    """the fence strips of one chunk -> [(name, material, positions, uvs, triangles)]: one quad per row pair, bottom
    at the row's fence point, top straight above it (+ height in y); uv u = row, v 1 at the bottom, 0 at the top
    (one texture per segment, docs/EXE.md "Fences")"""
    f = chunk.rec['fence']
    fm = [list(r) for r in chunk.matrix]
    if nxt is not None: fm = [nxt.matrix[-1]] + fm
    rows = len(fm)
    sides = []
    if fence_rule == 'converter':
        cf = converter_fence(track, f, closed)
        if cf is None: return []
        mat, h, lk, rk, shift = cf
        if f & 0x80: sides.append(('left', [lk] * rows))
        if f & 0x40: sides.append(('right', [rk] * rows))
    else:
        if not f & 0xc0: return []
        mat, h, shift = fence_material(f, closed, header28, shapes, track), fence_height(f), 0.0
        mode = chunk.nodes[0]['mode']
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
            k = cols[r]
            p = fm[r][k]
            if shift:       # converter (TR7): towards the road (z-fighting with TR7's walls)
                q = fm[r][k + 1 if k < 5 else k - 1]
                w = shift / _dist(q, p)
                p = tuple(p[a] * (1 - w) + q[a] * w for a in range(3))
            pos += [p, (p[0], p[1] + h, p[2])]
        tris = []
        for r in range(rows - 1):
            tris += [(r * 2, r * 2 + 1, r * 2 + 3), (r * 2 + 2, r * 2, r * 2 + 3)]
        uvs = [(x // 2, 0 if x % 2 else 1) for x in range(len(pos))]
        out.append(('terrain_chunk_%d_%sfence_%s' % (c, side, mat), mat, pos, uvs, tris))
    return out


def terrain(d, track, shapes=None, omitted=None, fence_rule='exe'):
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
        for m in _strip_meshes(i, ch, nxt, t['closed'], track, t['fence_texture'], shapes, fence_rule):
            if shapes is not None and (fence_rule == 'exe' or 'fence_' not in m[0]) and not drawn_by_game(shapes, m[1]):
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


def track_meshes(tri_path, fam_path, omitted=None, fence_rule='exe'):
    """terrain and fences (without the strips the game does not draw, see drawn_by_game; their names go to omitted)
    and props of a track; fence_rule 'converter': the converter's fences (all kept), the reference for compare"""
    d = open(tri_path, 'rb').read()
    closed = struct.unpack_from('<H', d, 4)[0] != 0
    fam_bytes = open(fam_path, 'rb').read() if fam_path else None
    shapes = fam_shapes(fam_bytes) if fam_bytes is not None else None
    return terrain(d, track_name(tri_path), shapes, omitted, fence_rule) + props(d, fam_bytes, closed)


# ---- terrain of far-away road parts that overlaps (both legs of a hairpin) ----
# The game draws only a window of blocks from the viewer's block forward (docs/EXE.md "Track rendering internals"), so
# it never shows two terrain strips of far-apart road parts at once. Reloaded draws everything; where such strips
# overlap in plan view (CL3's lighthouse hairpin, AL2 1652-1680 / 1740-1772) they cut through each other or float over
# the other leg's ground. overlaps() splits every terrain triangle of such a pair along the other one's outline (in
# plan): the overlapped piece goes to a mesh '<strip name>_over<k>' that NFSSE Reloaded shows only while the camera is
# nearer (in nodes) to the strip's chunk than to every chunk it overlaps; the rest keeps the strip's name and is always
# shown. So at every point exactly one leg's terrain is drawn and none is missing (no holes). Fences and props that
# stand over another leg's terrain get the same rule as a whole.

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
    """split the terrain strips of `meshes` (track_meshes) where far-apart road parts overlap (see above).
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


def track_overlaps(tri_path, fam_path):
    """track_meshes split by overlaps() -> (meshes, entries)"""
    d = open(tri_path, 'rb').read()
    t = tri.parse(d)
    _descr, placed = prop_tables(d)
    pn = {i: p['node'] for i, p in enumerate(placed) if 0 <= p['node'] < len(t['nodes'])}
    return overlaps(track_meshes(tri_path, fam_path), len(t['nodes']), t['closed'], pn)


def intrusions_export(tri_path, fam_path, out_path):
    """the overlaps() entries as JSON for NFSSE Reloaded (tracks/<T>/<T>_intrusions.json, next to the glb)"""
    _m, entries = track_overlaps(tri_path, fam_path)
    js = {'track': os.path.basename(tri_path).split('.')[0].upper(),
          'rule': 'meshes over the terrain of road parts more than %d nodes away (height difference below %g m '
                  'somewhere): show a mesh only while the camera node is nearer to its `nodes` than to each of '
                  'its `partners` (equal distance: the lower range wins)' % (OVERLAP_FAR, OVERLAP_HMAX),
          'meshes': entries}
    with open(out_path, 'w') as f: json.dump(js, f, indent=1)
    return js


def glb_local(p):
    """mesh coordinates of a TRI point (the node rotation then makes it (-z, y, -x))"""
    return (p[0], p[1], -p[2])


def _f32(v): return struct.unpack('<f', struct.pack('<f', v))[0]


def flat_mesh(pos, uvs, tris):
    """Blender-like flat shading: one normal per triangle, a vertex shared only by corners with the same position
    index, normal and uv. -> positions, normals, uvs, indices (glb mesh coordinates)"""
    loc = [tuple(_f32(c) for c in glb_local(p)) for p in pos]
    keys, index = {}, []
    for t in tris:
        a, b, c = (loc[i] for i in t)
        u = [b[k] - a[k] for k in range(3)]; v = [c[k] - a[k] for k in range(3)]
        n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        ln = math.sqrt(sum(x * x for x in n))
        n = tuple(_f32(x / ln) for x in n) if ln else (0.0, 1.0, 0.0)     # zero area: up, as Blender writes it
        for i in t:
            k = (i, n, uvs[i])
            if k not in keys: keys[k] = len(keys)
            index.append(keys[k])
    order = sorted(keys, key=lambda k: (k[0], keys[k]))
    # uv as the OBJ round trip stores it: v written as 1 - v, read as float32, exported as 1 - that in float32
    fuv = lambda uv: (_f32(uv[0]), _f32(1 - _f32(1 - uv[1])))      # Blender writes vertices in source order
    remap = {keys[k]: j for j, k in enumerate(order)}
    return ([loc[k[0]] for k in order], [k[1] for k in order], [fuv(k[2]) for k in order], [remap[i] for i in index])


class Glb:
    def __init__(s):
        s.buf = bytearray(); s.views = []; s.acc = []; s.meshes = []; s.nodes = []
        s.mats = []; s.matidx = {}; s.images = []; s.textures = []; s.pngidx = {}

    def _view(s, data, target=None):
        while len(s.buf) % 4: s.buf.append(0)
        v = {'buffer': 0, 'byteOffset': len(s.buf), 'byteLength': len(data)}
        if target: v['target'] = target
        s.views.append(v); s.buf += data
        return len(s.views) - 1

    def _acc(s, vals, n, typ, comp='f', target=34962, bounds=False):
        flat = [c for v in vals for c in v] if n > 1 else vals
        view = s._view(struct.pack('<%d%s' % (len(flat), comp), *flat), target)
        a = {'bufferView': view, 'componentType': {'f': 5126, 'H': 5123, 'I': 5125}[comp], 'count': len(vals),
             'type': typ}
        if bounds:
            a['min'] = [min(v[k] for v in vals) for k in range(n)]; a['max'] = [max(v[k] for v in vals) for k in range(n)]
        s.acc.append(a)
        return len(s.acc) - 1

    def material(s, name, png=None, image_name=None):
        if name not in s.matidx:
            m = {'name': name, 'doubleSided': True, 'extensions': {'KHR_materials_specular': {'specularFactor': 0}},
                 'pbrMetallicRoughness': {'metallicFactor': 0}}
            if png is not None:
                # one image for identical pictures of the same shape name, as the converter's glb (Blender)
                key = (image_name or name, png)
                if key not in s.pngidx:
                    s.images.append({'bufferView': s._view(png), 'mimeType': 'image/png', 'name': image_name or name})
                    s.textures.append({'sampler': 0, 'source': len(s.images) - 1})
                    s.pngidx[key] = len(s.textures) - 1
                m['pbrMetallicRoughness']['baseColorTexture'] = {'index': s.pngidx[key]}
            s.matidx[name] = len(s.mats); s.mats.append(m)
        return s.matidx[name]

    def mesh_node(s, name, mat, pos, nrm, uv, idx):
        p = s._acc(pos, 3, 'VEC3', bounds=True)
        n = s._acc(nrm, 3, 'VEC3')
        t = s._acc(uv, 2, 'VEC2')
        i = s._acc(idx, 1, 'SCALAR', 'H' if len(pos) < 65536 else 'I', 34963)
        s.meshes.append({'name': name, 'primitives': [{'attributes': {'POSITION': p, 'NORMAL': n, 'TEXCOORD_0': t},
                                                       'indices': i, 'material': mat}]})
        s.nodes.append({'name': name, 'mesh': len(s.meshes) - 1, 'rotation': NODE_ROTATION})

    def write(s, path):
        g = {'asset': {'version': '2.0', 'generator': 'nfsse-toolkit track_glb.py'},
             'extensionsUsed': ['KHR_materials_specular'],
             'scene': 0, 'scenes': [{'name': 'Scene', 'nodes': list(range(len(s.nodes)))}],
             'nodes': s.nodes, 'meshes': s.meshes, 'materials': s.mats, 'accessors': s.acc, 'bufferViews': s.views,
             'buffers': [{'byteLength': len(s.buf)}]}
        if s.images:
            g.update(images=s.images, textures=s.textures, samplers=[{'magFilter': 9729, 'minFilter': 9987}])
        js = json.dumps(g, separators=(',', ':')).encode()
        while len(js) % 4: js += b' '
        while len(s.buf) % 4: s.buf.append(0)
        out = struct.pack('<III', 0x46546C67, 2, 12 + 8 + len(js) + 8 + len(s.buf))
        out += struct.pack('<II', len(js), 0x4E4F534A) + js + struct.pack('<II', len(s.buf), 0x004E4942) + bytes(s.buf)
        with open(path, 'wb') as f: f.write(out)


# ---- painted shadows (docs/FORMATS.md "Painted shadows") ----
# The game draws unlit, so the tracks paint a roof's shadow into the textures under it: the road (and walls) under a
# bridge, an arch or in a tunnel use their own texture ids whose pictures are darker copies of the open road's. With
# real sun shadow and light (NFSSE Reloaded) the painted copy shows as a second dark band beside the real shadow.
# shadows() finds them per FAM; the reviewed list is fam.SHADOWS_PATH (painted_shadows.json), which export and the
# variant texture export (fam.unpaint) follow. Rule, from the data of all 16 tracks x 001 / T01 / R01:
#   - the dark texture lies mainly on covered nodes: at least SHADOW_COVERED of the nodes of the chunks using it have
#     a tunnel mode (4, 7, 9, 12, 13; bridges, arches, galleries and tunnels all carry one), its twin at most
#     SHADOW_OPEN (open road). Open-road textures are never replaced; darker copies on open road (shaded slopes of
#     AL2, AL3, CL3, CY2, CY3) are left alone by this.
#   - same size and opaque mask, RGB correlation r >= SHADOW_R, brightness k = least-squares factor dark ~ k x bright
#     below SHADOW_K. Data (001): the clear copies r 0.93 ... 0.99 (CY1, CY2, TR1, TR5); strongly darkened long-tunnel
#     copies lose correlation to the palette steps (AL1 0.904 / 0.941, AL3 0.928, CL2 0.879, k 0.27 ... 0.66); the
#     best non-copies (other pictures: light shafts, repaints) reach 0.856 (CY2 3/A000), 0.830 (TR1 13A0, other size),
#     0.825 (TR5 09C0), 0.80 (AL3 6/B000).
#   - several twins: the highest r, then the most used.
#   - long tunnels keep their painting ("keep" in the list, by hand, 2026-12-07): AL1, AL3 and CL2 paint walls and
#     ceiling dark too, so the bright road under them looked wrong (AL3 seg 612); the rule cannot tell them from
#     bridges (runs of 12 tunnel nodes on AL1 and on CY2), so it stays a reviewed list entry.
SHADOW_R = 0.87
SHADOW_K = 0.9
SHADOW_COVERED = 0.4
SHADOW_OPEN = 0.3
SHADOW_MODES = (4, 7, 9, 12, 13)
SHADOW_FAMS = (('ETRACKFM', '001'), ('NTRACKFM', 'T01'), ('NTRACKFM', 'R01'))
SHADOW_TRACKS = ('AL1', 'AL2', 'AL3', 'CL1', 'CL2', 'CL3', 'CY1', 'CY2', 'CY3', 'TR1', 'TR2', 'TR3', 'TR4', 'TR5',
                 'TR6', 'TR7')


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
    y, x = dark[..., :3][op].astype(float).ravel(), bright[..., :3][op].astype(float).ravel()
    if x.std() == 0 or y.std() == 0: return None
    return float((x * y).sum() / (x * x).sum()), float(np.corrcoef(x, y)[0, 1])


def shadows(tri_path, fam_path):
    """painted shadow pairs of a FAM on its track (rule above) -> [{dark, bright, ids, k, r, covered, strips, chunks}]"""
    import fam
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
    import fam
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
                   'the bright twin\'s picture. Made by track_glb.py shadows (rule: SHADOW_* there, docs/FORMATS.md '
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


def track_name(path):
    return os.path.basename(path).split('.')[0].upper()[:3]


def _pngs(fam_bytes, fam_name=''):
    """{material: PNG bytes} of the FAM's textures (needs numpy and Pillow), or None; fam_name: the FAM's file name
    (fam.LISTED_PAL; the painted shadows listed for it in painted_shadows.json get their bright twin, fam.unpaint)"""
    try:
        import io
        import fam
        from PIL import Image
    except ImportError:
        return None
    out = {}
    tx = fam.textures(fam_bytes, listed=fam.LISTED_PAL.get(fam_name.upper(), ()))
    for k, (a, _src) in fam.unpaint(tx, fam_name).items():      # painted shadows: the bright twin (fam.unpaint)
        b = io.BytesIO(); Image.fromarray(a).save(b, 'PNG'); out[k] = b.getvalue()
    return out


def export(tri_path, fam_path, out_path, textures=True):
    meshes = track_overlaps(tri_path, fam_path)[0]
    pngs = _pngs(open(fam_path, 'rb').read(), os.path.basename(fam_path)) if textures and fam_path else None
    g = Glb()
    for name, mat, pos, uvs, tris in sorted(meshes, key=lambda m: m[0]):
        png = pngs.get(mat) if pngs else None
        mi = g.material(mat, png, mat.rsplit('/', 1)[-1])
        g.mesh_node(name, mi, *flat_mesh(pos, uvs, tris))
    g.write(out_path)
    return len(meshes), len(g.mats), pngs is not None


# ---- reading glb files (the reference) ----

def read_glb(path):
    """{node name: {mesh, material, rotation, translation, pos, nrm, uv, idx}} of a glb (one primitive per mesh)"""
    d = open(path, 'rb').read()
    jl = struct.unpack_from('<I', d, 12)[0]; g = json.loads(d[20:20 + jl]); b0 = 20 + jl + 8

    def acc(i):
        a = g['accessors'][i]; bv = g['bufferViews'][a['bufferView']]
        o = b0 + bv.get('byteOffset', 0) + a.get('byteOffset', 0)
        n = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3}[a['type']]
        c = {5126: 'f', 5123: 'H', 5125: 'I', 5121: 'B'}[a['componentType']]
        v = struct.unpack_from('<%d%s' % (a['count'] * n, c), d, o)
        return [v[k:k + n] for k in range(0, len(v), n)] if n > 1 else list(v)

    out = {}
    for nd in g['nodes']:
        if 'mesh' not in nd: continue
        m = g['meshes'][nd['mesh']]; assert len(m['primitives']) == 1, nd['name']
        p = m['primitives'][0]; at = p['attributes']
        out[nd['name']] = {'mesh': m['name'], 'material': g['materials'][p['material']]['name'] if 'material' in p else None,
                           'rotation': nd.get('rotation'), 'translation': nd.get('translation'),
                           'pos': acc(at['POSITION']), 'nrm': acc(at['NORMAL']) if 'NORMAL' in at else None,
                           'uv': acc(at['TEXCOORD_0']) if 'TEXCOORD_0' in at else None, 'idx': acc(p['indices'])}
    return out


def _tris(m):
    i = m['idx']
    return [tuple(i[k:k + 3]) for k in range(0, len(i), 3)]


_glb_json = {}


def _textured(path, material):
    """does the glb's material have a base colour texture?"""
    if path not in _glb_json:
        d = open(path, 'rb').read()
        _glb_json[path] = json.loads(d[20:20 + struct.unpack_from('<I', d, 12)[0]])
    g = _glb_json[path]
    for m in g.get('materials', []):
        if m.get('name') == material: return 'baseColorTexture' in m.get('pbrMetallicRoughness', {})
    return False


def compare(tri_path, fam_path, ref_path, textures=False):
    """our model (terrain, fences, props) against the reference glb, node by node; textures=True also compares
    the embedded textures pixel by pixel (needs numpy and Pillow). Returns the result dict.
    The fences are compared in the converter's rule (converter_fence) so that every other difference still shows;
    r['fences'] counts the intended differences of the EXE rule that export uses (moved, height, material, not drawn)."""
    ours, omitted = {}, []
    for name, mat, pos, uvs, tris in track_meshes(tri_path, fam_path, omitted, fence_rule='converter'):
        p, n, u, i = flat_mesh(pos, uvs, tris)
        ours[name] = {'material': mat, 'pos': p, 'nrm': n, 'uv': u, 'idx': i}
    ref = read_glb(ref_path)
    # intended: the strips the game does not draw (drawn_by_game) are in the reference, untextured, and not in ours
    r = {'ours': len(ours), 'ref': len(ref), 'only_ours': sorted(set(ours) - set(ref)),
         'omitted': sorted(k for k in omitted if k in ref and not _textured(ref_path, ref[k]['material'])),
         'only_ref': sorted(set(ref) - set(ours) - set(omitted)) + sorted(
             k for k in omitted if k not in ref or _textured(ref_path, ref[k]['material'])), 'mesh_name': [], 'material': [], 'rotation': [], 'tri_count': [],
         'winding': [], 'rotated_corners': 0, 'pos_max': 0.0, 'pos_where': None, 'uv_max': 0.0, 'uv_where': None,
         'nrm_max': 0.0, 'triangles': 0, 'vertex_count_differs': 0}
    for k in sorted(set(ours) & set(ref)):
        a, b = ours[k], ref[k]
        if b['mesh'] != k: r['mesh_name'].append((k, b['mesh']))
        if a['material'] != b['material']: r['material'].append((k, a['material'], b['material']))
        if b['rotation'] != NODE_ROTATION or b['translation']: r['rotation'].append(k)
        ta, tb = _tris(a), _tris(b)
        if len(ta) != len(tb): r['tri_count'].append((k, len(ta), len(tb))); continue
        if len(a['pos']) != len(b['pos']): r['vertex_count_differs'] += 1
        r['triangles'] += len(ta)
        for x, y in zip(ta, tb):
            best = None
            for rot in range(3):        # same winding = same corners up to a cyclic rotation
                yy = y[rot:] + y[:rot]
                dp = max(abs(a['pos'][x[c]][q] - b['pos'][yy[c]][q]) for c in range(3) for q in range(3))
                if best is None or dp < best[0]: best = (dp, rot, yy)
            rev = (y[0], y[2], y[1])
            dr = min(max(abs(a['pos'][x[c]][q] - b['pos'][(rev[o:] + rev[:o])[c]][q]) for c in range(3) for q in range(3))
                     for o in range(3))
            if dr < best[0] and best[0] > 1e-4: r['winding'].append((k, x, y))
            dp, rot, yy = best
            if rot: r['rotated_corners'] += 1
            if dp > r['pos_max']: r['pos_max'], r['pos_where'] = dp, k
            du = max(abs(a['uv'][x[c]][q] - b['uv'][yy[c]][q]) for c in range(3) for q in range(2))
            if du > r['uv_max']: r['uv_max'], r['uv_where'] = du, k
            if b['nrm']:
                dn = max(abs(a['nrm'][x[c]][q] - b['nrm'][yy[c]][q]) for c in range(3) for q in range(3))
                r['nrm_max'] = max(r['nrm_max'], dn)
    r['props'] = sum(1 for k in ours if k.startswith('prop_'))
    r['fences'] = fence_changes(tri_path, fam_path)
    r['split'] = overlap_changes(tri_path, fam_path)
    r['tex'] = None
    import fam
    r['unpaint'] = fam.shadow_pairs(os.path.basename(fam_path)) if fam_path else {}
    if textures:
        tx = {k: a for k, (a, _src) in fam.textures(open(fam_path, 'rb').read(),
                                                    listed=fam.LISTED_PAL.get(os.path.basename(fam_path).upper(), ())).items()}
        g = fam.glb_textures(ref_path)
        used = {v['material'] for v in ours.values()}
        t = r['tex'] = {'same': 0, 'differ': [], 'only_ref': [], 'only_ours': []}
        for k in sorted(used | set(g)):
            if k not in g:
                if k in tx: t['only_ours'].append(k)
                continue
            if k not in tx: t['only_ref'].append(k); continue
            if tx[k].shape == g[k].shape and (tx[k] == g[k]).all(): t['same'] += 1
            else: t['differ'].append(k)
    r['ok'] = not (r['only_ours'] or r['only_ref'] or r['mesh_name'] or r['material'] or r['rotation'] or
                   r['tri_count'] or r['winding'] or r['pos_max'] > 0 or r['uv_max'] > 0 or
                   r['split']['area_max'] > 1e-3 or
                   (r['tex'] and (r['tex']['differ'] or r['tex']['only_ref'] or r['tex']['only_ours'])))
    return r


def overlap_changes(tri_path, fam_path):
    """the intended split of export (overlaps()): {'strips': split strips, 'pieces': '_over<k>' meshes, 'fences',
    'props': listed as a whole, 'area_max': largest plan area difference (m2) of a split strip against the unsplit
    one}"""
    plan = lambda pos, tris: sum(abs(_area2([(pos[i][0], pos[i][2]) for i in t])) for t in tris)
    a = {m[0]: plan(m[2], m[4]) for m in track_meshes(tri_path, fam_path) if m[0].startswith('terrain_chunk_')}
    meshes, entries = track_overlaps(tri_path, fam_path)
    b = {}
    for m in meshes:
        if m[0].startswith('terrain_chunk_'): b[m[0].split('_over')[0]] = b.get(m[0].split('_over')[0], 0) + plan(m[2], m[4])
    pieces = [e['name'] for e in entries if '_over' in e['name']]
    split = {p.split('_over')[0] for p in pieces}
    return {'strips': len(split), 'pieces': len(pieces), 'fences': sum('fence_' in e['name'] for e in entries),
            'props': sum(e['name'].startswith('prop_') for e in entries),
            'area_max': max([abs(a[k] - b.get(k, 0)) for k in a] + [0])}


def fence_changes(tri_path, fam_path):
    """the intended fence differences of the EXE rule against the converter's: {'converter': n, 'exe': n,
    'moved': n (bottom line elsewhere, > 1 mm), 'move_max': m, 'height': n, 'material': n, 'not_drawn': n,
    'only_exe': n (a fence the converter lacks)}"""
    def fences(rule):
        out = {}
        for name, mat, pos, _u, _t in track_meshes(tri_path, fam_path, fence_rule=rule):
            if 'fence_' in name and name.startswith('terrain_chunk_'): out[name.split('fence_')[0]] = (mat, pos)
        return out
    conv, exe = fences('converter'), fences('exe')
    r = {'converter': len(conv), 'exe': len(exe), 'moved': 0, 'move_max': 0.0, 'height': 0, 'material': 0,
         'not_drawn': len(set(conv) - set(exe)), 'only_exe': len(set(exe) - set(conv))}
    for k in set(conv) & set(exe):
        (ma, pa), (mb, pb) = conv[k], exe[k]
        if ma != mb: r['material'] += 1
        mv = max(math.sqrt(sum((pa[i][q] - pb[i][q]) ** 2 for q in (0, 2))) + abs(pa[i][1] - pb[i][1])
                 for i in range(0, len(pa), 2))
        if mv > 1e-3: r['moved'] += 1; r['move_max'] = max(r['move_max'], mv)
        ha, hb = pa[1][1] - pa[0][1], pb[1][1] - pb[0][1]
        if abs(ha - hb) > 1e-6: r['height'] += 1
    return r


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


def shapes_report(tri_path, fam_path):
    d = open(tri_path, 'rb').read()
    sh = fam_shapes(open(fam_path, 'rb').read())
    t = tri.parse(d)
    use = {}
    for c, rec in enumerate(chunks(d)):
        for s, tid in enumerate(rec['textures']):
            use.setdefault(tid, []).append(c)
    groups = {}
    for (g, nm), (typ, w, h, _px) in sh.items():
        if typ == 0x7b: groups.setdefault(g, []).append('%s %dx%d' % (nm, w, h))
    print('%s: %d terrain texture ids in use' % (os.path.basename(tri_path), len(use)))
    for tid in sorted(use):
        mat = texture_name(tid, t['closed'])
        g, nm = mat.split('/')[1:] if not t['closed'] else (0, mat.split('/')[-1])
        have = (int(g), nm) in sh
        print('  id %3d -> %-20s %-8s %5d strips, chunks %d..%d   group: %s' % (
            tid, mat, 'ok' if have else 'MISSING', len(use[tid]), min(use[tid]), max(use[tid]),
            ', '.join(sorted(groups.get(int(g), []))[:8])))


def famdiff(a_path, b_path):
    a, b = fam_shapes(open(a_path, 'rb').read()), fam_shapes(open(b_path, 'rb').read())
    only_a, only_b = sorted(set(a) - set(b)), sorted(set(b) - set(a))
    size, pixels = [], []
    for k in sorted(set(a) & set(b)):
        if a[k][:3] != b[k][:3]: size.append((k, a[k][:3], b[k][:3]))
        elif a[k][3] != b[k][3]: pixels.append(k)
    print('part 0: %d / %d shapes; only in a: %s; only in b: %s; other type or size: %s; other pixels: %d %s' % (
        len(a), len(b), only_a or '-', only_b or '-', size or '-', len(pixels),
        ' '.join('%d/%s' % k for k in pixels)))
    return not (only_a or only_b or size)


def main(a):
    if len(a) >= 4 and a[0] == 'export':
        n, nm, tex = export(a[1], a[2], a[3], '--no-textures' not in a)
        print('%s: %d meshes, %d materials, textures %s' % (a[3], n, nm, 'embedded' if tex else 'not embedded'))
    elif len(a) >= 4 and a[0] == 'compare':
        r = compare(a[1], a[2], a[3], '--textures' in a)
        print('%s vs %s: %d / %d meshes (%d props), %d triangles compared' % (
            os.path.basename(a[1]), os.path.basename(a[3]), r['ours'], r['ref'], r['props'], r['triangles']))
        om = {}
        for k in r['omitted']: om[k.split('_', 4)[4]] = om.get(k.split('_', 4)[4], 0) + 1
        print('  %-14s %d (intended: strips the game does not draw, untextured in the reference) %s' % (
            'omitted', len(r['omitted']), ' '.join('%s %d' % kv for kv in sorted(om.items()))))
        fc = r['fences']
        print('  %-14s %d converter / %d EXE (intended, EXE rules; compared above in the converter rule): moved %d '
              '(max %.2f m), other height %d, other material %d, not drawn %d, only EXE %d' % (
                  'fences', fc['converter'], fc['exe'], fc['moved'], fc['move_max'], fc['height'], fc['material'],
                  fc['not_drawn'], fc['only_exe']))
        sp = r['split']
        print('  %-14s %d strips cut into %d far-overlap pieces, %d fences and %d props listed (intended, export '
              'only; compared above unsplit), plan area max difference %.2g m2' % (
                  'overlaps', sp['strips'], sp['pieces'], sp['fences'], sp['props'], sp['area_max']))
        up = r['unpaint']
        print('  %-14s %d listed (intended, export only: painted_shadows.json, their bright twin embedded; compared '
              'above as the FAM has them) %s' % ('painted shadow', len(up), ' '.join(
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
    elif len(a) >= 3 and a[0] == 'intrusions':
        if len(a) >= 4: es = intrusions_export(a[1], a[2], a[3])['meshes']
        else: es = track_overlaps(a[1], a[2])[1]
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
    elif len(a) >= 3 and a[0] == 'shapes':
        shapes_report(a[1], a[2])
    elif len(a) >= 3 and a[0] == 'famdiff':
        sys.exit(0 if famdiff(a[1], a[2]) else 1)
    else:
        print(__doc__)


if __name__ == '__main__':
    main(sys.argv[1:])
