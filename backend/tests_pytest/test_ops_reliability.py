"""Етап 3: службові скрипти надійності, healthcheck-и й таймери."""
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / 'deploy'
SCRIPTS = ('ops-lib.sh', 'offsite-backup.sh', 'restore-check.sh', 'autoheal.sh')
UNITS = ('vapora-offsite-backup', 'vapora-restore-check', 'vapora-autoheal')


@pytest.mark.parametrize('name', SCRIPTS)
def test_ops_scripts_are_valid_bash(name):
    subprocess.run(['bash', '-n', str(DEPLOY / name)], check=True)


def test_every_long_running_service_has_a_healthcheck():
    services = yaml.safe_load((DEPLOY / 'docker-compose.prod.yml').read_text())['services']
    for name in ('db', 'redis', 'api', 'bot', 'scheduler', 'maintenance', 'dashboard', 'miniapp', 'vapora-website'):
        assert services[name].get('healthcheck'), f'{name} без healthcheck'
    assert services['bot']['healthcheck']['test'] == ['CMD', 'python', '-m', 'shop.worker_health', 'bot']
    assert services['scheduler']['healthcheck']['test'][-1] == 'scheduler'


@pytest.mark.parametrize('unit', UNITS)
def test_timer_units_are_templates_installed_by_bootstrap(unit):
    service = (DEPLOY / f'{unit}.service').read_text()
    timer = (DEPLOY / f'{unit}.timer').read_text()
    assert 'WorkingDirectory=__REPO_DIR__/deploy' in service
    # Від root через systemd: shop не отримує групу docker (еквівалент root).
    assert 'User=' not in service and 'usermod' not in (DEPLOY / 'bootstrap.sh').read_text()
    assert 'Requires=docker.service' in service
    assert f'Unit={unit}.service' in timer and 'WantedBy=timers.target' in timer
    assert unit in (DEPLOY / 'bootstrap.sh').read_text()


def test_offsite_copy_is_encrypted_and_keeps_secrets_off_the_command_line():
    script = (DEPLOY / 'offsite-backup.sh').read_text()
    assert 'RCLONE_CONFIG_VAULT_TYPE=crypt' in script and '--env-file "$RCLONE_ENV"' in script
    assert 'chmod 600 "$RCLONE_ENV"' in script and "trap 'rm -f \"$RCLONE_ENV\"' EXIT" in script
    # Пароль у контейнер — через stdin, не аргументом (ps бачить аргументи).
    assert '<<<"$password"' in script and 'rclone obscure "$p"' in script
    assert 'rclone/rclone:' in script and ':latest' not in script


def test_restore_check_never_touches_the_live_database():
    script = (DEPLOY / 'restore-check.sh').read_text()
    assert '--network none' in script and 'docker rm -f "$NAME"' in script
    assert 'docker compose' not in script and '$COMPOSE' not in script
    compose_pg = yaml.safe_load((DEPLOY / 'docker-compose.prod.yml').read_text())['services']['db']['image']
    assert f'PG_IMAGE="${{PG_IMAGE:-{compose_pg}}}"' in script, 'та сама версія postgres, що в продакшні'


def test_worker_health_cli_reports_stale_and_fresh(tmp_path, monkeypatch, capsys):
    from shop import worker_health
    monkeypatch.setattr(worker_health, 'heartbeat_dir', lambda: tmp_path)
    assert worker_health.main(['bot']) == 1 and 'відсутній' in capsys.readouterr().err
    worker_health.beat('bot', directory=tmp_path)
    assert worker_health.main(['bot']) == 0
    worker_health.beat('scheduler', directory=tmp_path, now=1)
    assert worker_health.main(['scheduler']) == 1 and 'застарів' in capsys.readouterr().err
    assert worker_health.main(['nope']) == 2
