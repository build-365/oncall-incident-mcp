"""End to end over the real transport: launch `python server.py` as a
subprocess, talk MCP over stdio, with the server pointed at a local fake API.

This is the path Claude Desktop, Claude Code or the MCP Inspector use, so it
catches wiring problems the in-process tests cannot (stdout pollution, startup
crashes, environment handling)."""

import os
import sys
from pathlib import Path

import pytest
from mcp import Client, StdioServerParameters

from tests.fake_pagerduty import serve

pytestmark = pytest.mark.anyio
ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def anyio_backend():
    return "asyncio"


def _server(env_overrides):
    env = {k: v for k, v in os.environ.items() if k != "PAGERDUTY_API_TOKEN"}
    env.update(env_overrides)
    return StdioServerParameters(command=sys.executable, args=[str(ROOT / "server.py")], env=env, cwd=ROOT)


async def test_three_tool_flow_over_stdio():
    with serve() as base_url:
        params = _server({"PAGERDUTY_API_TOKEN": "fake-token", "PAGERDUTY_API_URL": base_url})
        async with Client(params) as mcp_client:
            assert len((await mcp_client.list_tools()).tools) == 3

            listing = (
                await mcp_client.call_tool("list_open_incidents", {"urgency": "high"})
            ).structured_content
            assert [i["number"] for i in listing["incidents"]] == [4203, 4202]
            assert listing["acknowledged_count"] == 1 and listing["unacknowledged_count"] == 1

            context = (
                await mcp_client.call_tool("get_incident_context", {"incident": "4203"})
            ).structured_content
            assert context["incident"]["id"] == "QINC0003"
            assert context["unavailable"] == []
            assert "Deploy checkout-api" in context["related_changes"][0]["summary"]

            on_call = (
                await mcp_client.call_tool("who_is_on_call", {"service": "payments"})
            ).structured_content
            assert [p["first_name"] for p in on_call["on_call"]] == ["Maya", "Dev"]
            assert on_call["on_call"][0]["contact_methods"]["sms"] == ["+1 5550101"]

            ambiguous = await mcp_client.call_tool("who_is_on_call", {"service": "pay"})
            assert ambiguous.is_error is True
            assert "matches several services" in ambiguous.content[0].text


async def test_server_starts_without_a_token_and_explains():
    async with Client(_server({})) as mcp_client:
        assert len((await mcp_client.list_tools()).tools) == 3
        result = await mcp_client.call_tool("list_open_incidents", {})
    assert result.is_error is True
    assert "PAGERDUTY_API_TOKEN is not set" in result.content[0].text
