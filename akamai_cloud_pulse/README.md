# Agent Check: Akamai Cloud Pulse

> **Unofficial.** This check is a community project. It is not published by Datadog
> and is not supported by Akamai Technologies or Datadog, Inc.

## Overview

[Akamai Cloud Observability][1] (formerly Akamai Cloud Pulse) is the monitoring service
for Akamai Cloud. Its metrics and alerts became [generally available][15] in December 2026.
It exposes metrics for managed services that you cannot install an Agent on.

The check keeps the original name, `akamai_cloud_pulse`, and this page uses "Cloud Pulse"
for the API it reads. The rename did not change the API or the metric names.

This check polls the Cloud Pulse API and submits the metrics to Datadog, so you can
chart and alert on them next to the rest of your stack.

Supported services:

| Cloud Pulse `service_type` | Product | Metrics |
|---|---|---|
| `dbaas` | Managed Databases | CPU, memory, disk, IOPS per node; connections, transactions, replication, and memory metrics of PostgreSQL, MySQL, and Valkey |
| `nodebalancer` | NodeBalancers | traffic rate, sessions, new sessions, active backends per port |
| `objectstorage` | Object Storage | content stored, objects, requests, responses, throughput, time to first byte per bucket; concurrent connections per endpoint |
| `logs` | Log delivery streams | successful and failed upload counts, upload error rate per stream |
| `lke` | LKE Enterprise | ready and not ready worker nodes, API server request rate, error rate, and availability |
| `linode` | Linodes | normalized CPU usage, disk IOPS, network traffic rate per Linode |
| `blockstorage` | Block Storage volumes | read and write operations and bytes per volume (latency percentiles on request, see below) |

The check tags every metric with the entity ID, label, and region. It adds the
database engine and version for databases (and `datname` for metrics of a single
PostgreSQL database), and the LKE cluster for NodeBalancers
that LKE creates. Object Storage metrics are tagged with `bucket` and `endpoint`,
and with `request_type` or `response_type` where Cloud Pulse provides them.
LKE Enterprise metrics are tagged with the cluster label and Kubernetes version.
Linode metrics are tagged with the instance type and, for LKE nodes, the LKE cluster ID.
Volume metrics are tagged with the attached Linode's ID and label.
Log delivery metrics are tagged with the stream label, type, and status. Destination
details are never tagged, because they include access key IDs.

> **LKE Enterprise is untested.** Cloud Pulse metrics for [LKE Enterprise][14] are
> available to all accounts, and the check reads the live metric definitions. The
> account used to develop this check has no LKE Enterprise cluster, so `lke` has not
> been run against a live cluster. Reports are welcome.

> **Block Storage latency is not collected by default.** As of December 2026, Cloud Pulse
> returns the percentile itself for `volume_*_latency_p50/p90/p95/p99` (for example,
> `50` for p50 and `99` for p99) instead of a latency in milliseconds. To collect them
> anyway, list them in `metrics`.

> **MySQL metrics are untested.** The PostgreSQL and Valkey metrics were checked against
> live databases. The `dbaas.mysql_*` metrics follow the live metric definitions only.

## Setup

### Prerequisites

Create an Akamai Cloud [personal access token][2] with these scopes:

- `Monitor`: Read Only
- `Databases`: Read Only (for `dbaas`)
- `NodeBalancers`: Read Only (for `nodebalancer`)
- `Object Storage`: Read Only (for `objectstorage`)
- `Kubernetes`: Read Only (for `lke`)
- `Linodes`: Read Only (for `linode`)
- `Volumes`: Read Only (for `blockstorage`)

Listing log streams (`logs`) needs only the `Monitor` scope.

### Installation

This check is not yet included in the Datadog Agent or published as a Datadog
community integration. Install it from a wheel on a host running Agent v7:

1. Download `datadog_akamai_cloud_pulse-<VERSION>-py3-none-any.whl` from the
   [GitHub releases][3], or build it with `ddev release build akamai_cloud_pulse`.
2. Install it:

   ```shell
   sudo -u dd-agent datadog-agent integration install -w /path/to/datadog_akamai_cloud_pulse-<VERSION>-py3-none-any.whl
   ```

In containers, bake the wheel into a custom Agent image. See [`deploy/`][4].

### Configuration

1. Create `akamai_cloud_pulse.d/conf.yaml` in the `conf.d/` folder of your
   [Agent's configuration directory][5]. The personal access token is the only
   required setting:

   ```yaml
   init_config:

   instances:
     - personal_access_token: <PERSONAL_ACCESS_TOKEN>
       min_collection_interval: 60
       empty_default_hostname: true
   ```

   Without `services`, the check collects every supported service. Services whose
   entities the token cannot list (missing scope) are skipped without raising an
   error, and are retried after `entity_refresh_interval`. An invalid token still
   reports `CRITICAL` for every service.

   To choose services, entities, or metrics, add `services`. See the
   [sample conf.yaml][6] for all options.

   ```yaml
       services:
         - service_type: dbaas
         - service_type: nodebalancer
           entity_ids: [1234567]
         - service_type: objectstorage
           entity_regions: [us-east]
   ```

   - If you omit `entity_ids`, the check discovers every entity the token can see
     and refreshes the list hourly.
   - If you omit `metrics`, the check collects every metric in the service's metric definitions.
   - For `objectstorage`, `entity_ids` are bucket hostnames
     (for example `my-bucket.us-east-1.linodeobjects.com`), and `entity_regions`
     limits the regions collected. Without them, every region that has a bucket is
     queried. Regions where Cloud Pulse does not support Object Storage return no data.
   - `logs` collects every log stream on the account. `entity_ids` are stream IDs.
   - `lke` only collects LKE Enterprise clusters. Standard LKE clusters have no
     Cloud Pulse metrics and are skipped automatically.
   - `blockstorage` skips volumes that are not attached to a Linode, and leaves out the
     latency percentiles unless you list them in `metrics`.
   - Keep the token out of plain-text config with [secrets management][7], for
     example `personal_access_token: ENC[cloud_pulse_pat]`.

2. Run the check on **one** Agent only. On Kubernetes, use a [cluster check][8].
   Cloud Pulse metrics describe managed services, so running the check on every
   node sends duplicate data.

3. [Restart the Agent][9].

### Validation

[Run the Agent's status subcommand][10] and look for `akamai_cloud_pulse` under the Checks section.

## How the data is collected

- For each service, the check requests a short-lived Cloud Pulse token, which it
  caches for 5 hours and renews on `401`. It then queries the metrics endpoint
  with at most 5 metrics per request, as the API requires.
- Each metric uses the aggregate function the API allows for it:
  `avg` where available, otherwise `sum`, `max`, or `min`.
  The function used is reported in the `aggregate_function` tag.
- Entities are queried one region at a time, because Cloud Pulse rejects
  requests that mix regions.
- Object Storage metrics are queried per region with `entity_region`. Cloud Pulse
  does not accept bucket IDs on the token request, so the token covers every
  bucket on the account.
- `objectstorage.concurrent_connections` belongs to an endpoint, not a bucket. It covers
  every bucket on the endpoint, even when `entity_ids` narrows the buckets.
  The API returns values for it only every few minutes on a quiet endpoint, so gaps are normal.
- Database engine metrics are only queried for databases of that engine. PostgreSQL also
  returns a series without `datname` for shared objects, so filter or group by `datname`
  when you average rates such as `dbaas.pgsql_commits_rate_cps`.
- Metric definitions and the entity list are reloaded every `entity_refresh_interval`
  (1 hour by default), so new metrics appear without a restart.
- The API allows 300 metric requests per minute, per account and service type.
- Cloud Pulse aggregates data into buckets that match each metric's scrape
  interval: 1 minute for databases and most Object Storage metrics, 5 minutes for
  NodeBalancers, Linodes, and volumes, 15 minutes for Object Storage time to first byte, and 1 hour for
  Object Storage content stored and object count.
- The newest bucket is often incomplete, so the check submits only the latest
  **complete** bucket. Values therefore trail real time by one bucket.
- The Agent timestamps each value when it submits it, not with the bucket time.
- The check queries each group of metrics at most once per bucket, even when
  `min_collection_interval` is shorter. Hourly metrics therefore get one data
  point per hour.
- Object Storage request and response metrics exist only when the bucket was
  used during the interval. Gaps mean no activity, not a collection failure.
- Cloud Pulse publishes log delivery metrics about 2 hours late, so they trail real
  time by that much in Datadog. Intervals without deliveries report 0, and the error
  series only exists once a delivery has failed.

## Data Collected

### Metrics

See [metadata.csv][11] for a list of metrics provided by this integration.

Metrics collected through this check count toward your
[custom metrics][12] usage.

### Service Checks

`akamai_cloud_pulse.can_connect`, tagged by `service_type`:
- `CRITICAL` if the token is rejected or the API cannot be reached.
- `OK` otherwise.

### Events

This integration does not include any events.

### Dashboards and monitors

- `assets/dashboards/akamai_cloud_pulse_overview.json`: overview dashboard.
  Create a blank dashboard, then use **Configure > Import dashboard JSON** to load it.
- `assets/monitors/`: monitor templates for API failures, high database disk
  usage, NodeBalancer ports with no healthy backends, Object Storage buckets
  returning 5xx errors, LKE Enterprise clusters with not ready worker nodes, and
  log streams with failed deliveries.

## Troubleshooting

| Symptom | Cause |
|---|---|
| `can_connect` is `CRITICAL` with `Unauthorized` | The token expired, was revoked, or lacks the `Monitor` scope. |
| `403` with `entity_ids are not valid` | A configured entity was deleted or the token cannot read it. |
| No Object Storage metrics for a region | Cloud Pulse does not support Object Storage metrics in that region yet. |
| Unauthorized when listing buckets | The token lacks the `Object Storage` read scope. |
| No `logs` metrics for a stream | Cloud Pulse publishes these values about 2 hours late, so a new stream takes that long to appear. Open a support ticket if `logs` is missing from `GET /v4/monitor/services`. |
| No `linode` or `blockstorage` metrics for a region | Metrics for Linodes and Block Storage are available in core regions only. Check the `monitors` field of `GET /v4/regions`. Requests in other regions succeed with no data. |
| No `lke` metrics at all | The clusters are standard LKE. Cloud Pulse rejects them (`Must be LKE Enterprise Clusters`), so the check skips them. |
| A metric is missing for some entities | The metric does not apply, for example UDP metrics on a NodeBalancer with only TCP configs. |

Open an issue at [ymori-aka/datadog-akamai-cloud-pulse][13].

[1]: https://techdocs.akamai.com/cloud-computing/docs/akamai-cloud-pulse
[2]: https://techdocs.akamai.com/cloud-computing/docs/manage-personal-access-tokens
[3]: https://github.com/ymori-aka/datadog-akamai-cloud-pulse/releases
[4]: https://github.com/ymori-aka/datadog-akamai-cloud-pulse/tree/main/deploy
[5]: https://docs.datadoghq.com/agent/guide/agent-configuration-files/#agent-configuration-directory
[6]: https://github.com/ymori-aka/datadog-akamai-cloud-pulse/blob/main/akamai_cloud_pulse/datadog_checks/akamai_cloud_pulse/data/conf.yaml.example
[7]: https://docs.datadoghq.com/agent/configuration/secrets-management/
[8]: https://docs.datadoghq.com/containers/cluster_agent/clusterchecks/
[9]: https://docs.datadoghq.com/agent/guide/agent-commands/#start-stop-and-restart-the-agent
[10]: https://docs.datadoghq.com/agent/guide/agent-commands/#agent-status-and-information
[11]: https://github.com/ymori-aka/datadog-akamai-cloud-pulse/blob/main/akamai_cloud_pulse/metadata.csv
[12]: https://docs.datadoghq.com/metrics/custom_metrics/
[13]: https://github.com/ymori-aka/datadog-akamai-cloud-pulse/issues
[14]: https://techdocs.akamai.com/cloud-computing/docs/lke-e-metrics
[15]: https://techdocs.akamai.com/cloud-computing/changelog/dec-16-2026-akamai-cloud-observability-now-ga
