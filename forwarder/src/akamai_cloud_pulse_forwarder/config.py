"""Forwarder settings, read from environment variables."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

ALL_SERVICES = ('dbaas', 'nodebalancer', 'objectstorage', 'lke', 'logs', 'linode', 'blockstorage')

# https://docs.datadoghq.com/getting_started/site/
DATADOG_SITES = (
    'datadoghq.com',
    'us3.datadoghq.com',
    'us5.datadoghq.com',
    'datadoghq.eu',
    'ap1.datadoghq.com',
    'ap2.datadoghq.com',
    'ddog-gov.com',
)

# Cloud Pulse buckets are at least 1 minute, so polling faster only repeats values.
MIN_INTERVAL_SECONDS = 60


class ConfigError(ValueError):
    """The environment does not describe a usable configuration."""


@dataclass(frozen=True)
class Config:
    # repr=False keeps the secrets out of logs and tracebacks that print the config.
    linode_token: str = field(repr=False)
    dd_api_key: str = field(repr=False)
    dd_site: str
    dd_api_url: str
    services: tuple[str, ...]
    objectstorage_regions: tuple[str, ...]
    tags: tuple[str, ...]
    interval_seconds: int
    linode_api_url: str | None
    linode_monitor_api_url: str | None

    def check_instance(self) -> dict[str, object]:
        """The instance configuration passed to the Akamai Cloud Pulse check."""
        services: list[dict[str, object]] = []
        for service_type in self.services:
            service: dict[str, object] = {'service_type': service_type}
            if service_type == 'objectstorage' and self.objectstorage_regions:
                service['entity_regions'] = list(self.objectstorage_regions)
            services.append(service)
        instance: dict[str, object] = {
            'personal_access_token': self.linode_token,
            'services': services,
            'tags': list(self.tags),
            'min_collection_interval': self.interval_seconds,
            'empty_default_hostname': True,
        }
        if self.linode_api_url:
            instance['api_url'] = self.linode_api_url
        if self.linode_monitor_api_url:
            instance['monitor_api_url'] = self.linode_monitor_api_url
        return instance


def _split(value: str | None) -> tuple[str, ...]:
    if not value:
        return ()
    return tuple(item.strip() for item in value.split(',') if item.strip())


def _required(env: Mapping[str, str], name: str) -> str:
    value = (env.get(name) or '').strip()
    if not value:
        raise ConfigError(f'{name} is not set')
    return value


def load_config(env: Mapping[str, str]) -> Config:
    """Build the configuration from environment variables.

    Required: LINODE_TOKEN, DD_API_KEY.
    Optional: DD_SITE, DD_API_URL, CLOUD_PULSE_SERVICES, CLOUD_PULSE_OBJECTSTORAGE_REGIONS,
    CLOUD_PULSE_TAGS, CLOUD_PULSE_INTERVAL, LINODE_API_URL, LINODE_MONITOR_API_URL.
    """
    site = (env.get('DD_SITE') or 'datadoghq.com').strip()
    if site not in DATADOG_SITES:
        raise ConfigError(f'DD_SITE `{site}` is not a Datadog site. Use one of: {", ".join(DATADOG_SITES)}')

    services = _split(env.get('CLOUD_PULSE_SERVICES')) or ALL_SERVICES
    unknown = sorted(set(services) - set(ALL_SERVICES))
    if unknown:
        raise ConfigError(
            f'CLOUD_PULSE_SERVICES has unsupported values: {", ".join(unknown)}. Use: {", ".join(ALL_SERVICES)}'
        )

    raw_interval = (env.get('CLOUD_PULSE_INTERVAL') or str(MIN_INTERVAL_SECONDS)).strip()
    try:
        interval = int(raw_interval)
    except ValueError:
        raise ConfigError(f'CLOUD_PULSE_INTERVAL must be a number of seconds, got `{raw_interval}`')
    if interval < MIN_INTERVAL_SECONDS:
        raise ConfigError(f'CLOUD_PULSE_INTERVAL must be at least {MIN_INTERVAL_SECONDS} seconds, got {interval}')

    return Config(
        linode_token=_required(env, 'LINODE_TOKEN'),
        dd_api_key=_required(env, 'DD_API_KEY'),
        dd_site=site,
        dd_api_url=(env.get('DD_API_URL') or f'https://api.{site}').rstrip('/'),
        services=tuple(dict.fromkeys(services)),
        objectstorage_regions=_split(env.get('CLOUD_PULSE_OBJECTSTORAGE_REGIONS')),
        tags=_split(env.get('CLOUD_PULSE_TAGS')),
        interval_seconds=interval,
        linode_api_url=env.get('LINODE_API_URL') or None,
        linode_monitor_api_url=env.get('LINODE_MONITOR_API_URL') or None,
    )
