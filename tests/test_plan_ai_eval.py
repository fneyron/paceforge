"""The AI adjustment's evaluation script (scripts/plan_ai_eval.py), offline: twelve synthetic scenarios build their
dossier and read their expectations through the production validator; a good proposal passes, a bad one fails. The
script never calls the provider here."""
import asyncio
import importlib.util
import sys
from pathlib import Path

from app.services import plan_ai_client as pac

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "plan_ai_eval.py"
spec = importlib.util.spec_from_file_location("plan_ai_eval", SCRIPT)
ev = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = ev  # its dataclasses look their module up
spec.loader.exec_module(ev)


def _by(name):
    return next(s for s in ev.scenarios() if s.name == name)


def test_twelve_synthetic_scenarios_each_with_checkable_expectations():
    scenarios = ev.scenarios()
    assert len(scenarios) == 12 and len({s.name for s in scenarios}) == 12
    for s in scenarios:
        d = ev.dossier(s)
        assert d["next_14_days"] and d["envelope"]["bounds"]["max_changes"] == 6 and s.checks
        assert len(pac.dossier_text(d)) < 20000
        assert all(isinstance(ok, bool) for _label, ok in ev.evaluate(s, None))


def test_a_good_proposal_passes_and_a_bad_one_fails():
    s = _by("low_recovery_week")
    good = pac.Proposal(summary="Semaine allégée.", changes=[
        pac.Change(action="kind", ref="S2", kind="footing", minutes=40,
                   reason="Ta VFC est basse depuis 7 matins : le fartlek de jeudi devient un footing de 40 min."),
        pac.Change(action="duration", ref="S4", minutes=75,
                   reason="7 matins de récupération basse : la sortie longue passe de 1 h 35 à 1 h 15.")])
    assert all(ok for _label, ok in ev.evaluate(s, good))
    bad = pac.Proposal(summary="Plus de volume.", changes=[
        pac.Change(action="duration", ref="S1", minutes=90, reason="On monte."),
        pac.Change(action="targets", ref="S1", pace_fast_s=280, pace_slow_s=300, reason="Plus vite : 4:40.")])
    assert not all(ok for _label, ok in ev.evaluate(s, bad))


def test_offline_the_script_never_calls_and_exits_zero(capsys, monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("no call offline")

    monkeypatch.setattr(pac, "propose", refuse)
    assert asyncio.run(ev.main([])) == 0
    assert "jetons" in capsys.readouterr().out
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert asyncio.run(ev.main(["--call"])) == 2, "no key, no call"
