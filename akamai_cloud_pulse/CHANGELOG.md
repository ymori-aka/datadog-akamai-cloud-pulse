# CHANGELOG - akamai_cloud_pulse

<!-- towncrier release notes start -->

## 0.3.0 / 2026-12-15

***Added***:

* Collect log delivery (`logs`) metrics for log streams: successful and failed upload counts and the upload error rate.
* Collect Linode (`linode`) and Block Storage (`blockstorage`) metrics: normalized CPU usage, disk IOPS, and network traffic per Linode, and read and write operations and bytes per attached volume. Block Storage latency percentiles are collected only when listed in `metrics`, because Cloud Pulse currently reports the percentile itself instead of a latency in milliseconds.
* Collect LKE Enterprise (`lke`) metrics. Standard LKE clusters are skipped because Cloud Pulse rejects them. This support has not been verified against a live LKE Enterprise cluster.
* Add a Linode StackScript (`deploy/stackscript/akamai-cloud-pulse-datadog.sh`) that creates a small Linode running the Datadog Agent with this check. It asks for the Akamai Cloud token, the Datadog API key and site, and the services to collect, and can create the dashboard and monitors when given an application key.

## 0.2.0 / 2026-09-19

***Added***:

* Collect Object Storage (`objectstorage`) metrics. Bucket hostnames can be used in `entity_ids`, and the new `entity_regions` option limits the regions collected.

***Fixed***:

* Query each group of metrics at most once per scrape interval, so hourly metrics are no longer fetched and submitted every run.
* Skip null data points, and log a warning when Cloud Pulse rejects the credentials.

## 0.1.0 / 2026-09-16

***Added***:

* Initial Release: collect Managed Database (`dbaas`) and NodeBalancer metrics from Akamai Cloud Pulse, with an overview dashboard and monitor templates.
