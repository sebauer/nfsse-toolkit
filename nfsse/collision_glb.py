"""Collision data of a track as a glb to lay over the converter's track glb (Blender or Godot): what the car physics
sees, drawn as the physics uses it (every segment in the frame of its own node, as 0x40230 tests it).

    python3 toolkit/nfsse/collision_glb.py [TR1 TR2 ...] [--out analysis]     -> analysis/<T>_collision.glb

Contents (node names; materials by colour):
  barrier_<L|R>_fence<t>  vertical ribbons, 1 m high, at the barrier distance (node +2/+3) per segment, straight
                          along the node's heading (orange = wall type 0, the crash-sound wall; yellow = others)
  wall_<L|R>              flat strips where the car's centre is stopped (barrier - half car width 0.96 m)
  verge_<L|R>             flat white strips at the verge (road edge, node +0/+1)
  centre_mode<m>          the node line, 0.5 m wide, coloured by node mode (node +7)
  seg_<n>                 empties every 10 nodes at the node (segment numbers as in the HUD / TrackRoad)
  prop_<i>_hit            the sign hit zone (car centre positions that knock prop i over: the car's 1.92 x 4.52 m
                          rectangle, aligned with the road), red inside the barriers, grey outside (unreachable);
                          glTF extras (Blender: custom properties) hold index, node, type, lateral
  WRAP_<seg>_bank<deg>    magenta poles at nodes where the heading wraps -180/180 on a banked node (> 3 units):
                          the phantom collision of TODO.md (CarModel._roll_pull)
Coordinates: as the converter's glb after its node rotation: (-z, y, -x) of the TRI coordinates, metres
(Reloaded turns both by +90 degrees about y, main.gd). In Blender: import both glbs with the defaults; they line up.
Output holds EA-derived geometry: keep it in an ignored folder."""
import json, math, os, struct, sys

ROOT = os.getcwd()                      # the folder that holds tracks/ (NFSSE Reloaded: gamedata/); run from there
HALF_W = 0.96
BOX_W, BOX_L, BOX_H = 1.92, 4.52, 2.0
ANGLE_UNIT = 2 * math.pi / 256
MODE_COLOURS = [(0.6, 0.6, 0.6), (0.2, 0.5, 1.0), (0.1, 0.8, 0.3), (0.9, 0.9, 0.2), (0.9, 0.4, 0.1),
                (0.7, 0.2, 0.9), (0.2, 0.9, 0.9), (1.0, 0.5, 0.7), (0.5, 0.3, 0.1), (1.0, 1.0, 1.0)]


def glb_xyz(x, y, z):
    return (-z, y, -x)


class Glb:
    def __init__(s):
        s.buf = bytearray(); s.views = []; s.acc = []; s.meshes = []; s.nodes = []; s.mats = []; s.matidx = {}

    def mat(s, name, rgb, alpha=1.0):
        if name not in s.matidx:
            m = {'name': name, 'pbrMetallicRoughness': {'baseColorFactor': [rgb[0], rgb[1], rgb[2], alpha],
                                                        'metallicFactor': 0.0, 'roughnessFactor': 1.0},
                 'doubleSided': True}
            if alpha < 1.0: m['alphaMode'] = 'BLEND'
            s.matidx[name] = len(s.mats); s.mats.append(m)
        return s.matidx[name]

    def _view(s, data, target):
        while len(s.buf) % 4: s.buf.append(0)
        s.views.append({'buffer': 0, 'byteOffset': len(s.buf), 'byteLength': len(data), 'target': target})
        s.buf += data
        return len(s.views) - 1

    def mesh(s, name, pos, idx, mat):
        if not idx: return None
        pv = s._view(struct.pack('<%df' % (len(pos) * 3), *[c for p in pos for c in p]), 34962)
        mn = [min(p[k] for p in pos) for k in range(3)]; mx = [max(p[k] for p in pos) for k in range(3)]
        s.acc.append({'bufferView': pv, 'componentType': 5126, 'count': len(pos), 'type': 'VEC3', 'min': mn, 'max': mx})
        pa = len(s.acc) - 1
        iv = s._view(struct.pack('<%dI' % len(idx), *idx), 34963)
        s.acc.append({'bufferView': iv, 'componentType': 5125, 'count': len(idx), 'type': 'SCALAR'})
        s.meshes.append({'name': name, 'primitives': [{'attributes': {'POSITION': pa}, 'indices': len(s.acc) - 1, 'material': mat}]})
        return len(s.meshes) - 1

    def node(s, name, mesh=None, t=None, r=None, sc=None, extras=None):
        n = {'name': name}
        if mesh is not None: n['mesh'] = mesh
        if t: n['translation'] = list(t)
        if r: n['rotation'] = list(r)
        if sc: n['scale'] = list(sc)
        if extras: n['extras'] = extras
        s.nodes.append(n)

    def write(s, path):
        g = {'asset': {'version': '2.0', 'generator': 'nfsse-toolkit collision_glb.py'},
             'scene': 0, 'scenes': [{'name': 'collision', 'nodes': list(range(len(s.nodes)))}],
             'nodes': s.nodes, 'meshes': s.meshes, 'materials': s.mats, 'accessors': s.acc, 'bufferViews': s.views,
             'buffers': [{'byteLength': len(s.buf)}]}
        js = json.dumps(g, separators=(',', ':')).encode()
        while len(js) % 4: js += b' '
        while len(s.buf) % 4: s.buf.append(0)
        out = struct.pack('<III', 0x46546C67, 2, 12 + 8 + len(js) + 8 + len(s.buf))
        out += struct.pack('<II', len(js), 0x4E4F534A) + js + struct.pack('<II', len(s.buf), 0x004E4942) + bytes(s.buf)
        open(path, 'wb').write(out)


class Strips:
    """Collects quads into one mesh."""
    def __init__(s): s.pos = []; s.idx = []

    def quad(s, a, b, c, d):
        k = len(s.pos); s.pos += [a, b, c, d]; s.idx += [k, k + 1, k + 2, k, k + 2, k + 3]


def build(t, out):
    d = json.load(open(os.path.join(ROOT, 'tracks', t, '%s_road.json' % t)))
    n = d['count']; closed = d['closed']
    X, Y, Z, H = d['x'], d['y'], d['z'], d['heading']
    RX, RY, RZ = d['right_x'], d['right_y'], d['right_z']
    nd = lambda i: i % n if closed else max(0, min(i, n - 1))
    g = Glb()

    def frame(i):
        h = H[i]
        f = (math.sin(h), math.cos(h)); r = (math.cos(h), -math.sin(h))   # TRI x, z
        rxz = math.hypot(RX[i], RZ[i]) or 1.0
        bank = RY[i] / rxz                                                  # height per metre to the right
        return f, r, bank

    def pt(i, along, lat, up=0.0, j=None):
        """point of segment i's node frame: `along` metres ahead, `lat` right; height from node i (and j at the end)"""
        f, r, bank = frame(i)
        x = X[i] + f[0] * along + r[0] * lat; z = Z[i] + f[1] * along + r[1] * lat
        y0 = Y[i] + bank * lat
        if j is not None:
            fj, rj, bj = frame(j); y0 = Y[j] + bj * lat
        return glb_xyz(x, y0 + up, z)

    segs = n if closed else n - 1
    barrier = {}; wall = {'L': Strips(), 'R': Strips()}; verge = {'L': Strips(), 'R': Strips()}; centre = {}
    for i in range(segs):
        j = nd(i + 1)
        f, r, _ = frame(i)
        L = (X[j] - X[i]) * f[0] + (Z[j] - Z[i]) * f[1]        # length along the node's heading
        for side, sg, b, v, fence in (('L', -1, d['barrier_l'][i], d['verge_l'][i], d['fence_l'][i]),
                                      ('R', 1, d['barrier_r'][i], d['verge_r'][i], d['fence_r'][i])):
            key = (side, fence)
            if key not in barrier: barrier[key] = Strips()
            barrier[key].quad(pt(i, 0, sg * b), pt(i, L, sg * b, 0, j), pt(i, L, sg * b, 1.0, j), pt(i, 0, sg * b, 1.0))
            w = sg * (b - HALF_W)
            wall[side].quad(pt(i, 0, w - 0.1, 0.06), pt(i, L, w - 0.1, 0.06, j), pt(i, L, w + 0.1, 0.06, j), pt(i, 0, w + 0.1, 0.06))
            vv = sg * v
            verge[side].quad(pt(i, 0, vv - 0.1, 0.05), pt(i, L, vv - 0.1, 0.05, j), pt(i, L, vv + 0.1, 0.05, j), pt(i, 0, vv + 0.1, 0.05))
        m = d['mode'][i]
        if m not in centre: centre[m] = Strips()
        centre[m].quad(pt(i, 0, -0.25, 0.05), pt(i, L, -0.25, 0.05, j), pt(i, L, 0.25, 0.05, j), pt(i, 0, 0.25, 0.05))
    for (side, fence), st in sorted(barrier.items()):
        mi = g.mat('fence0_hard' if fence == 0 else 'fence%d' % fence, (1.0, 0.45, 0.0) if fence == 0 else (1.0, 0.85, 0.1))
        g.node('barrier_%s_fence%d' % (side, fence), g.mesh('barrier_%s_fence%d' % (side, fence), st.pos, st.idx, mi))
    for side in 'LR':
        g.node('wall_%s' % side, g.mesh('wall_%s' % side, wall[side].pos, wall[side].idx, g.mat('wall_limit', (0.9, 0.1, 0.1))))
        g.node('verge_%s' % side, g.mesh('verge_%s' % side, verge[side].pos, verge[side].idx, g.mat('verge', (1.0, 1.0, 1.0))))
    for m, st in sorted(centre.items()):
        g.node('centre_mode%d' % m, g.mesh('centre_mode%d' % m, st.pos, st.idx, g.mat('mode%d' % m, MODE_COLOURS[m % len(MODE_COLOURS)])))
    for i in range(0, n, 10):
        g.node('seg_%04d' % i, t=glb_xyz(X[i], Y[i] + 2.0, Z[i]))
    # unit cube (-0.5..0.5), y 0..1
    cp = [(x, y, z) for x in (-0.5, 0.5) for y in (0.0, 1.0) for z in (-0.5, 0.5)]
    ci = [0, 1, 3, 0, 3, 2, 4, 6, 7, 4, 7, 5, 0, 4, 5, 0, 5, 1, 2, 3, 7, 2, 7, 6, 0, 2, 6, 0, 6, 4, 1, 5, 7, 1, 7, 3]
    red = g.mesh('hitbox_inside', cp, ci, g.mat('prop_hit_inside', (1.0, 0.0, 0.0), 0.5))
    grey = g.mesh('hitbox_outside', cp, ci, g.mat('prop_hit_outside', (0.4, 0.4, 0.4), 0.3))
    pole = g.mesh('wrap_pole', cp, ci, g.mat('heading_wrap', (1.0, 0.0, 1.0)))
    for k in range(len(d.get('prop_node', []))):
        i = nd(d['prop_node'][k])
        px = X[i] + d['prop_x'][k]; py = Y[i] + d['prop_y'][k]; pz = Z[i] + d['prop_z'][k]
        f, r, _ = frame(i)
        lat = (px - X[i]) * r[0] + (pz - Z[i]) * r[1]
        inside = -d['barrier_l'][i] < lat < d['barrier_r'][i]
        a = math.atan2(-math.cos(H[i]), -math.sin(H[i]))      # local z -> road forward in glb axes
        g.node('prop_%d_hit' % k, red if inside else grey, t=glb_xyz(px, py, pz), r=(0, math.sin(a / 2), 0, math.cos(a / 2)),
               sc=(BOX_W, BOX_H, BOX_L), extras={'prop': k, 'node': d['prop_node'][k], 'type': d['prop_type'][k],
                                                  'lateral': round(lat, 2), 'inside_barriers': inside})
    for i in range(segs):
        j = nd(i + 1)
        if abs(H[j] - H[i]) > math.pi and abs(d['slant'][i]) / ANGLE_UNIT > 3.0:
            g.node('WRAP_%d_bank%.0f' % (i, math.degrees(d['slant'][i])), pole, t=glb_xyz(X[i], Y[i], Z[i]), sc=(1.0, 25.0, 1.0),
                   extras={'segment': i, 'heading_from': math.degrees(H[i]), 'heading_to': math.degrees(H[j])})
    os.makedirs(out, exist_ok=True)
    gi = os.path.join(out, '.gdignore')          # keep Godot from importing the exports
    if not os.path.exists(gi): open(gi, 'w').close()
    path = os.path.join(out, '%s_collision.glb' % t)
    g.write(path)
    return path


def main(a):
    out = os.path.join(ROOT, 'analysis'); names = []
    i = 0
    while i < len(a):
        if a[i] == '--out': out = os.path.abspath(a[i + 1]); i += 2; continue
        names.append(a[i]); i += 1
    tdir = os.path.join(ROOT, 'tracks')
    if not names:
        names = sorted(t for t in os.listdir(tdir) if os.path.exists(os.path.join(tdir, t, '%s_road.json' % t)))
    for t in names:
        p = build(t, out)
        print('%s -> %s (%d kB)' % (t, os.path.relpath(p, ROOT), os.path.getsize(p) // 1024))


if __name__ == '__main__':
    main(sys.argv[1:])
