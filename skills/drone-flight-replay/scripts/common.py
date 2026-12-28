"""Shared helpers: SRT parsing, camera orientation, sun position, frame access."""
import json, math, re, subprocess, datetime as dt
from pathlib import Path
import numpy as np

NUM = r'(-?\d+(?:\.\d+)?)'

def run(cmd, **k):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, **k)
    if r.returncode: raise SystemExit(f"{cmd[0]} failed: {r.stderr.decode(errors='replace')[-600:]}")
    return r.stdout

def load_cfg(proj): return json.loads((Path(proj) / 'replay.json').read_text())
def save_cfg(proj, c): (Path(proj) / 'replay.json').write_text(json.dumps(c, indent=2) + '\n')

def parse_srt(path):
    """Per-frame telemetry. lat/lon are 0 before GPS lock. Raises SystemExit if there is no position data."""
    rows, cam, start = [], [], None
    for b in re.split(r'\r?\n\r?\n', Path(path).read_text(errors='replace')):
        la = re.search(r'latitude ?: ?' + NUM, b); lo = re.search(r'longt?itude ?: ?' + NUM, b)   # some firmware misspells it
        if not la or not lo: continue
        g = lambda k, d=math.nan: (lambda m: float(m[1]) if m else d)(re.search(k + r' ?: ?' + NUM, b))
        if start is None:
            m = re.search(r'\d{4}-\d\d-\d\d \d\d:\d\d:\d\d', b); start = m and m[0]
        q = re.search(r'pp_current ?: ?([^\]]+)', b); q = [float(x) for x in q[1].split(',')] if q else [math.nan] * 4
        rel = g('rel_alt'); rel = g(r'\baltitude') if math.isnan(rel) else rel
        rows.append([float(la[1]), float(lo[1]), rel, *q, g('gb_yaw'), g('gb_pitch', 0), g('gb_roll', 0)])
        sh = re.search(r'shutter ?: ?([\d/.]+)', b)
        cam.append([int(g('iso', 0)), sh[1].removesuffix('.0') if sh else '', int(g(r'\bct', 0))])
    if not rows: raise SystemExit(f'{path}: no latitude/longitude telemetry found')
    R = np.array(rows)
    if not (R[:, 0] != 0).any(): raise SystemExit(f'{path}: GPS never locked in this clip; leave it out of replay.json')
    if np.isnan(R[:, 2]).all(): raise SystemExit(f'{path}: no relative altitude found')
    kind = 'quaternion' if not np.isnan(R[:, 3]).any() else 'gimbal' if not np.isnan(R[:, 7]).any() else 'course'
    fix = int(np.argmax(R[:, 0] != 0))
    for i in range(len(R)):                               # hold position through dropouts
        if R[i, 0] == 0: R[i, :2] = R[fix, :2] if i < fix else R[i - 1, :2]
    return dict(R=R, cam=cam, start=start, kind=kind, fix=fix)

def smooth(a, n):
    n = max(1, int(n)) | 1
    return np.convolve(np.pad(a, (n // 2, n // 2), mode='edge'), np.ones(n) / n, 'valid')

def enu(R, la0, lo0):
    return (R[:, 1] - lo0) * 111320 * math.cos(math.radians(la0)), (R[:, 0] - la0) * 110574

def motion(R, fps):
    """East, north, horizontal speed (m/s), course (deg), all smoothed."""
    e, n = enu(R, R[0, 0], R[0, 1]); w = round(fps * .85); e, n = smooth(e, w), smooth(n, w)
    k = max(1, round(fps / 2)); de, dn = np.zeros(len(e)), np.zeros(len(e))
    if len(e) > 2 * k: de[k:-k], dn[k:-k] = e[2*k:] - e[:-2*k], n[2*k:] - n[:-2*k]
    return e, n, np.hypot(de, dn) / (2 * k / fps), np.degrees(np.arctan2(de, dn)) % 360

def camera_vectors(T, fps, offset):
    """Camera forward and up as (north, east, down) columns; offset rotates raw yaw to true north."""
    R = T['R']
    if T['kind'] == 'quaternion':
        q = R[:, 3:7]; w, x, y, z = (q / np.linalg.norm(q, axis=1, keepdims=True)).T
        f = np.stack([1-2*(y*y+z*z), 2*(x*y+w*z), 2*(x*z-w*y)]); u = -np.stack([2*(x*z+w*y), 2*(y*z-w*x), 1-2*(x*x+y*y)])
    else:
        if T['kind'] == 'gimbal': yaw, pit = np.radians(R[:, 7]), np.radians(R[:, 8])
        else:                                             # no orientation logged: assume it looks where it flies
            _, _, v, c = motion(R, fps); good = np.where(v > 1)[0]
            yaw = np.radians(c[good[np.clip(np.searchsorted(good, np.arange(len(v))), 0, len(good) - 1)]]) if len(good) else np.zeros(len(v))
            yaw = np.unwrap(yaw); yaw = smooth(yaw, fps); pit = np.zeros(len(yaw))
        f = np.stack([np.cos(yaw)*np.cos(pit), np.sin(yaw)*np.cos(pit), -np.sin(pit)])
        u = np.stack([-np.cos(yaw)*np.sin(pit), -np.sin(yaw)*np.sin(pit), -np.cos(pit)])
    o = math.radians(offset); c, s = math.cos(o), math.sin(o)
    rot = lambda v: np.stack([v[0]*c - v[1]*s, v[0]*s + v[1]*c, v[2]])
    return rot(f), rot(u)

def raw_yaw_pitch(T, fps):
    f, _ = camera_vectors(T, fps, 0)
    return np.degrees(np.arctan2(f[1], f[0])) % 360, np.degrees(np.arcsin(np.clip(-f[2], -1, 1)))

def wrap(d): return (d + 180) % 360 - 180

def sun(local, utc_offset, lat, lon):
    """Azimuth, elevation (deg) for a local 'YYYY-MM-DD HH:MM:SS' or datetime."""
    t = dt.datetime.fromisoformat(local) if isinstance(local, str) else local
    n = (t - dt.timedelta(hours=utc_offset) - dt.datetime(2000, 1, 1, 12)).total_seconds() / 86400
    L, g = math.radians((280.46 + .9856474*n) % 360), math.radians((357.528 + .9856003*n) % 360)
    l = L + math.radians(1.915*math.sin(g) + .02*math.sin(2*g)); e = math.radians(23.439)
    ra, d = math.atan2(math.cos(e)*math.sin(l), math.cos(l)), math.asin(math.sin(e)*math.sin(l))
    H, p = math.radians((18.697374558 + 24.06570982441908*n) % 24 * 15 + lon) - ra, math.radians(lat)
    el = math.asin(math.sin(p)*math.sin(d) + math.cos(p)*math.cos(d)*math.cos(H))
    return math.degrees(math.atan2(-math.sin(H), math.tan(d)*math.cos(p) - math.sin(p)*math.cos(H))) % 360, math.degrees(el)

def frames(video, t0, t1, w, h):
    """One RGB frame per second."""
    b = run(['ffmpeg', '-v', 'error', '-ss', t0, '-t', t1 - t0, '-i', video, '-vf', f'fps=1:round=near,scale={w}:{h}', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'])
    return np.frombuffer(b, np.uint8).reshape(-1, h, w, 3)

def write_png(path, a):
    run(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{a.shape[1]}x{a.shape[0]}', '-i', '-', '-frames:v', 1, path], input=a.tobytes())
