"""A tiny fake PagerDuty API (standard library only) with made-up data.

Used for two things:
  * tests/test_stdio_e2e.py: run the real server as a subprocess, end to end
  * `python demo.py --offline`: a demo that needs no token and no network

It implements only the endpoints and filters the three tools use. All names,
emails and phone numbers are invented.
"""

from __future__ import annotations

import json
import re
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

EP_PAYMENTS = {"id": "PEP0001", "type": "escalation_policy_reference", "summary": "Payments Escalation"}
EP_SEARCH = {"id": "PEP0002", "type": "escalation_policy_reference", "summary": "Search Escalation"}

SERVICES = [
    {"id": "PSVC001", "name": "Payments", "summary": "Payments", "escalation_policy": EP_PAYMENTS},
    {"id": "PSVC002", "name": "Payments Fraud Checks", "summary": "Payments Fraud Checks", "escalation_policy": EP_PAYMENTS},
    {"id": "PSVC003", "name": "Search", "summary": "Search", "escalation_policy": EP_SEARCH},
]

USERS = {
    "PUSR001": {"id": "PUSR001", "name": "Maya Okafor", "summary": "Maya Okafor", "email": "maya.okafor@example.com"},
    "PUSR002": {"id": "PUSR002", "name": "Dev Raman", "summary": "Dev Raman", "email": "dev.raman@example.com"},
    "PUSR003": {"id": "PUSR003", "name": "Lena Fischer", "summary": "Lena Fischer", "email": "lena.fischer@example.com"},
}

CONTACT_METHODS = {
    "PUSR001": [
        {"type": "email_contact_method", "address": "maya.okafor@example.com"},
        {"type": "phone_contact_method", "address": "5550101", "country_code": 1},
        {"type": "sms_contact_method", "address": "5550101", "country_code": 1},
        {"type": "push_notification_contact_method", "address": "device-token"},
    ],
    "PUSR002": [
        {"type": "email_contact_method", "address": "dev.raman@example.com"},
        {"type": "sms_contact_method", "address": "5550102", "country_code": 1},
    ],
    "PUSR003": [{"type": "email_contact_method", "address": "lena.fischer@example.com"}],
}

ONCALLS = [
    {"escalation_policy": EP_PAYMENTS, "escalation_level": 2, "schedule": {"id": "PSCH002", "summary": "Payments Secondary"}, "user": USERS["PUSR002"], "start": "2026-12-14T17:00:00Z", "end": "2026-12-21T17:00:00Z"},
    {"escalation_policy": EP_PAYMENTS, "escalation_level": 1, "schedule": {"id": "PSCH001", "summary": "Payments Primary"}, "user": USERS["PUSR001"], "start": "2026-12-16T17:00:00Z", "end": "2026-12-17T17:00:00Z"},
    {"escalation_policy": EP_SEARCH, "escalation_level": 1, "schedule": None, "user": USERS["PUSR003"], "start": None, "end": None},
]


def _incident(iid, number, title, status, urgency, service, created, acks=(), assignee="PUSR001"):
    return {
        "id": iid,
        "incident_number": number,
        "title": title,
        "summary": title,
        "status": status,
        "urgency": urgency,
        "priority": {"id": "PPRI001", "summary": "P1"} if urgency == "high" else None,
        "created_at": created,
        "service": {"id": service["id"], "summary": service["name"]},
        "escalation_policy": service["escalation_policy"],
        "teams": [{"id": "PTEAM01", "summary": "Platform"}],
        "acknowledgements": [
            {"at": at, "acknowledger": {"id": uid, "summary": USERS[uid]["name"]}} for uid, at in acks
        ],
        "assignments": [{"assignee": {"id": assignee, "summary": USERS[assignee]["name"]}}],
        "last_status_change_at": acks[-1][1] if acks else created,
        "last_status_change_by": {"summary": USERS[acks[-1][0]]["name"] if acks else service["name"]},
        "alert_counts": {"all": 2, "triggered": 2, "resolved": 0},
        "html_url": f"https://acme.pagerduty.example/incidents/{iid}",
    }


INCIDENTS = [
    _incident("QINC0003", 4203, "Checkout error rate above 5%", "triggered", "high", SERVICES[0], "2026-12-16T20:41:00Z"),
    _incident("QINC0002", 4202, "Card authorization latency p99 above 3s", "acknowledged", "high", SERVICES[0], "2026-12-16T19:58:00Z", acks=[("PUSR001", "2026-12-16T20:03:00Z")]),
    _incident("QINC0001", 4198, "Search index lag over 10 minutes", "triggered", "low", SERVICES[2], "2026-12-16T15:12:00Z", assignee="PUSR003"),
    _incident("QINC0000", 4150, "Disk usage warning on search-7", "resolved", "low", SERVICES[2], "2026-12-10T09:00:00Z", assignee="PUSR003"),
]

ALERTS = {
    "QINC0003": [
        {"id": "PALT002", "summary": "checkout-api 5xx ratio 7.2% (threshold 5%)", "status": "triggered", "severity": "critical", "created_at": "2026-12-16T20:41:00Z", "body": {"details": {"error_ratio": "7.2%", "top_error": "upstream connect timeout to card-gateway", "region": "us-west-2"}, "cef_details": {"source_origin": "prometheus"}}},
        {"id": "PALT001", "summary": "card-gateway connection pool exhausted", "status": "triggered", "severity": "error", "created_at": "2026-12-16T20:39:00Z", "body": {"details": {"pool": "card-gateway", "in_use": 200, "max": 200}, "cef_details": {"source_origin": "datadog"}}},
    ]
}
NOTES = {
    "QINC0003": [{"content": "Started right after the 20:35 deploy. Checking the gateway pool size change.", "created_at": "2026-12-16T20:47:00Z", "user": {"summary": "Maya Okafor"}}]
}
LOG_ENTRIES = {
    "QINC0003": [
        {"type": "notify_log_entry", "summary": "Notified Maya Okafor by SMS", "created_at": "2026-12-16T20:41:30Z", "agent": {"summary": "Payments"}},
        {"type": "trigger_log_entry", "summary": "Triggered through the Events API", "created_at": "2026-12-16T20:41:00Z", "agent": {"summary": "Prometheus"}},
    ]
}
CHANGE_EVENTS = {
    "QINC0003": [{"timestamp": "2026-12-16T20:35:00Z", "summary": "Deploy checkout-api v412: lower card-gateway pool size", "source": "github-actions", "services": [{"summary": "Payments"}], "links": [{"href": "https://ci.acme.example/checkout-api/412", "text": "build"}]}]
}


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep demo output clean
        pass

    def _send(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlparse(self.path)
        query = parse_qs(url.query)
        path = url.path.rstrip("/")
        if not self.headers.get("Authorization", "").startswith("Token token="):
            return self._send(401, {"error": {"message": "Unauthorized"}})

        if path == "/services":
            needle = (query.get("query") or [""])[0].casefold()
            return self._page("services", [s for s in SERVICES if needle in s["name"].casefold()], query)
        if m := re.fullmatch(r"/services/(\w+)", path):
            found = [s for s in SERVICES if s["id"] == m[1]]
            return self._send(200, {"service": found[0]}) if found else self._not_found()
        if path == "/oncalls":
            policies = query.get("escalation_policy_ids[]") or []
            return self._page("oncalls", [o for o in ONCALLS if o["escalation_policy"]["id"] in policies], query)
        if m := re.fullmatch(r"/users/(\w+)/contact_methods", path):
            return self._send(200, {"contact_methods": CONTACT_METHODS.get(m[1], [])})
        if path == "/incidents":
            statuses = query.get("statuses[]") or ["triggered", "acknowledged", "resolved"]
            rows = [i for i in INCIDENTS if i["status"] in statuses]
            if services := query.get("service_ids[]"):
                rows = [i for i in rows if i["service"]["id"] in services]
            if urgencies := query.get("urgencies[]"):
                rows = [i for i in rows if i["urgency"] in urgencies]
            return self._page("incidents", rows, query)
        if m := re.fullmatch(r"/incidents/(\w+)", path):
            found = [i for i in INCIDENTS if m[1] in (i["id"], str(i["incident_number"]))]
            return self._send(200, {"incident": found[0]}) if found else self._not_found()
        if m := re.fullmatch(r"/incidents/(\w+)/(alerts|notes|log_entries|related_change_events)", path):
            source, key = {
                "alerts": (ALERTS, "alerts"),
                "notes": (NOTES, "notes"),
                "log_entries": (LOG_ENTRIES, "log_entries"),
                "related_change_events": (CHANGE_EVENTS, "change_events"),
            }[m[2]]
            return self._send(200, {key: source.get(m[1], [])})
        return self._not_found()

    def _page(self, key, rows, query):
        limit = int((query.get("limit") or ["25"])[0])
        offset = int((query.get("offset") or ["0"])[0])
        self._send(200, {key: rows[offset : offset + limit], "limit": limit, "offset": offset, "more": offset + limit < len(rows)})

    def _not_found(self):
        self._send(404, {"error": {"message": "Not Found", "code": 2100}})


@contextmanager
def serve():
    """Run the fake API on a free local port. Yields its base URL."""
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()
