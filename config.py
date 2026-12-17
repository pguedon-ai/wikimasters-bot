"""Central configuration for the WikiMasters bot.

Everything personal or deployment-specific lives here — the scripts import
their constants from this module so no account data is hardcoded elsewhere.

NOTE ON LANGUAGES: the WikiMasters web app itself is in FRENCH. All strings
used as UI selectors / matchers ('Défausser', 'Mes ventes', 'Suivant',
'Verification rapide'...) MUST stay French — they are matched against the
site, not shown to the user. Code comments and log output are English.
"""

# Chrome DevTools Protocol endpoint of the persistent Chrome that is visible
# in noVNC (the bot drives the same tab a human can watch).
CDP_URL = "http://127.0.0.1:9222"

# The game.
BASE_URL = "https://www.wiki-masters.com"

# Where cron logs go.
LOG_DIR = "/home/ubuntu/applications/wiki-masters"

# Log files (per script).
LOG_MARKET = "ventes.log"
LOG_REPLAY = "replay.log"

# Action Builder scenario database (HUD scenarios live here).
SCENARIOS_DB = ("/home/ubuntu/applications/instagram-ui-tests/"
                "explorer/output/builder/scenarios.db")

# Cards the bot must NEVER list or discard. The game does not expose the
# favorite state reliably in the DOM, so the user maintains this list.
# Replace with your own card names.
FAVORITES = [
    "Example Favorite One",
    "Example Favorite Two",
]

# Pricing policy (used by fill_ventes.py):
PRICE_FACTOR_FIRST = 0.98     # initial list price = floor(average * 0.98)
PRICE_FACTOR_FAIL = 0.95      # cumulative -5% per failed auction
PRICE_FLOOR = 10              # below this the card is discarded, not listed
DISCARDABLE_RARITIES = ("C", "PC", "R")   # always junk; SR/UR/L protected

# Anti-concurrency lock (two cron jobs can fire together).
LOCK_FILE = "/tmp/wikimasters_fill.lock"
LOCK_STALE_SECONDS = 900      # steal the lock after 15 min
