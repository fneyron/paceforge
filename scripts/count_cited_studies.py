"""Count the published studies the product's rules apply: the public pages' « études publiées » figure.

A study counts when it is a reference of a « Sources » list (docs/coaching.md: the training plan;
docs/sante-estimates.md: Santé) AND its first author and year are written in the app's code
(app/**/*.py), next to the rule it sets. A reference listed in the docs but named nowhere in the code
(background reading) does not count, nor a study the code names without a listed reference.

    python scripts/count_cited_studies.py [--list]

The number goes to app/data/model_stats.json › studies.cited_in_rules; tests/test_public_figures.py
recounts it and fails when the two differ (docs/race-data-maintenance.md › « Chiffres publics »).
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_YEAR = r"((?:19|20)\d\d)([a-z]?)"


def references() -> dict[tuple[str, str], str]:
    """{(surname, year+suffix): 'coaching' | 'sante' | 'both'} from the two documents' « Sources »."""
    refs: dict[tuple[str, str], str] = {}

    def add(key, doc):
        refs[key] = doc if refs.get(key, doc) == doc else "both"

    coaching = (ROOT / "docs/coaching.md").read_text(encoding="utf-8")
    block = coaching[coaching.index("## Sources"):coaching.index("### Ce qui n’a pas d’étude")]
    for entry in re.split(r"\n- ", block)[1:]:
        m = re.match(r"\s*([^,(]+?) [A-ZÀ-Ý]\.[^()]*\(" + _YEAR + r"\)", entry)
        if m:
            add((m.group(1).strip(), m.group(2) + m.group(3)), "coaching")
    sante = (ROOT / "docs/sante-estimates.md").read_text(encoding="utf-8")
    for line in re.findall(r"^- (.+?) — ", sante[sante.index("## Sources"):], re.M):
        m = re.match(r"([^,&]+?)(?:,| et | & | (?=(?:19|20)\d\d))[^0-9]*?" + _YEAR + r"\b", line)
        if m:
            add((m.group(1).strip(), m.group(2) + m.group(3)), "sante")
    return refs


def code_text() -> str:
    """The app's Python, comments joined across lines (a « Name\\n# 2016 » split by a line break still reads)."""
    text = " ".join(p.read_text(encoding="utf-8") for p in sorted((ROOT / "app").rglob("*.py")))
    return re.sub(r"\s*\n\s*#?\s*", " ", text)


def cited_in_rules() -> list[tuple[str, str, str]]:
    """The references whose author and year the code writes: [(surname, year, document)], sorted."""
    code = code_text()
    out = []
    for (name, year), doc in sorted(references().items()):
        y, suffix = year[:4], year[4:]
        # the author, then the year within a few words (« Seiler & Sjursen 2004 », « Morton, Fitz-Clarke et
        # Banister 1990 »); a year with another letter is another paper (Plews 2013a is not Plews 2013b)
        tail = f"{y}(?:{suffix})?(?![0-9a-z])" if suffix else f"{y}(?![0-9a-z])"
        if re.search(rf"\b{re.escape(name)}\b[^0-9;()\[\]]{{0,40}}?{tail}", code):
            out.append((name, year, doc))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    cited, refs = cited_in_rules(), references()
    if a.list:
        for name, year, doc in cited:
            print(f"{name} {year}  ({doc})")
    print(f"{len(cited)} studies cited by the rules ({len(refs)} references in the two documents)")


if __name__ == "__main__":
    main()
