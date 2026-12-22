"""Політика винятків pip-audit: що дозволено пропустити й до коли.

    pip-audit -r backend/requirements-lock.txt -f json -o pip-audit.json
    python backend/qa/audit_policy.py pip-audit.json backend/audit-exceptions.toml

Код виходу 1, якщо є вразливість без винятку, виняток для вразливості з
уже виправленою версією (треба оновитися) або прострочений виняток.
Виняток, який більше нічого не прикриває, — попередження: його варто
прибрати.
"""
from __future__ import annotations

import json
import sys
import tomllib
from datetime import date, timedelta
from pathlib import Path

MAX_DAYS = 90


def load_exceptions(path: Path) -> list[dict]:
    return tomllib.loads(path.read_text(encoding="utf-8")).get("exception", [])


def evaluate(report: dict, exceptions: list[dict], today: date) -> tuple[list[str], list[str]]:
    """(помилки, попередження) за звітом pip-audit у форматі JSON."""
    errors: list[str] = []
    warnings: list[str] = []
    by_id: dict[str, dict] = {}
    for item in exceptions:
        name = item.get("id", "?")
        for field in ("id", "package", "reason", "added", "expires"):
            if not item.get(field) or (isinstance(item.get(field), str) and not item[field].strip()):
                errors.append(f"виняток {name}: не заповнено {field}")
        added, expires = item.get("added"), item.get("expires")
        if isinstance(added, date) and isinstance(expires, date):
            if expires - added > timedelta(days=MAX_DAYS):
                errors.append(f"виняток {name}: діє довше {MAX_DAYS} днів ({added} → {expires})")
            if expires < today:
                errors.append(f"виняток {name}: прострочено {expires} — перегляньте, чи код досі не вражений")
        for key in [item.get("id", "")] + list(item.get("aliases", [])):
            if key:
                by_id[key.upper()] = item

    used: set[str] = set()
    for dependency in report.get("dependencies", []):
        for vuln in dependency.get("vulns", []):
            ids = [vuln.get("id", "")] + list(vuln.get("aliases", []))
            label = f"{dependency.get('name')} {dependency.get('version')} {vuln.get('id')}"
            match = next((by_id[i.upper()] for i in ids if i and i.upper() in by_id), None)
            if match is None:
                errors.append(f"{label}: немає винятку — оновіть пакет або додайте виняток з поясненням")
                continue
            used.add(match["id"])
            if match.get("package", "").lower() != str(dependency.get("name", "")).lower():
                errors.append(f"{label}: виняток {match['id']} записано для пакета {match.get('package')}")
            if vuln.get("fix_versions"):
                errors.append(f"{label}: вийшло виправлення {', '.join(vuln['fix_versions'])} — "
                              "оновіть пакет і приберіть виняток")
    for item in exceptions:
        if item.get("id") not in used:
            warnings.append(f"виняток {item.get('id')} більше нічого не прикриває — приберіть його")
    return errors, warnings


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    report_path, exceptions_path = Path(argv[1]), Path(argv[2])
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"Звіт pip-audit не прочитано ({type(exc).__name__}): аудит не відбувся")
        return 1
    errors, warnings = evaluate(report, load_exceptions(exceptions_path), date.today())
    scanned = len(report.get("dependencies", []))
    for line in warnings:
        print(f"WARN {line}")
    for line in errors:
        print(f"FAIL {line}")
    if not errors:
        print(f"OK   перевірено пакетів: {scanned}; вразливості без винятку відсутні")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
