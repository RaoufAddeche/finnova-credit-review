import json

import httpx
import pytest

from review.client import FinNovaClient
from review.config import ROOT
from review.extraction.mock import MockProvider
from review.pipeline import review_case

DB = json.loads((ROOT / "case" / "data" / "cases.json").read_text(encoding="utf-8"))["cases"]


def _fake_api(request: httpx.Request) -> httpx.Response:
    """Serves the two FinNova resources from cases.json, exactly as case/api does."""
    parts = request.url.path.strip("/").split("/")  # api / v1 / cases / {id} [/ income-assignments]
    case = DB.get(parts[3])
    if case is None:
        return httpx.Response(404)
    if len(parts) == 5:
        return httpx.Response(200, json=case["income_assignments"])
    return httpx.Response(200, json={k: v for k, v in case.items() if k != "income_assignments"})


@pytest.fixture(scope="session")
def client():
    return FinNovaClient(base_url="http://finnova.test", transport=httpx.MockTransport(_fake_api))


@pytest.fixture(scope="session")
def review(client):
    cache = {}

    def _review(case_id):
        if case_id not in cache:
            cache[case_id] = review_case(case_id, client=client, provider=MockProvider())
        return cache[case_id]

    return _review
