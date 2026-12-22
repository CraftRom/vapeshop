"""Політика винятків pip-audit (backend/audit-exceptions.toml, qa/audit_policy.py)."""
from __future__ import annotations

import importlib.util
import re
from datetime import date
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"

spec = importlib.util.spec_from_file_location("audit_policy", BACKEND / "qa" / "audit_policy.py")
policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy)

TODAY = date(2026, 12, 22)


def report(*vulns, name="pillow", version="13.0.0"):
    return {"dependencies": [{"name": name, "version": version, "vulns": list(vulns)},
                             {"name": "fastapi", "version": "0.165.0", "vulns": []}]}


def vuln(id="GHSA-aaaa", aliases=("CVE-2026-1",), fix=()):
    return {"id": id, "aliases": list(aliases), "fix_versions": list(fix), "description": "..."}


def exception(**overrides):
    item = {"id": "GHSA-aaaa", "aliases": ["CVE-2026-1"], "package": "pillow", "added": date(2026, 12, 22),
            "expires": date(2027, 2, 22), "reason": "код не використовує вразливу частину"}
    item.update(overrides)
    return item


def test_clean_report_passes():
    assert policy.evaluate(report(), [], TODAY) == ([], [])


def test_unexcepted_vulnerability_fails():
    errors, _ = policy.evaluate(report(vuln()), [], TODAY)
    assert len(errors) == 1 and "немає винятку" in errors[0]


def test_exception_matches_by_id_or_alias():
    assert policy.evaluate(report(vuln()), [exception()], TODAY) == ([], [])
    assert policy.evaluate(report(vuln(id="PYSEC-1", aliases=["CVE-2026-1"])),
                           [exception(id="CVE-2026-1", aliases=[])], TODAY) == ([], [])


def test_fixed_version_forces_upgrade():
    errors, _ = policy.evaluate(report(vuln(fix=["13.0.1"])), [exception()], TODAY)
    assert len(errors) == 1 and "13.0.1" in errors[0] and "оновіть" in errors[0]


def test_expired_or_too_long_or_incomplete_exception_fails():
    errors, _ = policy.evaluate(report(vuln()), [exception(expires=date(2026, 12, 1), added=date(2026, 11, 1))], TODAY)
    assert any("прострочено" in e for e in errors)
    errors, _ = policy.evaluate(report(vuln()), [exception(expires=date(2027, 6, 1))], TODAY)
    assert any("довше 90" in e for e in errors)
    errors, _ = policy.evaluate(report(vuln()), [exception(reason="  ")], TODAY)
    assert any("reason" in e for e in errors)


def test_exception_for_other_package_does_not_cover():
    errors, _ = policy.evaluate(report(vuln(), name="jinja2"), [exception()], TODAY)
    assert any("для пакета pillow" in e for e in errors)


def test_unused_exception_is_a_warning():
    errors, warnings = policy.evaluate(report(), [exception()], TODAY)
    assert errors == [] and "нічого не прикриває" in warnings[0]


def test_unreadable_report_fails(tmp_path):
    exceptions = tmp_path / "e.toml"
    exceptions.write_text("")
    assert policy.main(["x", str(tmp_path / "missing.json"), str(exceptions)]) == 1


def test_repository_exceptions_are_valid_today():
    items = policy.load_exceptions(BACKEND / "audit-exceptions.toml")
    errors, _ = policy.evaluate({"dependencies": []}, items, date.today())
    assert errors == [], errors


def test_pillow_exception_premise_holds():
    """Виняток для Pillow тримається на тому, що код не використовує ImageMath."""
    offenders = [str(p.relative_to(BACKEND)) for p in BACKEND.rglob("*.py")
                 if not p.relative_to(BACKEND).as_posix().startswith(("tests_pytest/", ".venv", "venv"))
                 and re.search(r"\bImageMath\b", p.read_text(encoding="utf-8"))]
    assert offenders == []


def test_ci_runs_pip_audit_through_policy():
    workflow = yaml.safe_load((ROOT / ".github/workflows/qa.yml").read_text())
    steps = " ".join(step.get("run", "") for step in workflow["jobs"]["dependency-audit"]["steps"])
    assert "-f json" in steps and "audit_policy.py" in steps and "audit-exceptions.toml" in steps
