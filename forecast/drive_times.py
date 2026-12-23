"""Fills in the drive time from Yeovil town centre for any site in data/sites.json that has none, then sorts by it."""
import json, pathlib, urllib.request
P = pathlib.Path(__file__).resolve().parent/'data/sites.json'; YEOVIL = (50.9415, -2.6330)

def main():
    sites = json.loads(P.read_text()); new = [s for s in sites if 'drive_min' not in s]
    if not new: return
    pts = ';'.join(f'{lon},{lat}' for lat, lon in [YEOVIL]+[s.get('park') or (s['lat'], s['lon']) for s in new])
    req = urllib.request.Request(f'https://router.project-osrm.org/table/v1/driving/{pts}?sources=0', headers={'User-Agent': 'flying-forecast'})
    for s, sec in zip(new, json.load(urllib.request.urlopen(req, timeout=60))['durations'][0][1:], strict=True): s['drive_min'] = round(sec/60); print(s['name'], s['drive_min'])
    P.write_text(json.dumps(sorted(sites, key=lambda s: s['drive_min']), indent=1)+'\n')

if __name__ == '__main__': main()
