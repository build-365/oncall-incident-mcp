"""Tool logic against a mocked PagerDuty API."""

import httpx
import pytest

from pagerduty_mcp import tools
from pagerduty_mcp.tools import ToolInputError

POLICY = {"id": "PPOL1", "type": "escalation_policy_reference", "summary": "Payments EP"}
PAYMENTS = {"id": "PSVC1", "name": "Payments", "escalation_policy": POLICY}
PAYMENTS_API = {"id": "PSVC2", "name": "Payments API", "escalation_policy": POLICY}


def user(uid, name, email=None):
    return {"id": uid, "name": name, "summary": name, "email": email}


def oncall(level, u, schedule="Primary", end="2026-12-17T17:00:00Z"):
    return {
        "escalation_policy": POLICY,
        "escalation_level": level,
        "schedule": {"id": "PSCH1", "summary": schedule} if schedule else None,
        "user": u,
        "start": "2026-12-16T17:00:00Z" if end else None,
        "end": end,
    }


def mock_service_search(api, services):
    return api.get("/services").respond(json={"services": services, "more": False})


def mock_contacts(api, uid, methods):
    return api.get(f"/users/{uid}/contact_methods").respond(json={"contact_methods": methods})


ALICE_METHODS = [
    {"type": "email_contact_method", "address": "alice@example.com"},
    {"type": "phone_contact_method", "address": "5550100", "country_code": 1},
    {"type": "sms_contact_method", "address": "5550100", "country_code": 1},
    {"type": "push_notification_contact_method", "address": "device-token-abc"},
]


# ===========================================================================
# resolve_service
# ===========================================================================


def test_resolve_service_by_exact_name_is_case_insensitive(api, client):
    mock_service_search(api, [PAYMENTS_API, PAYMENTS])
    assert tools.resolve_service(client, "payments")["id"] == "PSVC1"


def test_resolve_service_single_partial_match_wins(api, client):
    route = mock_service_search(api, [PAYMENTS_API])
    assert tools.resolve_service(client, "  Payments ")["id"] == "PSVC2"
    assert route.calls.last.request.url.params["query"] == "Payments"


def test_resolve_service_ambiguous_name_lists_candidates_with_ids(api, client):
    mock_service_search(api, [PAYMENTS_API, {"id": "PSVC3", "name": "Payments Worker"}])
    with pytest.raises(ToolInputError) as err:
        tools.resolve_service(client, "Payments")
    message = str(err.value)
    assert "Payments API (id PSVC2)" in message
    assert "Payments Worker (id PSVC3)" in message
    assert "exact name or the id" in message


def test_resolve_service_no_match_says_what_to_try(api, client):
    mock_service_search(api, [])
    with pytest.raises(ToolInputError, match="No service matches 'Paymnts'"):
        tools.resolve_service(client, "Paymnts")


def test_resolve_service_by_id_skips_the_search(api, client):
    by_id = api.get("/services/PSVC1").respond(json={"service": PAYMENTS})
    search = mock_service_search(api, [])
    assert tools.resolve_service(client, "PSVC1")["name"] == "Payments"
    assert by_id.called and not search.called


def test_resolve_service_id_shaped_name_falls_back_to_search(api, client):
    # "BILLING" looks like an id. A 404 on the id lookup must not be the answer.
    api.get("/services/BILLING").respond(404, json={"error": {"message": "Not Found"}})
    mock_service_search(api, [{"id": "PSVC9", "name": "Billing", "escalation_policy": POLICY}])
    assert tools.resolve_service(client, "BILLING")["id"] == "PSVC9"


@pytest.mark.parametrize("bad", ["", "   ", None])
def test_resolve_service_rejects_empty_input(client, bad):
    with pytest.raises(ToolInputError, match="service is required"):
        tools.resolve_service(client, bad)


def test_resolve_service_rejects_very_long_input(client):
    with pytest.raises(ToolInputError, match="too long"):
        tools.resolve_service(client, "x" * 300)


# ===========================================================================
# who_is_on_call
# ===========================================================================


def test_who_is_on_call_returns_people_with_contact_methods(api, client):
    mock_service_search(api, [PAYMENTS])
    oncalls = api.get("/oncalls").respond(
        json={"oncalls": [oncall(1, user("PU1", "Alice Nguyen"))], "more": False}
    )
    mock_contacts(api, "PU1", ALICE_METHODS)

    result = tools.who_is_on_call(client, "Payments")

    assert result["service"] == {"id": "PSVC1", "name": "Payments"}
    assert result["escalation_policy"] == {"id": "PPOL1", "name": "Payments EP"}
    assert result["on_call"] == [
        {
            "escalation_level": 1,
            "first_name": "Alice",
            "last_name": "Nguyen",
            "user_id": "PU1",
            "contact_methods": {
                "email": ["alice@example.com"],
                "phone": ["+1 5550100"],
                "sms": ["+1 5550100"],  # push token is not included anywhere
            },
            "schedule": "Primary",
            "on_call_until": "2026-12-17T17:00:00Z",
        }
    ]
    params = oncalls.calls.last.request.url.params
    assert params.get_list("escalation_policy_ids[]") == ["PPOL1"]
    assert params.get_list("include[]") == ["users"]
    assert params["earliest"] == "true"
    assert "since" not in params and "until" not in params  # defaults mean "now"


def test_who_is_on_call_orders_by_level_and_dedupes(api, client):
    mock_service_search(api, [PAYMENTS])
    alice, bob = user("PU1", "Alice Nguyen"), user("PU2", "Bob Stone")
    api.get("/oncalls").respond(
        json={
            "oncalls": [
                oncall(2, bob, schedule="Secondary"),
                oncall(1, alice),
                oncall(1, alice, schedule="Primary layer 2"),  # same person, same level
                oncall(3, alice, schedule=None, end=None),  # also the final escalation
            ],
            "more": False,
        }
    )
    alice_contacts = mock_contacts(api, "PU1", ALICE_METHODS)
    mock_contacts(api, "PU2", [])

    people = tools.who_is_on_call(client, "Payments")["on_call"]

    assert [(p["escalation_level"], p["first_name"]) for p in people] == [
        (1, "Alice"),
        (2, "Bob"),
        (3, "Alice"),
    ]
    assert alice_contacts.call_count == 1  # contact methods fetched once per person
    assert people[2]["schedule"] is None and people[2]["on_call_until"] is None


def test_who_is_on_call_falls_back_to_login_email(api, client):
    mock_service_search(api, [PAYMENTS])
    api.get("/oncalls").respond(
        json={"oncalls": [oncall(1, user("PU1", "Alice Nguyen", "alice@corp.example"))]}
    )
    mock_contacts(api, "PU1", [])
    contacts = tools.who_is_on_call(client, "Payments")["on_call"][0]["contact_methods"]
    assert contacts == {"email": ["alice@corp.example"], "phone": [], "sms": []}


def test_who_is_on_call_survives_a_contact_method_failure(api, client):
    mock_service_search(api, [PAYMENTS])
    api.get("/oncalls").respond(json={"oncalls": [oncall(1, user("PU1", "Alice Nguyen"))]})
    api.get("/users/PU1/contact_methods").respond(403, json={"error": {"message": "Forbidden"}})

    person = tools.who_is_on_call(client, "Payments")["on_call"][0]

    assert person["first_name"] == "Alice"  # we still say who is on call
    assert person["contact_methods"] == {"email": [], "phone": [], "sms": []}
    assert "could not be loaded" in person["note"]


def test_who_is_on_call_handles_single_word_and_multi_part_names(api, client):
    mock_service_search(api, [PAYMENTS])
    api.get("/oncalls").respond(
        json={
            "oncalls": [
                oncall(1, user("PU1", "Cher")),
                oncall(2, user("PU2", "Ana Maria de la Cruz")),
            ]
        }
    )
    mock_contacts(api, "PU1", [])
    mock_contacts(api, "PU2", [])
    people = tools.who_is_on_call(client, "Payments")["on_call"]
    assert (people[0]["first_name"], people[0]["last_name"]) == ("Cher", "")
    assert (people[1]["first_name"], people[1]["last_name"]) == ("Ana", "Maria de la Cruz")


def test_who_is_on_call_when_nobody_is_on_call(api, client):
    mock_service_search(api, [PAYMENTS])
    api.get("/oncalls").respond(json={"oncalls": [], "more": False})
    result = tools.who_is_on_call(client, "Payments")
    assert result["on_call"] == []
    assert "Nobody is on call" in result["note"]


def test_who_is_on_call_service_without_escalation_policy(api, client):
    mock_service_search(api, [{"id": "PSVC7", "name": "Legacy"}])
    oncalls = api.get("/oncalls").respond(json={"oncalls": []})
    result = tools.who_is_on_call(client, "Legacy")
    assert result["on_call"] == []
    assert "no escalation policy" in result["note"]
    assert not oncalls.called


# ===========================================================================
# list_open_incidents
# ===========================================================================


def incident(iid, number, status="triggered", urgency="high", acks=None):
    return {
        "id": iid,
        "incident_number": number,
        "title": f"Incident {number}",
        "status": status,
        "urgency": urgency,
        "priority": {"id": "PRI1", "summary": "P1"},
        "created_at": "2026-12-16T18:00:00Z",
        "service": {"id": "PSVC1", "summary": "Payments"},
        "acknowledgements": acks or [],
        "assignments": [{"assignee": {"id": "PU1", "summary": "Alice Nguyen"}}],
        "html_url": f"https://example.pagerduty.com/incidents/{iid}",
        "escalation_policy": POLICY,
        "teams": [{"id": "PT1", "summary": "Payments Team"}],
    }


ACK = [{"at": "2026-12-16T18:05:00Z", "acknowledger": {"id": "PU1", "summary": "Alice Nguyen"}}]


def test_list_open_incidents_asks_for_open_statuses_across_all_time(api, client):
    route = api.get("/incidents").respond(json={"incidents": [], "more": False})
    result = tools.list_open_incidents(client)
    params = route.calls.last.request.url.params
    assert params.get_list("statuses[]") == ["triggered", "acknowledged"]
    assert params["date_range"] == "all"
    assert params["sort_by"] == "created_at:desc"
    assert "service_ids[]" not in params and "urgencies[]" not in params
    assert result["count"] == 0 and result["incidents"] == [] and result["truncated"] is False


def test_list_open_incidents_shapes_a_compact_summary_with_ack_state(api, client):
    api.get("/incidents").respond(
        json={
            "incidents": [
                incident("Q1", 101),
                incident("Q2", 102, status="acknowledged", acks=ACK),
            ],
            "more": False,
        }
    )
    result = tools.list_open_incidents(client, urgency="high")

    assert result["count"] == 2
    assert result["acknowledged_count"] == 1
    assert result["unacknowledged_count"] == 1
    first, second = result["incidents"]
    assert first == {
        "id": "Q1",
        "number": 101,
        "title": "Incident 101",
        "status": "triggered",
        "urgency": "high",
        "priority": "P1",
        "created_at": "2026-12-16T18:00:00Z",
        "service": {"id": "PSVC1", "name": "Payments"},
        "acknowledged": False,
        "acknowledged_by": [],
        "assigned_to": ["Alice Nguyen"],
        "url": "https://example.pagerduty.com/incidents/Q1",
    }
    assert second["acknowledged"] is True
    assert second["acknowledged_by"] == [{"name": "Alice Nguyen", "at": "2026-12-16T18:05:00Z"}]


def test_list_open_incidents_filters_by_service_and_urgency(api, client):
    mock_service_search(api, [PAYMENTS])
    route = api.get("/incidents").respond(json={"incidents": [], "more": False})
    result = tools.list_open_incidents(client, service="Payments", urgency=" HIGH ")
    params = route.calls.last.request.url.params
    assert params.get_list("service_ids[]") == ["PSVC1"]
    assert params.get_list("urgencies[]") == ["high"]
    assert result["filters"] == {"service": {"id": "PSVC1", "name": "Payments"}, "urgency": "high"}


def test_list_open_incidents_reports_truncation(api, client):
    route = api.get("/incidents").respond(
        json={"incidents": [incident(f"Q{i}", i) for i in range(2)], "more": True}
    )
    result = tools.list_open_incidents(client, limit=2)
    assert route.calls.last.request.url.params["limit"] == "2"
    assert result["count"] == 2
    assert result["truncated"] is True
    assert "there are more" in result["note"]


@pytest.mark.parametrize("bad", [0, -1, 101, "ten", 2.5, True])
def test_list_open_incidents_rejects_bad_limit(client, bad):
    with pytest.raises(ToolInputError, match="limit must be"):
        tools.list_open_incidents(client, limit=bad)


def test_list_open_incidents_rejects_bad_urgency(client):
    with pytest.raises(ToolInputError, match="urgency must be 'high' or 'low'"):
        tools.list_open_incidents(client, urgency="critical")


def test_list_open_incidents_unknown_service_is_an_input_error(api, client):
    mock_service_search(api, [])
    with pytest.raises(ToolInputError, match="No service matches"):
        tools.list_open_incidents(client, service="Nope")


# ===========================================================================
# get_incident_context
# ===========================================================================


def mock_incident_sections(api, iid="Q2", alerts=None, notes=None, log=None, changes=None):
    api.get(f"/incidents/{iid}/alerts").respond(json={"alerts": alerts or []})
    api.get(f"/incidents/{iid}/notes").respond(json={"notes": notes or []})
    api.get(f"/incidents/{iid}/log_entries").respond(json={"log_entries": log or []})
    api.get(f"/incidents/{iid}/related_change_events").respond(
        json={"change_events": changes or []}
    )


def test_get_incident_context_assembles_all_sections(api, client):
    api.get("/incidents/Q2").respond(
        json={"incident": incident("Q2", 102, status="acknowledged", acks=ACK)}
    )
    mock_incident_sections(
        api,
        alerts=[
            {
                "id": "A1",
                "summary": "5xx rate above 5%",
                "status": "triggered",
                "severity": "critical",
                "created_at": "2026-12-16T18:00:00Z",
                "body": {
                    "details": {"error_rate": "7.2%"},
                    "cef_details": {"source_origin": "prometheus"},
                },
            }
        ],
        notes=[
            {
                "content": "Rolled back deploy 4821",
                "created_at": "2026-12-16T18:10:00Z",
                "user": {"summary": "Alice Nguyen"},
            }
        ],
        log=[
            {
                "type": "acknowledge_log_entry",
                "summary": "Acknowledged by Alice Nguyen",
                "created_at": "2026-12-16T18:05:00Z",
                "agent": {"summary": "Alice Nguyen"},
            },
            {
                "type": "trigger_log_entry",
                "summary": "Triggered through the API",
                "created_at": "2026-12-16T18:00:00Z",
                "agent": {"summary": "Prometheus"},
            },
        ],
        changes=[
            {
                "timestamp": "2026-12-16T17:50:00Z",
                "summary": "Deploy payments-api 4821",
                "source": "github-actions",
                "services": [{"summary": "Payments"}],
                "links": [{"href": "https://ci.example.com/4821", "text": "build"}],
            }
        ],
    )

    result = tools.get_incident_context(client, "q2")

    assert result["unavailable"] == []
    inc = result["incident"]
    assert inc["id"] == "Q2" and inc["status"] == "acknowledged" and inc["acknowledged"] is True
    assert inc["escalation_policy"] == {"id": "PPOL1", "name": "Payments EP"}
    assert inc["teams"] == ["Payments Team"]
    assert result["alerts"][0]["summary"] == "5xx rate above 5%"
    assert result["alerts"][0]["source"] == "prometheus"
    assert result["alerts"][0]["details"] == '{"error_rate": "7.2%"}'
    assert result["notes"] == [
        {"at": "2026-12-16T18:10:00Z", "by": "Alice Nguyen", "content": "Rolled back deploy 4821"}
    ]
    assert [e["type"] for e in result["timeline"]] == ["trigger", "acknowledge"]  # oldest first
    assert result["related_changes"][0]["links"] == ["https://ci.example.com/4821"]


def test_get_incident_context_accepts_a_number_and_uses_the_real_id(api, client):
    by_number = api.get("/incidents/102").respond(json={"incident": incident("Q2", 102)})
    mock_incident_sections(api, iid="Q2")  # sub-calls must use Q2, not 102
    result = tools.get_incident_context(client, "#102")
    assert by_number.called
    assert result["incident"]["number"] == 102
    assert result["unavailable"] == []


def test_get_incident_context_asks_for_overview_timeline_and_latest_alerts(api, client):
    api.get("/incidents/Q2").respond(json={"incident": incident("Q2", 102)})
    alerts = api.get("/incidents/Q2/alerts").respond(json={"alerts": []})
    api.get("/incidents/Q2/notes").respond(json={"notes": []})
    log = api.get("/incidents/Q2/log_entries").respond(json={"log_entries": []})
    api.get("/incidents/Q2/related_change_events").respond(json={"change_events": []})

    tools.get_incident_context(client, "Q2")

    assert alerts.calls.last.request.url.params["sort_by"] == "created_at:desc"
    assert alerts.calls.last.request.url.params["limit"] == "10"
    assert log.calls.last.request.url.params["is_overview"] == "true"


def test_get_incident_context_keeps_going_when_a_section_fails(api, client):
    api.get("/incidents/Q2").respond(json={"incident": incident("Q2", 102)})
    api.get("/incidents/Q2/alerts").respond(json={"alerts": [{"id": "A1", "summary": "x"}]})
    api.get("/incidents/Q2/notes").respond(json={"notes": []})
    api.get("/incidents/Q2/log_entries").respond(json={"log_entries": []})
    # e.g. the account's plan does not include change events
    api.get("/incidents/Q2/related_change_events").respond(
        402, json={"error": {"message": "Account does not have the abilities"}}
    )

    result = tools.get_incident_context(client, "Q2")

    assert len(result["alerts"]) == 1  # the rest still came back
    assert result["related_changes"] == []
    assert len(result["unavailable"]) == 1
    assert result["unavailable"][0].startswith("related_changes:")
    assert "402" in result["unavailable"][0]


def test_get_incident_context_caps_large_alert_payloads(api, client):
    api.get("/incidents/Q2").respond(json={"incident": incident("Q2", 102)})
    mock_incident_sections(
        api, alerts=[{"id": "A1", "summary": "big", "body": {"details": "x" * 5000}}]
    )
    details = tools.get_incident_context(client, "Q2")["alerts"][0]["details"]
    assert details.startswith("x" * 1500)
    assert "truncated, 3500 more characters" in details
    assert len(details) < 1600


def test_get_incident_context_keeps_only_the_latest_notes(api, client):
    api.get("/incidents/Q2").respond(json={"incident": incident("Q2", 102)})
    notes = [{"content": f"note {i}", "created_at": f"t{i:02d}"} for i in range(30)]
    mock_incident_sections(api, notes=notes)
    result = tools.get_incident_context(client, "Q2")["notes"]
    assert len(result) == 20
    assert result[0]["content"] == "note 10" and result[-1]["content"] == "note 29"


def test_get_incident_context_unknown_incident_points_to_the_list_tool(api, client):
    api.get("/incidents/QNOPE").respond(404, json={"error": {"message": "Not Found"}})
    with pytest.raises(ToolInputError) as err:
        tools.get_incident_context(client, "QNOPE")
    assert "No incident found for 'QNOPE'" in str(err.value)
    assert "list_open_incidents" in str(err.value)


@pytest.mark.parametrize("bad", ["", "  ", None, "Q1/../../users", "drop table;", "x" * 40])
def test_get_incident_context_rejects_malformed_references(client, bad):
    # Validated before any HTTP call: the value goes into a URL path.
    with pytest.raises(ToolInputError, match="incident"):
        tools.get_incident_context(client, bad)


def test_unexpected_errors_are_not_swallowed_by_best_effort_sections(api, client):
    # Only PagerDutyError is treated as "section unavailable". A bug must surface.
    api.get("/incidents/Q2").respond(json={"incident": incident("Q2", 102)})
    api.get("/incidents/Q2/alerts").mock(return_value=httpx.Response(200, text="not json"))
    with pytest.raises(ValueError):
        tools.get_incident_context(client, "Q2")
