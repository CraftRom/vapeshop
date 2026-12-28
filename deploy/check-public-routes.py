#!/usr/bin/env python3
"""Read-only main/legacy route gate. External mode validates DNS and trusted TLS."""
import argparse
import http.client
import json
import re
import socket
import ssl
import sys
from urllib.parse import urlsplit
from domain_config import check_site, env_values, load, load_site


class OriginHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, address, port, context):
        super().__init__(host, port, timeout=8, context=context)
        self.address = address

    def connect(self):
        sock = socket.create_connection((self.address, self.port), self.timeout)
        try:
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except BaseException:
            sock.close()
            raise


def valid_robots(response, site='', *, staging=False):
    """Check our literal directives, allowing Cloudflare to prepend its own groups."""
    status, headers, body = response
    if status != 200 or headers.get('content-type', '').split(';')[0].strip().lower() != 'text/plain':
        return False
    if re.search(rb'<(?:!doctype|html|head|body|script)\b', body, re.I):
        return False
    agents, rules, sitemaps = set(), set(), set()
    has_rules = False
    for line in body.decode('utf-8-sig', 'replace').splitlines():
        key, _, value = line.partition('#')[0].partition(':')
        key, value = key.strip().lower(), value.strip()
        if key == 'user-agent':
            if has_rules:
                agents.clear()
                has_rules = False
            agents.add(value)
        elif key in ('allow', 'disallow'):
            has_rules = True
            if '*' in agents:
                rules.add((key, value))
        elif key == 'sitemap':
            sitemaps.add(value)
    if staging:
        return ('disallow', '/') in rules and not any(k == 'allow' and v for k, v in rules) and not sitemaps
    if ('disallow', '/') in rules or ('disallow', '/api/') not in rules:
        return False
    if any(('allow', path) in rules for key, path in rules if key == 'disallow'):
        return False
    if not site:
        return True
    return (sitemaps == {f'https://{site}/sitemap.xml'}
            and ('allow', '/') in rules and ('allow', '/api/public/') in rules)


def run(args):
    primary, aliases = load(args.env)
    site = check_site(load_site(args.env), primary, aliases) if args.site else ''
    if args.site and not site:
        raise ValueError('SITE_DOMAIN is empty')
    context = ssl.create_default_context() if args.external or args.ca_file else ssl._create_unverified_context()
    if args.ca_file:
        context.load_verify_locations(args.ca_file)

    def get(host, path, secure=True):
        if secure:
            connection = OriginHTTPS(host, host if args.external else args.address, args.https_port, context)
        else:
            connection = http.client.HTTPConnection(host if args.external else args.address, args.http_port, timeout=8)
        try:
            connection.request('GET', path, headers={'Host': host, 'User-Agent': 'ELFAR-route-check/1.0'})
            response = connection.getresponse()
            body = response.read(2 * 1024 * 1024)
            return response.status, dict((k.lower(), v) for k, v in response.getheaders()), body
        finally:
            connection.close()

    def require(ok, host, path, result):
        status, headers, _ = result
        if not ok:
            # Do not print response bodies, query tokens or webhook URLs.
            raise RuntimeError(f'{host} {urlsplit(path).path}: status={status}, cf-ray={headers.get("cf-ray", "none")}')

    if args.site:
        staging = env_values(args.env).get('STAGING', '').lower() in ('true', 'yes', '1', 'on', 'y', 't')
        return check_site_routes(site, get, require, staging=staging)

    robots = get(primary, '/robots.txt')
    require(valid_robots(robots), primary, '/robots.txt', robots)
    health = get(primary, '/api/health')
    require(health[0] == 200 and 'application/json' in health[1].get('content-type', ''), primary, '/api/health', health)
    if not isinstance(json.loads(health[2]), dict):
        raise RuntimeError('Health did not return a JSON object')
    app = get(primary, '/app/')
    require(app[0] == 200 and 'text/html' in app[1].get('content-type', ''), primary, '/app/', app)
    scripts = re.findall(r'<script\b[^>]*\bsrc=[\"\']([^\"\']+)', app[2].decode('utf-8', 'replace'), re.I)
    assets = [urlsplit(v).path for v in scripts if urlsplit(v).path.startswith('/app/assets/') and urlsplit(v).netloc in ('', primary)]
    if not assets:
        raise RuntimeError('Mini App HTML has no application script under /app/assets/')
    asset = get(primary, assets[0])
    require(asset[0] == 200 and ('javascript' in asset[1].get('content-type', '') or 'ecmascript' in asset[1].get('content-type', '')), primary, assets[0], asset)
    path = '/app/?tgWebAppStartParam=compatibility-check&source=old-link'
    for alias in aliases:
        for secure in (False, True):
            result = get(alias, path, secure)
            require(result[0] in (301, 308) and result[1].get('location') == 'https://' + primary + path, alias, path, result)
        print(f'OK legacy {alias} -> {primary} (HTTP + HTTPS, path + query)')
    print(f'OK {primary}: API JSON, storefront HTML and application asset; TLS=' + ('verified' if args.external or args.ca_file else 'loopback bootstrap probe'))


def check_site_routes(site, get, require, *, staging=False):
    """Vaporka website: own host, HTML + asset, storefront API; panel API closed."""
    plain = get(site, '/', secure=False)
    require(plain[0] in (301, 308) and plain[1].get('location', '').startswith('https://' + site + '/'), site, '/ (http)', plain)
    page = get(site, '/')
    require(page[0] == 200 and 'text/html' in page[1].get('content-type', ''), site, '/', page)
    html = page[2].decode('utf-8', 'replace')
    if 'id="root"' not in html:
        raise RuntimeError(f'{site} /: not the website SPA (wrong upstream?)')
    scripts = [urlsplit(v).path for v in re.findall(r'<script\b[^>]*\bsrc=[\"\']([^\"\']+)', html, re.I)]
    assets = [v for v in scripts if v.startswith('/assets/')]
    if not assets:
        raise RuntimeError(f'{site} /: no /assets/ script — not the Vaporka website build')
    asset = get(site, assets[0])
    require(asset[0] == 200 and 'javascript' in asset[1].get('content-type', ''), site, assets[0], asset)
    config = get(site, '/api/public/site-config')
    require(config[0] == 200 and 'application/json' in config[1].get('content-type', ''), site, '/api/public/site-config', config)
    if not json.loads(config[2]).get('shop_name'):
        raise RuntimeError('site-config has no shop_name')
    closed = get(site, '/api/orders')
    require(closed[0] == 404, site, '/api/orders (must be closed on the site domain)', closed)
    # SEO (shop/services/seo.py): теги з SSI, robots/sitemap з API, справжній 404.
    if '<!--#' in html:
        raise RuntimeError(f'{site} /: SSI is off — <head> tags are not inserted (ssi on in the site server block)')
    robots = get(site, '/robots.txt')
    require(valid_robots(robots, site, staging=staging), site, '/robots.txt', robots)
    # /sitemap.xml — індекс розділів (як у ACCORD); розділ товарів — справжній urlset.
    sitemap = get(site, '/sitemap.xml')
    require(sitemap[0] == 200 and b'<sitemapindex' in sitemap[2]
            and f'https://{site}/sitemap-products.xml'.encode() in sitemap[2], site, '/sitemap.xml', sitemap)
    products = get(site, '/sitemap-products.xml')
    require(products[0] == 200 and b'<urlset' in products[2], site, '/sitemap-products.xml (must reach the API, not the static site)', products)
    missing = get(site, '/product/999999999-check')
    require(missing[0] == 404, site, '/product/999999999 (unknown page must be HTTP 404)', missing)
    # Кошик не заборонено в robots.txt, тож від пошуку його закриває саме noindex.
    cart = get(site, '/cart')
    require(cart[0] == 200 and re.search(rb'<meta name="robots" content="noindex', cart[2]), site, '/cart (must be noindex)', cart)
    print(f'OK site {site}: HTML, asset, site-config, SEO (SSI, robots, sitemap, 404); panel API closed')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env', default='../.env')
    parser.add_argument('--external', action='store_true')
    parser.add_argument('--address', default='127.0.0.1')
    parser.add_argument('--http-port', type=int, default=80)
    parser.add_argument('--https-port', type=int, default=443)
    parser.add_argument('--ca-file')
    parser.add_argument('--site', action='store_true', help='check the Vaporka website (SITE_DOMAIN) instead of the shop')
    args = parser.parse_args()
    try:
        run(args)
    except (OSError, ValueError, RuntimeError, http.client.HTTPException) as exc:
        print(f'FAIL public routes: {exc}', file=sys.stderr)
        sys.exit(1)
