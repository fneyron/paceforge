"""Coaching › Mes tests (routers/tests_hub): both kinds of test on one page, and what moved since a comparable test."""
from datetime import date, timedelta
from types import SimpleNamespace

from app.models.lactate import LactateTest
from app.models.muscles import MuscleTest
from app.routers.tests_hub import ago
from app.services import lactate
from tests.test_lactate import RUN, stages
from tests.test_mobile import login


def lac(id, day, rows=RUN, **kw):
    base = dict(id=id, tested_on=day, mode='pace', device='Lactate Pro 2', protocol='Tapis 1 %, 4 min',
                stages=stages(rows))
    return SimpleNamespace(**{**base, **kw})


FASTER = [(v + 0.5 if v else 0, l, h) for v, l, h in RUN]  # the same curve half a km/h faster


def test_history_compares_only_the_same_protocol():
    new, old = lac(2, date(2026, 12, 1), FASTER), lac(1, date(2026, 10, 1))
    h = lactate.history([new, old])
    assert [r['test'].id for r in h['rows']] == [2, 1] and h['since'] == date(2026, 10, 1)
    assert h['change'] == '9 s/km plus vite'  # S2 half a km/h faster at about 14 km/h
    assert lactate.history([new, lac(1, date(2026, 10, 1), protocol='Piste 3 min')])['change'] is None
    assert lactate.history([lac(3, date(2026, 12, 1), RUN[:4])]) is None  # no thresholds on the latest test
    watts = [(v * 30 + 70, l, None) for v, l, _ in RUN[1:]]
    bike = lactate.history([lac(2, date(2026, 12, 1), watts, mode='power'), lac(1, date(2026, 10, 1), watts, mode='power')])
    assert bike['change'] == 'stable' and bike['unit'] == 'W'


def test_ago():
    today = date(2026, 12, 19)
    assert ago(today, today) == 'aujourd’hui' and ago(today - timedelta(days=1), today) == 'il y a 1 jour'
    assert ago(today - timedelta(days=21), today) == 'il y a 3 semaines'
    assert ago(today - timedelta(days=95), today) == 'il y a 3 mois'


async def test_page_with_and_without_tests(client, db_session, test_user):
    assert (await client.get('/coaching/tests')).status_code == 303
    login(client, test_user)
    page = (await client.get('/coaching/tests')).text
    assert 'Mes tests' in page and 'Faire un test ›' in page and 'Faire les tests ›' in page
    for day, rows in ((date(2026, 10, 1), RUN), (date(2026, 12, 1), FASTER)):
        db_session.add(LactateTest(user_id=test_user.id, tested_on=day, mode='pace', device='Lactate Pro 2',
                                   protocol='Tapis 1 %, 4 min', notes='', stages=stages(rows)))
    db_session.add(MuscleTest(user_id=test_user.id, tested_on=date(2026, 12, 2), notes='',
                              results={'calf': {'left': 20, 'right': 30}}))
    await db_session.flush()
    page = (await client.get('/coaching/tests')).text
    assert '<dt>S1</dt>' in page and 'depuis le 01/10/2026' in page and page.count('href="/sante/lactate/') == 3
    assert 'À travailler' in page and 'Voir les résultats ›' in page
    lac_page = (await client.get('/sante/lactate')).text
    assert 'href="/coaching/tests">' in lac_page and 'Mes tests</a>' in lac_page


async def test_a_page_of_coaching_gone_where_coaching_is_off(client, test_user, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, 'COACHING_BETA_USERS', 'off')
    login(client, test_user)
    assert (await client.get('/coaching/tests')).status_code == 404
