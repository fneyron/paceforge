"""The shared palette (owner, 4 déc. 2026: « uniformise le code couleur de la page santé sur la page coaching ») —
Coaching's families as :root tokens (--pf-tone-*), Santé's states on them (--pf-state-*), every pair Santé draws
measured in both themes (WCAG 2.2: 4.5:1 for words, 3:1 for marks), the three states apart under deuteranopia and
protanopia, and no old green / orange / grey page left in Santé. docs/sante-estimates.md (« Couleurs ») carries the table."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
THEME = (ROOT / "app/static/css/theme.css").read_text()
CSS = (ROOT / "app/static/css/interface.css").read_text()


def palette(theme: str) -> dict[str, tuple[int, int, int]]:
    """Every --pf-* custom property of the top-level :root (and .dark for theme="dark") rules, in cascade order
    (theme.css, then interface.css, each in source order), its var() aliases resolved: what the <html> element
    computes (the .dark class sits on it)."""
    raw: dict[str, str] = {}
    sels = (":root", ".dark") if theme == "dark" else (":root",)
    for css in (THEME, CSS):
        for m in re.finditer(r"(?:^|[\n}])\s*(:root|\.dark)\s*\{([^{}]*)\}", css):
            if m.group(1) in sels:
                for k, v in re.findall(r"--(pf-[\w-]+)\s*:\s*([^;]+);", m.group(2)):
                    raw[k] = v.strip()

    def resolve(k: str, seen=()):
        v = raw[k]
        m = re.fullmatch(r"var\(--(pf-[\w-]+)\)", v)
        if m:
            assert m.group(1) not in seen, (k, seen)
            return resolve(m.group(1), seen + (k,))
        m = re.fullmatch(r"(\d+) (\d+) (\d+)", v)
        return tuple(int(x) for x in m.groups()) if m else None

    return {k: rgb for k in raw if (rgb := resolve(k)) is not None}


def _lin(c: float) -> float:
    c /= 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def luminance(rgb) -> float:
    r, g, b = (_lin(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


# Machado, Oliveira & Fernandes 2009, severity 1.0, on linear RGB
CVD = {
    "deutéranopie": ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413), (-0.011820, 0.042940, 0.968881)),
    "protanopie": ((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216), (-0.003882, -0.048116, 1.051998)),
}


def simulate(rgb, kind: str) -> tuple[int, int, int]:
    lin = [_lin(c) for c in rgb]
    out = []
    for row in CVD[kind]:
        v = min(max(sum(m * x for m, x in zip(row, lin)), 0.0), 1.0)
        out.append(round(255 * (v * 12.92 if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055)))
    return tuple(out)


def delta_e(a, b) -> float:
    """CIE76 ΔE in L*a*b* (D65)."""
    def lab(rgb):
        r, g, b_ = (_lin(c) for c in rgb)
        x = (0.4124 * r + 0.3576 * g + 0.1805 * b_) / 0.95047
        y = 0.2126 * r + 0.7152 * g + 0.0722 * b_
        z = (0.0193 * r + 0.1192 * g + 0.9505 * b_) / 1.08883
        f = lambda t: t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116  # noqa: E731
        return 116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z))
    return sum((p - q) ** 2 for p, q in zip(lab(a), lab(b))) ** .5


LIGHT, DARK = palette("light"), palette("dark")
THEMES = (("clair", LIGHT), ("sombre", DARK))

# (token, ground, minimum): what Santé draws on what — 4.5 for words, 3 for marks (arcs, bars, dots, swatches)
PAIRS = [
    *[(t, g, 3) for t in ("pf-state-ok", "pf-state-warn", "pf-state-alert", "pf-tone-long", "pf-tone-race",
                         "pf-tone-easy") for g in ("pf-bg", "pf-surface", "pf-soft", "pf-line")],
    *[(t, g, 4.5) for t in ("pf-state-ok", "pf-state-warn-text", "pf-state-alert") for g in ("pf-surface", "pf-soft")],
    *[(f"pf-st-{s}", g, 3) for s in ("awake", "light", "deep", "rem") for g in ("pf-bg", "pf-surface", "pf-soft")],
    *[(t, "pf-soft", 4.5) for t in ("pf-tone-easy", "pf-tone-long", "pf-tone-hard-solid", "pf-tone-alert")],  # zones' numbers
    ("pf-gray-700", "pf-soft", 4.5), ("pf-gray-700", "pf-surface", 4.5),  # the « i » on its soft / surface button
]


def test_the_shared_tones_hold_the_coaching_pages_values():
    """--pf-tone-* are Coaching's colours by name: each one resolves, in both themes, to what the Coaching page's
    own --pf-coach-* resolves to (read from its rule, never retyped here)."""
    rule = re.search(r"\.pf-coach \{([^}]*)\}", CSS).group(1)
    coach = dict(re.findall(r"--pf-coach-([\w-]+): var\(--(pf-[\w-]+)\)", rule))
    pairs = {"easy": "pf-tone-easy", "hard": "pf-tone-hard", "hard-solid": "pf-tone-hard-solid",
             "long": "pf-tone-long", "race": "pf-tone-race"}
    for name, t in THEMES:
        for kind, token in pairs.items():
            assert t[token] == t[coach[kind]], (name, kind, t[token], t[coach[kind]])
    assert {"pf-state-ok": "pf-tone-easy", "pf-state-warn": "pf-tone-hard", "pf-state-warn-text": "pf-tone-hard-solid",
            "pf-state-alert": "pf-tone-alert"} == dict(re.findall(r"--(pf-state-[\w-]+): var\(--(pf-tone-[\w-]+)\)", THEME))


def test_every_pair_santé_draws_meets_wcag_in_both_themes():
    for name, t in THEMES:
        for token, ground, minimum in PAIRS:
            assert contrast(t[token], t[ground]) >= minimum, (name, token, ground, round(contrast(t[token], t[ground]), 2))


def test_the_three_states_stay_apart_for_colour_blind_readers():
    """« dans tes valeurs », « à surveiller », the alert: apart in hue for every reader, and the orange and the alert
    apart in lightness too (a cue that survives any colour vision); the words and the bars' heights say it anyway."""
    for name, t in THEMES:
        ok, warn, alert = t["pf-state-ok"], t["pf-state-warn"], t["pf-state-alert"]
        assert contrast(warn, alert) >= 1.4, name
        for kind in CVD:
            assert delta_e(simulate(warn, kind), simulate(alert, kind)) >= 25, (name, kind, "warn/alert")
            assert delta_e(simulate(ok, kind), simulate(warn, kind)) >= 25, (name, kind, "ok/warn")
            assert delta_e(simulate(ok, kind), simulate(alert, kind)) >= 20, (name, kind, "ok/alert")


def test_neighbouring_sleep_stages_stay_apart():
    """The stacked stages (éveil · léger · profond · paradoxal) and the hypnogram's lanes: neighbours apart in
    colour for every reader (the legend names each with its minutes)."""
    for name, t in THEMES:
        for a, b in (("awake", "light"), ("light", "deep"), ("deep", "rem")):
            for kind in (None, *CVD):
                ca, cb = t[f"pf-st-{a}"], t[f"pf-st-{b}"]
                if kind:
                    ca, cb = simulate(ca, kind), simulate(cb, kind)
                assert delta_e(ca, cb) >= 20, (name, kind, a, b)
        assert t["pf-st-rem"] == t["pf-tone-long"]  # paradoxal: Coaching's lavender itself


SANTE_SELECTOR = re.compile(r"pf-sante4|pf-ring|pf-bar\b|pf-bar-est|pf-est-hatch|pf-recup14|pf-card-status|"
                            r"pf-viz\[data-tone|pf-ph\b|pf-tl-seg|pf-hr-zone|pf-health-|pf-dials|pf-phase|pf-row\.is-")
OLD_TOKENS = ("--pf-ok)", "--pf-ok-soft)", "--pf-danger)", "--pf-warn-mark)", "--pf-sleep)")
OLD_LITERALS = ("#f4f6f8", "46 125 50", "#2e7d32", "#0e7a46", "191 42 34", "#c4281c", "120 128 140", "52 120 190",
                "37 45 128", "124 79 200", "96 165 232", "108 116 232", "196 150 255")


def test_santés_state_colours_come_from_the_shared_tokens():
    """No Santé rule reads the old status tokens or literals any more: the states through --pf-state-*, the
    families through --pf-tone-* (forced colours aside); the templates, viz.py and pf-viz.js carry no colour at all."""
    rules = re.findall(r"([^{}]+)\{([^{}]*)\}", CSS)
    sante = [(sel.strip(), body) for sel, body in rules if SANTE_SELECTOR.search(sel)]
    assert len(sante) > 50
    for sel, body in sante:
        for old in OLD_TOKENS:
            assert old not in body, (sel, old)
    low = CSS.lower()
    for literal in OLD_LITERALS:
        assert literal not in low, literal
    for sel in (".pf-ring.is-ok .pf-ring-arc", ".pf-bar.is-ok", ".pf-card-status.is-ok .pf-dot", ".pf-row.is-ok .pf-dot"):
        assert f"{sel} {{ " in CSS and "var(--pf-state-ok)" in CSS.split(f"{sel} {{ ")[1].split("}")[0], sel
    for sel in (".pf-ring.is-danger .pf-ring-arc", ".pf-bar.is-danger", ".pf-card-status.is-danger .pf-dot"):
        assert "var(--pf-state-alert)" in CSS.split(f"{sel} {{ ")[1].split("}")[0], sel
    assert ".pf-viz[data-tone=\"warn\"] .pf-viz-w { color: rgb(var(--pf-state-warn-text)); }" in CSS
    files = [ROOT / "app/services/viz.py", ROOT / "app/static/js/pf-viz.js",
             *sorted((ROOT / "app/templates").glob("sante*.html")), *sorted((ROOT / "app/templates/partials").glob("sante*.html")),
             ROOT / "app/templates/partials/_viz.html", ROOT / "app/templates/partials/heart_rate_zones.html"]
    for f in files:
        text = f.read_text()
        assert not re.search(r"#[0-9a-fA-F]{6}\b|rgb\(\s*\d", text), f
        assert not re.search(r"\b(text|bg|fill|stroke|border)-(green|emerald|red|amber|orange|blue|violet|purple|indigo)-\d", text), f


def test_the_rings_one_family_each():
    """Sommeil in Coaching's lavender, Récupération in its state, Entraînement's 7 days in ink like Coaching's week in
    progress, its second lap (above the usual week) in the teal; the value in ink over all of them."""
    assert ".pf-ring.is-sleep .pf-ring-arc { stroke: rgb(var(--pf-tone-long)); }" in CSS
    assert ".pf-ring-entrainement .pf-ring-arc { stroke: rgb(var(--pf-tone-race)); }" in CSS
    assert ".pf-ring .pf-ring-arc.pf-ring-over { stroke: rgb(var(--pf-tone-easy)); }" in CSS
    for name, t in THEMES:  # the second lap apart from the first: the same pair as before (accent and ink), swapped
        assert contrast(t["pf-tone-easy"], t["pf-tone-race"]) >= 1.8, name
