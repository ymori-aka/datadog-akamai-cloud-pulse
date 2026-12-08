"""Minimal Datadog API client: metric series, service checks, dashboards and monitors."""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence

import requests

from .__about__ import __version__
from .collector import Gauge, ServiceCheck

# Metric intake type for gauges (https://docs.datadoghq.com/api/latest/metrics/#submit-metrics).
GAUGE_TYPE = 3
# Keeps each request far below the 5 MB uncompressed intake limit.
SERIES_PER_REQUEST = 500
# Datadog truncates service check messages; keep them short and predictable.
MAX_MESSAGE_LENGTH = 500
RETRY_STATUSES = frozenset({408, 429, 500, 502, 503, 504})
RETRY_DELAYS_SECONDS = (1, 2, 4)
TIMEOUT_SECONDS = 30


class DatadogError(Exception):
    """A Datadog API request failed."""


def _chunks[T](items: Sequence[T], size: int) -> list[Sequence[T]]:
    return [items[i : i + size] for i in range(0, len(items), size)]


def series_payload(gauges: Sequence[Gauge], timestamp: int) -> dict[str, object]:
    # No `resources` with a host: like `empty_default_hostname` in the Agent, the
    # metrics describe managed services, not the machine running the forwarder.
    return {
        'series': [
            {
                'metric': g.name,
                'type': GAUGE_TYPE,
                'points': [{'timestamp': timestamp, 'value': g.value}],
                'tags': list(g.tags),
            }
            for g in gauges
        ]
    }


def check_run_payload(checks: Sequence[ServiceCheck], timestamp: int) -> list[dict[str, object]]:
    payload: list[dict[str, object]] = []
    for c in checks:
        # An empty host_name is what the Agent sends for checks without a host.
        item: dict[str, object] = {
            'check': c.name,
            'host_name': '',
            'status': c.status,
            'tags': list(c.tags),
            'timestamp': timestamp,
        }
        if c.message:
            item['message'] = c.message[:MAX_MESSAGE_LENGTH]
        payload.append(item)
    return payload


def _error_detail(response: requests.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text[:200]
    if isinstance(body, dict):
        errors = body.get('errors')
        if isinstance(errors, list):
            return '; '.join(str(e) for e in errors)
    return str(body)[:200]


class DatadogClient:
    def __init__(
        self,
        api_url: str,
        api_key: str,
        app_key: str | None = None,
        session: requests.Session | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._api_url = api_url.rstrip('/')
        self._session = session or requests.Session()
        self._sleep = sleep
        self._headers = {
            'DD-API-KEY': api_key,
            'Content-Type': 'application/json',
            'User-Agent': f'akamai-cloud-pulse-forwarder/{__version__}',
        }
        if app_key:
            self._headers['DD-APPLICATION-KEY'] = app_key

    def _request(self, method: str, path: str, json: object = None, params: dict[str, str] | None = None) -> object:
        url = f'{self._api_url}{path}'
        last_error = ''
        attempts = 0
        for delay in (*RETRY_DELAYS_SECONDS, None):
            attempts += 1
            try:
                response = self._session.request(
                    method, url, json=json, params=params, headers=self._headers, timeout=TIMEOUT_SECONDS
                )
            except requests.RequestException as e:
                last_error = f'{type(e).__name__}: {e}'
            else:
                if response.status_code < 400:
                    return response.json() if response.content else None
                detail = _error_detail(response)
                if response.status_code in (401, 403):
                    raise DatadogError(f'{method} {path} was rejected ({response.status_code}): {detail}')
                if response.status_code not in RETRY_STATUSES:
                    raise DatadogError(f'{method} {path} failed ({response.status_code}): {detail}')
                last_error = f'{response.status_code}: {detail}'
            if delay is None:
                break
            self._sleep(delay)
        raise DatadogError(f'{method} {path} failed after {attempts} attempts ({last_error})')

    def validate_api_key(self) -> None:
        try:
            body = self._request('GET', '/api/v1/validate')
        except DatadogError as e:
            raise DatadogError(f'The Datadog API key was not accepted for this site: {e}')
        if not (isinstance(body, dict) and body.get('valid') is True):
            raise DatadogError('The Datadog API key was not accepted for this site')

    def submit_gauges(self, gauges: Sequence[Gauge], timestamp: int) -> None:
        for chunk in _chunks(gauges, SERIES_PER_REQUEST):
            self._request('POST', '/api/v2/series', json=series_payload(chunk, timestamp))

    def submit_service_checks(self, checks: Sequence[ServiceCheck], timestamp: int) -> None:
        if checks:
            self._request('POST', '/api/v1/check_run', json=check_run_payload(checks, timestamp))

    # ---- assets (need an application key) --------------------------------

    def dashboard_titles(self) -> set[str]:
        body = self._request('GET', '/api/v1/dashboard')
        dashboards = body.get('dashboards', []) if isinstance(body, dict) else []
        return {str(d.get('title')) for d in dashboards if isinstance(d, dict)}

    def create_dashboard(self, definition: dict[str, object]) -> str:
        body = self._request('POST', '/api/v1/dashboard', json=definition)
        return str(body.get('url', '')) if isinstance(body, dict) else ''

    def monitor_exists(self, name: str) -> bool:
        body = self._request('GET', '/api/v1/monitor', params={'name': name})
        return isinstance(body, list) and any(isinstance(m, dict) and m.get('name') == name for m in body)

    def create_monitor(self, definition: dict[str, object]) -> int:
        body = self._request('POST', '/api/v1/monitor', json=definition)
        return int(body.get('id', 0)) if isinstance(body, dict) else 0
