"""Coaching: the plan's rules (docs/coaching.md). Pure functions, no database, no clock: the same inputs give the
same plan, and every rule is a constant here. No AI.

Every rule carries its study, or says it has none (docs/coaching.md › « Sources » gives each reference and what it
found). Three marks on the constants below:
- a study's name alone: the value is the study's;
- (H): a figure of PaceForge's — a study backs the principle and is named, or none does and the line says so;
- « choix pratique »: not a training decision (how far ahead to write, a rounding, a stable reading).

The plan is in TIME (minutes, to 5), week by week, Monday to Sunday on the athlete's clock:
- phases: Base → Spécifique (the last 6 or 8 weeks before the taper, H) → Affûtage (the weeks holding J-14 → J-1:
  race_prep's bands, J-14 → J-8 at 55–70 % of the base and J-7 → J-1 at 35–50 %, intensity kept: Bosquet 2007;
  Mujika 2003) → the race day, a « Course » session. Without a race: a rolling block of 12 weeks;
- volume: the athlete's base, +10 % a loading week (H: no study makes 10 % protective, Buist 2008; the weekly
  jumps found with more injuries are larger, Nielsen 2014, Damsted 2019), every 4th week at 75 % (H), under a
  ceiling scaled to the race (H, no study) or the peak the athlete chose (PEAK_RANGE), over a floor;
- one session: never more than 10 % longer than the longest run of the 30 days before it (Frandsen 2025: the
  spike found with more overuse injuries is the single session's, not the week's);
- mix: hard time (the efforts of the quality sessions) for 20 % of the week at most (Seiler 2010; in time: Muñoz
  2014); the long run about 35 % of the week (H), capped; one quality session from two sessions a week and 75 min
  (from 3 available days for a plan made before the profiles), two at most (Seiler & Tønnessen 2009), from 5 days
  and 4 h a week (H); never two hard days (quality, long run, race) in a
  row (Stanley 2013); no session under 30 min (Garber 2011); sessions on the available days only;
- a trail race: the long run and the long-hill session carry a climb to aim at, the race's D+ per hour scaled to
  the session, growing across the plan and capped (H, `climb_target`; uphill running is its own ability: Balducci
  2016; Ehrström 2018); a road race, or no race: none. Those sessions also say how to run their descents
  (`descent`): « courues » to prepare the thighs — prior downhill running is the best protection against the
  eccentric damage of a race's descents (Bontemps 2020) —, « en souplesse » from DESCENT_EASE_DAYS before the
  race, the 4 to 5 days the force lost after a downhill run takes to come back (Bontemps 2020);
- the ressenti (`adaptation`): a lighter week, a repeated week or a restart, each kept with its reason (what the
  athlete reports follows the load better than what is measured: Saw 2016; the figures are ours, H);
- the form, for an athlete who turned the option on (docs/coaching.md › « La forme »): on a morning Santé's index
  reads low, the day's hard session becomes a short footing and moves to the next available day of the week that
  keeps « never two hard days in a row », else is dropped (hard sessions only when recovered: Kiviniemi 2007;
  Vesterinen 2016; Javaloyes 2019 — the durations, the move and the 3-mornings rule are ours, H).
- the profiles (docs/coaching.md › « Les profils »): the intent chosen on the start screen — « Garder la forme »
  holds the volume (FORME_*), « Progresser » and a race « pour finir » keep one quality session a week, a race
  « pour performer » (a time aimed at) keeps today's rules; a plan made before the profiles (intent None) keeps
  the rules it was made with (`rule_set`); a level read from the history (`read_level`): a « débutant » gets easy
  weeks first and NOVICE_MAX_DAYS days at most (`novice`, `days_used`).
- the weekly sessions (docs/coaching.md › « Les séances de chaque semaine »): up to FIXED_MAX hard sessions the athlete
  brings (a club's), each on its weekday, at its duration — the week's quality sessions, their content the club's; the
  plan writes its own second one beside a single one when the rules allow two, and none when they allow none (`Fixed`,
  `week_sessions`).
- the sport (docs/coaching.md › « Le vélo »): a cycling plan (`Inputs.sport` BIKE) keeps every rule above — the
  phases, the +10 %, the lighter weeks, the hard share, never two hard days in a row, the ressenti — with the
  cycling sessions (BIKE_TEMPLATES: Seiler 2013, Stepto 1999, all on cyclists) and its own volumes (BIKE_*: (H), a
  ride is longer than a run for the same effort); its sessions say so (`structure["sport"]`).
- the events (docs/coaching.md › « Les événements »): one the athlete comes to is that day's session, and the week is
  written around it (`Occasion`, coaching_around.arrange).
tests/test_coaching_plan.py pins each value and its mark.
"""
import math
import statistics
from dataclasses import dataclass, field, replace
from datetime import date, timedelta

from app.services import race_prep as rp

# ── kinds ───────────────────────────────────────────────────────────────────
FOOTING, LONG, QUALITY, HILLS, RECUP, RACE = "footing", "sortie_longue", "seance", "cotes", "recup", "course"
KINDS = {FOOTING: "Footing", LONG: "Sortie longue", QUALITY: "Séance", HILLS: "Côtes", RECUP: "Récup",
         RACE: "Course"}
HARD = frozenset({LONG, QUALITY, HILLS, RACE})  # a hard day: never two in a row
EASY = frozenset({FOOTING, LONG, RECUP})  # where « Dur » is a signal
EDITABLE = (FOOTING, LONG, QUALITY, HILLS, RECUP)  # what a person may turn a session into

# ── the sport (docs/coaching.md › « Le vélo ») ──────────────────────────────
# The owner, on 21/12/2026: « il faut aussi pouvoir faire des séances à vélo dans l'application et objectifs vélo ». A plan
# trains one sport (CoachingPlan.sport; None: running); a session of the other one (a ride added to a running plan)
# says its sport in its structure. Every session of a cycling plan says it too, so that its name reads anywhere.
RUN, BIKE = "course", "velo"
SPORTS = (RUN, BIKE)
SPORT_WORD = {RUN: "Course à pied", BIKE: "Vélo"}
KINDS_BIKE = {FOOTING: "Endurance vélo", LONG: "Sortie longue vélo", QUALITY: "Séance vélo", HILLS: "Montées vélo",
              RECUP: "Récup vélo", RACE: "Course"}

# ── the rules' constants ────────────────────────────────────────────────────
STEP = 5  # minutes: every duration is rounded to it (choix pratique)
MIN_SESSION = 30  # no session shorter: the ACSM's 30 min a day at moderate intensity (Garber 2011)
GROWTH = 0.10  # (H) +10 % a loading week: under the jumps found with more injuries (Nielsen 2014; Damsted 2019)
SPIKE = 0.10  # no session more than 10 % longer than the longest run of the 30 days before it (Frandsen 2025)
SPIKE_DAYS = 30  # …the 30 days of that study
LIGHT_EVERY = 4  # (H) every 4th week lighter: the load varies (Foster 1998); no study fixes the cycle
LIGHT_FACTOR = 0.75  # (H) −25 % against the last loading week (no study)
# The plan that goes on to the athlete's next race once its own is behind (services/coaching.follow_goal): its week
# 0, the week after the race, is a recovery week — easy running only, at RECOVERY_FACTOR of the base. After the
# 166 km UTMB, most neuromuscular function was back within 9 days and creatine kinase near its baseline by day 9;
# maximal force took 16 days (Millet 2011, 11 runners followed). The race's own week and this one cover those 9 days;
# the build then starts again from the base (+10 % a week). (H) 60 %: no study sets the volume of that week.
RECOVERY = "recuperation"  # the adaptation's reason
RECOVERY_FACTOR = 0.6
WEEK_FLOOR = 60  # choix pratique: a training week never under 1 h (two sessions of MIN_SESSION)
HORIZON_WEEKS = 24  # choix pratique: weeks written at most; a race further away: base weeks first
BLOCK_WEEKS = 12  # choix pratique: without a race, 12 weeks ahead, extended as the weeks pass
SPECIFIC_WEEKS = (6, 8)  # (H) Spécifique: 6 weeks before the taper, 8 when the plan has 16 weeks or more before it
SPECIFIC_LONG_FROM = 16  # (H) …the interval studies ran 6 to 10 weeks (Barnes 2013; Seiler 2013; Esfarjani 2007)
CEILING = (150, 0.7)  # (H) weekly ceiling = 150 min + 70 % of the expected race time… (no study)
CEILING_RANGE = (180, 720)  # (H) …between 3 h and 12 h (no study)
FREE_CEILING = (1.5, 180, 480)  # (H) without a race: 1.5 × the base, between 3 h and 8 h (no study)
HARD_SHARE = 0.20  # at most 20 % of the week's time in hard efforts (Seiler 2010; counted in time: Muñoz 2014)
LONG_SHARE = 0.35  # (H) the long run: about 35 % of the week (no study fixes the share)
LONG_RACE_SHARE = 0.55  # (H) never longer than 55 % of the expected race time… (no study)
LONG_CAP_RANGE = (120, 210)  # (H) …that cap itself between 2 h and 3 h 30 (no study)
FREE_LONG_CAP = 150  # (H) without a race: 2 h 30 (no study)
PEAK_LONG_CAP = 255  # a peak chosen by the athlete: the long run may reach LONG_SHARE of it, still under LONG_RACE_SHARE of the race, 4 h 15 at most: 4 h 18 was the longest trail run in the 29 weeks an elite ultra-trail runner trained for the world championships (Jaén-Carrillo 2024, one athlete)
LONG_NAMED = (45, 75)  # the shortest runs world-class runners call long: 45 min on the track, 75 min for marathoners (Haugen 2022); under the first the day's run is a footing, between the two it is one unless it is longer than the week's other easy runs (`is_long`)
RECUP_CAP = 70  # a recovery jog never longer: the easy runs of world-class runners last 40 to 70 min (Haugen 2022)
SECOND_DAY = 0.7  # (H) an easy run lasts 70 % of the long run at most, and in a week the other days cannot hold, the weekend day after the long run becomes one. Our arithmetic, no study tests the share: world-class runners' easy runs of 50 to 75 min beside long runs of 1 h 15 to 1 h 45 (Tønnessen 2024); training grouped on two days in a row did as well as spread over five (Meyer 2006, 38 untrained adults)
SHORT_RACE_LONG = (1.5, 60)  # (H) a plan made with the profiles: the long run stops at 1.5 × the expected race time (the race distance and a little more at an easy pace: Fokkema 2020, half-marathon), never under 1 h; a race of 1 h 20 or more keeps LONG_CAP_RANGE
TWO_DAYS_QUALITY = 55  # (H) at two days a week the week tops out at the long run's cap plus a 55-min session: what its two sessions can hold (no study), so that a light week and the taper are lighter than the weeks around them
NO_LONG_BEFORE_RACE = 3  # (H) no long run from J-3 on: the taper cuts the volume (Bosquet 2007), the day is ours
TAPER_LAST = (2, 40)  # (H) the last 2 days before the race: an easy run lasts 40 min at most (no study gives the length; the taper cuts the volume and keeps the sessions: Bosquet 2007)
QUALITY_FROM_DAYS = 2  # (H) one quality session from 2 sessions a week (the race counts as one), never on consecutive days: two sessions a week improve the less fit (Wenger & Bell 1986), intensity carries the effect at low frequency (Lenk 2025; Gliemann 2015), 48 h after a hard effort (Stanley 2013)
QUALITY_MIN_WEEK = 75  # (H) …in a week of 75 min or more (a 45-min session and a 30-min run; the race's own minutes count in its week)
QUALITY_FROM_DAYS_BEFORE = 3  # (H) a plan made before the profiles: one quality session from 3 available days, as it was made
TWO_QUALITY = (5, 240)  # (H) two — never more (Seiler & Tønnessen 2009) — from 5 available days and a base of 4 h, a race « pour performer » or « Progresser » entraîné only
# a block that changed nothing (services/block_response, docs/progression-par-bloc.md): each « dose » after it. All 21
# who had not answered to 6 weeks of cycling answered once 2 sessions of 60 min a week were added (Montero & Lundby
# 2017, 78 untrained young men); skiers who had not answered to volume answered to more intensity (Gaskill 1999).
# Adding whole sessions is not done here: the weekly rise stays GROWTH's, the hard share and SPIKE hold as before
DOSE_CEILING = 0.10  # (H) the weekly ceiling 10 % higher: one more GROWTH step (Montero 2017 for the principle)
DOSE_REPS = 1  # (H) one more repetition in the plan's own quality sessions, within HARD_SHARE (Gaskill 1999)
DOSE_MAX = 2  # (H) two doses at most in a plan (no study)
WARM_UP, COOL_DOWN = 15, 10  # (H) around the efforts: a warm-up helps (Fradkin 2010); a cool-down, not shown to
REP_EVERY = 2  # (H) one more repetition every 2 weeks of a phase (no study)
ADAPT_FACTOR = 0.8  # (H) a lighter week after the ressenti: −20 % (the principle: Saw 2016; Meeusen 2013)
SIGNAL_FROM = 4  # (H) « Dur » (4) or « Très dur » (5) on an easy session is a signal
SIGNAL_DAYS = 7  # (H) two signals within 7 days
MISSED_FROM = 2  # (H) two missed sessions in a week (no study)
# planned against done (the owner asked to « voir ce qui était prévu vs ce qui a été fait »): a week run well under
# what it planned is followed by a week built on what was run, +GROWTH, and so on each week until the plan is met
# again, so that the return to the plan is never a jump. The load to follow is the one done, not the one prescribed
# (Impellizzeri 2019; Bourdon 2017); the weekly rise is GROWTH's (Nielsen 2014; Damsted 2019)
SHORT_SHARE = 0.8  # (H) « nettement en dessous »: under 80 % of the minutes planned that week (no study)
REALISE = "realise"  # the adaptation's reason
RESSENTI = ("Très facile", "Facile", "Bien", "Dur", "Très dur")  # 1 … 5
START_CHOICES = (60, 120, 180, 240, 300)  # choix pratique: the 5 coarse starting volumes offered without a history
BASE_RANGE = (60, 900)  # choix pratique: what a typed starting volume is held to
PEAK_RANGE = (180, 1500)  # choix pratique: the peak weeks' volume the athlete may choose instead of `ceiling` (3 h to 25 h); no study fixes a best peak — for a 100 km, weekly km and training speed went with the race time, the volume more (Knechtle 2010; Tanda & Knechtle 2015). The top is what the best do: world-class marathoners train 500–700 h a year, 10 to 13 h a week (Haugen 2022), the best mountain runner 20 to 25 h a week before a race (reported, not a study)
BIKE_PEAK_RANGE = (180, 2100)  # choix pratique: …a cyclist's, 3 h to 35 h: the longest week of three top-5 finishers of the Giro was 34.4 h, their mean 15 to 20 h (Gallo 2022)
PEAK_STEP = 30  # choix pratique: the peak offered by half hours
WEEKDAY_CHOICES = (45, 60, 75, 90, 120, 150, 180)  # choix pratique: « En semaine, par jour », the most a session from Monday to Friday may last; the long run and the weekly sessions keep the day and the length the athlete gave them
BIKE_WEEKDAY_MIN = 60  # choix pratique: …from 1 h on a bike: its quality sessions last 50 min at least
BASE_WEEKS = 4  # the starting volume: the median of the last 4 complete weeks of running
RACE_TIME_STEP = 15  # choix pratique: the rules read the race time to 15 min, a minute more leaves the plan as is
CLIMB_START = 0.6  # (H) the climb aimed at starts at 60 % of the race's D+ per hour, 100 % the week before the taper
CLIMB_RATE_CAP = 500  # (H) never more than 500 m of climb per hour of session
CLIMB_MIN = 100  # (H) no climb target under 100 m
CLIMB_STEP = 50  # metres: a climb target is rounded to it (choix pratique)
DESCENT_EASE_DAYS = 5  # the force lost after downhill running: back in 4 to 5 days (Bontemps 2020)
DESCENT_RUN, DESCENT_EASY = "courues", "souples"  # the structure's « descent »: run them, or take them easy
CLIMB_KEYS = ("cotes_longues",)  # the quality sessions that carry one, with the long run
FORM_FOOTING_SHARE = 0.6  # (H) the footing that replaces a hard session on a low morning: 60 % of its duration…
FORM_FOOTING_CAP = 45  # (H) …and 45 min at most (never under MIN_SESSION): Kiviniemi 2007's easy session lasts 40 min
FORM_LOW_COUNT = 3  # (H) three low mornings…
FORM_LOW_DAYS = 5  # (H) …within five days: the next week is lighter (ADAPT_FACTOR, as the ressenti's)
FORM_KEEP_DAYS = 14  # the low mornings kept on the plan (their dates): what the 3-in-5 rule reads, no more
FORM_RETRY_MIN = 10  # minutes between two readings of Santé while this morning's night has not arrived
FORM = "forme"  # the adaptation's reason
LIGHTENED, MOVED = "allegee", "reportee"  # a session's `form`: lightened on a low morning; moved from one

# ── the profiles (docs/coaching.md › « Les profils ») ───────────────────────
# Three intents, one tap on the start screen. A race is prepared « pour finir » without a time aimed at and « pour
# performer » with one — read, never asked. No study compared these profiles: each rule below removes or holds load
# against today's rules, which are the « performer » ones (the trials they cite ran on trained runners).
ENTRETIEN, PROGRESSER, COURSE = "entretien", "progresser", "course"  # « Garder la forme », « Progresser », « Préparer une course »
INTENTS = (ENTRETIEN, PROGRESSER, COURSE)
FINIR, PERFORMER = "finir", "performer"
# the rule sets the intents come to: a plan made before the profiles (intent None) keeps today's rules untouched
BEFORE, HOLD, ONE, TODAY = "avant", "entretien", "une", "performer"
FORME_FLOOR = 75  # (H) « Garder la forme »: never under 75 min a week, the lower bound of WHO's vigorous band (Bull 2020); runners at any dose had the lower mortality (Lee 2014)
FORME_GROWTH = 0.0  # (H) …and no growth at or above it (+GROWTH a week below): fitness is held with less volume when the intensity is kept (Hickson 1982; Spiering 2021); no dose-response among runners (Pedisic 2020)
FORME_LIGHT = None  # (H) no lighter week: the load does not rise, there is nothing to absorb (aucune étude)
FORME_LONG_CAP = 90  # (H) the longest session held at 1 h 30 (aucune étude)
FORME_REPS = "fewest"  # (H) one quality session at its fewest repetitions, never more: fitness drops when the intensity is cut (Hickson 1985; Spiering 2021)

# a level read from the athlete's history, never asked (training habit only: PaceForge knows no VO2max). Its
# « entraîné » is the studies' « recreational to moderately trained », not their « well trained ».
DEBUTANT, REGULIER, ENTRAINE = "debutant", "regulier", "entraine"
LEVEL_WEEKS = 12  # choix pratique: the level reads the 12 complete weeks (Monday to Sunday) before today
NOVICE = (8, 75)  # (H) « débutant »: fewer than 8 of those weeks with a run, or a median week under 75 min — the novice and restarting runners of the injury studies (Kemler 2018: twice the injuries per hour, as Videbæk 2015); 75 min: Bull 2020
TRAINED = (10, 3, 240, 90)  # (H) « entraîné »: 10 weeks with 3 runs or more, a median week of 4 h or more, a run of 1 h 30 or more — above a VO2max of 50 fewer than 3 sessions no longer improve it (Wenger & Bell 1986); 4 h is TWO_QUALITY's, near the recreational marathoners' 45 km (Muniz-Pumares 2025)
NOVICE_NO_HISTORY = 120  # choix pratique: no run recorded at all — under 2 h a week announced reads « débutant », never « entraîné »
NOVICE_EASY_WEEKS = 8  # (H) a « débutant »: the plan's first 8 weeks easy only — WHO's « gradually increase frequency, intensity and duration » (Bull 2020); the unfit gain from continuous running alone (Milanović 2015); 8 weeks copies a trial's common phase, a design choice (Ramskov 2018)
# the cycling plan's own volumes (docs/coaching.md › « Le vélo »). No study fixes a cyclist's weekly ceiling or
# long ride either: the figures are ours (H), set higher than running's because a ride carries no impact and a
# cyclosportive lasts longer than a run of the same effort; the rules that bound them are running's
BIKE_CEILING = (180, 0.8)  # (H) weekly ceiling = 3 h + 80 % of the expected ride time… (no study)
BIKE_CEILING_RANGE = (240, 900)  # (H) …between 4 h and 15 h (no study)
BIKE_FREE_CEILING = (1.5, 240, 600)  # (H) without a race: 1.5 × the base, between 4 h and 10 h (no study)
BIKE_LONG_RACE_SHARE = 0.8  # (H) the long ride: never longer than 80 % of the expected ride time… (no study)
BIKE_LONG_CAP_RANGE = (120, 360)  # (H) …that cap itself between 2 h and 6 h (no study)
BIKE_FREE_LONG_CAP = 180  # (H) without a race: 3 h (no study)
BIKE_RECUP_CAP = 120  # a recovery ride never longer than 2 h: world-class road cyclists spin 1 to 2 h after a race or a hard session (Tønnessen 2024)
BIKE_WEEKDAY_AUTO = 120  # « En semaine, par jour » left on « Auto », on a bike: 2 h, the shortest easy rides of world-class road cyclists (Tønnessen 2024); running's is RECUP_CAP
BIKE_PEAK_LONG_CAP = 360  # PEAK_LONG_CAP on a bike: 6 h, most of world-class road cyclists' sessions last 3 to 6 h (Tønnessen 2024)
BIKE_SECOND_DAY = 1.0  # (H) …and the other easy rides of a week that size as long as the long ride: no impact to spread (no study)
BIKE_KMH = 25  # (H) a cycling race without a time aimed at: 25 km/h on the flat… (no study: a rough guess)
BIKE_CLIMB_H = 1000  # (H) …and one hour more per 1 000 m of climb (no study)
NOVICE_MAX_DAYS = 4  # (H) …and at most 4 running days used, a day off between runs where the days allow (novices: Videbæk 2015; no study fixes 4)

# ── the weekly sessions (docs/coaching.md › « Les séances de chaque semaine ») ──
# Recurring hard sessions the athlete brings — a club's intervals, a track night — each on its weekday, at its
# duration, added in Coaching's calendar (« Chaque semaine ») or set by the plan itself from a hard-session habit
# (coaching_runs.habit). They are the week's quality sessions. The plan writes their content, from the phase as its own
# sessions (`weekly_session`; owner, on 23/12/2026: « Il n'y a pas de vrai séance fractionné etc ? »); one the athlete
# named, or said to be a club's (FREE_NAME), keeps a content of its own: no repetition is written for it. Their words never assume a club (the owner, on the 26th of November: « On ne sait pas si c'est une
# sortie club »). « Fixed » is their name in the code, from when a plan had one at most.
FIXED_MAX = 2  # about two high-intensity sessions a week are enough to progress; a third gave no further gain (Seiler & Tønnessen 2009): as TWO_QUALITY, the long run beside them
FIXED_KEY = "fixe"  # its structure's key
FIXED_NAME = "Séance intense"  # choix pratique: its name when none is typed
FIXED_NAMES_BEFORE = ("Séance fixe", "Séance dure")  # names given by default before this one: read as it
FIXED_NAME_FIRST = "Séance club"  # the first default, only ever kept in the column's old form: a name of the athlete's since
FREE_NAME = "Séance libre"  # choix pratique: « Contenu libre », tapped without typing a name
FIXED_NAME_MAX = 40  # choix pratique: what a typed name is held to
FIXED_TEXT = "Son contenu est le tien."
FIXED_RANGE = (30, 180)  # choix pratique: what a duration is held to (MIN_SESSION to 3 h)
FIXED_HARD_SHARE = 0.25  # (H) the hard minutes it counts for in HARD_SHARE: a quarter of its duration — 16 × 300 m at maximal aerobic speed in a 75-min club session is about 16 to 19 min of effort (aucune étude)
FIXED_HALF = 0.5  # (H) the weeks the plan would write its fewest repetitions or none: « la moitié des répétitions suffit » — intensity kept, volume down (Bosquet 2007 for the taper; no study for the light week)
FIXED_NOTE = {"affutage": "Affûtage : la moitié des répétitions suffit.",
              "light": "Semaine légère : la moitié des répétitions suffit.",
              "debutant": "Pour l’instant, la moitié des répétitions suffit.",
              # (H) one more than the rules give the week: its intensity kept, half its volume (HARD_SHARE's 20 %)
              "deuxieme": "Deuxième séance intense de la semaine : la moitié des répétitions suffit."}
# (H) beside it, the plan's second quality session takes the phase's session that is not short intervals at speed
# when the phase offers one (threshold, long hills): the club session already is that work (aucune étude; « two at
# most »: Seiler & Tønnessen 2009). The lower, the sooner; a tie keeps the week's parity.
BESIDE_FIXED = {"seuil": 0, "cotes_longues": 0, "rappels": 0, "cotes_courtes": 1, "fartlek": 2, "intervalles": 2,
                "v_seuil": 0, "v_montees": 0, "v_rappels": 0, "v_pma": 2}

# ── a run that was not the session planned (docs/coaching.md › « Les séances et les activités ») ──
# The athlete says what it was. « Une séance intense »: the run is the day's hard session and one of the week's quality
# sessions — the fixed session's rules for that week only (`after_hard`): the week's count (`week_quality`, TWO_QUALITY
# at most: Seiler & Tønnessen 2009), its hard budget (HARD_SHARE, the run counted as FIXED_HARD_SHARE of it), the
# plan's own session kept beside it by BESIDE_FIXED, never two hard days in a row (`move_day`; Stanley 2013).
DECLARED_KEY = "dure"  # its structure's key
DECLARED_NAME = "Séance intense"

# ── a pause (docs/coaching.md › « Faire une pause ») ──
# Ill, injured or away: the athlete says until when, never why. Its sessions are not made up for. A few days off cost
# nothing measurable; from two weeks the maximal oxygen uptake is down about 4–5 %, 10 % at five weeks (Mujika
# 2000; Barbieri 2024). How to come back has no study to set its figures: the shares below are (H).
PAUSE = "pause"  # its reason on a week
PAUSE_MAX = 60  # choix pratique: the longest pause set at once, in days
PAUSE_BACK = 7  # choix pratique: how far back a pause set today reaches, over the sessions already missed
PAUSE_SHORT = 3  # (H) up to 3 days: the plan goes on as it was
PAUSE_WAITS = 4  # (H) a week with 4 days of pause or more does not count as a step up
PAUSE_RETURN = ((7, 0.8), (13, 0.7))  # (H) (up to this many days, share of the week's volume) on the way back…
PAUSE_EASY_DAYS = 14  # (H) …easy sessions only for as many days as the pause, 14 at most
PAUSE_LONG = ((28, 0.6), (None, 0.5))  # (H) from 14 days: the volume starts again from this share, then +10 % a week

PHASES = {"base": "Base", "specifique": "Spécifique", "affutage": "Affûtage", "progression": "Progression",
          "entretien": "Entretien", "apres": "Après la course"}
REASONS = {
    "ressenti": "Semaine allégée : tes séances faciles t’ont paru dures.",
    "manquees": "Semaine allégée : plusieurs séances manquées la semaine dernière.",
    "semaine_manquee": "Même volume que la semaine dernière, restée sans séance.",
    "reprise": "Reprise en douceur après deux semaines sans séance.",
    RECOVERY: "Semaine de récupération après ta course : footings faciles seulement, puis le plan repart.",
    REALISE: "Volume repris de ce que tu as couru la semaine dernière, +10 %.",
    FORM: "Semaine allégée : ta récupération est restée basse plusieurs matins.",
    PAUSE: "Reprise en douceur après la pause : séances faciles seulement.",
}
EASED = ("ressenti", "manquees", FORM, PAUSE)  # the weeks whose sessions are all easy
# the levels of intensity: by feel first (the talk test: Persinger 2004; Foster 2008), a heart-rate range when a
# maximum is known (the app's own five zones, heart_rate_zones: level 1 = zones 1–2, level 2 = zones 2–3, level 3 =
# zone 4; HR_FAST for « vite » efforts of 3 min or more; none for shorter efforts, where the heart rate lags), and a
# pace from the athlete's critical speed (coaching_pace). Speech turns difficult at the ventilatory
# threshold, about 86–89 % of the peak heart rate on a treadmill (Persinger 2004): « facile » stays under it,
# « soutenu » (80–90 %) holds it. The zones' bounds are the app's (H).
LEVELS = {1: "très facile", 2: "facile", 3: "soutenu", 4: "vite"}
FEEL = {1: "Très facile : tu parles sans y penser.", 2: "Facile : tu peux tenir une conversation.",
        3: "Soutenu : quelques mots, pas des phrases.", 4: "Vite : parler devient impossible."}
HR_ZONES = {1: (1, 2), 2: (2, 3), 3: (4, 4)}
# « vite » efforts of LAG_MIN or more (intervals, long hills): 90–95 % of the maximal heart rate, reached by the end
# of each effort (Helgerud 2007: 4 × 4 min at 90–95 %). Shorter efforts (fartlek, short hills, rappels) keep none:
# the heart rate lags behind a short effort; the 3 min are (H), our intervals' length (Helgerud's were 4).
HR_FAST = (90, 95)
LAG_MIN = 3

# the quality sessions: (kind, minutes of an effort, minutes of its recovery, level, fewest and most repetitions,
# how the effort is said, how the recovery is said). Each format is one a study ran, or sits inside what it ran
# (docs/coaching.md › « Les séances de qualité »); the fewest repetitions, lower than the studies', are ours (H):
# - seuil: 4 × 8 min at 90 % of the peak heart rate did better than 4 × 4 and 4 × 16 min (Seiler 2013);
# - intervalles: efforts of 3 to 5 min load the most (Seiler & Sjursen 2004), run hard — 90–95 % of the maximal
#   heart rate (Helgerud 2007), up to 8 repetitions (Esfarjani 2007): « vite », not « soutenu »;
# - fartlek: 2-min efforts with equal recoveries reach about 92 % of VO2max (Seiler & Sjursen 2004);
# - côtes longues: 6 × 4 min uphill (Seiler & Hetlelid 2005); côtes courtes: any hard uphill interval helps a
#   5-km time (Barnes 2013), 1-min efforts load less (Seiler & Sjursen 2004) — the base phase's;
# - recoveries: about 2 min is enough between 4-min efforts, 1 to 4 min changes little (Seiler & Hetlelid 2005);
# - rappels: a taper keeps the intensity (Bosquet 2007); their format is ours (H).
TEMPLATES = {
    "cotes_courtes": (HILLS, 1, 2, 4, 6, 10, "en côte", "récup en descente"),
    "fartlek": (QUALITY, 2, 2, 4, 5, 8, "vite", "récup 2 min"),
    "seuil": (QUALITY, 8, 2, 3, 2, 4, "soutenu", "récup 2 min"),
    "cotes_longues": (HILLS, 4, 3, 4, 3, 6, "en côte", "récup en descente"),
    "intervalles": (QUALITY, 3, 2, 4, 4, 8, "vite", "récup 2 min"),
    "rappels": (QUALITY, 2, 2, 3, 3, 5, "soutenu", "récup 2 min"),
}
# the cycling sessions (docs/coaching.md › « Le vélo »), each a format a study ran on cyclists, or inside it:
# - v_seuil: 4 × 8 min did better than 4 × 4 and 4 × 16 min (Seiler 2013: 35 amateur cyclists, the same study
#   running's « seuil » takes its format from);
# - v_pma: 8 × 4 min at 85 % of the peak power gave the largest gain in a 40-km time trial among five formats
#   (Stepto 1999, 20 cyclists); the 2-min recovery is ours (H, Stepto's was 1 min 30);
# - v_montees: the threshold's efforts on a climb, 5 min (H: the cyclosportive's climbs; no study compared them on
#   the flat and uphill);
# - v_rappels: a taper keeps the intensity (Bosquet 2007); the format is ours (H), as running's.
# Polarized: easy rides around these sessions, little in between (Neal 2013, 12 trained cyclists: 80 % easy, 20 %
# hard did better than a threshold model) — what HARD_SHARE already holds.
BIKE_TEMPLATES = {
    "v_montees": (HILLS, 5, 3, 3, 3, 6, "en montée, au seuil", "récup en descente"),
    "v_pma": (QUALITY, 4, 2, 4, 4, 8, "vite (PMA)", "récup 2 min"),
    "v_seuil": (QUALITY, 8, 2, 3, 2, 4, "au seuil", "récup 2 min"),
    "v_rappels": (QUALITY, 2, 2, 3, 3, 5, "soutenu", "récup 2 min"),
}
TEMPLATES.update(BIKE_TEMPLATES)
BIKE_BY_PHASE = {"base": ("v_montees", "v_pma"), "specifique": ("v_seuil", "v_pma"), "affutage": ("v_rappels", "v_rappels"),
                 "progression": ("v_pma", "v_montees", "v_seuil"), "entretien": ("v_pma", "v_montees", "v_seuil")}
# which one, by phase: the week's parity picks in the pair (the second quality session of a week takes the other)
BY_PHASE = {"base": ("cotes_courtes", "fartlek"), "specifique_trail": ("seuil", "cotes_longues"),
            "specifique_route": ("seuil", "intervalles"), "affutage": ("rappels", "rappels"),
            "progression": ("fartlek", "cotes_courtes", "seuil"), "entretien": ("fartlek", "cotes_courtes", "seuil")}


@dataclass(frozen=True)
class Goal:
    """The race aimed at; `race_day` None: « Progresser, sans course »."""
    race_day: date | None = None
    race_minutes: float | None = None  # the race page's objective, else its estimate, else race_prep.expected_s
    trail: bool = True
    route_id: int | None = None
    name: str = ""
    time_kind: str = ""  # which one `race_minutes` is: objectif | estimation | approx
    climb_rate: float | None = None  # a trail race's D+ per hour of race (metres); None: no climb target
    km: float | None = None  # its distance (a road race's pace is plain arithmetic: coaching_view.target)


@dataclass(frozen=True)
class Fixed:
    """A weekly session of the athlete's: its weekday (0 = Monday), its duration (minutes) and its name."""
    day: int
    minutes: int
    name: str = FIXED_NAME

    @property
    def written(self) -> bool:
        """The plan writes its content; False: named by the athlete, its content is theirs (a club's)."""
        return self.name == FIXED_NAME


# ── the events the athlete comes to (docs/coaching.md › « Les événements ») ──
EVENT_KEY = "evenement"  # its session's structure's key
OCCASION_OUTING, OCCASION_RACE, OCCASION_STAY = "sortie", "course", "stage"  # the event's kind (events.KINDS)
OCCASION_CLUB = "club"  # a club's session the athlete said (services/club), no event


@dataclass(frozen=True)
class Occasion:
    """An event the athlete said « Je viens » to: the plan is written around it (coaching_around.arrange)."""
    event: int
    kind: str  # OCCASION_*
    day: date
    known: date  # the day the athlete accepted: nothing before it is changed
    minutes: int | None = None  # its expected time; None: not known
    end: date | None = None  # a stay of several days
    sport: str | None = None  # RUN or BIKE when the event says it; None: the plan's
    # a dated race of the athlete's own (« Mes courses »), before the plan's race: its Route; `event` is then its
    # negative, so that no real event ever shares it
    route: int | None = None
    name: str = ""
    hard: bool = False  # a club's session: intervals, hills, tempo; False: an easy one
    text: str = ""  # … and what the club announced

    @property
    def last(self) -> date:
        return self.end or self.day


@dataclass(frozen=True)
class Inputs:
    days: tuple[int, ...]  # weekdays available (0 = Monday)
    long_day: int
    base: int  # starting weekly minutes
    start_monday: date  # week 0
    goal: Goal = Goal()
    adaptations: dict = field(default_factory=dict)  # {Monday ISO: {"reason", "factor", "base"}}
    # the athlete's real runs of the last SPIKE_DAYS days, (day, minutes): what the single-session rule reads for
    # the days behind; empty (no run recorded): the plan's own sessions stand for them
    recent: tuple[tuple[date, int], ...] = ()
    # the profile (docs/coaching.md › « Les profils »): the intent chosen on the start screen — None for a plan made
    # before the profiles, which keeps the rules it was made with — and the level read when it was made
    intent: str | None = None
    level: str | None = None
    # the athlete's weekly sessions (a club's), by weekday; none: the plan places every quality session itself
    fixed: tuple[Fixed, ...] = ()
    # the peak weeks' volume the athlete chose (« Semaines de pic », PEAK_RANGE); None: `ceiling`'s, scaled to the race
    peak: int | None = None
    # the most a session from Monday to Friday may last (« En semaine, par jour »); None: « Auto » (`weekday_of`)
    weekday: int | None = None
    # the sport the plan trains: RUN, or BIKE (docs/coaching.md › « Le vélo »)
    sport: str = RUN
    # the events the athlete comes to; none: the plan is byte for byte what it was before them
    occasions: tuple[Occasion, ...] = ()
    # the Mondays from which one more « dose » applies: the weeks after a block that changed nothing (block_response)
    doses: tuple[date, ...] = ()
    # the athlete's pauses, (first day, last day), apart from one another and in order; none: nothing changes
    pauses: tuple[tuple[date, date], ...] = ()
    # the Monday of a lighter week the athlete chose: one every LIGHT_EVERY weeks from it, before and after; None: the
    # 4th week of each block, counted from the plan's start
    light: date | None = None


@dataclass(frozen=True)
class Level:
    """The level read from the history (`read_level`) and why: the weeks with a run, the weeks with 3 runs or more,
    the median week and the longest run (minutes) of the LEVEL_WEEKS weeks; `history` False: no run recorded, the
    level comes from the volume announced (`base`)."""
    level: str
    weeks: int = 0
    busy: int = 0
    median: int = 0
    longest: int = 0
    history: bool = True
    base: int = 0


def read_level(runs, today: date, base: int) -> Level:
    """The athlete's level from `runs` (anything with a `.day` and its `.minutes`) of the LEVEL_WEEKS complete weeks
    before `today`; two runs the same day count as one day of running. Never asked; without any run recorded, read
    from the volume announced (NOVICE_NO_HISTORY), never « entraîné »."""
    m0 = monday_of(today)
    first = m0 - timedelta(weeks=LEVEL_WEEKS)
    minutes: dict[date, float] = {}
    days: dict[date, set] = {}
    longest = 0.0
    for run in runs:
        if first <= run.day < m0 and run.minutes > 0:
            week = monday_of(run.day)
            minutes[week] = minutes.get(week, 0.0) + run.minutes
            days.setdefault(week, set()).add(run.day)
            longest = max(longest, float(run.minutes))
    if not minutes:
        return Level(DEBUTANT if base < NOVICE_NO_HISTORY else REGULIER, history=False, base=int(base))
    weekly = [minutes.get(first + timedelta(weeks=i), 0.0) for i in range(LEVEL_WEEKS)]
    weeks, busy = len(minutes), sum(1 for d in days.values() if len(d) >= TRAINED[1])
    median = int(round(statistics.median(weekly)))
    if weeks < NOVICE[0] or median < NOVICE[1]:
        level = DEBUTANT
    elif busy >= TRAINED[0] and median >= TRAINED[2] and longest >= TRAINED[3]:
        level = ENTRAINE
    else:
        level = REGULIER
    return Level(level, weeks, busy, median, int(round(longest)), True, int(base))


def novice(inp: "Inputs") -> bool:
    """The « débutant » rules apply: a plan made with the profiles, at the « débutant » level."""
    return inp.intent is not None and inp.level == DEBUTANT


def days_used(inp: "Inputs") -> tuple[int, ...]:
    """The days the plan writes on: the days available, the weekly sessions' weekdays with them — for a « débutant »,
    NOVICE_MAX_DAYS of them at most, the long run's day first, the weekly sessions' next, then each time the day
    furthest from those kept (around the week), the earliest on a tie."""
    days = tuple(sorted(set(inp.days) | {f.day for f in inp.fixed}))
    if not novice(inp) or len(days) <= NOVICE_MAX_DAYS:
        return days
    kept = [inp.long_day if inp.long_day in days else default_long_day(days)]
    kept += [f.day for f in inp.fixed if f.day not in kept]
    while len(kept) < NOVICE_MAX_DAYS:
        kept.append(max((d for d in days if d not in kept), key=lambda d: (min(circular(d, k) for k in kept), -d)))
    return tuple(sorted(kept))


def aim(goal: Goal) -> str | None:
    """A race is prepared « pour performer » when it has an objective (the race page's, or the time typed with a race
    without a course), « pour finir » otherwise — read, never asked; None without a race."""
    if goal.race_day is None:
        return None
    return PERFORMER if goal.time_kind == "objectif" else FINIR


def rule_set(inp: Inputs) -> str:
    """Which rules the plan follows (docs/coaching.md › « Les profils »):
    - BEFORE: a plan made before the profiles — today's rules, untouched, until « Refaire le plan »;
    - HOLD: « Garder la forme » — the volume held, no lighter week, one quality session at its fewest repetitions,
      the long run held at 1 h 30;
    - ONE: « Progresser », and a race « pour finir » — today's rules with one quality session a week at most;
    - TODAY: a race « pour performer » — today's rules (two quality sessions from 5 days and 4 h).
    A « course » plan whose race is behind or gone goes on as « Progresser »."""
    if inp.intent is None:
        return BEFORE
    if inp.intent == ENTRETIEN:
        return HOLD
    if inp.level == DEBUTANT:  # a « débutant » prepares a race « pour finir »
        return ONE
    if inp.intent == COURSE and aim(inp.goal) == PERFORMER:
        return TODAY
    if inp.intent != COURSE and inp.level == ENTRAINE:  # « Progresser », entraîné: today's rules
        return TODAY
    return ONE


@dataclass
class Planned:
    day: date
    kind: str
    minutes: int
    structure: dict


@dataclass
class Week:
    monday: date
    index: int
    phase: str
    target: int  # the week's training minutes aimed at
    sessions: list[Planned]
    light: bool = False  # the 4th week
    reason: str | None = None  # an adaptation's
    limit: int | None = None  # the longest a session of this week may be (`session_limit`); None: no run before it

    @property
    def minutes(self) -> int:
        """Training minutes planned (the race itself left out)."""
        return sum(s.minutes for s in self.sessions if s.kind != RACE)


# ── small helpers ───────────────────────────────────────────────────────────

def monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


def round5(x: float) -> int:
    return int(math.floor(x / STEP + 0.5)) * STEP


def ceil5(x: float) -> int:
    return int(math.ceil(x / STEP - 1e-9)) * STEP


def floor5(x: float) -> int:
    return int(math.floor(x / STEP + 1e-9)) * STEP


def clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def circular(a: int, b: int) -> int:
    """Days between two weekdays, around the week (Sunday and Monday are neighbours)."""
    d = abs(a - b) % 7
    return min(d, 7 - d)


def default_long_day(days: tuple[int, ...]) -> int:
    """Sunday when it is available, else the last available day."""
    return 6 if 6 in days else max(days)


def starting_minutes(weekly: list[float]) -> int | None:
    """The starting volume from the last complete weeks' running minutes (the median, to 5 min, held to
    BASE_RANGE's floor); None without any running in them: the athlete is asked."""
    if not weekly or not any(m > 0 for m in weekly):
        return None
    return int(clamp(round5(statistics.median(weekly)), BASE_RANGE[0], BASE_RANGE[1]))


def rule_minutes(goal: Goal) -> float:
    """The expected race time as the rules read it: to RACE_TIME_STEP, so that an estimate moving by a minute from
    one day to the next does not rewrite the weeks (the race's own session keeps the exact time)."""
    return max(RACE_TIME_STEP, math.floor((goal.race_minutes or 0) / RACE_TIME_STEP + 0.5) * RACE_TIME_STEP)


def ceiling(goal: Goal, base: int, sport: str = RUN) -> int:
    """The weekly ceiling: scaled to the race, never under the base (the plan never asks for less than the habit).
    A cycling plan: its own figures (BIKE_CEILING…)."""
    bike = sport == BIKE
    if goal.race_day is not None and goal.race_minutes:
        a, b = BIKE_CEILING if bike else CEILING
        top = clamp(a + b * rule_minutes(goal), *(BIKE_CEILING_RANGE if bike else CEILING_RANGE))
    else:
        k, lo, hi = BIKE_FREE_CEILING if bike else FREE_CEILING
        top = clamp(k * base, lo, hi)
    return int(max(round5(top), base))


def long_cap(goal: Goal, sport: str = RUN) -> int:
    bike = sport == BIKE
    if goal.race_day is not None and goal.race_minutes:
        share = BIKE_LONG_RACE_SHARE if bike else LONG_RACE_SHARE
        return int(round5(clamp(share * rule_minutes(goal), *(BIKE_LONG_CAP_RANGE if bike else LONG_CAP_RANGE))))
    return BIKE_FREE_LONG_CAP if bike else FREE_LONG_CAP


def may_add(inp: Inputs, monday: date) -> bool:
    """Whether a dose may be added from the week of `monday`: never for « Garder la forme » (its volume is held), a
    « débutant » (twice the injuries per hour: Videbæk 2015), a plan made before the profiles, nor from the taper on;
    nor when it would change nothing (the peak chosen by the athlete is kept, the weekly sessions are theirs)."""
    if inp.intent is None or rule_set(inp) == HOLD or novice(inp) or (inp.peak and inp.fixed):
        return False
    rd = inp.goal.race_day
    return (rd is None or monday < taper_start(rd)) and doses_at(inp, monday) < DOSE_MAX


def doses_at(inp: Inputs, monday: date) -> int:
    """The doses that apply to the week of `monday`: those of this plan's own weeks, DOSE_MAX at most."""
    return min(DOSE_MAX, sum(1 for d in inp.doses if inp.start_monday < d <= monday))


def ceiling_of(inp: Inputs, base: int, doses: int = 0) -> int:
    """The weekly ceiling for this plan: `ceiling` (or the peak the athlete chose, never under the base), and for a plan made with the profiles that writes on two days,
    no more than its two sessions can hold (the long run at its cap and a session of TWO_DAYS_QUALITY — or the
    fixed session, at its own duration)."""
    # a dose raises the plan's own ceiling, never past the highest one of its kind, nor the peak the athlete chose
    top = max(inp.peak, base) if inp.peak else ceiling(inp.goal, base, inp.sport)
    if doses and not inp.peak:
        most = CEILING_RANGE[1] if inp.goal.race_day is not None else FREE_CEILING[2]
        top = max(top, min(most, round5(top * (1 + DOSE_CEILING * doses))))
    if inp.intent is not None and rule_set(inp) != HOLD and len(days_used(inp)) == 2:
        top = min(top, long_cap_of(inp) + (sum(f.minutes for f in inp.fixed) or TWO_DAYS_QUALITY))
    held = week_holds(inp)
    return top if held is None else min(top, held)


def peak_range(sport: str = RUN) -> tuple[int, int]:
    """What « Semaines de pic » may be, by sport."""
    return BIKE_PEAK_RANGE if sport == BIKE else PEAK_RANGE


def weekday_choices(sport: str = RUN) -> tuple[int, ...]:
    """What « En semaine, par jour » may be, by sport."""
    return tuple(m for m in WEEKDAY_CHOICES if sport != BIKE or m >= BIKE_WEEKDAY_MIN)


def within_days(inp: Inputs) -> bool:
    """The athlete chose a peak or a weekday limit: each day holds what it can (`_within_days`). Without either, the
    plan is written as before; « Garder la forme », whose volume is held, and a plan made before the profiles too."""
    return bool(inp.peak or inp.weekday) and inp.intent is not None and rule_set(inp) != HOLD


def weekday_of(inp: Inputs) -> int | None:
    """The most a session from Monday to Friday lasts: what the athlete said, else as long as an easy run usually is
    (RECUP_CAP; BIKE_WEEKDAY_AUTO on a bike), or the first of the choices whose week holds the starting volume: « Auto »
    never takes from what the athlete runs today. None for a plan not written `within_days`."""
    if not within_days(inp):
        return None
    if inp.weekday:
        return inp.weekday
    usual = BIKE_WEEKDAY_AUTO if inp.sport == BIKE else RECUP_CAP
    choices = [usual, *(m for m in weekday_choices(inp.sport) if m > usual)]
    return next((m for m in choices if (week_holds(replace(inp, weekday=m)) or 0) >= inp.base), choices[-1])


def week_holds(inp: Inputs) -> int | None:
    """The most a loading week holds on this plan's days, each session at the longest the rules let it be: a volume
    aimed at above it would never be written, and the lighter weeks and the taper, shares of that volume, would not
    be lighter. None for a plan not written `within_days`."""
    if not within_days(inp):
        return None
    m = inp.start_monday
    far = replace(inp.goal, race_day=m + timedelta(weeks=HORIZON_WEEKS)) if inp.goal.race_day is not None else inp.goal
    info = {"target": 7 * 24 * 60, "light": False, "easy": False}
    sessions = week_sessions(m, replace(inp, goal=far, doses=()), info, "base", NOVICE_EASY_WEEKS)
    return sum(s.minutes for s in sessions) or None


def long_cap_of(inp: Inputs) -> int:
    """The long run's cap for this plan: « Garder la forme » holds it at FORME_LONG_CAP; a plan made with the
    profiles stops it at SHORT_RACE_LONG × the expected race time when that is under the usual cap (a short race)."""
    if rule_set(inp) == HOLD:
        return FORME_LONG_CAP
    cap, goal = long_cap(inp.goal, inp.sport), inp.goal
    if inp.peak and within_days(inp):  # a bigger peak asked for: the long run keeps its share of it
        share = min(LONG_SHARE * max(inp.peak, inp.base), BIKE_PEAK_LONG_CAP if inp.sport == BIKE else PEAK_LONG_CAP)
        if goal.race_day is not None and goal.race_minutes:
            share = min(share, (BIKE_LONG_RACE_SHARE if inp.sport == BIKE else LONG_RACE_SHARE) * rule_minutes(goal))
        cap = max(cap, floor5(share))
    if inp.intent is not None and goal.race_day is not None and goal.race_minutes:
        cap = min(cap, max(SHORT_RACE_LONG[1], int(round5(SHORT_RACE_LONG[0] * rule_minutes(goal)))))
    return cap


# ── one session against the longest run of the last 30 days ─────────────────

def session_limit(longest: float | None, taper: bool = False) -> int | None:
    """The longest a session may be when the longest run of the SPIKE_DAYS days before it lasted `longest` minutes:
    10 % more (Frandsen 2025: past it, the rate of overuse injuries rises — 5 205 runners, in distance; here in
    time). To 5 min, rounded down; one step of 5 min is always left, or a plan in 5-min steps could never grow
    under 50 min — that step is more than 10 % there, the rounding's doing, not the study's. Never under
    MIN_SESSION. None without a run to compare with. `taper`: a week of Affûtage, where no session grows at all —
    its volume comes down (Bosquet 2007), so nothing in it is longer than the longest run before it."""
    if not longest or longest <= 0:
        return None
    if taper:
        return int(max(MIN_SESSION, floor5(longest)))
    return int(max(MIN_SESSION, floor5((1 + SPIKE) * longest), floor5(longest) + STEP))


# ── a trail race's climb ────────────────────────────────────────────────────

def climb_share(monday: date, inp: Inputs) -> float:
    """How much of the race's D+ per hour a week aims at: CLIMB_START on week 0, growing by equal steps to the whole
    on the last week before the taper, and the whole from then on."""
    rd = inp.goal.race_day
    if rd is None:
        return 1.0
    last = taper_start(rd) - timedelta(weeks=1)
    span = (last - inp.start_monday).days // 7
    if span <= 0 or monday >= last:
        return 1.0
    k = max(0, (monday - inp.start_monday).days // 7)
    return CLIMB_START + (1 - CLIMB_START) * k / span


def climb_target(goal: Goal, minutes: int, share: float = 1.0) -> int | None:
    """The climb a session of `minutes` aims at for a trail race (metres, to CLIMB_STEP): the race's D+ per hour
    (held to CLIMB_RATE_CAP) × the week's share × the session's hours; None for a road race, without a race, or
    under CLIMB_MIN."""
    if goal.race_day is None or not goal.trail or not goal.climb_rate or goal.climb_rate <= 0:
        return None
    metres = min(goal.climb_rate, CLIMB_RATE_CAP) * share * minutes / 60
    target = int(math.floor(metres / CLIMB_STEP + 0.5)) * CLIMB_STEP
    return target if target >= CLIMB_MIN else None


def with_climb(session: "Planned", goal: Goal, share: float) -> "Planned":
    """The long run and the long-hill session with their climb target (in the structure: {"climb": metres}) and how
    to run its descents ({"descent": DESCENT_RUN or DESCENT_EASY})."""
    if session.kind == LONG or (session.structure or {}).get("key") in CLIMB_KEYS:
        target = climb_target(goal, session.minutes, share)
        if target:
            easy = goal.race_day is not None and 0 <= (goal.race_day - session.day).days <= DESCENT_EASE_DAYS
            session.structure = {**session.structure, "climb": target,
                                 "descent": DESCENT_EASY if easy else DESCENT_RUN}
    return session


# ── phases ──────────────────────────────────────────────────────────────────

def taper_start(race_day: date) -> date:
    """The Monday of the week holding J-14: the first week of Affûtage."""
    return monday_of(race_day - timedelta(days=rp.TAPER_DAYS))


def specific_weeks(start_monday: date, race_day: date) -> int:
    before = max(0, (taper_start(race_day) - start_monday).days // 7)
    return min(before, SPECIFIC_WEEKS[1] if before >= SPECIFIC_LONG_FROM else SPECIFIC_WEEKS[0])


def phase_of(monday: date, inp: Inputs) -> str:
    rd = inp.goal.race_day
    if rd is None:
        return "entretien" if rule_set(inp) == HOLD else "progression"
    if monday > monday_of(rd):
        return "apres"
    first = taper_start(rd)
    if monday >= first:
        return "affutage"
    weeks_to_taper = (first - monday).days // 7
    return "specifique" if weeks_to_taper <= specific_weeks(inp.start_monday, rd) else "base"


def horizon(inp: Inputs, today: date) -> list[date]:
    """The Mondays generated: from this week to the race week (24 weeks at most), or 12 weeks without a race; none
    once the race is behind."""
    m0, rd = monday_of(today), inp.goal.race_day
    if rd is None:
        n = BLOCK_WEEKS
    elif rd < today:
        return []
    else:
        n = min(HORIZON_WEEKS, (monday_of(rd) - m0).days // 7 + 1)
    return [m0 + timedelta(weeks=i) for i in range(n)]


# ── weekly volume ───────────────────────────────────────────────────────────

def paused(inp: Inputs, day: date) -> bool:
    return any(first <= day <= last for first, last in inp.pauses)


def eases_back(first: date, last: date) -> bool:
    """Whether the plan comes back gently after this pause (more than PAUSE_SHORT days)."""
    return (last - first).days + 1 > PAUSE_SHORT


@dataclass(frozen=True)
class PauseWeek:
    """What the pauses make of a week: `waits`, it is no step up; `easy`, easy sessions only at `factor` of its volume;
    `restart`, (the pause's first day, the share of the volume before it) the progression starts again from."""
    waits: bool = False
    easy: bool = False
    factor: float = 1.0
    restart: tuple[date, float] | None = None


def pause_week(inp: Inputs, monday: date) -> PauseWeek:
    """The pauses read for the week of `monday`."""
    days = [monday + timedelta(days=i) for i in range(7)]
    waits, easy, factor, restart = sum(paused(inp, d) for d in days) >= PAUSE_WAITS, False, 1.0, None
    for first, last in inp.pauses:
        if not eases_back(first, last):
            continue
        length, back = (last - first).days + 1, last + timedelta(days=1)
        gentle = [d for d in days if back <= d < back + timedelta(days=min(length, PAUSE_EASY_DAYS))]
        if len(gentle) < 3 and back not in days:
            continue
        easy = True
        share = next((f for upto, f in PAUSE_RETURN if length <= upto), None)
        if share is not None:
            factor = min(factor, share)
        elif back in days:
            restart = (first, next(f for upto, f in PAUSE_LONG if upto is None or length <= upto))
    return PauseWeek(waits, easy, factor, restart)


def week_targets(inp: Inputs, until: date) -> dict[date, dict]:
    """{Monday: {"target", "light", "reason", "easy"}} from week 0 to `until`. A chain: each week's volume reads the
    weeks before it (a repeated week shifts the progression by one, a restart starts it again from its new base),
    so it is computed from week 0 every time: the same answer whatever the day it is asked."""
    rd = inp.goal.race_day
    first_taper = taper_start(rd) if rd else None
    hold = rule_set(inp) == HOLD  # « Garder la forme »: the base held (raised to FORME_FLOOR first), no lighter week
    out: dict[date, dict] = {}
    base, anchor, shift, top = inp.base, 0, 0, ceiling_of(inp, inp.base)
    k, m = 0, inp.start_monday
    while m <= until:
        a = (inp.adaptations or {}).get(m.isoformat()) or {}
        reason = a.get("reason")
        if reason == "reprise" and a.get("base"):
            base, anchor, shift = int(a["base"]), k, 0
            top = ceiling_of(inp, base)
        elif reason == "semaine_manquee":
            shift += 1
        pause = pause_week(inp, m) if inp.pauses else PauseWeek()
        if pause.restart is not None:  # back from two weeks or more: a share of the volume before, then up again
            before = [out[x]["target"] for x in sorted(out) if x < monday_of(pause.restart[0])][-4:]
            volume_before = statistics.median(before) if before else base
            base, anchor, shift = max(WEEK_FLOOR, round5(volume_before * pause.restart[1])), k, 0
        elif pause.waits and reason != "semaine_manquee":
            shift += 1
        rel = k - anchor
        planned, capped = None, False
        # where this week stands in its block, 0 to 3: counted from the start, or set by the lighter week chosen
        ahead = 0 if inp.light is None else LIGHT_EVERY - 1 - (inp.light - (m - timedelta(weeks=rel))).days // 7 % LIGHT_EVERY
        spot = rel + ahead
        light = spot % LIGHT_EVERY == LIGHT_EVERY - 1 and not hold
        # loading weeks behind it (a lighter week: 75 % of the last loading week, which the next one builds on)
        steps = max(0, rel - spot // LIGHT_EVERY - shift - (1 if light else 0))
        if hold:
            steps = max(0, rel - shift)
            volume = base * (1 + FORME_GROWTH) ** steps if base >= FORME_FLOOR else min(
                FORME_FLOOR, base * (1 + GROWTH) ** steps)
        else:
            more = doses_at(inp, m)
            volume = (min(max(top, ceiling_of(inp, base, more)) if more else top, base * (1 + GROWTH) ** steps)
                      * (LIGHT_FACTOR if light else 1))
        easy = reason in ("ressenti", "manquees", FORM, RECOVERY)
        cut = float(a.get("factor") or ADAPT_FACTOR) if easy else 1.0
        if pause.easy:  # one reduction, never two stacked: the largest of the pause's, the ressenti's, a lighter week's
            cut = min(cut, pause.factor / LIGHT_FACTOR if light else pause.factor)
            easy, reason = True, reason if reason == RECOVERY else PAUSE
        if rd and first_taper and m >= first_taper:
            # Affûtage: race_prep's bands on the base = the median of the 4 weeks before it (its own rule); the
            # ressenti never cuts a taper further, it only turns its reminder into a footing
            before = [out[x]["target"] for x in sorted(out) if x < first_taper][-4:]
            band = rp.week_target(statistics.median(before) if before else base, m, rd)
            volume, light = (sum(band) / 2 if band else 0), False
            if m > monday_of(rd):
                volume = 0
            planned = volume
        else:
            previous = out.get(m - timedelta(weeks=1))
            if reason == "semaine_manquee" and previous:
                volume, light = previous["target"], False  # the week missed, again; the progression waits a week
            if easy:
                volume *= min(cut, 1.0)
            volume = max(volume, WEEK_FLOOR)
            planned = volume
            if a.get("cap"):  # a week built on what was run the week before (`under_done`)
                volume = max(min(volume, float(a["cap"])), WEEK_FLOOR)
                capped = volume < planned
        if reason == REALISE and not capped:
            reason = None
        out[m] = {"target": round5(volume), "light": light, "reason": reason if reason in REASONS else None,
                  "easy": easy, "planned": round5(planned), "capped": capped, "rel": spot}
        k, m = k + 1, m + timedelta(weeks=1)
    return out


def blocks(inp: Inputs, until: date) -> list[tuple[date, date]]:
    """[(first Monday, the Monday after)] of the plan's blocks ended by `until`: LIGHT_EVERY weeks each, counted as
    `week_targets` counts them (a restart starts a block again), before the race week."""
    targets, rd = week_targets(inp, until), inp.goal.race_day
    size = timedelta(weeks=LIGHT_EVERY)
    return [(m - size, m) for m in sorted(targets) if m - size in targets
            and targets[m - timedelta(weeks=1)]["rel"] % LIGHT_EVERY == LIGHT_EVERY - 1
            and targets[m - size]["rel"] == targets[m - timedelta(weeks=1)]["rel"] - LIGHT_EVERY + 1
            and (rd is None or m <= monday_of(rd))]


# ── one session's structure ─────────────────────────────────────────────────

def steady(minutes: int, level: int, kind: str = "continu") -> dict:
    return {"steps": [{"t": kind, "min": int(minutes), "level": level}], "text": ""}


def quality_session(key: str, reps: int) -> tuple[str, int, dict]:
    """(kind, minutes, structure) of a quality session: warm-up, `reps` efforts with their recoveries (none after the
    last one), cool-down padded so that the whole is a multiple of 5 min."""
    kind, effort, recov, level, _lo, _hi, said, rest = TEMPLATES[key]
    block = reps * effort + (reps - 1) * recov
    total = ceil5(WARM_UP + block + COOL_DOWN)
    text = f"{reps} × {effort} min {said}, {rest}"
    return kind, total, {"key": key, "text": text, **({"sport": BIKE} if key in BIKE_TEMPLATES else {}), "steps": [
        {"t": "echauffement", "min": WARM_UP, "level": 2},
        {"t": "bloc", "reps": reps, "effort": effort, "recup": recov, "level": level},
        {"t": "retour", "min": total - WARM_UP - block, "level": 1}]}


def hard_minutes(structure: dict | None) -> float:
    """Minutes of hard effort (level 3 or more) in a session's structure; the fixed session's and a run declared
    « une séance intense »: their estimate."""
    if is_held(structure) or is_declared(structure):
        return float((structure or {}).get("hard") or 0)
    total = 0.0
    for step in (structure or {}).get("steps", []):
        if step.get("t") == "bloc" and step.get("parts"):  # efforts chained: each at its own level
            total += step["reps"] * sum(p["s"] for p in step["parts"] if p.get("level", 0) >= 3) / 60
        elif step.get("t") == "bloc" and step.get("level", 0) >= 3:
            total += step["reps"] * step["effort"]
        elif step.get("t") == "continu" and step.get("level", 0) >= 3:  # a footing a person made « soutenu »
            total += step.get("min") or 0
    return total


def is_fixed(structure: dict | None) -> bool:
    """The athlete's fixed session (its content is the athlete's), from a session's structure."""
    return (structure or {}).get("key") == FIXED_KEY


def is_weekly(structure: dict | None) -> bool:
    """A session of every week, on the athlete's weekday: its content theirs (`is_fixed`) or written by the plan."""
    return is_fixed(structure) or bool((structure or {}).get("weekly"))


def once(structure: dict | None) -> dict:
    """The content of a weekly session taken to another session's row (a low morning, a postponement): that row does
    not come back every week."""
    return {k: v for k, v in (structure or {}).items() if k != "weekly"}


def is_event(structure: dict | None) -> bool:
    """An event the athlete comes to, counted as the day's session (coaching_around)."""
    return (structure or {}).get("key") == EVENT_KEY


def is_club(structure: dict | None) -> bool:
    """A club's session the athlete said (services/club): held as an event is, its content the club's."""
    return is_event(structure) and bool((structure or {}).get("club"))


def race_name(structure: dict | None) -> str:
    """The name of a race on the way (an accepted event, or « Mes courses »), "" for any other session."""
    s = structure or {}
    return str(s.get("name") or "") if is_event(s) and s.get("race") else ""


def eased(structure: dict | None) -> dict | None:
    """What a race on the way lightened (coaching_around.lighten): {"side": "avant" | "apres", "name"}, else None."""
    return (structure or {}).get("leger") or None


def is_held(structure: dict | None) -> bool:
    """A session whose day and content are not the plan's: the fixed session, or an event."""
    return is_fixed(structure) or is_event(structure)


def is_declared(structure: dict | None) -> bool:
    """A run the athlete declared « une séance intense » (a club's, intervals, hills): the day's hard session."""
    return (structure or {}).get("key") == DECLARED_KEY


def declared_structure(minutes: int) -> dict:
    """A run declared « une séance intense », as its session keeps it: the fixed session's shape (no repetition: its
    content was the athlete's) and the hard minutes it counts for, a quarter of it (FIXED_HARD_SHARE, as the fixed
    session: the same estimate for the same kind of evening)."""
    return {"key": DECLARED_KEY, "name": DECLARED_NAME, "text": "", "hard": fixed_hard(minutes),
            "steps": [{"t": "club", "min": int(minutes), "level": 4}]}


def fixed_hard(minutes: int, half: bool = False) -> int:
    """The hard minutes the fixed session counts for (FIXED_HARD_SHARE of it, halved on a week of FIXED_HALF)."""
    return int(round(FIXED_HARD_SHARE * minutes * (FIXED_HALF if half else 1)))


def fixed_structure(fixed: Fixed, note: str | None = None) -> dict:
    """The fixed session as the plan writes it: its name, one line (no repetition: its content is the athlete's), the
    line of a week that asks for half of it, and the hard minutes it counts for."""
    return {"key": FIXED_KEY, "name": fixed.name, "text": FIXED_TEXT + (f" {note}" if note else ""),
            "note": note, "hard": fixed_hard(fixed.minutes, note is not None),
            "steps": [{"t": "club", "min": int(fixed.minutes), "level": 4}]}


WARM_LEAST, COOL_LEAST = 10, 5  # (H) what the warm-up and the cool-down of a short weekly session come down to
EXTRA_STEP = 10  # choix pratique: minutes past the session's own: up to them in the cool-down, more is a footing said as one


def fitted(key: str, reps: int, minutes: int) -> tuple[str, dict]:
    """(kind, structure) of a quality session made to last `minutes`: what its efforts leave past the warm-up and the
    cool-down is an easy footing (most of the time easy, a little hard: Seiler 2010); a short one shortens both."""
    kind, _total, structure = quality_session(key, reps)
    warm, bloc, cool = structure["steps"]
    extra = minutes - WARM_UP - COOL_DOWN - (bloc["reps"] * bloc["effort"] + (bloc["reps"] - 1) * bloc["recup"])
    warm["min"], cool["min"] = WARM_UP, COOL_DOWN
    if extra > EXTRA_STEP:
        structure["steps"] = [warm, bloc, {"t": "continu", "min": extra, "level": 2}, cool]
    elif extra >= 0:
        cool["min"] += extra
    else:
        cool["min"] = max(COOL_LEAST, COOL_DOWN + extra)
        warm["min"] += COOL_DOWN + extra - cool["min"]
    return kind, structure


def weekly_session(minutes: int, keys: tuple[str, ...], budget: float, weeks_in_phase: int,
                   least: bool) -> tuple[str, dict]:
    """(kind, structure) of a weekly session the plan writes: the phase's session (`keys`, the week's first), with the
    repetitions the plan would give its own (`_reps`), at the athlete's duration — and, but in a week of the fewest
    (`least`), at least those that make a quarter of it hard (FIXED_HARD_SHARE, what the plan counts such an evening
    for): 1 h 35 is not 6 × 1 min. Never past the format's most nor `budget`. When its fewest repetitions fit
    neither that duration nor `budget`, the next one; when none does, the shortest efforts, as many as fit: the
    athlete asked for this session, it stays."""
    room = minutes - WARM_LEAST - COOL_LEAST

    def most(key: str) -> int:
        _kind, effort, recov, *_ = TEMPLATES[key]
        return int((room + recov) // (effort + recov))

    chosen = None
    for key in keys:
        _kind, effort, _recov, _level, _lo, hi, _s, _r = TEMPLATES[key]
        reps = _reps(key, budget, weeks_in_phase, least) or 0
        if reps and not least:
            reps = max(reps, min(hi, int(min(budget, FIXED_HARD_SHARE * minutes) // effort)))
        reps = min(reps, most(key))
        if reps >= TEMPLATES[key][4]:
            chosen = (key, reps)
            break
    if chosen is None:
        key = min(keys, key=lambda k: TEMPLATES[k][1])
        chosen = (key, max(1, min(TEMPLATES[key][4], most(key), int(budget // TEMPLATES[key][1]))))
    kind, structure = fitted(*chosen, minutes)
    return kind, {**structure, "weekly": True}


# ── a session built block by block (« Construire la séance », docs/coaching.md › « Le constructeur de séance ») ──
# The athlete or the person following them writes its content: a warm-up, up to CUSTOM_BLOCS blocks of repetitions
# (each its effort, its recovery and its level), a pause between blocks, a cool-down. The levels are the plan's own
# (LEVELS: the talk test, the heart-rate zones, the paces from the critical speed), so every target is read as for
# the plan's sessions; the plan never rewrites it (pinned), and its hard minutes count as the plan's (hard_minutes).
CUSTOM_KEY = "perso"
CUSTOM_NAME = "Séance construite"  # choix pratique: its name when none is typed
CUSTOM_NAME_MAX = 40  # choix pratique, as FIXED_NAME_MAX
CUSTOM_BLOCS = 4  # choix pratique: blocks offered at most
CUSTOM_LEVELS = (2, 3, 4)  # facile, soutenu (seuil), vite (VMA): the levels the plan's own blocks use
CUSTOM_REPS = (1, 40)  # choix pratique: 40 × 15 s is the longest series offered
# choix pratique: the durations offered, in seconds (an effort from 15 s — a 15/15 — to 1 h; a recovery from none)
CUSTOM_EFFORTS = (15, 20, 30, 45, 60, 90, 120, 150, 180, 240, 300, 360, 420, 480, 600, 720, 900, 1200, 1500, 1800,
                  2400, 2700, 3600)
CUSTOM_RECUPS = (0, 15, 20, 30, 45, 60, 75, 90, 120, 150, 180, 240, 300, 360, 480, 600)
CUSTOM_ENDS = (0, 5, 10, 15, 20, 25, 30, 40, 45, 60)  # minutes: a warm-up or a cool-down
CUSTOM_WARM, CUSTOM_COOL, CUSTOM_PAUSE = WARM_UP, COOL_DOWN, 180  # what the form starts from (the pause: 3 min)


# An effort may also be a distance, with a pace or a time to run it in, and a repetition may chain several efforts
# (owner, 26.12.2026, his club's sessions: « 8 × (150 m en 24 s + 600 m en 2:00) », « 2 × 6 × (1'30 + 1') », pyramids).
CUSTOM_PARTS = 24  # choix pratique: efforts written in one session at most (two pyramids of nine, and room)
CUSTOM_EFFORT_S = (5, 3600)  # choix pratique: one effort, in seconds
CUSTOM_RECUP_S = (0, 1800)  # choix pratique: a recovery, in seconds
CUSTOM_METRES = (50, 30000)  # choix pratique: one effort, in metres
CUSTOM_PACE_RANGE = (120, 720)  # s/km: an effort's typed pace, from 2:00 (a 150 m in 24 s is 2:40) to 12:00
CUSTOM_DISTANCES = (100, 150, 200, 300, 400, 500, 600, 800, 1000, 1200, 1500, 2000, 3000, 5000)  # the form's
# choix pratique: s/km that size a distance whose pace nobody typed, when the athlete's own paces are not known
# (only the session's length depends on it; the target shown stays the athlete's band, or none)
CUSTOM_PACE = {1: 420, 2: 360, 3: 285, 4: 250}


@dataclass(frozen=True)
class Part:
    """One effort of a repetition: `seconds` at `level` (a distance's: at its pace), then `recup` seconds of
    recovery; `metres` when it is a distance, `pace` (s/km) when one was typed."""
    seconds: int
    level: int
    recup: int = 0
    metres: int = 0
    pace: int = 0


@dataclass(frozen=True)
class Bloc:
    """One block of a built session: `reps` efforts of `effort` seconds at `level`, `recup` seconds between them;
    or `reps` times its `parts`, efforts chained (the last one's recovery is the one between two repetitions)."""
    reps: int
    effort: int = 0
    recup: int = 0
    level: int = 3
    parts: tuple[Part, ...] = ()

    def chain(self) -> tuple[Part, ...]:
        return self.parts or (Part(self.effort, self.level, self.recup),)


def is_custom(structure: dict | None) -> bool:
    """A session built block by block (« Construire la séance »)."""
    return (structure or {}).get("key") == CUSTOM_KEY


def secs(seconds: float) -> str:
    """A short duration said: 30 → « 30 s », 90 → « 1 min 30 », 480 → « 8 min »."""
    s = int(round(seconds))
    if s < 60:
        return f"{s} s"
    return f"{s // 60} min" + (f" {s % 60:02d}" if s % 60 else "")


def clock(seconds: float) -> str:
    """A time to run a distance in, or a pace, to the second: 24 → « 24 s », 191 → « 3:11 »."""
    s = int(round(seconds))
    return f"{s} s" if s < 60 else f"{s // 60}:{s % 60:02d}"


def pace_said(seconds: float) -> str:
    """A typed pace, to the second: 197 → « 3:17 »."""
    s = int(round(seconds))
    return f"{s // 60}:{s % 60:02d}"


def parts_of(step: dict) -> list[dict]:
    """The efforts of one repetition of a block, in order: [{"s", "level", "recup", "m"?, "pace"?}] in seconds (the
    last one's recovery: between two repetitions). A plain block: its one effort."""
    if step.get("parts"):
        return [dict(p) for p in step["parts"]]
    return [{"s": float(step.get("effort") or 0) * 60, "level": int(step.get("level") or 3),
             "recup": float(step.get("recup") or 0) * 60}]


def run_of(step: dict) -> list[tuple[float, int, bool]]:
    """A block as it is run: [(minutes, level, is a recovery)], every repetition, no recovery after the last effort."""
    parts, reps = parts_of(step), int(step.get("reps") or 0)
    out: list[tuple[float, int, bool]] = []
    for i in range(reps):
        for j, p in enumerate(parts):
            out.append((p["s"] / 60, int(p.get("level") or 3), False))
            if p.get("recup") and not (i == reps - 1 and j == len(parts) - 1):
                out.append((p["recup"] / 60, 1, True))
    return [x for x in out if x[0] > 0]


def effort_said(p: dict) -> str:
    """One effort in words: « 600 m en 2:00 », « 1 min 30 à 3:17/km », « 30 s vite »."""
    size = f"{int(p['m'])} m" if p.get("m") else secs(p["s"])
    if p.get("pace") and p.get("m"):
        return f"{size} en {clock(p['s'])}"
    if p.get("pace"):
        return f"{size} à {pace_said(p['pace'])}/km"
    return f"{size} {LEVELS[int(p.get('level') or 3)]}"


def custom_session(name: str | None, warm: int, blocs: list[Bloc], pause: int, cool: int) -> tuple[int, dict]:
    """(minutes, structure) of a built session: its steps in order — the warm-up, each block (its recoveries between
    its efforts, none after the last), the pause between two blocks, the cool-down —, its line in words and its name.
    The minutes are the steps' sum, to the minute above (never rounded to STEP: the athlete wrote it). A block of
    chained efforts, or of a distance or a typed pace, keeps them in `parts`; its `effort` is then one whole
    repetition, so that whatever reads a block by its time alone still sums it right."""
    steps: list[dict] = []
    if warm > 0:
        steps.append({"t": "echauffement", "min": int(warm), "level": 2})
    said = []
    seconds = 60 * (warm + cool) + max(0, len(blocs) - 1) * pause
    for i, b in enumerate(blocs):
        if i and pause > 0:
            steps.append({"t": "recup", "min": pause / 60, "level": 1})
            said.append(f"récup {secs(pause)}")
        chain = b.chain()
        one = sum(p.seconds for p in chain) + sum(p.recup for p in chain[:-1])
        last = chain[-1].recup
        step = {"t": "bloc", "reps": b.reps, "effort": one / 60, "recup": last / 60,
                "level": max(p.level for p in chain)}
        parts = [{"s": p.seconds, "level": p.level, "recup": p.recup, **({"m": p.metres} if p.metres else {}),
                  **({"pace": p.pace} if p.pace else {})} for p in chain]
        if len(chain) > 1 or chain[0].metres or chain[0].pace:
            step["parts"] = parts
        steps.append(step)
        seconds += b.reps * one + (b.reps - 1) * last
        if len(parts) == 1:
            line = f"{b.reps} × {effort_said(parts[0])}" if b.reps > 1 else effort_said(parts[0])
        else:
            inner = " + ".join(effort_said(p) + (f", récup {secs(p['recup'])}" if p["recup"] and p is not parts[-1]
                                                 else "") for p in parts)
            line = f"{b.reps} × ({inner})" if b.reps > 1 else f"({inner})"
        said.append(line + (f", récup {secs(last)}" if b.reps > 1 and last else ""))
    if cool > 0:
        steps.append({"t": "retour", "min": int(cool), "level": 1})
    name = " ".join((name or "").split())[:CUSTOM_NAME_MAX] or CUSTOM_NAME
    return math.ceil(seconds / 60), {"key": CUSTOM_KEY, "name": name, "text": " + ".join(said), "steps": steps}


def custom_form(structure: dict | None) -> dict:
    """What the builder shows: the session's own blocks (a built one, or one of the plan's: its template's), else the
    form's defaults — {"name", "warm", "cool", "pause", "blocs": [{"reps", "effort", "recup", "level"}]} in seconds.
    One row per effort: an effort chained to the one before says `chain` (no repetitions of its own), a distance its
    `metres`, a typed pace its `pace`."""
    steps = (structure or {}).get("steps") or []
    blocs: list[dict] = []
    for s in steps:
        if s.get("t") != "bloc":
            continue
        for i, p in enumerate(parts_of(s)):
            row: dict = {"reps": int(s.get("reps") or 1), "effort": int(round(p["s"])), "recup": int(round(p["recup"])),
                   "level": int(p.get("level") or 3)}
            if i:
                row |= {"reps": 0, "chain": True}
            if p.get("m"):
                row["metres"] = int(p["m"])
            if p.get("pace"):
                row |= {"pace": int(p["pace"]), "pace_said": pace_said(p["pace"])}
            blocs.append(row)
    if not blocs:
        return {"name": "", "warm": CUSTOM_WARM, "cool": CUSTOM_COOL, "pause": CUSTOM_PAUSE,
                "blocs": [{"reps": 5, "effort": 180, "recup": 120, "level": 4}]}
    ends = {s.get("t"): int(round(float(s.get("min") or 0))) for s in steps if s.get("t") in ("echauffement", "retour")}
    # no pause step between two blocks: the pause was « Aucune »; a single block: the form's default
    pause = next((int(round(float(s.get("min") or 0) * 60)) for s in steps if s.get("t") == "recup"),
                 0 if sum(1 for s in steps if s.get("t") == "bloc") > 1 else CUSTOM_PAUSE)
    return {"name": (structure or {}).get("name") or "" if is_custom(structure) else "",
            "warm": ends.get("echauffement", 0), "cool": ends.get("retour", 0), "pause": pause, "blocs": blocs}


def title(kind: str, structure: dict | None) -> str:
    """A session's name: the fixed session's own, an event's (and a run declared « une séance intense »), else its
    kind's."""
    if is_declared(structure):
        return DECLARED_NAME
    if is_event(structure) and (structure or {}).get("race"):
        return KINDS[RACE]
    if is_event(structure) and (structure or {}).get("name"):  # the event's, the club's
        return str((structure or {}).get("name"))
    if is_event(structure) and kind == FOOTING:
        return "Sortie vélo" if is_bike(structure) else "Sortie"
    if is_fixed(structure):
        name = str((structure or {}).get("name") or FIXED_NAME)
        return FIXED_NAME if name in FIXED_NAMES_BEFORE else name
    if is_custom(structure):
        return str((structure or {}).get("name") or CUSTOM_NAME)
    return (KINDS_BIKE if is_bike(structure) else KINDS).get(kind, kind)


def sport_of(structure: dict | None, default: str | None = None) -> str:
    """The sport of a session: the one its structure says, else `default` (its plan's), else running."""
    value = (structure or {}).get("sport")
    if value in SPORTS:
        return value
    return default if default in SPORTS else RUN


def is_bike(structure: dict | None, default: str | None = None) -> bool:
    return sport_of(structure, default) == BIKE


def with_sport(structure: dict | None, sport: str | None) -> dict:
    """The structure saying its sport: BIKE always, RUN only when asked (a run in a cycling plan); a running plan's
    own sessions stay as they always were, without the key."""
    out = dict(structure or {})
    if sport in SPORTS:
        out["sport"] = sport
    return out


def keep_sport(old: dict | None, new: dict | None) -> dict:
    """A structure written again over a session's (a new kind, a lighter session): it keeps the sport the old one
    said."""
    value = (old or {}).get("sport")
    return with_sport(new, value) if value in SPORTS else dict(new or {})


# ── « Plus court », « Plus facile » (docs/coaching.md › « Plus court ou plus facile ») ──
SHORT_CUT = 0.7  # (H) « Plus court »: about 70 % of the session; the intensity stays, it is what keeps the fitness when the volume drops (Hickson 1985, Spiering 2021)
SHORT_STEP = 10  # choix pratique: under 10 min less, nothing is offered
COURT, FACILE, ORIGINE = "court", "facile", "origine"


def shorter(kind: str, minutes: int, structure: dict | None) -> tuple[str, int, dict] | None:
    """« Plus court »: the same session in about SHORT_CUT of its time — fewer repetitions at the same intensity, or
    a shorter steady run —, its climb cut with it. None when nothing shorter still makes the session."""
    before = {k: v for k, v in (structure or {}).items() if k != "ai"}
    steps = before.get("steps") or []
    if before.get("key") in TEMPLATES:
        key = before["key"]
        now = next((int(s.get("reps") or 0) for s in steps if s.get("t") == "bloc"), 0)
        options = [quality_session(key, reps) for reps in range(TEMPLATES[key][4], now)]
        fits = [o for o in options if o[1] <= SHORT_CUT * minutes] or options[:1]
        if not fits:
            return None
        _kind, length, out = fits[-1]
        out = {**{k: v for k, v in before.items() if k not in ("key", "text", "steps")}, **out}
    elif kind in (FOOTING, RECUP, LONG) and len(steps) == 1 and steps[0].get("t") == "continu":
        length = max(MIN_SESSION, round5(SHORT_CUT * minutes))
        out = {**before, "steps": [{**steps[0], "min": length}]}
    else:
        return None
    if minutes - length < SHORT_STEP:
        return None
    if out.get("climb"):
        climb = int(math.floor(out["climb"] * length / minutes / CLIMB_STEP + 0.5)) * CLIMB_STEP
        out = {**out, "climb": climb} if climb >= CLIMB_MIN else {
            k: v for k, v in out.items() if k not in ("climb", "descent")}
    return kind, length, out


def easier(kind: str, minutes: int, structure: dict | None) -> tuple[str, int, dict] | None:
    """« Plus facile »: a hard session becomes a footing of the same length, a footing a recovery jog. None for the
    others: a long run is eased by its length."""
    to = {QUALITY: FOOTING, HILLS: FOOTING, FOOTING: RECUP}.get(kind)
    if to is None:
        return None
    length = min(minutes, BIKE_RECUP_CAP if is_bike(structure) else RECUP_CAP) if to == RECUP else minutes
    return to, length, keep_sport(structure, default_structure(to, length, BIKE if is_bike(structure) else None))


def alternates(kind: str, minutes: int, structure: dict | None) -> dict[str, tuple[str, int, dict]]:
    """What a session still to do may become in one tap; {} for the race, an event, a weekly or a built session."""
    if kind == RACE or is_held(structure) or is_weekly(structure) or is_custom(structure):
        return {}
    found = {COURT: shorter(kind, minutes, structure), FACILE: easier(kind, minutes, structure)}
    return {k: v for k, v in found.items() if v is not None}


# ── « Modifier » › « Simple »: the intensity and the pace a person sets ──
STEADY_HARD_MAX = 60  # minutes: a « soutenu » footing in one go stops there — at the maximal lactate steady state exercise ends after about 55 min (Baron 2008)
PACE_RANGE, PACE_STEP = (150, 720), 5  # choix pratique: a typed pace, from 2:30 to 12:00 /km, to 5 s


def levels_of(kind: str, bike: bool = False) -> tuple[int, ...]:
    """The intensities a session of this kind may have, its own first: an easy kind stays easy (only a footing may be
    run « soutenu »), a « Séance » is run at the threshold or at « vite » (each with its own format: BY_LEVEL), a climb
    at its template's."""
    return {FOOTING: (2, 1, 3), LONG: (2, 1), RECUP: (1, 2), QUALITY: (3, 4),
            HILLS: (3,) if bike else (4,)}.get(kind, (2,))


# a « Séance » by its intensity: 8-min efforts at the threshold (Seiler 2013); « vite », held about 6 min in one go
# (Billat 1994), in efforts of 3 min on foot (Esfarjani 2007) and 4 min on a bike (Stepto 1999)
BY_LEVEL = {3: "seuil", 4: "intervalles"}
BIKE_BY_LEVEL = {3: "v_seuil", 4: "v_pma"}


def default_structure(kind: str, minutes: int, sport: str | None = None, level: int | None = None) -> dict:
    """What a session a person added or retyped is made of: a steady effort for the easy kinds; for a quality kind,
    its first template with as many repetitions as fit the duration (a ride's: the cycling ones). `sport`: said in
    the structure when given (with_sport). `level`: the intensity asked, one of levels_of's (None: the kind's own)."""
    if sport is not None:
        return with_sport(default_structure(kind, minutes, level=level), sport) if sport != BIKE \
            else _bike_default(kind, minutes, level)
    if kind in (QUALITY, HILLS):
        key = BY_LEVEL.get(level or 3, "seuil") if kind == QUALITY else "cotes_courtes"
        _k, effort, recov, _l, lo, hi, _s, _r = TEMPLATES[key]
        room = minutes - WARM_UP - COOL_DOWN
        reps = int(clamp((room + recov) // (effort + recov), 1, hi)) if room >= effort else 0
        if reps >= 1:
            _kind, total, structure = quality_session(key, reps)
            pad = minutes - total  # the cool-down takes what is left (or gives it back)
            if structure["steps"][-1]["min"] + pad >= 5:
                structure["steps"][-1]["min"] += pad
                return structure
        return steady(minutes, 3)
    return steady(minutes, level or (1 if kind == RECUP else 3 if kind == RACE else 2),
                  "course" if kind == RACE else "continu")


def _bike_default(kind: str, minutes: int, level: int | None = None) -> dict:
    """default_structure for a ride: the cycling templates (v_seuil, v_montees), else a steady ride."""
    if kind in (QUALITY, HILLS):
        key = BIKE_BY_LEVEL.get(level or 3, "v_seuil") if kind == QUALITY else "v_montees"
        _k, effort, recov, _l, lo, hi, _s, _r = TEMPLATES[key]
        room = minutes - WARM_UP - COOL_DOWN
        reps = int(clamp((room + recov) // (effort + recov), 1, hi)) if room >= effort else 0
        if reps >= 1:
            _kind, total, structure = quality_session(key, reps)
            pad = minutes - total
            if structure["steps"][-1]["min"] + pad >= 5:
                structure["steps"][-1]["min"] += pad
                return structure
        return with_sport(steady(minutes, 3), BIKE)
    return with_sport(steady(minutes, level or (1 if kind == RECUP else 3 if kind == RACE else 2),
                             "course" if kind == RACE else "continu"), BIKE)


def describe(kind: str, structure: dict | None) -> str:
    """The structure in words: « 3 × 8 min soutenu, récup 2 min » for a quality session, nothing for a steady one."""
    return (structure or {}).get("text") or ""


def main_level(kind: str, structure: dict | None) -> int:
    levels = [s.get("level", 2) for s in (structure or {}).get("steps", []) if s.get("t") in ("bloc", "continu",
                                                                                              "course", "club")]
    return max(levels) if levels else (1 if kind == RECUP else 2)


# ── one week ────────────────────────────────────────────────────────────────

def _quality_keys(phase: str, index: int, trail: bool, sport: str = RUN) -> tuple[str, ...]:
    if sport == BIKE:
        pair = BIKE_BY_PHASE.get(phase, BIKE_BY_PHASE["base"])
        i = index % len(pair)
        return pair[i:] + pair[:i]
    if phase == "specifique":
        pair = BY_PHASE["specifique_trail" if trail else "specifique_route"]
    else:
        pair = BY_PHASE.get(phase, BY_PHASE["base"])
    i = index % len(pair)
    return pair[i:] + pair[:i]


def _reps(key: str, budget: float, weeks_in_phase: int, least: bool) -> int | None:
    """How many repetitions: one more every REP_EVERY weeks of the phase from the fewest, never more hard minutes
    than `budget`; None when even the fewest would not fit (no quality session then)."""
    _kind, effort, _recov, _level, lo, hi, _s, _r = TEMPLATES[key]
    reps = min(hi, lo if least else lo + weeks_in_phase // REP_EVERY, int(budget // effort))
    return reps if reps >= lo else None


def place(days: list[int], long_day: int | None, anchors: set[int], count: int) -> list[int]:
    """The weekdays of `count` quality sessions among `days`: never next to a hard day (`anchors`: the long run's
    weekday, the race's, around the week), the furthest from them first, the earliest on a tie."""
    hard, out = set(anchors), []
    for _ in range(count):
        free = [d for d in days if d != long_day and d not in out and all(circular(d, h) >= 2 for h in hard)]
        if not free:
            break
        best = max(free, key=lambda d: (min((circular(d, h) for h in hard), default=7), -d))
        out.append(best)
        hard.add(best)
    return out


def _wanted(inp: Inputs, info: dict, phase: str, index: int, writable: tuple[int, ...], count: int, volume: int,
            race_week: bool) -> int:
    """How many quality sessions the rules give a week (the fixed session counted among them): one from two sessions
    a week and QUALITY_MIN_WEEK (from 3 days for a plan made before the profiles), two from TWO_QUALITY — never more
    (Seiler & Tønnessen 2009) —, none in an eased week, a « débutant »'s first weeks easy only."""
    rules = rule_set(inp)
    wanted = 0
    if rules == BEFORE:  # a plan made before the profiles: as it was made
        allowed = len(writable) >= QUALITY_FROM_DAYS_BEFORE and count >= QUALITY_FROM_DAYS_BEFORE
    else:  # two sessions are enough, the race counting as one in its week, in a week of QUALITY_MIN_WEEK or more
        race_minutes = int(round(inp.goal.race_minutes or 0)) if race_week else 0
        allowed = (len(writable) >= QUALITY_FROM_DAYS and count + (1 if race_week else 0) >= QUALITY_FROM_DAYS
                   and volume + race_minutes >= QUALITY_MIN_WEEK)
    if allowed and not info.get("easy"):
        wanted = 2 if (rules in (BEFORE, TODAY) and len(writable) >= TWO_QUALITY[0] and inp.base >= TWO_QUALITY[1]
                       and phase in ("base", "specifique", "progression") and not info.get("light")) else 1
    if novice(inp):  # easy only for the plan's first weeks, then one quality session at its fewest repetitions
        wanted = 0 if index < NOVICE_EASY_WEEKS else min(wanted, 1)
    return wanted


def week_quality(monday: date, inp: Inputs, info: dict, phase: str, index: int) -> int:
    """The number of quality sessions the rules give the week of `monday` — what week_sessions writes, the fixed
    session counted among them (`_wanted`, on the same frame: its days, its sessions, its volume). What a run
    declared « une séance intense » is held to (docs/coaching.md › « Les séances et les activités »)."""
    rd = inp.goal.race_day
    race_in_week = rd if rd is not None and monday_of(rd) == monday else None
    if phase == "apres":
        return 0
    volume = int(info["target"])
    fixed = inp.fixed if race_in_week is None else ()
    held = {f.day for f in fixed}
    writable = days_used(inp)
    days = [d for d in writable if (race_in_week is None or d < race_in_week.weekday()) and d not in held]
    n = min(len(days), max(0, volume - sum(f.minutes for f in fixed)) // MIN_SESSION)
    count = n + len(fixed)
    if count <= 0:
        return 0
    return _wanted(inp, info, phase, index, writable, count, volume, race_in_week is not None)


def share_out(total: int, caps: dict[int, int | None]) -> dict[int, int]:
    """`total` minutes shared evenly, by STEP, between the days of `caps` (in their order: the first take the odd
    steps), none past its cap (None: no cap): what one cannot take goes to the others; what none can is left out."""
    out: dict[int, int] = {}
    left = total // STEP
    rest = {d: None if c is None else max(c, MIN_SESSION) // STEP for d, c in caps.items()}
    while rest:
        each, extra = divmod(left, len(rest))
        want = {d: each + (1 if i < extra else 0) for i, d in enumerate(rest)}
        full = {d: c for d, c in rest.items() if c is not None and want[d] > c}
        for d, c in (full or want).items():
            out[d] = c * STEP
            left -= c
            del rest[d]
    return out


def week_sessions(monday: date, inp: Inputs, info: dict, phase: str, index: int, weeks_in_phase: int = 0,
                  limit: int | None = None) -> list:
    """The sessions of one week for its target volume (see the module's rules). `limit`: the longest any of them may
    be (`session_limit`); a week that cannot hold its volume in sessions that short asks for less — the session's
    length is what the study ties to injuries, not the week's total.

    The weekly sessions (`inp.fixed`, docs/coaching.md › « Les séances de chaque semaine »), every week but the
    race's: their content the plan's (`weekly_session`; an easy footing in an eased week) or the athlete's; each on its weekday, at its duration (never held to `limit`: it is the athlete's), a hard day. The first
    takes the place of the plan's first quality session; a second one, when the rules allow two, is the athlete's
    second, else stays the plan's — never beside a hard day, the phase's session that is not short intervals first
    (BESIDE_FIXED), on what is left of the hard budget once their estimate is counted (`fixed_hard`). A week the rules
    give fewer keeps them, each one past the rules' number with its line."""
    goal, rd = inp.goal, inp.goal.race_day
    race_in_week = rd if rd is not None and monday_of(rd) == monday else None  # the race day, in its own week
    race_week = race_in_week is not None
    out: list[Planned] = []
    if race_in_week is not None:
        minutes = int(round(goal.race_minutes or 60))
        out.append(Planned(race_in_week, RACE, minutes, {**steady(minutes, 3, "course"), "text": goal.name or ""}))
    if phase == "apres":
        return out
    volume = int(info["target"])
    fixed = inp.fixed if race_in_week is None else ()  # the race week: the plan's reminder stands, not the club's
    held = {f.day for f in fixed}
    fixed_minutes = sum(f.minutes for f in fixed)
    writable = days_used(inp)  # a « débutant »: NOVICE_MAX_DAYS of the days at most
    days = [d for d in writable if (race_in_week is None or d < race_in_week.weekday()) and d not in held]
    own = max(0, volume - fixed_minutes)  # what the plan's own sessions share
    n = min(len(days), own // MIN_SESSION)
    count = n + len(fixed)  # the week's sessions, the athlete's weekly ones with them
    if count <= 0:
        return out

    def fits(minutes: float) -> bool:
        return limit is None or minutes <= limit

    # the hard days this week's sessions must keep away from: the long run's weekday (last week's too) and the
    # race's (a race on the Monday after counts for this week's Sunday)
    near_race = rd if rd is not None and monday <= rd <= monday + timedelta(days=7) else None
    anchors = ({inp.long_day} | ({near_race.weekday()} if near_race is not None else set())
               | held)
    long_date = monday + timedelta(days=inp.long_day)
    has_long = (count >= 2 and inp.long_day in days and not race_week
                and not (rd is not None and 0 < (rd - long_date).days <= NO_LONG_BEFORE_RACE))
    rules, beginner = rule_set(inp), novice(inp)
    wanted = _wanted(inp, info, phase, index, writable, count, volume, race_week)
    keys = _quality_keys(phase, index, goal.trail, inp.sport)
    cap = long_cap_of(inp) if limit is None else min(long_cap_of(inp), limit)
    weekday = weekday_of(inp)

    def day_cap(wd: int) -> int | None:  # « En semaine, par jour »
        return weekday if wd < 5 else None

    least = bool(info.get("light")) or phase == "affutage" or rules == HOLD or beginner
    weeks_in_phase += REP_EVERY * DOSE_REPS * doses_at(inp, monday)  # a dose: one more repetition (`_reps`)
    note, notes, given = None, [], wanted
    if fixed:
        # the first weekly session is the week's first quality session; a week the plan would write its fewest repetitions
        # in, or none (light, eased, taper, a « débutant »), asks for half of it — « Garder la forme » keeps it whole
        # (the intensity is what holds the form: Hickson 1985)
        if phase == "affutage":
            note = FIXED_NOTE["affutage"]
        elif beginner:
            note = FIXED_NOTE["debutant"]
        elif wanted == 0 or info.get("light"):
            note = FIXED_NOTE["light"]
        # past the number the rules give (two clubs where they give one), the later one asks for half of it too
        notes = [note or (FIXED_NOTE["deuxieme"] if i >= max(wanted, 1) else None) for i in range(len(fixed))]
        wanted = max(0, wanted - len(fixed))
        if not all(f.written for f in fixed):
            keys = tuple(sorted(keys, key=lambda k: BESIDE_FIXED.get(k, 1)))
    weekly: list[Planned] = []
    for i, (f, said) in enumerate(zip(fixed, notes, strict=True)):
        there = monday + timedelta(days=f.day)
        if not f.written:
            weekly.append(Planned(there, QUALITY, f.minutes, fixed_structure(f, said)))
        elif info.get("easy"):  # « footings faciles seulement »: the plan's own sessions become footings too
            weekly.append(Planned(there, FOOTING, f.minutes, {**steady(f.minutes, 2), "weekly": True}))
        else:  # its share of the week's hard minutes, beside the week's other quality sessions
            hold = volume if limit is None else min(volume, n * limit + fixed_minutes)
            kind, structure = weekly_session(f.minutes, keys,
                                             HARD_SHARE * hold / max(len(fixed) + wanted, 1), weeks_in_phase,
                                             least or i >= max(given, 1))
            weekly.append(Planned(there, kind, f.minutes, structure))
            # the week's next quality session, the plan's own or another weekly one: the phase's other one
            keys = tuple(sorted(keys, key=lambda k: k == structure["key"]))
    fixed_est = sum(hard_minutes(s.structure) for s in weekly)
    chosen: tuple[list, int, int, int] | None = None
    for q in range(wanted, -1, -1):
        spots = place(days, inp.long_day if has_long else None, anchors, q)
        slots = n - len(spots)
        # the week the hard share is counted on: its target, or what its sessions can hold once each is held to
        # `limit` (the quality sessions keep their place; the easy ones give the minutes up) — the weekly sessions at
        # their own duration
        basis = volume if limit is None else min(volume, n * limit + fixed_minutes)
        while True:
            quals = []
            for i, wd in enumerate(spots):
                key = keys[i % len(keys)]
                reps = _reps(key, (HARD_SHARE * basis - fixed_est) / max(len(spots), 1), weeks_in_phase, least)
                room = day_cap(wd)
                while reps is not None and room and quality_session(key, reps)[1] > room:
                    reps = reps - 1 if reps > TEMPLATES[key][4] else None
                if reps is not None and fits(quality_session(key, reps)[1]):
                    quals.append((wd, *quality_session(key, reps)))
            used = sum(x[2] for x in quals)
            easy = own - used  # what is left for the long run and the footings, on `slots` days
            if limit is not None:
                easy = min(easy, slots * limit)
            if has_long and slots == 1 and rules != BEFORE:
                easy = min(easy, cap)  # the long run alone beside the quality sessions: the week holds its cap at most
            if (len(quals) < q or not quals or sum(hard_minutes(x[3]) for x in quals) + fixed_est
                    <= HARD_SHARE * (used + easy + fixed_minutes) + 1e-9):
                break
            basis = used + easy + fixed_minutes  # a shorter week than its target: fewer repetitions
        if len(quals) < q:
            continue
        if slots == 0 and quals and race_week and rules != BEFORE and easy > 0:
            # the race week at two sessions: the reminder session is the one before the race, at its own length —
            # the week asks for less than its target (a taper's volume comes down: Bosquet 2007)
            easy = 0
        if easy < 0 or (slots == 0 and easy != 0):
            continue
        found: tuple[int, int, int] | None = None  # (the long run's minutes, the footings, their minutes)
        if not has_long:
            for k in range(slots, 0, -1):
                if easy >= MIN_SESSION * k and fits(ceil5(easy / k)):
                    found = (0, k, easy)
                    break
            if found is None and easy == 0:
                found = (0, 0, 0)
        else:
            # as many footings as fit; the long run about 35 % of the week and never shorter than a footing
            for k in range(slots - 1, -1, -1):
                long_minutes = int(min(cap, max(round5(LONG_SHARE * volume), ceil5(easy / (k + 1)))))
                rest = easy - long_minutes
                if (k > 0 and limit is not None and long_minutes == cap and not fits(ceil5(rest / k))
                        and (spots or fixed) and rules != BEFORE):
                    # the long run at its cap beside a quality session, the footings past `limit`: they are held to
                    # it and to the long run (never longer than it) — the week asks for less, as the branch below
                    # does at one free day, rather than losing its footings (until now a three-day trail
                    # plan aimed at 11 h 25 fell to it and planned 5 h 05, less than its own lighter weeks)
                    rest = k * floor5(min(limit, long_minutes))
                if k == 0 and rest >= 0 and long_minutes + rest <= cap:
                    found = (long_minutes + rest, 0, 0)
                elif k == 0 and rest > 0 and (spots or fixed) and rules != BEFORE and long_minutes >= MIN_SESSION:
                    found = (long_minutes, 0, 0)  # a quality session and a long run at its cap: the week asks for less
                elif k > 0 and rest >= MIN_SESSION * k and long_minutes >= MIN_SESSION and fits(ceil5(rest / k)):
                    found = (long_minutes, k, rest)
                if found:
                    break
        if found is None:
            continue
        chosen = (quals, found[0], found[1], found[2])
        break
    if chosen is None:  # only when the long run's cap leaves no room: the same week without a long run
        chosen, has_long = ([], 0, n, own if limit is None else min(own, n * limit)), False
    quals, long_minutes, k, rest = chosen
    out += weekly
    hard = set(anchors) | {wd for wd, *_ in quals}
    for wd, kind, minutes, structure in quals:
        out.append(Planned(monday + timedelta(days=wd), kind, minutes, structure))
    taken = {wd for wd, *_ in quals} | ({inp.long_day} if has_long else set())
    free = sorted((d for d in days if d not in taken),
                  key=lambda d: (-min((circular(d, h) for h in hard), default=7), d))[:k]
    # the day after a hard one is a recovery jog (level 1), and takes the shorter share
    recov = {d for d in free if (d - 1) % 7 in hard}
    if not within_days(inp):
        shares = share_out(rest, {d: None for d in sorted(free, key=lambda d: (d in recov, d))})
    else:
        shares, long_minutes, recov = _within_days(inp, rest, long_minutes, free, recov, hard, cap if has_long else 0,
                                                   limit, day_cap, eased=least or bool(info.get("easy")))
    if has_long:
        out.append(Planned(monday + timedelta(days=inp.long_day), LONG if is_long(long_minutes, shares.values()) else FOOTING,
                           long_minutes, steady(long_minutes, 2)))
    for wd, minutes in shares.items():
        kind = RECUP if wd in recov else FOOTING
        out.append(Planned(monday + timedelta(days=wd), kind, minutes, steady(minutes, 1 if kind == RECUP else 2)))
    share = climb_share(monday, inp)
    if inp.sport == BIKE:  # a cycling plan: every session says so (its name, its targets, its matching)
        for s in out:
            s.structure = with_sport(s.structure, BIKE)
    return sorted((with_climb(s, goal, share) for s in out), key=lambda s: s.day)


def _usual(inp: Inputs, targets: dict[date, dict], counts: dict[date, int]) -> dict[int, int]:
    """{weekday: its longest easy or long run of the 4 weeks before the taper}, as the rules write those weeks (not
    read from the sessions kept: the same answer whatever the day it is asked). Empty without a race or such a week."""
    out: dict[int, int] = {}
    if inp.goal.race_day is None:
        return out
    first = taper_start(inp.goal.race_day)
    for m in (first - timedelta(weeks=i) for i in range(1, 5)):
        if m < inp.start_monday or m not in targets:
            continue
        for s in week_sessions(m, inp, targets[m], phase_of(m, inp), (m - inp.start_monday).days // 7, counts.get(m, 0)):
            if s.kind in EASY:
                out[s.day.weekday()] = max(out.get(s.day.weekday(), 0), s.minutes)
    return out


def ease_taper(sessions: list[Planned], inp: Inputs, usual: dict[int, int], share: float) -> list[Planned]:
    """A taper week's easy runs and long run, each held to what its day may take. The volume comes down by shorter
    sessions, their number and the intensity kept (Bosquet 2007), so:
    - in the last TAPER_LAST days, an easy run is short, whatever the week still had to hold;
    - for a plan written `within_days` (a peak or a weekday limit the athlete chose), no run is longer than its
      weekday's longest of the 4 weeks before (`usual`; the shortest of them on a day that had none), times the most race_prep's band keeps of the volume
      (TAPER_SHARE_EARLY from J-14, TAPER_SHARE_LATE from J-7).
    The minutes taken off are not asked for elsewhere. The weekly sessions and the reminder keep their length."""
    rd = inp.goal.race_day
    if rd is None or inp.intent is None:  # a plan made before the profiles keeps the rules it was made with
        return sessions
    out = []
    for s in sessions:
        left = (rd - s.day).days
        if s.kind not in EASY or left <= 0 or is_held(s.structure) or is_weekly(s.structure):
            out.append(s)
            continue
        most = s.minutes
        if within_days(inp) and usual:
            kept = 1.0 if left > rp.TAPER_DAYS else rp.TAPER_SHARE_EARLY[1] if left > 7 else rp.TAPER_SHARE_LATE[1]
            most = min(most, max(MIN_SESSION, floor5(kept * usual.get(s.day.weekday(), min(usual.values())))))
        if left <= TAPER_LAST[0]:
            most = min(most, TAPER_LAST[1])
        if most < s.minutes:
            structure = steady(most, 1 if s.kind == RECUP else 2)
            s = with_climb(Planned(s.day, s.kind, most, with_sport(structure, BIKE) if inp.sport == BIKE else structure),
                           inp.goal, share)
        out.append(s)
    return out


def is_long(minutes: int, others) -> bool:
    """Whether the long day's run is one in name: a week of 1 h on two days came out as « Footing 30 min » and
    « Sortie longue 30 min » (the owner, on the 23rd of December). Its minutes stay: only what it is called changes."""
    return minutes >= LONG_NAMED[1] or (minutes >= LONG_NAMED[0] and minutes > max(others, default=0))


def _within_days(inp: Inputs, rest: int, long_minutes: int, free: list[int], recov: set[int], hard: set[int],
                 long_cap: int, limit: int | None, day_cap, eased: bool) -> tuple[dict[int, int], int, set[int]]:
    """The easy minutes (`rest`) on the `free` days, each within what its day takes: a recovery jog RECUP_CAP, an easy
    run SECOND_DAY of the long run, a weekday « En semaine, par jour ». What they cannot hold goes, in this order, to
    the weekend day after the long run (an easy run instead of a jog), to the long run up to its cap (`long_cap`, 0:
    no long run), to the other days after a hard one; what is still left is not asked for: no easy run is made
    longer to reach a volume (4 h 10 on three weekdays, the owner's week on the 23rd of December). An eased week keeps its jogs and its long run.
    (the shares, the long run, the recovery days)"""
    jog = BIKE_RECUP_CAP if inp.sport == BIKE else RECUP_CAP
    part = BIKE_SECOND_DAY if inp.sport == BIKE else SECOND_DAY
    total = rest + long_minutes

    def shares() -> dict[int, int]:
        caps: dict[int, int | None] = {}
        for d in sorted(free, key=lambda d: (d in recov, d)):
            most = [m for m in (limit, long_minutes or None, day_cap(d), jog if d in recov else None,
                                floor5(part * (long_minutes or long_cap_of(inp)))) if m is not None]
            caps[d] = min(most)
        return share_out(total - long_minutes, caps)

    got = shares()

    def short() -> bool:
        return sum(got.values()) + long_minutes < total

    second = next((d for d in recov if d in (5, 6) and (d - 1) % 7 == inp.long_day), None)
    if long_cap and second is not None and not eased and short():
        recov = recov - {second}
        got = shares()
    while not eased and long_minutes + STEP <= long_cap and short():
        long_minutes += STEP
        got = shares()
    if not eased:
        for d in sorted(recov, reverse=True):
            if short() and (day_cap(d) or jog + 1) > jog:
                recov = recov - {d}
                got = shares()
    return got, long_minutes, recov


# ── the plan ────────────────────────────────────────────────────────────────

def build(inp: Inputs, today: date) -> list[Week]:
    """The weeks from this one to the horizon, with their sessions (every day of each week: the caller keeps the
    days it may write).

    The single-session rule runs along the weeks: each week's sessions are held to `session_limit` of the longest
    run of the 30 days before it — the athlete's real runs for the days behind (`inp.recent`), the plan's own
    sessions for the days ahead (they are what the athlete is about to run). Without any real run to read, the
    plan's sessions stand for the days behind too, from week 0: the same plan whatever the day it is asked."""
    mondays = horizon(inp, today)
    if not mondays:
        return []
    targets = week_targets(inp, mondays[-1])
    out, run, last = [], 0, None
    m = inp.start_monday
    counts: dict[date, int] = {}
    while m <= mondays[-1]:  # weeks spent in the phase so far, from week 0: the repetitions' progression
        ph = phase_of(m, inp)
        run = run + 1 if ph == last else 0
        counts[m], last = run, ph
        m += timedelta(weeks=1)
    usual = _usual(inp, targets, counts)
    real = [(d, minutes) for d, minutes in inp.recent if d <= today]
    ahead: list[tuple[date, int]] = []  # the plan's sessions that stand for runs: those to come, or all without `real`
    m = mondays[0] if real else min(inp.start_monday, mondays[0])
    while m <= mondays[-1]:
        info, phase = targets[m], phase_of(m, inp)
        index = (m - inp.start_monday).days // 7
        start = max(m, today) if real else m  # the week's first day still to run
        first = start - timedelta(days=SPIKE_DAYS)
        limit = session_limit(max([minutes for d, minutes in real if first <= d <= start]
                                  + [minutes for d, minutes in ahead if first <= d < start], default=None),
                              taper=phase == "affutage")
        sessions = week_sessions(m, inp, info, phase, index, counts.get(m, 0), limit)
        if phase == "affutage":
            sessions = ease_taper(sessions, inp, usual, climb_share(m, inp))
        if inp.occasions and phase != "apres":
            from app.services import coaching_around  # it reads this module

            sessions = coaching_around.arrange(m, sessions, inp, limit)
        target = info["target"]
        if any(eased(s.structure) for s in sessions):  # the light days around a race: the week asks for no more
            target = min(target, sum(s.minutes for s in sessions if s.kind != RACE))
        if inp.pauses:  # a paused day holds nothing, and what it held goes nowhere else
            kept = [s for s in sessions if s.kind == RACE or is_event(s.structure) or not paused(inp, s.day)]
            if len(kept) < len(sessions):
                target = min(target, sum(s.minutes for s in kept if s.kind != RACE))
            sessions = kept
        ahead += [(s.day, s.minutes) for s in sessions if s.kind != RACE and (not real or s.day >= today)
                  and sport_of(s.structure, inp.sport) == inp.sport]
        if m >= mondays[0]:
            out.append(Week(m, index, phase, target, sessions, light=info["light"], reason=info["reason"],
                            limit=limit))
        m += timedelta(weeks=1)
    return out


# ── the ressenti's adaptation ───────────────────────────────────────────────

@dataclass(frozen=True)
class Fact:
    """What the adaptation reads of a stored session."""
    day: date
    kind: str
    status: str  # planned | done | missed
    ressenti: int | None = None


def signals(facts: list[Fact]) -> list[Fact]:
    """The easy sessions done that felt « Dur » or « Très dur »."""
    return sorted((f for f in facts if f.kind in EASY and f.status == "done" and (f.ressenti or 0) >= SIGNAL_FROM),
                  key=lambda f: f.day)


def lighter_reason(facts: list[Fact], week: date) -> str | None:
    """Why the week after `week` is lighter, or None: a « Très dur » on an easy session of `week`, two signals
    within 7 days the later of them in `week`, or two sessions or more missed in `week` (not all of them: a whole
    week missed is `adaptation`'s other rule)."""
    end = week + timedelta(days=6)
    sig = signals(facts)
    mine = [f for f in sig if week <= f.day <= end]
    if any(f.ressenti == 5 for f in mine):
        return "ressenti"
    for f in mine:
        if any(o is not f and timedelta(0) <= f.day - o.day < timedelta(days=SIGNAL_DAYS) for o in sig):
            return "ressenti"
    missed = [f for f in facts if week <= f.day <= end and f.status == "missed" and f.kind != RACE]
    if len(missed) >= MISSED_FROM:
        return "manquees"
    return None


def week_missed(facts: list[Fact], week: date, done_minutes: float) -> bool:
    """A whole week missed: it had sessions, none was done, and no run was recorded in it."""
    mine = [f for f in facts if week <= f.day <= week + timedelta(days=6) and f.kind != RACE]
    return bool(mine) and all(f.status == "missed" for f in mine) and done_minutes <= 0


def under_done(week: date, done: dict[date, float], planned: dict[date, float], target: float | None,
               capped_before: bool = False) -> int | None:
    """The most the week of Monday `week` may hold when the week before was run well under what it planned
    (SHORT_SHARE), or was itself built on what was run before it (`capped_before`, the climb back goes on): what was
    run that week, +GROWTH. None when the plan's own volume for the week (`target`) is no more than that, or when
    nothing was planned or run the week before (a whole week missed is `week_missed`'s)."""
    before = week - timedelta(weeks=1)
    did, meant = float(done.get(before, 0) or 0), float(planned.get(before, 0) or 0)
    if meant <= 0 or did <= 0 or (did >= SHORT_SHARE * meant and not capped_before):
        return None
    cap = max(WEEK_FLOOR, round5(did * (1 + GROWTH)))
    if target is not None and cap >= target:
        return None
    return cap


def adaptation(facts: list[Fact], week: date, done: dict[date, float], fresh_base: int | None,
               closed: bool = True, planned: dict[date, float] | None = None, target: float | None = None,
               capped_before: bool = False) -> dict | None:
    """What the week of Monday `week` gets from the week before it: None (the planned progression goes on), a lighter
    week ({"reason": "ressenti" | "manquees", "factor": 0.8}), the same volume again after a whole week missed
    ({"reason": "semaine_manquee"}), or a restart from the base read again from the real activities after two
    ({"reason": "reprise", "base": …}); a week the week before was run well under its plan gets a cap, what was run
    +GROWTH (`under_done`: {"reason": "realise", "cap": …}, or the cap beside a lighter week's cut). `closed`: the
    week before is over (a week still running can only make the next one lighter: its missed sessions are not all
    known yet). `done`: {Monday: minutes run that week}; `planned`: {Monday: minutes the sessions planned}; `target`:
    the week's own volume before any cap; `capped_before`: the week before was itself held by a cap."""
    before = week - timedelta(weeks=1)
    if closed and week_missed(facts, before, done.get(before, 0)):
        earlier = before - timedelta(weeks=1)
        if week_missed(facts, earlier, done.get(earlier, 0)):
            base = int(clamp(fresh_base or WEEK_FLOOR, WEEK_FLOOR, BASE_RANGE[1]))
            return {"reason": "reprise", "base": base}
        return {"reason": "semaine_manquee"}
    reason = lighter_reason(facts, before)
    out = {"reason": reason, "factor": ADAPT_FACTOR} if reason else None
    cap = under_done(week, done, planned, target, capped_before) if closed and planned is not None else None
    if cap is not None:  # what was run the week before, +GROWTH: with a lighter week's cut, the smaller of the two
        out = {**(out or {"reason": REALISE}), "cap": cap}
    return out


# ── the form: a low morning (docs/coaching.md › « La forme ») ───────────────

@dataclass(frozen=True)
class Slot:
    """What the form's move reads of a stored session: its day, its kind, and whether the plan may rewrite it (a
    generated session still planned that nobody edited)."""
    day: date
    kind: str
    free: bool = True


def form_footing(minutes: int, taper: bool = False) -> int:
    """The footing a hard session becomes on a low morning: FORM_FOOTING_SHARE of its duration, between MIN_SESSION
    and FORM_FOOTING_CAP; in a taper week the same duration (its volume is never cut: only the intensity goes)."""
    if taper:
        return int(minutes)
    return int(clamp(round5(FORM_FOOTING_SHARE * minutes), MIN_SESSION, FORM_FOOTING_CAP))


def move_day(today: date, days: tuple[int, ...], slots: list[Slot], kind: str,
             race_day: date | None = None, first: date | None = None) -> date | None:
    """Where the hard session of a low morning goes: the next available day of the same week (to Sunday) that holds
    nothing, or one easy session the plan may rewrite (it takes its place), and keeps « never two hard days in a
    row » — today no longer counts, it is a footing now; next Monday's session does. A long run never from J-3.
    None: no such day, the session is dropped. `slots`: the live sessions from today to next Monday. `first`: the
    earliest day the session may go to (a session of a day behind postponed: from today on), else the day after."""
    hard = {s.day for s in slots if s.kind in HARD and s.day != today}
    by: dict[date, list[Slot]] = {}
    for s in slots:
        by.setdefault(s.day, []).append(s)
    d, sunday = max(today + timedelta(days=1), first or today), monday_of(today) + timedelta(days=6)
    while d <= sunday:
        there = by.get(d, [])
        near_race = kind == LONG and race_day is not None and 0 < (race_day - d).days <= NO_LONG_BEFORE_RACE
        if (d.weekday() in days and not near_race and not {d - timedelta(days=1), d, d + timedelta(days=1)} & hard
                and (not there or (len(there) == 1 and there[0].free and there[0].kind in (FOOTING, RECUP)))):
            return d
        d += timedelta(days=1)
    return None


def form_week(low: list[date], week: date) -> bool:
    """Whether the form lightens the week of Monday `week`: FORM_LOW_COUNT low mornings within FORM_LOW_DAYS days,
    the last of them in the week before."""
    span = timedelta(days=FORM_LOW_DAYS)
    return any(sum(1 for o in low if timedelta(0) <= d - o < span) >= FORM_LOW_COUNT
               for d in low if week - timedelta(weeks=1) <= d < week)


def with_form(adaptation: dict | None) -> dict:
    """The week's adaptation once the form asks for a lighter week: one reduction, never two stacked — the larger
    of the form's and the ressenti's (the ressenti's on a tie: its reason is the one a coach may read); a repeated
    week or a restart stands as it is."""
    mine = {"reason": FORM, "factor": ADAPT_FACTOR}
    if adaptation is None:
        return mine
    if adaptation.get("reason") == REALISE:  # the cap on what was run stays, the form's cut with it
        return {**mine, "cap": adaptation["cap"]}
    if adaptation.get("cap"):
        mine["cap"] = adaptation["cap"]
    if adaptation.get("reason") in ("ressenti", "manquees"):
        return mine if ADAPT_FACTOR < float(adaptation.get("factor") or ADAPT_FACTOR) else adaptation
    return adaptation


# ── a run declared « une séance intense » (docs/coaching.md › « Les séances et les activités ») ──

@dataclass(frozen=True)
class Held:
    """A session as `after_hard` reads it: its day, kind, minutes (the time run once done), structure, status, and
    whether the plan may change it (generated, still planned, nobody edited, moved or wrote it; never the fixed
    session: it is the athlete's)."""
    id: int
    day: date
    kind: str
    minutes: int
    structure: dict | None
    status: str
    free: bool


@dataclass(frozen=True)
class Change:
    """One thing `after_hard` changes: « eased » (a quality session becomes a footing of its duration), « recup » (the
    same, the day after a hard day: a recovery jog, as the generator writes it), « reps » (fewer repetitions, the
    same duration), « moved » (to `to`; `swap`: the easy session of that day takes its place, None: the day was
    empty)."""
    what: str
    id: int
    day: date
    minutes: int
    structure: dict | None = None
    to: date | None = None
    swap: int | None = None


def fewer_reps(structure: dict | None, minutes: int, budget: float) -> dict | None:
    """The same quality session with as many repetitions as `budget` hard minutes hold — at least its fewest —, at
    its own duration (the cool-down takes what the repetitions left); None when even the fewest do not fit."""
    key = (structure or {}).get("key")
    if key not in TEMPLATES:
        return None
    _kind, effort, _recov, _level, lo, _hi, _s, _r = TEMPLATES[key]
    now = next((s.get("reps") for s in (structure or {}).get("steps", []) if s.get("t") == "bloc"), None) or lo
    reps = min(int(now) - 1, int(budget // effort))
    if reps < lo:
        return None
    _k, total, out = quality_session(key, reps)
    if total > minutes:
        return None
    if (structure or {}).get("weekly"):
        out = {**fitted(key, reps, minutes)[1], "weekly": True}
    else:
        out["steps"][-1]["min"] += minutes - total
    climb = (structure or {}).get("climb")
    if climb:
        out["climb"] = climb
    return out


def ease(held: Held, hard_days: set[date]) -> Change:
    """A hard session the rules no longer allow: a footing of the same duration — a « Récup » (level 1) the day after
    a hard day, as the generator writes it (Stanley 2013); a long run stays a footing (a récup is short)."""
    if held.day - timedelta(days=1) in hard_days and held.kind != LONG:
        return Change("recup", held.id, held.day, held.minutes, steady(held.minutes, 1))
    return Change("eased", held.id, held.day, held.minutes, steady(held.minutes, 2))


def after_hard(day: date, minutes: int, held: list[Held], wanted: int | None, today: date, days: tuple[int, ...],
               race_day: date | None = None) -> list[Change]:
    """What a run of `minutes` on `day`, declared « une séance intense », changes among the sessions still to do that the
    plan may change (`held`: the live sessions around it, the declared one left out). The fixed session's rules,
    for that week only:
    - it counts as one of the week's quality sessions: of the plan's own ones still to do, as many stay as the week's
      count (`wanted`, week_quality; None: a week the plan no longer writes, nothing counted) leaves beside it and
      the sessions done, fixed or touched by a person — the phase's session that is not short intervals first
      (BESIDE_FIXED), then the earliest —, within the week's hard budget (HARD_SHARE of the week, the run counted as
      FIXED_HARD_SHARE of its duration: `fixed_hard`); a session over the budget keeps fewer repetitions
      (`fewer_reps`), else becomes a footing of its duration (`ease`);
    - never two hard days in a row: a hard session the plan may move, on the day after, goes to the next day of the
      week the plan may use (`move_day`, Stanley 2013), else becomes a footing.
    Nothing else: the time run beyond the plan changes no volume (aucune étude)."""
    monday = monday_of(day)
    kinds = {h.id: h.kind for h in held}

    def quality(h: Held) -> bool:
        return kinds[h.id] in (QUALITY, HILLS)

    def hard_set() -> set[date]:
        return {day} | {h.day for h in held if kinds[h.id] in HARD}

    out: list[Change] = []
    week = [h for h in held if monday_of(h.day) == monday and h.status != "missed"]
    if wanted is not None:
        open_ = [h for h in week if quality(h) and h.free and h.day >= today]
        taken = [h for h in week if quality(h) and h not in open_]
        room = wanted - 1 - len(taken)
        budget = (HARD_SHARE * (minutes + sum(h.minutes for h in week)) - fixed_hard(minutes)
                  - sum(hard_minutes(h.structure) for h in taken))
        for h in sorted(open_, key=lambda h: (BESIDE_FIXED.get(str((h.structure or {}).get("key")), 1), h.day)):
            if room > 0:
                need = hard_minutes(h.structure)
                if need <= budget + 1e-9:
                    room, budget = room - 1, budget - need
                    continue
                fewer = fewer_reps(h.structure, h.minutes, budget)
                if fewer is not None:
                    room, budget = room - 1, budget - hard_minutes(fewer)
                    out.append(Change("reps", h.id, h.day, h.minutes, fewer))
                    continue
            change = ease(h, hard_set())
            kinds[h.id] = RECUP if change.what == "recup" else FOOTING
            out.append(change)
    after = day + timedelta(days=1)
    nxt = next((h for h in held if h.day == after and h.day >= today and h.free and kinds[h.id] in HARD - {RACE}),
               None)
    if nxt is not None:
        changed = {c.id for c in out}  # a session just eased is no easy day to swap with
        slots = [Slot(h.day, kinds[h.id], h.free and h.id not in changed) for h in held
                 if h.day >= after and h.status != "missed"]
        target = move_day(after, days, slots + [Slot(day, QUALITY, False)], kinds[nxt.id], race_day, first=today)
        if target is not None:
            there = next((h for h in held if h.day == target and h.status != "missed"), None)
            out.append(Change("moved", nxt.id, nxt.day, nxt.minutes, to=target, swap=there.id if there else None))
        else:
            out = [c for c in out if c.id != nxt.id] + [ease(nxt, hard_set() - {nxt.day})]
    return out
