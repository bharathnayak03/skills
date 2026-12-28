"""Scan a footage folder and set up a replay project.
usage: prepare.py <footage folder> <new project folder>
Copies the app, makes 720p browser copies, contact sheets in work/, and replay.json. Never writes to the footage folder."""
import sys, shutil, datetime as dt
from concurrent.futures import ThreadPoolExecutor
from common import *

src, proj = Path(sys.argv[1]).expanduser(), Path(sys.argv[2]).expanduser()
if src.resolve() == proj.resolve() or src.resolve() in proj.resolve().parents: raise SystemExit('Put the project outside the footage folder.')
for t in ('ffmpeg', 'ffprobe', 'curl', 'node'):
    if not shutil.which(t): raise SystemExit(f'{t} is required but not installed')
vids = {p.stem: p for p in src.iterdir() if p.suffix.lower() in ('.mp4', '.mov') and not p.name.startswith('.')}
srts = {p.stem: p for p in src.iterdir() if p.suffix.lower() == '.srt' and not p.name.startswith('.')}
for s in sorted(vids.keys() - srts.keys()): print(f'SKIPPED {s}: no matching .SRT, so no telemetry')
names = sorted(vids.keys() & srts.keys())
if not names: raise SystemExit('No video + .SRT pairs here. Telemetry needs "Video Subtitles" turned on in DJI Fly before recording.')
if (proj / 'replay.json').exists(): raise SystemExit(f'{proj}/replay.json already exists; edit it or choose a new folder.')

shutil.copytree(Path(__file__).parent.parent / 'assets/app', proj, dirs_exist_ok=True)
for d in ('work', 'public/media', 'public/data'): (proj / d).mkdir(parents=True, exist_ok=True)
hw = b'h264_videotoolbox' in run(['ffmpeg', '-hide_banner', '-encoders'])

def one(a):
    i, s = a
    try: T = parse_srt(srts[s])
    except SystemExit as e: return f'SKIPPED {s}: {e}'
    v = json.loads(run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height:stream_side_data=rotation:format=duration', '-of', 'json', vids[s]]))
    w, h = v['streams'][0]['width'], v['streams'][0]['height']
    if any(abs(int(d.get('rotation', 0))) % 180 == 90 for d in v['streams'][0].get('side_data_list', [])): w, h = h, w
    k = 720 / min(w, h); W, H = round(w*k/2)*2, round(h*k/2)*2; mp4 = f'clip{i+1}.mp4'; out = proj / 'public/media' / mp4
    run(['ffmpeg', '-v', 'error', '-y', *(['-hwaccel', 'videotoolbox'] if hw else []), '-i', vids[s], '-map', '0:v:0', '-an', '-vf', f'scale={W}:{H},format=yuv420p',
         '-c:v', *(['h264_videotoolbox', '-b:v', '5M'] if hw else ['libx264', '-crf', '21', '-preset', 'veryfast']), '-g', '15', '-movflags', '+faststart', out])
    dur = float(json.loads(run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'json', out]))['format']['duration'])
    run(['ffmpeg', '-v', 'error', '-y', '-i', out, '-vf', f'fps=1/{max(1, dur/12):.3f},scale=-2:{180 if W > H else 320},tile=4x3', '-frames:v', '1', proj / f'work/sheet{i+1}.jpg'])
    return dict(name=s, srt=str(srts[s].resolve()), video=mp4, w=W, h=H, duration=round(dur, 3), start=T['start'], orientation=T['kind'],
                label=f'Clip {i+1}', flight=0, look='auto', f_ratio=None, north_offset=None if T['kind'] == 'quaternion' else 0, north_source=None if T['kind'] == 'quaternion' else T['kind']), T
with ThreadPoolExecutor(2) as ex: res = list(ex.map(one, enumerate(names)))
clips, prev = [], None
for r in res:
    if isinstance(r, str): print(r); continue
    c, T = r; R = T['R']; fps = len(R) / c['duration']; t = c['start'] and dt.datetime.fromisoformat(c['start'])
    if prev:
        e, n = enu(R[T['fix']:T['fix']+1], *prev['end']); gap = (t - prev['t']).total_seconds() if t and prev['t'] else 1e9
        c['flight'] = prev['flight'] + (0 if gap < 60 and math.hypot(e[0], n[0]) < 60 and prev['alt'] > 1.5 else 1)   # still airborne = same flight
    prev = dict(flight=c['flight'], end=R[-1, :2], alt=R[-1, 2], t=t and t + dt.timedelta(seconds=c['duration'])); clips.append(c)
    _, _, v, _ = motion(R, fps)
    print(f"{c['video']} <- {c['name']}  {c['duration']:.0f}s {c['w']}x{c['h']} start {c['start']} flight {c['flight']} | orientation: {T['kind']} | peak {R[:,2].max():.0f} m, {v[T['fix']+int(2*fps):].max()*3.6:.0f} km/h | GPS lock after {T['fix']/fps:.0f}s")
if not clips: raise SystemExit('No usable clips.')
off = dt.datetime.now().astimezone().utcoffset().total_seconds() / 3600
save_cfg(proj, dict(utc_offset=off, clips=clips))
print(f"\nWrote {proj}/replay.json (utc_offset {off:+} taken from this computer). Look at work/sheet*.jpg next.")
