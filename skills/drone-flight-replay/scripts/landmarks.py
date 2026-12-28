"""Panorama of what the camera saw, above the bearings of mapped water and tall buildings, to find north by eye.
usage: landmarks.py <project> <clip number> <trial offset, e.g. 0> [start_s end_s]   -> work/landmarks<clip>.png"""
import sys
from common import *

proj = Path(sys.argv[1]); i = int(sys.argv[2]); off = float(sys.argv[3]); cfg = load_cfg(proj); c = cfg['clips'][i-1]
T = parse_srt(c['srt']); fps = len(T['R'])/c['duration']; R = T['R']; y, p = raw_yaw_pitch(T, fps); w, h, f = c['w'], c['h'], c['f_ratio']*c['w']
_, _, v, _ = motion(R, fps); good = np.where((R[:, 2] > .7*R[:, 2].max()) & (v < 1) & (abs(p) < 8))[0]/fps
if len(sys.argv) > 5: good = np.arange(float(sys.argv[4]), float(sys.argv[5]), .5)
if not len(good): raise SystemExit('No high, slow, level section found; pass start and end seconds.')
px, W, S = 5, 1800, 12; pano = np.zeros((300, W, 3), np.uint8); hf = min(18, math.degrees(math.atan(w/2/f)) - 1); t0, t1 = int(good.min()), int(good.max())
for k, im in enumerate(frames(proj/'public/media'/c['video'], t0, t1 + 1, w, h)):
    t = t0 + k
    if not np.any(abs(good - t) < .6): continue
    j = min(int(t*fps), len(y)-1); hz = h/2 - 0 + f*math.tan(math.radians(p[j]))
    rows = np.clip(hz - f*np.tan(np.radians((90 - np.arange(300))/S)), 0, h-1).astype(int)
    for d in np.arange(-hf, hf, 1/px): pano[:, int(((y[j]+off+d) % 360)*px) % W] = im[rows, int(f*math.tan(math.radians(d)) + w/2)]
m = int(good.mean()*fps); la, lo, alt = R[m, :3]; strip = np.full((170, W, 3), 20, np.uint8); tallest = []
for e in json.loads((proj/'work/map/osm.json').read_text())['elements']:
    t = e.get('tags', {}); gs = [e['geometry']] if 'geometry' in e else [q['geometry'] for q in e.get('members', []) if q.get('geometry')]
    try: H = float(t.get('height') or float(t['building:levels'])*3.1)
    except (KeyError, ValueError): H = 0
    water, tall = t.get('natural') == 'water', 'building' in t and H >= 28
    if not (water or tall): continue
    for g in gs:
        A = np.array([[q['lat'], q['lon']] for q in g]); E, N = enu(A, la, lo)
        if water:
            E, N = (np.interp(np.linspace(0, len(E)-1, len(E)*20), np.arange(len(E)), z) for z in (E, N)); r = np.hypot(E, N); ok = r < 4000
            X = (np.degrees(np.arctan2(E, N)) % 360*px).astype(int) % W; Y = (90 + np.degrees(np.arctan(alt/np.maximum(r, 1)))*S).astype(int); ok &= Y < 170; strip[Y[ok], X[ok]] = (60, 160, 255)
        else:
            r = np.hypot(E, N).min(); az = np.degrees(np.arctan2(E, N)) % 360
            if 30 < r < 3500 and np.ptp(az) < 90:
                Y = int(np.clip(90 - math.degrees(math.atan((H-alt)/r))*S, 0, 165)); B = int(np.clip(90 + math.degrees(math.atan(alt/r))*S, Y+3, 169)); strip[Y:B, int(az.min()*px):int(az.max()*px)+1] = (255, 140, 60)
                tallest.append((-H/r, f"{t.get('name') or 'unnamed'}: {H:.0f} m tall, {r:.0f} m away, bearing {az.min():.0f}-{az.max():.0f}"))
print('Most prominent mapped buildings:'); [print(' ', x) for _, x in sorted(tallest)[:15]]
out = np.vstack([pano, strip]); out[:, ::30*px] = (255, 255, 0); write_png(proj/f'work/landmarks{i}.png', out)
print(f'Wrote work/landmarks{i}.png. Left edge = north (0), yellow line every 30 degrees = 150 px. Top: footage at trial offset {off}. Bottom: map, water blue, buildings over 28 m orange.')
