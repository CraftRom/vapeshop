"""РОЛІ ПАНЕЛІ ↔ ПРАВА API (1.97.4).

Звідки взявся набір. У каналі безпеки регулярно приходило
«Спроба дії без прав · operator · GET /api/system/modules». Менеджер нічого
не ламав: сторінка «Розсилки», відкрита всім ролям, сама просила
адміністраторський звіт модулів, щоб показати попередження про
планувальник. Кожне відкриття — 403 і хибна тривога.

Що перевіряється:

  1. Кожен виклик панелі (dashboard/src/api.js) веде на маршрут, який
     існує в API, — щоб звірка прав нижче не мала сліпих плям.
  2. Кожен виклик, що на сервері вимагає адміністратора чи системного
     адміністратора, використовується лише там, де роль уже перевірено:
     на сторінці, закритій для менеджера (roles.js), або під isAdmin()
     / isSysadmin(). Новий виклик у новому місці — провал, доки його не
     внесуть у реєстр нижче й не перевірять охорону.
  3. Компоненти, що самі роблять такі виклики, вставлені лише туди, де
     їх бачить відповідна роль.
  4. Наживо: менеджер проходить усі GET-запити панелі без параметрів, які
     сервер йому дозволяє, — і журнал безпеки лишається без жодного
     security.access.denied. Стан планувальника для «Розсилок» доступний
     менеджеру без серверних подробиць, адміністратору — з ними.
  5. У сповіщенні роль показано підписом панелі: «Менеджер (operator)».
"""
import logging
import os
import re
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from qa_common import Report, boot

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "dashboard" / "src"

directory = TemporaryDirectory(prefix="panel-roles-")
# Без цього маршрути медіа й логів пишуть у /data, а на CI туди не можна.
os.environ["ELFAR_DATA_ROOT"] = directory.name
app, Session, _bot = boot(str(Path(directory.name) / "panel-roles.db"))
c = TestClient(app)
r = Report("РОЛІ ПАНЕЛІ ↔ ПРАВА API")

from fastapi.routing import APIRoute  # noqa: E402

from api import auth  # noqa: E402

# ------------------------------------------------- 1. рівні доступу маршрутів
LEVEL_OF = {auth.require_staff: "staff", auth.require_admin: "admin",
            auth.require_sysadmin: "sysadmin"}
RANK = {"public": 0, "staff": 1, "admin": 2, "sysadmin": 3}


def _routes(routes):
    """Усі маршрути, разом із вкладеними роутерами (FastAPI ≥0.165 їх ховає)."""
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
        elif hasattr(route, "effective_route_contexts"):
            for context in route.effective_route_contexts():
                if context.methods:
                    yield context


def _level(dependant) -> str:
    found = "public"

    def walk(node):
        nonlocal found
        level = LEVEL_OF.get(node.call)
        if level and RANK[level] > RANK[found]:
            found = level
        for child in node.dependencies:
            walk(child)

    walk(dependant)
    return found


BACKEND = []
for route in _routes(app.routes):
    pattern = re.compile("^" + re.sub(r"\{[^}]+\}", "[^/]+", route.path) + "$")
    for method in route.methods:
        BACKEND.append((method, route.path, pattern, _level(route.dependant)))


def backend_level(method, path):
    path = "/api" + path
    hits = [(p, lvl) for m, p, rx, lvl in BACKEND if m == method and rx.match(path)]
    hits.sort(key=lambda hit: hit[0].count("{"))  # буквальний шлях важливіший за шаблон
    return hits[0] if hits else (None, None)


# ------------------------------------------------------ 2. виклики api.js
def panel_calls() -> dict[str, tuple[str, str]]:
    """{'system.modules': ('GET', '/system/modules'), ...} з api.js."""
    text = (SRC / "api.js").read_text(encoding="utf-8")
    body = text[text.index("export const api = {"):]
    lines = body.splitlines()[1:]
    stack, calls, leaf, chunk = [], {}, None, []

    def flush():
        if not leaf:
            return
        joined = " ".join(chunk)
        found = re.search(r"\b(request|upload|download|authorizedFetch|fetch)\(\s*(?:new URL\()?\s*(`[^`]*`|'[^']*')", joined)
        if not found:
            return
        path = found.group(2)[1:-1]
        path = path.replace("${BASE}", "")
        path = re.sub(r"\$\{[^}]*\}", "x1", path).split("?")[0]
        method = re.search(r"method:\s*'(\w+)'", joined)
        method = method.group(1) if method else ("POST" if found.group(1) == "upload" else "GET")
        calls[".".join(stack + [leaf])] = (method, path)

    for line in lines:
        if re.match(r"^\}\s*$", line):  # кінець обʼєкта api
            break
        group = re.match(r"^\s*(\w+):\s*\{\s*$", line)
        item = re.match(r"^\s*(\w+):\s*(async\s*)?\(", line)
        if group:
            flush(); leaf, chunk = None, []
            stack.append(group.group(1))
        elif re.match(r"^\s*\},?\s*$", line) and stack and not leaf_open(chunk):
            flush(); leaf, chunk = None, []
            stack.pop()
        elif item:
            flush()
            leaf, chunk = item.group(1), [line]
        elif leaf:
            chunk.append(line)
    flush()
    return calls


def leaf_open(chunk) -> bool:
    """Чи закриває «},» тіло багаторядкового методу, а не групу."""
    joined = "\n".join(chunk)
    return joined.count("{") > joined.count("}")


CALLS = panel_calls()
r.check(len(CALLS) > 120, "api.js розібрано повністю", f"знайдено {len(CALLS)}")

unknown = []
LEVELS = {}
for name, (method, path) in CALLS.items():
    route, level = backend_level(method, path)
    if route is None:
        unknown.append(f"{name} {method} {path}")
    else:
        LEVELS[name] = level
r.check(not unknown, "кожен виклик панелі веде на наявний маршрут API", "; ".join(unknown[:8]))

# ---------------------------------------------- 3. реєстр охоронених викликів
# Сторінки, які roles.js не відкриває менеджеру. Якщо їх змінять там,
# зміниться й значення цього реєстру — перевірка нижче звіряє обидва.
PAGE_ROLE = {"pages/Logs.jsx": "sysadmin", "pages/LogsAlerts.jsx": "sysadmin",
             "pages/Backups.jsx": "sysadmin", "pages/Bots.jsx": "sysadmin",
             "pages/Operators.jsx": "admin", "pages/Blog.jsx": "admin",
             "pages/Documents.jsx": "admin", "pages/Seo.jsx": "admin",
             "pages/Funnel.jsx": "admin"}

# Файл → чим він охороняє виклики, яких менеджеру не можна.
#   'page'     — уся сторінка закрита в roles.js (див. PAGE_ROLE);
#   'isAdmin' / 'isSysadmin' — кнопка чи завантаження під перевіркою ролі;
#   'host'     — компонент показують лише там, де роль перевірено (див. HOSTS).
GUARDED = {
    "components/ClosedPeriods.jsx": "isAdmin",
    "components/AnalyticsPanels.jsx": "isAdmin",
    # Діагностика сховища: кнопка «Діагностика» під isAdmin() у виборі фото.
    "components/ImageField.jsx": "isAdmin",
    "pages/Catalog.jsx": "isAdmin",
    "pages/Promos.jsx": "isAdmin",
    # Orders: обслуговування — isSysadmin(), експорт CSV — isAdmin().
    "pages/Orders.jsx": "isSysadmin",
    # Експорт CSV клієнтів і групові бонуси — кнопки під isAdmin().
    "pages/Customers.jsx": "isAdmin",
    "pages/Settings.jsx": "isSysadmin",
    "components/settings/EnvironmentManager.jsx": "host",
    "components/ModuleStatus.jsx": "host",
    **{page: "page" for page in PAGE_ROLE},
}

# Компонент → де його можна вставляти й чому там безпечно.
HOSTS = {
    # Розділ «Система» в налаштуваннях бачать лише адміністратори.
    "components/ModuleStatus.jsx": {"pages/Settings.jsx"},
    # Розділ «Змінні оточення» — лише системний адміністратор.
    "components/settings/EnvironmentManager.jsx": {"pages/Settings.jsx"},
}


def usages(name):
    pattern = re.compile(r"\bapi\." + re.escape(name) + r"\b")
    found = set()
    for path in SRC.rglob("*.js*"):
        if path.name == "api.js":
            continue
        if pattern.search(path.read_text(encoding="utf-8")):
            found.add(path.relative_to(SRC).as_posix())
    return found


roles_js = (SRC / "roles.js").read_text(encoding="utf-8")
page_gate = {
    "sysadmin": re.search(r"\(([\w|]+)\)\(\\/\|\$\)/\.test\(pathname\)\) return role === 'admin'", roles_js),
    "admin": re.search(r"\(([\w|]+)\)\(\\/\|\$\)/\.test\(pathname\)\) return isAdministrativeRole", roles_js),
}
gated = {level: set(match.group(1).split("|")) if match else set() for level, match in page_gate.items()}
for page, level in PAGE_ROLE.items():
    route = Path(page).stem.lower().replace("logsalerts", "logs")
    r.check(route in gated[level], f"roles.js закриває /{route} для ролей нижче «{level}»",
            f"у roles.js: {gated[level]}")

problems = []
for name, level in sorted(LEVELS.items()):
    if RANK[level] < RANK["admin"]:
        continue
    for file in sorted(usages(name)):
        guard = GUARDED.get(file)
        text = (SRC / file).read_text(encoding="utf-8")
        if guard is None:
            problems.append(f"{file}: api.{name} ({level}) без охорони — менеджер отримає 403")
        elif guard == "page" and RANK[PAGE_ROLE[file]] < RANK[level]:
            problems.append(f"{file}: сторінка для «{PAGE_ROLE[file]}», а api.{name} — «{level}»")
        elif guard in ("isAdmin", "isSysadmin"):
            need = "isSysadmin" if level == "sysadmin" else "isAdmin"
            have = {g for g in ("isAdmin", "isSysadmin") if re.search(rf"\b{g}\(\)", text)}
            if need not in have and not (need == "isAdmin" and "isSysadmin" in have):
                problems.append(f"{file}: api.{name} ({level}) без {need}()")
r.check(not problems, "адміністраторські виклики панелі стоять лише за перевіркою ролі",
        "; ".join(problems[:6]))

registered_unused = [f for f in GUARDED if not (SRC / f).exists()]
r.check(not registered_unused, "у реєстрі охорони немає файлів, яких уже нема", ", ".join(registered_unused))

host_problems = []
for component, allowed in HOSTS.items():
    stem = Path(component).with_suffix("").as_posix()
    importers = set()
    for path in SRC.rglob("*.jsx"):
        rel = path.relative_to(SRC).as_posix()
        if rel == component:
            continue
        for spec in re.findall(r"from\s+'([^']+)'", path.read_text(encoding="utf-8")):
            resolved = (path.parent / spec).resolve()
            if resolved.as_posix().endswith(stem):
                importers.add(rel)
    extra = importers - allowed
    if extra:
        host_problems.append(f"{component} вставлено в {sorted(extra)}")
r.check(not host_problems, "компоненти з адміністраторськими запитами вставлені лише в закриті розділи",
        "; ".join(host_problems))

settings_page = (SRC / "pages/Settings.jsx").read_text(encoding="utf-8")
r.check("item.id === 'system' && isAdmin()" in settings_page and "item.id === 'env') return isSysadmin()" in settings_page,
        "розділи «Система» й «Змінні оточення» в налаштуваннях закриті за роллю")

broadcasts_page = (SRC / "pages/Broadcasts.jsx").read_text(encoding="utf-8")
r.check("ModuleStatus" not in broadcasts_page and "api.broadcasts.scheduler()" in broadcasts_page,
        "«Розсилки» питають стан планувальника у власного ендпоінта")

# ------------------------------------------------------ 4. наживо, під менеджером
records = []


class Capture(logging.Handler):
    def emit(self, record):
        records.append(record)


capture = Capture()
logging.getLogger().addHandler(capture)
logging.getLogger("security").addHandler(capture)
logging.getLogger().setLevel(logging.INFO)


def login(name, password):
    response = c.post("/api/auth/login", json={"login": name, "password": password})
    return {"Authorization": "Bearer " + response.json()["access_token"]}


ADMIN = login("admin", "secret")
manager_password = "Qa-" + secrets.token_urlsafe(18)
created = c.post("/api/operators", headers=ADMIN,
                 json={"login": "qa-roles", "name": "QA", "password": manager_password, "role": "operator"})
r.check(created.status_code == 201, "адміністратор створює менеджера", created.text[:200])
MANAGER = login("qa-roles", manager_password)


def denied():
    # Обробник стоїть і на корені, і на «security»: один запис може прийти двічі.
    unique = {id(x): x for x in records}.values()
    return [x for x in unique if getattr(x, "event", "") == "security.access.denied"]


records.clear()
sweep_fail = []
swept = 0
for name, (method, path) in sorted(CALLS.items()):
    if method != "GET" or "x1" in path or LEVELS.get(name) != "staff":
        continue
    if path.startswith(("/realtime", "/auth")):  # потоки й сесія — не звичайні запити
        continue
    swept += 1
    response = c.get("/api" + path, headers=MANAGER)
    if response.status_code in (401, 403):
        sweep_fail.append(f"{name} → {response.status_code}")
r.check(swept > 20, f"обхід охопив звичайні GET-запити панелі ({swept})", f"лише {swept}")
r.check(not sweep_fail, "менеджер отримує все, що панель питає без перевірки ролі", "; ".join(sweep_fail[:6]))
r.check(not denied(), "обхід менеджера не лишив жодного security.access.denied",
        "; ".join(f"{getattr(x, 'path', '')} {getattr(x, 'reason', '')}" for x in denied()[:4]))

state = c.get("/api/broadcasts/scheduler", headers=MANAGER)
r.check(state.status_code == 200 and state.json().get("key") == "scheduled_broadcasts",
        "менеджер бачить стан планувальника розсилок", state.text[:200])
if state.status_code == 200 and state.json().get("status") == "no_worker":
    r.check("docker" not in state.json()["detail"], "менеджеру — без команд сервера", state.json()["detail"])
    admin_state = c.get("/api/broadcasts/scheduler", headers=ADMIN).json()
    r.check("docker" in admin_state["detail"], "адміністратору — з підказкою, як підняти сервіс", admin_state["detail"])
else:
    r.check(False, "у тесті планувальник не запущений — стан має бути no_worker", state.text[:200])

records.clear()
r.check(c.get("/api/system/modules", headers=MANAGER).status_code == 403,
        "повний звіт модулів і далі лише для адміністратора")
r.check(len(denied()) == 1, "справжня спроба обійти права й далі пишеться в журнал безпеки", str(len(denied())))

# ------------------------------------------------------- 5. роль у сповіщенні
from shop.alerts import TelegramSecurityHandler  # noqa: E402

handler = TelegramSecurityHandler("api")
record = logging.LogRecord("security", logging.WARNING, __file__, 1, "Спроба дії без прав", None, None)
record.event, record.role, record.actor = "security.access.denied", "operator", "qa"
text = handler._compose(record)
r.check("Менеджер (operator)" in text, "у сповіщенні роль названо так, як у панелі", text[-300:])
record.role = "shop_admin"
r.check("Адміністратор (shop_admin)" in handler._compose(record), "адміністратор магазину підписаний")
record.role = "невідома"
r.check("невідома" in handler._compose(record), "невідома роль не ламає сповіщення")

logging.getLogger().removeHandler(capture)
logging.getLogger("security").removeHandler(capture)
raise SystemExit(1 if r.done() else 0)
