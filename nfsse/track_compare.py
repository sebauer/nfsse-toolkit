"""Our track model against the glb of AndyGura's converter (the reference), used by track_glb.py (commands
`compare`, `shapes`, `famdiff`): node by node (names, material, triangle count, corners, uvs, winding, normals),
the intended differences listed (left-out strips, the EXE's fences, the overlap split, painted shadows).

Geometry only needs the standard library; --textures needs numpy and Pillow (fam).
"""
import json, os, struct

import fam
import tri
from glb_write import NODE_ROTATION, flat_mesh, read_glb
from track_glb import chunks, fam_shapes, texture_name, track_meshes, track_meshes_split
from track_overlaps import _area2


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
    """our model (terrain, props) against the reference glb, node by node; textures=True also compares the embedded
    textures pixel by pixel (needs numpy and Pillow). Returns the result dict. The fences follow the EXE's rules
    (side, column, height, texture) and the reference the converter's, so they are not compared node by node:
    r['fences'] (fence_changes) lists them by chunk and side."""
    ours, omitted = {}, []
    for name, mat, pos, uvs, tris in track_meshes(tri_path, fam_path, omitted):
        if _fence(name): continue
        p, n, u, i = flat_mesh(pos, uvs, tris)
        ours[name] = {'material': mat, 'pos': p, 'nrm': n, 'uv': u, 'idx': i}
    ref_all = read_glb(ref_path)
    ref = {k: v for k, v in ref_all.items() if not _fence(k)}
    r_fences = fence_changes(track_meshes(tri_path, fam_path), ref_all, [k for k in omitted if _fence(k)])
    omitted = [k for k in omitted if not _fence(k)]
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
    r['fences'] = r_fences
    r['split'] = overlap_changes(tri_path, fam_path)
    r['tex'] = None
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
    """the intended split of export (track_overlaps.overlaps()): {'strips': split strips, 'pieces': '_over<k>' meshes, 'fences',
    'props': listed as a whole, 'area_max': largest plan area difference (m2) of a split strip against the unsplit
    one}"""
    plan = lambda pos, tris: sum(abs(_area2([(pos[i][0], pos[i][2]) for i in t])) for t in tris)
    a = {m[0]: plan(m[2], m[4]) for m in track_meshes(tri_path, fam_path) if m[0].startswith('terrain_chunk_')}
    meshes, entries = track_meshes_split(tri_path, fam_path)
    b = {}
    for m in meshes:
        if m[0].startswith('terrain_chunk_'): b[m[0].split('_over')[0]] = b.get(m[0].split('_over')[0], 0) + plan(m[2], m[4])
    pieces = [e['name'] for e in entries if '_over' in e['name']]
    split = {p.split('_over')[0] for p in pieces}
    return {'strips': len(split), 'pieces': len(pieces), 'fences': sum('fence_' in e['name'] for e in entries),
            'props': sum(e['name'].startswith('prop_') for e in entries),
            'area_max': max([abs(a[k] - b.get(k, 0)) for k in a] + [0])}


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

def _fence(name): return name.startswith('terrain_chunk_') and 'fence_' in name


def fence_changes(meshes, ref, not_drawn):
    """our fences (EXE rule; meshes = track_meshes) against the reference glb's (converter rule), by chunk and side
    (node name 'terrain_chunk_<chunk>_<side>fence_<material>'): {'ours': n, 'ref': n, 'both': n, 'material': n
    (both, other material), 'only_ours': n, 'only_ref': n, 'not_drawn': n (ours left out, drawn_by_game)}"""
    a = {m[0].split('fence_')[0]: m[1] for m in meshes if _fence(m[0])}
    b = {k.split('fence_')[0]: v['material'] for k, v in ref.items() if _fence(k)}
    both = set(a) & set(b)
    return {'ours': len(a), 'ref': len(b), 'both': len(both), 'material': sum(a[k] != b[k] for k in both),
            'only_ours': len(set(a) - set(b)), 'only_ref': len(set(b) - set(a)), 'not_drawn': len(not_drawn)}
