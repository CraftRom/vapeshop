"""Validated main-domain routing shared by render, certificate setup and probes."""
import argparse
from pathlib import Path
import re
from urllib.parse import urlsplit


def domain(value):
    value = value.lower().strip().rstrip('.')
    if len(value) > 253 or not re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?', value):
        raise ValueError('Invalid domain name')
    if '.' not in value or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', part) for part in value.split('.')):
        raise ValueError('Invalid domain labels')
    return value


def load(path):
    values = {}
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            key, val = line.split('=', 1)
            values[key.strip()] = val.strip().strip('\"\'')
    parsed = urlsplit(values.get('PUBLIC_URL', ''))
    if parsed.scheme not in ('http', 'https') or parsed.username or parsed.password or parsed.port not in (None, 80, 443):
        raise ValueError('PUBLIC_URL must be an HTTP(S) domain URL without credentials or custom port')
    primary = domain(parsed.hostname or '')
    if primary == 'www.elfar.pp.ua':
        primary = 'elfar.pp.ua'
    aliases = ['www.elfar.pp.ua'] if primary == 'elfar.pp.ua' else []
    aliases += re.split(r'[\s,]+', values.get('MAIN_DOMAIN_ALIASES', '').strip())
    aliases = list(dict.fromkeys(domain(v) for v in aliases if v and v.lower().rstrip('.') != primary))
    return primary, aliases


def load_site(path):
    """Optional public website domain (SITE_DOMAIN); '' when the site is not deployed."""
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if line.startswith('SITE_DOMAIN=') :
            value = line.split('=', 1)[1].strip().strip('"\'')
            return domain(value) if value else ''
    return ''


# The Vapora website lives on its own domain. Only the storefront APIs
# (/api/public/, /api/web/) and /media/ are reachable there: the panel API,
# Telegram webhooks and the Mini App stay on the main domain only.
SITE_SERVER = '''
server {{
    listen 80;
    server_name {site} www.{site};
    include /etc/nginx/deny.d/*.conf;
    location /.well-known/acme-challenge/ {{ root /var/www/certbot; }}
    location / {{ return 308 https://{site}$request_uri; }}
}}
# www.<сайт> — лише переадресація на головну адресу (один canonical для SEO).
# Сертифікат Cloudflare Origin CA за замовчуванням покриває і {site}, і *.{site}.
server {{
    listen 443 ssl;
    http2 on;
    server_name www.{site};
    include /etc/nginx/deny.d/*.conf;
    ssl_certificate     /etc/letsencrypt/live/{site}/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/{site}/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    return 308 https://{site}$request_uri;
}}
server {{
    listen 443 ssl;
    http2 on;
    server_name {site};
    include /etc/nginx/deny.d/*.conf;
    # Власний сертифікат сайту (site-cert.sh), окремий від elfar.pp.ua: збій DNS
    # чи продовження для сайту не зачіпає магазин, панель і ACCORD.
    ssl_certificate     /etc/letsencrypt/live/{site}/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/{site}/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_prefer_server_ciphers off;
    client_max_body_size 64k;

    location /media/ {{
        alias /data/media/;
        access_log off;
        expires 30d;
        disable_symlinks on;
        if ($uri !~* "^/media/(?:(?:products|categories|blog|broadcasts|promo|site|other)/)?[A-Za-z0-9_-]+\\.(jpg|jpeg|png|gif|webp)$") {{ return 404; }}
        add_header Cache-Control "public, immutable";
        add_header X-Content-Type-Options "nosniff" always;
        add_header Content-Security-Policy "default-src 'none'; sandbox" always;
    }}

    # Кроки воронки продажів (анонімно, без cookies): крихітне тіло й власний ліміт.
    location = /api/public/funnel {{
        client_max_body_size 1k;
        limit_req zone=storefront_log burst=20 nodelay;
        proxy_pass $api_backend;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }}

    location ~ ^/api/web/auth/ {{
        limit_req zone=login burst=5 nodelay;
        proxy_pass $api_backend;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }}

    # Помилки JS із браузерів покупців: ті самі межі, що й журнал Mini App.
    location = /api/public/client-log {{
        client_max_body_size 16k;
        limit_req zone=storefront_log burst=10 nodelay;
        proxy_pass $api_backend;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }}

    location ~ ^/api/(public|web)/ {{
        limit_req zone=api burst=20 nodelay;
        proxy_pass $api_backend;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 60s;
    }}

    location /api/ {{ return 404; }}

    # SEO (shop/services/seo.py, як у ACCORD NICHE): robots і sitemap будує API.
    location = /robots.txt {{ proxy_pass $api_backend/api/public/seo/robots.txt; proxy_set_header Host $host; }}
    location = /sitemap.xml {{ limit_req zone=api burst=10 nodelay; proxy_pass $api_backend/api/public/seo/sitemap.xml; proxy_set_header Host $host; }}
    # Розділи sitemap, llms.txt, RSS блогу й ключ IndexNow. Регулярні локації — до
    # статики нижче, інакше /sitemap-*.xml і /<ключ>.txt пішли б у збірку сайту.
    location ~ "^/sitemap-(pages|products|blog)\\.xml$" {{ limit_req zone=api burst=10 nodelay; proxy_pass $api_backend/api/public/seo/sitemap-$1.xml; proxy_set_header Host $host; }}
    location ~ "^/sitemap[^/]*\\.xml$" {{ return 404; }}
    location = /llms.txt {{ limit_req zone=api burst=10 nodelay; proxy_pass $api_backend/api/public/seo/llms.txt; proxy_set_header Host $host; }}
    location = /blog/rss.xml {{ limit_req zone=api burst=10 nodelay; proxy_pass $api_backend/api/public/seo/blog-rss.xml; proxy_set_header Host $host; }}
    location ~ "^/([A-Za-z0-9-]{{8,128}})\\.txt$" {{ limit_req zone=api burst=5 nodelay; proxy_pass $api_backend/api/public/seo/indexnow/$1.txt; proxy_set_header Host $host; }}

    # Спільні заголовки сторінок сайту; локації з власним add_header їх не успадковують.
    # API (robots, sitemap, llms.txt, /api/public/) ставить nosniff і Referrer-Policy сам:
    # приховуємо його копії, щоб у відповіді був один заголовок, а не два різні значення.
    proxy_hide_header X-Content-Type-Options;
    proxy_hide_header Referrer-Policy;
    include /etc/nginx/hsts.d/*.conf;
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-Frame-Options "DENY" always;
    add_header Referrer-Policy "strict-origin-when-cross-origin" always;
    add_header Permissions-Policy "camera=(), microphone=(), geolocation=(), payment=()" always;
    add_header X-Permitted-Cross-Domain-Policies "none" always;
    # Google Identity Services: script, its stylesheet and the sign-in iframe.
    # Cloudflare Web Analytics: домен сайту за Cloudflare, і маячок, який він
    # вставляє сам, без цих джерел блокувався з помилкою в консолі (як в ACCORD 1.62.1).
    add_header Content-Security-Policy "default-src 'self'; script-src 'self' https://accounts.google.com/gsi/client https://static.cloudflareinsights.com; style-src 'self' 'unsafe-inline' https://accounts.google.com/gsi/style; img-src 'self' data: https:; connect-src 'self' https://accounts.google.com/gsi/ https://cloudflareinsights.com; frame-src https://accounts.google.com/gsi/; font-src 'self' data:; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'" always;

    # Збірка й статичні файли — без звернення до API.
    location /assets/ {{ proxy_pass $website_static; proxy_set_header Host $host; }}
    location ~ "^/[A-Za-z0-9._-]+\\.(?:svg|png|ico|webmanifest|txt|xml|jpg|webp)$" {{ proxy_pass $website_static; proxy_set_header Host $host; }}

    # Сторінки SPA: невідомий товар, категорія чи стаття — справжній 404
    # (auth_request), а <head> з title/description/canonical/JSON-LD
    # підставляє SSI. Повільний чи недоступний API нічого не ламає: сторінка
    # віддається з типовими тегами з index.html.
    location / {{
        auth_request /__page_exists;
        # Застарілий slug, «/» у кінці, старе ?sub= — 301 на канонічну адресу (seo.resolve).
        auth_request_set $seo_redirect $upstream_http_x_seo_redirect;
        error_page 401 =301 $seo_redirect;
        error_page 403 =404 /__page_missing;
        error_page 500 = /__page_unchecked;
        proxy_pass $website_static;
        proxy_set_header Host $host;
        proxy_set_header Accept-Encoding "";
        ssi on;
        ssi_silent_errors on;
    }}
    location = /__page_missing {{ internal; proxy_pass $website_static/index.html; proxy_set_header Accept-Encoding ""; ssi on; ssi_silent_errors on; }}
    location = /__page_unchecked {{ internal; proxy_pass $website_static/index.html; proxy_set_header Accept-Encoding ""; ssi on; ssi_silent_errors on; }}
    location = /__page_exists {{
        internal;
        proxy_pass $api_backend/api/public/seo/exists;
        proxy_set_header Host $host;
        proxy_set_header X-Site-Path $request_uri;
        proxy_pass_request_body off;
        proxy_set_header Content-Length "";
        proxy_read_timeout 2s;
    }}
    location = /__seo_head {{
        internal;
        proxy_pass $api_backend/api/public/seo/head;
        proxy_set_header Host $host;
        # У SSI-підзапиті $request_uri — адреса, яку відкрив відвідувач.
        proxy_set_header X-Site-Path $request_uri;
        proxy_read_timeout 3s;
        proxy_intercept_errors on;
        error_page 400 403 404 422 429 500 502 503 504 = /__seo_empty;
    }}
    # Тіло сторінки до JavaScript (посилання на товари, h1, ціна) — у #root; React його замінює.
    location = /__seo_body {{
        internal;
        proxy_pass $api_backend/api/public/seo/body;
        proxy_set_header Host $host;
        proxy_set_header X-Site-Path $request_uri;
        proxy_read_timeout 3s;
        proxy_intercept_errors on;
        error_page 400 403 404 422 429 500 502 503 504 = /__seo_empty;
    }}
    location = /__seo_empty {{ internal; return 204; }}
}}
'''


def edge_hosts(path):
    """Hosts served by the ACCORD NICHE include (nginx/accord-main.conf), if present."""
    try:
        text = Path(path).read_text()
    except OSError:
        return set()
    hosts = set()
    for names in re.findall(r'server_name\s+([^;]+);', text):
        hosts.update(v.lower().rstrip('.') for v in names.split())
    return hosts


def check_site(site, primary, aliases, edge_conf='nginx/accord-main.conf'):
    """The site domain must be its own host: never ELFAR's main/legacy or an ACCORD host."""
    if not site:
        return ''
    site = domain(site)
    if site == primary or site in aliases:
        raise ValueError('SITE_DOMAIN must differ from the main domain and its aliases')
    if site in edge_hosts(edge_conf):
        raise ValueError(f'SITE_DOMAIN {site} is already served by ACCORD NICHE (nginx/accord-main.conf)')
    return site


def render(template, primary, aliases, site='', edge_conf='nginx/accord-main.conf'):
    primary = domain(primary)
    aliases = [domain(v) for v in aliases]
    site = check_site(site, primary, aliases, edge_conf)
    site_blocks = SITE_SERVER.format(site=site) if site else ''
    blocks = ''
    if aliases:
        names = ' '.join(aliases)
        blocks = f'''
# Trusted historic hosts only. Preserve path/query and POST method; never proxy old hosts.
server {{
    listen 80;
    server_name {names};
    include /etc/nginx/deny.d/*.conf;
    location /.well-known/acme-challenge/ {{ root /var/www/certbot; }}
    location / {{ return 308 https://{primary}$request_uri; }}
}}
server {{
    listen 443 ssl;
    server_name {names};
    ssl_certificate /etc/letsencrypt/live/{primary}/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/{primary}/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    include /etc/nginx/deny.d/*.conf;
    include /etc/nginx/hsts.d/*.conf;
    add_header X-Content-Type-Options nosniff always;
    location / {{ return 308 https://{primary}$request_uri; }}
}}
'''
    return (template.replace('__DOMAIN__', primary).replace('__MAIN_ALIAS_SERVERS__', blocks)
            .replace('__SITE_SERVERS__', site_blocks))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['primary', 'domains', 'site', 'render'])
    parser.add_argument('--env', default=str(Path(__file__).resolve().parent.parent / '.env'))
    parser.add_argument('--template', default='nginx/app.conf.template')
    parser.add_argument('--output', default='nginx/generated/app.conf')
    args = parser.parse_args()
    try:
        primary, aliases = load(args.env)
        site = check_site(load_site(args.env), primary, aliases)
        if args.action == 'site':
            # Порожній рядок — сайт не налаштовано.
            print(site)
        elif args.action == 'render':
            target = Path(args.output)
            target.parent.mkdir(parents=True, exist_ok=True)
            # Keep inode: compose mounts this file, not its parent directory.
            target.write_text(render(Path(args.template).read_text(), primary, aliases, site))
        else:
            # Лише сертифікат головного домену. Сайт має окремий (site-cert.sh).
            print(primary if args.action == 'primary' else '\n'.join([primary, *aliases]))
    except ValueError as exc:
        parser.error(str(exc))
