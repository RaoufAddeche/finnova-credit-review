"""The two FinNova resources. Nothing else is read from the API."""

import httpx

from review.config import FINNOVA_API_URL


class FinNovaClient:
    def __init__(self, base_url: str = FINNOVA_API_URL, transport: httpx.BaseTransport | None = None):
        self._http = httpx.Client(base_url=base_url, timeout=10, transport=transport)

    def case(self, case_id: str) -> dict:
        response = self._http.get(f"/api/v1/cases/{case_id}")
        response.raise_for_status()
        return response.json()

    def income_assignments(self, case_id: str) -> list[dict]:
        response = self._http.get(f"/api/v1/cases/{case_id}/income-assignments")
        response.raise_for_status()
        return response.json()
