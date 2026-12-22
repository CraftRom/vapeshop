"""Навантажувальний тест вітрини (load/): лише читання й захист production."""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
LOAD = ROOT / "load"
SOURCE = (LOAD / "storefront.js").read_text(encoding="utf-8")
# Без коментарів: у них свідомо названо, чого тест НЕ робить.
SCRIPT = re.sub(r"//[^\n]*", "", SOURCE)


def test_scenario_only_reads():
    # Пишуть у базу, статистику чи сповіщення: під навантаженням їм не місце.
    for path in ("/api/web/checkout", "/api/public/funnel", "client-log", "/api/shop/", "/api/web/auth"):
        assert path not in SCRIPT, path
    posts = re.findall(r"post\('([^']+)'", SCRIPT)
    assert posts == ["/api/web/cart/check"], posts


def test_every_step_has_a_threshold():
    names = set(re.findall(r"'(?:page|[a-z-]+)'\)", SCRIPT))
    tagged = set(re.findall(r", '([a-z-]+)'\)", SCRIPT))
    thresholds = set(re.findall(r"\{name:([a-z-]+)\}", SCRIPT))
    assert tagged and tagged <= thresholds, tagged - thresholds
    assert names


def fake_bin(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "k6").write_text('#!/bin/sh\necho "k6 $*"\n')
    (bin_dir / "k6").chmod(0o755)
    return bin_dir


def run(tmp_path, *args, **env):
    full = {"PATH": f"{fake_bin(tmp_path)}:/usr/bin:/bin", **env}
    return subprocess.run(["bash", str(LOAD / "run.sh"), *args], capture_output=True, text=True, env=full)


@pytest.mark.parametrize("profile", ["load", "stress", "spike"])
def test_production_needs_explicit_permission(tmp_path, profile):
    refused = run(tmp_path, profile, "https://vapora.pp.ua")
    assert refused.returncode == 3 and "ALLOW_PRODUCTION" in refused.stderr
    assert "k6 run" not in refused.stdout
    allowed = run(tmp_path, profile, "https://vapora.pp.ua/", ALLOW_PRODUCTION="yes")
    assert allowed.returncode == 0 and "k6 run" in allowed.stdout


def test_smoke_and_staging_run_without_permission(tmp_path):
    assert run(tmp_path, "smoke", "https://vapora.pp.ua").returncode == 0
    staging = run(tmp_path, "stress", "https://staging.vapora.pp.ua")
    assert staging.returncode == 0
    assert "--no-usage-report" in staging.stdout and "PROFILE=stress" in staging.stdout
    assert "BASE_URL=https://staging.vapora.pp.ua" in staging.stdout


def test_bad_arguments(tmp_path):
    assert run(tmp_path, "huge", "https://x.test").returncode == 2
    assert run(tmp_path, "smoke").returncode == 2
