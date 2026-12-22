"""Track data anomaly scan for the phantom collision (TODO.md): reads the virtual road exports
tracks/<T>/<T>_road.json (python3 toolkit/nfsse/tri.py export) and lists, per track, what in the data could push
a car: heading wraps on banked nodes (CarModel._roll_pull), the wall test of 0x40230 firing on the visible road,
barrier/verge jumps, wall type / shoulder / node mode changes, node spacing and curvature, the closed-road seam,
props whose hit box reaches the road and the sign gate 0x1c918.

    python3 toolkit/nfsse/track_anomalies.py [TR1 TR2 ...] [--out analysis] [--top 25] [--spots]

Without track names: every tracks/<T>/<T>_road.json. Writes analysis/<T>_anomalies.txt (EA-derived numbers:
analysis/ is ignored by git) and prints the ranked summary. --spots also prints the bends that match the
phantom collision reports.

Axes as TrackRoad (track_road.gd): Reloaded x = -TRI x, heading = -TRI orientation (positive = left turn),
lateral offset positive = right."""
import json, math, os, sys

ROOT = os.getcwd()                      # the folder that holds tracks/ (NFSSE Reloaded: gamedata/); run from there
ANGLE_UNIT = 2 * math.pi / 256          # game angle unit (1/256 circle)
CAR_W, CAR_L = 1.92, 4.45               # Viper: PBS width/length (sign box from the model: 1.92 x 4.52)
SIGN_W, SIGN_L = 1.92, 4.52
HALF_W = CAR_W / 2                      # 0x401d8 half extent across the road for a car aligned with the road


class Road:
    def __init__(s, path):
        d = json.load(open(path))
        s.name = d.get('_name', os.path.basename(path)); s.closed = bool(d['closed']); s.n = d['count']
        s.pos = [(-d['x'][i], d['y'][i], d['z'][i]) for i in range(s.n)]
        s.h = [-v for v in d['heading']]
        s.slope = d['slope']; s.slant = d['slant']
        s.right = [(-d['right_x'][i], d['right_y'][i], d['right_z'][i]) for i in range(s.n)]
        for k in ('verge_l', 'verge_r', 'barrier_l', 'barrier_r', 'surface_l', 'surface_r', 'fence_l', 'fence_r',
                  'mode', 'lanes_l', 'lanes_r'):
            setattr(s, k, d.get(k, [0] * s.n))
        s.props = []
        for i in range(len(d.get('prop_node', []))):
            nd = d['prop_node'][i]; p = s.pos[s.node(nd)]
            s.props.append(dict(i=i, node=nd, type=d['prop_type'][i], rot=d['prop_rotation'][i],
                                x=p[0] - d['prop_x'][i], y=p[1] + d['prop_y'][i], z=p[2] + d['prop_z'][i],
                                w=d['prop_width'][i], hgt=d['prop_height'][i]))

    def node(s, i):
        return i % s.n if s.closed else max(0, min(i, s.n - 1))

    def nsegs(s):
        return s.n if s.closed else s.n - 1

    def lateral(s, seg, x, z):
        nx, _, nz = s.pos[s.node(seg)]; h = s.h[s.node(seg)]
        return (x - nx) * -math.cos(h) + (z - nz) * math.sin(h)

    def along(s, seg, x, z):
        nx, _, nz = s.pos[s.node(seg)]; h = s.h[s.node(seg)]
        return (x - nx) * math.sin(h) + (z - nz) * math.cos(h)

    def _mid2(s, i, x, z):
        a = s.pos[s.node(i)]; b = s.pos[s.node(i + 1)]
        return ((a[0] + b[0]) / 2 - x) ** 2 + ((a[2] + b[2]) / 2 - z) ** 2

    def track_segment(s, seg, x, z):
        """0x4f534 as TrackRoad.track_segment"""
        for _ in range(s.n):
            d0 = s._mid2(seg, x, z)
            if (s.closed or seg < s.n - 2) and s._mid2(seg + 1, x, z) < d0: seg += 1
            elif (seg > 0 or s.closed) and s._mid2(seg - 1, x, z) < d0: seg -= 1
            else: break
        return seg % s.n if s.closed else seg

    def hstep(s, i):
        return (s.h[s.node(i + 1)] - s.h[s.node(i)] + math.pi) % (2 * math.pi) - math.pi

    def dist(s, i):
        a = s.pos[s.node(i)]; b = s.pos[s.node(i + 1)]
        return math.dist(a, b)

    def lane_width(s, i):
        """0x7d15c: whole metres of the right verge / right lanes, 8.8"""
        lr = s.lanes_r[i]
        return math.floor(math.floor(s.verge_r[i]) * 256 / lr) / 256 if lr > 0 else 0.0


def bends(r, thr_deg=1.2, min_total=20.0):
    """Runs of nodes whose heading step (smoothed over 5 nodes) exceeds thr_deg per node in one direction.
    Returns dicts: start, end, dir ('L'/'R'), total degrees, min radius, mean slope (deg)."""
    n = r.nsegs()
    st = [math.degrees(r.hstep(i)) for i in range(n)]
    sm = []
    for i in range(n):
        w = [st[(i + k) % n] if r.closed else st[max(0, min(n - 1, i + k))] for k in range(-2, 3)]
        sm.append(sum(w) / 5)
    out = []; i = 0
    while i < n:
        if abs(sm[i]) < thr_deg: i += 1; continue
        sg = 1 if sm[i] > 0 else -1; j = i
        while j < n and sm[j] * sg >= thr_deg: j += 1
        tot = sum(st[i:j])
        if abs(tot) >= min_total:
            rad = min((r.dist(k) / max(abs(r.hstep(k)), 1e-6)) for k in range(i, j))
            slp = sum(math.degrees(r.slope[k]) for k in range(i, j)) / (j - i)
            out.append(dict(start=i, end=j - 1, dir='L' if sg > 0 else 'R', total=tot, radius=rad, slope=slp))
        i = j
    return out


def scan(r, sample_step=0.25):
    """Returns a list of findings (score, kind, seg, text). Score: higher = more likely to push a car."""
    f = []
    n = r.nsegs()
    # --- A: heading wrap on banked nodes (CarModel._roll_pull, 0x41565): the port takes the heading step
    # unwrapped; with |roll| > 3 units a jump of ~360 degrees turns the heading by sin(roll) x v x 2pi / 128.
    for i in range(n):
        j = r.node(i + 1)
        raw = r.h[j] - r.h[i]
        if abs(raw) > math.pi:
            roll_u = abs(r.slant[i]) / ANGLE_UNIT
            q = math.floor(roll_u * 4)
            pull = math.sin(q * 2 * math.pi / 1024) * 40.0 * raw / 128.0   # at 40 m/s, radians per tick
            fires = roll_u > 3.0
            f.append((100 + abs(math.degrees(pull)) if fires else 20, 'heading-wrap', i,
                      'heading %.1f -> %.1f deg (step %.1f unwrapped), bank %.1f deg = %.1f units: %s' % (
                          math.degrees(r.h[i]), math.degrees(r.h[j]), math.degrees(raw), math.degrees(r.slant[i]),
                          roll_u, ('roll pull FIRES (|roll| > 3): heading jump %.1f deg per tick at 40 m/s in the port; '
                                   'the EXE wraps the step (emulated: verify/emu/heading_wrap.py)' % math.degrees(pull))
                          if fires else 'roll below 3 units, no pull')))
    # --- B: barrier vs verge per node
    for i in range(r.n):
        for side, b, v in (('L', r.barrier_l[i], r.verge_l[i]), ('R', r.barrier_r[i], r.verge_r[i])):
            if b - HALF_W < v:
                f.append((60 + 10 * (v - (b - HALF_W)), 'wall-in-road', i,
                          '%s wall (barrier %.2f - half car %.2f) inside the verge %.2f: the wall fires at the road edge'
                          % (side, b, HALF_W, v)))
            if b < 2.0:
                f.append((90, 'wall-near-centre', i, '%s barrier only %.2f m from the node' % (side, b)))
    # --- C/D/E: neighbour jumps and changes
    for i in range(n):
        j = r.node(i + 1)
        for k, lim, sc in (('barrier_l', 1.5, 30), ('barrier_r', 1.5, 30), ('verge_l', 1.0, 15), ('verge_r', 1.0, 15)):
            a = getattr(r, k)[i]; b = getattr(r, k)[j]
            if abs(b - a) >= lim:
                f.append((sc + 5 * abs(b - a) if b < a else sc / 2, 'jump-' + k, i,
                          '%s %.2f -> %.2f (%+.2f) at node %d -> %d' % (k, a, b, b - a, i, j)))
        for k, sc in (('fence_l', 5), ('fence_r', 5), ('surface_l', 4), ('surface_r', 4), ('mode', 3), ('lanes_l', 3), ('lanes_r', 3)):
            a = getattr(r, k)[i]; b = getattr(r, k)[j]
            if a != b:
                f.append((sc, 'change-' + k, i, '%s %d -> %d' % (k, a, b)))
        d = r.dist(i)
        if d < 5.0 or d > 7.5:
            f.append((10, 'spacing', i, 'node spacing %.2f m' % d))
        hs = math.degrees(r.hstep(i))
        if abs(hs) > 6.0 and (r.closed or i < r.n - 2):      # an open road's last node has no real heading
            f.append((10 + abs(hs), 'sharp-step', i, 'heading step %.1f deg over %.2f m' % (hs, d)))
        ss = math.degrees(r.slope[j] - r.slope[i])
        if abs(ss) > 4.0:
            f.append((8 + abs(ss), 'slope-step', i, 'slope step %.1f deg' % ss))
    # --- F: seam of a closed road
    if r.closed:
        i = r.n - 1
        f.append((1, 'seam', i, 'seam %d -> 0: spacing %.2f m, heading step %.1f deg, barrier L %.2f/%.2f R %.2f/%.2f, '
                  'verge L %.2f/%.2f R %.2f/%.2f' % (i, r.dist(i), math.degrees(r.hstep(i)), r.barrier_l[i], r.barrier_l[0],
                                                     r.barrier_r[i], r.barrier_r[0], r.verge_l[i], r.verge_l[0], r.verge_r[i], r.verge_r[0])))
    # --- G: the wall test of 0x40230 (against the node of the tracked segment only) sampled over the visible
    # road between two nodes: a point inside the interpolated verges where the wall would fire = phantom wall.
    # Also the smallest gap between the wall and the verge seen from the road (how close the wall comes).
    for i in range(n):
        a = r.pos[r.node(i)]; b = r.pos[r.node(i + 1)]
        ra = r.right[r.node(i)]; rb = r.right[r.node(i + 1)]
        hits = []; mingap = 1e9
        for ti in range(10):
            t = ti / 10
            cx = a[0] + (b[0] - a[0]) * t; cz = a[2] + (b[2] - a[2]) * t
            rx = ra[0] + (rb[0] - ra[0]) * t; rz = ra[2] + (rb[2] - ra[2]) * t
            ln = math.hypot(rx, rz) or 1; rx /= ln; rz /= ln
            vl = r.verge_l[r.node(i)] + (r.verge_l[r.node(i + 1)] - r.verge_l[r.node(i)]) * t
            vr = r.verge_r[r.node(i)] + (r.verge_r[r.node(i + 1)] - r.verge_r[r.node(i)]) * t
            u = -vl
            while u <= vr + 1e-6:
                x = cx + rx * u; z = cz + rz * u
                sg = r.track_segment(i, x, z); nd = r.node(sg)
                lat = r.lateral(sg, x, z)
                deep = u > -vl + 0.05 and u < vr - 0.05       # clearly on the road, not on the verge line itself
                if deep and lat < -r.verge_l[nd] and lat < HALF_W - r.barrier_l[nd]: hits.append((t, u, sg, lat, 'L'))
                elif deep and lat > r.verge_r[nd] and lat > r.barrier_r[nd] - HALF_W: hits.append((t, u, sg, lat, 'R'))
                mingap = min(mingap, (r.barrier_l[nd] - HALF_W) + min(lat, 0) if u < 0 else (r.barrier_r[nd] - HALF_W) - max(lat, 0))
                u += sample_step
        if hits:
            worst = max(hits, key=lambda h: (r.verge_l if h[4] == 'L' else r.verge_r)[r.node(i)] - abs(h[1]))
            inner = max((r.verge_l if worst[4] == 'L' else r.verge_r)[r.node(i)] - abs(worst[1]), 0.0)
            f.append((70 + 20 * inner, 'phantom-wall', i,
                      '%d sample points on the visible road fire the %s wall (deepest %.2f m inside the verge: t %.1f, '
                      'offset %.2f, tracked segment %d, lateral there %.2f)' % (len(hits), worst[4], inner, worst[0], worst[1], worst[2], worst[3])))
        elif mingap < 0.5:
            f.append((25, 'wall-close', i, 'the wall comes within %.2f m of the visible road edge' % mingap))
    # --- H: props whose hit zone (the car's rectangle around the prop point) reaches the road; sign gate
    for p in r.props:
        nd = r.node(p['node'])
        lat = r.lateral(nd, p['x'], p['z']); al = r.along(nd, p['x'], p['z'])
        inside = -r.barrier_l[nd] < lat < r.barrier_r[nd]
        edge = r.verge_r[nd] if lat >= 0 else r.verge_l[nd]
        reach = abs(lat) - SIGN_W / 2          # nearest car centre offset that still hits (car aligned)
        lw = r.lane_width(nd)
        gate_r = r.lanes_r[nd] * lw; gate_l = r.lanes_l[nd] * lw
        gate_ok = lat + SIGN_W / 2 > gate_r or lat - SIGN_W / 2 < -gate_l   # a hitting car centre can be past the gate
        if inside and reach < edge:
            f.append((30 + 10 * (edge - reach) if gate_ok else 12, 'prop-on-road', nd,
                      'prop %d type %d (%.1f x %.1f m) at lateral %.2f, along %.2f: a car centred %.2f m from the node '
                      'hits it, verge %.2f; sign gate %s (lanes %d/%d x %.2f m); hit = sound slot 33 + knocked over, '
                      'no force on the car' % (p['i'], p['type'], p['w'], p['hgt'], lat, al, reach, edge,
                                               'open' if gate_ok else 'closed', r.lanes_l[nd], r.lanes_r[nd], lw)))
        elif inside:
            f.append((6, 'prop-inside-barrier', nd, 'prop %d type %d at lateral %.2f (verge %.2f, barrier %.2f/%.2f)' % (
                p['i'], p['type'], lat, edge, r.barrier_l[nd], r.barrier_r[nd])))
        if abs(p['y'] - r.pos[nd][1]) > 30:
            f.append((2, 'prop-odd-height', nd, 'prop %d type %d is %.1f m above its node (height is ignored by the hit test)' % (
                p['i'], p['type'], p['y'] - r.pos[nd][1])))
        if abs(al) > 12:
            f.append((3, 'prop-far-along', nd, 'prop %d is %.1f m along from its node (the test uses only the car node\'s list)' % (p['i'], al)))
    # sign gate opening inside the visible road
    for i in range(r.n):
        lw = r.lane_width(i)
        gr = r.lanes_r[i] * lw; gl = r.lanes_l[i] * lw
        if gr < r.verge_r[i] - 1.5 or gl < r.verge_l[i] - 1.5:
            f.append((8 if (gr == 0 or gl == 0) else 4, 'sign-gate-in-road', i,
                      'sign gate at -%.2f / +%.2f m, verges %.2f / %.2f (lanes %d/%d, lane width %.2f)' % (
                          gl, gr, r.verge_l[i], r.verge_r[i], r.lanes_l[i], r.lanes_r[i], lw)))
    return f


def summary(r, f):
    kinds = {}
    for sc, k, seg, _ in f: kinds.setdefault(k, []).append(seg)
    return kinds


def segs_str(l, m=12):
    l = sorted(set(l))
    # compress runs
    out = []; i = 0
    while i < len(l):
        j = i
        while j + 1 < len(l) and l[j + 1] == l[j] + 1: j += 1
        out.append(str(l[i]) if i == j else '%d-%d' % (l[i], l[j])); i = j + 1
    return ', '.join(out[:m]) + (' ...' if len(out) > m else '')


SPOTS = {
    'TR1': 'last right-hand bend near the end of the lap, before the first arch, inside of the bend',
    'TR2': 'tight left-hand bend on a descent, outside of the bend (left half of the map)',
    'TR3': 'at the church (road centre) and the last right-hand bend before start/finish (forest)',
    'TR4': 'fast left-hand bend at night, right edge with a guard rail',
}


def main(a):
    out = 'analysis'; top = 25; spots = '--spots' in a; names = []
    i = 0
    while i < len(a):
        if a[i] == '--out': out = a[i + 1]; i += 2; continue
        if a[i] == '--top': top = int(a[i + 1]); i += 2; continue
        if not a[i].startswith('--'): names.append(a[i])
        i += 1
    tdir = os.path.join(ROOT, 'tracks')
    if not names:
        names = sorted(t for t in os.listdir(tdir) if os.path.exists(os.path.join(tdir, t, '%s_road.json' % t)))
    outdir = os.path.join(ROOT, out); os.makedirs(outdir, exist_ok=True)
    table = []
    for t in names:
        r = Road(os.path.join(tdir, t, '%s_road.json' % t))
        f = scan(r)
        f.sort(key=lambda x: -x[0])
        bl = bends(r)
        with open(os.path.join(outdir, '%s_anomalies.txt' % t), 'w') as fh:
            fh.write('%s: %s, %d nodes, %d props\n' % (t, 'closed' if r.closed else 'open', r.n, len(r.props)))
            fh.write('bends (smoothed heading step > 1.2 deg/node, >= 20 deg; L/R = driver view):\n')
            for b in bl:
                fh.write('  %4d-%4d %s %6.1f deg, min radius %5.1f m, mean slope %+5.1f deg\n' % (
                    b['start'], b['end'], b['dir'], b['total'], b['radius'], b['slope']))
            for sc, k, seg, txt in f:
                fh.write('%6.1f %-20s seg %4d  %s\n' % (sc, k, seg, txt))
        kinds = summary(r, f)
        table.append((t, r, kinds))
        print('=== %s (%s, %d nodes, %d props) -> %s/%s_anomalies.txt' % (t, 'circuit' if r.closed else 'open road', r.n, len(r.props), out, t))
        for sc, k, seg, txt in f[:top]:
            if sc < 20: break
            print('  %6.1f %-18s seg %4d  %s' % (sc, k, seg, txt))
        if spots and t in SPOTS:
            print('  report: %s' % SPOTS[t])
            for b in bl:
                wr = [s for sc, k, s, _ in f if k == 'heading-wrap' and sc >= 100 and b['start'] - 6 <= s <= b['end'] + 6]
                print('    bend %4d-%4d %s %6.1f deg r_min %5.1f m slope %+5.1f%s' % (
                    b['start'], b['end'], b['dir'], b['total'], b['radius'], b['slope'],
                    '   <- banked heading wrap at seg %s' % wr if wr else ''))
    print('\n=== findings per kind (all scores; details in analysis/<T>_anomalies.txt)')
    kinds_all = ['heading-wrap', 'phantom-wall', 'wall-in-road', 'wall-near-centre', 'wall-close', 'jump-barrier_l', 'jump-barrier_r',
                 'jump-verge_l', 'jump-verge_r', 'prop-on-road', 'sign-gate-in-road', 'sharp-step', 'spacing']
    print('%-5s ' % 'track' + ' '.join('%9s' % k[:9] for k in kinds_all))
    for t, r, kinds in table:
        print('%-5s ' % t + ' '.join('%9d' % len(kinds.get(k, [])) for k in kinds_all))
    print('\nbanked heading wraps (roll pull fires) per track:')
    for t, r, kinds in table:
        f = [s for s in kinds.get('heading-wrap', [])]
        fires = [s for s in f if abs(r.slant[s]) / ANGLE_UNIT > 3.0]
        print('  %-5s wraps at %s; banked (fires): %s' % (t, segs_str(f) or '-', segs_str(fires) or '-'))


if __name__ == '__main__':
    main(sys.argv[1:])
