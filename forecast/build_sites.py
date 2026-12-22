"""One-off: builds data/sites.json from this site's own pages, plus drive times from Yeovil town centre.
Wind ranges, clubs, ratings and the XC list come from sean.html and xc.html. Edit sites.json by hand afterwards."""
import json, pathlib, re, urllib.request
ROOT = pathlib.Path(__file__).resolve().parent
YEOVIL = (50.9415, -2.6330)  # town centre
# name in sean.html -> name in index.html, which has the map position
INDEX = {'Bell Hill': 'Bell Hill', 'Whitesht': 'Whitesheet', 'Ringstead': 'Ringstead', 'Monks Down': 'Monks Down', 'Cowdown': 'Cowdown',
         'Swallowcliff': 'Swallowcliffe Down', 'Corton Denham': 'Corton Denham', 'White Horse': 'Whitehorse', 'Kimmeridge': 'Kimmeridge',
         'Hambledon': 'Hambledon Hill', 'Westbury White Horse': 'Westbury', 'Crook Peak': 'Crook Peak', 'Mere Rifle Range': 'Mere-Rifle Range',
         'Long Knoll': 'Long Knoll', 'Ubley': 'Ubley', 'Beer Head': 'Beer Head', 'Batcombe': 'Batcombe', 'Bucknole': 'Bucknole',
         'East Hill': 'East Hill', 'Eype': 'Eype', 'Farway': 'Farway', 'North Hill': 'North Hill'}
# Approximate landmark positions: good enough for a weather grid, NOT launch positions. To be checked.
APPROX = {'Bulbarrow': (50.845, -2.325), 'Okeford': (50.888, -2.303), 'Maiden Castle': (50.694, -2.470), 'Ballard Down': (50.630, -1.955),
          'Ninebarrow Down': (50.630, -2.020), 'Portland West': (50.550, -2.450), 'Portland East': (50.545, -2.420), 'St Aldhelms': (50.579, -2.057),
          'Frocester': (51.715, -2.300), 'Selsley': (51.728, -2.243), 'Draycott': (51.262, -2.740), 'Milk Hill': (51.377, -1.850),
          'Tan Hill': (51.385, -1.870), 'Maes Knoll': (51.391, -2.577), 'Bossington': (51.232, -3.565), 'Winklebury': (50.975, -2.060),
          'Marleycombe': (51.005, -1.980)}
NICE = {'Whitesht': 'Whitesheet', 'Swallowcliff': 'Swallowcliffe Down', 'Hambledon': 'Hambledon Hill', 'White Horse': 'White Horse (Osmington)'}
RULES = {'Ubley': {'warn': 'Only fly once a club contact has activated it with Bristol air traffic control.'},
         'Hambledon': {'warn': 'The guide asks for cross-country experience and recommends 100 hours or more.'},
         'Cowdown': {'warn': 'The guide says this is for competent cross-country pilots going cross-country.'},
         'Corton Denham': {'days': 'weekend', 'note': 'weekends only'},
         'Batcombe': {'closed': ['10-01', '02-02'], 'note': 'closed 1 Oct to 2 Feb'},
         'Monks Down': {'hold': True, 'note': 'site removed by the owner, kept for its forecast only'}}

def main():
    idx = {}
    for r in re.findall(r'<tr>(.*?)</tr>', (ROOT.parent/'index.html').read_text(errors='ignore'), re.S):
        n = re.search(r'<b>(.*?)</b><br>', r)
        c = re.search(r'dir//(-?[\d.]+),(-?[\d.]+)', r) or re.search(r'maps/@(-?[\d.]+),(-?[\d.]+)', r)
        if n and c: idx[n[1]] = (float(c[1]), float(c[2]))
    xcn = set(re.findall(r"site:\s*'([^']+)',\s*club:\s*'XC'", (ROOT.parent/'xc.html').read_text(errors='ignore')))
    t = (ROOT.parent/'sean.html').read_text(errors='ignore'); t = t[t.index('var data = ['):]
    out = {}
    for b in re.findall(r'\{([^{}]*?site:.*?)\}', t, re.S):
        g = lambda k: (re.search(k + r""":\s*['"]?([^,'"\n]*)""", b) or ['', ''])[1].strip()
        n = g('site'); own = idx.get(INDEX.get(n)); pos = own or APPROX.get(n); name = NICE.get(n, n)
        if not pos: continue
        seg = [float(g('start')) % 360, float(g('end')) % 360]
        if name in out: out[name]['wind'].append(seg); continue
        out[name] = dict(name=name, club=g('club'), lat=round(pos[0], 5), lon=round(pos[1], 5), position='map link' if own else 'approximate',
                         wind=[seg], rating=g('pgRating'), access=g('membership'), xc=n in xcn or name in xcn, **RULES.get(n, {}))
    sites = list(out.values())
    pts = ';'.join(f'{lo},{la}' for la, lo in [YEOVIL] + [(x['lat'], x['lon']) for x in sites])
    req = urllib.request.Request(f'https://router.project-osrm.org/table/v1/driving/{pts}?sources=0', headers={'User-Agent': 'flying-forecast'})
    for x, sec in zip(sites, json.load(urllib.request.urlopen(req, timeout=60))['durations'][0][1:]): x['drive_min'] = round(sec/60)
    far = [x['name'] for x in sites if x['drive_min'] > 90]
    sites = sorted((x for x in sites if x['drive_min'] <= 90), key=lambda x: x['drive_min'])
    (ROOT/'data/sites.json').write_text(json.dumps(sites, indent=1) + '\n')
    print(len(sites), 'sites kept; over 90 minutes:', far)

if __name__ == '__main__': main()
