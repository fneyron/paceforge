"""Coaching › the AI adjustment's validator (services/plan_ai_rules): every bound, one test each — a change that
breaks it is dropped with its code, one that keeps them all is kept; the envelope tells the AI the same numbers."""
from datetime import date, timedelta

from app.services import coaching_plan as cp
from app.services import plan_ai_rules as rules
from app.services.plan_ai_client import Change

MON = date(2026, 12, 7)  # today: a Monday


def d(n: int) -> date:
    return MON + timedelta(days=n)


def _q(key: str, reps: int):
    return cp.quality_session(key, reps)


def slots() -> list[rules.Slot]:
    """Last Sunday's long run (done), then two weeks: Tue footing, Thu fartlek, Sat footing, Sun long run; Tue
    footing, Thu short hills, Sat récup, Sun long run."""
    fk, fm, fs = _q("fartlek", 5)
    hk, hm, hs = _q("cotes_courtes", 6)
    out = [rules.Slot("S0", 10, d(-1), cp.LONG, 80, cp.steady(80, 2), "done", False, "passee"),
           rules.Slot("S1", 11, d(1), cp.FOOTING, 45, cp.steady(45, 2), "planned", True),
           rules.Slot("S2", 12, d(3), fk, fm, fs, "planned", True),
           rules.Slot("S3", 13, d(5), cp.FOOTING, 40, cp.steady(40, 2), "planned", True),
           rules.Slot("S4", 14, d(6), cp.LONG, 90, cp.steady(90, 2), "planned", True),
           rules.Slot("S5", 15, d(8), cp.FOOTING, 45, cp.steady(45, 2), "planned", True),
           rules.Slot("S6", 16, d(10), hk, hm, hs, "planned", True),
           rules.Slot("S7", 17, d(12), cp.RECUP, 30, cp.steady(30, 1), "planned", True),
           rules.Slot("S8", 18, d(13), cp.LONG, 100, cp.steady(100, 2), "planned", True)]
    return out


def frame(**over) -> rules.Frame:
    weeks = {MON: rules.WeekBound(MON, 240, 150, "base", 1),
             d(7): rules.WeekBound(d(7), 260, 150, "base", 1)}
    base = dict(today=MON, days=(0, 1, 3, 5, 6), weeks=weeks, long_cap=120,
                paces=rules.Paces(310.0, (250.0, 265.0), (220.0, 240.0)),
                hr={1: (95, 132), 2: (114, 151), 3: (152, 170), 4: (171, 180)}, trail=True)
    base.update(over)
    return rules.Frame(**base)


def ch(action: str, ref: str | None = None, reason: str = "Tes 3 derniers footings : 8 bpm au-dessus.", **kw) -> Change:
    return Change(action=action, ref=ref, reason=reason, **kw)


def one(change: Change, f: rules.Frame | None = None, s: list | None = None):
    out = rules.validate(f or frame(), s or slots(), [change])
    return ("kept", out.kept[0][1]) if out.kept else ("dropped", out.dropped[0][1])


def code(change: Change, f=None, s=None) -> str:
    status, value = one(change, f, s)
    return "kept" if status == "kept" else value


# ── what is kept ────────────────────────────────────────────────────────────

def test_a_change_inside_every_bound_is_kept_and_keep_is_no_change():
    out = rules.validate(frame(), slots(), [ch("keep", "S1"), ch("duration", "S4", minutes=75),
                                            ch("move", "S1", date=d(0).isoformat()),
                                            ch("cancel", "S7")])
    assert [a.ref for _, a, _ in out.kept] == ["S4", "S1", "S7"] and not out.dropped
    assert out.kept[0][1].minutes == 75 and out.kept[1][1].day == d(0) and out.kept[2][1].status == "cancelled"


def test_a_shorter_long_run_keeps_its_climb_and_level():
    s = slots()
    s[4] = rules.Slot("S4", 14, d(6), cp.LONG, 90, {**cp.steady(90, 2), "climb": 400}, "planned", True)
    status, after = one(ch("duration", "S4", minutes=75), s=s)
    assert status == "kept" and after.structure["climb"] == 400 and after.structure["steps"][0]["min"] == 75


# ── the reason ──────────────────────────────────────────────────────────────

def test_the_reason_is_one_short_sentence_and_never_says_coach():
    assert code(ch("duration", "S4", minutes=75, reason="x" * 141)) == "reason"
    assert code(ch("duration", "S4", minutes=75, reason="  ")) == "reason"
    assert code(ch("duration", "S4", minutes=75, reason="Ton coach dit : 1 h 15.")) == "reason"
    assert code(ch("duration", "S4", minutes=75, reason="y" * 140)) == "kept"


# ── which sessions ──────────────────────────────────────────────────────────

def test_only_a_changeable_session_still_to_come_in_the_window():
    assert code(ch("duration", "S9", minutes=40)) == "unknown_session"
    assert code(ch("duration", "S0", minutes=60)) == "not_changeable"  # done, behind
    s = slots()
    s[1] = rules.Slot("S1", 11, d(1), cp.FOOTING, 45, cp.steady(45, 2), "planned", False, "modifiee_a_la_main")
    assert code(ch("duration", "S1", minutes=40), s=s) == "not_changeable"
    s[1] = rules.Slot("S1", 11, d(-2), cp.FOOTING, 45, cp.steady(45, 2), "planned", True)
    assert code(ch("duration", "S1", minutes=40), s=s) == "outside_window"
    s[1] = rules.Slot("S1", 11, d(14), cp.FOOTING, 45, cp.steady(45, 2), "planned", True)
    assert code(ch("duration", "S1", minutes=40), s=s) == "outside_window"


def test_a_session_the_athlete_took_back_is_left_alone():
    assert code(ch("duration", "S4", minutes=75), f=frame(undone=frozenset({14}))) == "undone_by_athlete"


def test_one_change_per_session_and_six_changes_at_most():
    out = rules.validate(frame(), slots(), [ch("duration", "S4", minutes=75), ch("duration", "S4", minutes=70)])
    assert len(out.kept) == 1 and out.dropped[0][1] == "one_change_per_session"
    many = [ch("duration", ref, minutes=m) for ref, m in (("S1", 40), ("S3", 35), ("S4", 80), ("S5", 40),
                                                          ("S8", 90))]
    many += [ch("cancel", "S7"), ch("cancel", "S6")]
    out = rules.validate(frame(), slots(), many)
    assert len(out.kept) == rules.MAX_CHANGES and out.dropped[-1][1] == "too_many"


# ── the day ─────────────────────────────────────────────────────────────────

def test_a_move_goes_to_a_free_running_day_that_is_not_the_race_nor_unavailable():
    assert code(ch("move", "S1", date=d(2).isoformat())) == "not_a_running_day"  # Wednesday
    assert code(ch("move", "S1", date=d(0).isoformat()), f=frame(unavailable=frozenset({d(0)}))) == "unavailable_day"
    assert code(ch("move", "S1", date=d(3).isoformat())) == "one_session_per_day"
    assert code(ch("move", "S1", date=d(0).isoformat()), f=frame(race_day=d(0))) == "race_day"
    assert code(ch("move", "S1", date=d(-1).isoformat())) == "outside_window"
    assert code(ch("move", "S1", date="demain")) == "move_date"
    assert code(ch("move", "S1", date=d(0).isoformat())) == "kept"


def test_never_two_hard_days_in_a_row():
    # Thursday's fartlek to Monday: the day after Sunday's long run (done)
    assert code(ch("move", "S2", date=d(0).isoformat())) == "two_hard_days"
    # Saturday's footing turned into a session: the day before Sunday's long run
    two = {MON: rules.WeekBound(MON, 400, 150, "base", 2), d(7): rules.WeekBound(d(7), 400, 150, "base", 2)}
    assert code(ch("kind", "S3", kind=cp.QUALITY, template="fartlek", reps=5), f=frame(weeks=two)) == "two_hard_days"


def test_a_pair_of_hard_days_already_there_never_blocks_another_change():
    s = slots()
    s[3] = rules.Slot("S3", 13, d(5), cp.QUALITY, 45, _q("fartlek", 5)[2], "planned", False, "modifiee_a_la_main")
    assert code(ch("duration", "S1", minutes=40), s=s) == "kept"


# ── the session's length ────────────────────────────────────────────────────

def test_durations_in_steps_of_five_never_under_thirty_minutes():
    assert code(ch("duration", "S1", minutes=25)) == "minutes"
    assert code(ch("duration", "S1", minutes=47)) == "minutes"
    assert code(ch("duration", "S1", minutes=30)) == "kept"


def test_the_week_limit_and_the_long_run_cap():
    weeks = {MON: rules.WeekBound(MON, 400, 100, "base", 1), d(7): rules.WeekBound(d(7), 400, 100, "base", 1)}
    assert code(ch("duration", "S4", minutes=105), f=frame(weeks=weeks)) == "longer_than_limit"
    roomy = {MON: rules.WeekBound(MON, 400, 150, "base", 1), d(7): rules.WeekBound(d(7), 400, 150, "base", 1)}
    assert code(ch("duration", "S4", minutes=125), f=frame(weeks=roomy)) == "long_cap"
    assert code(ch("duration", "S4", minutes=120), f=frame(weeks=roomy)) == "kept"


def test_no_long_run_in_the_three_days_before_the_race():
    s = slots()[:5] + [rules.Slot("S5", 15, d(8), cp.FOOTING, 45, cp.steady(45, 2), "planned", True)]
    f = frame(race_day=d(11))
    assert code(ch("kind", "S5", kind=cp.LONG, minutes=60), f=f, s=s) == "long_before_race"


def test_a_quality_session_keeps_its_own_length():
    assert code(ch("duration", "S2", minutes=60)) == "duration_of_quality"


# ── the week ────────────────────────────────────────────────────────────────

def test_the_week_never_goes_above_its_target():
    # this week: 45 + 45 + 40 + 90 = 220 of 240
    assert code(ch("duration", "S1", minutes=65)) == "kept"
    assert code(ch("duration", "S1", minutes=70)) == "week_above_target"


def test_a_week_already_above_its_target_may_only_come_down():
    weeks = {MON: rules.WeekBound(MON, 200, 150, "base", 1), d(7): rules.WeekBound(d(7), 260, 150, "base", 1)}
    assert code(ch("duration", "S1", minutes=50), f=frame(weeks=weeks)) == "week_above_target"
    assert code(ch("duration", "S1", minutes=40), f=frame(weeks=weeks)) == "kept"


def test_the_quality_sessions_a_week_may_hold_and_one_long_run():
    assert code(ch("kind", "S1", kind=cp.QUALITY, template="fartlek", reps=5)) == "quality_count"
    assert code(ch("kind", "S1", kind=cp.LONG, minutes=45)) == "long_count"


def test_the_hard_share():
    k, m, s_ = _q("intervalles", 4)
    s = [rules.Slot("S1", 1, d(1), k, m, s_, "planned", True),
         rules.Slot("S2", 2, d(3), cp.FOOTING, 30, cp.steady(30, 2), "planned", True)]
    f = frame(weeks={MON: rules.WeekBound(MON, 200, 150, "specifique", 2)}, trail=False)
    assert code(ch("targets", "S1", reps=6), f=f, s=s) == "hard_share"  # 18 min of 85
    assert code(ch("targets", "S1", reps=5), f=f, s=s) == "kept"  # 15 min of 80


def test_six_running_days_at_most():
    s = [rules.Slot(f"S{i}", i, d(i), cp.FOOTING, 30, cp.steady(30, 2), "planned", True) for i in range(6)]
    f = frame(days=tuple(range(7)), weeks={MON: rules.WeekBound(MON, 400, 150, "base", 1)})
    assert code(ch("add", date=d(6).isoformat(), kind=cp.FOOTING, minutes=30), f=f, s=s) == "six_days"


# ── kinds and templates ─────────────────────────────────────────────────────

def test_a_quality_session_is_one_of_the_phase_s_templates_within_its_repetitions():
    assert code(ch("kind", "S5", kind=cp.QUALITY, template="seuil", reps=3)) == "template_not_in_phase"
    assert code(ch("kind", "S5", kind=cp.QUALITY, template="sprint", reps=3)) == "template_unknown"
    assert code(ch("kind", "S5", kind=cp.QUALITY, template="fartlek", reps=9)) == "reps_outside_template"
    assert code(ch("kind", "S5", kind=cp.HILLS, template="fartlek", reps=5)) == "template_kind"
    assert code(ch("kind", "S5", kind=cp.FOOTING, minutes=45)) == "kind_fields"  # the same kind: nothing


def test_the_specific_phase_reads_the_race_s_ground():
    weeks = {MON: rules.WeekBound(MON, 400, 150, "specifique", 2), d(7): rules.WeekBound(d(7), 400, 150,
                                                                                            "specifique", 2)}
    assert code(ch("kind", "S5", kind=cp.HILLS, template="cotes_longues", reps=4), f=frame(weeks=weeks)) != \
        "template_not_in_phase"
    assert code(ch("kind", "S5", kind=cp.QUALITY, template="intervalles", reps=4),
                f=frame(weeks=weeks)) == "template_not_in_phase"  # a trail race: no intervals at speed


def test_a_beginner_runs_easy_through_the_first_weeks():
    assert code(ch("kind", "S5", kind=cp.HILLS, template="cotes_courtes", reps=6),
                f=frame(easy_until=d(14))) == "beginner_easy_weeks"


def test_the_taper_only_gets_lighter():
    weeks = {MON: rules.WeekBound(MON, 240, 150, "affutage", 1), d(7): rules.WeekBound(d(7), 260, 150, "base", 1)}
    f = frame(weeks=weeks)
    assert code(ch("duration", "S1", minutes=50), f=f) == "taper_heavier"
    assert code(ch("add", date=d(0).isoformat(), kind=cp.FOOTING, minutes=30), f=f) == "taper_add"
    assert code(ch("targets", "S2", reps=6), f=f) == "taper_heavier"
    assert code(ch("duration", "S1", minutes=40), f=f) == "kept"


# ── an easy run added ───────────────────────────────────────────────────────

def test_an_easy_run_is_added_on_a_free_day_inside_the_week_s_target():
    weeks = {MON: rules.WeekBound(MON, 260, 150, "base", 1), d(7): rules.WeekBound(d(7), 260, 150, "base", 1)}
    status, after = one(ch("add", date=d(0).isoformat(), kind=cp.FOOTING, minutes=30), f=frame(weeks=weeks))
    assert status == "kept" and after.id is None and after.kind == cp.FOOTING and after.day == d(0)
    assert code(ch("add", date=d(0).isoformat(), kind=cp.FOOTING, minutes=30)) == "week_above_target"
    assert code(ch("add", date=d(0).isoformat(), kind=cp.QUALITY, minutes=30)) == "add_fields"


# ── the targets ─────────────────────────────────────────────────────────────

def test_a_pace_target_stays_inside_the_athlete_s_own_band():
    assert code(ch("targets", "S2", pace_fast_s=215, pace_slow_s=235)) == "kept"  # V̇O2max band 220–240, 3 %
    assert code(ch("targets", "S2", pace_fast_s=200, pace_slow_s=230)) == "pace_outside_zone"
    assert code(ch("targets", "S2", pace_fast_s=235, pace_slow_s=215)) == "pace_order"
    assert code(ch("targets", "S1", pace_fast_s=305, pace_slow_s=340)) == "kept"  # easy: not faster than 310, 3 %
    assert code(ch("targets", "S1", pace_fast_s=295, pace_slow_s=340)) == "pace_outside_zone"
    assert code(ch("targets", "S6", pace_fast_s=300, pace_slow_s=320)) == "pace_not_allowed"  # hills: no pace
    assert code(ch("targets", "S1", pace_fast_s=305)) == "pace_fields"
    assert code(ch("targets", "S1", pace_fast_s=305, pace_slow_s=340), f=frame(paces=None)) == "pace_not_allowed"


def test_a_heart_rate_target_stays_inside_the_zone_of_its_level():
    assert code(ch("targets", "S1", hr_low=120, hr_high=150)) == "kept"  # level 2: 114–151, ± 3 bpm
    assert code(ch("targets", "S1", hr_low=120, hr_high=160)) == "hr_outside_zone"
    assert code(ch("targets", "S1", hr_low=150, hr_high=120)) == "hr_order"
    assert code(ch("targets", "S2", hr_low=171, hr_high=180)) == "hr_not_allowed"  # 2-min efforts: the HR lags
    assert code(ch("targets", "S1", hr_low=120, hr_high=150), f=frame(hr=None)) == "hr_not_allowed"
    assert code(ch("targets", "S1")) == "targets_fields"


def test_a_target_is_kept_on_the_session_for_the_ticket_to_show():
    status, after = one(ch("targets", "S1", pace_fast_s=305, pace_slow_s=340, hr_low=120, hr_high=150))
    assert status == "kept" and after.structure["cible"] == {"pace": [305, 340], "hr": [120, 150]}


def test_fewer_repetitions_shorten_the_session_by_the_template():
    s = slots()
    k, m, st = _q("fartlek", 7)
    s[2] = rules.Slot("S2", 12, d(3), k, m, st, "planned", True)
    status, after = one(ch("targets", "S2", reps=5), s=s)
    assert status == "kept" and after.minutes == cp.quality_session("fartlek", 5)[1] < m
    assert rules.bloc(after.structure)["reps"] == 5
    assert code(ch("targets", "S2", reps=4), s=s) == "reps_outside_template"  # the template's fewest is 5


def test_the_fixed_session_and_the_race_never_take_a_target():
    fixed = cp.fixed_structure(cp.Fixed(3, 75))
    slot = rules.Slot("S2", 12, d(3), cp.QUALITY, 75, fixed, "planned", True)
    assert rules.pace_band(frame(), slot) is None and rules.hr_band(frame(), slot) is None
    race = rules.Slot("S9", 19, d(13), cp.RACE, 300, cp.steady(300, 3, "course"), "planned", True)
    assert rules.pace_band(frame(), race) is None and rules.hr_band(frame(), race) is None


# ── the envelope ────────────────────────────────────────────────────────────

def test_the_envelope_tells_the_ai_the_numbers_the_validator_checks():
    f = frame(race_day=d(40), unavailable=frozenset({d(2)}))
    env = rules.envelope(f, beginner=False)["bounds"]
    assert env["max_changes"] == rules.MAX_CHANGES and env["min_session_minutes"] == cp.MIN_SESSION == 30
    assert env["long_run_cap_minutes"] == 120 and env["hard_share_max"] == cp.HARD_SHARE
    assert env["week_minutes_never_above"] == {MON.isoformat(): 240, d(7).isoformat(): 260}
    assert env["max_session_minutes_per_week"][MON.isoformat()] == 150
    assert env["unavailable_days"] == [d(2).isoformat()] and env["window"] == [MON.isoformat(), d(13).isoformat()]
    assert env["no_long_run_days_before_race"] == cp.NO_LONG_BEFORE_RACE == 3
    assert env["pace_tolerance"] == rules.PACE_TOL and env["hr_tolerance_bpm"] == rules.HR_TOL
    assert env["templates_by_week"][MON.isoformat()] == ["cotes_courtes", "fartlek"]
    assert set(rules.envelope(f, False)["actions"]) == set(rules.ACTIONS)


def test_the_heart_rate_levels_are_the_app_s_zones():
    from app.services.heart_rate_zones import running_zones

    rows = running_zones(190)["rows"]
    levels = rules.hr_levels(rows, 190)
    assert levels[1] == (rows[0]["low"], rows[1]["high"]) and levels[2] == (rows[1]["low"], rows[2]["high"])
    assert levels[3] == (rows[3]["low"], rows[3]["high"]) and levels[4] == (171, 181)
    assert rules.hr_levels(None, 190) is None
