"""Flying forecast for sites within 90 minutes of Yeovil. Standard library only.
Each run logs picks for the next days, scores yesterday's picks, and rebuilds index.html.
Settings: settings.json. Sites: data/sites.json. Rich's own verdicts: data/my_log.csv."""
import csv, html, json, math, pathlib, statistics as st, time, urllib.parse, urllib.request
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
ROOT = pathlib.Path(__file__).resolve().parent; D = ROOT/'data'; UK = ZoneInfo('Europe/London')
CFG = json.loads((ROOT/'settings.json').read_text()); MODELS = CFG['models']; AIR = CFG['airfields']
VARS = ['wind_speed_10m', 'wind_gusts_10m', 'wind_direction_10m', 'precipitation', 'temperature_2m', 'dew_point_2m', 'shortwave_radiation', 'boundary_layer_height']
COMP = 'N NNE NE ENE E ESE SE SSE S SSW SW WSW W WNW NW NNW'.split()
def compass(d): return COMP[round(float(d)/22.5) % 16]

def get(url, **q):
    if q: url += '?' + urllib.parse.urlencode(q, safe=',')
    for i in range(3):
        try: return json.load(urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'flying-forecast'}), timeout=60))
        except Exception as e:
            print('fetch problem:', url[:60], e, e.read()[:200] if hasattr(e, 'read') else '')
            if i == 2: raise
            time.sleep(70)  # the free weather service limits requests per minute

def weather(places):
    if len(places) > 40: return weather(places[:40])+weather(places[40:])
    r = get('https://api.open-meteo.com/v1/forecast', latitude=','.join(str(p['lat']) for p in places), longitude=','.join(str(p['lon']) for p in places),
            hourly=','.join(VARS), daily='sunrise,sunset', models=','.join(MODELS), wind_speed_unit='mph', timezone='Europe/London', past_days=1, forecast_days=3)
    return r if isinstance(r, list) else [r]

def in_range(d, segs): return any((d-a) % 360 <= (b-a) % 360 for a, b in segs)
def mean_dir(ds):
    r = [math.radians(x) for x in ds]
    return math.degrees(math.atan2(sum(map(math.sin, r)), sum(map(math.cos, r)))) % 360

def hours(w, day):
    """{hour: [one dict per weather model]} for the daylight hours of one day"""
    H, dy = w['hourly'], w['daily']; out = {}; sk = next(k for k in dy if k.startswith('sunrise')); i = dy['time'].index(day)
    rise, sets = dy[sk][i], dy[sk.replace('sunrise', 'sunset')][i]
    for i, t in enumerate(H['time']):
        if t[:10] != day or t < rise or f'{t[:11]}{int(t[11:13])+1:02d}:00' > sets: continue  # whole hour must be in daylight
        for m in MODELS:
            v = {k: H[f'{k}_{m}'][i] if f'{k}_{m}' in H else None for k in VARS}
            if None not in (v['wind_speed_10m'], v['wind_gusts_10m'], v['wind_direction_10m']): out.setdefault(int(t[11:13]), []).append(v)
    return out

def judge(v, site):
    """(flyable, xc score 0-100, reason if not) for one model and hour"""
    L, X = CFG['limits'], CFG['xc']; w, g = v['wind_speed_10m'], v['wind_gusts_10m']
    base = None if None in (v['temperature_2m'], v['dew_point_2m']) else 125*(v['temperature_2m']-v['dew_point_2m'])
    if not in_range(v['wind_direction_10m'], site['wind']): return False, 0, 'wind direction'
    if w > L['max_wind']: return False, 0, 'too windy'
    if g > L['air_gust'] or g-w > L['air_gust_spread']: return False, 0, 'too gusty'
    if w < L['min_wind']: return False, 0, 'too light'
    if (v['precipitation'] or 0) > L['max_rain_mm']: return False, 0, 'rain'
    if base is not None and base < L['min_cloudbase_m']: return False, 0, 'low cloud'
    if not site['xc']: return True, 0, ''
    r = lambda x, lo, hi: max(0, min(1, (x-lo)/(hi-lo)))
    depth = min([x for x in (base, v['boundary_layer_height']) if x is not None] or [0])
    return True, round(100*min(r(depth, X['depth_low'], X['depth_good']), r(v['shortwave_radiation'] or 0, X['sun_low'], X['sun_good']), 1-r(w, X['wind_good'], X['wind_high']))), ''

def can_launch(v):
    L = CFG['limits']; w, g = v['wind_speed_10m'], v['wind_gusts_10m']
    return g <= L['launch_gust'] and g-w <= L['launch_gust_spread']

def closed(site, day):
    if site.get('hold'): return site['note']
    if site['rating'] in CFG['skip_ratings']: return 'site asks for a Pilot rating'
    working = date.fromisoformat(day).weekday() < 5
    if site.get('days') == 'midweek' and not working: return site['note']
    if site.get('midweek_closed') and working and site['midweek_closed'][0] <= day[5:] <= site['midweek_closed'][1]: return site['note']
    if site.get('days') == 'weekend' and date.fromisoformat(day).weekday() < 5: return site['note']
    if site.get('closed'):
        a, b = site['closed']; md = day[5:]
        if (a <= md <= b) if a <= b else (md >= a or md <= b): return site['note']
    return ''

def assess(site, w, day):
    hs = hours(w, day); good, why, xc, best, cur, launch = {}, {}, 0, [], [], set()
    for h, ms in hs.items():
        js = [judge(v, site) for v in ms]; share = sum(j[0] for j in js)/len(js)
        for j in js:
            if j[2]: why[j[2]] = why.get(j[2], 0)+1
        if share >= CFG['agreement']: good[h] = share; xc = max(xc, st.mean(j[1] for j in js))
        if sum(j[0] and can_launch(v) for j, v in zip(js, ms))/len(js) >= CFG['agreement']: launch.add(h)
    for h in sorted(good):  # a window starts at an hour calm enough to launch; a few more gusts are allowed once airborne
        if cur and h == cur[-1]+1: cur = cur+[h]
        elif h in launch: cur = [h]
        else: why['too gusty to launch'] = why.get('too gusty to launch', 0)+1; continue
        if len(cur) > len(best): best = cur
    shut = closed(site, day); fly = len(best) >= CFG['min_hours'] and not shut
    vs = [v for h in (best or [h for h in hs if 10 <= h <= 15]) for v in hs[h]]
    if not vs: return dict(site=site['name'], drive=site['drive_min'], fly=0, hours=0, confidence=0, xc=0, start='', end='', wind='', gust='', dir='', reason='no data')
    return dict(site=site['name'], drive=site['drive_min'], fly=int(fly), hours=len(best), start=best[0] if best else '', end=best[-1]+1 if best else '',
                confidence=round(100*st.mean(good[h] for h in best)) if best else 0, xc=round(xc) if fly else 0,
                wind=round(st.mean(v['wind_speed_10m'] for v in vs)), gust=round(max(v['wind_gusts_10m'] for v in vs)),
                dir=round(mean_dir([v['wind_direction_10m'] for v in vs])), reason=shut or ('' if fly else max(why, key=why.get) if why else 'too short'))

def xc_needed(drive):
    """XC score that makes a drive worthwhile. Nearby sites need none."""
    return 0 if drive <= CFG['near_drive_min'] else CFG['far_needs_xc'] if drive <= CFG['very_far_min'] else CFG['very_far_needs_xc'] if drive <= 120 else CFG['over_two_hours_needs_xc']

def rank(r):
    """Best first. Each extra 3 minutes beyond the near limit costs one XC point, so a long drive must be clearly better."""
    xc = r['xc']-max(0, r['drive']-CFG['near_drive_min'])/3; lo, hi = CFG['ideal_wind']
    return r['xc'] >= CFG['far_needs_xc'], xc//15, r['confidence']+5*min(r['hours'], 5)-r['drive']/3-4*max(0, lo-r['wind'], r['wind']-hi)

def pick(rows):
    return max((r for r in rows if r['fly'] and r['xc'] >= xc_needed(r['drive'])), key=rank, default=None)

def read(f):
    p = D/f
    return list(csv.DictReader(p.open(newline=''))) if p.exists() else []
def upsert(f, new, keys, cols):
    """Add rows, replacing any with the same key. Returns all rows as text."""
    k = lambda r: tuple(str(r[x]) for x in keys); rows = {k(r): r for r in read(f)}; rows.update({k(r): r for r in new})
    with (D/f).open('w', newline='') as o:
        c = csv.DictWriter(o, cols, restval='', extrasaction='ignore'); c.writeheader(); c.writerows(rows[x] for x in sorted(rows))
    return read(f)

def airfield_readings():
    for path in ('data', 'site'):
        try: ms = get(f'https://aviationweather.gov/api/{path}/metar', ids=','.join(a['id'] for a in AIR), format='json', hours=48); break
        except Exception: ms = []
    out = []
    for m in ms:
        if m.get('wspd') is None: continue
        t = datetime.fromtimestamp(m['obsTime'], UK)+timedelta(minutes=30); mph = lambda k: round(float(m[k])*1.15078) if m.get(k) else ''
        out.append(dict(date=t.date(), airfield=m['icaoId'], hour=t.hour, wind=mph('wspd') or 0, gust=mph('wgst'), dir=m['wdir'] if isinstance(m.get('wdir'), int) else ''))
    return out

def main():
    sites = [s for s in json.loads((D/'sites.json').read_text()) if s['drive_min'] <= CFG['max_drive_min']]; now = datetime.now(UK); today = now.date(); slot = 'am' if now.hour < 12 else 'pm'; issued = f'{today}{slot}'
    wx = weather(sites); ax = weather(AIR); view, picks, scores, air = {}, [], [], []
    for lead in (0, 1, 2) if slot == 'am' else (1, 2):
        day = str(today+timedelta(lead)); rows = [assess(s, w, day) for s, w in zip(sites, wx)]; p = pick(rows); view[day] = (p, rows)
        tag = dict(issued=issued, target=day, lead=lead); scores += [r | tag for r in rows]; picks.append((p or {}) | tag | dict(pick=p['site'] if p else 'NON-FLYING'))
        for a, w in zip(AIR, ax):
            air += [tag | dict(airfield=a['id'], hour=h, wind=round(st.mean(v['wind_speed_10m'] for v in vs)), gust=round(st.mean(v['wind_gusts_10m'] for v in vs)),
                               dir=round(mean_dir([v['wind_direction_10m'] for v in vs]))) for h, vs in hours(w, day).items()]
    # The morning forecast on record is the last one made before 9am. Later runs refresh the page, not the record.
    if slot == 'am' and now.hour >= 9 and any(p['issued'] == issued for p in read('picks.csv')): picks, scores, air = [], [], []
    cols = 'drive start end hours confidence xc wind gust dir reason'.split()
    allp = upsert('picks.csv', picks, ('issued', 'target'), ['issued', 'target', 'lead', 'pick']+cols[:-1])
    upsert('site_scores.csv', scores, ('issued', 'target', 'site'), ['issued', 'target', 'lead', 'site', 'fly']+cols)
    fa = upsert('airfield_forecast.csv', air, ('issued', 'target', 'airfield', 'hour'), 'issued target lead airfield hour wind gust dir'.split())
    oa = upsert('airfield_actual.csv', airfield_readings(), ('date', 'airfield', 'hour'), 'date airfield hour wind gust dir'.split())
    # Yesterday, re-scored with the newest model view. This is modelled, not measured, so site reports override it, and Rich's own log overrides both.
    yday = str(today-timedelta(1)); after = [assess(s, w, yday) | dict(target=yday) for s, w in zip(sites, wx)]
    upsert('site_after.csv', after, ('target', 'site'), ['target', 'site', 'fly']+cols)
    flew = {r['site']: r['fly'] for r in after}; any_ok = pick(after) is not None; mine = {r['date']: r for r in read('my_log.csv')}; res = []
    for p in allp:
        if p['target'] == yday:
            pred = p['pick'] != 'NON-FLYING'
            res.append(dict(target=yday, issued=p['issued'], lead=p['lead'], pick=p['pick'], right=int(flew.get(p['pick']) == 1 if pred else not any_ok), source='model'))
    old = {(r['target'], r['issued']): r for r in read('results.csv')}; old.update({(r['target'], r['issued']): r for r in res})
    said = {(o['target'], o['pick']): o['right'] for o in read('overrides.csv')}  # settled by pilots' site reports
    for r in old.values():
        if (r['target'], r['pick']) in said: r.update(right=said[r['target'], r['pick']], source='site reports')
        v = mine.get(r['target'], {}).get('flyable')
        if v in ('yes', 'no'): r.update(right=int((v == 'yes') == (r['pick'] != 'NON-FLYING')), source='Rich')
    rs = upsert('results.csv', list(old.values()), ('target', 'issued'), 'target issued lead pick right source'.split())
    page(now, view, rs, fa, oa)
    for day, (p, rows) in view.items(): print(day, p or 'NON-FLYING', '| within limits:', [(r['site'], r['drive'], r['wind'], r['gust'], r['dir']) for r in rows if r['fly']])

LEVELS = {'good': 'Good', 'maybe': 'Marginal', 'near': 'Near miss', 'no': 'No', 'shut': 'Closed'}

def points(site):
    return ' or '.join(compass(a) if compass(a) == compass(b) else f'{compass(a)} to {compass(b)}' for a, b in site['wind'])

def off_by(d, segs):
    """Degrees outside the site's wind range, 0 if inside it"""
    return 0 if in_range(d, segs) else min(min((d-x) % 360, (x-d) % 360) for seg in segs for x in seg)

def grade(r, site, day):
    """(colour level, plain reason) for one site and day. Figures are the ones shown in the table."""
    L = CFG['limits']; w, g, d = r['wind'], r['gust'], r['dir']; why = []
    if closed(site, day): return 'shut', closed(site, day)
    if w == '': return 'no', 'no forecast data'
    if r['fly']:
        lo, hi = CFG['ideal_wind']
        if g > L['launch_gust']: why.append(f'gusts may reach {g}mph')
        if r['confidence'] < 100: why.append('weather models disagree')
        if w < lo: why.append(f'light wind, {w}mph')
        if w > hi: why.append(f'strong wind, {w}mph')
        if r['xc'] < xc_needed(r['drive']): why.append('a long drive without good cross-country')
        return ('maybe', ', '.join(why)) if why else ('good', 'wind, gusts and direction all suit')
    off = off_by(d, site['wind']); spread = g-w > L['air_gust_spread']; main = r['reason']
    if off or main == 'wind direction': why.append(('wind direction', f'wind from {compass(d)}, needs {points(site)}' if off > 22 else f"wind just outside {points(site)}" if off else f'wind direction changes, needs {points(site)}'))
    if w > L['max_wind'] or main == 'too windy': why.append(('too windy', f"wind {w}mph, limit {L['max_wind']}" if w > L['max_wind'] else f"wind goes over {L['max_wind']}mph at times"))
    if g > L['air_gust'] or spread or main == 'too gusty': why.append(('too gusty', f"gusts to {g}mph, limit {L['air_gust']}" if g > L['air_gust'] else 'gusts too far above the average wind'))
    if main == 'too gusty to launch': why.append((main, f"too gusty to take off, limit {L['launch_gust']}mph"))
    if w < L['min_wind'] or main == 'too light': why.append(('too light', f'wind too light, {w}mph'))
    if main in ('rain', 'low cloud', 'too short'): why.append((main, {'too short': f"good for less than {CFG['min_hours']} hours"}.get(main, main)))
    why.sort(key=lambda x: x[0] != main)
    # A near miss fails on one thing only, and by a little.
    small = len(why) == 1 and off <= 15 and w <= L['max_wind']+2 and g <= L['air_gust']+4 and main not in ('rain', 'low cloud')
    return 'near' if small else 'no', ', '.join(x[1] for x in why)

def cap(t): return t[:1].upper()+t[1:]
def pill(level): return f'<span class="pill {level}">{LEVELS[level]}</span>'

def past(rs, sites):
    """The last ten results, newest first, with the reason for any that were wrong"""
    e = html.escape; after = {}; b = ''
    for r in read('site_after.csv'): after.setdefault(r['target'], {})[r['site']] = r
    num = lambda x: float(x) if x else ''
    for r in sorted(rs, key=lambda r: (r['target'], r['issued']), reverse=True)[:10]:
        d = date.fromisoformat(r['target']); then = after.get(r['target'], {}); ok = int(r['right']); why = ''
        if not ok and r['source'] == 'model' and r['pick'] in then:
            t = then[r['pick']]; t = t | {k: round(num(t[k])) if t[k] else '' for k in ('wind', 'gust', 'dir', 'drive', 'xc', 'confidence')} | {'fly': int(t['fly'])}
            why = grade(t, sites[r['pick']], r['target'])[1]
        elif not ok and r['source'] == 'model': why = 'flyable after all: '+', '.join(n for n, t in then.items() if t['fly'] == '1')
        elif not ok: why = "pilots' reports or Rich's log said otherwise"
        said = 'Non-flying' if r['pick'] == 'NON-FLYING' else r['pick']; when = {'0': 'same morning', '1': 'one day ahead', '2': 'two days ahead'}[r['lead']]
        b += f"<tr><td>{d:%a} {d.day} {d:%b}<small>{when}</small><td>{e(said)}<td><span class=\"pill {'good' if ok else 'no'}\">{'Right' if ok else 'Wrong'}</span><small>{e(cap(why))}</small></tr>"
    return f'<table><tr><th>Day<th>Forecast<th>Result</tr>{b}</table>' if b else '<p>The first results will show here once a forecast day has passed.</p>'

def page(now, view, rs, fa, oa):
    e = html.escape; ob = {(o['date'], o['airfield'], o['hour']): o for o in oa}; err = {}; b = ''
    sites = {s['name']: s for s in json.loads((D/'sites.json').read_text())}
    for f in fa:
        o = ob.get((f['target'], f['airfield'], f['hour']))
        if o: err.setdefault(f['lead'], []).append(abs(float(f['wind'])-float(o['wind'])))
    for day, (p, rows) in view.items():
        d = date.fromisoformat(day); marks = {r['site']: grade(r, sites[r['site']], day) for r in rows}; level, why = marks[p['site']] if p else ('no', '')
        b += f'<section class="day {level}"><h2>{d:%A} {d.day} {d:%B}</h2>'
        if p:
            b += (f"<p class=big>{e(p['site'])}, {p['start']}:00 to {p['end']}:00 {pill(level)}</p><p><strong>{e(cap(why))}.</strong></p><p>{p['wind']}mph from {compass(p['dir'])}, gusts to {p['gust']}mph. {p['drive']} minute drive. "
                  f"Models agreeing: {p['confidence']}%. XC score: {p['xc']} out of 100.</p>"+(f"<p><strong>{e(sites[p['site']]['warn'])}</strong></p>" if sites[p['site']].get('warn') else ''))
        else:
            near = [r for r in rows if marks[r['site']][0] in ('maybe', 'near')]
            b += '<p class=big>Non-flying day</p><p><strong>'+('No site is worth the trip. The closest calls are below.' if near else 'Every open site is ruled out.')+'</strong></p>'
            b += ''.join(f"<p>{pill(marks[r['site']][0])} {e(r['site'])}, {r['drive']} min: {e(marks[r['site']][1])}.</p>" for r in sorted(near, key=lambda r: (marks[r['site']][0] != 'maybe', r['drive']))[:5])
        also = sorted((r for r in rows if r['fly'] and r is not p), key=lambda r: (r['xc'] >= xc_needed(r['drive']), rank(r)), reverse=True)[:5] if p else []
        b += ''.join(f"<p>{pill(marks[r['site']][0])} Also {e(r['site'])}, {r['drive']} min: {e(marks[r['site']][1])}.</p>" for r in also)
        b += f"<details><summary>All {len(rows)} sites and why</summary><table><tr><th>Site<th>Wind<th>Result</tr>"
        for r in sorted(rows, key=lambda r: (list(LEVELS).index(marks[r['site']][0]), r['drive'])):
            m, t = marks[r['site']]; wind = f"{r['wind']}mph {compass(r['dir'])}<small>gusts {r['gust']}</small>" if r['wind'] != '' else ''
            b += f"<tr><td>{e(r['site'])}<small>{r['drive']} min, {e(sites[r['site']]['club'])}</small><td>{wind}<td>{pill(m)}<small>{e(cap(t))}</small></tr>"
        b += '</table></details></section>'
    b += '<section><h2>Was the forecast right?</h2>'+past(rs, sites)
    for k, n in (('2', 'Two days ahead'), ('1', 'One day ahead'), ('0', 'Same morning')):
        q = [int(r['right']) for r in rs if r['lead'] == k]; b += f'<p>{n}: '+(f'{sum(q)} right out of {len(q)}' if q else 'no results yet')
        b += f'. Wind speed at airfields was out by {st.mean(err[k]):.1f}mph on average.</p>' if err.get(k) else '.</p>'
    key = ''.join(f'<li>{pill(k)} {t}</li>' for k, t in (('good', 'everything suits'), ('maybe', 'flyable, with something to watch'), ('near', 'ruled out by one thing, and only just'), ('no', 'ruled out'), ('shut', 'site not available')))
    (ROOT/'index.html').write_text(f"""<!DOCTYPE html><html lang=en-GB><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><meta name=robots content=noindex><title>Flying forecast from Yeovil</title>
<style>body{{font:17px/1.5 system-ui,sans-serif;max-width:46rem;margin:auto;padding:1rem;color:#17212b;background:#f5f7f9}}section{{background:#fff;padding:1rem 1.2rem;margin:1rem 0;border-radius:8px}}h1{{font-size:1.5rem}}h2{{font-size:1.15rem;margin:0}}p{{margin:.5rem 0}}
.big{{font-size:1.4rem;font-weight:700}}.day{{border-top:8px solid}}.day.good{{border-color:#1e8e4a}}.day.maybe{{border-color:#f2c811}}.day.no{{border-color:#c62f2f}}
.pill{{display:inline-block;padding:0 .55rem;border-radius:4px;font-size:.9rem;font-weight:700;white-space:nowrap}}.pill.good{{background:#1b7f42;color:#fff}}.pill.maybe{{background:#f7d53b;color:#17212b}}.pill.near{{background:#f59542;color:#17212b}}.pill.no{{background:#bf2b2b;color:#fff}}.pill.shut{{background:#d5dbe1;color:#17212b}}
ul{{list-style:none;padding:0;margin:.5rem 0}}li{{margin:.3rem 0}}summary{{cursor:pointer;padding:.5rem 0;font-weight:600}}table{{border-collapse:collapse;width:100%}}td,th{{text-align:left;vertical-align:top;padding:.45rem .6rem .45rem 0;border-bottom:1px solid #dde3e8}}small{{display:block;font-size:.88rem;color:#46525e}}</style>
<h1>Flying forecast from Yeovil</h1><p>Updated {now.day} {now:%B %Y, %H:%M}. A planning aid only. Check NOTAMs, club site status and the live wind before you fly.</p><ul>{key}</ul>{b}</section>
<p>Weather data by <a href="https://open-meteo.com/">Open-Meteo</a>. Drive times from OpenStreetMap data. Airfield readings from aviationweather.gov.</p></html>""")

if __name__ == '__main__': main()
