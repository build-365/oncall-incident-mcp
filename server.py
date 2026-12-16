"""PagerDuty MCP server: three read-only tools for on-call and incident questions.

Run:   PAGERDUTY_API_TOKEN=<token> python server.py
Test:  npx @modelcontextprotocol/inspector -e PAGERDUTY_API_TOKEN=<token> python server.py

This file is only the MCP wiring. The logic lives in ``pagerduty_mcp/tools.py``
and the HTTP concerns in ``pagerduty_mcp/client.py``.

(The skeleton called this file mcp.py. It is renamed because a file named
mcp.py shadows the ``mcp`` package it imports.)
"""

from __future__ import annotations

import logging
import os
import sys
import time
from functools import lru_cache
from typing import Any, Callable, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from pagerduty_mcp import tools
from pagerduty_mcp.client import BASE_URL, PagerDutyClient, PagerDutyError

# stdout carries the MCP protocol on the stdio transport, so logs go to stderr.
logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(asctime)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per tool call is enough
log = logging.getLogger("pagerduty_mcp")

mcp = MCPServer(
    "pagerduty",
    instructions=(
        "Read-only PagerDuty tools for on-call and incident questions. "
        "Typical flow: list_open_incidents to see what is on fire, get_incident_context "
        "for one incident, who_is_on_call for the service it belongs to. "
        "Services can be passed by name or id. All times are UTC (ISO 8601). "
        "These tools never change anything in PagerDuty."
    ),
)

# Hints for the MCP client: safe to call without asking the user each time.
READ_ONLY = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=True
)


@lru_cache(maxsize=1)
def get_client() -> PagerDutyClient:
    """Build the API client on first use, not at import time.

    The skeleton read the token at import, so a missing token crashed the server
    before the MCP client could even list tools. This way the server starts, and
    a tool call returns a clear message instead.
    """
    token = os.environ.get("PAGERDUTY_API_TOKEN", "").strip()
    if not token:
        raise PagerDutyError(
            "PAGERDUTY_API_TOKEN is not set. Set it in the environment of the MCP server "
            "process and restart the server."
        )
    return PagerDutyClient(token, base_url=os.environ.get("PAGERDUTY_API_URL", BASE_URL))


def _call(name: str, fn: Callable[..., dict[str, Any]], *args: Any, **kwargs: Any) -> dict[str, Any]:
    """Run one tool function and translate failures for the model.

    Expected failures (bad input, API errors) become ToolError, whose message
    the model sees, so it can fix the call or tell the user. Anything else is a
    bug: the SDK shows the model a generic error and the details stay in our log.
    """
    started = time.monotonic()
    outcome = "ok"
    try:
        return fn(get_client(), *args, **kwargs)
    except (tools.ToolInputError, PagerDutyError) as exc:
        outcome = f"error: {exc}"
        raise ToolError(str(exc)) from exc
    except Exception:
        outcome = "unexpected error"
        log.exception("tool=%s crashed", name)
        raise
    finally:
        log.info("tool=%s duration_ms=%d outcome=%s", name, (time.monotonic() - started) * 1000, outcome)


@mcp.tool(annotations=READ_ONLY)
def who_is_on_call(service: str) -> dict[str, Any]:
    """Find who is on call RIGHT NOW for a PagerDuty service, and how to reach them.

    Use for questions like "Who's on call for the Payments service?" or
    "Who do I page about checkout?".

    Args:
        service: Service name (for example "Payments") or service id (for example
            "PABC123"). Names are matched case-insensitively; a unique partial
            name works. If several services match, the error lists them with ids.

    Returns the service, its escalation policy, and `on_call`: one entry per
    person, ordered by escalation level (level 1 is paged first). Each entry has
    first_name, last_name, user_id, contact_methods {email, phone, sms},
    the schedule they are on call through, and on_call_until (null = no end).
    An empty `on_call` list means nobody is on call; `note` explains why.
    """
    return _call("who_is_on_call", tools.who_is_on_call, service)


@mcp.tool(annotations=READ_ONLY)
def list_open_incidents(
    service: str | None = None,
    urgency: Literal["high", "low"] | None = None,
    limit: int = 25,
) -> dict[str, Any]:
    """List open PagerDuty incidents (status triggered or acknowledged), newest first.

    Use for questions like "Are there any open high-urgency incidents, and has
    anyone acknowledged them?" or "What is broken in Payments right now?".

    Args:
        service: Optional service name or id to filter by. Leave out for all services.
        urgency: Optional "high" or "low". Leave out for both.
        limit: Maximum incidents to return, 1 to 100 (default 25).

    Returns count, acknowledged_count, unacknowledged_count, `truncated` (true
    means more open incidents exist than were returned) and `incidents`. Each
    incident has id, number, title, status, urgency, priority, created_at,
    service, acknowledged (true/false), acknowledged_by [{name, at}],
    assigned_to and url. Resolved incidents are never included.
    Pass an incident's id to get_incident_context for details.
    """
    return _call("list_open_incidents", tools.list_open_incidents, service, urgency, limit)


@mcp.tool(annotations=READ_ONLY)
def get_incident_context(incident: str) -> dict[str, Any]:
    """Get what an engineer needs to start investigating one PagerDuty incident.

    Use after list_open_incidents, or when the user names an incident.

    Args:
        incident: Incident id (for example "Q1ABC2DEF3") or incident number
            (for example "1234").

    Returns `incident` (title, status, urgency, priority, service, escalation
    policy, who acknowledged it, who it is assigned to, url), `alerts` (the 10
    latest, with the monitoring payload capped in size), `notes` (what
    responders wrote), `timeline` (key events, oldest first) and
    `related_changes` (recent deploys or config changes PagerDuty links to this
    incident, often the cause). If a section could not be loaded it is an empty
    list and `unavailable` says which one and why: do not read that as "none".
    """
    return _call("get_incident_context", tools.get_incident_context, incident)


if __name__ == "__main__":
    # stdio by default (what Claude Desktop, Claude Code and the Inspector launch).
    # MCP_TRANSPORT=streamable-http serves over HTTP instead.
    mcp.run(transport=os.environ.get("MCP_TRANSPORT", "stdio"))  # type: ignore[arg-type]
