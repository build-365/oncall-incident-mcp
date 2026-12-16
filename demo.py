"""Scripted demo: the tool calls an LLM would make, in order, against the real server.

It launches `python server.py` as a subprocess and talks MCP over stdio, exactly
like Claude Desktop or the MCP Inspector would. No LLM is needed, so the demo is
repeatable.

    PAGERDUTY_API_TOKEN=<token> python demo.py            # live PagerDuty account
    python demo.py --offline                               # local fake API, no token
    python demo.py --service "Payments" --raw              # pick the service, show raw JSON
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from contextlib import nullcontext
from pathlib import Path

from mcp import Client, StdioServerParameters

ROOT = Path(__file__).resolve().parent


def heading(text: str) -> None:
    print(f"\n{'=' * 78}\n{text}\n{'=' * 78}")


def show_call(name: str, args: dict) -> None:
    print(f"-> tool call: {name}({json.dumps(args)})")


async def call(client: Client, name: str, args: dict, raw: bool) -> dict | None:
    show_call(name, args)
    result = await client.call_tool(name, args)
    if result.is_error:
        print(f"<- tool error (this is what the model reads): {result.content[0].text}")
        return None
    if raw:
        print(json.dumps(result.structured_content, indent=2))
    return result.structured_content


async def run(service: str | None, raw: bool, env: dict[str, str]) -> int:
    params = StdioServerParameters(command=sys.executable, args=[str(ROOT / "server.py")], env=env, cwd=ROOT)
    async with Client(params) as client:
        heading("What the model sees: the tool list")
        for tool in (await client.list_tools()).tools:
            print(f"- {tool.name}: {tool.description.strip().splitlines()[0]}")

        heading('Q1: "Are there any open high-urgency incidents, and has anyone acknowledged them?"')
        listing = await call(client, "list_open_incidents", {"urgency": "high"}, raw)
        if listing is None:
            return 1
        print(
            f"<- {listing['count']} open high-urgency incident(s): "
            f"{listing['acknowledged_count']} acknowledged, "
            f"{listing['unacknowledged_count']} not acknowledged"
            + (" (list truncated)" if listing["truncated"] else "")
        )
        for inc in listing["incidents"]:
            who = ", ".join(a["name"] or "?" for a in inc["acknowledged_by"]) or "nobody yet"
            print(f"   #{inc['number']} [{inc['status']}] {inc['title']}")
            print(f"      service: {(inc['service'] or {}).get('name')} | acknowledged by: {who}")

        first = listing["incidents"][0] if listing["incidents"] else None
        if first:
            heading(f"Q2: \"What do I need to know to start on incident #{first['number']}?\"")
            context = await call(client, "get_incident_context", {"incident": first["id"]}, raw)
            if context:
                inc = context["incident"]
                print(f"<- {inc['title']} | {inc['status']} | urgency {inc['urgency']} | priority {inc['priority']}")
                print(f"   assigned to: {', '.join(n or '?' for n in inc['assigned_to']) or 'nobody'}")
                for label, key, field in (
                    ("alerts", "alerts", "summary"),
                    ("notes", "notes", "content"),
                    ("timeline", "timeline", "summary"),
                    ("related changes", "related_changes", "summary"),
                ):
                    rows = context[key]
                    print(f"   {label} ({len(rows)}):")
                    for row in rows[:3]:
                        print(f"      - {row.get('at') or row.get('created_at') or ''} {row.get(field)}")
                for gap in context["unavailable"]:
                    print(f"   UNAVAILABLE {gap}")
        else:
            print("\n(No open high-urgency incidents right now, so there is no incident to drill into.)")

        target = service or ((first or {}).get("service") or {}).get("id")
        if not target:
            print("\nNo service to look up. Pass one with --service \"<name>\".")
            return 0
        label = service or first["service"]["name"]
        heading(f'Q3: "Who\'s on call for the {label} service right now?"')
        on_call = await call(client, "who_is_on_call", {"service": target}, raw)
        if on_call:
            print(f"<- service {on_call['service']['name']} | policy {(on_call['escalation_policy'] or {}).get('name')}")
            for person in on_call["on_call"]:
                contacts = person["contact_methods"]
                print(
                    f"   level {person['escalation_level']}: {person['first_name']} {person['last_name']}"
                    f" | email {contacts['email']} | phone {contacts['phone']} | sms {contacts['sms']}"
                )
            if on_call.get("note"):
                print(f"   note: {on_call['note']}")

        heading("Error path: a service name that does not exist")
        await call(client, "who_is_on_call", {"service": "no-such-service-zzz"}, raw)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--offline", action="store_true", help="use a local fake API with made-up data (no token needed)")
    parser.add_argument("--service", help="service name or id for the on-call question (default: the first incident's service)")
    parser.add_argument("--raw", action="store_true", help="also print the raw JSON each tool returns")
    args = parser.parse_args()

    env = dict(os.environ)
    if args.offline:
        from tests.fake_pagerduty import serve

        fake_api = serve()
    else:
        fake_api = nullcontext()
        if not env.get("PAGERDUTY_API_TOKEN"):
            print("Set PAGERDUTY_API_TOKEN first, or run with --offline.", file=sys.stderr)
            return 2

    with fake_api as base_url:
        if base_url:
            env.update(PAGERDUTY_API_URL=base_url, PAGERDUTY_API_TOKEN="offline-demo")
            print(f"(offline mode: fake PagerDuty API at {base_url}, made-up data)")
        return asyncio.run(run(args.service, args.raw, env))


if __name__ == "__main__":
    sys.exit(main())
