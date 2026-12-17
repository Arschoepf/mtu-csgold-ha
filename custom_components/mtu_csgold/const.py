"""Constants for the MTU CS Gold integration."""

DOMAIN = "mtu_csgold"

BASE = "https://cardservices.mtu.edu"
LOGIN_PATH = "/login/ldap.php"
LEDGER_PATH = "/student/access_view.php"
WELCOME_PATH = "/student/welcome.php"

CONF_USERNAME = "username"
CONF_PASSWORD = "password"
CONF_TAP_INTERVAL = "tap_interval"
CONF_BALANCE_INTERVAL = "balance_interval"
CONF_IDLE_INTERVAL = "idle_interval"
CONF_IDLE_AFTER = "idle_after"
CONF_RELOAD_ALL = "reload_all_entries"

DEFAULT_TAP_INTERVAL = 5           # seconds between ledger polls
MIN_TAP_INTERVAL = 5              # guard against hammering the site
DEFAULT_BALANCE_INTERVAL = 900     # 15 min, matching the CLI tools;
                                    # taps still trigger an immediate refresh
DEFAULT_IDLE_INTERVAL = 60         # relaxed interval while quiet (0 = disabled)
DEFAULT_IDLE_AFTER = 1800          # quiet period (30 min) before idle stretch kicks in
MAX_BACKOFF_INTERVAL = 600        # cap for error backoff (10 min)