"""CLI: python -m review CR-101 [CR-202 ...] — writes out/<case>.json and prints the agent format."""

import json
import sys
from pathlib import Path

from review.config import CASE_IDS, ROOT
from review.pipeline import review_case

out = ROOT / "out"
out.mkdir(exist_ok=True)
for case_id in sys.argv[1:] or CASE_IDS:
    review = review_case(case_id)
    (out / f"{case_id}.json").write_text(review.model_dump_json(indent=2), encoding="utf-8")
    (out / f"{case_id}.agent.json").write_text(json.dumps(review.to_agent_format(), ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(review.to_agent_format(), ensure_ascii=False, indent=2))
