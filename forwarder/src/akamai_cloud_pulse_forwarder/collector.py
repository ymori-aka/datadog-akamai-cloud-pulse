"""Runs the Akamai Cloud Pulse Agent check outside the Agent and captures what it submits."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from datadog_checks.akamai_cloud_pulse import AkamaiCloudPulseCheck


@dataclass(frozen=True)
class Gauge:
    name: str
    value: float
    tags: tuple[str, ...]


@dataclass(frozen=True)
class ServiceCheck:
    name: str
    status: int
    tags: tuple[str, ...]
    message: str | None


@dataclass(frozen=True)
class Collection:
    gauges: tuple[Gauge, ...]
    service_checks: tuple[ServiceCheck, ...]
    error: str | None


# The check package ships no type information, so mypy sees it as Any.
class _CapturingCheck(AkamaiCloudPulseCheck):  # type: ignore[misc]
    """Keeps the check's submissions in memory instead of handing them to the Agent.

    The check only submits gauges and service checks; anything else would be a
    change in the check that this forwarder has to learn about first.
    """

    def __init__(self, name: str, init_config: dict[str, object], instances: list[dict[str, object]]) -> None:
        super().__init__(name, init_config, instances)
        self.captured_gauges: list[Gauge] = []
        self.captured_service_checks: list[ServiceCheck] = []

    def load_configuration_models(self, package_path: str | None = None) -> None:
        # The base class finds the config models from the module of `self`, which for
        # this subclass is the forwarder; point it at the check's own package instead.
        check_package = '.'.join(AkamaiCloudPulseCheck.__module__.split('.')[:2])
        super().load_configuration_models(package_path or f'{check_package}.config_models')

    def _qualified(self, name: str, raw: bool) -> str:
        return name if raw else f'{self.__NAMESPACE__}.{name}'

    def gauge(
        self,
        name: str,
        value: float,
        tags: Sequence[str] | None = None,
        hostname: str | None = None,
        device_name: str | None = None,
        raw: bool = False,
    ) -> None:
        self.captured_gauges.append(Gauge(self._qualified(name, raw), float(value), tuple(tags or ())))

    def service_check(
        self,
        name: str,
        status: int,
        tags: Sequence[str] | None = None,
        hostname: str | None = None,
        message: str | None = None,
        raw: bool = False,
    ) -> None:
        self.captured_service_checks.append(
            ServiceCheck(self._qualified(name, raw), int(status), tuple(tags or ()), message)
        )


class Collector:
    """Keeps one check instance alive so its token, entity and throttle caches persist between runs."""

    def __init__(self, instance: dict[str, object]) -> None:
        self._check = _CapturingCheck('akamai_cloud_pulse', {}, [instance])

    def collect(self) -> Collection:
        self._check.captured_gauges.clear()
        self._check.captured_service_checks.clear()
        # run() reports exceptions as a JSON string instead of raising, like the Agent does.
        error = self._check.run() or None
        return Collection(
            gauges=tuple(self._check.captured_gauges),
            service_checks=tuple(self._check.captured_service_checks),
            error=error,
        )
