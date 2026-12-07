"""Track model exporter (terrain): TRI terrain chunks + FAM -> glb, laid out like the track glb made with AndyGura's
converter (nfs-resources-converter / tailslab, OBJ) and Blender (glTF export), so that NFSSE Reloaded can load
either. Own implementation from the format (docs/FORMATS.md "TRI track files", "Terrain chunks"); the converter
(Apache-2.0) was read to learn its naming and geometry rules, which are reproduced here, quirks included.

  python3 track_glb.py export  <track.TRI> <track.FAM> <out.glb> [--no-textures]
                                   terrain strips (and fences) as glb; textures embedded when numpy and Pillow are
                                   available (fam.textures), else materials without a texture
  python3 track_glb.py compare <track.TRI> <reference.glb>
                                   our terrain against the converter's glb, mesh by mesh: names, material, triangle
                                   count, corner positions, UVs, winding, normals; exit 1 on a difference
  python3 track_glb.py shapes  <track.TRI> <track.FAM>
                                   the terrain materials against the FAM's part 0 shapes (which ones do not exist)
  python3 track_glb.py famdiff <a.FAM> <b.FAM>
                                   part 0 shape names, sizes and pixels of two families (e.g. ETRACKFM vs GTRACKFM)

Geometry only needs the standard library. Output holds EA-derived data: keep it out of any repository.

glb layout (as the converter + Blender): one node and one mesh per strip, both named
terrain_chunk_<chunk>_<strip>_background/<group>/<shape> (fences terrain_chunk_<chunk>_<left|right>fence_<material>),
material background/<group>/<shape>, flat normals, every node rotated +90 degrees about y. Mesh vertices are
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


def fence_material(track, fence_tid, closed):
    if closed: return 'background/0/GA00' if track in ('TR3', 'TR4', 'TR5') else 'background/0/ga00'
    if track == 'AL1' and fence_tid == 16: fence_tid *= 3     # converter special case
    return texture_name(fence_tid, closed)


def fence_height(track):
    """fence height in metres: fixed per track in the converter (not read from the data)"""
    return {'TR1': 1, 'TR3': 1, 'AL1': 2, 'TR2': 2, 'TR6': 2, 'TR7': 1.5}.get(track, 1)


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


def _strip_meshes(c, chunk, nxt, closed, track):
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
    f = chunk.rec['fence']
    if f & 0x3f or f & 0xc0:
        mat = fence_material(track, f & 0x3f, closed)
        h = fence_height(track)
        sides = []
        if f & 0x80: sides.append(('left', 2 if track == 'TR3' else 3))
        if f & 0x40: sides.append(('right', 7))
        fm = [list(r) for r in chunk.matrix]
        if nxt is not None: fm = [nxt.matrix[-1]] + fm
        for side, k in sides:
            pos = []
            for r in range(len(fm)):
                p = fm[r][k]
                if track == 'TR7':      # converter: 0.2 m towards the road (z-fighting with TR7's walls)
                    q = fm[r][k + 1 if k < 5 else k - 1]
                    w = 0.2 / _dist(q, p)
                    p = tuple(p[a] * (1 - w) + q[a] * w for a in range(3))
                pos += [p, (p[0], p[1] + h, p[2])]
            tris = []
            for r in range(len(fm) - 1):
                tris += [(r * 2, r * 2 + 1, r * 2 + 3), (r * 2 + 2, r * 2, r * 2 + 3)]
            uvs = [(x // 2, 0 if x % 2 else 1) for x in range(len(pos))]
            out.append(('terrain_chunk_%d_%sfence_%s' % (c, side, mat), mat, pos, uvs, tris))
    return out


def terrain(d, track):
    """all terrain meshes of a TRI: [(name, material, positions (TRI x, y, z), uvs, triangles)]"""
    t = tri.parse(d)
    recs = chunks(d)
    nodes = t['nodes']
    cs = [Chunk(r, nodes[4 * i:4 * i + 4]) for i, r in enumerate(recs)]
    out = []
    for i, ch in enumerate(cs):
        nxt = cs[i + 1] if i + 1 < len(cs) else (cs[0] if t['closed'] else None)
        out += _strip_meshes(i, ch, nxt, t['closed'], track)
    return out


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
    order = sorted(keys, key=lambda k: (k[0], keys[k]))      # Blender writes vertices in source order
    remap = {keys[k]: j for j, k in enumerate(order)}
    return ([loc[k[0]] for k in order], [k[1] for k in order], [k[2] for k in order], [remap[i] for i in index])


class Glb:
    def __init__(s):
        s.buf = bytearray(); s.views = []; s.acc = []; s.meshes = []; s.nodes = []
        s.mats = []; s.matidx = {}; s.images = []; s.textures = []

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
                s.images.append({'bufferView': s._view(png), 'mimeType': 'image/png', 'name': image_name or name})
                s.textures.append({'sampler': 0, 'source': len(s.images) - 1})
                m['pbrMetallicRoughness']['baseColorTexture'] = {'index': len(s.textures) - 1}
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


def track_name(path):
    return os.path.basename(path).split('.')[0].upper()[:3]


def _pngs(fam_bytes):
    """{material: PNG bytes} of the FAM's textures (needs numpy and Pillow), or None"""
    try:
        import io
        import fam
        from PIL import Image
    except ImportError:
        return None
    out = {}
    for k, (a, _src) in fam.textures(fam_bytes).items():
        b = io.BytesIO(); Image.fromarray(a).save(b, 'PNG'); out[k] = b.getvalue()
    return out


def export(tri_path, fam_path, out_path, textures=True):
    d = open(tri_path, 'rb').read()
    meshes = terrain(d, track_name(tri_path))
    pngs = _pngs(open(fam_path, 'rb').read()) if textures and fam_path else None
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


def compare(tri_path, ref_path, verbose=True):
    """our terrain against the reference glb's terrain nodes; returns the result dict"""
    d = open(tri_path, 'rb').read()
    ours = {}
    for name, mat, pos, uvs, tris in terrain(d, track_name(tri_path)):
        p, n, u, i = flat_mesh(pos, uvs, tris)
        ours[name] = {'material': mat, 'pos': p, 'nrm': n, 'uv': u, 'idx': i}
    ref = {k: v for k, v in read_glb(ref_path).items() if k.startswith('terrain_chunk_')}
    r = {'ours': len(ours), 'ref': len(ref), 'only_ours': sorted(set(ours) - set(ref)),
         'only_ref': sorted(set(ref) - set(ours)), 'mesh_name': [], 'material': [], 'rotation': [], 'tri_count': [],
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
    r['ok'] = not (r['only_ours'] or r['only_ref'] or r['mesh_name'] or r['material'] or r['rotation'] or
                   r['tri_count'] or r['winding'] or r['pos_max'] > 0 or r['uv_max'] > 0)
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
    elif len(a) >= 3 and a[0] == 'compare':
        r = compare(a[1], a[2])
        print('%s vs %s: %d / %d terrain meshes, %d triangles compared' % (
            os.path.basename(a[1]), os.path.basename(a[2]), r['ours'], r['ref'], r['triangles']))
        for k in ('only_ours', 'only_ref', 'mesh_name', 'material', 'rotation', 'tri_count', 'winding'):
            print('  %-14s %d %s' % (k, len(r[k]), r[k][:5] if r[k] else ''))
        print('  position max deviation %.3g m (%s)' % (r['pos_max'], r['pos_where']))
        print('  uv max deviation       %.3g (%s)' % (r['uv_max'], r['uv_where']))
        print('  normal max deviation   %.3g' % r['nrm_max'])
        print('  triangles with rotated corner order %d, meshes with another vertex count %d' % (
            r['rotated_corners'], r['vertex_count_differs']))
        print('  ->', 'IDENTICAL' if r['ok'] else 'DIFFERENT')
        sys.exit(0 if r['ok'] else 1)
    elif len(a) >= 3 and a[0] == 'shapes':
        shapes_report(a[1], a[2])
    elif len(a) >= 3 and a[0] == 'famdiff':
        sys.exit(0 if famdiff(a[1], a[2]) else 1)
    else:
        print(__doc__)


if __name__ == '__main__':
    main(sys.argv[1:])
