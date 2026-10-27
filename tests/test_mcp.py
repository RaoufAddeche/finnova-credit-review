"""The MCP server: what an AI agent can read, and that it cannot write."""

import asyncio
import json

import pytest
from mcp import Client
from mcp.server.mcpserver.exceptions import ToolError

from review import mcp_server
from review.extraction.mock import MockProvider

WRITE_WORDS = ("decision", "decide", "record", "update", "delete", "set", "write", "save", "approve", "reject")


@pytest.fixture(autouse=True)
def offline(client, monkeypatch):
    monkeypatch.setattr(mcp_server, "_client", lambda: client)
    monkeypatch.setattr(mcp_server, "_provider", lambda: MockProvider())
    for cached in (mcp_server._case, mcp_server._review):
        cached.cache_clear()
    yield
    for cached in (mcp_server._case, mcp_server._review):
        cached.cache_clear()


def test_list_cases_reports_both_cases():
    cases = {c["case_id"]: c for c in mcp_server.list_cases()}
    assert set(cases) == {"CR-101", "CR-202"}
    assert cases["CR-202"]["budget_status"] == "conditional"
    assert cases["CR-202"]["reviewed_remaining_living_eur"] == 1860
    assert cases["CR-101"]["applicants"] and cases["CR-101"]["loan_term_months"] > 0


def test_review_case_groups_findings_by_kind():
    review = mcp_server.review_case("CR-202")
    assert review["budget"]["status"] == "conditional"
    assert set(review["findings"]) == {"fact", "contradiction", "hypothesis"}
    assert all(f["kind"] == kind for kind, items in review["findings"].items() for f in items)


def test_get_findings_filters_by_kind_and_severity():
    everything = mcp_server.get_findings("CR-202")
    contradictions = mcp_server.get_findings("CR-202", kind="contradiction")
    critical = mcp_server.get_findings("CR-202", min_severity="critical")
    warning_and_up = mcp_server.get_findings("CR-202", min_severity="warning")

    assert contradictions and all(f["kind"] == "contradiction" for f in contradictions)
    assert critical and all(f["severity"] == "critical" for f in critical)
    assert {f["severity"] for f in warning_and_up} <= {"warning", "critical"}
    assert len(critical) <= len(warning_and_up) <= len(everything)


def test_unknown_case_names_the_valid_ids():
    with pytest.raises(ToolError) as error:
        mcp_server.get_findings("CR-999")
    assert "CR-101" in str(error.value) and "CR-202" in str(error.value)


def test_no_tool_can_write():
    tools = asyncio.run(mcp_server.mcp.list_tools())
    assert {t.name for t in tools} == {
        "list_cases",
        "review_case",
        "get_findings",
        "get_budget_scenarios",
        "get_income_reconciliation",
    }
    for tool in tools:
        assert not any(word in tool.name.lower() for word in WRITE_WORDS), tool.name
        assert tool.annotations.read_only_hint is True


def test_through_an_mcp_client_session():
    async def session():
        async with Client(mcp_server.mcp) as client:
            tools = await client.list_tools()
            ok = await client.call_tool("get_budget_scenarios", {"case_id": "CR-202"})
            unknown = await client.call_tool("review_case", {"case_id": "CR-999"})
            return tools, ok, unknown

    tools, ok, unknown = asyncio.run(session())
    assert len(tools.tools) == 5
    assert not ok.is_error and json.loads(ok.content[0].text)["budget_status"] == "conditional"
    assert unknown.is_error and "CR-101, CR-202" in unknown.content[0].text
