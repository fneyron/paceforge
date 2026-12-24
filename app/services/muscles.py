"""Field tests of muscle strength-endurance for runners, entered by the athlete (docs/tests-musculaires.md).

One leg (or one side) at a time, to see a gap between the two, and a published reference where one exists:
- calves: single-leg heel raise to failure, 30 per minute (Hébert-Losier 2017; norms: Sleeswijk Visser 2025);
- hamstrings: single-leg bridge, heel on a box (Freckleton 2014);
- power: single-leg hop for distance, read against the other leg only (Noyes 1991);
- trunk: side bridge, back extension (Biering-Sørensen) and flexion holds, read by McGill's ratios (McGill 1999).
A gap of more than 10 % between the legs is flagged (the limb symmetry index of 90 % used in return-to-sport
criteria); McGill's side-to-side gap is 5 %. These tests find gaps and follow progress; alone they predict injury
poorly, which the page says. No score, no injury risk, nothing estimated: only what was measured. Each weak point gets
one exercise from the literature, which the plan's strength sessions take (services/strength).
"""
import math
from datetime import date, timedelta

LEG_GAP = 10.0  # % between the legs (limb symmetry index below 90 %)
CALF_ERROR = 6  # heel raises: a smaller difference can be the measure's own (Hébert-Losier 2024)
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
STATES = {'weak': 'À renforcer', 'uneven': 'Écart entre les côtés', 'ok': 'Bon', 'noted': 'Noté'}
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


def _reading(t, got, before):
    """One measured test in plain words: its state ('weak', 'uneven', 'ok' or 'noted') and the sentence that says it."""
    left, right = got['left'], got['right']
    g, weak = gap(left, right), 'gauche' if left < right else 'droite'
    uneven = g > t['gap']
    low = [word for side, word in SIDES if t['low'] is not None and got[side] < t['low']]
    limb = 'côté' if t['key'] == 'side' else 'jambe'
    other = {'gauche': 'droite', 'droite': 'gauche'}[weak]
    said = []
    if low:
        said.append(f"{'Tes deux jambes sont' if len(low) == 2 else f'Ta jambe {low[0]} est'} sous le repère de "
                    f"{t['low']} montées.")
    if uneven:
        said.append(f"Ta jambe {weak} fait {number_label(g)} % de moins que la {other}." if limb == 'jambe' else
                    f"Ton côté {weak.replace('droite', 'droit')} tient {number_label(g)} % de moins que l’autre.")
        if t['key'] == 'calf' and abs(left - right) < CALF_ERROR:
            said.append(f"Un écart de moins de {CALF_ERROR} montées peut venir de la mesure : refais le test pour le "
                        "confirmer.")
    if not said:
        near = 'Tes deux jambes sont proches' if limb == 'jambe' else 'Tes deux côtés sont proches'
        said.append(f"{near} et au-dessus du repère de {t['low']} montées." if t['low'] is not None else f'{near}.')
    return dict(state='weak' if low else 'uneven' if uneven else 'ok', text=' '.join(said), uneven=uneven, below=low,
                gap=g, weak=weak if left != right else None)


def _trunk_reading(key, test):
    """The back and the abdominals, read against each other and the side bridges (McGill 1999)."""
    r = test.results or {}
    ratios = trunk_ratios(test)
    off = [q for q in ratios if not q['ok']]
    if key == 'flexor':
        if not any(q['label'].startswith('Flexion') for q in ratios):
            return dict(state='noted', text='À comparer avec le test du dos, quand tu l’auras fait.')
        if ratios[0] in off:
            return dict(state='ok', label='Bon',
                        text='Ils tiennent plus longtemps que ton dos : c’est lui qu’il faut renforcer.')
        return dict(state='ok', text='Ils tiennent moins longtemps que ton dos : c’est l’équilibre attendu.')
    if not ratios:
        return dict(state='noted', text='À comparer avec la planche et les abdominaux, quand tu les auras faits.')
    if not off:
        return dict(state='ok', text='Il tient plus longtemps que le reste du tronc : c’est l’équilibre attendu.')
    if off[0]['label'].startswith('Flexion'):
        return dict(state='weak', text=f"Il tient {number_label(r['extensor']['value'])} s, tes abdominaux "
                    f"{number_label(r['flexor']['value'])} s. Sans mal de dos, c’est d’habitude le dos qui tient "
                    'le plus longtemps.')
    return dict(state='weak', text='Il tient peu par rapport à ta planche latérale. Sans mal de dos, la planche dure '
                'd’habitude moins des trois quarts du temps du dos.')


def rows(test, previous=None):
    """The measured tests, each read in plain words; what needs work first, then in the order of the tests."""
    out = []
    for t in TESTS:
        got = (test.results or {}).get(t['key'])
        if not got:
            continue
        before = ((previous.results or {}).get(t['key']) if previous else None) or {}
        row = dict(key=t['key'], name=t['name'], unit=t['unit'], ref=t['ref'], sides=t['sides'],
                   previous=before or None)
        if t['sides']:
            top = max([got['left'], got['right'], t['low'] or 0]) or 1
            row.update(_reading(t, got, before), left=got['left'], right=got['right'], low=t['low'],
                       bars=[dict(word=word.capitalize(), value=got[side], before=before.get(side),
                                  width=round(got[side] / top * 100, 1)) for side, word in SIDES],
                       mark=round(t['low'] / top * 100, 1) if t['low'] else None)
        else:
            row.update(_trunk_reading(t['key'], test), value=got['value'])
        row['label'] = row.get('label') or (
            STATES[row['state']] if row['state'] != 'ok' or t['low'] is not None else 'Équilibré')
        out.append(row)
    return sorted(out, key=lambda row: {'weak': 0, 'uneven': 1}.get(row['state'], 2))


def weak_points(rows):
    """The weak points named in one phrase: « ischio-jambiers, mollets (gauche), dos »."""
    names = []
    for row in rows:
        if row['state'] in ('weak', 'uneven'):
            side = row['below'][0] if len(row.get('below') or []) == 1 else row['weak'] if row.get('uneven') else None
            names.append(row['name'].lower() + (f' ({side})' if side else ''))
    return ', '.join(names)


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
    return out


# One exercise per weak point (sources and doses: docs/tests-musculaires.md). `figure`: its drawing.
EXERCISES = {
    'calf': dict(figure='step', name='Montées sur un pied, au bord d’une marche', dose='3 à 5 séries de 10 par jambe',
                 often='2 fois par semaine',
                 steps=('Debout sur une jambe, l’avant du pied sur une marche, genou tendu, une main au mur.',
                        'Descends le talon sous la marche, puis monte le plus haut possible : 2 secondes pour monter, '
                        '2 pour descendre.',
                        'Quand 10 deviennent faciles, ajoute du poids dans un sac à dos.'),
                 why='Debout, jambe tendue, le mollet grossit nettement plus qu’assis (Kinoshita 2023, 12 semaines).'),
    'hinge': dict(figure='hinge', name='Bascule sur une jambe', dose='3 séries de 8 par jambe',
                  often='2 fois par semaine',
                  steps=('Debout sur une jambe, genou à peine plié, un poids dans la main.',
                         'Penche le buste en avant, dos droit, pendant que l’autre jambe monte derrière.',
                         'Remonte en poussant la hanche vers l’avant.'),
                  why='Les extensions de hanche allongent et grossissent les ischios (Bourne 2017). '
                      'Une jambe à la fois, '
                      'pour travailler l’écart.'),
    'nordic': dict(figure='nordic', name='Nordic', dose='2 séries de 4', often='1 à 2 fois par semaine',
                   steps=('À genoux sur un tapis, quelqu’un tient tes chevilles.',
                          'Laisse-toi descendre vers l’avant le plus lentement possible, '
                          'le corps droit des genoux à la tête.',
                          'Rattrape-toi avec les mains, puis repousse-toi pour remonter.'),
                   why='Les programmes qui l’incluent divisent par deux les blessures aux ischios, surtout chez des '
                       'footballeurs (van Dyk 2019). Peu de répétitions suffisent (Ripley 2021).'),
    'hop': dict(figure='hop', name='Sauts sur une jambe', dose='3 séries de 5 par jambe', often='2 fois par semaine',
                steps=('Saute vers l’avant et atterris sur le même pied, genou souple.',
                       'Reste stable 2 secondes avant de repartir.',
                       'Commence par de petits sauts, puis allonge-les.'),
                why='L’entraînement réduit l’écart entre les jambes au saut (Bettariga 2022). Les sauts aident aussi '
                    'l’économie de course (Blagrove 2018).'),
    'side': dict(figure='side', name='Planche latérale courte',
                 dose='3 séries de 5 fois 10 secondes, chaque côté', often='4 fois par semaine',
                 steps=('En appui sur l’avant-bras, corps aligné, tiens 10 secondes.',
                        'Repose la hanche un instant, puis recommence.',
                        'Trop dur : garde les genoux au sol.'),
                 why='Des tenues de 10 secondes rendent le tronc plus rigide en 6 semaines (Lee et McGill 2015).'),
    'back': dict(figure='birddog', name='Bras et jambe opposés',
                 dose='3 séries de 5 fois 10 secondes, chaque côté', often='4 fois par semaine',
                 steps=('À quatre pattes, dos plat.',
                        'Tends un bras devant et la jambe opposée derrière, sans creuser le dos.',
                        'Tiens 10 secondes, puis change de côté.'),
                 why='Même programme de tenues courtes que la planche (Lee et McGill 2015).'),
}


def exercises(rows):
    """The exercise of each weak point, in the order of the rows."""
    out = []
    for row in rows:
        if row['state'] not in ('weak', 'uneven'):
            continue
        key = {'bridge': 'hinge' if row.get('uneven') else 'nordic', 'extensor': 'back'}.get(row['key'], row['key'])
        out.append(dict(EXERCISES[key], key=key, muscle=row['name']))
    return out


def to_work(test):
    """The weak points in one line each (Mes tests). Empty when nothing stands out."""
    return [f"{row['name']} : {row['text'][0].lower()}{row['text'][1:].split('. ')[0].rstrip('.')}"
            for row in rows(test) if row['state'] in ('weak', 'uneven')]
