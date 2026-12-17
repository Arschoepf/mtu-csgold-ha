"""Shared authentication/session handling for the CS Gold scripts.

The site (Illumia CS Gold WebCard Center v8.00.17) authenticates via:
  1. GET /login/ldap.php — sets the session cookie (`defaultlang`, a
     random session id) and embeds a per-page anti-CSRF token
     (`var __sesstok = '...'`).
  2. POST user + pass + __sesstok to the same URL.

Credentials come from (in order): environment variables
CARDSERVICES_USER / CARDSERVICES_PASS, or the macOS Keychain (set up with
`cardservices-query.py --login`). The session cookie is persisted to
session_cookies.json (chmod 600) so repeated runs don't re-authenticate.
"""

import json
import os
import re
import subprocess

import requests

BASE = "https://cardservices.mtu.edu"
LOGIN_URL = BASE + "/login/ldap.php"
LEDGER_URL = BASE + "/student/access_view.php"
WELCOME_URL = BASE + "/student/welcome.php"

KEYCHAIN_SERVICE = "cardservices-scraper"
_DIR = os.path.dirname(os.path.abspath(__file__))
SETTINGS_PATH = os.path.join(_DIR, "settings.json")
SESSION_FILE = os.path.join(_DIR, "session_cookies.json")


class AuthError(RuntimeError):
    """Raised when authentication fails or no credentials are available."""


class bcolors:
    HEADER = '\033[95m'
    OKBLUE = '\033[94m'
    OKCYAN = '\033[96m'
    OKGREEN = '\033[92m'
    WARNING = '\033[93m'
    FAIL = '\033[91m'
    ENDC = '\033[0m'
    BOLD = '\033[1m'
    UNDERLINE = '\033[4m'


# ---------------------------------------------------------------- credentials

def load_username():
    env = os.environ.get("CARDSERVICES_USER")
    if env:
        return env
    if os.path.exists(SETTINGS_PATH):
        try:
            with open(SETTINGS_PATH) as f:
                user = json.load(f).get("username")
                if user:
                    return user
        except (json.JSONDecodeError, OSError):
            pass
    return None


def load_password(user):
    env = os.environ.get("CARDSERVICES_PASS")
    if env:
        return env
    if user:
        r = subprocess.run(
            ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", user, "-w"],
            capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    return None


def save_credentials(user, password):
    """Store the username in settings.json (not secret) and the password
    in the macOS Keychain."""
    with open(SETTINGS_PATH, "w") as f:
        json.dump({"username": user}, f, indent=2)
    subprocess.run(["security", "delete-generic-password",
                    "-s", KEYCHAIN_SERVICE, "-a", user],
                   capture_output=True)
    subprocess.run(["security", "add-generic-password",
                    "-s", KEYCHAIN_SERVICE, "-a", user, "-w", password],
                   check=True, capture_output=True)


# ---------------------------------------------------------------- session

def base_headers(referer=None):
    return {
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.9',
        'Referer': referer or LEDGER_URL,
        'User-Agent': ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) '
                       'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/118.0.0.0 Safari/537.36'),
    }


def make_session():
    """A requests.Session pre-loaded with any persisted cookies."""
    session = requests.Session()
    if os.path.exists(SESSION_FILE):
        try:
            with open(SESSION_FILE) as f:
                for c in json.load(f):
                    session.cookies.set(c["name"], c["value"],
                                        domain=c["domain"], path="/")
        except (json.JSONDecodeError, OSError):
            pass
    return session


def save_session_cookies(session):
    cookies = [{"name": c.name, "value": c.value, "domain": c.domain}
               for c in session.cookies if "mtu.edu" in (c.domain or "")]
    if cookies:
        with open(SESSION_FILE, "w") as f:
            json.dump(cookies, f)
        os.chmod(SESSION_FILE, 0o600)


def do_login(session, user=None, password=None):
    """Authenticate against the CS Gold LDAP form using the stored or
    given credentials. Returns the authenticated requests.Response for the
    ledger page."""
    user = user or load_username()
    password = password or (load_password(user) if user else None)
    if not user or not password:
        raise AuthError(
            "No credentials available. Run: python3 cardservices-query.py --login")

    headers = base_headers(referer=LOGIN_URL)
    r = session.get(LOGIN_URL, headers=headers, timeout=30)
    m = re.search(r"var __sesstok = '([^']+)'", r.text)
    if not m:
        raise AuthError("Could not find the __sesstok token on the login page; "
                        "the site login flow may have changed again.")

    r = session.post(LOGIN_URL,
                     data={"user": user, "pass": password, "__sesstok": m.group(1)},
                     headers={**headers,
                              'Content-Type': 'application/x-www-form-urlencoded'},
                     timeout=30)
    save_session_cookies(session)

    # Verify: the ledger page should no longer bounce us to the login form.
    r = session.get(LEDGER_URL, headers=base_headers(), timeout=30)
    if "/login/" in r.url:
        raise AuthError("Login failed: the site redirected back to the login "
                        "page. Check your username/password.")
    return r


def get(path, session=None):
    """GET a page on cardservices.mtu.edu, transparently re-authenticating
    once if the session is missing/expired."""
    session = session or make_session()
    url = path if path.startswith("http") else BASE + path
    r = session.get(url, headers=base_headers(referer=url), timeout=30)

    if "/login/" in r.url or "Your session has expired" in r.text:
        r = do_login(session=session)
    return r