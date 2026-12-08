"""Creates the integration's dashboard and monitor templates in Datadog, once."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path

from .datadog import DatadogClient

log = logging.getLogger(__name__)

# Fields a monitor template carries that the create-monitor API accepts.
MONITOR_FIELDS = ('name', 'type', 'query', 'message', 'tags', 'options', 'priority')


@dataclass(frozen=True)
class AssetResult:
    created: tuple[str, ...]
    skipped: tuple[str, ...]


def _load(path: Path) -> dict[str, object]:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise ValueError(f'Cannot read asset {path}: {e}')
    if not isinstance(data, dict):
        raise ValueError(f'Asset {path} is not a JSON object')
    return data


def monitor_definition(template: dict[str, object]) -> dict[str, object]:
    definition = template.get('definition')
    if not isinstance(definition, dict):
        raise ValueError('Monitor template has no `definition` object')
    return {k: definition[k] for k in MONITOR_FIELDS if definition.get(k) is not None}


def install_assets(client: DatadogClient, assets_dir: Path) -> AssetResult:
    """Create dashboards and monitors that do not exist yet (matched by title / name)."""
    created: list[str] = []
    skipped: list[str] = []

    existing_titles = client.dashboard_titles()
    for path in sorted((assets_dir / 'dashboards').glob('*.json')):
        dashboard = _load(path)
        title = str(dashboard.get('title', ''))
        if title in existing_titles:
            skipped.append(f'dashboard: {title}')
            continue
        url = client.create_dashboard(dashboard)
        log.info('Created dashboard %s %s', title, url)
        created.append(f'dashboard: {title}')

    for path in sorted((assets_dir / 'monitors').glob('*.json')):
        definition = monitor_definition(_load(path))
        name = str(definition.get('name', ''))
        if client.monitor_exists(name):
            skipped.append(f'monitor: {name}')
            continue
        monitor_id = client.create_monitor(definition)
        log.info('Created monitor %s (id %s)', name, monitor_id)
        created.append(f'monitor: {name}')

    return AssetResult(created=tuple(created), skipped=tuple(skipped))
