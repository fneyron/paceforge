"""Field tests of muscle strength-endurance for runners, entered by the athlete (docs/tests-musculaires.md).

One leg (or one side) at a time, to see a gap between the two, and a published reference where one exists:
- calves: single-leg heel raise to failure, 30 per minute (Hébert-Losier 2017; norms: Sleeswijk Visser 2025);
- hamstrings: single-leg bridge, heel on a box (Freckleton 2014);
- power: single-leg hop for distance, read against the other leg only (Noyes 1991);
- trunk: side bridge, back extension (Biering-Sørensen) and flexion holds, read by McGill's ratios (McGill 1999).
A gap of more than 10 % between the legs is flagged (the limb symmetry index of 90 % used in return-to-sport
criteria); McGill's side-to-side gap is 5 %. These tests find gaps and follow progress; alone they predict injury
poorly, which the page says. No score, no injury risk, nothing estimated: only what was measured.
"""
import math
from datetime import date, timedelta

LEG_GAP = 10.0  # % between the legs (limb symmetry index below 90 %)
SIDE_GAP = 5.0  # % between the two side bridges (McGill 1999: right/left within 0.05 of 1)

TESTS = (
    dict(key='calf', name='Mollets', how='Montées sur la pointe d’un pied', unit='rép.', hi=200, sides=True,
         gap=LEG_GAP, low=13, mid=25,
         count='montées', goal='Compte combien de fois tu montes sur la pointe d’un seul pied.',
         steps=('Pieds nus, sur une jambe, genou tendu, le bout des doigts contre un mur pour l’équilibre.',
                'Monte le plus haut possible, puis redescends : une montée toutes les 2 secondes (métronome à 60).',
                'Arrête quand tu ne tiens plus le rythme ou la hauteur, puis change de jambe.'),
         ref='Adultes : médiane 25 répétitions (hommes 26, femmes 24) ; 95 % font entre 13 et 50 '
             '(Sleeswijk Visser 2025, 495 adultes). Une différence de moins de 6 répétitions d’un test à l’autre '
             'peut venir de la mesure.'),
    dict(key='bridge', name='Ischio-jambiers', how='Pont sur une jambe, talon surélevé', unit='rép.', hi=200,
         sides=True, gap=LEG_GAP, low=20, mid=25,
         count='montées', goal='Compte combien de fois tu lèves les fesses en poussant sur un seul talon.',
         steps=('Sur le dos, un talon posé sur un support stable d’environ 60 cm, genou légèrement plié. '
                'L’autre jambe à la verticale, bras croisés sur la poitrine.',
                'Lève les fesses jusqu’à avoir la hanche tendue, touche le sol sans t’y reposer, recommence.',
                'Arrête quand tu ne montes plus aussi haut, puis change de jambe.'),
         ref='Repères : moins de 20 faible, 25 moyen, plus de 30 bon. Les footballeurs blessés ensuite aux ischios '
             'tournaient autour de 20 (Freckleton 2014).'),
    dict(key='hop', name='Puissance', how='Saut en longueur sur une jambe', unit='cm', hi=400, sides=True, gap=LEG_GAP,
         low=None, mid=None,
         count='cm', goal='Mesure la distance que tu sautes sur un seul pied.',
         steps=('Debout sur une jambe, saute le plus loin possible vers l’avant.',
                'Atterris sur le même pied et reste stable 2 secondes, sinon l’essai ne compte pas.',
                'Mesure du bout du pied au départ jusqu’au talon à l’arrivée. Garde le meilleur de 3 essais.'),
         ref='Pas de norme qui vaille pour tous : on compare les deux jambes (Noyes 1991).'),
    dict(key='side', name='Gainage latéral', how='Planche latérale', unit='s', hi=900, sides=True, gap=SIDE_GAP,
         low=None, mid=None,
         count='secondes', goal='Chronomètre combien de temps tu tiens en appui sur un avant-bras.',
         steps=('Sur le côté, en appui sur l’avant-bras et le bord des pieds, jambes tendues.',
                'Décolle la hanche : tête, hanche et pieds sur une même ligne.',
                'Chronomètre jusqu’à ce que la hanche descende, puis change de côté. '
                'Gauche = en appui sur le bras gauche.'),
         ref='Les deux côtés à 5 % près (McGill 1999).'),
    dict(key='extensor', name='Dos', how='Buste tenu dans le vide', unit='s', hi=900, sides=False,
         low=None, mid=None,
         count='secondes', goal='Chronomètre combien de temps tu tiens le buste à l’horizontale, dans le vide. '
              'À faire à deux.',
         steps=('Allongé sur le ventre au bord d’un banc ou d’un lit ferme, le bassin sur le bord et le buste dans le '
                'vide. Quelqu’un tient tes jambes.',
                'Croise les bras sur la poitrine et place le buste à l’horizontale.',
                'Chronomètre jusqu’à ce que le buste descende.'),
         ref='Lu avec les deux autres tenues du tronc (ratios de McGill).'),
    dict(key='flexor', name='Abdominaux', how='Buste tenu incliné, sans dossier', unit='s', hi=900, sides=False,
         low=None, mid=None,
         count='secondes', goal='Chronomètre combien de temps tu tiens le buste incliné en arrière, sans dossier. '
              'À faire à deux.',
         steps=('Assis au sol, genoux pliés à angle droit, bras croisés, le dos contre un support incliné à 60°. '
                'Quelqu’un tient tes pieds.',
                'Quelqu’un recule le support de 10 cm : garde la même position.',
                'Chronomètre jusqu’à ce que ton buste change de position.'),
         ref='Lu avec les deux autres tenues du tronc (ratios de McGill).'),
)
BY_KEY = {t['key']: t for t in TESTS}
SIDES = (('left', 'gauche'), ('right', 'droite'))


def number_label(value):
    return f'{value:g}'.replace('.', ',')


def _number(value, hi, name):
    try:
        n = float(str(value).strip().replace(',', '.'))
    except (TypeError, ValueError):
        raise ValueError(f'{name} : saisis un nombre.') from None
    if not math.isfinite(n) or not 0 <= n <= hi:
        raise ValueError(f'{name} : valeur attendue entre 0 et {hi}.')
    return round(n, 1)


def parse(form, today=None):
    try:
        tested_on = date.fromisoformat(str(form.get('tested_on', '')))
    except ValueError:
        raise ValueError('Renseigne la date des tests.') from None
    if not date(1970, 1, 1) <= tested_on <= (today or date.today()) + timedelta(days=1):
        raise ValueError('La date des tests est hors de la période autorisée.')
    notes = str(form.get('notes', '')).strip()
    if len(notes) > 1000:
        raise ValueError('Contexte : 1 000 caractères maximum.')
    results = {}
    for t in TESTS:
        fields = [(side, f"{t['key']}_{side}", f"{t['name']} {word}") for side, word in SIDES] if t['sides'] \
            else [('value', t['key'], t['name'])]
        raw = {side: str(form.get(name, '')).strip() for side, name, _ in fields}
        if not any(raw.values()):
            continue
        if t['sides'] and not all(raw.values()):
            raise ValueError(f"{t['name']} : saisis les deux côtés, pour les comparer.")
        results[t['key']] = {side: _number(raw[side], t['hi'], label) for side, _, label in fields}
    if not results:
        raise ValueError('Saisis au moins un test.')
    return dict(tested_on=tested_on, notes=notes, results=results)


def form_values(test=None):
    values = {'tested_on': date.today().isoformat(), 'notes': ''}
    if test is not None:
        values.update(tested_on=test.tested_on.isoformat(), notes=test.notes)
        for key, sides in (test.results or {}).items():
            for side, v in sides.items():
                values[key if side == 'value' else f'{key}_{side}'] = number_label(v)
    return values


def gap(left, right):
    """% by which the weaker side is below the stronger (100 − limb symmetry index)."""
    strong = max(left, right)
    return 0.0 if strong <= 0 else round((strong - min(left, right)) / strong * 100, 1)


def rows(test, previous=None):
    """The measured tests, each with its gap between sides, its reference and the previous session's values."""
    out = []
    for t in TESTS:
        got = (test.results or {}).get(t['key'])
        if not got:
            continue
        before = ((previous.results or {}).get(t['key']) if previous else None) or {}
        row = dict(key=t['key'], name=t['name'], how=t['how'], unit=t['unit'], ref=t['ref'], sides=t['sides'],
                   previous=before or None)
        if t['sides']:
            left, right = got['left'], got['right']
            g = gap(left, right)
            row.update(left=left, right=right, gap=g, uneven=g > t['gap'], limit=t['gap'],
                       weak=None if left == right else ('gauche' if left < right else 'droite'))
            if t['low'] is not None:
                row['below'] = [word for side, word in SIDES if got[side] < t['low']]
            row['chart'] = _bars(t, left, right, before)
        else:
            row['value'] = got['value']
        out.append(row)
    return out


def _bars(t, left, right, before):
    """A butterfly row: the left leg to the left of the middle, the right to the right, on the same scale."""
    span = max([left, right, t['mid'] or 0] + [before.get(s, 0) for s, _ in SIDES]) * 1.15 or 1
    half = 130  # px either side of the middle (x = 166) of a 332-wide row

    def w(v):
        return round(v / span * half, 1)
    bars = dict(left=w(left), right=w(right), mid=w(t['mid']) if t['mid'] else None,
                prev_left=w(before['left']) if 'left' in before else None,
                prev_right=w(before['right']) if 'right' in before else None)
    # each value written beyond everything drawn on its side, never over a mark
    for side in ('left', 'right'):
        bars[f'{side}_text'] = max(v for v in (bars[side], bars['mid'], bars[f'prev_{side}']) if v is not None)
    return bars


def trunk_ratios(test):
    """McGill 1999's targets: flexion/extension below 1.0, each side bridge/extension below 0.75."""
    r = test.results or {}
    ext = (r.get('extensor') or {}).get('value')
    out = []
    if ext:
        flex = (r.get('flexor') or {}).get('value')
        if flex is not None:
            out.append(dict(label='Flexion / extension', value=round(flex / ext, 2), target=1.0))
        side = r.get('side')
        if side:
            for s, word in SIDES:
                out.append(dict(label=f'Planche {word} / extension', value=round(side[s] / ext, 2), target=0.75))
    for item in out:
        item['ok'] = item['value'] < item['target']
        item['text'] = number_label(item['value'])
        item['target_text'] = number_label(item['target'])
    return out


def to_work(test):
    """What the session says to work on, in the order of the tests: a gap beyond its limit, a side below the
    reference, a trunk ratio off McGill's target. Empty when nothing stands out."""
    out = []
    for row in rows(test):
        if row.get('uneven'):
            out.append(f"{row['name']} : côté {row['weak']} {number_label(row['gap'])} % en dessous")
        elif row.get('below'):
            out.append(f"{row['name']} : sous le repère ({', '.join(row['below'])})")
    for item in trunk_ratios(test):
        if not item['ok']:
            out.append(f"Tronc : {item['label'].lower()} {item['text']} (visé : moins de {item['target_text']})")
    return out
