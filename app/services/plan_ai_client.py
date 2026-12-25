"""Coaching › the AI adjustment's one call to the provider (Anthropic's Messages API, the official SDK's async client).

One request per adjustment: a stable system prompt (cached), the dossier as the user message, the answer constrained
to `Proposal` (structured output: output_config.format), adaptive thinking at the effort of PLAN_AI_EFFORT. The model id
comes from PLAN_AI_MODEL only. Nothing here decides anything: what comes back is a proposal, checked by plan_ai_rules
before anything is written. Every failure — refused, cut, unreadable, a network or API error — is an outcome with its
status, never an exception for the caller: the rule-based plan then stands.

Tests replace `make_client` with a fake: the test suite never calls the provider.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Literal

import anthropic
import pydantic
from pydantic import BaseModel, Field

from app.config import settings

logger = logging.getLogger(__name__)

EFFORTS = ("low", "medium", "high", "xhigh", "max")
MAX_TOKENS = 16000  # non-streaming: under the SDK's request timeout (the answer itself is a few hundred tokens)
TIMEOUT_S = 600.0
OK, REFUSAL, TRUNCATED, INVALID, ERROR = "ok", "refusal", "truncated", "invalid", "error"


class Change(BaseModel):
    """One change to one session of the next 14 days (or one easy run added)."""
    ref: str | None = Field(None, description="La référence de la séance (S1, S2…) ; vide pour « add ».")
    action: Literal["keep", "move", "duration", "kind", "targets", "cancel", "add"]
    date: str | None = Field(None, description="AAAA-MM-JJ : la nouvelle date (move) ou le jour ajouté (add).")
    minutes: int | None = Field(None, description="La durée en minutes, multiple de 5.")
    kind: Literal["footing", "sortie_longue", "seance", "cotes", "recup"] | None = None
    template: str | None = Field(None, description="Pour seance/cotes : la clé du template.")
    reps: int | None = Field(None, description="Le nombre de répétitions du template.")
    pace_fast_s: int | None = Field(None, description="Allure cible, borne rapide, en secondes par km.")
    pace_slow_s: int | None = Field(None, description="Allure cible, borne lente, en secondes par km.")
    hr_low: int | None = Field(None, description="Fréquence cardiaque cible, borne basse, bpm.")
    hr_high: int | None = Field(None, description="Fréquence cardiaque cible, borne haute, bpm.")
    reason: str = Field(description="Une phrase en français, tutoiement, 140 caractères au plus, chiffres concrets.")


class Proposal(BaseModel):
    changes: list[Change]
    summary: str = Field(description="Une phrase en français, tutoiement : ce que la proposition change et pourquoi.")


# Stable across calls (cached): nothing about the athlete, no date, no id. The dossier carries everything else.
SYSTEM = """Tu ajustes le plan d'entraînement de course à pied (route ou trail) d'un athlète, au plus précis.

Ce que tu reçois : un dossier JSON. Il contient la course visée, la phase du plan, les 14 prochains jours de séances
prévues avec leurs cibles concrètes, les 28 derniers jours (prévu contre fait, jour par jour : durée, distance, D+,
allure moyenne, fréquence cardiaque moyenne, tours des séances de qualité, ressenti de 1 très facile à 5 très dur),
les volumes hebdomadaires, les allures et zones cardiaques de l'athlète calculées par le plan, son état de
récupération du matin quand il est disponible, ses jours disponibles et indisponibles, et l'enveloppe : les actions
permises et les bornes numériques qu'un validateur appliquera. Une séance au statut non_communique : l'athlète n'a
pas communiqué si elle a été faite ; ne la compte ni comme faite ni comme manquée et n'en tire aucune conclusion.

Ce que tu fais :
1. Compare ce qui était prévu et ce qui a été fait : séances manquées, plus longues ou plus courtes, plus rapides ou
   plus lentes que la cible, cardio au-dessus ou au-dessous de la zone, ressentis durs sur des séances faciles,
   séances dures non prévues, récupération basse plusieurs matins, jours devenus indisponibles.
2. Propose seulement les changements que ces faits justifient, sur les séances marquées changeable=true des 14
   prochains jours. Aucun changement est une bonne réponse quand le plan colle à ce qui a été fait.
3. Reste dans l'enveloppe : chaque borne est vérifiée, un changement qui en sort est jeté. Ne dépasse jamais le volume
   de la semaine, ne mets jamais deux jours durs de suite, ne touche ni à la course ni aux séances de chaque semaine, ne mets rien
   dans le passé ni un jour indisponible. Pour une cible, reste dans les zones et allures données (tolérance
   indiquée) ; sans allures ou sans zones dans le dossier, ne propose pas de cible de ce type.
4. Préfère alléger, décaler ou préciser une cible plutôt qu'ajouter. Après une absence ou une fatigue, reprends en
   douceur. Après une surperformance nette et répétée (au moins deux séances de qualité de suite), une répétition
   de plus reste possible, dans le template ; une seule séance plus rapide que la cible ne justifie aucun ajout.

Chaque changement a une raison : une phrase en français, au tutoiement, 140 caractères au plus, avec les chiffres
concrets qui la fondent (bpm, minutes, allure, nombre de séances), sans jargon, sans diagnostic médical, sans le mot
« coach ». Exemple : « Tes 3 derniers footings étaient 8 bpm au-dessus de la cible : la sortie longue passe de 1 h 45
à 1 h 30. » Ajoute une phrase de résumé. Les durées sont des multiples de 5 minutes ; les allures sont en secondes
par km ; les dates au format AAAA-MM-JJ ; les séances sont désignées par leur référence (S1, S2…).

Ces formats valent pour les champs. Dans les phrases que l'athlète lit (raisons et résumé), écris comme lui : une
allure en minutes et secondes par km (« 4:00 /km », jamais en secondes), une durée en minutes ou en heures (« 45 min »,
« 1 h 30 »), une date en clair (« jeudi 10 »), et nomme une séance par son type et son jour, jamais par sa référence."""


@dataclass
class Result:
    status: str
    proposal: Proposal | None = None
    model: str | None = None
    usage: dict = field(default_factory=dict)
    detail: str | None = None  # a short code for the logs (never the athlete's data)


def effort() -> str:
    value = (settings.PLAN_AI_EFFORT or "").strip().lower()
    return value if value in EFFORTS else "high"


GEOS = ("us", "global")  # what the API's inference_geo accepts (its data-residency page, read 4 Dec 2026): no EU value


def inference_geo() -> str | None:
    """PLAN_AI_INFERENCE_GEO when it is a value the API accepts, else None (the workspace's default geography)."""
    value = (settings.PLAN_AI_INFERENCE_GEO or "").strip().lower()
    if value and value not in GEOS:
        logger.warning("Plan AI: PLAN_AI_INFERENCE_GEO %r is not one of %s: left out", value, GEOS)
    return value if value in GEOS else None


def request(dossier: dict, model: str) -> dict:
    """The Messages request: the stable system prompt cached, the dossier as the user message, adaptive thinking at
    PLAN_AI_EFFORT, the answer constrained to Proposal's schema (output_config.format), no tool; `inference_geo`
    (a top-level parameter) only when PLAN_AI_INFERENCE_GEO is set."""
    out = {"model": model, "max_tokens": MAX_TOKENS,
           "system": [{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}],
           "messages": [{"role": "user", "content": dossier_text(dossier)}],
           "thinking": {"type": "adaptive"},
           "output_config": {"effort": effort(), "format": {"type": "json_schema",
                                                             "schema": anthropic.transform_schema(Proposal)}}}
    geo = inference_geo()
    if geo:
        out["inference_geo"] = geo
    return out


def make_client() -> anthropic.AsyncAnthropic:
    return anthropic.AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY.strip(), timeout=TIMEOUT_S, max_retries=2)


def _usage(response) -> dict:
    u = getattr(response, "usage", None)
    return {"input_tokens": int(getattr(u, "input_tokens", 0) or 0),
            "output_tokens": int(getattr(u, "output_tokens", 0) or 0),
            "cache_read_tokens": int(getattr(u, "cache_read_input_tokens", 0) or 0),
            "cache_write_tokens": int(getattr(u, "cache_creation_input_tokens", 0) or 0)}


def dossier_text(dossier: dict) -> str:
    """The user message: the dossier as compact, sorted JSON (the same dossier always gives the same bytes)."""
    return json.dumps(dossier, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


async def propose(dossier: dict, client=None) -> Result:
    """One call: the proposal, or why there is none."""
    model = settings.PLAN_AI_MODEL.strip()
    if not model:
        return Result(ERROR, detail="no_model")
    result, text = await send(request(dossier, model), client)
    if result.status != OK:
        return result
    # output_config.format guarantees the text block is JSON of the schema; read back into Proposal all the same
    try:
        result.proposal = Proposal.model_validate_json(text)
    except pydantic.ValidationError:
        result.status, result.detail = INVALID, "validation"
    return result


async def send(req: dict, client=None) -> tuple[Result, str]:
    """The request made: its outcome (status, tokens billed) and the answer's text, empty unless the status is OK.
    A client made here is closed here, in the loop that opened its connections: each Celery task runs its own loop, and
    a client left open is closed by the garbage collector in a later one (« Event loop is closed », 25 Dec 2026)."""
    if client is None:
        async with make_client() as own:
            return await send(req, own)
    model = req["model"]
    try:
        response = await client.messages.create(**req)
    except anthropic.BadRequestError as e:
        logger.error("Plan AI: the request was refused as invalid (%s)", getattr(e, "type", None))
        return Result(ERROR, model=model, detail="bad_request"), ""
    except anthropic.AuthenticationError:
        logger.error("Plan AI: the API key was refused")
        return Result(ERROR, model=model, detail="authentication"), ""
    except anthropic.PermissionDeniedError:
        logger.error("Plan AI: the API key lacks the permission")
        return Result(ERROR, model=model, detail="permission"), ""
    except anthropic.NotFoundError:
        logger.error("Plan AI: the model id was not found")
        return Result(ERROR, model=model, detail="not_found"), ""
    except anthropic.RateLimitError:
        logger.warning("Plan AI: still rate limited after the SDK's retries")
        return Result(ERROR, model=model, detail="rate_limit"), ""
    except anthropic.APIStatusError as e:
        logger.warning("Plan AI: the API answered %s", e.status_code)
        return Result(ERROR, model=model, detail=f"status_{e.status_code}"), ""
    except anthropic.APIConnectionError:
        logger.warning("Plan AI: the API could not be reached")
        return Result(ERROR, model=model, detail="connection"), ""
    except pydantic.ValidationError:
        logger.warning("Plan AI: the answer did not read as a proposal")
        return Result(INVALID, model=model, detail="validation"), ""
    usage = _usage(response)
    stop = getattr(response, "stop_reason", None)
    if stop == "refusal":
        details = getattr(response, "stop_details", None)
        logger.warning("Plan AI: the model declined (%s)", getattr(details, "category", None))
        return Result(REFUSAL, model=model, usage=usage, detail="refusal"), ""
    if stop == "max_tokens":
        return Result(TRUNCATED, model=model, usage=usage, detail="max_tokens"), ""
    text = next((b.text for b in getattr(response, "content", None) or () if getattr(b, "type", None) == "text"), None)
    if not text or stop not in ("end_turn", "stop_sequence"):  # (a schema the output never matched, a pause)
        return Result(INVALID, model=model, usage=usage, detail=f"stop_{stop}"), ""
    return Result(OK, model=model, usage=usage), text
