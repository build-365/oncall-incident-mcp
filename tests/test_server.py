"""The MCP surface, exercised the way a model's client would: through an
in-process MCP client talking to the real server object."""

import pytest
from mcp import Client

import server
from pagerduty_mcp.client import PagerDutyError

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def use_client(monkeypatch, client):
    """Make the server use the mocked-HTTP client instead of reading the env."""
    monkeypatch.setattr(server, "get_client", lambda: client)
    return client


def _text(result):
    return " ".join(block.text for block in result.content if hasattr(block, "text"))


async def test_exposes_exactly_three_described_read_only_tools():
    async with Client(server.mcp) as mcp_client:
        listed = (await mcp_client.list_tools()).tools
    assert sorted(t.name for t in listed) == [
        "get_incident_context",
        "list_open_incidents",
        "who_is_on_call",
    ]
    for tool in listed:
        assert tool.description and len(tool.description) > 100, tool.name
        assert tool.annotations.read_only_hint is True, tool.name
        assert tool.annotations.destructive_hint is False, tool.name


async def test_input_schema_tells_the_model_the_allowed_values():
    async with Client(server.mcp) as mcp_client:
        listed = {t.name: t for t in (await mcp_client.list_tools()).tools}
    schema = listed["list_open_incidents"].model_dump(by_alias=True)["inputSchema"]
    assert schema.get("required", []) == []  # every filter is optional
    urgency = schema["properties"]["urgency"]
    assert {"enum": ["high", "low"], "type": "string"} in urgency["anyOf"]
    assert listed["who_is_on_call"].model_dump(by_alias=True)["inputSchema"]["required"] == [
        "service"
    ]


async def test_successful_call_returns_structured_content(api, use_client):
    api.get("/incidents").respond(json={"incidents": [], "more": False})
    async with Client(server.mcp) as mcp_client:
        result = await mcp_client.call_tool("list_open_incidents", {"urgency": "high"})
    assert result.is_error is False
    assert result.structured_content["count"] == 0
    assert result.structured_content["filters"]["urgency"] == "high"


async def test_input_errors_reach_the_model_as_readable_tool_errors(api, use_client):
    api.get("/services").respond(json={"services": [], "more": False})
    async with Client(server.mcp) as mcp_client:
        result = await mcp_client.call_tool("who_is_on_call", {"service": "Paymnts"})
    assert result.is_error is True
    assert "No service matches 'Paymnts'" in _text(result)


async def test_api_errors_reach_the_model_as_readable_tool_errors(api, use_client):
    api.get("/incidents").respond(401)
    async with Client(server.mcp) as mcp_client:
        result = await mcp_client.call_tool("list_open_incidents", {})
    assert result.is_error is True
    assert "PAGERDUTY_API_TOKEN" in _text(result)


async def test_schema_rejects_a_bad_enum_value_before_our_code_runs(api, use_client):
    route = api.get("/incidents").respond(json={"incidents": []})
    async with Client(server.mcp) as mcp_client:
        result = await mcp_client.call_tool("list_open_incidents", {"urgency": "critical"})
    assert result.is_error is True
    assert not route.called


async def test_unexpected_errors_do_not_leak_details_to_the_model(monkeypatch, use_client):
    def boom(*args, **kwargs):
        raise RuntimeError("stack trace with internal hostname db-7.internal")

    monkeypatch.setattr(server.tools, "get_incident_context", boom)
    async with Client(server.mcp) as mcp_client:
        result = await mcp_client.call_tool("get_incident_context", {"incident": "Q1"})
    assert result.is_error is True
    assert "db-7.internal" not in _text(result)


async def test_missing_token_gives_a_clear_message_instead_of_crashing(monkeypatch):
    monkeypatch.delenv("PAGERDUTY_API_TOKEN", raising=False)
    server.get_client.cache_clear()
    async with Client(server.mcp) as mcp_client:
        tools_listed = (await mcp_client.list_tools()).tools  # server still starts
        result = await mcp_client.call_tool("list_open_incidents", {})
    assert len(tools_listed) == 3
    assert result.is_error is True
    assert "PAGERDUTY_API_TOKEN is not set" in _text(result)


def test_get_client_reads_token_from_env(monkeypatch):
    monkeypatch.setenv("PAGERDUTY_API_TOKEN", "abc")
    server.get_client.cache_clear()
    try:
        assert server.get_client() is server.get_client()  # built once, then cached
    finally:
        server.get_client.cache_clear()


def test_get_client_without_token_raises_pagerduty_error(monkeypatch):
    monkeypatch.delenv("PAGERDUTY_API_TOKEN", raising=False)
    server.get_client.cache_clear()
    with pytest.raises(PagerDutyError, match="PAGERDUTY_API_TOKEN is not set"):
        server.get_client()
