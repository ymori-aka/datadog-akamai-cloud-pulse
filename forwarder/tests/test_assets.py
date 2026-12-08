import json

import requests_mock
from akamai_cloud_pulse_forwarder.assets import install_assets, monitor_definition
from akamai_cloud_pulse_forwarder.datadog import DatadogClient

from .conftest import ASSETS_DIR, DD, posted

DASHBOARD_TITLE = json.loads((ASSETS_DIR / 'dashboards' / 'akamai_cloud_pulse_overview.json').read_text())['title']
MONITOR_COUNT = len(list((ASSETS_DIR / 'monitors').glob('*.json')))


def _mock_lists(mocker: requests_mock.Mocker, titles: list[str], monitor_names: set[str]) -> None:
    mocker.get(f'{DD}/api/v1/dashboard', json={'dashboards': [{'title': t} for t in titles]})

    def monitors(request: requests_mock.request._RequestObjectProxy, _context: object) -> list[dict[str, str]]:
        name = request.qs['name'][0]
        # requests_mock lower-cases query strings; compare case-insensitively.
        return [{'name': n} for n in monitor_names if n.lower() == name]

    mocker.get(f'{DD}/api/v1/monitor', json=monitors)
    mocker.post(f'{DD}/api/v1/dashboard', json={'url': '/dashboard/abc'})
    mocker.post(f'{DD}/api/v1/monitor', json={'id': 1})


def test_creates_everything_once(requests_mock: requests_mock.Mocker) -> None:
    _mock_lists(requests_mock, ['Something else'], set())
    result = install_assets(DatadogClient(DD, 'k', 'app'), ASSETS_DIR)

    assert result.created[0] == f'dashboard: {DASHBOARD_TITLE}'
    assert len(result.created) == 1 + MONITOR_COUNT
    assert result.skipped == ()
    for monitor in posted(requests_mock, r'/api/v1/monitor$'):
        assert set(monitor) <= {'name', 'type', 'query', 'message', 'tags', 'options', 'priority'}
    assert requests_mock.request_history[0].headers['DD-APPLICATION-KEY'] == 'app'


def test_skips_existing(requests_mock: requests_mock.Mocker) -> None:
    template = json.loads(next((ASSETS_DIR / 'monitors').glob('*.json')).read_text())
    existing_monitor = monitor_definition(template)['name']
    _mock_lists(requests_mock, [DASHBOARD_TITLE], {existing_monitor})

    result = install_assets(DatadogClient(DD, 'k', 'app'), ASSETS_DIR)

    assert f'dashboard: {DASHBOARD_TITLE}' in result.skipped
    assert f'monitor: {existing_monitor}' in result.skipped
    assert len(result.created) == MONITOR_COUNT - 1
    assert posted(requests_mock, r'/api/v1/dashboard$') == []
