"""
TRIGGERED scenarios — automatic screen surveillance.

A "triggered" scenario is stored like a regular scenario in the builder
database, but its first entries are trigger metadata:

    {"meta": "trigger", "url_match": "wiki-masters.com",
     "detect_text": "Verification rapide", "cooldown_s": 15}

The watcher (started by sg-hud-builder) scans every tab every 5 s: if the URL
contains `url_match` AND `detect_text` appears in the page, the scenario steps
are executed automatically (same actions as the HUD), with no user
interaction and no manual scenario launch.

A triggered scenario cannot fire more than once per `cooldown_s` (default 15)
per tab, to let the action take effect.

Note: detect_text matches the GAME's French UI ("Vérification rapide").
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from datetime import datetime
from pathlib import Path

from playwright.async_api import Page

from action_builder.actions import run_action

# Adjust to your deployment.
DB_PATH = Path("/home/ubuntu/applications/instagram-ui-tests/explorer/output/builder/scenarios.db")
LOG_FILE = Path("/home/ubuntu/applications/vnc-hud/watcher.log")
SCAN_INTERVAL_S = 5


def log(msg: str) -> None:
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
    print(line, flush=True)
    try:
        with LOG_FILE.open("a") as f:
            f.write(line + "\n")
    except OSError:
        pass


def load_triggered() -> list[dict]:
    """Returns [{name, trigger, steps}] for every triggered scenario."""
    out = []
    try:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        for row in conn.execute("SELECT name, steps_json FROM scenarios"):
            try:
                steps = json.loads(row["steps_json"])
            except Exception:
                continue
            trig = next((s for s in steps if isinstance(s, dict) and s.get("meta") == "trigger"), None)
            if trig:
                out.append({
                    "name": row["name"],
                    "trigger": trig,
                    "steps": [s for s in steps if not (isinstance(s, dict) and s.get("meta"))],
                })
        conn.close()
    except Exception as exc:  # noqa: BLE001 — missing/corrupt DB: passive watcher
        log(f"cannot read triggered scenarios: {exc}")
    return out


class Watcher:
    def __init__(self) -> None:
        self.last_fired: dict[str, float] = {}  # (name|page.url) -> timestamp
        self.running: set[str] = set()

    async def scan_once(self, pages: list[Page]) -> None:
        for trg_sc in load_triggered():
            trig = trg_sc["trigger"]
            url_match = (trig.get("url_match") or "").lower()
            detect = trig.get("detect_text") or ""
            cooldown = int(trig.get("cooldown_s") or 15)
            if not url_match or not detect or not trg_sc["steps"]:
                continue
            for page in pages:
                try:
                    url = page.url or ""
                except Exception:
                    continue
                if url_match not in url.lower():
                    continue
                key = f"{trg_sc['name']}|{url}"
                if time.time() - self.last_fired.get(key, 0) < cooldown:
                    continue
                if key in self.running:
                    continue
                try:
                    body = await page.evaluate("document.body.innerText")
                except Exception:
                    continue  # tab is navigating
                if detect not in body:
                    continue
                self.last_fired[key] = time.time()
                self.running.add(key)
                log(f"trigger '{trg_sc['name']}' on {url[:60]} (text '{detect}' detected)")
                asyncio.ensure_future(self._toast(page, trg_sc["name"]))
                asyncio.ensure_future(self._fire(trg_sc, page, key))

    async def _toast(self, page: Page, name: str) -> None:
        """Visual notification in the page: a triggered scenario is running."""
        try:
            await page.evaluate(
                """(name) => {
                    const t = document.createElement('div');
                    t.id = '__ab-toast';
                    t.textContent = '⚡ Triggered scenario: ' + name;
                    t.style.cssText = 'position:fixed;bottom:18px;left:18px;z-index:2147483647;' +
                        'background:#14161a;color:#ffd166;border:1px solid #ff9f43;border-radius:10px;' +
                        'padding:12px 18px;font:600 13px system-ui;box-shadow:0 8px 32px rgba(0,0,0,.6);' +
                        'opacity:0;transition:opacity .3s';
                    document.documentElement.appendChild(t);
                    requestAnimationFrame(function(){ t.style.opacity = '1'; });
                    setTimeout(function(){ t.style.opacity = '0'; setTimeout(function(){ t.remove(); }, 400); }, 6000);
                }""",
                name,
            )
        except Exception:
            pass  # non-blocking toast

    async def _fire(self, trg_sc: dict, page: Page, key: str) -> None:
        try:
            for i, s in enumerate(trg_sc["steps"], 1):
                act = s.get("action", {})
                sel_obj = s.get("selector") or {}
                sel = sel_obj.get("selector", "") if isinstance(sel_obj, dict) else ""
                try:
                    res = await run_action(page, sel, act.get("type", ""), act.get("value", ""))
                    log(f"  [{trg_sc['name']}] step {i} [{act.get('type')}] -> {'OK' if res.get('ok') else 'FAIL ' + str(res.get('message'))[:60]}")
                except Exception as exc:  # noqa: BLE001
                    log(f"  [{trg_sc['name']}] step {i} exception: {str(exc)[:100]}")
        finally:
            self.running.discard(key)


async def start_watcher(get_pages) -> None:
    """Watch loop — `get_pages()` returns the list of tabs.

    Triggered scenarios are re-read on EVERY scan: a scenario added to the
    database (via the HUD or plain SQL) becomes active within ~5 s, with no
    service restart.
    """
    watcher = Watcher()
    log(f"watcher started — scanning every {SCAN_INTERVAL_S}s")
    while True:
        try:
            await watcher.scan_once(await get_pages())
        except Exception as exc:  # noqa: BLE001 — never kill the loop
            log(f"scan exception: {str(exc)[:120]}")
        await asyncio.sleep(SCAN_INTERVAL_S)
