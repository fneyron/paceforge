"""Measured capillary blood lactate, not sweat, wearable thresholds or fatigue.

Plot observations in acquisition order. No universal 2/4 mmol/L zones or recovery penalty. Protocol and
sampling context must stay visible. Two thresholds are computed from an incremental test that fits the
published protocols (`thresholds`, docs/lactate-seuils.md): LT1 by the log-log method (Beaver 1985) and LT2 by
Log-Poly-ModDmax (Jamnick 2018: the closest estimate of the maximal lactate steady state, 4-min stages).
"""
import math
from datetime import date, timedelta

from app.services import viz

# The test the methods were validated on (Jamnick 2018: 3- to 10-min stages, the best MLSS estimate with 4 min;
# a cubic fit and two log-log segments need enough points): below these, no threshold is drawn.
MIN_STAGES = 5  # (H) a cubic has 4 coefficients; one point more than it needs
MIN_STAGE_MIN = 3.0  # Jamnick 2018's shortest stage after the 1-min ramp; LT power fell as stages lengthened


def number(value, lo, hi, name):
    try:
        n = float(str(value).strip().replace(',', '.'))
    except (TypeError, ValueError):
        raise ValueError(f'{name} : saisis un nombre.') from None
    if not math.isfinite(n) or not lo <= n <= hi:
        raise ValueError(f'{name} : valeur attendue entre {lo} et {hi}.')
    return n


def intensity(value, mode):
    if str(value).strip().lower() in ('repos', '0'):
        return 0.0
    if mode == 'pace':
        try:
            m, s = str(value).strip().split(':')
            seconds = int(m)*60 + int(s)
            if not 0 <= int(s) < 60 or not 90 <= seconds <= 1800:
                raise ValueError()
            return 3600/seconds  # km/h, even when the input is pace
        except (ValueError, TypeError):
            raise ValueError('Allure : utilise min:sec, par exemple 5:00, ou « repos ».') from None
    return number(value, 0, 2500 if mode == 'power' else 40, 'Puissance' if mode == 'power' else 'Vitesse')


def effort_label(value, mode):
    if value == 0:
        return 'Repos'
    if mode == 'pace':
        m, s = divmod(round(3600/value), 60)
        return f'{m}:{s:02d}'
    return f'{value:g}'.replace('.', ',')


def parse(form, today=None):
    mode = form.get('mode')
    if mode not in ('pace', 'speed', 'power'):
        raise ValueError('Choisis une allure, une vitesse ou une puissance.')
    try:
        tested_on = date.fromisoformat(form.get('tested_on', ''))
    except ValueError:
        raise ValueError('Renseigne la date du test.') from None
    if not date(1970,1,1) <= tested_on <= (today or date.today())+timedelta(days=1):
        raise ValueError('La date du test est hors de la période autorisée.')
    data = dict(tested_on=tested_on, mode=mode)
    for key, label, limit in (('device', 'Lecteur', 80), ('protocol', 'Protocole', 160), ('notes', 'Contexte', 1000)):
        value = str(form.get(key, '')).strip()
        if len(value) > limit or (key != 'notes' and not value):
            raise ValueError(f'{label} : entre 1 et {limit} caractères.' if key != 'notes' else 'Contexte : 1 000 caractères maximum.')
        data[key] = value
    columns = {k: form.getlist(k) for k in ('intensity', 'lactate', 'hr', 'minutes')}
    if len({len(v) for v in columns.values()}) != 1 or not 1 <= len(columns['lactate']) <= 30:
        raise ValueError('Ajoute de 1 à 30 paliers.')
    rows = []
    for i in range(len(columns['lactate'])):
        values = {k: str(v[i]).strip() for k,v in columns.items()}
        if not any(values.values()):
            continue
        if not values['lactate'] or not values['intensity']:
            raise ValueError(f'Palier {i+1} : renseigne l’intensité et le lactate.')
        rows.append(dict(intensity=intensity(values['intensity'], mode),
                         lactate=number(values['lactate'], .1, 30, f'Lactate du palier {i+1} (mmol/L)'),
                         hr=number(values['hr'], 25, 230, 'FC (bpm)') if values['hr'] else None,
                         minutes=number(values['minutes'], .1, 180, 'Durée du palier (min)') if values['minutes'] else None))
    if not rows:
        raise ValueError('Renseigne au moins un palier.')
    # The reader's verified published range; LO/HI cannot become a made-up number.
    if data['device'].strip().casefold() == 'lactate pro 2' and any(not .5 <= r['lactate'] <= 25 for r in rows):
        raise ValueError('Lactate Pro 2 : saisis une valeur mesurée entre 0,5 et 25 mmol/L. LO et HI ne sont pas des valeurs numériques.')
    data['stages'] = rows
    return data


def compatible(a, b):
    # We still show both contexts; matching text cannot establish equal conditions.
    return (a.id != b.id and (a.mode == 'power') == (b.mode == 'power')
            and a.protocol.casefold().strip() == b.protocol.casefold().strip()
            and a.device.casefold().strip() == b.device.casefold().strip()
            and [r.get('minutes') for r in a.stages] == [r.get('minutes') for r in b.stages]
            and all(r.get('minutes') is not None for r in a.stages))


def number_label(value):
    return f'{value:.2f}'.rstrip('0').rstrip('.').replace('.', ',')


def chart(test, previous=None, levels=None):
    tests = [test] + ([previous] if previous else [])
    efforts = sorted({r['intensity'] for t in tests for r in t.stages})
    pad = max((efforts[-1]-efforts[0])*.06, .5 if test.mode != 'power' else 5)
    xmin, xmax = max(0, efforts[0]-pad), efforts[-1]+pad
    ymax = max([r['lactate'] for t in tests for r in t.stages]+[2])*1.12
    x = lambda v: round(34+(v-xmin)/(xmax-xmin)*270, 2)
    y = lambda v: round(158-v/ymax*138, 2)
    curves = []
    for t in tests:
        pts = [dict(x=x(r['intensity']), y=y(r['lactate']), **r, label=number_label(r['intensity'])) for r in t.stages]
        curves.append(dict(points=pts, path=' '.join(f"{'M' if i == 0 else 'L'} {p['x']} {p['y']}" for i,p in enumerate(pts)),
                           date=viz.d_full(t.tested_on), previous=t is previous))
    unit = 'W' if test.mode == 'power' else 'km/h'
    ticks = sorted({efforts[round(i*(len(efforts)-1)/3)] for i in range(4)})
    # the two thresholds of this test, as vertical marks (the comparison test keeps its own on its own page)
    marks = [dict(x=x(levels[k]['intensity']), name=name) for k, name in (('lt1', 'S1'), ('lt2', 'S2'))
             if levels and k in levels]
    return dict(curves=curves, unit=unit, marks=marks, input_unit={'pace': 'min/km', 'speed': 'km/h', 'power': 'W'}[test.mode],
                xt=[dict(x=x(v), label=number_label(v)) for v in ticks],
                yt=[dict(y=y(v), label=f'{v:.1f}'.replace('.',',')) for v in (0, ymax/3, ymax*2/3, ymax)])


def form_values(test=None):
    if test is None:
        return dict(tested_on=date.today().isoformat(), mode='pace', device='Lactate Pro', protocol='', notes='',
                    stages=[dict(intensity='', lactate='', hr='', minutes='') for _ in range(5)])
    return dict(tested_on=test.tested_on.isoformat(), mode=test.mode, device=test.device, protocol=test.protocol, notes=test.notes,
                stages=[dict(intensity=effort_label(r['intensity'], test.mode), lactate=r['lactate'],
                             hr=r.get('hr') or '', minutes=r.get('minutes') or '') for r in test.stages])


def _polyfit(x, y, degree):
    """Least squares polynomial (coefficients from the constant up), x centred and scaled for a well-conditioned
    solve; returns the function. Pure Python: the stages are at most 30 points."""
    mid, half = (x[0] + x[-1]) / 2, ((x[-1] - x[0]) / 2) or 1.0
    u = [(v - mid) / half for v in x]
    n = degree + 1
    a = [[sum(t ** (i + j) for t in u) for j in range(n)] + [sum(yy * t ** i for t, yy in zip(u, y))] for i in range(n)]
    for c in range(n):  # Gauss-Jordan with partial pivoting
        p = max(range(c, n), key=lambda r: abs(a[r][c]))
        if abs(a[p][c]) < 1e-12:
            return None
        a[c], a[p] = a[p], a[c]
        for r in range(n):
            if r != c:
                f = a[r][c] / a[c][c]
                a[r] = [vr - f * vc for vr, vc in zip(a[r], a[c])]
    coef = [a[i][n] / a[i][i] for i in range(n)]
    return lambda v: sum(k * ((v - mid) / half) ** i for i, k in enumerate(coef))


def _line(x, y):
    mx, my = sum(x) / len(x), sum(y) / len(y)
    sxx = sum((v - mx) ** 2 for v in x)
    slope = sum((v - mx) * (w - my) for v, w in zip(x, y)) / sxx
    return slope, my - slope * mx


def _log_log(x, y):
    """LT1, Beaver 1985: two straight lines in log(lactate) against log(intensity) that share the stage between
    them, the split with the lowest residual sum of squares; the threshold is where the two lines cross, None when
    they cross outside the stages. Three stages at least on each line: a line through two has no residual and
    would win every search (as lactater does it, Mattioni Maturana)."""
    lx, ly = [math.log(v) for v in x], [math.log(v) for v in y]
    best = None
    for k in range(2, len(x) - 2):  # the shared stage k: stages 0..k and k..n-1, three at least each
        parts = ((0, k + 1), (k, len(x)))
        fits = [_line(lx[a:b], ly[a:b]) for a, b in parts]
        rss = sum((s * lx[i] + c - ly[i]) ** 2 for (s, c), (a, b) in zip(fits, parts) for i in range(a, b))
        if best is None or rss < best[0]:
            best = (rss, fits)
    (s1, c1), (s2, c2) = best[1]
    if s2 <= s1:  # no upward break: lactate does not rise faster past a point
        return None
    meet = math.exp((c1 - c2) / (s2 - s1))
    return meet if x[0] <= meet <= x[-1] else None


def _interp(x, values, at):
    pairs = [(a, v) for a, v in zip(x, values) if v is not None]
    for (a, va), (b, vb) in zip(pairs, pairs[1:]):
        if a <= at <= b:
            return va + (vb - va) * (at - a) / (b - a)
    return None


def level_label(at, mode):
    return {'pace': effort_label(at, 'pace'), 'power': str(round(at))}.get(mode, number_label(round(at, 1)))


def thresholds(test):
    """{'lt1': …, 'lt2': …} at the intensities of the athlete's own test, or {'missing': why not}.

    LT2, Log-Poly-ModDmax (Jamnick 2018): a cubic fitted to the stages; the chord from the curve at LT1 to the
    last stage; the threshold is the point of the curve farthest below the chord (Bishop 1998's ModDmax with the
    log-log threshold as its start). Its intensity is the same whatever the units, the farthest point in distance
    being the farthest in height."""
    effort = [r for r in test.stages if r['intensity'] > 0]
    if len(effort) < MIN_STAGES:
        return dict(missing=f'Il faut au moins {MIN_STAGES} paliers d’effort pour calculer les seuils.')
    if any(b['intensity'] <= a['intensity'] for a, b in zip(effort, effort[1:])):
        return dict(missing='Les paliers doivent être de plus en plus intenses, dans l’ordre du test.')
    if any(r.get('minutes') is None or r['minutes'] < MIN_STAGE_MIN for r in effort):
        return dict(missing='Renseigne la durée de chaque palier : 3 minutes au moins, 4 de préférence.')
    x = [float(r['intensity']) for r in effort]
    y = [float(r['lactate']) for r in effort]
    lt1 = _log_log(x, y)
    curve = _polyfit(x, y, 3)
    if lt1 is None or curve is None or y[-1] - min(y) < 1.0:  # (H) no clear rise: the test stopped too early
        return dict(missing='Le lactate ne monte pas assez : termine le test par des paliers durs.')
    y0, y1 = curve(lt1), y[-1]
    step = (x[-1] - lt1) / 400
    gaps = [(y0 + (v - lt1) * (y1 - y0) / (x[-1] - lt1) - curve(v), v) for v in (lt1 + i * step for i in range(1, 400))]
    gap, lt2 = max(gaps) if gaps else (0, None)
    if gap <= 0:
        return dict(missing='La courbe ne montre pas de second seuil : ajoute des paliers plus durs.')
    out = dict(unit={'pace': 'min/km', 'speed': 'km/h', 'power': 'W'}[test.mode])
    for key, at in (('lt1', lt1), ('lt2', lt2)):
        hr = _interp(x, [r.get('hr') for r in effort], at)
        out[key] = dict(intensity=at, label=level_label(at, test.mode),
                        lactate=number_label(round(_interp(x, y, at), 1)), hr=round(hr) if hr is not None else None)
    return out


def history(tests, limit=5):
    """The latest test's thresholds beside those of the earlier tests it compares with (`compatible`: same sport,
    reader, protocol and stage durations; the thresholds depend on the protocol, Jamnick 2018), newest first; and
    how far S2 moved since the one before, in the test's own unit (s/km for a pace, said faster or slower).
    None when the latest test has no thresholds."""
    if not tests:
        return None
    latest = tests[0]
    levels = thresholds(latest)
    if 'lt1' not in levels:
        return None
    rows = [(latest, levels)]
    for test in tests[1:]:
        if len(rows) == limit:
            break
        if compatible(latest, test):
            other = thresholds(test)
            if 'lt1' in other:
                rows.append((test, other))
    change = None
    if len(rows) > 1:
        now, before = rows[0][1]['lt2']['intensity'], rows[1][1]['lt2']['intensity']
        if latest.mode == 'pace':
            seconds = round(3600 / now - 3600 / before)
            change = f"{abs(seconds)} s/km {'plus vite' if seconds < 0 else 'plus lent'}" if seconds else 'stable'
        else:
            step = now - before
            size = round(abs(step)) if latest.mode == 'power' else round(abs(step), 1)
            unit = 'W' if latest.mode == 'power' else 'km/h'
            change = f"{'+' if step > 0 else '−'}{number_label(size)} {unit}" if size else 'stable'
    # pace and speed tests compare (`compatible`): every row in the latest test's unit
    return dict(rows=[dict(test=t, **{k: level_label(lv[k]['intensity'], latest.mode) for k in ('lt1', 'lt2')})
                      for t, lv in rows],
                unit=levels['unit'], change=change, since=rows[1][0].tested_on if len(rows) > 1 else None)
