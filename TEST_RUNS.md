# Test runs

Recorded on Tue Dec 15 2026, 11:22 PM PT, on macOS with Python 3.14.6, from the project folder (`<project>` below).

Live runs used the public sample token that PagerDuty publishes in the interview skeleton README ([PagerDuty/interview-skeleton, python_mcp](https://github.com/PagerDuty/interview-skeleton/tree/main/python_mcp)). It was set only as an environment variable for these commands and is not stored anywhere in this repo. All tools are read-only (GET requests only).

| # | Run | Result |
|---|---|---|
| 1 | Offline test suite (no network, no token) | 73 passed, 1 skipped |
| 2 | Live integration test against the real PagerDuty API | Passed |
| 3 | Scripted demo, offline (local fake PagerDuty API, made-up data) | All three tools plus the error path, through a real MCP client over stdio |
| 4 | Scripted demo, live (real PagerDuty API) | Same tool-call sequence an LLM would make, against the sample account |
| 5 | Live demo, looking up the service by name | Shows name-based service lookup (Q3 uses the name, not the id) |
| 6 | Live demo with raw tool output (exact JSON the model receives) | Raw structured results returned by each tool |

## 1. Offline test suite (no network, no token)

73 passed, 1 skipped. The skipped one is the live test, which skips itself when no token is set.

```bash
env -u PAGERDUTY_API_TOKEN .venv/bin/python -m pytest -v
```

Output:

```text
============================= test session starts ==============================
platform darwin -- Python 3.14.6, pytest-9.2.0, pluggy-1.7.0 -- <project>/.venv/bin/python
cachedir: .pytest_cache
rootdir: <project>
configfile: pytest.ini
testpaths: tests
plugins: anyio-4.16.0, respx-0.23.1
collecting ... collected 74 items

tests/test_client.py::test_sends_auth_and_version_headers PASSED         [  1%]
tests/test_client.py::test_list_params_are_sent_as_repeated_keys PASSED  [  2%]
tests/test_client.py::test_429_waits_for_retry_after_then_succeeds PASSED [  4%]
tests/test_client.py::test_429_uses_ratelimit_reset_when_no_retry_after PASSED [  5%]
tests/test_client.py::test_429_without_hint_backs_off_exponentially PASSED [  6%]
tests/test_client.py::test_429_with_a_long_wait_fails_fast_instead_of_hanging PASSED [  8%]
tests/test_client.py::test_total_wait_is_capped_across_retries PASSED    [  9%]
tests/test_client.py::test_5xx_is_retried_then_gives_up_with_a_clear_message PASSED [ 10%]
tests/test_client.py::test_network_error_is_retried PASSED               [ 12%]
tests/test_client.py::test_network_error_message_does_not_leak_internals PASSED [ 13%]
tests/test_client.py::test_401_points_at_the_token_and_is_not_retried PASSED [ 14%]
tests/test_client.py::test_404_raises_not_found PASSED                   [ 16%]
tests/test_client.py::test_400_includes_pagerduty_error_details PASSED   [ 17%]
tests/test_client.py::test_error_with_non_json_body_still_maps PASSED    [ 18%]
tests/test_client.py::test_paginate_follows_more_until_the_end PASSED    [ 20%]
tests/test_client.py::test_paginate_stops_at_max_items_and_reports_truncation PASSED [ 21%]
tests/test_client.py::test_paginate_small_limit_asks_for_a_small_page PASSED [ 22%]
tests/test_client.py::test_paginate_stops_on_an_empty_page_even_if_more_is_true PASSED [ 24%]
tests/test_integration.py::test_live_open_incidents_then_context_then_on_call SKIPPED [ 25%]
tests/test_server.py::test_exposes_exactly_three_described_read_only_tools PASSED [ 27%]
tests/test_server.py::test_input_schema_tells_the_model_the_allowed_values PASSED [ 28%]
tests/test_server.py::test_successful_call_returns_structured_content PASSED [ 29%]
tests/test_server.py::test_input_errors_reach_the_model_as_readable_tool_errors PASSED [ 31%]
tests/test_server.py::test_api_errors_reach_the_model_as_readable_tool_errors PASSED [ 32%]
tests/test_server.py::test_schema_rejects_a_bad_enum_value_before_our_code_runs PASSED [ 33%]
tests/test_server.py::test_unexpected_errors_do_not_leak_details_to_the_model PASSED [ 35%]
tests/test_server.py::test_missing_token_gives_a_clear_message_instead_of_crashing PASSED [ 36%]
tests/test_server.py::test_get_client_reads_token_from_env PASSED        [ 37%]
tests/test_server.py::test_get_client_without_token_raises_pagerduty_error PASSED [ 39%]
tests/test_stdio_e2e.py::test_three_tool_flow_over_stdio PASSED          [ 40%]
tests/test_stdio_e2e.py::test_server_starts_without_a_token_and_explains PASSED [ 41%]
tests/test_tools.py::test_resolve_service_by_exact_name_is_case_insensitive PASSED [ 43%]
tests/test_tools.py::test_resolve_service_single_partial_match_wins PASSED [ 44%]
tests/test_tools.py::test_resolve_service_ambiguous_name_lists_candidates_with_ids PASSED [ 45%]
tests/test_tools.py::test_resolve_service_no_match_says_what_to_try PASSED [ 47%]
tests/test_tools.py::test_resolve_service_by_id_skips_the_search PASSED  [ 48%]
tests/test_tools.py::test_resolve_service_id_shaped_name_falls_back_to_search PASSED [ 50%]
tests/test_tools.py::test_resolve_service_rejects_empty_input[] PASSED   [ 51%]
tests/test_tools.py::test_resolve_service_rejects_empty_input[   ] PASSED [ 52%]
tests/test_tools.py::test_resolve_service_rejects_empty_input[None] PASSED [ 54%]
tests/test_tools.py::test_resolve_service_rejects_very_long_input PASSED [ 55%]
tests/test_tools.py::test_who_is_on_call_returns_people_with_contact_methods PASSED [ 56%]
tests/test_tools.py::test_who_is_on_call_orders_by_level_and_dedupes PASSED [ 58%]
tests/test_tools.py::test_who_is_on_call_falls_back_to_login_email PASSED [ 59%]
tests/test_tools.py::test_who_is_on_call_survives_a_contact_method_failure PASSED [ 60%]
tests/test_tools.py::test_who_is_on_call_handles_single_word_and_multi_part_names PASSED [ 62%]
tests/test_tools.py::test_who_is_on_call_when_nobody_is_on_call PASSED   [ 63%]
tests/test_tools.py::test_who_is_on_call_service_without_escalation_policy PASSED [ 64%]
tests/test_tools.py::test_list_open_incidents_asks_for_open_statuses_across_all_time PASSED [ 66%]
tests/test_tools.py::test_list_open_incidents_shapes_a_compact_summary_with_ack_state PASSED [ 67%]
tests/test_tools.py::test_list_open_incidents_filters_by_service_and_urgency PASSED [ 68%]
tests/test_tools.py::test_list_open_incidents_reports_truncation PASSED  [ 70%]
tests/test_tools.py::test_list_open_incidents_rejects_bad_limit[0] PASSED [ 71%]
tests/test_tools.py::test_list_open_incidents_rejects_bad_limit[-1] PASSED [ 72%]
tests/test_tools.py::test_list_open_incidents_rejects_bad_limit[101] PASSED [ 74%]
tests/test_tools.py::test_list_open_incidents_rejects_bad_limit[ten] PASSED [ 75%]
tests/test_tools.py::test_list_open_incidents_rejects_bad_limit[2.5] PASSED [ 77%]
tests/test_tools.py::test_list_open_incidents_rejects_bad_limit[True] PASSED [ 78%]
tests/test_tools.py::test_list_open_incidents_rejects_bad_urgency PASSED [ 79%]
tests/test_tools.py::test_list_open_incidents_unknown_service_is_an_input_error PASSED [ 81%]
tests/test_tools.py::test_get_incident_context_assembles_all_sections PASSED [ 82%]
tests/test_tools.py::test_get_incident_context_accepts_a_number_and_uses_the_real_id PASSED [ 83%]
tests/test_tools.py::test_get_incident_context_asks_for_overview_timeline_and_latest_alerts PASSED [ 85%]
tests/test_tools.py::test_get_incident_context_keeps_going_when_a_section_fails PASSED [ 86%]
tests/test_tools.py::test_get_incident_context_caps_large_alert_payloads PASSED [ 87%]
tests/test_tools.py::test_get_incident_context_keeps_only_the_latest_notes PASSED [ 89%]
tests/test_tools.py::test_get_incident_context_unknown_incident_points_to_the_list_tool PASSED [ 90%]
tests/test_tools.py::test_get_incident_context_rejects_malformed_references[] PASSED [ 91%]
tests/test_tools.py::test_get_incident_context_rejects_malformed_references[  ] PASSED [ 93%]
tests/test_tools.py::test_get_incident_context_rejects_malformed_references[None] PASSED [ 94%]
tests/test_tools.py::test_get_incident_context_rejects_malformed_references[Q1/../../users] PASSED [ 95%]
tests/test_tools.py::test_get_incident_context_rejects_malformed_references[drop table;] PASSED [ 97%]
tests/test_tools.py::test_get_incident_context_rejects_malformed_references[xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx] PASSED [ 98%]
tests/test_tools.py::test_unexpected_errors_are_not_swallowed_by_best_effort_sections PASSED [100%]

======================== 73 passed, 1 skipped in 1.47s =========================
```

## 2. Live integration test against the real PagerDuty API

Passed. Read-only: lists open incidents, pulls context for one, then finds who is on call for its service.

```bash
export PAGERDUTY_API_TOKEN=<sample token>
.venv/bin/python -m pytest -m integration -v
```

Output:

```text
============================= test session starts ==============================
platform darwin -- Python 3.14.6, pytest-9.2.0, pluggy-1.7.0 -- <project>/.venv/bin/python
cachedir: .pytest_cache
rootdir: <project>
configfile: pytest.ini
testpaths: tests
plugins: anyio-4.16.0, respx-0.23.1
collecting ... collected 74 items / 73 deselected / 1 selected

tests/test_integration.py::test_live_open_incidents_then_context_then_on_call PASSED [100%]

======================= 1 passed, 73 deselected in 4.86s =======================
```

## 3. Scripted demo, offline (local fake PagerDuty API, made-up data)

All three tools plus the error path, through a real MCP client over stdio.

```bash
env -u PAGERDUTY_API_TOKEN .venv/bin/python demo.py --offline
```

Output:

```text
2026-12-15 23:22:36,334 tool=list_open_incidents duration_ms=12 outcome=ok
2026-12-15 23:22:36,352 tool=get_incident_context duration_ms=2 outcome=ok
2026-12-15 23:22:36,355 tool=who_is_on_call duration_ms=1 outcome=ok
2026-12-15 23:22:36,357 tool=who_is_on_call duration_ms=0 outcome=error: No service matches 'no-such-service-zzz'. Check the spelling, or try a shorter part of the name.
2026-12-15 23:22:36,357 Tool 'who_is_on_call' failed: "Error executing tool who_is_on_call: No service matches 'no-such-service-zzz'. Check the spelling, or try a shorter part of the name."
(offline mode: fake PagerDuty API at http://127.0.0.1:60733, made-up data)

==============================================================================
What the model sees: the tool list
==============================================================================
- who_is_on_call: Find who is on call RIGHT NOW for a PagerDuty service, and how to reach them.
- list_open_incidents: List open PagerDuty incidents (status triggered or acknowledged), newest first.
- get_incident_context: Get what an engineer needs to start investigating one PagerDuty incident.

==============================================================================
Q1: "Are there any open high-urgency incidents, and has anyone acknowledged them?"
==============================================================================
-> tool call: list_open_incidents({"urgency": "high"})
<- 2 open high-urgency incident(s): 1 acknowledged, 1 not acknowledged
   #4203 [triggered] Checkout error rate above 5%
      service: Payments | acknowledged by: nobody yet
   #4202 [acknowledged] Card authorization latency p99 above 3s
      service: Payments | acknowledged by: Maya Okafor

==============================================================================
Q2: "What do I need to know to start on incident #4203?"
==============================================================================
-> tool call: get_incident_context({"incident": "QINC0003"})
<- Checkout error rate above 5% | triggered | urgency high | priority P1
   assigned to: Maya Okafor
   alerts (2):
      - 2026-12-16T20:41:00Z checkout-api 5xx ratio 7.2% (threshold 5%)
      - 2026-12-16T20:39:00Z card-gateway connection pool exhausted
   notes (1):
      - 2026-12-16T20:47:00Z Started right after the 20:35 deploy. Checking the gateway pool size change.
   timeline (2):
      - 2026-12-16T20:41:00Z Triggered through the Events API
      - 2026-12-16T20:41:30Z Notified Maya Okafor by SMS
   related changes (1):
      - 2026-12-16T20:35:00Z Deploy checkout-api v412: lower card-gateway pool size

==============================================================================
Q3: "Who's on call for the Payments service right now?"
==============================================================================
-> tool call: who_is_on_call({"service": "PSVC001"})
<- service Payments | policy Payments Escalation
   level 1: Maya Okafor | email ['maya.okafor@example.com'] | phone ['+1 5550101'] | sms ['+1 5550101']
   level 2: Dev Raman | email ['dev.raman@example.com'] | phone [] | sms ['+1 5550102']

==============================================================================
Error path: a service name that does not exist
==============================================================================
-> tool call: who_is_on_call({"service": "no-such-service-zzz"})
<- tool error (this is what the model reads): Error executing tool who_is_on_call: No service matches 'no-such-service-zzz'. Check the spelling, or try a shorter part of the name.
```

## 4. Scripted demo, live (real PagerDuty API)

Same tool-call sequence an LLM would make, against the sample account.

```bash
export PAGERDUTY_API_TOKEN=<sample token>
.venv/bin/python demo.py
```

Output:

```text
2026-12-15 23:22:37,740 tool=list_open_incidents duration_ms=333 outcome=ok
2026-12-15 23:22:41,111 tool=get_incident_context duration_ms=3320 outcome=ok
2026-12-15 23:22:42,220 tool=who_is_on_call duration_ms=1103 outcome=ok
2026-12-15 23:22:42,300 tool=who_is_on_call duration_ms=73 outcome=error: No service matches 'no-such-service-zzz'. Check the spelling, or try a shorter part of the name.
2026-12-15 23:22:42,301 Tool 'who_is_on_call' failed: "Error executing tool who_is_on_call: No service matches 'no-such-service-zzz'. Check the spelling, or try a shorter part of the name."

==============================================================================
What the model sees: the tool list
==============================================================================
- who_is_on_call: Find who is on call RIGHT NOW for a PagerDuty service, and how to reach them.
- list_open_incidents: List open PagerDuty incidents (status triggered or acknowledged), newest first.
- get_incident_context: Get what an engineer needs to start investigating one PagerDuty incident.

==============================================================================
Q1: "Are there any open high-urgency incidents, and has anyone acknowledged them?"
==============================================================================
-> tool call: list_open_incidents({"urgency": "high"})
<- 1 open high-urgency incident(s): 0 acknowledged, 1 not acknowledged
   #6 [triggered] This is an open incident
      service: Widget Pro Beta | acknowledged by: nobody yet

==============================================================================
Q2: "What do I need to know to start on incident #6?"
==============================================================================
-> tool call: get_incident_context({"incident": "Q1V5DUDCJXCNJT"})
<- This is an open incident | triggered | urgency high | priority None
   assigned to: Kyle Martinez, Samuel Huang
   alerts (0):
   notes (0):
   timeline (1):
      - 2026-11-05T17:11:05Z Triggered through the website.
   related changes (0):

==============================================================================
Q3: "Who's on call for the Widget Pro Beta service right now?"
==============================================================================
-> tool call: who_is_on_call({"service": "PG6HW8H"})
<- service Widget Pro Beta | policy Widget Pro Beta Escalation
   level 1: Kyle Martinez | email ['kyle.martinez@example.com'] | phone ['+1 4155550028'] | sms ['+1 4155550028']
   level 1: Samuel Huang | email ['samuel.huang@example.com'] | phone ['+1 4155550039'] | sms ['+1 4155550039']

==============================================================================
Error path: a service name that does not exist
==============================================================================
-> tool call: who_is_on_call({"service": "no-such-service-zzz"})
<- tool error (this is what the model reads): Error executing tool who_is_on_call: No service matches 'no-such-service-zzz'. Check the spelling, or try a shorter part of the name.
```

## 5. Live demo, looking up the service by name

Shows name-based service lookup (Q3 uses the name, not the id).

```bash
export PAGERDUTY_API_TOKEN=<sample token>
.venv/bin/python demo.py --service "Widget Pro Beta"
```

Output:

```text
2026-12-15 23:22:43,186 tool=list_open_incidents duration_ms=283 outcome=ok
2026-12-15 23:22:45,828 tool=get_incident_context duration_ms=2594 outcome=ok
2026-12-15 23:22:46,253 tool=who_is_on_call duration_ms=418 outcome=ok
2026-12-15 23:22:46,345 tool=who_is_on_call duration_ms=85 outcome=error: No service matches 'no-such-service-zzz'. Check the spelling, or try a shorter part of the name.
2026-12-15 23:22:46,345 Tool 'who_is_on_call' failed: "Error executing tool who_is_on_call: No service matches 'no-such-service-zzz'. Check the spelling, or try a shorter part of the name."

==============================================================================
What the model sees: the tool list
==============================================================================
- who_is_on_call: Find who is on call RIGHT NOW for a PagerDuty service, and how to reach them.
- list_open_incidents: List open PagerDuty incidents (status triggered or acknowledged), newest first.
- get_incident_context: Get what an engineer needs to start investigating one PagerDuty incident.

==============================================================================
Q1: "Are there any open high-urgency incidents, and has anyone acknowledged them?"
==============================================================================
-> tool call: list_open_incidents({"urgency": "high"})
<- 1 open high-urgency incident(s): 0 acknowledged, 1 not acknowledged
   #6 [triggered] This is an open incident
      service: Widget Pro Beta | acknowledged by: nobody yet

==============================================================================
Q2: "What do I need to know to start on incident #6?"
==============================================================================
-> tool call: get_incident_context({"incident": "Q1V5DUDCJXCNJT"})
<- This is an open incident | triggered | urgency high | priority None
   assigned to: Kyle Martinez, Samuel Huang
   alerts (0):
   notes (0):
   timeline (1):
      - 2026-11-05T17:11:05Z Triggered through the website.
   related changes (0):

==============================================================================
Q3: "Who's on call for the Widget Pro Beta service right now?"
==============================================================================
-> tool call: who_is_on_call({"service": "Widget Pro Beta"})
<- service Widget Pro Beta | policy Widget Pro Beta Escalation
   level 1: Kyle Martinez | email ['kyle.martinez@example.com'] | phone ['+1 4155550028'] | sms ['+1 4155550028']
   level 1: Samuel Huang | email ['samuel.huang@example.com'] | phone ['+1 4155550039'] | sms ['+1 4155550039']

==============================================================================
Error path: a service name that does not exist
==============================================================================
-> tool call: who_is_on_call({"service": "no-such-service-zzz"})
<- tool error (this is what the model reads): Error executing tool who_is_on_call: No service matches 'no-such-service-zzz'. Check the spelling, or try a shorter part of the name.
```

## 6. Live demo with raw tool output (exact JSON the model receives)

Raw structured results returned by each tool.

```bash
export PAGERDUTY_API_TOKEN=<sample token>
.venv/bin/python demo.py --service "Widget Pro Beta" --raw
```

Output:

```text
2026-12-15 23:22:47,242 tool=list_open_incidents duration_ms=298 outcome=ok
2026-12-15 23:22:50,803 tool=get_incident_context duration_ms=3512 outcome=ok
2026-12-15 23:22:51,220 tool=who_is_on_call duration_ms=411 outcome=ok
2026-12-15 23:22:51,302 tool=who_is_on_call duration_ms=75 outcome=error: No service matches 'no-such-service-zzz'. Check the spelling, or try a shorter part of the name.
2026-12-15 23:22:51,303 Tool 'who_is_on_call' failed: "Error executing tool who_is_on_call: No service matches 'no-such-service-zzz'. Check the spelling, or try a shorter part of the name."

==============================================================================
What the model sees: the tool list
==============================================================================
- who_is_on_call: Find who is on call RIGHT NOW for a PagerDuty service, and how to reach them.
- list_open_incidents: List open PagerDuty incidents (status triggered or acknowledged), newest first.
- get_incident_context: Get what an engineer needs to start investigating one PagerDuty incident.

==============================================================================
Q1: "Are there any open high-urgency incidents, and has anyone acknowledged them?"
==============================================================================
-> tool call: list_open_incidents({"urgency": "high"})
{
  "filters": {
    "service": null,
    "urgency": "high"
  },
  "count": 1,
  "truncated": false,
  "acknowledged_count": 0,
  "unacknowledged_count": 1,
  "incidents": [
    {
      "id": "Q1V5DUDCJXCNJT",
      "number": 6,
      "title": "This is an open incident",
      "status": "triggered",
      "urgency": "high",
      "priority": null,
      "created_at": "2026-11-05T17:11:06Z",
      "service": {
        "id": "PG6HW8H",
        "name": "Widget Pro Beta"
      },
      "acknowledged": false,
      "acknowledged_by": [],
      "assigned_to": [
        "Kyle Martinez",
        "Samuel Huang"
      ],
      "url": "https://pdt-apidocs.pagerduty.com/incidents/Q1V5DUDCJXCNJT"
    }
  ]
}
<- 1 open high-urgency incident(s): 0 acknowledged, 1 not acknowledged
   #6 [triggered] This is an open incident
      service: Widget Pro Beta | acknowledged by: nobody yet

==============================================================================
Q2: "What do I need to know to start on incident #6?"
==============================================================================
-> tool call: get_incident_context({"incident": "Q1V5DUDCJXCNJT"})
{
  "incident": {
    "id": "Q1V5DUDCJXCNJT",
    "number": 6,
    "title": "This is an open incident",
    "status": "triggered",
    "urgency": "high",
    "priority": null,
    "created_at": "2026-11-05T17:11:06Z",
    "service": {
      "id": "PG6HW8H",
      "name": "Widget Pro Beta"
    },
    "acknowledged": false,
    "acknowledged_by": [],
    "assigned_to": [
      "Kyle Martinez",
      "Samuel Huang"
    ],
    "url": "https://pdt-apidocs.pagerduty.com/incidents/Q1V5DUDCJXCNJT",
    "description": "This is an open incident",
    "escalation_policy": {
      "id": "P24Y8QQ",
      "name": "Widget Pro Beta Escalation"
    },
    "teams": [
      "Product Development Team"
    ],
    "last_status_change_at": "2026-11-05T17:11:06Z",
    "last_status_change_by": "Widget Pro Beta",
    "alert_counts": {
      "all": 0,
      "triggered": 0,
      "resolved": 0
    }
  },
  "unavailable": [],
  "alerts": [],
  "notes": [],
  "timeline": [
    {
      "at": "2026-11-05T17:11:05Z",
      "type": "trigger",
      "summary": "Triggered through the website.",
      "by": "Account Owner"
    }
  ],
  "related_changes": []
}
<- This is an open incident | triggered | urgency high | priority None
   assigned to: Kyle Martinez, Samuel Huang
   alerts (0):
   notes (0):
   timeline (1):
      - 2026-11-05T17:11:05Z Triggered through the website.
   related changes (0):

==============================================================================
Q3: "Who's on call for the Widget Pro Beta service right now?"
==============================================================================
-> tool call: who_is_on_call({"service": "Widget Pro Beta"})
{
  "service": {
    "id": "PG6HW8H",
    "name": "Widget Pro Beta"
  },
  "escalation_policy": {
    "id": "P24Y8QQ",
    "name": "Widget Pro Beta Escalation"
  },
  "as_of": "2026-12-16T07:22:50Z",
  "on_call": [
    {
      "escalation_level": 1,
      "first_name": "Kyle",
      "last_name": "Martinez",
      "user_id": "P8FOW6X",
      "contact_methods": {
        "email": [
          "kyle.martinez@example.com"
        ],
        "phone": [
          "+1 4155550028"
        ],
        "sms": [
          "+1 4155550028"
        ]
      },
      "schedule": null,
      "on_call_until": null
    },
    {
      "escalation_level": 1,
      "first_name": "Samuel",
      "last_name": "Huang",
      "user_id": "P560VU7",
      "contact_methods": {
        "email": [
          "samuel.huang@example.com"
        ],
        "phone": [
          "+1 4155550039"
        ],
        "sms": [
          "+1 4155550039"
        ]
      },
      "schedule": null,
      "on_call_until": null
    }
  ]
}
<- service Widget Pro Beta | policy Widget Pro Beta Escalation
   level 1: Kyle Martinez | email ['kyle.martinez@example.com'] | phone ['+1 4155550028'] | sms ['+1 4155550028']
   level 1: Samuel Huang | email ['samuel.huang@example.com'] | phone ['+1 4155550039'] | sms ['+1 4155550039']

==============================================================================
Error path: a service name that does not exist
==============================================================================
-> tool call: who_is_on_call({"service": "no-such-service-zzz"})
<- tool error (this is what the model reads): Error executing tool who_is_on_call: No service matches 'no-such-service-zzz'. Check the spelling, or try a shorter part of the name.
```

## Notes on the sample account

- The sample account is small: one open incident (#6, high urgency, triggered, not yet acknowledged) with no alerts, notes or related change events, and on-call set directly on escalation policies (no schedules).
- Paths it cannot exercise live (acknowledged incidents, alert details, schedule-based on-call, real 429 rate-limit headers) are covered by the offline tests, which use a local fake of the PagerDuty API.
