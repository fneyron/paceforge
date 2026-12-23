import importlib.util
import re
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, inspect, select, text
from starlette.datastructures import FormData

from app.models.muscles import MuscleTest
from app.models.user import User
from app.services import muscles
from tests.test_mobile import login


def fields(**overrides):
    f = dict(tested_on=date.today().isoformat(), notes='Le matin', calf_left='22', calf_right='27',
             bridge_left='24', bridge_right='25', side_left='80', side_right='82', extensor='120', flexor='100')
    f.update(overrides)
    return f


def test_parse_keeps_only_what_was_measured():
    values = muscles.parse(FormData(fields(hop_left='', hop_right='')))
    assert set(values['results']) == {'calf', 'bridge', 'side', 'extensor', 'flexor'}
    assert values['results']['calf'] == {'left': 22, 'right': 27} and values['results']['extensor'] == {'value': 120}
    assert muscles.parse(FormData(fields(calf_left='22,5')))['results']['calf']['left'] == 22.5


@pytest.mark.parametrize('changes', [
    {'calf_right': ''},  # one side alone cannot be compared
    {'calf_left': '-1'}, {'calf_left': 'NaN'}, {'calf_left': 'inf'}, {'hop_left': '900', 'hop_right': '100'},
    {'tested_on': '2099-01-01'}, {'tested_on': ''}, {'notes': 'x' * 1001},
    {k: '' for k in ('calf_left', 'calf_right', 'bridge_left', 'bridge_right', 'side_left', 'side_right',
                     'extensor', 'flexor')},
])
def test_invalid_values_never_become_measurements(changes):
    with pytest.raises(ValueError):
        muscles.parse(FormData(fields(**changes)))


def test_gaps_references_and_mcgill_ratios():
    test = SimpleNamespace(**muscles.parse(FormData(fields())))
    rows = {r['key']: r for r in muscles.rows(test)}
    # calves: 22 vs 27 → the left 18.5 % below the right, beyond the 10 % limb symmetry limit
    assert rows['calf']['gap'] == 18.5 and rows['calf']['uneven'] and rows['calf']['weak'] == 'gauche'
    assert rows['calf']['below'] == []  # both above the 2.5th percentile (13)
    assert rows['bridge']['gap'] == 4.0 and not rows['bridge']['uneven']
    assert rows['side']['gap'] == 2.4 and not rows['side']['uneven']  # within McGill's 5 %
    ratios = {r['label']: r for r in muscles.trunk_ratios(test)}
    assert ratios['Flexion / extension']['value'] == 0.83 and ratios['Flexion / extension']['ok']
    assert ratios['Planche gauche / extension']['value'] == 0.67 and ratios['Planche gauche / extension']['ok']
    assert muscles.to_work(test) == ['Mollets : ta jambe gauche fait 18,5 % de moins que la droite']


def reading(**overrides):
    return {r['key']: r for r in muscles.rows(SimpleNamespace(**muscles.parse(FormData(fields(**overrides)))))}


def test_each_test_is_read_in_plain_words():
    rows = reading()
    assert next(iter(rows)) == 'calf'  # what needs work comes first
    assert rows['calf']['state'] == 'uneven' and 'refais le test' in rows['calf']['text']
    assert 'refais le test' not in reading(calf_left='20', calf_right='30')['calf']['text']
    assert rows['bridge']['label'] == 'Bon' and 'au-dessus du repère de 20 montées' in rows['bridge']['text']
    assert rows['side']['label'] == rows['extensor']['label'] == 'Équilibré'
    both = reading(bridge_left='15', bridge_right='16')['bridge']
    assert both['state'] == 'weak' and both['text'] == 'Tes deux jambes sont sous le repère de 20 montées.'
    assert 'Ton côté droit tient' in reading(side_left='80', side_right='60')['side']['text']
    back = reading(flexor='150')
    assert back['extensor']['state'] == 'weak' and 'tes abdominaux 150 s' in back['extensor']['text']
    assert back['flexor']['state'] == 'ok' and 'c’est lui qu’il faut renforcer' in back['flexor']['text']
    assert 'planche latérale' in reading(side_left='100', side_right='100')['extensor']['text']
    alone = reading(side_left='', side_right='', flexor='')['extensor']
    assert alone['state'] == 'noted'
    names = muscles.weak_points(list(reading(bridge_left='15', bridge_right='16', flexor='150').values()))
    assert names == 'ischio-jambiers, dos, mollets (gauche)'  # weak first, then the gaps
    zero = reading(calf_left='0', calf_right='0')['calf']
    assert zero['state'] == 'weak' and [b['width'] for b in zero['bars']] == [0, 0]


def test_one_exercise_per_weak_point():
    def keys(**overrides):
        return [e['key'] for e in muscles.exercises(list(reading(**overrides).values()))]
    assert keys() == ['calf'] and keys(calf_left='26') == []
    assert keys(calf_left='26', bridge_left='15', bridge_right='16') == ['nordic']  # both weak: the strongest evidence
    assert keys(calf_left='26', bridge_left='20', bridge_right='30') == ['hinge']  # a gap: one leg at a time
    assert keys(calf_left='26', flexor='150') == ['back']
    figures = Path('app/templates/partials/_muscle_figures.html').read_text(encoding='utf-8')
    assert all(f"key == '{e['figure']}'" in figures for e in muscles.EXERCISES.values())


async def test_crud_keeps_owner_csrf_and_escaped_context(client, db_session, test_user):
    assert (await client.get('/sante/muscles')).status_code == 303
    login(client, test_user)
    page = await client.get('/sante/muscles')
    assert page.status_code == 200
    # every test says how it is done beside its own fields: a drawing, a sentence and its steps
    assert page.text.count('class="pf-muscle-figs"') == page.text.count('Comment faire') == len(muscles.TESTS)
    assert all(t['goal'] in page.text and all(step in page.text for step in t['steps']) for t in muscles.TESTS)
    csrf = re.search(r'name="csrf_token" value="([^"]+)"', page.text)[1]
    f = fields(csrf_token=csrf, notes='<script>alert(1)</script>')
    assert (await client.post('/sante/muscles', data={**f, 'csrf_token': 'bad'})).status_code == 403
    saved = await client.post('/sante/muscles', data=f)
    assert saved.status_code == 303
    url = saved.headers['location']
    row = await db_session.scalar(select(MuscleTest))
    assert row.user_id == test_user.id and row.results['calf'] == {'left': 22, 'right': 27}
    response = await client.get(url)
    assert response.status_code == 200 and '&lt;script&gt;' in response.text and '<script>alert' not in response.text
    assert '18,5 % de moins' in response.text and 'Tes exercices' in response.text
    bad = {**f, 'test_id': str(row.id), 'calf_left': 'beaucoup'}
    response = await client.post('/sante/muscles', data=bad)
    assert response.status_code == 400 and 'value="beaucoup"' in response.text and row.results['calf']['left'] == 22
    fixed = {**f, 'test_id': str(row.id), 'calf_left': '26'}
    assert (await client.post('/sante/muscles', data=fixed)).status_code == 303
    assert row.results['calf']['left'] == 26
    other = User(firstname='Other')
    db_session.add(other)
    await db_session.flush()
    client.cookies.clear()
    login(client, other)
    assert (await client.get(url)).status_code == 404
    page = await client.get('/sante/muscles')
    other_csrf = re.search(r'name="csrf_token" value="([^"]+)"', page.text)[1]
    theirs = {**f, 'csrf_token': other_csrf, 'test_id': str(row.id)}
    assert (await client.post('/sante/muscles', data=theirs)).status_code == 404
    assert (await client.post(url + '/supprimer', data={'csrf_token': other_csrf})).status_code == 404
    client.cookies.clear()
    login(client, test_user)
    page = await client.get(url + '/modifier')
    csrf = re.search(r'name="csrf_token" value="([^"]+)"', page.text)[1]
    assert (await client.post(url + '/supprimer', data={'csrf_token': csrf})).status_code == 303
    assert await db_session.scalar(select(MuscleTest)) is None


def test_migration_roundtrip(tmp_path):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    path = Path('alembic/versions/m7c1e2f3a4b5_muscle_tests.py')
    spec = importlib.util.spec_from_file_location('muscle_migration', path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_engine('sqlite:///' + str(tmp_path / 'muscles.db'))
    with engine.begin() as conn:
        conn.execute(text('CREATE TABLE users (id INTEGER PRIMARY KEY)'))
        conn.execute(text('INSERT INTO users VALUES (7)'))
        migration.op = Operations(MigrationContext.configure(conn))
        migration.upgrade()
        assert 'muscle_tests' in inspect(conn).get_table_names()
        conn.execute(text("INSERT INTO muscle_tests (user_id,tested_on,results,notes) VALUES (7,'2026-12-18','{}','')"))
        migration.downgrade()
        assert 'muscle_tests' not in inspect(conn).get_table_names()
    engine.dispose()


async def test_an_older_consent_is_asked_again_before_muscle_tests_are_saved(client, db_session, test_user):
    """The consent's list now names the muscle tests: an account that accepted the former text is asked again."""
    from app.services import health_consent
    test_user.health_consent_version = '2026-10-31'
    await db_session.flush()
    assert not health_consent.given(test_user) and 'tests musculaires' in health_consent.DATA
    login(client, test_user)
    page = await client.get('/sante/muscles')
    assert 'name="health_consent"' in page.text
    csrf = re.search(r'name="csrf_token" value="([^"]+)"', page.text)[1]
    refused = await client.post('/sante/muscles', data=fields(csrf_token=csrf))
    assert refused.status_code == 400 and await db_session.scalar(select(MuscleTest)) is None
    saved = await client.post('/sante/muscles', data=fields(csrf_token=csrf, health_consent='1'))
    assert saved.status_code == 303 and health_consent.given(test_user)


def test_the_drawings_are_those_the_script_writes():
    spec = importlib.util.spec_from_file_location('muscle_figures', Path('scripts/muscle_figures.py'))
    figures = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(figures)
    assert [f[0] for f in figures.FIGURES][:len(muscles.TESTS)] == [t['key'] for t in muscles.TESTS]
    assert figures.OUT.read_text(encoding='utf-8') == figures.build()
