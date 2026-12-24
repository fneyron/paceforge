"""Coaching: the plan as a calendar feed (RFC 5545), read by Apple Calendar, Google Calendar, Outlook…

One event per session, from 30 days back to the end of the plan: a timed one (DTSTART/DTEND in UTC, shown as busy)
when the session was given a time (« Mon agenda »), else an all-day one (DTSTART;VALUE=DATE, DTEND the day after,
shown as free). The UID does not change when a session gets or loses its time: the calendar updates it in place.
UID is the session's id (stable: a regeneration rewrites a row in place), SEQUENCE its count of changes, DTSTAMP and
LAST-MODIFIED its last change: an edit, a move or a new duration reaches the subscribed calendar at its next refresh.
A session removed (deleted, or cancelled by a coach) is simply no longer in the feed: a subscription drops it.
The events the person comes to (docs/evenements.md) are in it too, « Peut-être » as a tentative one: at their hour with
their place, a camp over its days. One counted as the plan's session is written once, as the event, with the session's
duration.
Lines are CRLF, folded at 75 octets (never inside a UTF-8 character); TEXT values escape « \\ ; , » and newlines.
"""
from datetime import date, datetime, time, timedelta, timezone

from app.services import coaching_plan as cp
from app.services.viz import dplus, hm

PAST_DAYS = 30
EVENT_MINUTES = 60  # choix pratique: an event at an hour, without a distance nor a session of the plan
PRODID = "-//PaceForge//Coaching//FR"
NAME = "PaceForge · Coaching"
REFRESH = "PT6H"


def escape(text: str) -> str:
    """A TEXT value (RFC 5545 §3.3.11)."""
    return (text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "\\n"))


def fold(line: str) -> str:
    """One content line folded at 75 octets: CRLF then a space, never inside a multi-byte character."""
    raw = line.encode("utf-8")
    if len(raw) <= 75:
        return line
    out, chunk, size, limit = [], "", 0, 75
    for ch in line:
        n = len(ch.encode("utf-8"))
        if size + n > limit:
            out.append(chunk)
            chunk, size, limit = "", 0, 74  # the continuation's leading space counts
        chunk += ch
        size += n
    out.append(chunk)
    return "\r\n ".join(out)


def stamp(moment: datetime | None) -> str:
    moment = moment or datetime(2026, 1, 1, tzinfo=timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def summary(row) -> str:
    """« Footing 45 min », « Sortie longue 1h50 »."""
    return f"{cp.race_name(row.structure) or cp.title(row.kind, row.structure)} {hm(row.minutes)}"


def climb(row) -> str:
    """« Vise +600 m de dénivelé. » for a session that carries a climb target (a trail race's long run), else ''."""
    try:
        target = int((row.structure or {}).get("climb") or 0)
    except (TypeError, ValueError):
        target = 0
    return f"Vise {dplus(target)} de dénivelé." if target > 0 else ""


def description(row, guidance: str) -> str:
    parts = [p for p in (cp.describe(row.kind, row.structure), climb(row), guidance) if p]
    return "\n".join(parts)


def when(row, zone) -> list[str]:
    """The event's time: DTSTART/DTEND in UTC for a session with a time (`zone`: the athlete's clock, on which that
    time is written), else the whole day, shown as free."""
    slot = getattr(row, "slot_min", None)
    if slot is not None and zone is not None and row.kind != cp.RACE and 0 <= slot < 24 * 60:
        start = datetime.combine(row.day, time(slot // 60, slot % 60)).replace(tzinfo=zone).astimezone(timezone.utc)
        end = start + timedelta(minutes=int(row.minutes))
        return [f"DTSTART:{start.strftime('%Y%m%dT%H%M%SZ')}", f"DTEND:{end.strftime('%Y%m%dT%H%M%SZ')}"]
    return [f"DTSTART;VALUE=DATE:{row.day.strftime('%Y%m%d')}",
            f"DTEND;VALUE=DATE:{(row.day + timedelta(days=1)).strftime('%Y%m%d')}", "TRANSP:TRANSPARENT"]


def event_lines(item: dict, row, *, host: str, base: str, zone) -> list[str]:
    """One event (coaching_events.for_feed's), with the plan's session that counts it (`row`, None without one).
    Its hour is the place's; it is written on the athlete's clock, as their sessions are."""
    from app.services import events as ev

    event, maybe = item["event"], item["maybe"]
    changed = max(m if m.tzinfo else m.replace(tzinfo=timezone.utc)
                  for m in (item["changed"], row.updated_at if row is not None else None) if m is not None)
    days = event.last_day > event.starts_on
    if event.start_min is not None and zone is not None and not days:
        minutes = int(row.minutes if row is not None else item["minutes"] or EVENT_MINUTES)
        start = datetime.combine(event.starts_on, time(event.start_min // 60, event.start_min % 60), zone
                                 ).astimezone(timezone.utc)
        times = [f"DTSTART:{start.strftime('%Y%m%dT%H%M%SZ')}",
                 f"DTEND:{(start + timedelta(minutes=minutes)).strftime('%Y%m%dT%H%M%SZ')}"]
    else:
        times = [f"DTSTART;VALUE=DATE:{event.starts_on.strftime('%Y%m%d')}",
                 f"DTEND;VALUE=DATE:{(event.last_day + timedelta(days=1)).strftime('%Y%m%d')}"]
    free = maybe or len(times[0]) == len("DTSTART;VALUE=DATE:20260101")
    url = f"{base.rstrip('/')}/coaching/evenements/{event.id}"
    said = [ev.KINDS.get(event.kind, "")]
    if days and event.start_min is not None:
        said.append(f"Rendez-vous à {ev.clock_time(event.start_min)} le premier jour.")
    said += [f"{f['label']} : {f['value']}" for f in ev.facts(event) if f["label"] != "Places"]
    said += [cp.describe(row.kind, row.structure) if row is not None else "", event.details, url]
    return ["BEGIN:VEVENT", f"UID:evenement-{event.id}@{host}", f"DTSTAMP:{stamp(changed)}",
            f"LAST-MODIFIED:{stamp(changed)}", f"SEQUENCE:{int(changed.timestamp())}", *times,
            *(["TRANSP:TRANSPARENT"] if free else []), f"STATUS:{'TENTATIVE' if maybe else 'CONFIRMED'}",
            f"SUMMARY:{escape(('Peut-être : ' if maybe else '') + event.title)}",
            *([f"LOCATION:{escape(event.place)}"] if event.place else []),
            f"DESCRIPTION:{escape(chr(10).join(s for s in said if s))}", f"URL:{url}", "END:VEVENT"]


def render(rows: list, today: date, *, host: str, guidance=lambda row: "", zone=None, events: list | None = None,
           base: str = "https://paceforge.fr", strength: list | None = None) -> str:
    """The feed's text. `rows`: the plan's sessions; `guidance(row)`: its line of advice; `zone`: the athlete's
    clock (None: every session is an all-day event); `events`: coaching_events.for_feed's, `base`: the site their
    links open."""
    events = events or []
    shown = {item["event"].id: item for item in events}
    counted = {}  # {event id: the plan's session that counts it}: written once, as the event
    for row in rows:
        key = (row.structure or {}).get("event") if cp.is_event(row.structure) else None
        if key in shown and row.status != "cancelled" and row.day == shown[key]["event"].starts_on:
            counted[key] = row
    merged = {id(row) for row in counted.values()}
    since = today - timedelta(days=PAST_DAYS)
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:{PRODID}", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
             f"X-WR-CALNAME:{escape(NAME)}", f"NAME:{escape(NAME)}",
             f"REFRESH-INTERVAL;VALUE=DURATION:{REFRESH}", f"X-PUBLISHED-TTL:{REFRESH}"]
    for row in sorted(rows, key=lambda r: (r.day, r.id or 0)):
        if row.status == "cancelled" or row.day < since or id(row) in merged:
            continue
        changed = stamp(row.updated_at)
        lines += [
            "BEGIN:VEVENT",
            f"UID:coaching-{row.id}@{host}",
            f"DTSTAMP:{changed}",
            f"LAST-MODIFIED:{changed}",
            f"SEQUENCE:{int(row.seq or 0)}",
            *when(row, zone),
            f"SUMMARY:{escape(summary(row))}",
        ]
        text = description(row, guidance(row))
        if text:
            lines.append(f"DESCRIPTION:{escape(text)}")
        lines.append("END:VEVENT")
    for item in events:
        lines += event_lines(item, counted.get(item["event"].id), host=host, base=base, zone=zone)
    at = datetime.combine(today, time(), timezone.utc)
    for gym in sorted(strength or [], key=lambda d: d.day):  # services/strength: a whole day, shown as free
        lines += ["BEGIN:VEVENT", f"UID:renforcement-{gym.day.isoformat()}@{host}", f"DTSTAMP:{stamp(at)}",
                  f"DTSTART;VALUE=DATE:{gym.day.strftime('%Y%m%d')}",
                  f"DTEND;VALUE=DATE:{(gym.day + timedelta(days=1)).strftime('%Y%m%d')}", "TRANSP:TRANSPARENT",
                  f"SUMMARY:{escape(f'Renforcement {gym.minutes} min')}",
                  f"DESCRIPTION:{escape(f'{base}/coaching?jour={gym.day.isoformat()}')}", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(fold(line) for line in lines) + "\r\n"
