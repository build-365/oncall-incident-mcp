"""The three tools, as plain Python functions.

Nothing in this file knows about MCP. Each function takes a ``PagerDutyClient``
and returns a JSON-serialisable dict, so the logic can be unit-tested without a
server and reused behind another transport.

Design rule for every return value: it is written for a model, not for a human
reading a dashboard. That means compact summaries (not raw API objects), stable
keys, ids next to names so the model can chain calls, and explicit flags such as
``truncated`` or ``unavailable`` instead of silently missing data.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from .client import NotFoundError, PagerDutyClient, PagerDutyError

OPEN_STATUSES = ["triggered", "acknowledged"]
URGENCIES = ("high", "low")

MAX_NAME_LENGTH = 255
MAX_INCIDENT_LIMIT = 100
MAX_ALERTS = 10
MAX_NOTES = 20
MAX_TIMELINE = 25
MAX_CHANGE_EVENTS = 10
MAX_ALERT_DETAILS_CHARS = 1500
MAX_CANDIDATES_IN_ERROR = 10

_ID_SHAPE = re.compile(r"^[A-Z0-9]{5,20}$")
_INCIDENT_REF = re.compile(r"^[A-Z0-9]{1,20}$")

_CONTACT_KINDS = {
    "email_contact_method": "email",
    "phone_contact_method": "phone",
    "sms_contact_method": "sms",
    # push_notification_contact_method is skipped on purpose: a device token
    # is not something a person or an agent can use to reach someone.
}


class ToolInputError(ValueError):
    """The model passed a bad argument. The message tells it how to fix the call."""


# ---------------------------------------------------------------------------
# Tool 1: who is on call
# ---------------------------------------------------------------------------


def who_is_on_call(client: PagerDutyClient, service: str) -> dict[str, Any]:
    """People on call right now for a service, with their contact methods."""
    svc = resolve_service(client, service)
    policy = svc.get("escalation_policy") or {}
    result: dict[str, Any] = {
        "service": {"id": svc["id"], "name": svc.get("name") or svc.get("summary")},
        "escalation_policy": _ref(policy),
        "as_of": _now_iso(),
        "on_call": [],
    }
    if not policy.get("id"):
        result["note"] = "This service has no escalation policy, so nobody is on call for it."
        return result

    # With no since/until, /oncalls answers for "now". earliest=true keeps one
    # entry per (policy, level, user) instead of one per schedule layer.
    entries, truncated = client.paginate(
        "/oncalls",
        "oncalls",
        {"escalation_policy_ids[]": [policy["id"]], "include[]": ["users"], "earliest": "true"},
        max_items=200,
    )
    entries.sort(key=lambda e: e.get("escalation_level") or 0)

    contact_cache: dict[str, tuple[dict[str, list[str]], str | None]] = {}
    seen: set[tuple[int, str]] = set()
    for entry in entries:
        user = entry.get("user") or {}
        user_id = user.get("id")
        level = entry.get("escalation_level") or 0
        if not user_id or (level, user_id) in seen:
            continue
        seen.add((level, user_id))

        if user_id not in contact_cache:  # one lookup per person, not per entry
            contact_cache[user_id] = _contact_methods(client, user)
        contacts, contact_note = contact_cache[user_id]

        first, last = _split_name(user.get("name") or user.get("summary") or "")
        person: dict[str, Any] = {
            "escalation_level": level,
            "first_name": first,
            "last_name": last,
            "user_id": user_id,
            "contact_methods": contacts,
            "schedule": (entry.get("schedule") or {}).get("summary"),  # None = directly on the policy
            "on_call_until": entry.get("end"),  # None = no end (always on call)
        }
        if contact_note:
            person["note"] = contact_note
        result["on_call"].append(person)

    if not result["on_call"]:
        result["note"] = "Nobody is on call for this service right now."
    if truncated:
        result["truncated"] = True
    return result


def resolve_service(client: PagerDutyClient, service: str) -> dict[str, Any]:
    """Turn what the model typed (a service id or a name) into one service.

    Models usually have a name from the user's question ("Payments"), sometimes
    an id from an earlier tool result. Accepting both saves a lookup round trip.
    When the name is ambiguous we do not guess: we return the candidates.
    """
    text = (service or "").strip()
    if not text:
        raise ToolInputError("service is required: pass a service name or a service id.")
    if len(text) > MAX_NAME_LENGTH:
        raise ToolInputError(f"service is too long (max {MAX_NAME_LENGTH} characters).")

    if _ID_SHAPE.match(text):
        try:
            return client.get(f"/services/{text}")["service"]
        except NotFoundError:
            pass  # looked like an id but is not one: fall through to a name search

    matches, _ = client.paginate("/services", "services", {"query": text}, max_items=50)
    if not matches:
        raise ToolInputError(
            f"No service matches '{text}'. Check the spelling, or try a shorter part of the name."
        )
    exact = [s for s in matches if (s.get("name") or "").casefold() == text.casefold()]
    if len(exact) == 1:
        return exact[0]
    if len(matches) == 1:
        return matches[0]

    shown = (exact or matches)[:MAX_CANDIDATES_IN_ERROR]
    listing = "; ".join(f"{s.get('name')} (id {s['id']})" for s in shown)
    more = len(exact or matches) - len(shown)
    suffix = f" and {more} more" if more > 0 else ""
    raise ToolInputError(
        f"'{text}' matches several services: {listing}{suffix}. "
        "Call again with the exact name or the id of the one you mean."
    )


def _contact_methods(
    client: PagerDutyClient, user: dict[str, Any]
) -> tuple[dict[str, list[str]], str | None]:
    """Email / phone / SMS for one user. Best effort: a failure here should not
    hide the fact that we know who is on call."""
    contacts: dict[str, list[str]] = {"email": [], "phone": [], "sms": []}
    note = None
    try:
        methods = client.get(f"/users/{user['id']}/contact_methods").get("contact_methods") or []
    except PagerDutyError as exc:
        methods = []
        note = f"Contact methods could not be loaded: {exc}"

    for method in methods:
        kind = _CONTACT_KINDS.get(method.get("type", ""))
        address = method.get("address")
        if not kind or not address:
            continue
        if kind in ("phone", "sms") and method.get("country_code"):
            address = f"+{method['country_code']} {address}"
        if address not in contacts[kind]:
            contacts[kind].append(address)

    # The login email is the fallback if no email contact method came back.
    if not contacts["email"] and user.get("email"):
        contacts["email"].append(user["email"])
    return contacts, note


# ---------------------------------------------------------------------------
# Tool 2: open incidents
# ---------------------------------------------------------------------------


def list_open_incidents(
    client: PagerDutyClient,
    service: str | None = None,
    urgency: str | None = None,
    limit: int = 25,
) -> dict[str, Any]:
    """Open (triggered or acknowledged) incidents, newest first."""
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_INCIDENT_LIMIT:
        raise ToolInputError(f"limit must be a whole number from 1 to {MAX_INCIDENT_LIMIT}.")
    if urgency is not None:
        urgency = urgency.strip().lower()
        if urgency not in URGENCIES:
            raise ToolInputError("urgency must be 'high' or 'low' (or left out for both).")

    params: dict[str, Any] = {
        "statuses[]": OPEN_STATUSES,
        "sort_by": "created_at:desc",
        # Without this the API only looks back one month, and an incident that
        # has been open for six weeks would silently disappear.
        "date_range": "all",
    }
    result: dict[str, Any] = {"filters": {"service": None, "urgency": urgency}}
    if service is not None and service.strip():
        svc = resolve_service(client, service)
        params["service_ids[]"] = [svc["id"]]
        result["filters"]["service"] = {"id": svc["id"], "name": svc.get("name")}
    if urgency:
        params["urgencies[]"] = [urgency]

    incidents, truncated = client.paginate("/incidents", "incidents", params, max_items=limit)
    summaries = [_incident_summary(i) for i in incidents]
    result.update(
        count=len(summaries),
        truncated=truncated,
        acknowledged_count=sum(1 for s in summaries if s["acknowledged"]),
        unacknowledged_count=sum(1 for s in summaries if not s["acknowledged"]),
        incidents=summaries,
    )
    if truncated:
        result["note"] = (
            f"Showing the {limit} newest open incidents; there are more. "
            "Narrow by service or urgency, or raise limit (max 100)."
        )
    return result


def _incident_summary(incident: dict[str, Any]) -> dict[str, Any]:
    acks = incident.get("acknowledgements") or []
    return {
        "id": incident.get("id"),
        "number": incident.get("incident_number"),
        "title": incident.get("title") or incident.get("summary"),
        "status": incident.get("status"),
        "urgency": incident.get("urgency"),
        "priority": (incident.get("priority") or {}).get("summary"),
        "created_at": incident.get("created_at"),
        "service": _ref(incident.get("service")),
        # The assignment's example question is "has anyone acknowledged them?",
        # so that answer is a plain boolean plus who and when.
        "acknowledged": incident.get("status") == "acknowledged" or bool(acks),
        "acknowledged_by": [
            {"name": (a.get("acknowledger") or {}).get("summary"), "at": a.get("at")} for a in acks
        ],
        "assigned_to": [
            (a.get("assignee") or {}).get("summary") for a in incident.get("assignments") or []
        ],
        "url": incident.get("html_url"),
    }


# ---------------------------------------------------------------------------
# Tool 3: incident context
# ---------------------------------------------------------------------------


def get_incident_context(client: PagerDutyClient, incident: str) -> dict[str, Any]:
    """Everything needed to start investigating one incident, in one call."""
    ref = _incident_ref(incident)
    try:
        inc = client.get(f"/incidents/{ref}")["incident"]
    except NotFoundError:
        raise ToolInputError(
            f"No incident found for '{ref}'. Use list_open_incidents to find a valid id or number."
        ) from None

    incident_id = inc.get("id") or ref  # sub-resources need the id, not the number
    summary = _incident_summary(inc)
    summary.update(
        description=inc.get("description"),
        escalation_policy=_ref(inc.get("escalation_policy")),
        teams=[t.get("summary") for t in inc.get("teams") or []],
        last_status_change_at=inc.get("last_status_change_at"),
        last_status_change_by=(inc.get("last_status_change_by") or {}).get("summary"),
        alert_counts=inc.get("alert_counts"),
    )
    result: dict[str, Any] = {"incident": summary, "unavailable": []}

    # The incident itself is required. The four sections below are best effort:
    # each one is fetched on its own, and if one fails we still return the rest
    # and say which part is missing. Half an answer with a clear gap beats no
    # answer in the middle of an incident.
    def section(name: str, fetch) -> list[dict[str, Any]]:
        try:
            return fetch()
        except PagerDutyError as exc:
            result["unavailable"].append(f"{name}: {exc}")
            return []

    result["alerts"] = section("alerts", lambda: _alerts(client, incident_id))
    result["notes"] = section("notes", lambda: _notes(client, incident_id))
    result["timeline"] = section("timeline", lambda: _timeline(client, incident_id))
    result["related_changes"] = section(
        "related_changes", lambda: _related_changes(client, incident_id)
    )
    return result


def _incident_ref(incident: Any) -> str:
    text = str(incident if incident is not None else "").strip().lstrip("#").upper()
    if not text:
        raise ToolInputError("incident is required: pass an incident id (like Q1ABC2DEF3) or number.")
    if not _INCIDENT_REF.match(text):
        raise ToolInputError(
            "incident must be an incident id (letters and digits, like Q1ABC2DEF3) "
            "or an incident number (like 1234)."
        )
    return text


def _alerts(client: PagerDutyClient, incident_id: str) -> list[dict[str, Any]]:
    page = client.get(
        f"/incidents/{incident_id}/alerts", {"limit": MAX_ALERTS, "sort_by": "created_at:desc"}
    )
    alerts = []
    for alert in page.get("alerts") or []:
        body = alert.get("body") or {}
        cef = body.get("cef_details") or {}
        alerts.append(
            {
                "id": alert.get("id"),
                "summary": alert.get("summary"),
                "status": alert.get("status"),
                "severity": alert.get("severity"),
                "created_at": alert.get("created_at"),
                "source": cef.get("source_origin") or cef.get("source_component"),
                # Monitoring payloads can be huge. Cap them so one alert cannot
                # eat the model's context window.
                "details": _truncate(body.get("details") or cef.get("details")),
            }
        )
    return alerts


def _notes(client: PagerDutyClient, incident_id: str) -> list[dict[str, Any]]:
    notes = client.get(f"/incidents/{incident_id}/notes").get("notes") or []
    return [
        {
            "at": n.get("created_at"),
            "by": (n.get("user") or {}).get("summary"),
            "content": _truncate(n.get("content")),
        }
        for n in notes[-MAX_NOTES:]
    ]


def _timeline(client: PagerDutyClient, incident_id: str) -> list[dict[str, Any]]:
    # is_overview=true asks PagerDuty for the important entries only (trigger,
    # acknowledge, escalate, reassign, resolve) rather than every notification.
    page = client.get(
        f"/incidents/{incident_id}/log_entries", {"is_overview": "true", "limit": MAX_TIMELINE}
    )
    entries = [
        {
            "at": e.get("created_at"),
            "type": (e.get("type") or "").removesuffix("_log_entry"),
            "summary": e.get("summary"),
            "by": (e.get("agent") or {}).get("summary"),
        }
        for e in page.get("log_entries") or []
    ]
    entries.sort(key=lambda e: e["at"] or "")  # oldest first reads like a story
    return entries


def _related_changes(client: PagerDutyClient, incident_id: str) -> list[dict[str, Any]]:
    page = client.get(
        f"/incidents/{incident_id}/related_change_events", {"limit": MAX_CHANGE_EVENTS}
    )
    return [
        {
            "at": c.get("timestamp"),
            "summary": c.get("summary"),
            "source": c.get("source"),
            "services": [s.get("summary") for s in c.get("services") or []],
            "links": [link.get("href") for link in c.get("links") or [] if link.get("href")],
        }
        for c in page.get("change_events") or []
    ]


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _ref(obj: dict[str, Any] | None) -> dict[str, Any] | None:
    """PagerDuty references carry the display name in `summary`."""
    if not obj or not obj.get("id"):
        return None
    return {"id": obj["id"], "name": obj.get("name") or obj.get("summary")}


def _split_name(full_name: str) -> tuple[str, str]:
    """PagerDuty stores one `name` field. Split on the first space: imperfect
    for some names, and stated as an assumption in the README."""
    first, _, last = full_name.strip().partition(" ")
    return first, last.strip()


def _truncate(value: Any, limit: int = MAX_ALERT_DETAILS_CHARS) -> Any:
    if value is None:
        return None
    text = value if isinstance(value, str) else json.dumps(value, default=str, sort_keys=True)
    if len(text) <= limit:
        return value if isinstance(value, str) else text
    return text[:limit] + f"... [truncated, {len(text) - limit} more characters]"


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
