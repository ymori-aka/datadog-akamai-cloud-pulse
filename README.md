# Datadog integration for Akamai Cloud Pulse (unofficial)

> **Unofficial.** This is a community project. It is not an official Datadog
> integration and is not supported by Akamai Technologies or Datadog, Inc.

A Datadog Agent check that collects metrics from
[Akamai Cloud Observability](https://techdocs.akamai.com/cloud-computing/docs/akamai-cloud-pulse),
formerly Akamai Cloud Pulse (the Akamai Cloud / Linode monitoring API) and submits them to Datadog.

The integration lives in [`akamai_cloud_pulse/`](akamai_cloud_pulse/) and follows the
[`DataDog/integrations-extras`](https://github.com/DataDog/integrations-extras) layout,
so it can be submitted upstream later without restructuring.

## Quick start on Akamai Cloud (StackScript)

[`deploy/stackscript/akamai-cloud-pulse-datadog.sh`](deploy/stackscript/akamai-cloud-pulse-datadog.sh)
creates a Linode that runs the Datadog Agent with this check. Enter your keys and the
Linode does the rest:

1. In Cloud Manager, create a StackScript from the file (or use the published one),
   then deploy it on Ubuntu 24.04 LTS. A Nanode (1 GB) is enough.
2. Fill in the Akamai Cloud personal access token (read-only), the Datadog API key and
   the Datadog site. Optionally add a Datadog application key to create the dashboard
   and monitors; it is used once and not stored.
3. Metrics appear in Datadog as `akamai_cloud_pulse.*` within a few minutes. The setup
   log is in `/var/log/stackscript.log` on the Linode.

The Linode reports to Datadog as one host running the Agent.

## Status

Work in progress. See [`akamai_cloud_pulse/README.md`](akamai_cloud_pulse/README.md).

## License

BSD-3-Clause (same as `integrations-extras`). See [LICENSE](LICENSE).
