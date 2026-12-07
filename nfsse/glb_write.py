"""glb writer and reader of the track exporter (track_glb.py): flat-shaded meshes with one node each, written in the
layout of the glb that AndyGura's converter (OBJ) and Blender (glTF export) made, and a small reader for any glb
(compare against that reference: track_compare.py).

Parts of this file are derived from AndyGura's nfs-resources-converter, https://github.com/AndyGura/nfs-resources-converter
(Apache License 2.0, LICENSES/Apache-2.0.txt; read at commit 28381ed): the axis and texture coordinate rules of that pipeline (node rotation, mesh
axes, the uv of the OBJ round trip, Blender's flat-shading vertex split) are reproduced here; rewritten for the
standard library. The rest of the toolkit's MIT licence applies to our own parts.

Standard library only. Output holds EA-derived data when fed with it: keep it out of any repository.
"""
import json, math, struct

# node rotation of the converter's glb (Blender: OBJ imported Forward X / Up Z, exported +Y up), float32 values
NODE_ROTATION = [0, 0.7071067094802856, 0, 0.7071068286895752]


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
