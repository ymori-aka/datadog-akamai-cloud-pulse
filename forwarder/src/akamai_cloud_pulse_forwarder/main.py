"""Command line entry point.

akamai-cloud-pulse-forwarder run             collect and send every CLOUD_PULSE_INTERVAL seconds
akamai-cloud-pulse-forwarder once            collect and send one time, then exit
akamai-cloud-pulse-forwarder install-assets  create the dashboard and monitors (needs DD_APP_KEY)
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading
import time
from pathlib import Path
from types import FrameType

from .__about__ import __version__
from .assets import install_assets
from .collector import Collection, Collector
from .config import Config, ConfigError, load_config
from .datadog import DatadogClient, DatadogError

log = logging.getLogger('akamai_cloud_pulse_forwarder')

# Exit status for configuration errors (EX_CONFIG). The systemd unit does not
# restart on it, because retrying with the same settings cannot succeed.
EXIT_CONFIG = 78
DEFAULT_ASSETS_DIR = '/opt/akamai-cloud-pulse/assets'


def _send(client: DatadogClient, collection: Collection, timestamp: int) -> None:
    client.submit_gauges(collection.gauges, timestamp)
    client.submit_service_checks(collection.service_checks, timestamp)


def run_once(collector: Collector, client: DatadogClient) -> Collection:
    collection = collector.collect()
    if collection.error:
        log.warning('The check reported an error: %s', collection.error)
    _send(client, collection, int(time.time()))
    failing = sorted(
        next((t.removeprefix('service_type:') for t in c.tags if t.startswith('service_type:')), c.name)
        for c in collection.service_checks
        if c.status != 0
    )
    log.info(
        'Sent %d series and %d service checks%s',
        len(collection.gauges),
        len(collection.service_checks),
        f' (cannot collect: {", ".join(failing)})' if failing else '',
    )
    return collection


def run_forever(config: Config, collector: Collector, client: DatadogClient, stop: threading.Event) -> None:
    log.info('Collecting %s every %ds for %s', ', '.join(config.services), config.interval_seconds, config.dd_site)
    while not stop.is_set():
        started = time.monotonic()
        try:
            run_once(collector, client)
        except DatadogError as e:
            # Keep going: Cloud Pulse values are snapshots, the next run sends fresh ones.
            log.error('Could not send to Datadog, this run is dropped: %s', e)
        stop.wait(max(0.0, config.interval_seconds - (time.monotonic() - started)))
    log.info('Stopped')


def _install_stop_handlers(stop: threading.Event) -> None:
    def handler(signum: int, _frame: FrameType | None) -> None:
        log.info('Received %s, stopping after the current run', signal.Signals(signum).name)
        stop.set()

    signal.signal(signal.SIGTERM, handler)
    signal.signal(signal.SIGINT, handler)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='akamai-cloud-pulse-forwarder', description=__doc__.splitlines()[0])
    parser.add_argument('command', choices=('run', 'once', 'install-assets'))
    parser.add_argument('--version', action='version', version=__version__)
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=os.environ.get('LOG_LEVEL', 'INFO').upper(),
        format='%(asctime)s %(levelname)s %(name)s: %(message)s',
        stream=sys.stdout,
    )

    try:
        config = load_config(os.environ)
    except ConfigError as e:
        log.error('Configuration error: %s', e)
        return EXIT_CONFIG

    if args.command == 'install-assets':
        app_key = os.environ.get('DD_APP_KEY', '').strip()
        if not app_key:
            log.error('Configuration error: DD_APP_KEY is required to create dashboards and monitors')
            return EXIT_CONFIG
        client = DatadogClient(config.dd_api_url, config.dd_api_key, app_key)
        assets_dir = Path(os.environ.get('ASSETS_DIR', DEFAULT_ASSETS_DIR))
        try:
            result = install_assets(client, assets_dir)
        except (DatadogError, ValueError) as e:
            log.error('Could not create the dashboard and monitors: %s', e)
            return 1
        log.info('Created %d, already present %d', len(result.created), len(result.skipped))
        return 0

    client = DatadogClient(config.dd_api_url, config.dd_api_key)
    try:
        client.validate_api_key()
    except DatadogError as e:
        log.error('Configuration error: %s', e)
        return EXIT_CONFIG

    collector = Collector(config.check_instance())
    if args.command == 'once':
        try:
            run_once(collector, client)
        except DatadogError as e:
            log.error('Could not send to Datadog: %s', e)
            return 1
        return 0

    stop = threading.Event()
    _install_stop_handlers(stop)
    run_forever(config, collector, client, stop)
    return 0


if __name__ == '__main__':
    sys.exit(main())
