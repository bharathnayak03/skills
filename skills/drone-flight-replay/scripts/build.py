"""Turn replay.json + telemetry + map into public/data/*.json.   usage: build.py <project>"""
import sys
from common import *

proj = Path(sys.argv[1]); cfg = load_cfg(proj); C = cfg['clips']; M = proj/'work/map'; BB = cfg.get('bbox') or sys.exit('Run fetch_map.py first')
bad = [c['video'] for c in C if c['north_offset'] is None or c['f_ratio'] is None]
if bad: raise SystemExit(f'Calibrate first; missing north_offset or f_ratio: {bad}')
LA0, LO0 = (BB[0]+BB[2])/2, (BB[1]+BB[3])/2; KE, KN = 111320*math.cos(math.radians(LA0)), 110574
X = lambda lo: (lo-LO0)*KE
Z = lambda la: -(la-LA0)*KN
# terrain: smoothed because the source includes roofs and trees
n = 2**13; T = sorted(tuple(map(int, p.stem.split('_')[1:])) for p in M.glob('t_*.png')); xs, ys = sorted({t[0] for t in T}), sorted({t[1] for t in T})
def tile(x, y):
    a = np.frombuffer(run(['ffmpeg', '-v', 'error', '-i', M/f't_{x}_{y}.png', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-']), np.uint8).reshape(256, 256, 3).astype(float)
    return a[..., 0]*256 + a[..., 1] + a[..., 2]/256 - 32768
dem = np.vstack([np.hstack([tile(x, y) for x in xs]) for y in ys]); dem = np.apply_along_axis(smooth, 0, np.apply_along_axis(smooth, 1, dem, 9), 9)
def elev(la, lo):
    x = min(max(((lo+180)/360*n - xs[0])*256 - .5, 0), dem.shape[1]-1.01); y = min(max(((1-math.asinh(math.tan(math.radians(la)))/math.pi)/2*n - ys[0])*256 - .5, 0), dem.shape[0]-1.01)
    i, j = int(x), int(y); u, v = x-i, y-j; return float((dem[j, i]*(1-u) + dem[j, i+1]*u)*(1-v) + (dem[j+1, i]*(1-u) + dem[j+1, i+1]*u)*v)
BASE = elev(LA0, LO0); G = 128
terrain = dict(nx=G, ny=G, x0=X(BB[1]), x1=X(BB[3]), z0=Z(BB[2]), z1=Z(BB[0]), h=[round(elev(BB[2]+(BB[0]-BB[2])*j/G, BB[1]+(BB[3]-BB[1])*i/G) - BASE, 2) for j in range(G+1) for i in range(G+1)])
# map
ring = lambda g: [v for p in g for v in (round(X(p['lon']), 1), round(Z(p['lat']), 1))]
def rings(e):
    if 'geometry' in e: return [e['geometry']]
    ms = [list(m['geometry']) for m in e.get('members', []) if m.get('role') == 'outer' and m.get('geometry')]; out = []
    while ms:                                             # stitch multipolygon pieces into closed rings
        r = ms.pop(0); go = True
        while go and r[0] != r[-1]:
            go = False
            for i, m in enumerate(ms):
                if m[0] == r[-1]: r += m[1:]
                elif m[-1] == r[-1]: r += m[::-1][1:]
                else: continue
                ms.pop(i); go = True; break
        out.append(r)
    return out
ROAD = dict(motorway=16, trunk=15, primary=13, secondary=11, tertiary=9, residential=6, unclassified=6, living_street=5, service=4)
Bd, roads, water, green, tagged = [], [], [], [], 0
for e in json.loads((M/'osm.json').read_text())['elements']:
    t = e.get('tags', {})
    for g in rings(e):
        if 'building' in t:
            r = ring(g[:-1] if g[0] == g[-1] else g); a, b = r[::2], r[1::2]
            if len(a) < 3: continue
            area = abs(sum(a[i-1]*b[i] - a[i]*b[i-1] for i in range(len(a))))/2
            if area < 8: continue
            m = re.match(r'[\d.]+', t.get('height', '')); l = re.match(r'[\d.]+', t.get('building:levels', ''))
            try: H = float(m[0]) if m else float(l[0])*3.1 + .6 if l else 0
            except ValueError: H = 0
            if H > 0: tagged += 1
            else:
                s = (e['id']*2654435761 % 2**32)/2**32; H = 3.4 if area < 35 else 6.8 + s*6.2 if area < 900 else 8 + s*5   # guess: 2-4 floors
            Bd.append([round(H, 1), round(elev(sum(p['lat'] for p in g)/len(g), sum(p['lon'] for p in g)/len(g)) - BASE, 1), r])
        elif t.get('highway') in ROAD: roads.append([ROAD[t['highway']], ring(g)])
        elif t.get('natural') == 'water': water.append(ring(g))
        elif t.get('natural') == 'wood' or t.get('leisure') in ('park', 'garden', 'pitch', 'playground') or t.get('landuse') in ('grass', 'forest', 'recreation_ground', 'cemetery', 'farmland', 'meadow'): green.append([t.get('leisure') or t.get('landuse') or 'wood', ring(g)])
(proj/'public/data').mkdir(parents=True, exist_ok=True)
(proj/'public/data/city.json').write_text(json.dumps(dict(terrain=terrain, buildings=Bd, roads=roads, water=water, green=green), separators=(',', ':')))
# flights
out, home = [], {}
for c in C:
    T = parse_srt(c['srt']); R, fix = T['R'], T['fix']; fps = len(R)/c['duration']; e, nn, vh, _ = motion(R, fps); vh[:fix + int(1.5*fps)] = 0
    x, z = e + X(R[0, 1]), -nn + Z(R[0, 0]); al = smooth(np.nan_to_num(R[:, 2]), fps/2)
    k = max(1, round(fps/2)); vv = np.zeros(len(al)); vv[k:-k] = (al[2*k:] - al[:-2*k])/(2*k/fps)
    g = home.setdefault(c['flight'], elev(R[0, 0], R[0, 1]) - BASE)   # altitude is relative to the flight's takeoff point
    F, U = camera_vectors(T, fps, c['north_offset']); st = max(1, round(fps/10))
    S = [[round(float(q), 4) for q in (x[i], al[i], z[i], F[1, i], -F[2, i], -F[0, i], U[1, i], -U[2, i], -U[0, i], vh[i], vv[i])] + T['cam'][i] for i in range(0, len(R), st)]
    q = max(1, round(fps/2)); d = np.hypot(np.diff(x[fix::q]), np.diff(z[fix::q])); az, el = sun(c['start'], cfg['utc_offset'], *R[fix, :2]) if c['start'] else (180, 45)
    look = c['look'] if c['look'] != 'auto' else 'night' if el < -5 else 'golden' if el < 9 else 'day'
    out.append(dict(name=c['name'], label=c['label'], flight=c['flight'], start=c['start'], video=c['video'], w=c['w'], h=c['h'], vfov=math.degrees(2*math.atan(c['h']/2/(c['f_ratio']*c['w']))),
        dt=st/fps, fix=fix/fps, ground=round(g, 2), look=look, sun=[round(az, 1), round(el, 1)], stats=dict(alt=round(float(al.max()), 1), speed=round(float(vh.max()), 1), dist=round(float(d[d > .15].sum()))), s=S))
    print(f"{c['video']} '{c['label']}': {out[-1]['stats']} look={look} sun az {az:.0f} el {el:.0f}")
(proj/'public/data/flights.json').write_text(json.dumps(out, separators=(',', ':')))
print(f'{len(Bd)} buildings, {tagged} with a mapped height; terrain {min(terrain["h"]):.0f} to {max(terrain["h"]):.0f} m around centre')
