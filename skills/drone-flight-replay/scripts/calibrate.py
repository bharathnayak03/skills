"""Estimate lens focal length and the true-north offset of the logged yaw.
usage: calibrate.py <project>     Fills f_ratio / north_offset / north_source where they are null in replay.json."""
import sys
from concurrent.futures import ProcessPoolExecutor
from common import *

DEFAULT = {'wide': .565, 'tall': 1.285}                   # measured on a DJI Neo 2, 16:9 and 9:16 (focal length / frame width)

def load(proj, c):
    T = parse_srt(c['srt']); return T, len(T['R']) / c['duration']

def focal(a):
    """During a hovering pan, consecutive frames differ by a known rotation; the right focal length makes them overlap."""
    proj, c = a; T, fps = load(proj, c); w, h = c['w'], c['h']
    if T['kind'] == 'course': return None
    y, p = raw_yaw_pitch(T, fps); _, _, v, _ = motion(T['R'], fps); n = int(c['duration']) - 1
    ok = [T['R'][int(s*fps), 2] > 20 and v[int(s*fps)] < .6 and abs(p[int(s*fps)]) < 4 and 1.5 < abs(wrap(y[int((s+1)*fps)] - y[int(s*fps)])) < 15 for s in range(max(0, n))]
    runs, s = [], None
    for i, o in enumerate(ok + [False]):
        if o and s is None: s = i
        if not o and s is not None: runs.append((i - s, s)); s = None
    if not runs or max(runs)[0] < 6: return None
    L, s = max(runs); L = min(L, 45); fr = frames(f"{proj}/public/media/{c['video']}", s, s + L, w, h).mean(3); res = []
    for r in np.arange(.42, 2.2, .01):
        f, hf, cs = r*w, math.atan(.5/r), []
        for k in range(len(fr)):
            for dk in (1, 2):
                if k + dk >= len(fr): continue
                d = math.radians(wrap(y[int((s+k+dk)*fps)] - y[int((s+k)*fps)]))
                if abs(d) < .04 or abs(d) > hf: continue
                th = np.arange(max(-hf, -hf+d) + .01, min(hf, hf+d) - .01, .002)
                if len(th) < 60: continue
                def strip(im, t):
                    x = f*np.tan(t) + w/2; i = np.clip(x.astype(int), 0, w-2); u = x - i; q = im[int(h*.48):int(h*.62)]
                    q = q[:, i]*(1-u) + q[:, i+1]*u; return q - q.mean(1, keepdims=True)
                A, B = strip(fr[k], th), strip(fr[k+dk], th - d); cs.append((A*B).sum() / math.sqrt((A*A).sum()*(B*B).sum() + 1e-9))
        if len(cs) >= 4: res.append((float(np.mean(cs)), float(r)))
    if not res: return None
    b = max(res); return (*b, s, s + L)

def north(a):
    proj, c, r, tz = a; T, fps = load(proj, c); R = T['R']; y, p = raw_yaw_pitch(T, fps); _, _, v, crs = motion(R, fps)
    out = dict(video=c['video'], flight=c['flight'])
    lo = T['fix'] + int(3*fps); m = np.zeros(len(R), bool); m[lo:] = (v[lo:] > 2.5) & (R[lo:, 2] > 3)
    if m.sum() > 3*fps:
        d = np.radians(wrap(crs[m] - y[m])); z = np.exp(1j*d).mean(); out['gps'] = (math.degrees(np.angle(z)), math.degrees(np.abs(np.angle(np.exp(1j*d)/z)).mean()), m.sum()/fps)
    if c['start']:
        w, h, f = c['w'], c['h'], r*c['w']; S = []; t0 = dt.datetime.fromisoformat(c['start'])
        if -1 < sun(t0, tz, *R[T['fix'], :2])[1] < 25:
            for t in np.linspace(2, c['duration'] - 3, 14):
                i = int(t*fps); 
                if R[i, 2] < 5: continue
                g = frames(f"{proj}/public/media/{c['video']}", t, t + 1, w, h)[0].astype(float); g = g[..., 0] + g[..., 1]*1.5
                yy, xx = np.where(g >= np.percentile(g, 99.99)); az, el = sun(t0 + dt.timedelta(seconds=float(t)), tz, *R[i, :2])
                seen = math.degrees(math.atan((h/2 - np.median(yy))/f)) + p[i]
                if g.max() > 560 and xx.std() < .02*w and abs(seen - el) < 3.5:      # small, bright, and at the sun's height
                    S.append(az - math.degrees(math.atan((np.median(xx) - w/2)/f)) - y[i])
        if len(S) >= 2:
            z = np.exp(1j*np.radians(S)); med = math.degrees(np.angle(z.mean())); spread = float(np.abs(wrap(np.array(S) - med)).max())
            if spread < 6: out['sun'] = (wrap(med), spread, len(S))
    return out

if __name__ == '__main__':
    proj = sys.argv[1]; cfg = load_cfg(proj); C = cfg['clips']; shape = lambda c: 'wide' if c['w'] > c['h'] else 'tall'; found = {}
    with ProcessPoolExecutor(3) as ex:
        for c, r in zip(C, ex.map(focal, [(proj, c) for c in C])):
            if r and r[0] > .35 and .43 < r[1] < 2.18:
                found.setdefault(shape(c), []).append(r[:2]); print(f"{c['video']}: lens f/width {r[1]:.3f} (HFOV {2*math.degrees(math.atan(.5/r[1])):.0f} deg), match {r[0]:.2f}, from pan at {r[2]}-{r[3]}s")
            else: print(f"{c['video']}: no usable hover-and-pan section for the lens")
        for c in C:
            if c['f_ratio'] is None:
                k = shape(c); c['f_ratio'] = round(float(np.mean([r for _, r in found[k]])), 3) if k in found else DEFAULT[k]
                if k not in found: print(f"{c['video']}: ASSUMED Neo 2 default lens {c['f_ratio']}; confirm with the blend check")
        todo = [c for c in C if c['orientation'] == 'quaternion']; N = list(ex.map(north, [(proj, c, c['f_ratio'], cfg['utc_offset']) for c in todo]))
    for fl in sorted({c['flight'] for c in todo}):       # yaw zero is set at power-on, so it is shared within a flight only
        g = [n['gps'] for n in N if n['flight'] == fl and 'gps' in n]; s = [n['sun'] for n in N if n['flight'] == fl and 'sun' in n]
        for n in N:
            if n['flight'] == fl:
                print(f"{n['video']}: " + ('GPS course says %+.1f (scatter %.1f, %.0fs forward flight)' % n['gps'] if 'gps' in n else 'no steady forward flight') + '; ' + ('sun says %+.1f (spread %.1f, %d frames)' % n['sun'] if 'sun' in n else 'sun not identified'))
        g = [x for x in g if x[1] < 15]; val = src = None
        mean = lambda L: math.degrees(np.angle(sum(np.exp(1j*math.radians(x[0]))*x[2] for x in L)))
        if s and g and abs(wrap(mean(s) - mean(g))) > 12: print(f'flight {fl}: sun and GPS DISAGREE; left unset (wrong utc_offset, or flown sideways/backwards?)')
        elif s: val, src = mean(s), 'sun+gps' if g else 'sun'
        elif g: val, src = mean(g), 'gps'
        if val is None: print(f'flight {fl}: north offset UNKNOWN -> use landmarks.py')
        for c in todo:
            if c['flight'] == fl and c['north_offset'] is None and val is not None: c['north_offset'], c['north_source'] = round(val, 1), src
    save_cfg(proj, cfg); print('\n' + '\n'.join(f"{c['video']}: f_ratio {c['f_ratio']}  north_offset {c['north_offset']} ({c['north_source']})" for c in C))
