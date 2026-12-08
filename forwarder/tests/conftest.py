from __future__ import annotations

import json
import re
import time
from pathlib import Path

import pytest
import requests_mock

# Reuse the check's live-API fixtures so both test suites describe the same API.
CHECK_FIXTURES = Path(__file__).resolve().parents[2] / 'akamai_cloud_pulse' / 'tests' / 'fixtures'
ASSETS_DIR = Path(__file__).resolve().parents[2] / 'akamai_cloud_pulse' / 'assets'
LINODE = 'https://api.linode.com/v4'
MONITOR = 'https://monitor-api.linode.com/v2'
DD = 'https://api.ap1.datadoghq.com'
VALUE = 42.0


def load_fixture(name: str) -> object:
    return json.loads((CHECK_FIXTURES / name).read_text())


def metrics_response(request: requests_mock.request._RequestObjectProxy, _context: object) -> dict[str, object]:
    body = request.json()
    now = int(time.time())
    step = body['time_granularity']['value'] * 60
    # Two complete buckets and the newest (partial) one, which must never be sent.
    values = [[now - step * 2 - 3, str(VALUE)], [now - step - 3, str(VALUE)], [now - 3, '0']]
    result = [
        {
            'metric': {
                'metric_name': f"{m['aggregate_function']}_{m['name']}",
                'entity_id': str(e),
                'node_type': 'primary',
            },
            'values': values,
        }
        for m in body['metrics']
        for e in body['entity_ids']
    ]
    return {'data': {'result': result, 'resultType': 'matrix'}, 'isPartial': False, 'status': 'success'}


@pytest.fixture
def env() -> dict[str, str]:
    return {
        'LINODE_TOKEN': 'test-pat',
        'DD_API_KEY': 'test-api-key',
        'DD_SITE': 'ap1.datadoghq.com',
        'CLOUD_PULSE_SERVICES': 'dbaas',
    }


@pytest.fixture
def cloud_pulse(requests_mock: requests_mock.Mocker) -> requests_mock.Mocker:
    """A fake Linode / Cloud Pulse API that serves Managed Database metrics."""
    requests_mock.get(f'{LINODE}/databases/instances', json=load_fixture('databases_instances.json'))
    requests_mock.get(
        f'{LINODE}/monitor/services/dbaas/metric-definitions', json=load_fixture('dbaas_metric_definitions.json')
    )
    requests_mock.post(f'{LINODE}/monitor/services/dbaas/token', json={'token': 'cp-token'})
    requests_mock.post(f'{MONITOR}/monitor/services/dbaas/metrics', json=metrics_response)
    return requests_mock


@pytest.fixture
def datadog(requests_mock: requests_mock.Mocker) -> requests_mock.Mocker:
    requests_mock.get(f'{DD}/api/v1/validate', json={'valid': True})
    requests_mock.post(f'{DD}/api/v2/series', status_code=202, json={'errors': []})
    requests_mock.post(f'{DD}/api/v1/check_run', status_code=202, json={'status': 'ok'})
    return requests_mock


def posted(mocker: requests_mock.Mocker, pattern: str) -> list[object]:
    return [r.json() for r in mocker.request_history if r.method == 'POST' and re.search(pattern, r.url)]
