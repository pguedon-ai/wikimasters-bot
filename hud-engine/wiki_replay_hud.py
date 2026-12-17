"""
WikiMasters — standalone runner for the "wiki_packs" HUD scenario.

Plays the scenario built through the Action Builder HUD (SQLite database)
WITHOUT the HUD browser: it reads start_url, the loop condition and the steps,
and executes them with the same action pipeline (actions.run_action) the HUD
uses. Needs the action_builder package (actions.py) on sys.path.

Expected scenario shape in steps_json:
  {meta: start_url, value: URL}      -> navigated before execution
  {meta: loop, while_selector: SEL}  -> the body repeats while SEL matches
  regular steps (click / turnstile / repeat_click / ...)

Usage: python3 wiki_replay_hud.py [scenario_name=wiki_packs]
Output: concise summary on stdout (cron no_agent jobs deliver it verbatim).
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path

try:
    from playwright.async_api import async_playwright
except ModuleNotFoundError:
    # the scheduler does not use /usr/bin/python3 (the only interpreter with
    # Playwright installed): re-execute the script with the right interpreter.
    sys.exit(subprocess.run(["/usr/bin/python3", __file__] + sys.argv[1:]).returncode)

# Adjust to your deployment: the package that provides action_builder.actions,
# and the paths of the scenario DB / log.
sys.path.insert(0, "/home/ubuntu/applications/instagram-ui-tests")

from action_builder.actions import run_action

DB_PATH = Path("/home/ubuntu/applications/instagram-ui-tests/explorer/output/builder/scenarios.db")
CDP_URL = "http://127.0.0.1:9222"
LOG = Path("/home/ubuntu/applications/wiki-masters/replay.log")
MAX_LOOPS = 15


def log(msg: str) -> None:
    line = f"{datetime.now():%H:%M:%S} {msg}"
    print(line, flush=True)
    try:
        with LOG.open("a") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")
    except OSError:
        pass


def load_scenario(name: str) -> dict:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT steps_json FROM scenarios WHERE name = ?", (name,)).fetchone()
    conn.close()
    if not row:
        raise SystemExit(f'scenario "{name}" not found in {DB_PATH}')
    return json.loads(row[0])


async def main(name: str) -> int:
    steps_all = load_scenario(name)
    start_url = next((s["value"] for s in steps_all if s.get("meta") == "start_url"), None)
    loop_sel = next((s.get("while_selector") for s in steps_all if s.get("meta") == "loop"), None)
    steps = [s for s in steps_all if not s.get("meta")]
    log(f'scenario "{name}": {len(steps)} steps | start={start_url} | loop={bool(loop_sel)}')

    async with async_playwright() as pw:
        browser = await pw.chromium.connect_over_cdp(CDP_URL)
        page = next(
            (p for c in browser.contexts for p in c.pages if "wiki-masters" in (p.url or "")),
            None,
        )
        if page is None:
            page = await browser.contexts[0].new_page()
        # background tabs get their timers throttled by Chrome (modal buttons
        # stay disabled forever) — always bring the tab to the front first
        await page.bring_to_front()
        await page.goto(start_url, wait_until="domcontentloaded")
        await asyncio.sleep(6)

        loops = 0
        while True:
            if loop_sel:
                try:
                    await page.locator(loop_sel).first.wait_for(state="visible", timeout=5000)
                except Exception:
                    log("loop: condition no longer true — done")
                    break
            loops += 1
            if loops > MAX_LOOPS:
                log("max loop count reached")
                break
            ok_all = True
            for i, s in enumerate(steps, 1):
                act = s.get("action", {})
                sel_obj = s.get("selector") or {}
                if isinstance(sel_obj, dict) and sel_obj.get("kind") == "script" and sel_obj.get("script"):
                    # script-based selection (preferred over generated
                    # nth-of-type paths, which break when the modal changes)
                    js = sel_obj["script"]
                    handle = await page.evaluate_handle(js)
                    el = handle.as_element()
                    if el is None:
                        log(f"  loop {loops} step {i} [{act.get('type')}] -> FAIL: script found no element")
                        ok_all = False
                        break
                    # tag the element for the existing action pipeline
                    await page.evaluate("el => { document.querySelectorAll('[data-ab-target]').forEach(e => e.removeAttribute('data-ab-target')); el.setAttribute('data-ab-target','1'); }", el)
                    sel = "[data-ab-target]"
                else:
                    sel = sel_obj.get("selector", "") if isinstance(sel_obj, dict) else ""
                res = await run_action(page, sel, act.get("type", ""), act.get("value", ""))
                log(f"  loop {loops} step {i} [{act.get('type')}] -> {'OK' if res.get('ok') else 'FAIL: ' + str(res.get('message'))[:60]}")
                if not res.get("ok"):
                    ok_all = False
                    break
            if not ok_all:
                break
            await asyncio.sleep(2)

        log(f"done: {loops} pack(s) processed")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "wiki_packs")))
