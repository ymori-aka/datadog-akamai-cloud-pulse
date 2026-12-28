# Akamai Cloud Pulse API notes

Observed 2026-09-16 against the public Cloud Pulse API.

## Flow

1. `GET https://api.linode.com/v4/monitor/services` — service types available to the account.
   Observed 2026-09-16: `dbaas`, `nodebalancer`, `objectstorage`, `logs`.
   Observed 2026-12-04: also `linode`, `blockstorage`, `lke`. Response includes
   `alert.polling_interval_seconds` (min 300).
2. `GET https://api.linode.com/v4/monitor/services/{service_type}/metric-definitions`
   — fields: `metric`, `label`, `unit`, `metric_type`, `scrape_interval`, `is_alertable`,
   `available_aggregate_functions`, `dimensions[].dimension_label`.
3. `POST https://api.linode.com/v4/monitor/services/{service_type}/token`
   body `{"entity_ids": [...]}` (max 100, min 1; objectstorage accepts `{}`).
   Returns `{"token": "..."}`. Opaque (not a JWT). Documented lifetime: 6 hours.
   Scope: `monitor:read_only` + read access to every entity listed.
4. `POST https://monitor-api.linode.com/v2/monitor/services/{service_type}/metrics`
   with `Authorization: Bearer <token from step 3>`.

`v4` and `v4beta` both work for steps 1-3. Use `v2` (GA) for step 4.

## Metrics request

```json
{
  "metrics": [{"name": "cpu_usage", "aggregate_function": "avg"}],
  "entity_ids": [1001],
  "relative_time_duration": {"unit": "min", "value": 15},
  "time_granularity": {"unit": "min", "value": 5},
  "group_by": ["entity_id", "node_type"]
}
```

Response is Prometheus-like (`resultType: matrix`):

- `metric.metric_name` is prefixed with the aggregate: `avg_cpu_usage`, `sum_nb_ingress_traffic_rate`.
- `metric.entity_id` is a **string**.
- `values` is `[[unix_ts, "string_value"], ...]`.
- Without `group_by`, series are merged across entities and carry no `entity_id` label,
  so always group by `entity_id`.
- dbaas returns `node_id` (e.g. `primary-5`) even when only `node_type` is grouped.
- Timestamps are aligned to request time, not to wall-clock buckets.
- Both edges can be partial. For nodebalancer (5 min buckets), the newest bucket
  (a few seconds old) read `0` while the previous one read 162 Bps. The check
  submits the newest point that is at least one bucket old.
- All entities in one request must be in the **same region**
  (`403 Entities belong to different data centers`).
- At most **5 metrics per request** (`400 Maximum limit of 5 metrics exceeded`).
- `group_by` accepts only `entity_id` and declared dimension labels
  (`node_id` is rejected even though it is returned). A dimension that one of the
  requested metrics lacks is accepted.
- Without `time_granularity`, points are returned at the scrape interval.

## Metric definitions (all `gauge`)

| service | metric | unit | aggregates | scrape | dimensions |
|---|---|---|---|---|---|
| dbaas | cpu_usage, read_iops, write_iops | %, IOPS | avg only | 60s | node_type |
| dbaas | memory_usage, disk_usage | % | avg/max/min/sum | 60s | node_type |
| dbaas | available_memory, available_disk | GB | avg/max/min/sum | 60s | node_type |
| nodebalancer | nb_{ingress,egress}[_tcp\|_udp]_traffic_rate | Bps | sum only | 300s | port, [protocol], config_id |
| nodebalancer | nb_new[_tcp\|_udp]_sessions_per_second | sessions/s | sum only | 300s | port, [protocol], config_id |
| nodebalancer | nb_total_active_sessions, nb_active_{tcp,udp}_sessions | Count | avg/min/max/sum | 300s | port, [protocol], config_id |
| nodebalancer | nb_total_active_backends, nb_active_{tcp,udp}_backends | Count | avg/min/max/sum | 300s | port, [protocol], config_id |

`protocol` is a dimension only on the non-TCP/UDP-specific metrics.
Each aggregate is validated per metric. Choose the aggregate from
`available_aggregate_functions`; do not hardcode it.

## Errors

| case | endpoint | status | body |
|---|---|---|---|
| unknown / inaccessible entity | token | 403 | `errors[].reason = "The following entity_ids are not valid - [...]"` |
| invalid / expired token | metrics | 401 | `"Invalid Token"` → re-issue the token and retry once |
| token for a different service_type | metrics | 403 | `"Token unauthorized for requested service type"` |
| entities from several regions | metrics | 403 | `"Entities belong to different data centers"` |
| unsupported aggregate | metrics | 400 | lists the supported functions |
| expired / revoked PAT | api.linode.com | 401 | → service check CRITICAL |

## Rate limit (metrics endpoint)

Headers: `X-RateLimit-Limit: 300`, `X-RateLimit-Remaining`, `Retry-After`.
The window length is not documented.

## Object Storage (`objectstorage`)

Observed 2026-09-16. Collected by the check since 0.2.0.

- The entity ID is the bucket hostname (for example `my-bucket.jp-tyo-1.linodeobjects.com`),
  not a number. List buckets with `GET /v4/object-storage/buckets`; the `hostname` field matches.
- **Token**: the body must be `{}`. Passing `entity_ids` returns
  `400 entity_ids are not supported for service type objectstorage`,
  even though the API reference documents them. The token covers every bucket on the account.
- **Metrics request**:
  - `entity_region` is required (`400 entity_region is required ...`).
  - `entity_ids` with bucket hostnames can be added to narrow the result.
  - `filters` on `entity_id` is rejected (`400 Invalid filter`).
- A region without Cloud Pulse support for Object Storage returns `200` with an empty result.
- Values can be `null` (for example the oldest hourly bucket).
- Dimensions: `endpoint` on every metric, plus `request_type` / `response_type` on
  `obj_requests_num`, `obj_requests_rps`, and `obj_responses_num`.
- Scrape intervals:
  - `obj_bucket_size`, `obj_bucket_num_objects`: 3600s. Use hourly granularity; the latest
    complete value is 1-2 hours old.
  - `obj_ttfb_average`: 900s.
  - Everything else: 60s.
- Request and response counts are per bucket per minute and can swing sharply
  between minutes (for example 1495 → 364 → 0 → 1487). Requests sent seconds apart
  can select different minutes, so two metrics from the same bucket may not line up.
- `obj_requests_num` grouped by `request_type` matches the per-type metrics
  (`obj_requests_get`, ...) for the same minute.

## LKE Enterprise (`lke`)

Checked 2026-09-24 and again 2026-12-04. Metric values not verified against a live cluster.

- 2026-09-24: `lke` was missing from `GET /v4/monitor/services` and its
  `metric-definitions` returned `404`.
- 2026-12-04: `lke` is listed (label `Kubernetes`, alert polling 300s only) and
  `metric-definitions` returns 5 metrics. The Akamai changelog of 2026-11-12 says
  LKE metrics are "now available to all users". `GET /v4/regions` lists
  `Kubernetes` under `monitors.metrics` in every core region.
- Standard LKE is still not covered: requesting a token for a standard cluster returns
  `400 Must be LKE Enterprise Clusters. The following Cluster ids are not supported`.
  `GET /v4/lke/clusters/{id}` no longer returns a `tier` field for a standard cluster,
  so the check keeps only clusters with `tier: enterprise`.
- Entities are LKE cluster IDs from `GET /v4/lke/clusters`.
- Live definitions (all 60s, no dimensions):

  | metric | unit | aggregates |
  |---|---|---|
  | `lke_e_ready_worker_nodes`, `lke_e_not_ready_worker_nodes` | Count | avg, max, min |
  | `lke_e_apiserver_request_rate`, `lke_e_apiserver_request_error_rate` | rate | sum |
  | `lke_e_apiserver_availability_percent` | % | avg, max, min |

  The documentation listed `avg` and `sum` for the request rates; the API accepts only `sum`.

## Linodes (`linode`) and Block Storage (`blockstorage`)

Observed 2026-12-04 against a live account (jp-tyo-3).

- Cloud Pulse metrics for both became beta on 2026-10-27 and limited availability
  "across all core regions" on 2026-11-18 (Akamai changelog). On 2026-10-27,
  `GET /v4/regions` listed only `ap-southeast`, `id-cgk` and `in-maa` in APAC; on
  2026-12-04 it lists every core region, including `jp-tyo-3` and `jp-osa`.
- Entities: Linode IDs from `GET /v4/linode/instances` and volume IDs from
  `GET /v4/volumes`. Both are regional and numeric, so they follow the same rules as
  databases and NodeBalancers (single region per request, `entity_ids` on the token).
- `linode` (300s): `vm_cpu_usage_pct` (%, avg only), `vm_disk_io_rate_iops`
  (IOPS, avg only; dims `disk_device`, `operation`, `type`),
  `vm_network_traffic_rate_kbps` (Kbps, avg only; dims `pattern` =
  `publicin`/`publicout`/`privatein`/`privateout`, `protocol` = `ipv4`/`ipv6`).
- `blockstorage` (300s, dim `linode_id`): `volume_{read,write}_ops` (Count, sum),
  `volume_{read,write}_bytes` (KB, sum), `volume_{read,write}_latency_p{50,90,95,99}`
  (ms, avg).
- **Latency percentiles report the percentile, not the latency.** For every attached
  volume checked, `avg_volume_write_latency_p50` was `50`, `_p90` was `90` and
  `_p99` was `99` (sometimes `99.00000000000001`) in every bucket, while `write_ops`
  and `write_bytes` changed normally. The check leaves these metrics out unless they
  are listed in `metrics`.

## Log delivery (`logs`)

Observed 2026-09-26 against a live account. Collected by the check since 0.3.0.

- Entities are log streams from `GET /v4/monitor/streams`: numeric `id`, `label`,
  `type` (for example `audit_logs`), `status`, and `destinations[]`. Listing streams
  needs the `monitor:read_only` scope (per the API reference). Streams have no region.
- `destinations[].details` contains `access_key_id`. Never put it in tags or logs.
- The token accepts `entity_ids` (stream IDs), and the metrics request needs neither
  `entity_region` nor a single-region restriction.
- Metrics (all `gauge`, 60s scrape): `success_upload_count` (sum),
  `error_upload_count` (sum), `error_upload_rate` (avg, unit `%` in the API even
  though the documentation says KB). Dimension: `status_code`.
- Data is sparse. An audit stream delivered 6-13 times per hour, so a 1-minute
  query is usually empty. Series that never occurred (for example errors on a
  healthy stream) are absent from the response, and the oldest points can be `null`.
- **Values are published about 2 hours late** (observed 2026-12-28). At 15:25 the newest
  non-null 1-minute bucket was 13:26, at 15:28 it was 13:28, so a query for the last few
  minutes is always empty. Intervals without deliveries report `0`, not a gap.
- Queries longer than 2 hours need at least 5-minute granularity (`Minimum Aggregation
  Interval should be 5min`), and no query can span more than 31 days.
- With `relative_time_duration` the buckets are counted from the time of the request, so
  their boundaries move with every query. With an aligned `absolute_time_duration`
  (`start` / `end`) they are stable. A bucket's timestamp is the end of its interval.
- `success_upload_count` can stay at `0` for deliveries that did reach the destination,
  so do not treat it as an exact count.
- The `status_code` label did not appear on the series returned for a healthy stream.
- The Cloud Manager dashboard is "Log Delivery Status" (`GET /v4/monitor/services/logs/dashboards`).
- Alert evaluation periods for logs are 2, 3 or 4 hours, which matches the sparse data.
