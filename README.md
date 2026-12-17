# wikimasters-bot

A Playwright/CDP automation bot for the WikiMasters card game
(wiki-masters.com): opens the hourly packs, bulk-discards junk cards, and
keeps the 5 marketplace listing slots filled with a degressive pricing
policy. It drives the **persistent Chrome that you watch in noVNC**, so a
human can see (and take over) everything the bot does, live.

![Architecture](docs/screenshots/architecture.png)

## How it works

Everything is driven over the **Chrome DevTools Protocol** of a real,
persistent Chrome (`--remote-debugging-port`, persistent profile). There is
no headless instance and no second browser: the bot and the human share the
same tabs, which matters because the game fights automation (see below).

```
cron (hourly) ──► hourly_process.sh
                     │
     ┌───────────────┼────────────────────┐
     ▼               ▼                    ▼
 wiki_packs      sweep_rpc.py         fill_ventes.py
 (packs via      (bulk discard        (list best cards,
  HUD scenario)   of R/PC/C)           degressive pricing)
     │               │                    │
     └──── all of them drive the same tab ────┘
                     │
                     ▼
      Chrome CDP (trusted input events only)
                     │
        persistent profile, watched in noVNC
```

### Scripts

| Script | What it does |
|---|---|
| `fill_ventes.py` | Fills `Mes ventes` to 5/5. Lists from the first collection pages (the valuable cards), excluding favorites. Price = floor(average x 0.98), then x0.95 cumulative per past failure (failures are parsed from the marketplace History tab: `NON VENDUE` + lowest tried price). A card whose next price falls below the floor is discarded directly. C/PC/R without sales history are discarded too; SR/UR/L without history are protected. Includes a verify-then-retry loop guaranteeing 5/5. |
| `sweep_rpc.py` | One-shot bulk discard of ALL R/PC/C via the collection's **selection flow** (filter rarity → select page → discard + countdown dialog). Far more reliable than the per-card modal. Run repeatedly until `selected: 0`. |
| `sweep_banales.py` | Legacy per-card discard sweep with the same policy (kept for reference). |
| `scan_valeurs.py` | Market-value scanner: opens every card detail and dumps rarity/name/average/favorite to CSV. |
| `list_top.py` | Lists specific cards (by name) at market average x0.98. |
| `challenge_watcher.py` | Detects the Turnstile "Verification rapide" modal, ticks the checkbox, then **detaches from CDP immediately** (Cloudflare flags sessions with a live debugger attached) and reconnects later. |
| `hourly_process.sh` | The hourly cron: packs → bulk discard → market refill. |
| `config.py` | All deployment/personal values (CDP URL, favorites, pricing policy, floor). |

### The HUD engine (`hud-engine/`)

The pack-opening flow is not hardcoded: it is a **scenario** built with an
in-page Action Builder HUD injected into the persistent Chrome, stored in a
SQLite database, and replayed headlessly.

- `vnc_hud_builder.py` — the service that attaches to the persistent Chrome
  over CDP and injects the HUD + IDE into the tabs (every 10 s it re-injects
  into any tab missing the HUD). Needs the `action_builder` package
  (hud.js / actions.py / selector_ai.py — the in-page editor itself).
- `trigger_scenarios.py` — "triggered" scenarios: a scenario whose first
  entry is `{"meta":"trigger", url_match, detect_text, cooldown_s}` is fired
  automatically by a watcher that scans every tab every 5 s. The game's
  Turnstile modal is handled this way (`wiki_turnstile` scenario): the HUD
  click pipeline resolves it without interrupting whatever else is running.
- `wiki_replay_hud.py` — plays the `wiki_packs` scenario (start_url +
  loop + script-based selectors) without the HUD, using the same
  `actions.run_action` pipeline.
- `scenarios/wiki_packs.json`, `scenarios/wiki_turnstile.json` — the
  current production scenarios, exported.

Why this design: the game's card-reveal modal needs real mouse events, is
frozen in background tabs (Chrome throttles their timers — buttons stay
`disabled` forever), and may "zombify" after heavy DOM manipulation. The
scenario runner brings the tab to the front before every interaction and the
whole flow is rebuilt cleanly when a modal goes stale.

## Language note (important)

The WikiMasters site is in **French**, so every UI matcher — `'Défausser'`,
`'Mes ventes (n/5)'`, `'Suivant'`, `'Moyenne'`, `'NON VENDUE'`, … — **must
stay French**: those strings are matched against the game's DOM, not shown
to the user. All comments, docstrings and log output in this repo are
English.

## Installation

Requirements: a Linux box running a persistent, noVNC-visible Chrome with
`--remote-debugging-port=9222` (see the companion repo
[p4c0/vnc-hud](https://github.com/p4c0/vnc-hud) for that whole stack).
Python: `pip install websockets playwright` (and the `action_builder`
package for the HUD engine; `pip install google-genai` if you want the
AI-selector backend).

```bash
git clone https://github.com/<you>/wikimasters-bot
cd wikimasters-bot

# 1. edit config.py: CDP URL, your favorites, pricing policy
$EDITOR config.py

# 2. smoke test the market filler by hand (a logged-in wiki-masters tab
#    must be open in the watched Chrome)
python3 fill_ventes.py

# 3. install the hourly cron (hermes or plain crontab):
#    0 * * * *  /path/to/hourly_process.sh >> packs.log 2>&1

# 4. optional: the HUD engine service
sudo cp hud-engine/sg-hud-builder.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now sg-hud-builder
```

Hard-won behaviors encoded in these scripts (do not "simplify" them away):

- clicks are always `Input.dispatchMouseEvent` (mouseMoved → pressed →
  released) at live `getBoundingClientRect()` centers — React modals ignore
  synthetic clicks, and the game eats `click` events in its modals
  (`pointerdown` is what it listens to);
- cards are clicked on their **lower-center** — the favorite-star toggle
  sits top-right and a mis-aimed click flips the user's favorites;
- the `Page N / 3` marker is verified after every pagination click;
- the `Moyenne` value can be a stale read from the previously opened card —
  identical values across cards mean a cached number;
- every market-touching script takes `/tmp/wikimasters_fill.lock` (O_EXCL,
  stolen after 15 min) — two scripts must never drive the same tab.

## Security / legal

This automates a game against its intended usage. It only touches the
game's own UI in your own logged-in session, stores no credentials, and
sends nothing anywhere. Use it at your own risk (accounts can be banned).

## License

MIT.
