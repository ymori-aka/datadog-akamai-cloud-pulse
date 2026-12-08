import os

import pytest
import requests_mock
from akamai_cloud_pulse_forwarder.main import EXIT_CONFIG, main

from .conftest import DD, VALUE, posted


@pytest.fixture
def environ(monkeypatch: pytest.MonkeyPatch, env: dict[str, str]) -> dict[str, str]:
    for key in list(os.environ):
        if key.startswith(('DD_', 'LINODE_', 'CLOUD_PULSE_')):
            monkeypatch.delenv(key)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return env


def test_once_sends_metrics_and_service_checks(
    environ: dict[str, str], cloud_pulse: requests_mock.Mocker, datadog: requests_mock.Mocker
) -> None:
    assert main(['once']) == 0

    [series] = posted(datadog, r'/api/v2/series$')
    names = {s['metric'] for s in series['series']}
    assert 'akamai_cloud_pulse.dbaas.cpu_usage' in names
    assert {s['points'][0]['value'] for s in series['series']} == {VALUE}
    [checks] = posted(datadog, r'/api/v1/check_run$')
    assert [c['status'] for c in checks] == [0]


def test_invalid_api_key_is_a_config_error(
    environ: dict[str, str], datadog: requests_mock.Mocker, caplog: pytest.LogCaptureFixture
) -> None:
    datadog.get(f'{DD}/api/v1/validate', status_code=403, json={'errors': ['Forbidden']})
    assert main(['once']) == EXIT_CONFIG
    assert 'API key was not accepted' in caplog.text
    assert 'test-api-key' not in caplog.text


def test_missing_token_is_a_config_error(monkeypatch: pytest.MonkeyPatch, environ: dict[str, str]) -> None:
    monkeypatch.delenv('LINODE_TOKEN')
    assert main(['once']) == EXIT_CONFIG


def test_install_assets_needs_app_key(environ: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv('DD_APP_KEY', raising=False)
    assert main(['install-assets']) == EXIT_CONFIG
