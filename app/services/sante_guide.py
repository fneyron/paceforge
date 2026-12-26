"""Santé's explanations with the athlete's own numbers (owner, 2026-12-25, a capture of Withings' « En savoir plus »:
« Fait comme withings pour les infos sur l'app »): for each chart one short sentence, a scale or a split bar holding
the athlete's value, then a line per number saying where it stands. partials/sante_guide.html draws it.

Nothing is computed again here: each number is the one its card prints, each place the one its card reads (the usual
values, never another person's). The few outside references are those the page already cites. A chart without a number
to place has no entry: its sketch and its words stay (partials/_guide_drawings.html).

An entry: {lead, scale | parts, rows}.
  scale: {lo, hi, at (percent of the width; lo/hi None without a range), low, high (the range's ends in words), now, tone, zone}
  parts: [{name, label, share, cls, named}], a bar cut in shares
  rows:  [{name, value, text, tone | cls}]
"""
import statistics
from datetime import date, timedelta
from typing import Any

from app.services import viz

PHASE_NIGHTS, PHASE_MIN = 30, 7  # the nights a phase is compared with, those it needs (H)
PHASE_GAP = 15  # (H) minutes under which a phase reads « comme d'habitude »: a watch's stages are rough
SLEEP_NEED = 480  # the ring's 8 h
LATE_LOSS = (94, 96)  # % of the critical speed left after 90 min at threshold (docs/fin-de-sortie-longue.md)
END_GAP = 20  # % of the line between the two ends' labels
ZONE_USE = ("Échauffement et récupération.", "Tes footings : l’essentiel de ton temps.", "Entre l’aisance et le seuil.",
            "Séances au seuil.", "Efforts courts et très durs.")


def _row(name, value, text, tone=None, cls=None) -> dict:
    return {"name": name, "value": value, "text": text, "tone": tone, "cls": cls}


def _scale(v, lo, hi, *, low, high, now, tone="ok", span=None, zone="ta zone habituelle") -> dict:
    """`v` on a line that holds it and its range with room on both sides; `span`: fixed ends (0 to 100 %)."""
    if span is None:
        ends = [x for x in (v, lo, hi) if x is not None]
        room = max((max(ends) - min(ends)) * .35, abs(v) * .02, .1)
        span = (min(ends) - room, max(ends) + room)

    def at(x):
        return round(min(max(100 * (x - span[0]) / (span[1] - span[0]), 0), 100), 1)
    a, b = at(lo) if lo is not None else 0, at(hi) if hi is not None else 100
    apart = max((END_GAP - (b - a)) / 2, 0)  # a narrow range: its two ends stay readable, each on its side
    return {"lo": a, "hi": b, "at": at(v), "low": low, "high": high, "now": now, "tone": tone, "zone": zone,
            "low_at": round(max(a - apart, 0), 1), "high_at": round(min(b + apart, 100), 1), "mid": round((a + b) / 2, 1)}


def _parts(rows) -> list | None:
    """[(name, label, amount, cls)] as shares of their sum."""
    total = sum(r[2] for r in rows)
    return [{"name": n, "label": label, "share": round(100 * a / total, 1), "cls": cls,
             "named": 100 * a / total >= 2 + 2.3 * len(n)}  # its name fits over it on a small phone
            for n, label, a, cls in rows if a > 0] if total else None


def _last(values):
    return next(((i, v) for i, v in reversed(list(enumerate(values))) if v is not None), (None, None))


def _place(v, lo, hi) -> str:
    return "in" if lo <= v <= hi else "below" if v < lo else "above"


def phase_usual(nights, today: date) -> dict:
    """{phase: its mean minutes over the measured nights of the 30 before last night}; {} under PHASE_MIN nights."""
    held = [n.stages for k in range(1, PHASE_NIGHTS + 1) if (n := nights.get(today - timedelta(days=k))) and n.stages]
    if len(held) < PHASE_MIN:
        return {}
    return {key: statistics.fmean(s.get(key) or 0 for s in held) for key in ("deep", "light", "rem", "awake")}


NIGHTLY: dict[str, dict[str, Any]] = {
    "vfc": {"unit": "ms", "digits": 0, "bad": "below",
            "lead": "Les petits écarts de temps entre deux battements de ton cœur, la nuit.",
            "week": {"in": "Dans ta zone habituelle.", "above": "Plus haute que d’habitude.",
                     "below": "Plus basse que d’habitude : fatigue, stress, alcool ou maladie peuvent l’expliquer."}},
    "fc": {"unit": "bpm", "digits": 0, "bad": "above",
           "lead": "À quelle vitesse bat ton cœur pendant que tu dors.",
           "week": {"in": "Dans ta zone habituelle.", "below": "Plus basse que d’habitude.",
                    "above": "Plus haute que d’habitude : fatigue, chaleur, alcool ou début de maladie peuvent l’expliquer."}},
}
NIGHT = {"in": "Dans ta zone.", "below": "Sous ta zone.", "above": "Au-dessus de ta zone."}
ONE_NIGHT = " Une nuit seule ne suffit pas à conclure."


def _nightly(key: str, c: dict) -> dict | None:
    spec, ec, status = NIGHTLY[key], c["ec"], c["status"]["key"]
    unit, digits = spec["unit"], spec["digits"]
    lo, hi = _last(ec["lo"])[1], _last(ec["hi"])[1]
    mean, night = ec["mean"][-1], ec["v"][-1]
    rows, band = [], lo is not None and hi is not None
    if status in spec["week"] and mean is not None:
        tone = "warn" if status == spec["bad"] else "ok" if status == "in" else None
        rows.append(_row("7 jours", viz.num(mean, digits, unit), spec["week"][status], tone))
    elif status == "few":
        rows.append(_row("7 jours", "—", "Trop peu de nuits mesurées cette semaine pour comparer."))
    if night is not None:
        place = _place(night, lo, hi) if band else None
        rows.append(_row("Cette nuit", viz.num(night, digits, unit), (NIGHT[place] if place else "") + ("" if place == "in" else ONE_NIGHT),
                         None))  # a night alone is never good nor bad: the 7 nights are (owner, 2026-12-25)
    if band:
        ref = c["reference"]
        rows.append(_row("Ta zone", f"{viz.num(lo, digits)} à {viz.num(hi, digits, unit)}",
                         f"Tirée de tes {ref['n']} nuits d’avant cette semaine." + (" Encore provisoire." if ref["provisional"] else ""),
                         cls="is-band"))
    elif status == "none":
        rows.append(_row("Ta zone", "—", c["status"]["text"]))
    v = mean if status in spec["week"] and mean is not None else night
    scale = _scale(v, lo, hi, low=viz.num(lo, digits), high=viz.num(hi, digits), now=viz.num(v, digits, unit),
                   tone=rows[0]["tone"] or "none") if band and v is not None else None
    return {"lead": spec["lead"], "scale": scale, "rows": rows} if rows else None


def _temperature(c: dict) -> dict | None:
    ec = c["chart"]["ec"]
    (i, v), lo, hi = _last(ec["v"]), _last(ec["lo"])[1], _last(ec["hi"])[1]
    if v is None:
        return None
    last = "Cette nuit" if i == len(ec["v"]) - 1 else "Dernière nuit mesurée"
    if lo is None or hi is None:
        return {"lead": "La chaleur de ta peau pendant la nuit, pas ta température corporelle.", "scale": None,
                "rows": [_row(last, viz.num(v, 1, "°C"), "Ta zone habituelle se construit, nuit après nuit.")]}
    place = _place(v, lo, hi)
    tone = "ok" if place == "in" else "warn" if place == "above" else None
    text = {"in": "Dans ta zone habituelle.", "below": "Plus fraîche que d’habitude.",
            "above": "Plus chaude que d’habitude : chambre chaude, alcool, cycle ou début de maladie peuvent l’expliquer."}[place]
    return {"lead": "La chaleur de ta peau pendant la nuit, pas ta température corporelle.",
            "scale": _scale(v, lo, hi, low=viz.num(lo, 1), high=viz.num(hi, 1), now=viz.num(v, 1, "°C"), tone=tone or "none"),
            "rows": [_row(last, viz.num(v, 1, "°C"), text, tone),
                     _row("Ta zone", f"{viz.num(lo, 1)} à {viz.num(hi, 1, '°C')}", "Tirée de tes propres nuits.", cls="is-band")]}


def _spread(c: dict, *, lead: str, unit: str, digits: int, one: str, many: str) -> dict | None:
    """A measure without usual values: the last one between the lowest and the highest shown, their mean."""
    values = [v for v in c["ec"]["v"] if v is not None]
    if len(values) < 2:
        return None
    lo, hi, v, mean = min(values), max(values), values[-1], statistics.fmean(values)
    said = f"Sur tes {len(values)} {many} affichées."
    if c.get("level") is not None:  # the card's own head (viz.card_level): one mean on the page
        mean, said = c["level"], f"Ta {c['average_label'].replace('moyenne ', 'moyenne sur ')}, la ligne du graphique."
    same = viz.num(v, digits) == viz.num(mean, digits)
    text = "Égale à ta moyenne." if same else (f"{viz.num(abs(v - mean), digits, 'point' if unit == '%' else unit)} "
                                                f"{'au-dessus' if v > mean else 'en dessous'} de ta moyenne.")
    return {"lead": lead,
            "scale": _scale(v, lo, hi, low=viz.num(lo, digits), high=viz.num(hi, digits), now=viz.num(v, digits, unit), tone="none",
                            zone=f"tes {len(values)} {many}") if hi > lo else None,
            "rows": [_row(one, viz.num(v, digits, unit), text),
                     _row("Moyenne", viz.num(mean, digits, unit), said, cls="is-line"),
                     _row("Écart", f"{viz.num(lo, digits)} à {viz.num(hi, digits, unit)}", "De la plus basse à la plus haute.", cls="is-band")]}


def _recovery(page: dict) -> dict | None:
    dial = next((d for d in page.get("dials") or [] if d["key"] == "recup"), None)
    rows, words = [], {"in": "Dans ta zone habituelle.", "below": "Plus basse que d’habitude.", "above": "Plus haute que d’habitude."}
    for key in ("vfc", "fc"):
        c = page.get(key)
        if c and c["status"]["key"] in words and c["ec"]["mean"][-1] is not None:
            s = c["status"]["key"]
            rows.append(_row(c["title"], viz.num(c["ec"]["mean"][-1], 0, NIGHTLY[key]["unit"]), words[s],
                             "warn" if s == NIGHTLY[key]["bad"] else "ok" if s == "in" else None))
    for r in (page.get("state") or {}).get("reasons") or []:
        if r.get("key") in ("resp", "short"):
            rows.append(_row(*{"resp": ("Respiration", "Rapide", "Plus rapide que d’habitude depuis 2 nuits."),
                               "short": ("Sommeil", "Court", "Moins de 6 h sur 24 h.")}[r["key"]], "warn"))
    value = dial["value"] if dial and str(dial["value"]).isdigit() else None
    if not rows and value is None:
        return None
    scale = None
    if value is not None:
        v = int(value)
        scale = _scale(v, 70, 100, low="70", high="100", now=f"{v}{viz.NBSP}%", span=(0, 100), zone="habituel",
                       tone="ok" if v >= 70 else "warn")
    return {"lead": "Ce que tes nuits disent de ta fatigue. L’anneau suit ton signal le moins bon.", "scale": scale, "rows": rows}


PHASES = (("light", "Léger", "is-light"), ("deep", "Profond", "is-deep"), ("rem", "Paradoxal", "is-rem"), ("awake", "Éveil", "is-awake"))


def _sleep(page: dict) -> dict | None:
    s = page.get("sleep") or {}
    hero = s.get("hero")
    if not hero:
        return None
    arcs, usual = {a["key"]: a for a in (hero.get("donut") or {}).get("arcs") or []}, page.get("phase_usual") or {}
    minutes, rows = page.get("sleep_min"), []
    if minutes:
        gap = round(minutes) - SLEEP_NEED
        rows.append(_row("Durée", hero["total"], "Le repère de 8 h est atteint." if gap >= 0 else
                         f"{viz.hm(-gap)} de moins que le repère de 8 h.", "ok" if gap >= 0 else None))
    for key, name, cls in PHASES:
        a = arcs.get(key)
        if not a:
            continue
        text = f"{a['pct']}{viz.NBSP}% de ta nuit."
        if key in usual:
            d = a["min"] - usual[key]
            text = (f"Comme d’habitude ({viz.hm(usual[key])} en moyenne)." if abs(d) < PHASE_GAP else
                    f"{viz.hm(abs(d))} de {'plus' if d > 0 else 'moins'} que d’habitude.")
        rows.append(_row(name, a["hm"], text, cls=cls))
    parts = _parts([(name, f"{arcs[k]['pct']}{viz.NBSP}%", arcs[k]["min"], cls) for k, name, cls in PHASES if k in arcs])
    return {"lead": "De quoi ta nuit est faite, d’après ta montre.", "parts": parts, "rows": rows} if rows else None


def _month(page: dict) -> dict | None:
    if not page.get("orbit"):
        return None
    ec = page["orbit"]["ec"]
    sleep, side, load = [h for h in ec["sleep"] if h], [x for x in ec["side"] if x in NIGHT], [m for m in ec["load"] if m]
    rows, parts = [], None
    if sleep:
        long_ = sum(1 for h in sleep if h >= 8)
        rows.append(_row("Sommeil", viz.hm(statistics.fmean(sleep) * 60),
                         f"En moyenne. {long_} nuit{'s' if long_ > 1 else ''} sur {len(sleep)} à 8 h ou plus.", cls="is-sleep"))
    if side:
        n = {k: side.count(k) for k in NIGHT}
        rows.append(_row("VFC", f"{n['in']} jour{'s' if n['in'] > 1 else ''} sur {len(side)}", "Dans ta zone, en moyenne sur 7 nuits.", cls="is-hrv"))
        parts = _parts([("Sous", str(n["below"]), n["below"], "is-warn"), ("Dans ta zone", str(n["in"]), n["in"], "is-hrv"),
                        ("Au-dessus", str(n["above"]), n["above"], "is-hrv is-soft")])
    if load:
        rows.append(_row("Entraînement", viz.hm(sum(load)), f"{len(load)} jour{'s' if len(load) > 1 else ''} avec une séance.", cls="is-load"))
    return {"lead": "Tes nuits et tes séances, jour par jour, sur le même dessin.", "parts": parts, "rows": rows} if rows else None


def _volume(c: dict) -> dict | None:
    ec = c["ec"]
    easy, hard = ec["easy"], ec["hard"]
    now, mean, rows = easy[-1] + hard[-1], ec.get("mean"), []
    rows.append(_row("Cette semaine", viz.hm(now), "Semaine en cours." + (f" D’habitude : {ec['mean_label']}." if mean else ""), cls="is-line"))
    if not ec["split"]:
        return {"lead": "Ton temps d’entraînement, semaine après semaine.", "rows": rows}
    e, h = sum(easy), sum(hard)
    share = c["easy"]
    rows += [_row("Facile", f"{share}{viz.NBSP}%", "Les sportifs d’endurance y passent l’essentiel de leur temps.", cls="is-easy"),
             _row("Intense", f"{100 - share}{viz.NBSP}%", "À 80 % de ta FC maximale ou plus.", cls="is-hard")]
    return {"lead": "Ton temps d’entraînement, semaine après semaine.", "rows": rows,
            "parts": _parts([("Facile", f"{share}{viz.NBSP}%", e, "is-easy"), ("Intense", f"{100 - share}{viz.NBSP}%", h, "is-hard")])}


def _load(c: dict) -> dict | None:
    if not c["ready"]:  # no usual week yet: nothing to place
        return None
    ec = c["ec"]
    v, lo, hi = ec["pct"][-1], ec["lo"], ec["hi"]
    text = {"low": "Moins que ta semaine la plus légère : utile pour récupérer ou s’affûter.", "ok": "Comme d’habitude.",
            "high": "Plus que ta semaine la plus chargée."}[c["tone"]]
    return {"lead": "Tes 7 derniers jours comparés à ta semaine habituelle, qui vaut 100 %.",
            "scale": _scale(v, lo, hi, low=f"{lo}{viz.NBSP}%", high=f"{hi}{viz.NBSP}%", now=f"{v}{viz.NBSP}%", span=(0, max(200, v * 1.1, hi * 1.1)),
                            tone={"high": "warn", "ok": "ok"}.get(c["tone"], "none"), zone="tes semaines habituelles"),
            "rows": [_row("7 jours", f"{v}{viz.NBSP}%", text, {"high": "warn", "ok": "ok"}.get(c["tone"])),
                     _row("La bande", f"{lo} à {hi}{viz.NBSP}%", "De ta semaine la plus légère à la plus chargée, sur 11 semaines.", cls="is-band")]}


def _zones(z: dict | None) -> dict | None:
    if not z or not z.get("ready"):
        return None
    return {"lead": f"Tes cinq zones, calculées sur une FC maximale de {z['reference']} bpm.",
            "parts": _parts([(f"Z{r['number']}", "", int(r["high"]) - int(r["low"]) + 1, f"is-z{r['number']}") for r in z["rows"]]),
            "rows": [_row(f"Z{r['number']} · {r['label']}", f"{r['low']}–{r['high']}{viz.NBSP}bpm", ZONE_USE[r["number"] - 1], cls=f"is-z{r['number']}")
                     for r in z["rows"]]}


BODY = {"weight": ("Tes pesées et leur moyenne.", "kg", "pesées"), "body_fat": ("La part de graisse dans ton poids, estimée par ta balance.", "%", "mesures")}


def build(page: dict) -> dict:
    """{note key: entry} from the computed page (sante.health_page)."""
    out = {"orbite": _month(page), "sommeil": _sleep(page), "recuperation": _recovery(page), "zones": _zones(page.get("hr_zones"))}
    for key in NIGHTLY:
        out[key] = _nightly(key, page[key]) if page.get(key) else None
    resp = page.get("respiration")
    if resp and resp.get("chart"):
        out["respiration"] = _spread(resp["chart"], lead="Combien de fois tu respires par minute en dormant.", unit="/min", digits=1,
                                     one="Dernière nuit", many="nuits")
    if page.get("temperature"):
        out["temperature"] = _temperature(page["temperature"])
    if page.get("volume"):
        out["volume"] = _volume(page["volume"])
    if page.get("load"):
        out["charge"] = _load(page["load"])
    for t in page.get("trends") or []:
        if t.get("chart") and t["key"] in BODY:
            lead, unit, many = BODY[t["key"]]
            out["tendance-" + t["key"]] = _spread(t["chart"], lead=lead, unit=unit, digits=1, one="Dernière mesure", many=many)
    fit = (page.get("fitness") or {}).get("trend")
    if fit:
        word = {"en progrès": ("Ton cœur bat moins vite à la même allure : tu progresses.", "ok"),
                "en hausse": ("Ton cœur bat plus vite à la même allure : fatigue, chaleur ou moins d’entraînement.", "warn"),
                "stable": ("Stable à la même allure.", None)}.get(fit["word"], ("Ton repère des 4 dernières semaines.", None))
        out["forme"] = {"lead": f"Ton cœur en footing, toujours ramené à {page['fitness']['pace']}.",
                        "rows": [_row("Aujourd’hui", fit["value"], word[0], word[1])]}
    return {k: v for k, v in out.items() if v}


def own(guide: dict, *, runner=None, late=None, reserve=None, decay=None, blocks=None) -> dict:
    """`guide` with the cards of the athlete's own page (never a follower's); a new dict, the cached page's untouched."""
    out = dict(guide)
    if decay and decay.get("ready"):
        c, plural = decay["chart"], "s" if decay["days"] > 1 else ""
        rows = [_row("Ta récupération", f"{decay['days']} jour{plural}", "Pour effacer 80 % d’une charge.", cls="is-line")]
        rows += [_row(name, f"{c['left'][k]}{viz.NBSP}%", "Ce qu’il reste de la charge dans ta VFC.")
                 for name, k in (("Le lendemain", 1), ("Deux jours après", 2)) if len(c["left"]) > k]
        if decay.get("low") is not None and decay.get("high") is not None:
            rows.append(_row("Incertitude", f"{decay['low']} à {decay['high']} jours", "Le vrai délai est sans doute entre les deux.", cls="is-band"))
        out["apres-effort"] = {"lead": "Le temps que ton corps met à digérer une séance, d’après tes propres nuits.", "rows": rows}
    if blocks:
        done = [t for t in blocks["tiles"] if t.get("bpm")]
        rows = [_row(t["name"], viz.num(t["bpm"], 0, "bpm"), "Le point de départ." if not t.get("change") else
                     "Comme le bloc d’avant." if t["change"] == "=" else f"{t['change']} bpm par rapport au bloc d’avant.",
                     "ok" if t["tone"] == "up" else "warn" if t["tone"] == "down" else None) for t in done]
        old = out.get("forme")
        if rows or old:
            out["forme"] = {"lead": old["lead"] if old else f"Ton cœur en footing, toujours ramené à {blocks['pace']}/km. Plus il baisse, plus tu progresses.",
                            "rows": (old["rows"] if old else []) + rows}
    if runner:
        tone = {"up": "ok", "down": "warn"}.get(runner["tone"])
        out["forme-coureur"] = {
            "lead": "L’allure la plus rapide que tu peux tenir longtemps sans t’épuiser vite.",
            "rows": [_row("Ton allure", f"{runner['pace']}{viz.NBSP}/km", f"{runner['change_text']}." if runner["change_text"] else "", tone)]
            + [_row(x["label"], x["time"], "", cls="is-line") for x in runner["times"]]}
    if late and late.get("ready"):
        v = float(str(late["share"]).replace(",", "."))
        lo, hi = LATE_LOSS
        place = _place(v, lo, hi)
        text = {"in": "Une baisse habituelle après 1 h 30.", "above": "Tu perds moins que la moyenne des études.",
                "below": "Tu perds plus que la moyenne des études : les sorties longues aident."}[place]
        out["fin-sortie-longue"] = {
            "lead": "La vitesse qu’il te reste quand la sortie dépasse 1 h 30.",
            "scale": _scale(v, lo, hi, low=f"{lo}{viz.NBSP}%", high=f"{hi}{viz.NBSP}%", now=f"{late['share']}{viz.NBSP}%", span=(min(88, v - 3), max(102, v + 2)),
                            tone="ok" if place != "below" else "none", zone="mesuré dans les études"),
            "rows": [_row("Ta dernière", f"{late['share']}{viz.NBSP}%", text, "ok" if place != "below" else None),
                     _row("Ton allure", f"{late['pace']}{viz.NBSP}/km", f"Tenue en fin de sortie, le {late['day']}.", cls="is-line")]}
    if reserve and reserve.get("ready"):
        v = int(float(str(reserve["lowest"]).replace(",", ".")))
        out["reserve-d-prime"] = {
            "lead": "Ta réserve pour les efforts plus rapides que ton allure critique. Elle se vide, puis revient.",
            "scale": _scale(v, None, None, low="vide", high="pleine", now=f"{reserve['lowest']}{viz.NBSP}%", span=(0, 100), tone="none", zone=""),
            "rows": [_row("Au plus bas", f"{reserve['lowest']}{viz.NBSP}%", reserve["verdict"]),
                     _row("Ta réserve", f"{reserve['d0']}{viz.NBSP}m", "La distance que tu peux courir au-dessus de ton allure critique.", cls="is-line")]
            + ([_row("Efforts", str(reserve["dips"]), f"Dans ta sortie du {reserve['day']}, {reserve['km']} km.", cls="is-line")] if reserve.get("dips") else [])}
    return out
