"""Shared fixtures. No test in this folder (except test_integration.py, which is
skipped without a token) touches the network: respx intercepts every httpx call."""

import pytest
import respx

from pagerduty_mcp.client import BASE_URL, PagerDutyClient


@pytest.fixture
def api():
    """Mock of https://api.pagerduty.com. Unmocked routes fail the test."""
    with respx.mock(base_url=BASE_URL, assert_all_called=False) as router:
        yield router


@pytest.fixture
def sleeps():
    """Backoff delays the client asked for (recorded instead of really sleeping)."""
    return []


@pytest.fixture
def client(sleeps):
    c = PagerDutyClient("test-token", sleep=sleeps.append)
    yield c
    c.close()
