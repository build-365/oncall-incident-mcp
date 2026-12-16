"""HTTP concerns: auth headers, retries, rate limits, error mapping, pagination."""

import httpx
import pytest

from pagerduty_mcp.client import NotFoundError, PagerDutyClient, PagerDutyError


def test_sends_auth_and_version_headers(api, client):
    route = api.get("/services").respond(json={"services": []})
    client.get("/services")
    request = route.calls.last.request
    assert request.headers["Authorization"] == "Token token=test-token"
    assert request.headers["Accept"] == "application/vnd.pagerduty+json;version=2"


def test_list_params_are_sent_as_repeated_keys(api, client):
    route = api.get("/incidents").respond(json={"incidents": []})
    client.get("/incidents", {"statuses[]": ["triggered", "acknowledged"]})
    assert route.calls.last.request.url.params.get_list("statuses[]") == [
        "triggered",
        "acknowledged",
    ]


# ------------------------------------------------------------- rate limits


def test_429_waits_for_retry_after_then_succeeds(api, client, sleeps):
    api.get("/services").mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "2"}),
            httpx.Response(200, json={"services": []}),
        ]
    )
    assert client.get("/services") == {"services": []}
    assert sleeps == [2.0]


def test_429_uses_ratelimit_reset_when_no_retry_after(api, client, sleeps):
    api.get("/services").mock(
        side_effect=[
            httpx.Response(429, headers={"ratelimit-reset": "7"}),
            httpx.Response(200, json={"services": []}),
        ]
    )
    client.get("/services")
    assert sleeps == [7.0]


def test_429_without_hint_backs_off_exponentially(api, client, sleeps):
    api.get("/services").mock(
        side_effect=[httpx.Response(429), httpx.Response(429), httpx.Response(200, json={})]
    )
    client.get("/services")
    assert sleeps == [1.0, 2.0]


def test_429_with_a_long_wait_fails_fast_instead_of_hanging(api, client, sleeps):
    api.get("/services").respond(429, headers={"ratelimit-reset": "45"})
    with pytest.raises(PagerDutyError) as err:
        client.get("/services")
    assert sleeps == []  # never slept: 45s is over the 30s budget
    assert "rate limit" in str(err.value)
    assert "45 seconds" in str(err.value)
    assert err.value.status_code == 429


def test_total_wait_is_capped_across_retries(api, sleeps):
    client = PagerDutyClient("t", sleep=sleeps.append, max_retry_wait=5)
    api.get("/services").respond(429, headers={"Retry-After": "3"})
    with pytest.raises(PagerDutyError):
        client.get("/services")
    assert sleeps == [3.0]  # a second 3s wait would exceed the 5s budget


# ------------------------------------------------------- transient failures


def test_5xx_is_retried_then_gives_up_with_a_clear_message(api, client, sleeps):
    route = api.get("/services").respond(503)
    with pytest.raises(PagerDutyError) as err:
        client.get("/services")
    assert route.call_count == 4  # first try + 3 retries
    assert sleeps == [1.0, 2.0, 4.0]
    assert "after 4 attempts" in str(err.value)
    assert "503" in str(err.value)


def test_network_error_is_retried(api, client, sleeps):
    api.get("/services").mock(
        side_effect=[httpx.ConnectError("boom"), httpx.Response(200, json={"services": []})]
    )
    assert client.get("/services") == {"services": []}
    assert sleeps == [1.0]


def test_network_error_message_does_not_leak_internals(api, client):
    api.get("/services").mock(side_effect=httpx.ConnectTimeout("secret-host:443"))
    with pytest.raises(PagerDutyError) as err:
        client.get("/services")
    assert "ConnectTimeout" in str(err.value)
    assert "secret-host" not in str(err.value)


# ------------------------------------------------------------ error mapping


def test_401_points_at_the_token_and_is_not_retried(api, client, sleeps):
    route = api.get("/services").respond(401)
    with pytest.raises(PagerDutyError) as err:
        client.get("/services")
    assert "PAGERDUTY_API_TOKEN" in str(err.value)
    assert route.call_count == 1
    assert sleeps == []


def test_404_raises_not_found(api, client):
    api.get("/services/NOPE1").respond(
        404, json={"error": {"message": "Not Found", "code": 2100}}
    )
    with pytest.raises(NotFoundError) as err:
        client.get("/services/NOPE1")
    assert err.value.status_code == 404


def test_400_includes_pagerduty_error_details(api, client):
    api.get("/incidents").respond(
        400,
        json={"error": {"message": "Invalid Input Provided", "errors": ["Urgency is invalid"]}},
    )
    with pytest.raises(PagerDutyError) as err:
        client.get("/incidents")
    assert "Invalid Input Provided" in str(err.value)
    assert "Urgency is invalid" in str(err.value)


def test_error_with_non_json_body_still_maps(api, client):
    api.get("/incidents").respond(403, text="<html>Forbidden</html>")
    with pytest.raises(PagerDutyError) as err:
        client.get("/incidents")
    assert "403" in str(err.value)


# --------------------------------------------------------------- pagination


def _page(start, n, more):
    return {"services": [{"id": f"S{i}"} for i in range(start, start + n)], "more": more}


def test_paginate_follows_more_until_the_end(api, client):
    route = api.get("/services").mock(
        side_effect=[
            httpx.Response(200, json=_page(0, 100, True)),
            httpx.Response(200, json=_page(100, 30, False)),
        ]
    )
    items, truncated = client.paginate("/services", "services")
    assert len(items) == 130
    assert truncated is False
    offsets = [c.request.url.params["offset"] for c in route.calls]
    assert offsets == ["0", "100"]


def test_paginate_stops_at_max_items_and_reports_truncation(api, client):
    route = api.get("/services").mock(
        side_effect=[
            httpx.Response(200, json=_page(0, 100, True)),
            httpx.Response(200, json=_page(100, 50, True)),
        ]
    )
    items, truncated = client.paginate("/services", "services", max_items=150)
    assert len(items) == 150
    assert truncated is True
    # the last page only asks for what is still needed
    assert [c.request.url.params["limit"] for c in route.calls] == ["100", "50"]


def test_paginate_small_limit_asks_for_a_small_page(api, client):
    route = api.get("/incidents").respond(json={"incidents": [{"id": "I1"}], "more": False})
    items, truncated = client.paginate("/incidents", "incidents", max_items=5)
    assert (items, truncated) == ([{"id": "I1"}], False)
    assert route.calls.last.request.url.params["limit"] == "5"


def test_paginate_stops_on_an_empty_page_even_if_more_is_true(api, client):
    route = api.get("/services").respond(json={"services": [], "more": True})
    items, truncated = client.paginate("/services", "services")
    assert items == []
    assert route.call_count == 1  # no infinite loop on a misbehaving API
