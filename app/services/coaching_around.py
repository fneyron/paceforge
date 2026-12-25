"""Coaching: the week written around the events the athlete comes to (docs/coaching.md › « Les événements »). Pure
functions: no database, no clock.

The generator writes its week as if there were no event (coaching_plan.week_sessions), then `arrange` changes the
least it can: the event is that day's session, a long one replaces the long run, a race replaces a quality session,
what it displaces finds another day, and « never two hard days in a row » (Stanley 2013) holds around it. No study
was found on writing a week around an imposed outing: every figure here is marked.

Each event only changes the days from the one it was accepted (`Occasion.known`): the days before are lived, and the
same event gives the same week whatever the day it is asked.
"""
from __future__ import annotations

from datetime import date, timedelta

from app.services import coaching_plan as cp

LONG_LIKE = 0.8  # (H) an outing of 80 % of the week's long run or more is the long run (no study: co.FIT's margin)
LONG_ALONE = 90  # (H) …in a week without a long run: 1 h 30 or more (no study)
# the light days around a race on the way, by its time: (up to, days before, days after). (H) for every figure: the
# direction is the studies' (docs/coaching.md › « Les courses de préparation »), no study fixes a number of days
EASE_DAYS = ((150, 2, 2), (300, 3, 5), (None, 6, 9))
EASE_BEFORE, EASE_AFTER = 0.7, cp.RECOVERY_FACTOR  # (H) the share of an easy session kept on those days
EASE_REACH = EASE_DAYS[-1][2]  # the furthest day a race still lightens
DEFAULT_MINUTES = 60  # choix pratique: an outing without a distance, on a day without a session
ONE = timedelta(days=1)

AS_LONG = "Compte comme ta sortie longue de la semaine."
AS_QUALITY = "Compte comme ta séance de qualité de la semaine."
AS_DAY = "Compte comme ta séance du jour."
SPIKE_NOTE = "Plus longue que tes sorties des 30 derniers jours : pars tranquillement."  # Frandsen 2025


def structure(occasion: cp.Occasion, kind: str, minutes: int, spike: bool) -> dict:
    """The event as the plan's session: no repetition nor target (its content is the group's), what it counts as. A
    race is hard from start to finish; an outing is easy."""
    race = occasion.kind == cp.OCCASION_RACE
    text = AS_LONG if kind == cp.LONG else AS_QUALITY if race or occasion.hard else AS_DAY
    out = {"key": cp.EVENT_KEY, "event": occasion.event, "race": race, "hard": minutes if race else 0,
           "text": f"{text} {SPIKE_NOTE}" if spike else text,
           "steps": [{"t": "club", "min": minutes, "level": 3 if race else 2}]}
    if occasion.name:  # what the session is called everywhere: « Sortie » said nothing (owner, 25 Dec 2026)
        out["name"] = occasion.name
    if occasion.kind == cp.OCCASION_CLUB:
        out |= {"club": True, "hard": cp.fixed_hard(minutes) if occasion.hard else 0,
                "text": f"{occasion.text}. {text}" if occasion.text else text}
        out["steps"] = [{"t": "club", "min": minutes, "level": 4 if occasion.hard else 2}]
    if race:
        before, after = ease_days(occasion, minutes)
        out["autour"] = [before, after]  # the light days around it, drawn on the day itself
    if occasion.route is not None:
        out["route"] = occasion.route
    return out


def ease_days(occasion: cp.Occasion, minutes: int | None) -> tuple[int, int]:
    """(light days before, light days after) a race, by its time. A cycling race always gets the shortest: what lasts
    after a long one is the muscle damage of running, downhill above all."""
    if occasion.sport == cp.BIKE or minutes is None:
        return EASE_DAYS[0][1:]
    return next((before, after) for most, before, after in EASE_DAYS if most is None or minutes <= most)


def race_weeks(occasions) -> set[date]:
    """The Mondays of the weeks a race on the way lightens: what is run there says nothing of what the athlete can
    run (services/coaching.read_adaptations)."""
    out = set()
    for o in occasions:
        if o.kind == cp.OCCASION_RACE and o.day >= o.known:
            before, after = ease_days(o, o.minutes)
            out |= {cp.monday_of(o.day + timedelta(days=k)) for k in range(-before, after + 1)}
    return out


class _Week:
    """One week as the events change it, one after the other."""

    def __init__(self, monday: date, sessions: list[cp.Planned], inp: cp.Inputs, limit: int | None):
        self.monday, self.inp, self.limit = monday, inp, limit
        self.by = {s.day: s for s in sessions}
        self.blocked: set[date] = set()  # the days an event holds: nothing of the plan goes there
        self.left: cp.Planned | None = None  # an easy session a hard one took the day of, without a day yet
        self.outside: set[date] = set()  # hard days that are no session of this week (a camp's, a neighbour's)
        rd = inp.goal.race_day
        if rd is not None:
            self.outside.add(rd)
        # the hard weekdays of the weeks on either side: the long run's and the weekly sessions'
        around = {inp.long_day} | {f.day for f in inp.fixed}
        if 6 in around:
            self.outside.add(monday - ONE)
        if 0 in around:
            self.outside.add(monday + timedelta(days=7))

    def own(self, s: cp.Planned) -> bool:
        return s.kind != cp.RACE and cp.sport_of(s.structure, self.inp.sport) == self.inp.sport

    def minutes(self) -> int:
        return sum(s.minutes for s in self.by.values() if self.own(s))

    def clashes(self, day: date) -> bool:
        """A hard session on `day` would touch another hard day."""
        hard = {d for d, s in self.by.items() if s.kind in cp.HARD} | self.outside
        return bool({day - ONE, day, day + ONE} & hard)

    def easies(self, first: date) -> list[cp.Planned]:
        """The easy sessions the plan may still change."""
        return [s for d, s in sorted(self.by.items()) if d >= first and s.kind in (cp.FOOTING, cp.RECUP)
                and d not in self.blocked]

    def ease(self, s: cp.Planned) -> None:
        minutes = cp.form_footing(s.minutes)
        self.by[s.day] = cp.Planned(s.day, cp.FOOTING, minutes, cp.keep_sport(s.structure, cp.steady(minutes, 2)))

    def relocate(self, s: cp.Planned, first: date) -> bool:
        """The hard session `s` (already taken out of its day) on the nearest available day of the week that is empty
        or holds an easy session, never beside a hard day; the easy session takes the day left, when it is free."""
        rd, days = self.inp.goal.race_day, cp.days_used(self.inp)
        found = []
        for i in range(7):
            d = self.monday + timedelta(days=i)
            there = self.by.get(d)
            if (d < first or d == s.day or d in self.blocked or d.weekday() not in days or self.clashes(d)
                    or (there is not None and there.kind not in (cp.FOOTING, cp.RECUP))
                    or (s.kind == cp.LONG and rd is not None and 0 < (rd - d).days <= cp.NO_LONG_BEFORE_RACE)):
                continue
            found.append(d)
        if not found:
            return False
        day = min(found, key=lambda d: (abs((d - s.day).days), d))
        swapped = self.by.pop(day, None)
        if swapped is not None and s.day not in self.blocked and s.day not in self.by:
            self.by[s.day] = cp.Planned(s.day, swapped.kind, swapped.minutes, swapped.structure)
        else:
            self.left = swapped
        self.by[day] = cp.Planned(day, s.kind, s.minutes, s.structure)
        return True

    def keep_away(self, days: set[date], first: date) -> None:
        """The plan's hard sessions next to these hard days go elsewhere, else become a footing. A weekly session
        and the race are the athlete's: they stay."""
        for s in sorted(self.by.values(), key=lambda s: s.day):
            if (s.day < first or s.day in self.blocked or s.kind not in cp.HARD or s.kind == cp.RACE
                    or cp.is_weekly(s.structure) or not {s.day - ONE, s.day + ONE} & days):
                continue
            del self.by[s.day]
            if not self.relocate(s, first):
                self.ease(s)

    def stay(self, o: cp.Occasion) -> None:
        """A camp: its days are its own, all counted as hard ones (its content is not known)."""
        held = {d for d in (self.monday + timedelta(days=i) for i in range(7))
                if o.day <= d <= o.last and d >= o.known}
        for d in held:
            if d in self.by and self.by[d].kind != cp.RACE and d not in self.blocked:
                del self.by[d]
        self.blocked |= held
        self.outside |= held
        self.keep_away(held, o.known)

    def outing(self, o: cp.Occasion) -> None:
        day, first, there = o.day, o.known, self.by.get(o.day)
        if day < first or day in self.blocked or (there is not None and there.kind == cp.RACE):
            return
        own = o.sport is None or o.sport == self.inp.sport
        hard = o.kind == cp.OCCASION_RACE or o.hard
        before, count = self.minutes(), len(self.by)
        longs = [s for d, s in self.by.items() if s.kind == cp.LONG and d not in self.blocked]
        usual = longs[0] if longs else None
        minutes = o.minutes or (there.minutes if there is not None else DEFAULT_MINUTES)
        if not own or o.hard:
            as_long = False  # a ride in a running plan is no long run, nor is a club's intervals
        elif o.minutes is None:
            as_long = there is not None and there.kind == cp.LONG
        else:
            as_long = minutes >= (LONG_LIKE * usual.minutes if usual is not None else LONG_ALONE)
        kind = cp.LONG if as_long else cp.QUALITY if hard and own else cp.FOOTING
        said = structure(o, kind, minutes, bool(own and self.limit is not None and minutes > self.limit))
        if not own:
            said = cp.with_sport(said, o.sport)
        elif self.inp.sport == cp.BIKE:
            said = cp.with_sport(said, cp.BIKE)
        self.by[day] = cp.Planned(day, kind, minutes, said)
        self.blocked.add(day)
        freed = None
        if as_long and usual is not None and usual is not there and usual.day >= first:
            del self.by[usual.day]
            freed = usual.day
        if there is not None and (cp.is_weekly(there.structure) or (as_long and there.kind == cp.LONG)):
            there = None  # replaced
        if hard and own:
            if there is not None and there.kind in (cp.QUALITY, cp.HILLS):
                there = None
            else:
                quality = [s for d, s in self.by.items() if d >= first and d not in self.blocked
                           and s.kind in (cp.QUALITY, cp.HILLS) and not cp.is_fixed(s.structure)]
                if quality:
                    self.ease(min(quality, key=lambda s: (abs((s.day - day).days), s.day)))
        if there is not None:
            if there.kind in cp.HARD:
                self.relocate(there, first)
            elif freed is not None:
                self.by[freed] = cp.Planned(freed, there.kind, there.minutes, there.structure)
        if kind in cp.HARD:
            self.keep_away({day}, first)
        if freed is not None and freed not in self.by and self.left is not None:  # the long run's day takes it
            self.by[freed] = cp.Planned(freed, self.left.kind, self.left.minutes, self.left.structure)
        self.left = None
        if len(self.by) > count and self.easies(first):  # one more day than the week had: a rest day is kept
            extra = min(self.easies(first), key=lambda s: (s.minutes, abs((s.day - day).days), s.day))
            del self.by[extra.day]
        if own:
            self.trim(before, first)

    def trim(self, target: int, first: date) -> None:
        """The easy sessions give back what the event added to the week, the longest first, never under
        MIN_SESSION."""
        while self.minutes() > target:
            room = [s for s in self.easies(first) if self.own(s) and s.minutes > cp.MIN_SESSION]
            if not room:
                return
            s = max(room, key=lambda s: (s.minutes, s.day))
            minutes = max(cp.MIN_SESSION, s.minutes - cp.STEP)
            level = 1 if s.kind == cp.RECUP else 2
            self.by[s.day] = cp.Planned(s.day, s.kind, minutes, cp.keep_sport(s.structure, cp.steady(minutes, level)))

    def lighten(self, o: cp.Occasion) -> None:
        """The days around a race: a hard session of the plan becomes a footing, an easy one is shortened. The plan's
        race and a session of every week stay: they are the athlete's."""
        there = self.by.get(o.day)
        before, after = ease_days(o, o.minutes or (there.minutes if there is not None else None))
        for k in range(-before, after + 1):
            day = o.day + timedelta(days=k)
            s = self.by.get(day)
            if (k == 0 or s is None or day < o.known or day in self.blocked or s.kind == cp.RACE
                    or cp.is_weekly(s.structure) or cp.eased(s.structure)):
                continue
            if s.kind in cp.HARD:
                self.ease(s)
                s = self.by[day]
            share, level = (EASE_BEFORE if k < 0 else EASE_AFTER), 1 if s.kind == cp.RECUP else 2
            minutes = max(cp.MIN_SESSION, cp.round5(share * s.minutes))
            minutes = min(minutes, s.minutes)
            said = {**cp.keep_sport(s.structure, cp.steady(minutes, level)),
                    "leger": {"side": "avant" if k < 0 else "apres", "name": o.name}}
            self.by[day] = cp.Planned(day, s.kind, minutes, said)

    def relabel(self, base: dict[date, cp.Planned], first: date) -> None:
        """Around what changed, the easy session after a hard day is a « Récup », any other a footing."""
        changed = {d for d in set(base) | set(self.by) if base.get(d) != self.by.get(d)} | self.blocked
        hard = {d for d, s in self.by.items() if s.kind in cp.HARD} | self.outside
        for s in self.easies(first):
            if not {s.day, s.day - ONE} & changed:
                continue
            after = s.day - ONE in hard
            self.by[s.day] = cp.Planned(s.day, cp.RECUP if after else cp.FOOTING, s.minutes, cp.keep_sport(
                s.structure, cp.steady(s.minutes, 1 if after else 2)))


def arrange(monday: date, sessions: list[cp.Planned], inp: cp.Inputs, limit: int | None = None) -> list[cp.Planned]:
    """The week's sessions around the events (`inp.occasions`); the very same list when none touches the week."""
    sunday = monday + timedelta(days=6)
    near = [o for o in inp.occasions if o.day <= sunday + ONE and o.last >= monday - ONE]
    reach = timedelta(days=EASE_REACH)
    races = [o for o in inp.occasions if o.kind == cp.OCCASION_RACE and o.known <= o.day
             and monday - reach <= o.day <= sunday + reach and o.day != inp.goal.race_day]
    if not near and not races:
        return sessions
    week = _Week(monday, sessions, inp, limit)
    base = dict(week.by)
    for o in sorted(near, key=lambda o: (o.known, o.day, o.event)):
        if o.day > sunday or o.last < monday:  # beside the week: a hard event keeps its neighbours easy
            if o.hard or o.kind in (cp.OCCASION_RACE, cp.OCCASION_STAY) or (o.minutes or 0) >= LONG_ALONE and o.sport in (None, inp.sport):
                side = {o.day if o.day > sunday else o.last}
                week.outside |= side
                week.keep_away(side, o.known)
        elif o.kind == cp.OCCASION_STAY:
            week.stay(o)
        else:
            week.outing(o)
    if near:
        week.relabel(base, min(o.known for o in near))
    for o in sorted(races, key=lambda o: (o.day, o.event)):
        week.lighten(o)
    if races and len(week.by) > len(base):  # a hard session just made easy may now give the rest day back
        spare = [s for s in week.easies(min(o.known for o in races)) if cp.eased(s.structure)]
        if spare:
            del week.by[min(spare, key=lambda s: (s.minutes, s.day)).day]
    return sorted(week.by.values(), key=lambda s: s.day)
