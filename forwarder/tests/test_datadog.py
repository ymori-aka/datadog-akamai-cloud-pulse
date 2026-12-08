import pytest
import requests_mock
from akamai_cloud_pulse_forwarder.collector import Gauge, ServiceCheck
from akamai_cloud_pulse_forwarder.datadog import SERIES_PER_REQUEST, DatadogClient, DatadogError

from .conftest import DD, posted


def _client(app_key: str | None = None) -> tuple[DatadogClient, list[float]]:
    sleeps: list[float] = []
    return DatadogClient(DD, 'test-api-key', app_key, sleep=sleeps.append), sleeps


def test_gauges_are_sent_without_host_and_in_chunks(datadog: requests_mock.Mocker) -> None:
    client, _ = _client()
    gauges = [Gauge(f'akamai_cloud_pulse.test.m{i}', float(i), ('a:b',)) for i in range(SERIES_PER_REQUEST + 1)]
    client.submit_gauges(gauges, 1_700_000_000)

    payloads = posted(datadog, r'/api/v2/series$')
    assert [len(p['series']) for p in payloads] == [SERIES_PER_REQUEST, 1]
    first = payloads[0]['series'][0]
    assert first == {
        'metric': 'akamai_cloud_pulse.test.m0',
        'type': 3,
        'points': [{'timestamp': 1_700_000_000, 'value': 0.0}],
        'tags': ['a:b'],
    }
    assert 'resources' not in first
    assert datadog.request_history[0].headers['DD-API-KEY'] == 'test-api-key'


def test_service_checks_use_an_empty_host(datadog: requests_mock.Mocker) -> None:
    client, _ = _client()
    long_message = 'x' * 1000
    client.submit_service_checks(
        [ServiceCheck('akamai_cloud_pulse.can_connect', 2, ('service_type:dbaas',), long_message)], 1
    )
    [payload] = posted(datadog, r'/api/v1/check_run$')
    assert payload[0]['host_name'] == ''
    assert payload[0]['status'] == 2
    assert len(payload[0]['message']) == 500


def test_no_request_without_service_checks(datadog: requests_mock.Mocker) -> None:
    client, _ = _client()
    client.submit_service_checks([], 1)
    assert posted(datadog, r'/api/v1/check_run$') == []


def test_retries_transient_errors(datadog: requests_mock.Mocker) -> None:
    datadog.post(f'{DD}/api/v2/series', [{'status_code': 503, 'text': 'busy'}, {'status_code': 202, 'json': {}}])
    client, sleeps = _client()
    client.submit_gauges([Gauge('m', 1.0, ())], 1)
    assert sleeps == [1]


def test_gives_up_after_retries(datadog: requests_mock.Mocker) -> None:
    datadog.post(f'{DD}/api/v2/series', status_code=500, json={'errors': ['boom']})
    client, sleeps = _client()
    with pytest.raises(DatadogError, match=r'failed after 4 attempts \(500: boom\)'):
        client.submit_gauges([Gauge('m', 1.0, ())], 1)
    assert sleeps == [1, 2, 4]


def test_rejected_key_is_not_retried(datadog: requests_mock.Mocker) -> None:
    datadog.post(f'{DD}/api/v2/series', status_code=403, json={'errors': ['Forbidden']})
    client, sleeps = _client()
    with pytest.raises(DatadogError, match=r'rejected \(403\): Forbidden'):
        client.submit_gauges([Gauge('m', 1.0, ())], 1)
    assert sleeps == []


def test_validate_api_key(datadog: requests_mock.Mocker) -> None:
    client, _ = _client()
    client.validate_api_key()

    datadog.get(f'{DD}/api/v1/validate', status_code=403, json={'errors': ['Forbidden']})
    with pytest.raises(DatadogError, match='API key was not accepted'):
        client.validate_api_key()
