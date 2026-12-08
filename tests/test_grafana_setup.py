"""Tests use private temporary profiles, never real Cloud credentials."""
import importlib.util
from pathlib import Path
import pytest

MODULE = Path(__file__).resolve().parents[1]/'monitoring/grafana-cloud/cloud.py'

@pytest.fixture
def cloud(tmp_path):
    spec=importlib.util.spec_from_file_location('cloud_test',MODULE)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    module.HERE=tmp_path;module.PROFILE=tmp_path/'local-settings.json'
    return module

def complete(cloud):
    return dict(cloud.DEFAULTS,PENSION_ADMIN_API_KEY='a'*32,
        GRAFANA_METRICS_URL='https://prometheus-prod-1.grafana.net/api/prom/push',
        GRAFANA_METRICS_USER='1',GRAFANA_LOGS_URL='https://logs-prod-1.grafana.net/loki/api/v1/push',
        GRAFANA_LOGS_USER='2',GRAFANA_CLOUD_TOKEN='fake-test-token')

def test_profile_initializes_once_with_private_permissions(cloud):
    one=cloud.load();two=cloud.load()
    assert one['PENSION_ADMIN_API_KEY']==two['PENSION_ADMIN_API_KEY']
    assert len(one['PENSION_ADMIN_API_KEY'])>=32
    assert not one['GRAFANA_CLOUD_TOKEN']
    assert cloud.PROFILE.stat().st_mode & 0o077 == 0

def test_public_profile_is_rejected(cloud):
    cloud.load();cloud.PROFILE.chmod(0o644)
    with pytest.raises(ValueError,match='600'):cloud.load()

def test_cloud_is_not_started_with_missing_fields(cloud):
    with pytest.raises(ValueError,match='Configure'):cloud.validate_cloud(cloud.load())

@pytest.mark.parametrize('url',[
    'http://prometheus-prod-1.grafana.net/api/prom/push',
    'https://prometheus-prod-1.grafana.net.evil.test/api/prom/push',
    'https://user:password@prometheus-prod-1.grafana.net/api/prom/push',
    'https://prometheus-prod-1.grafana.net/api/prom/push?token=private',
    'https://prometheus-prod-1.grafana.net/not-the-write-endpoint',
])
def test_tokens_only_go_to_expected_grafana_write_endpoint(cloud,url):
    profile=complete(cloud);profile['GRAFANA_METRICS_URL']=url
    with pytest.raises(ValueError,match='GRAFANA_METRICS_URL'):cloud.validate_cloud(profile)

def test_official_write_endpoints_are_accepted(cloud):
    cloud.validate_cloud(complete(cloud))
