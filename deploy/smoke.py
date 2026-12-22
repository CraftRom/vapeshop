#!/usr/bin/env python3
"""Smoke-перевірка після деплою з боку сервера (лише читання).

Доповнює check-public-routes.py: та стереже маршрутизацію, TLS і SEO, а ця —
що покупець і менеджер справді можуть працювати:

  • контейнери магазину запущені й healthy;
  • сайт: каталог із товарами, картка товару, сторінки «Контакти» й «Доставка»,
    favicon і маніфест;
  • панель: сторінка відкривається, API сесії відповідає 401, а не 5xx;
  • Mini App: сторінка застосунку відкривається;
  • вільне місце на диску.

Перевіряє через локальний nginx (127.0.0.1) з потрібним Host, як і
check-public-routes.py, тож не залежить від DNS і Cloudflare. Виводить
рядки OK/WARN/FAIL без тіл відповідей і секретів; код 1, якщо є FAIL.
"""
import argparse
import importlib.util
import json
import shutil
import ssl
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Одноразові сервіси: завершуються після старту, і це нормально.
ONE_SHOT = {"migrate", "data-init", "certbot"}
# Сервіси, без яких магазин не працює. Решта (promo-controller) — WARN.
CORE = {"db", "redis", "api", "bot", "scheduler", "maintenance", "dashboard", "miniapp", "vapora-website", "nginx"}
DISK_MIN_FREE = 0.10


def _routes_module():
    spec = importlib.util.spec_from_file_location("check_public_routes", HERE / "check-public-routes.py")
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(HERE))
    spec.loader.exec_module(module)
    return module


class Report:
    def __init__(self):
        self.lines = []

    def add(self, level, text):
        self.lines.append((level, text))

    def check(self, ok, text, detail="", level="FAIL"):
        self.add("OK" if ok else level, text if ok or not detail else f"{text}: {detail}")
        return ok

    @property
    def failed(self):
        return any(level == "FAIL" for level, _ in self.lines)


def make_get(address, port, context):
    routes = _routes_module()

    def get(host, path):
        connection = routes.OriginHTTPS(host, address, port, context)
        try:
            connection.request("GET", path, headers={"Host": host, "User-Agent": "Vapora-smoke/1.0"})
            response = connection.getresponse()
            body = response.read(4 * 1024 * 1024)
            return response.status, {k.lower(): v for k, v in response.getheaders()}, body
        finally:
            connection.close()

    return get


def check_containers(report, compose):
    try:
        out = subprocess.run(compose + ["ps", "--all", "--format", "json"], check=True,
                             capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        report.add("FAIL", f"docker compose ps: {type(exc).__name__}")
        return
    # Різні версії compose віддають або масив, або JSON на рядок.
    text = out.strip()
    rows = json.loads(text) if text.startswith("[") else [json.loads(x) for x in text.splitlines() if x.strip()]
    seen = set()
    for row in rows:
        service = row.get("Service", "")
        seen.add(service)
        if service in ONE_SHOT:
            continue
        state, health = row.get("State", ""), row.get("Health", "")
        ok = state == "running" and health in ("", "healthy")
        level = "FAIL" if service in CORE else "WARN"
        report.check(ok, f"контейнер {service}", f"{state} {health}".strip(), level=level)
    for missing in sorted(CORE - seen):
        report.add("FAIL", f"контейнер {missing}: не створений")


def check_site(report, get, site):
    status, headers, body = get(site, "/api/public/catalog")
    try:
        catalog = json.loads(body) if status == 200 else {}
    except ValueError:
        catalog = {}
    products = catalog.get("products") or []
    if not report.check(bool(products), "сайт: каталог із товарами", f"HTTP {status}, товарів {len(products)}"):
        return
    product_id = products[0].get("id")
    status, _, _ = get(site, f"/api/public/products/{product_id}")
    report.check(status == 200, "сайт: картка товару з каталогу", f"HTTP {status}")
    for path in ("/contacts", "/delivery", "/catalog"):
        status, headers, body = get(site, path)
        ok = status == 200 and "text/html" in headers.get("content-type", "") and b'id="root"' in body
        report.check(ok, f"сайт: сторінка {path}", f"HTTP {status}")
    for path, kind in (("/favicon.ico", "image"), ("/site.webmanifest", "")):
        status, headers, _ = get(site, path)
        report.check(status == 200 and kind in headers.get("content-type", ""), f"сайт: {path}", f"HTTP {status}")
    status, headers, body = get(site, "/api/web/session")
    report.check(status in (200, 401) and "json" in headers.get("content-type", ""),
                 "сайт: API сесії покупця", f"HTTP {status}")


def check_panel_and_miniapp(report, get, primary):
    status, headers, body = get(primary, "/")
    report.check(status == 200 and "Панель магазину".encode() in body, "панель: сторінка входу", f"HTTP {status}")
    status, headers, _ = get(primary, "/api/auth/session")
    report.check(status == 401 and "json" in headers.get("content-type", ""),
                 "панель: API сесії відповідає 401 без входу", f"HTTP {status}")
    status, headers, body = get(primary, "/app/")
    report.check(status == 200 and b'id="root"' in body, "Mini App: сторінка застосунку", f"HTTP {status}")


def check_disk(report, path="/"):
    usage = shutil.disk_usage(path)
    free = usage.free / usage.total
    report.check(free >= DISK_MIN_FREE, f"диск: вільно {free:.0%}",
                 f"менше {DISK_MIN_FREE:.0%} — бекапи й журнали можуть не записатися")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env", default="../.env")
    parser.add_argument("--compose-file", default="docker-compose.prod.yml")
    parser.add_argument("--address", default="127.0.0.1")
    parser.add_argument("--https-port", type=int, default=443)
    parser.add_argument("--no-docker", action="store_true", help="пропустити перевірку контейнерів")
    args = parser.parse_args()

    routes = _routes_module()
    primary, aliases = routes.load(args.env)
    site = routes.check_site(routes.load_site(args.env), primary, aliases)
    # Локальна адреса: сертифікат перевіряє check-public-routes.py --external.
    get = make_get(args.address, args.https_port, ssl._create_unverified_context())

    report = Report()
    if not args.no_docker:
        check_containers(report, ["docker", "compose", "--env-file", args.env, "-f", args.compose_file])
    for name, step in (("панель і Mini App", lambda: check_panel_and_miniapp(report, get, primary)),
                       ("сайт", lambda: site and check_site(report, get, site))):
        try:
            step()
        except (OSError, ValueError) as exc:
            report.add("FAIL", f"{name}: {type(exc).__name__}: {exc}")
    check_disk(report)

    for level, text in report.lines:
        print(f"{level:4} {text}")
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
