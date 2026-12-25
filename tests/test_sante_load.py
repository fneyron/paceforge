import math
from datetime import timedelta

import pytest

from app.services import sante_load, sante_training as st
from tests.test_sante_training import S, T


def test_all_sports_accumulate_then_decay_without_seven_day_cliff():
    sessions=[S(9,20,sport='Run',id=1),S(8,30,sport='VirtualRide',id=2),S(7,25,sport='WeightTraining',hr=None,id=3)]
    rows=sante_load.history(sessions,T)
    assert len(rows)==10
    assert rows[0]['recent'] < rows[1]['recent'] < rows[2]['recent']
    assert rows[2]['estimated']==1 and rows[2]['daily']>0
    for a,b in zip(rows[2:],rows[3:]):
        assert b['recent']==pytest.approx(a['recent']*math.exp(-1/7))
    assert rows[-1]['recent']>0 and rows[-1]['usual'] is None
    assert sante_load.history([],T)==[]


def test_history_uses_no_future_workout_or_hr_bounds_and_waits_for_reference():
    sessions=[S(k,30,id=k) for k in range(100,0,-3)]
    rows=sante_load.history(sessions,T)
    before=T-timedelta(days=15)
    prior=sante_load.history(sessions,before)
    extreme=S(-1,600,hr=180,hr_peak=215,id=999)
    assert sante_load.history(sessions+[extreme],T)==rows
    assert [r for r in rows if r['day']<=before]==prior
    # owner, 2026-10-14: scientific basis — both averages start at the mean daily load of their first 28 days (from
    # 0, « habituelle » read 37 % low at day 42): the usual curve is drawn from day 28 (it was day 43)
    assert rows[26]['usual'] is None and rows[27]['usual'] is not None
    first = sum(r['daily'] for r in rows[:28]) / 28
    assert rows[0]['recent'] == pytest.approx(first + (rows[0]['daily'] - first) * (1 - math.exp(-1 / 7)))
    assert all(r['usual'] is None for r in sante_load.history([S(100,id=1)],T))
    c=sante_load.card(sessions,T)
    # a point a week, the ring's number (week_ratio) at each, once 8 active weeks precede it (owner, 2026-12-21)
    assert c['ready'] and 0 < len(c['ec']['pct']) <= sante_load.RATIO_WEEKS
    assert c['ec']['pct'][-1] == round(100 * sante_load.week_ratio(sessions, st.loads(sessions, T, 50.0, st.hr_max(sessions, T)), T)['ratio'])


def test_before_eight_active_weeks_the_card_counts_them_and_never_draws():
    """Owner's captures, 2026-12-25: one run three weeks ago, and Charge cumulée said « Graphique non chargé » beside
    « régulière » (the curves' data given to the ratio's chart)."""
    from app.services import sante_guide

    c = sante_load.card([S(21, id=1)], T)
    assert (c['ready'], c['weeks'], c['need']) == (False, 1, 8) and 'ec' not in c and 'word' not in c
    assert sante_guide._load(c) is None
    # the 7 days themselves are no usual week; two runs of one week count once
    assert sante_load.card([S(2, id=1)], T)['weeks'] == 0
    assert sante_load.card([S(21, id=1), S(22, id=2), S(30, id=3)], T)['weeks'] == 2
    # the 8th week gives the chart
    assert sante_load.card([S(7 * k + 8, id=k + 1) for k in range(7)], T)['weeks'] == 7
    assert sante_load.card([S(7 * k + 8, id=k + 1) for k in range(8)], T)['ready']
