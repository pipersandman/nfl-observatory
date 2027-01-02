#!/usr/bin/env python3
"""Request every redirect in frontend/.htaccess from a real Apache (#286).

    python scripts/redirect_check.py          (needs Docker and a built site: build_static.py first)
    python scripts/redirect_check.py --live   (the same addresses on nflobservatory.com, after a deploy)

Starts the official Apache image on this machine with frontend/ as its site, HTTPS on
and AllowOverride All, then requests each address in addresses() and every sitemap page.
Fails on a syntax error or any 500, a wrong target, a loop, or an extra hop. Then it
breaks the .htaccess in three ways and fails unless each one is caught. Exit 0 or 1.
"""

import argparse
import http.client
import re
import ssl
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

FRONTEND = Path(__file__).resolve().parent.parent / 'frontend'
HOST = 'nflobservatory.com'
# httpd 2.4.72 (Debian), pinned by digest like the workflow's actions
IMAGE = 'httpd@sha256:1d8c9f08f254f0c26dd44956602919754ee47cc82290f6ab57ea8b89ee9490fc'
CONF = """LoadModule rewrite_module modules/mod_rewrite.so
LoadModule ssl_module modules/mod_ssl.so
Listen 443
ServerName nflobservatory.com
<Directory "/usr/local/apache2/htdocs">
    AllowOverride All
</Directory>
<VirtualHost *:443>
    DocumentRoot /usr/local/apache2/htdocs
    SSLEngine on
    SSLCertificateFile /check/cert.pem
    SSLCertificateKeyFile /check/key.pem
</VirtualHost>
"""


def team_codes() -> list[str]:
    from build_static import TEAM_NAMES
    return sorted(TEAM_NAMES)


def addresses(teams) -> dict[str, str]:
    """{address to request: the page it must reach in exactly one redirect}"""
    out = {}
    for t in teams:
        low = t.lower()
        for a in (f'/team/{low}', f'/team/{low}/', f'/team/{low.capitalize()}/', f'/team/{t}', f'/teams/{low}',
                  f'/teams/{t}/', f'/team-penalty-stats/{low}'):
            out[a] = f'/team/{t}/'
    return {**out, '/teams/': '/team/', '/referees/': '/crew/', '/crew/john-perry/': '/crew/john-parry/',
            '/penalty-trends/': '/trends/', '/faq/': '/guide/', '/methodology/': '/guide/'}


def pages() -> list[str]:
    return re.findall(r'<loc>https://nflobservatory\.com([^<]*)', (FRONTEND / 'sitemap.xml').read_text(encoding='utf-8'))


def problems(connect, teams, pages=()) -> list[str]:
    """Every address that doesn't end where it should."""
    bad, conn = [], connect()

    def get(path):
        conn.request('GET', path, headers={'Host': HOST, 'User-Agent': 'redirect-check'})
        r = conn.getresponse()
        r.read()
        return r.status, r.headers.get('Location')

    for path, want in addresses(teams).items():
        status, to = get(path)
        goal = f'https://{HOST}{want}'
        if status != 301 or (to or '').split('#')[0] != goal:
            bad.append(f'{path}: {status} {to or ""}, expected 301 {goal}')
    for path in [f'/team/{t}/' for t in teams] + list(pages):
        status, to = get(path)
        if status != 200:
            loop = ' (redirects to itself)' if to and urlsplit(to).path == path else ''
            bad.append(f'{path}: {status} {to or ""}{loop}, expected 200')
    conn.close()
    return bad


def breaks(text: str) -> dict[str, tuple[str, str]]:
    """{name: (broken .htaccess, text its problems must contain)}"""
    return {'syntax error': (text + '\nNotADirective on\n', ': 500 '),
            'wrong target': (text.replace(f'https://{HOST}/team/KC/ ', f'https://{HOST}/team/BUF/ '), '/team/BUF/, expected'),
            'loop': (text.replace('    RewriteCond %{REQUEST_URI} !^/team/KC/$\n', ''), 'redirects to itself')}


def local(teams) -> int:
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / 'check.conf').write_text(CONF)
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1', '-subj', f'/CN={HOST}',
                        '-keyout', tmp / 'key.pem', '-out', tmp / 'cert.pem'], check=True, capture_output=True)
        live = tmp / 'htaccess'   # read by Apache on every request, so it can be swapped while running
        original = (FRONTEND / '.htaccess').read_text(encoding='utf-8')
        live.write_text(original, encoding='utf-8')
        tmp.chmod(0o755)
        box = subprocess.run(
            ['docker', 'run', '-d', '-p', '127.0.0.1::443', '-v', f'{FRONTEND}:/usr/local/apache2/htdocs:ro',
             '-v', f'{live}:/usr/local/apache2/htdocs/.htaccess:ro', '-v', f'{tmp}:/check:ro', IMAGE,
             'httpd-foreground', '-c', 'Include /check/check.conf'], check=True, capture_output=True, text=True).stdout.strip()
        try:
            # A throwaway certificate on this machine only, so it isn't verified
            context = ssl._create_unverified_context()
            port = None

            def connect():
                return http.client.HTTPSConnection('127.0.0.1', port, context=context, timeout=20)

            for _ in range(40):
                try:
                    port = int(subprocess.run(['docker', 'port', box, '443'], check=True, capture_output=True,
                                              text=True).stdout.split(':')[-1])
                    connect().connect()
                    break
                except (OSError, ValueError, subprocess.CalledProcessError):
                    time.sleep(0.25)
            else:
                print(subprocess.run(['docker', 'logs', box], capture_output=True, text=True).stderr)
                print('FAIL  Apache did not start')
                return 1
            found = problems(connect, teams, pages())
            report(found, teams, len(pages()))
            missed = 0
            for name, (text, sign) in breaks(original).items():
                live.write_text(text, encoding='utf-8')
                caught = [p for p in problems(connect, teams) if sign in p]
                print(f"{'PASS' if caught else 'FAIL'}  broken on purpose, {name}: "
                      + (f'caught ({len(caught)}), e.g. {caught[0]}' if caught else 'NOT caught'))
                missed += not caught
            return 1 if found or missed else 0
        finally:
            subprocess.run(['docker', 'rm', '-f', box], capture_output=True)


def report(found, teams, n_pages) -> None:
    for p in found:
        print('   ', p)
    print(f"{'FAIL' if found else 'PASS'}  {len(addresses(teams))} redirects, {len(teams)} team pages"
          + (f', {n_pages} sitemap pages' if n_pages else '') + f': {len(found)} problems')


def main() -> int:
    ap = argparse.ArgumentParser(description='Check the redirects in frontend/.htaccess')
    ap.add_argument('--live', action='store_true', help='check nflobservatory.com instead of a local Apache')
    args = ap.parse_args()
    teams = team_codes()
    if not args.live:
        return local(teams)
    found = problems(lambda: http.client.HTTPSConnection(HOST, timeout=20), teams)
    report(found, teams, 0)
    return 1 if found else 0


if __name__ == '__main__':
    sys.exit(main())
