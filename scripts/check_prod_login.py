#!/usr/bin/env python3
"""Prove whether an Odoo login is accepted or refused (JSON-RPC /web/session/authenticate).

Used before opening public access, after a database password rotation and after a
quarantined restore. Standard library only.

Exit codes
  0   observed matches --expect
  1   the opposite was observed (or the "new" password is still Odoo's initial one)
  2   undetermined: unreachable, redirect, server error, second factor or login
      cooldown. This never counts as a refusal.
  64  usage error

The password comes from a hidden prompt, from stdin (--password-stdin) or, for the
initial-password probe, from --initial-password. It is never accepted as an argument
and never printed. Plain http is allowed to a loopback address only.
"""
import argparse
import getpass
import json
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request

INITIAL_PASSWORD = 'admin'  # Odoo's value for the admin user of a new database
LOOPBACK_HOSTS = {'127.0.0.1', '::1', 'localhost'}
EXIT_MATCH, EXIT_MISMATCH, EXIT_UNDETERMINED, EXIT_USAGE = 0, 1, 2, 64


class UsageError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError(message)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def parse_args(argv):
    ap = _Parser(description=__doc__.split('\n')[0], allow_abbrev=False)
    ap.add_argument('--url', default='http://127.0.0.1:28069')
    ap.add_argument('--db', default='alter3d_prod')
    ap.add_argument('--login', required=True)
    ap.add_argument('--expect', required=True, choices=('accepted', 'refused'))
    source = ap.add_mutually_exclusive_group()
    source.add_argument('--initial-password', action='store_true',
                        help="probe with Odoo's initial password for a new database")
    source.add_argument('--password-stdin', action='store_true', help='read one line from stdin')
    ap.add_argument('--cafile', help='CA bundle for a private TLS certificate')
    ap.add_argument('--timeout', type=float, default=20.0)
    args = ap.parse_args(argv)
    parts = urllib.parse.urlsplit(args.url)
    if parts.scheme not in ('http', 'https') or not parts.hostname:
        raise UsageError('--url must be an http or https URL')
    if parts.scheme == 'http' and parts.hostname not in LOOPBACK_HOSTS:
        raise UsageError('refusing to send a password over plain http to a remote host; use https')
    return args


def read_password(args):
    if args.initial_password:
        return INITIAL_PASSWORD
    if args.password_stdin:
        password = sys.stdin.buffer.readline().decode('utf-8').rstrip('\r\n')
    elif sys.stdin.isatty():
        password = getpass.getpass(f'Odoo password for {args.login}: ')
    else:
        raise UsageError('no terminal for a password prompt; use --password-stdin')
    if not password:
        raise UsageError('empty password')
    return password


def authenticate(args, password):
    """Return (observed, detail) where observed is accepted, refused or undetermined."""
    body = json.dumps({'jsonrpc': '2.0', 'method': 'call', 'params': {
        'db': args.db, 'login': args.login, 'password': password}}).encode('utf-8')
    request = urllib.request.Request(args.url.rstrip('/') + '/web/session/authenticate', data=body,
                                     headers={'Content-Type': 'application/json'})
    handlers = [_NoRedirect(), urllib.request.ProxyHandler({})]
    if request.type == 'https':
        handlers.append(urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=args.cafile)))
    try:
        with urllib.request.build_opener(*handlers).open(request, timeout=args.timeout) as response:
            payload = json.loads(response.read(1_000_000))
    except urllib.error.HTTPError as exc:
        return 'undetermined', f'HTTP {exc.code}'
    except ValueError:
        return 'undetermined', 'response is not JSON'
    except OSError as exc:  # URLError, timeouts, resets, TLS errors
        reason = getattr(exc, 'reason', exc)
        return 'undetermined', f'{type(reason).__name__}'
    if not isinstance(payload, dict):
        return 'undetermined', 'unexpected response shape'
    error = payload.get('error')
    if error:
        data = (error.get('data') or {}) if isinstance(error, dict) else {}
        name = str(data.get('name') or 'unknown error')
        if name == 'odoo.exceptions.AccessDenied':
            if 'Too many login failures' in str(data.get('message') or ''):
                return 'undetermined', 'login cooldown active; wait one minute and retry'
            return 'refused', 'AccessDenied'
        return 'undetermined', f'server error {name}'
    result = payload.get('result')
    if isinstance(result, dict):
        uid = result.get('uid')
        if isinstance(uid, int) and not isinstance(uid, bool) and uid > 0:
            return 'accepted', f'uid={uid}'
        return 'undetermined', 'no session user (second factor required?)'
    return 'undetermined', 'unexpected response shape'


def main(argv=None):
    try:
        args = parse_args(sys.argv[1:] if argv is None else argv)
        password = read_password(args)
    except UsageError as exc:
        print(f'check_prod_login: {exc}', file=sys.stderr)
        return EXIT_USAGE
    prefix = f'LOGIN_CHECK url={args.url} db={args.db} login={args.login} expected={args.expect}'
    if args.expect == 'accepted' and password == INITIAL_PASSWORD and not args.initial_password:
        print(f'{prefix} observed=not-tried detail=this is the initial password')
        print('LOGIN_CHECK_FAILED')
        return EXIT_MISMATCH
    observed, detail = authenticate(args, password)
    print(f'{prefix} observed={observed} detail={detail}')
    if observed == args.expect:
        print('LOGIN_CHECK_OK')
        return EXIT_MATCH
    print('LOGIN_CHECK_FAILED')
    return EXIT_UNDETERMINED if observed == 'undetermined' else EXIT_MISMATCH


if __name__ == '__main__':
    sys.exit(main())
