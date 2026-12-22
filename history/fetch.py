"""One-off: runs the forecast rules over archived Met Office forecasts. One row per site and day. Weather only."""
import csv, gzip, pathlib, statistics as st, sys, time
from datetime import date, timedelta
R = pathlib.Path(__file__).resolve().parent; sys.path.insert(0, str(R.parent/'forecast'))
import json, forecast as f
f.MODELS = ['ukmo_seamless']; f.closed = lambda s, d: ''
sites = json.loads((f.D/'sites.json').read_text()); part = int(sys.argv[1])
end = date.today()-timedelta(3); out = []
for s in sites[part::4]:
    for y in range(2022, end.year+1):
        a = max(date(y, 1, 1), date(2022, 3, 2)); b = min(date(y, 12, 31), end)
        w = f.get('https://historical-forecast-api.open-meteo.com/v1/forecast', latitude=s['lat'], longitude=s['lon'], start_date=a, end_date=b, hourly=','.join(f.VARS),
                  daily='sunrise,sunset', models='ukmo_seamless', wind_speed_unit='mph', timezone='Europe/London')
        H = w['hourly']; full = {'time': H['time']} | {f'{k}_ukmo_seamless': v for k, v in H.items() if k != 'time'}
        n = len(w['daily']['time'])
        for i, day in enumerate(w['daily']['time']):
            sl = slice(i*24, i*24+24)
            one = {'hourly': {k: v[sl] for k, v in full.items()}, 'daily': {k: [v[i]] for k, v in w['daily'].items()}}
            if one['hourly']['time'][0][:10] != day: raise SystemExit('hours out of step on '+day)
            r = f.assess(s, one, day); vs = [v for h, m in f.hours(one, day).items() if 11 <= h <= 16 for v in m]
            m = lambda k, fn=st.mean: round(fn([v[k] for v in vs if v[k] is not None]), 1) if any(v[k] is not None for v in vs) else ''
            base = [125*(v['temperature_2m']-v['dew_point_2m']) for v in vs if None not in (v['temperature_2m'], v['dew_point_2m'])]
            out.append([day, s['name'], r['fly'], r['hours'], r['start'], r['xc'], r['reason'], m('wind_speed_10m'), m('wind_gusts_10m'), round(f.mean_dir([v['wind_direction_10m'] for v in vs])) if vs else '',
                        m('precipitation', sum), m('shortwave_radiation'), m('boundary_layer_height', max), round(max(base)) if base else ''])
        time.sleep(6)
    print(s['name'], len(out), flush=True)
with gzip.open(R/f'days{part}.csv.gz', 'wt', newline='') as o:
    c = csv.writer(o); c.writerow('day site fly hours start xc reason wind gust dir rain sun blh base'.split()); c.writerows(out)
