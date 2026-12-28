# (C) Datadog, Inc. 2026-present
# All rights reserved
# Licensed under a 3-clause BSD style license (see LICENSE)
import time
from datetime import datetime
from typing import Callable

import pytest

from datadog_checks.akamai_cloud_pulse import AkamaiCloudPulseCheck
from datadog_checks.akamai_cloud_pulse.check import _pick_aggregate, _scrape_seconds
from datadog_checks.base import AgentCheck
from datadog_checks.base.stubs.aggregator import AggregatorStub
from datadog_checks.base.types import InstanceType
from datadog_checks.dev.utils import get_metadata_metrics

from .conftest import COMPLETE_VALUE, FakeCloudPulse, load_fixture

pytestmark = pytest.mark.unit


BLOCKSTORAGE_LATENCY = {
    f'akamai_cloud_pulse.blockstorage.{op}_latency_{p}'
    for op in ('read', 'write')
    for p in ('p50', 'p90', 'p95', 'p99')
}


def _metric_requests(fake: FakeCloudPulse) -> list[dict]:
    return [body for method, url, body, _ in fake.requests if url.endswith('/metrics')]


def test_check_collects_all_metrics(
    dd_run_check: Callable[..., None], aggregator: AggregatorStub, instance: InstanceType, fake_api: FakeCloudPulse
) -> None:
    check = AkamaiCloudPulseCheck('akamai_cloud_pulse', {}, [instance])
    dd_run_check(check)

    aggregator.assert_metrics_using_metadata(get_metadata_metrics())

    # Only the last complete bucket is submitted, never the partial one.
    aggregator.assert_metric(
        'akamai_cloud_pulse.dbaas.cpu_usage',
        value=COMPLETE_VALUE,
        count=1,
        tags=[
            'team:test',
            'entity_id:1001',
            'entity_label:orders-db',
            'region:us-ord',
            'engine:postgresql',
            'engine_version:18.6',
            'node_id:primary-1',
            'node_type:primary',
            'aggregate_function:avg',
        ],
    )
    aggregator.assert_metric(
        'akamai_cloud_pulse.nodebalancer.ingress_traffic_rate',
        value=COMPLETE_VALUE,
        count=1,
        tags=[
            'team:test',
            'entity_id:2001',
            'entity_label:lke100-abc',
            'region:us-ord',
            'lke_cluster_id:100',
            'lke_cluster:shop',
            'config_id:9001',
            'port:443',
            'protocol:tcp',
            'aggregate_function:sum',
        ],
    )
    aggregator.assert_metric_has_tag('akamai_cloud_pulse.nodebalancer.ingress_traffic_rate', 'entity_id:2002')
    aggregator.assert_metric(
        'akamai_cloud_pulse.objectstorage.bucket_size',
        value=COMPLETE_VALUE,
        count=1,
        tags=[
            'team:test',
            'entity_id:assets.us-ord-1.linodeobjects.com',
            'bucket:assets',
            'region:us-ord',
            'endpoint:us-ord-1.linodeobjects.com',
            'aggregate_function:avg',
        ],
    )
    aggregator.assert_metric(
        'akamai_cloud_pulse.lke.ready_worker_nodes',
        value=COMPLETE_VALUE,
        count=1,
        tags=[
            'team:test',
            'entity_id:300',
            'entity_label:enterprise-a',
            'region:us-ord',
            'kubernetes_version:v1.33.1+lke1',
            'aggregate_function:avg',
        ],
    )
    # One series per Linode (7001 in us-ord, 7002 in us-sea).
    aggregator.assert_metric('akamai_cloud_pulse.linode.cpu_usage_pct', value=COMPLETE_VALUE, count=2)
    for tag in ('entity_id:7001', 'entity_label:web-1', 'instance_type:g6-nanode-1', 'aggregate_function:avg'):
        aggregator.assert_metric_has_tag('akamai_cloud_pulse.linode.cpu_usage_pct', tag)
    aggregator.assert_metric_has_tag('akamai_cloud_pulse.linode.cpu_usage_pct', 'lke_cluster_id:100')
    aggregator.assert_metric_has_tag('akamai_cloud_pulse.linode.disk_io_rate_iops', 'disk_device:sda')
    aggregator.assert_metric_has_tag('akamai_cloud_pulse.linode.network_traffic_rate_kbps', 'pattern:publicin')
    aggregator.assert_metric(
        'akamai_cloud_pulse.blockstorage.read_ops',
        value=COMPLETE_VALUE,
        count=1,
        tags=[
            'team:test',
            'entity_id:8001',
            'region:us-ord',
            'entity_label:web-data',
            'linode_label:web-1',
            'linode_id:7001',
            'aggregate_function:sum',
        ],
    )
    aggregator.assert_metric_has_tag('akamai_cloud_pulse.blockstorage.write_bytes', 'aggregate_function:sum')
    # Volume latency percentiles are left out unless requested (see test_default_excluded_metrics).
    for name in BLOCKSTORAGE_LATENCY:
        aggregator.assert_metric(name, count=0)
    # Detached volumes are not monitored.
    for metric in aggregator.metrics('akamai_cloud_pulse.blockstorage.read_ops'):
        assert 'entity_id:8002' not in metric.tags
    # Log streams carry no region and are queried together; destination details are never tagged.
    aggregator.assert_metric(
        'akamai_cloud_pulse.logs.success_upload_count',
        value=COMPLETE_VALUE,
        count=2,
    )
    aggregator.assert_metric_has_tag('akamai_cloud_pulse.logs.success_upload_count', 'entity_id:501')
    aggregator.assert_metric_has_tag('akamai_cloud_pulse.logs.success_upload_count', 'entity_label:audit-to-bucket')
    aggregator.assert_metric_has_tag('akamai_cloud_pulse.logs.success_upload_count', 'stream_type:audit_logs')
    aggregator.assert_metric_has_tag('akamai_cloud_pulse.logs.success_upload_count', 'stream_status:provisioning')
    for metric in aggregator.metrics('akamai_cloud_pulse.logs.success_upload_count'):
        assert not any(leak in t for t in metric.tags for leak in ('REDACTED', 'linodeobjects', 'destination'))
    # Standard LKE clusters have no Cloud Pulse metrics and are skipped.
    for metric in aggregator.metrics('akamai_cloud_pulse.lke.ready_worker_nodes'):
        assert 'entity_id:302' not in metric.tags
    aggregator.assert_metric_has_tag('akamai_cloud_pulse.objectstorage.requests_num', 'request_type:get')
    aggregator.assert_metric_has_tag('akamai_cloud_pulse.objectstorage.responses_num', 'response_type:2xx')
    # A region without Object Storage data produces no metrics and no error.
    for metric in aggregator.metrics('akamai_cloud_pulse.objectstorage.bucket_size'):
        assert 'bucket:archive' not in metric.tags
    # Suspended databases are not monitored.
    for metric in aggregator.metrics('akamai_cloud_pulse.dbaas.cpu_usage'):
        assert 'entity_id:1003' not in metric.tags

    for service_type in ('dbaas', 'nodebalancer', 'objectstorage', 'lke', 'logs', 'linode', 'blockstorage'):
        aggregator.assert_service_check(
            'akamai_cloud_pulse.can_connect',
            AgentCheck.OK,
            tags=[f'service_type:{service_type}', 'team:test'],
            count=1,
        )
    # Every metric declared in metadata.csv is emitted, except those collected only on request.
    for name in get_metadata_metrics():
        if name not in BLOCKSTORAGE_LATENCY:
            aggregator.assert_metric(name, at_least=1)
    aggregator.assert_all_metrics_covered()


def test_requests_respect_api_limits(
    dd_run_check: Callable[..., None], instance: InstanceType, fake_api: FakeCloudPulse
) -> None:
    check = AkamaiCloudPulseCheck('akamai_cloud_pulse', {}, [instance])
    dd_run_check(check)

    bodies = _metric_requests(fake_api)
    # 7 dbaas metrics for every engine -> 2 requests (one region),
    # 9 PostgreSQL + 9 MySQL + 7 Valkey metrics -> 2 requests each,
    # 15 nodebalancer metrics -> 3 requests x 2 regions,
    # 21 objectstorage metrics in 3 scrape intervals (2 + 1 + 18 metrics) -> 1 + 1 + 4 requests x 2 regions,
    # 1 objectstorage metric per endpoint -> 1 request x 2 regions,
    # 5 lke metrics -> 1 request x 2 regions,
    # 3 logs metrics -> 1 request (log streams have no region),
    # 3 linode metrics -> 1 request x 2 regions,
    # 4 blockstorage metrics (latency percentiles excluded) -> 1 request (one attached volume).
    assert len(bodies) == 2 + 6 + 6 + 12 + 2 + 2 + 1 + 2 + 1
    for body in bodies:
        assert len(body['metrics']) <= 5
        if body['metrics'][0]['name'] == 'obj_concurrent_connections':
            assert body['group_by'] == ['endpoint']
            assert 'entity_ids' not in body
        else:
            assert body['group_by'][0] == 'entity_id'
        for metric in body['metrics']:
            if metric['name'] == 'cpu_usage':
                assert metric['aggregate_function'] == 'avg'
            if metric['name'] == 'nb_ingress_traffic_rate':
                assert metric['aggregate_function'] == 'sum'
    nb = [b for b in bodies if b['metrics'][0]['name'].startswith('nb_')]
    assert all(b['time_granularity'] == {'unit': 'min', 'value': 5} for b in nb)
    obj = [b for b in bodies if b['metrics'][0]['name'].startswith('obj_')]
    assert all(b['entity_region'] in ('us-ord', 'us-sea') for b in obj)
    size = [b for b in obj if b['metrics'][0]['name'] == 'obj_bucket_size']
    assert all(b['time_granularity'] == {'unit': 'min', 'value': 60} for b in size)
    # dbaas: one token per region; nodebalancer and lke: two regions each;
    # logs: one token; objectstorage: one account-wide token;
    # linode: two regions; blockstorage: one region.
    assert fake_api.issued_tokens == 10
    token_bodies = [body for _, url, body, _ in fake_api.requests if url.endswith('/objectstorage/token')]
    assert token_bodies == [{}]


def test_failing_region_does_not_block_others(
    dd_run_check: Callable[..., None], aggregator: AggregatorStub, fake_api: FakeCloudPulse
) -> None:
    fake_api.failing_region = 'us-sea'
    instance = {'personal_access_token': 'test-pat', 'services': [{'service_type': 'nodebalancer'}]}
    check = AkamaiCloudPulseCheck('akamai_cloud_pulse', {}, [instance])
    dd_run_check(check)

    aggregator.assert_metric_has_tag('akamai_cloud_pulse.nodebalancer.ingress_traffic_rate', 'entity_id:2001')
    for metric in aggregator.metrics('akamai_cloud_pulse.nodebalancer.ingress_traffic_rate'):
        assert 'entity_id:2002' not in metric.tags
    aggregator.assert_service_check('akamai_cloud_pulse.can_connect', AgentCheck.CRITICAL, count=1)


def test_hourly_metrics_are_not_queried_every_run(
    dd_run_check: Callable[..., None], aggregator: AggregatorStub, fake_api: FakeCloudPulse, monkeypatch
) -> None:
    instance = {'personal_access_token': 'test-pat', 'services': [{'service_type': 'objectstorage'}]}
    check = AkamaiCloudPulseCheck('akamai_cloud_pulse', {}, [instance])
    dd_run_check(check)
    aggregator.reset()

    # Two minutes later only the per-minute metrics are due again.
    real_time = time.time
    monkeypatch.setattr(time, 'time', lambda: real_time() + 120)
    before = len(_metric_requests(fake_api))
    dd_run_check(check)
    queried = {m['name'] for b in _metric_requests(fake_api)[before:] for m in b['metrics']}
    assert 'obj_requests_get' in queried
    assert 'obj_bucket_size' not in queried
    assert 'obj_ttfb_average' not in queried
    assert not aggregator.metrics('akamai_cloud_pulse.objectstorage.bucket_size')


def test_objectstorage_entity_filters(
    dd_run_check: Callable[..., None], aggregator: AggregatorStub, fake_api: FakeCloudPulse
) -> None:
    instance = {
        'personal_access_token': 'test-pat',
        'services': [
            {
                'service_type': 'objectstorage',
                'entity_ids': ['logs.us-ord-1.linodeobjects.com', 'archive.us-sea-1.linodeobjects.com'],
                'entity_regions': ['us-ord'],
                'metrics': ['obj_bucket_size'],
            }
        ],
    }
    check = AkamaiCloudPulseCheck('akamai_cloud_pulse', {}, [instance])
    dd_run_check(check)

    bodies = _metric_requests(fake_api)
    assert [(b['entity_region'], b['entity_ids']) for b in bodies] == [('us-ord', ['logs.us-ord-1.linodeobjects.com'])]
    aggregator.assert_metric('akamai_cloud_pulse.objectstorage.bucket_size', count=1)
    aggregator.assert_metric_has_tag('akamai_cloud_pulse.objectstorage.bucket_size', 'bucket:logs')


def test_entity_regions_rejected_for_other_services(
    dd_run_check: Callable[..., None], fake_api: FakeCloudPulse
) -> None:
    instance = {
        'personal_access_token': 'test-pat',
        'services': [{'service_type': 'dbaas', 'entity_regions': ['us-ord']}],
    }
    check = AkamaiCloudPulseCheck('akamai_cloud_pulse', {}, [instance])
    with pytest.raises(Exception, match='only supported for objectstorage'):
        dd_run_check(check)


def test_second_run_is_throttled(
    dd_run_check: Callable[..., None], aggregator: AggregatorStub, instance: InstanceType, fake_api: FakeCloudPulse
) -> None:
    check = AkamaiCloudPulseCheck('akamai_cloud_pulse', {}, [instance])
    dd_run_check(check)
    first = len(_metric_requests(fake_api))
    aggregator.reset()

    dd_run_check(check)
    assert len(_metric_requests(fake_api)) == first
    assert not aggregator.metric_names
    aggregator.assert_service_check('akamai_cloud_pulse.can_connect', AgentCheck.OK, count=7)


def test_explicit_entities_and_metrics(
    dd_run_check: Callable[..., None], aggregator: AggregatorStub, fake_api: FakeCloudPulse
) -> None:
    instance = {
        'personal_access_token': 'test-pat',
        'services': [
            {'service_type': 'dbaas', 'entity_ids': [1002, 4242], 'metrics': ['cpu_usage', 'no_such_metric']},
        ],
    }
    check = AkamaiCloudPulseCheck('akamai_cloud_pulse', {}, [instance])
    dd_run_check(check)

    bodies = _metric_requests(fake_api)
    # 4242 is not discovered, so its region is unknown and it is queried on its own.
    assert sorted(b['entity_ids'] for b in bodies) == [[1002], [4242]]
    assert all([m['name'] for m in b['metrics']] == ['cpu_usage'] for b in bodies)

    aggregator.assert_metric('akamai_cloud_pulse.dbaas.cpu_usage', count=2)
    aggregator.assert_metric_has_tag('akamai_cloud_pulse.dbaas.cpu_usage', 'entity_label:cache')
    # An entity missing from discovery still gets its ID tag.
    aggregator.assert_metric_has_tag('akamai_cloud_pulse.dbaas.cpu_usage', 'entity_id:4242')
    aggregator.assert_all_metrics_covered()


def test_default_excluded_metrics(
    dd_run_check: Callable[..., None], aggregator: AggregatorStub, fake_api: FakeCloudPulse
) -> None:
    instance = {
        'personal_access_token': 'test-pat',
        'services': [{'service_type': 'blockstorage', 'metrics': ['volume_read_latency_p99', 'volume_read_ops']}],
    }
    check = AkamaiCloudPulseCheck('akamai_cloud_pulse', {}, [instance])
    dd_run_check(check)

    # Listing an excluded metric in `metrics` collects it.
    aggregator.assert_metric('akamai_cloud_pulse.blockstorage.read_latency_p99', value=COMPLETE_VALUE, count=1)
    aggregator.assert_metric('akamai_cloud_pulse.blockstorage.read_ops', count=1)
    aggregator.assert_all_metrics_covered()


def test_unauthorized_pat_reports_critical(
    dd_run_check: Callable[..., None], aggregator: AggregatorStub, instance: InstanceType, fake_api: FakeCloudPulse
) -> None:
    fake_api.pat_status = 401
    check = AkamaiCloudPulseCheck('akamai_cloud_pulse', {}, [instance])
    dd_run_check(check)

    assert not aggregator.metric_names
    aggregator.assert_service_check('akamai_cloud_pulse.can_connect', AgentCheck.CRITICAL, count=7)


def test_token_only_collects_every_service(
    dd_run_check: Callable[..., None], aggregator: AggregatorStub, fake_api: FakeCloudPulse
) -> None:
    check = AkamaiCloudPulseCheck('akamai_cloud_pulse', {}, [{'personal_access_token': 'test-pat'}])
    dd_run_check(check)

    for service_type in ('dbaas', 'nodebalancer', 'objectstorage', 'lke', 'logs', 'linode', 'blockstorage'):
        aggregator.assert_service_check(
            'akamai_cloud_pulse.can_connect', AgentCheck.OK, tags=[f'service_type:{service_type}'], count=1
        )
    aggregator.assert_metric('akamai_cloud_pulse.dbaas.cpu_usage')
    aggregator.assert_metric('akamai_cloud_pulse.linode.cpu_usage_pct')


def test_token_only_skips_services_without_scope(
    dd_run_check: Callable[..., None], aggregator: AggregatorStub, fake_api: FakeCloudPulse
) -> None:
    fake_api.unauthorized_paths = {'/v4/linode/instances', '/v4/volumes'}
    check = AkamaiCloudPulseCheck('akamai_cloud_pulse', {}, [{'personal_access_token': 'test-pat'}])
    dd_run_check(check)

    aggregator.assert_service_check('akamai_cloud_pulse.can_connect', AgentCheck.CRITICAL, count=0)
    aggregator.assert_service_check('akamai_cloud_pulse.can_connect', AgentCheck.OK, count=5)
    skipped = ('akamai_cloud_pulse.linode.', 'akamai_cloud_pulse.blockstorage.')
    assert not [m for m in aggregator.metric_names if m.startswith(skipped)]
    aggregator.assert_metric('akamai_cloud_pulse.dbaas.cpu_usage')

    # Skipped services are not listed again until the entity refresh interval passes.
    listed = len([r for r in fake_api.requests if '/v4/linode/instances' in r[1]])
    aggregator.reset()
    dd_run_check(check)
    assert len([r for r in fake_api.requests if '/v4/linode/instances' in r[1]]) == listed


def test_token_only_invalid_token_reports_critical(
    dd_run_check: Callable[..., None], aggregator: AggregatorStub, fake_api: FakeCloudPulse
) -> None:
    fake_api.pat_status = 401
    check = AkamaiCloudPulseCheck('akamai_cloud_pulse', {}, [{'personal_access_token': 'test-pat'}])
    dd_run_check(check)

    aggregator.assert_service_check('akamai_cloud_pulse.can_connect', AgentCheck.CRITICAL, count=7)


def test_expired_token_is_renewed_once(
    dd_run_check: Callable[..., None], aggregator: AggregatorStub, fake_api: FakeCloudPulse
) -> None:
    fake_api.metrics_401_once = True
    instance = {
        'personal_access_token': 'test-pat',
        'services': [{'service_type': 'dbaas', 'metrics': ['cpu_usage']}],
    }
    check = AkamaiCloudPulseCheck('akamai_cloud_pulse', {}, [instance])
    dd_run_check(check)

    assert fake_api.issued_tokens == 2
    aggregator.assert_metric('akamai_cloud_pulse.dbaas.cpu_usage', value=COMPLETE_VALUE)
    aggregator.assert_service_check('akamai_cloud_pulse.can_connect', AgentCheck.OK)


def test_unsupported_service_type(dd_run_check: Callable[..., None], fake_api: FakeCloudPulse) -> None:
    instance = {'personal_access_token': 'test-pat', 'services': [{'service_type': 'inference'}]}
    check = AkamaiCloudPulseCheck('akamai_cloud_pulse', {}, [instance])
    with pytest.raises(Exception, match='Unsupported service_type'):
        dd_run_check(check)


@pytest.mark.parametrize(
    'value, expected',
    [('60s', 60), ('300s', 300), ('5m', 300), ('1h', 3600), ('120', 120), (None, 60), ('bogus', 60)],
)
def test_scrape_seconds(value, expected) -> None:
    assert _scrape_seconds({'scrape_interval': value}) == expected


@pytest.mark.parametrize(
    'available, expected',
    [(['avg'], 'avg'), (['sum'], 'sum'), (['max', 'min', 'sum', 'avg'], 'avg'), (['max', 'min'], 'max'), ([], 'avg')],
)
def test_pick_aggregate(available, expected) -> None:
    assert _pick_aggregate({'available_aggregate_functions': available}) == expected


def test_database_engine_metrics(
    dd_run_check: Callable[..., None], aggregator: AggregatorStub, fake_api: FakeCloudPulse
) -> None:
    instance = {'personal_access_token': 'test-pat', 'services': [{'service_type': 'dbaas'}]}
    dd_run_check(AkamaiCloudPulseCheck('akamai_cloud_pulse', {}, [instance]))

    aggregator.assert_metric(
        'akamai_cloud_pulse.dbaas.pgsql_open_connections_total',
        value=COMPLETE_VALUE,
        count=1,
        tags=[
            'entity_id:1001',
            'entity_label:orders-db',
            'region:us-ord',
            'engine:postgresql',
            'engine_version:18.6',
            'datname:defaultdb',
            'node_id:primary-1',
            'node_type:primary',
            'aggregate_function:max',
        ],
    )
    aggregator.assert_metric('akamai_cloud_pulse.dbaas.valkey_keyspace_keys_total', count=1)
    aggregator.assert_metric_has_tag('akamai_cloud_pulse.dbaas.valkey_keyspace_keys_total', 'entity_id:1002')
    aggregator.assert_metric_has_tag('akamai_cloud_pulse.dbaas.mysql_queries_rate_qps', 'entity_id:1004')


def test_metrics_of_unused_engines_are_not_queried(dd_run_check: Callable[..., None], fake_api: FakeCloudPulse) -> None:
    instance = {
        'personal_access_token': 'test-pat',
        'services': [{'service_type': 'dbaas', 'entity_ids': [1002]}],
    }
    dd_run_check(AkamaiCloudPulseCheck('akamai_cloud_pulse', {}, [instance]))

    queried = {m['name'] for b in _metric_requests(fake_api) for m in b['metrics']}
    assert 'dbaas_valkey_memory_used_bytes' in queried
    assert not any(name.startswith(('dbaas_pgsql_', 'dbaas_mysql_')) for name in queried)


def test_endpoint_metrics_have_no_bucket(
    dd_run_check: Callable[..., None], aggregator: AggregatorStub, fake_api: FakeCloudPulse
) -> None:
    instance = {
        'personal_access_token': 'test-pat',
        'services': [{'service_type': 'objectstorage', 'metrics': ['obj_concurrent_connections']}],
    }
    dd_run_check(AkamaiCloudPulseCheck('akamai_cloud_pulse', {}, [instance]))

    aggregator.assert_metric(
        'akamai_cloud_pulse.objectstorage.concurrent_connections',
        value=COMPLETE_VALUE,
        count=1,
        tags=['region:us-ord', 'endpoint:us-ord-1.linodeobjects.com', 'aggregate_function:sum'],
    )


def test_metric_definitions_are_refreshed(
    dd_run_check: Callable[..., None], aggregator: AggregatorStub, fake_api: FakeCloudPulse, monkeypatch
) -> None:
    full = load_fixture('dbaas_metric_definitions.json')
    fake_api.definitions['dbaas'] = {**full, 'data': [d for d in full['data'] if d['metric'] == 'cpu_usage']}
    instance = {'personal_access_token': 'test-pat', 'services': [{'service_type': 'dbaas'}]}
    check = AkamaiCloudPulseCheck('akamai_cloud_pulse', {}, [instance])
    dd_run_check(check)
    aggregator.assert_metric('akamai_cloud_pulse.dbaas.memory_usage', count=0)

    # A failed refresh keeps the known definitions.
    real_time = time.time
    monkeypatch.setattr(time, 'time', lambda: real_time() + 3700)
    fake_api.definitions_status = 503
    aggregator.reset()
    dd_run_check(check)
    aggregator.assert_metric('akamai_cloud_pulse.dbaas.cpu_usage', at_least=1)

    # Metrics added later are picked up without a restart.
    monkeypatch.setattr(time, 'time', lambda: real_time() + 7400)
    fake_api.definitions_status = 200
    fake_api.definitions.clear()
    dd_run_check(check)
    aggregator.assert_metric('akamai_cloud_pulse.dbaas.memory_usage', at_least=1)


def test_lke_clusters_are_listed_from_v4beta(
    dd_run_check: Callable[..., None], aggregator: AggregatorStub, fake_api: FakeCloudPulse
) -> None:
    # `tier` is a beta field that only the v4beta API returns.
    check = AkamaiCloudPulseCheck(
        'akamai_cloud_pulse', {}, [{'personal_access_token': 'test-pat', 'services': [{'service_type': 'lke'}]}]
    )
    dd_run_check(check)

    listed = [url for _, url, _, _ in fake_api.requests if '/lke/clusters' in url]
    assert listed and all('/v4beta/lke/clusters' in url for url in listed)
    aggregator.assert_metric_has_tag('akamai_cloud_pulse.lke.ready_worker_nodes', 'entity_id:300')


def test_lke_list_without_tier_logs_a_warning(
    dd_run_check: Callable[..., None],
    aggregator: AggregatorStub,
    fake_api: FakeCloudPulse,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clusters = load_fixture('lke_clusters.json')
    for cluster in clusters['data']:
        del cluster['tier']
    monkeypatch.setattr(
        'tests.conftest.load_fixture', lambda name: clusters if name == 'lke_clusters.json' else load_fixture(name)
    )
    check = AkamaiCloudPulseCheck(
        'akamai_cloud_pulse', {}, [{'personal_access_token': 'test-pat', 'services': [{'service_type': 'lke'}]}]
    )
    dd_run_check(check)

    assert 'no `tier` field' in caplog.text
    aggregator.assert_metric('akamai_cloud_pulse.lke.ready_worker_nodes', count=0)


def test_delayed_log_metrics_are_submitted_once_per_bucket(
    dd_run_check: Callable[..., None],
    aggregator: AggregatorStub,
    fake_api: FakeCloudPulse,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    check = AkamaiCloudPulseCheck(
        'akamai_cloud_pulse', {}, [{'personal_access_token': 'test-pat', 'services': [{'service_type': 'logs'}]}]
    )
    success: dict = {'metric': {'entity_id': '501', 'metric_name': 'sum_success_upload_count'}}
    error: dict = {'metric': {'entity_id': '501', 'metric_name': 'sum_error_upload_count'}}
    bodies: list[dict] = []

    def fetch(service_type: str, entity_ids: tuple[str, ...], body: dict) -> list[dict]:
        bodies.append(body)
        return [success, error]

    monkeypatch.setattr(check, '_fetch_metrics', fetch)
    # Two hours behind: the last buckets are null and the newest value is still filling.
    start = 1_000_000

    def run(success_values: list, error_values: list) -> tuple[list[float], list[float]]:
        success['values'] = [[start + 300 * i, v] for i, v in enumerate(success_values)]
        error['values'] = [[start + 300 * i, v] for i, v in enumerate(error_values)]
        check._next_query_at.clear()
        aggregator.reset()
        dd_run_check(check)
        return tuple(
            [m.value for m in aggregator.metrics(f'akamai_cloud_pulse.logs.{name}_upload_count')]
            for name in ('success', 'error')
        )

    assert run(['5', '7', '1', None, None], [None] * 5) == ([7.0], [])
    # Nothing new was completed.
    assert run(['5', '7', '2', None, None], [None] * 5) == ([], [])
    # Two buckets completed at once are caught up in order, and a lone error is not lost.
    assert run(['5', '7', '3', '0', '4'], [None, None, None, '2', None]) == ([3.0], [2.0])
    assert run(['5', '7', '3', '0', '4'], [None, None, None, '2', None]) == ([0.0], [])

    for body in bodies:
        assert 'relative_time_duration' not in body
        begin, end = (
            datetime.fromisoformat(body['absolute_time_duration'][k].replace('Z', '+00:00')) for k in ('start', 'end')
        )
        assert (end - begin).total_seconds() == 180 * 60
        # Aligned boundaries keep the buckets identical from run to run.
        assert end.timestamp() % 300 == 0
    assert all(b['time_granularity'] == {'unit': 'min', 'value': 5} for b in bodies)
