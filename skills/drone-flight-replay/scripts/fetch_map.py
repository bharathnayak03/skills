"""Download OpenStreetMap features and elevation for the flown area into <project>/work/map.
usage: fetch_map.py <project>
Only a box several km wide, snapped to a 0.01 degree grid, is requested: exact flight coordinates are never sent."""
import sys
from concurrent.futures import ThreadPoolExecutor
from common import *

proj = Path(sys.argv[1]); cfg = load_cfg(proj); m = proj / 'work/map'; m.mkdir(parents=True, exist_ok=True)
P = np.vstack([parse_srt(c['srt'])['R'][:, :2] for c in cfg['clips']]); (a, b), (c_, d) = P.min(0), P.max(0)
k = 1 / max(.2, math.cos(math.radians(a))); fl = lambda v: math.floor(v*100)/100; ce = lambda v: math.ceil(v*100)/100
box = [round(v, 2) for v in (fl(a - .015), fl(b - .015*k), ce(c_ + .015), ce(d + .015*k))]
if box[2]-box[0] > .12 or box[3]-box[1] > .12*k: raise SystemExit('These clips are too far apart for one map. Make one project per location.')
B = ','.join(map(str, box)); q = f'''[out:json][timeout:120];(way["building"]({B});relation["building"]["type"="multipolygon"]({B});way["highway"]({B});
way["natural"~"water|wood"]({B});relation["natural"="water"]({B});way["leisure"]({B});way["landuse"]({B}););out geom;'''
def osm():
    for host in ('https://overpass-api.de/api/interpreter', 'https://overpass.kumi.systems/api/interpreter'):
        r = subprocess.run(['curl', '-sSf', '-m', '150', '-A', 'flight-replay/1.0', '-o', m/'osm.json', host, '--data-urlencode', 'data='+q], capture_output=True)
        if not r.returncode: return f'map ok ({(m/"osm.json").stat().st_size/1e6:.0f} MB)'
    raise SystemExit('Overpass did not answer; wait a minute and retry. ' + r.stderr.decode()[-200:])
n = 2**13; tx = lambda lo: int((lo+180)/360*n); ty = lambda la: int((1-math.asinh(math.tan(math.radians(la)))/math.pi)/2*n)
tiles = [(x, y) for x in range(tx(box[1]), tx(box[3])+1) for y in range(ty(box[2]), ty(box[0])+1)]
def tile(t): run(['curl', '-sSf', '-m', '40', '-o', m/f't_{t[0]}_{t[1]}.png', f'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/13/{t[0]}/{t[1]}.png'])
with ThreadPoolExecutor(5) as ex:
    j = ex.submit(osm); list(ex.map(tile, tiles)); print(j.result(), f'+ {len(tiles)} elevation tiles')
cfg['bbox'] = box; save_cfg(proj, cfg)
els = json.loads((m/'osm.json').read_text())['elements']; nb = sum('building' in e.get('tags', {}) for e in els)
print(f'box {box}: {nb} buildings' + ('  WARNING: sparse building data here; the city will look empty' if nb < 300 else ''))
