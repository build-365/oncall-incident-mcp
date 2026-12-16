"""One live, read-only check against the real PagerDuty API.

Skipped unless PAGERDUTY_API_TOKEN is set, so the default test run needs no
network and no secret:

    PAGERDUTY_API_TOKEN=<token> pytest -m integration -v
"""

import os

import pytest

from pagerduty_mcp import tools
from pagerduty_mcp.client import PagerDutyClient

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not os.environ.get("PAGERDUTY_API_TOKEN"), reason="PAGERDUTY_API_TOKEN is not set"
    ),
]


@pytest.fixture(scope="module")
def live():
    client = PagerDutyClient(os.environ["PAGERDUTY_API_TOKEN"])
    yield client
    client.close()


def test_live_open_incidents_then_context_then_on_call(live):
    listing = tools.list_open_incidents(live, limit=5)
    assert listing["count"] == len(listing["incidents"]) <= 5
    for inc in listing["incidents"]:
        assert inc["status"] in ("triggered", "acknowledged")
        assert isinstance(inc["acknowledged"], bool)

    services, _ = live.paginate("/services", "services", max_items=1)
    if services:
        on_call = tools.who_is_on_call(live, services[0]["id"])
        assert on_call["service"]["id"] == services[0]["id"]
        for person in on_call["on_call"]:
            assert set(person["contact_methods"]) == {"email", "phone", "sms"}

    if listing["incidents"]:
        context = tools.get_incident_context(live, listing["incidents"][0]["id"])
        assert context["incident"]["id"] == listing["incidents"][0]["id"]
        for section in ("alerts", "notes", "timeline", "related_changes"):
            assert isinstance(context[section], list)
