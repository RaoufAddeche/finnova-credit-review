"""Extraction benchmark: each model against the hand-keyed reference transcriptions.

    python -m review.evaluate gpt-5.4-mini gpt-4.1-mini ...

Scores every field the reference fills in, and counts as an error any field
the model fills in that the reference leaves empty (an invented value is worse
than a missing one). The extraction is the only non-deterministic step of the
pipeline, so this is the number that decides which model ships.
"""

import json
import sys
from concurrent.futures import ThreadPoolExecutor

from review.config import DOCUMENTS_DIR
from review.extraction.mock import FIXTURES
from review.extraction.openai_provider import OpenAIProvider

SCALARS = [
    "issuer",
    "holder_name",
    "period_start",
    "period_end",
    "issued_at",
    "effective_from",
    "iban",
    "recurring_net_eur",
    "one_off_bonus_eur",
    "net_paid_eur",
    "rent_eur",
    "previous_rent_eur",
]


def norm(value):
    if isinstance(value, str):
        return value.replace(" ", "").lower()
    return value


def compare(expected: dict, got: dict) -> list[str]:
    """Returns the list of mismatching fields (empty = perfect)."""
    errors = []
    for field in SCALARS:
        want, have = expected.get(field), got.get(field)
        if want is None and have in (None, 0, 0.0, ""):
            continue
        if norm(want) != norm(have):
            errors.append(f"{field}: attendu {want!r}, lu {have!r}")
    want_lines = sorted((line["amount_eur"], norm(line["label"])) for line in expected["other_lines"])
    have_lines = sorted((line["amount_eur"], norm(line["label"])) for line in got["other_lines"])
    if [a for a, _ in want_lines] != [a for a, _ in have_lines]:
        errors.append(f"other_lines: attendu {want_lines}, lu {have_lines}")
    return errors


def run(model: str) -> dict:
    reference = json.loads(FIXTURES.read_text(encoding="utf-8"))
    provider = OpenAIProvider(model)
    fields = sum(sum(1 for f in SCALARS if ref.get(f) is not None) + 1 for ref in reference.values())
    errors, seconds, tokens_in, tokens_out = {}, [], 0, 0
    for filename, ref in reference.items():
        got = provider.extract(DOCUMENTS_DIR / filename).model_dump()
        errs = compare(ref, got)
        if errs:
            errors[filename] = errs
        seconds.append(provider.last_usage["seconds"])
        tokens_in += provider.last_usage["input_tokens"]
        tokens_out += provider.last_usage["output_tokens"]
    wrong = sum(len(e) for e in errors.values())
    return {
        "model": model,
        "field_accuracy": round(1 - wrong / fields, 3),
        "perfect_documents": f"{len(reference) - len(errors)}/{len(reference)}",
        "avg_seconds": round(sum(seconds) / len(seconds), 1),
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "errors": errors,
    }


if __name__ == "__main__":
    models = sys.argv[1:] or ["gpt-5.4-mini"]
    with ThreadPoolExecutor(max_workers=len(models)) as pool:
        results = list(pool.map(run, models))
    for r in results:
        print(json.dumps(r, ensure_ascii=False, indent=2))
