import requests_mock
from akamai_cloud_pulse_forwarder.collector import Collector
from akamai_cloud_pulse_forwarder.config import load_config

from .conftest import LINODE, VALUE


def test_collect_captures_check_submissions(env: dict[str, str], cloud_pulse: requests_mock.Mocker) -> None:
    collector = Collector(load_config(env).check_instance())
    collection = collector.collect()

    assert collection.error is None
    names = {g.name for g in collection.gauges}
    assert 'akamai_cloud_pulse.dbaas.cpu_usage' in names
    assert all(n.startswith('akamai_cloud_pulse.dbaas.') for n in names)
    # Only the newest complete bucket is sent, never the partial one that reads 0.
    assert {g.value for g in collection.gauges} == {VALUE}

    cpu = next(g for g in collection.gauges if g.name == 'akamai_cloud_pulse.dbaas.cpu_usage')
    assert 'entity_label:orders-db' in cpu.tags
    assert 'region:us-ord' in cpu.tags

    [service_check] = collection.service_checks
    assert service_check.name == 'akamai_cloud_pulse.can_connect'
    assert service_check.status == 0
    assert service_check.tags == ('service_type:dbaas',)


def test_collect_is_reset_between_runs(env: dict[str, str], cloud_pulse: requests_mock.Mocker) -> None:
    collector = Collector(load_config(env).check_instance())
    assert collector.collect().gauges
    # The check throttles to one query per bucket, so an immediate second run sends nothing new.
    second = collector.collect()
    assert second.gauges == ()
    assert len(second.service_checks) == 1


def test_rejected_token_is_reported(env: dict[str, str], cloud_pulse: requests_mock.Mocker) -> None:
    cloud_pulse.get(
        f'{LINODE}/monitor/services/dbaas/metric-definitions',
        status_code=401,
        json={'errors': [{'reason': 'Invalid Token'}]},
    )
    collection = Collector(load_config(env).check_instance()).collect()

    assert collection.gauges == ()
    [service_check] = collection.service_checks
    assert service_check.status == 2
    assert 'Unauthorized' in (service_check.message or '')
    assert 'test-pat' not in (service_check.message or '')
