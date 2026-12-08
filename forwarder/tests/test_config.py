import pytest
from akamai_cloud_pulse_forwarder.config import ALL_SERVICES, ConfigError, load_config


def test_defaults() -> None:
    config = load_config({'LINODE_TOKEN': 'pat', 'DD_API_KEY': 'key'})
    assert config.dd_site == 'datadoghq.com'
    assert config.dd_api_url == 'https://api.datadoghq.com'
    assert config.services == ALL_SERVICES
    assert config.interval_seconds == 60
    assert config.tags == ()


def test_check_instance(env: dict[str, str]) -> None:
    env.update(
        {
            'CLOUD_PULSE_SERVICES': 'dbaas, objectstorage,dbaas',
            'CLOUD_PULSE_OBJECTSTORAGE_REGIONS': 'jp-tyo-3',
            'CLOUD_PULSE_TAGS': 'env:prod, team:sre',
        }
    )
    instance = load_config(env).check_instance()
    assert instance['services'] == [
        {'service_type': 'dbaas'},
        {'service_type': 'objectstorage', 'entity_regions': ['jp-tyo-3']},
    ]
    assert instance['tags'] == ['env:prod', 'team:sre']
    assert instance['empty_default_hostname'] is True
    assert 'api_url' not in instance


@pytest.mark.parametrize(
    ('override', 'message'),
    [
        ({'LINODE_TOKEN': ''}, 'LINODE_TOKEN is not set'),
        ({'DD_API_KEY': ' '}, 'DD_API_KEY is not set'),
        ({'DD_SITE': 'example.com'}, 'is not a Datadog site'),
        ({'CLOUD_PULSE_SERVICES': 'dbaas,firewall'}, 'unsupported values: firewall'),
        ({'CLOUD_PULSE_INTERVAL': 'often'}, 'must be a number of seconds'),
        ({'CLOUD_PULSE_INTERVAL': '30'}, 'at least 60 seconds'),
    ],
)
def test_invalid(env: dict[str, str], override: dict[str, str], message: str) -> None:
    env.update(override)
    with pytest.raises(ConfigError, match=message):
        load_config(env)


def test_secrets_not_in_repr(env: dict[str, str]) -> None:
    text = repr(load_config(env))
    assert 'test-pat' not in text
    assert 'test-api-key' not in text
