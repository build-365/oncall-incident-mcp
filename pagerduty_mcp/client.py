"""Thin PagerDuty REST API client.

Everything that is about *talking to the API* lives here, in one place:
authentication headers, retries, rate limits, error mapping and pagination.
The tools in ``tools.py`` only decide which endpoints to call and how to shape
the answer for a model.
"""

from __future__ import annotations

import time
from typing import Any, Callable

import httpx

BASE_URL = "https://api.pagerduty.com"
MAX_PAGE_SIZE = 100  # PagerDuty's maximum `limit` for classic pagination
RETRY_STATUSES = {429, 500, 502, 503, 504}


class PagerDutyError(Exception):
    """An API call failed. The message is written for the model to read."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class NotFoundError(PagerDutyError):
    """HTTP 404. A subclass so tools can turn it into a more helpful message."""


class PagerDutyClient:
    """Synchronous client for the PagerDuty REST API (read-only calls).

    ``transport`` and ``sleep`` are injectable so tests can mock HTTP and
    record backoff delays instead of really waiting.
    """

    def __init__(
        self,
        token: str,
        base_url: str = BASE_URL,
        timeout: float = 10.0,
        max_retries: int = 3,
        max_retry_wait: float = 30.0,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.max_retries = max_retries
        self.max_retry_wait = max_retry_wait
        self._sleep = sleep
        self._http = httpx.Client(
            base_url=base_url,
            timeout=timeout,
            transport=transport,
            headers={
                "Authorization": f"Token token={token}",
                "Accept": "application/vnd.pagerduty+json;version=2",
            },
        )

    # ------------------------------------------------------------------ GET

    def get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """GET ``path`` and return the parsed JSON body.

        Retries network errors, 429 and 5xx up to ``max_retries`` times. The
        total time spent sleeping is capped at ``max_retry_wait`` seconds: a
        tool call that hangs for a minute is worse for an agent than a clear
        "rate limited, try again in N seconds".
        """
        waited = 0.0
        attempt = 0
        while True:
            response: httpx.Response | None = None
            try:
                response = self._http.get(path, params=params)
            except httpx.TransportError as exc:
                problem = f"network error calling PagerDuty ({exc.__class__.__name__})"
                delay = _backoff(attempt)
            else:
                if response.status_code not in RETRY_STATUSES:
                    if response.is_success:
                        return response.json()
                    raise _error_from_response(response)
                problem = _describe_retryable(response)
                delay = _retry_delay(response, attempt)

            if attempt >= self.max_retries:
                raise PagerDutyError(
                    f"PagerDuty request failed after {attempt + 1} attempts: {problem}.",
                    status_code=response.status_code if response is not None else None,
                )
            if waited + delay > self.max_retry_wait:
                raise PagerDutyError(
                    f"{problem}; PagerDuty asked us to wait about {round(delay)} seconds. "
                    "Tell the user and try again after that.",
                    status_code=response.status_code if response is not None else None,
                )
            self._sleep(delay)
            waited += delay
            attempt += 1

    # ----------------------------------------------------------- pagination

    def paginate(
        self,
        path: str,
        key: str,
        params: dict[str, Any] | None = None,
        max_items: int = 500,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Follow PagerDuty's classic (limit/offset/more) pagination.

        Returns ``(items, truncated)``. ``truncated`` is True when we stopped at
        ``max_items`` while the API still had more: callers pass that on to the
        model so it never mistakes a partial list for the whole list.
        """
        items: list[dict[str, Any]] = []
        offset = 0
        while True:
            page_size = min(MAX_PAGE_SIZE, max_items - len(items))
            page = self.get(path, {**(params or {}), "limit": page_size, "offset": offset})
            batch = page.get(key) or []
            items.extend(batch)
            more = bool(page.get("more"))
            if not more or not batch:
                return items, False
            if len(items) >= max_items:
                return items[:max_items], True
            offset += len(batch)

    def close(self) -> None:
        self._http.close()


# ---------------------------------------------------------------- helpers


def _backoff(attempt: int) -> float:
    """Exponential backoff: 1s, 2s, 4s ... capped at 30s."""
    return float(min(2**attempt, 30))


def _retry_delay(response: httpx.Response, attempt: int) -> float:
    """How long to wait before retrying a 429/5xx response.

    For 429 PagerDuty tells us: the standard ``Retry-After`` header, or its own
    ``ratelimit-reset`` (seconds until the rate-limit window resets).
    """
    if response.status_code == 429:
        for header in ("retry-after", "ratelimit-reset"):
            value = response.headers.get(header)
            if value is None:
                continue
            try:
                return max(float(value), 0.0)
            except ValueError:
                continue
    return _backoff(attempt)


def _describe_retryable(response: httpx.Response) -> str:
    if response.status_code == 429:
        return "PagerDuty rate limit reached (HTTP 429)"
    return f"PagerDuty server error (HTTP {response.status_code})"


def _error_from_response(response: httpx.Response) -> PagerDutyError:
    """Map a non-retryable error response to a message a model can act on."""
    status = response.status_code
    detail = _error_detail(response)
    if status == 401:
        return PagerDutyError(
            "PagerDuty rejected the API token (HTTP 401). Check PAGERDUTY_API_TOKEN.", status
        )
    if status == 403:
        return PagerDutyError(
            f"The API token is not allowed to do this (HTTP 403). {detail}".strip(), status
        )
    if status == 404:
        return NotFoundError(f"Not found (HTTP 404). {detail}".strip(), status)
    return PagerDutyError(f"PagerDuty API error (HTTP {status}). {detail}".strip(), status)


def _error_detail(response: httpx.Response) -> str:
    """Pull the human-readable part out of PagerDuty's error envelope.

    Shape: {"error": {"message": "...", "code": 2001, "errors": ["..."]}}
    """
    try:
        error = response.json().get("error")
    except (ValueError, AttributeError):
        return ""
    if isinstance(error, dict):
        parts = [str(error.get("message") or "")]
        parts += [str(e) for e in (error.get("errors") or [])]
        return "; ".join(p for p in parts if p)
    return str(error or "")
