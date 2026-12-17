"""
Action Builder HUD -> persistent Chrome (CDP).

Instead of launching its own Playwright Chrome (as action_builder.run_builder
does), this service ATTACHES to the persistent Chrome of the VPS through
connect_over_cdp and injects the same HUD + IDE into its tabs. The bindings
exposed to the HUD reuse action_builder.actions / selector_ai / scenario_db
unchanged, so you need that package on sys.path (see IG_TESTS below).

- Visible and manually operable in noVNC (the human watches the same screen)
- Scenario DB: explorer/output/builder/scenarios.db (same as the builder)
- HUD_URL_FILTER: optional URL substring to restrict injection
  (e.g. HUD_URL_FILTER=wiki-masters). Empty = all tabs.

Modes:
    python3 vnc_hud_builder.py            # attach + inject (permanent)
    python3 vnc_hud_builder.py --check    # verify HUD/modules without attaching
    python3 vnc_hud_builder.py --status   # CDP connection state
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

# Root of the package providing action_builder (hud.js / actions.py /
# selector_ai.py / scenario_db.py). Adjust to your deployment.
IG_TESTS = Path("/home/ubuntu/applications/instagram-ui-tests")
sys.path.insert(0, str(IG_TESTS))

from playwright.async_api import BrowserContext, Page, Playwright, async_playwright

from action_builder.run_builder import _hud_bundle

CDP_URL = os.getenv("HUD_CDP_URL", "http://127.0.0.1:9222")
URL_FILTER = os.getenv("HUD_URL_FILTER", "").strip().lower()


async def _run_watcher(browser) -> None:
    """TRIGGERED scenarios: screen surveillance every 5 s."""
    from trigger_scenarios import start_watcher

    async def get_pages():
        return [p for c in browser.contexts for p in c.pages]

    await start_watcher(get_pages)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("vnc_hud")


def _allowed(url: str) -> bool:
    if not URL_FILTER:
        return True
    return URL_FILTER in (url or "").lower()


async def _inject_into_page(page: Page) -> None:
    """Direct injection (already-open tabs: the init script only covers
    future navigations)."""
    try:
        url = page.url or ""
    except Exception:
        url = ""
    if not _allowed(url):
        return
    try:
        await page.evaluate(_hud_bundle())
        logger.info("HUD injected into tab: %s", (url or "about:blank")[:90])
    except Exception as exc:  # noqa: BLE001 — page loading / HTTP-auth tab
        logger.debug("deferred injection (%s): %s", (url or "?")[:60], exc)


async def _wire_context(context: BrowserContext) -> None:
    """Bindings + init script on a context, HUD into its existing tabs."""
    bundle = _hud_bundle()

    # The binding functions are the same as run_builder (signature (source, ...)
    # — Playwright passes the source payload as a dict).
    from action_builder.run_builder import (
        _binding_export_scenario,
        _binding_load_last_scenario,
        _binding_load_scenario,
        _binding_list_scenarios,
        _binding_record_selector_result,
        _binding_run_action,
        _binding_run_script_action,
        _binding_save_scenario,
        _binding_suggest_selectors,
        _binding_test_script,
    )

    bindings = {
        "runAction": _binding_run_action,
        "suggestSelectors": _binding_suggest_selectors,
        "recordSelectorResult": _binding_record_selector_result,
        "exportScenario": _binding_export_scenario,
        "saveScenario": _binding_save_scenario,
        "loadLastScenario": _binding_load_last_scenario,
        "listScenarios": _binding_list_scenarios,
        "loadScenario": _binding_load_scenario,
        "testScript": _binding_test_script,
        "runScriptAction": _binding_run_script_action,
    }
    for name, fn in bindings.items():
        try:
            await context.expose_binding(name, fn)
        except Exception as exc:  # noqa: BLE001 — already exposed on this context
            logger.debug("binding %s: %s", name, exc)

    try:
        await context.add_init_script(bundle)
        logger.info("HUD init script registered (%d bytes) — will be injected on every navigation", len(bundle))
    except Exception as exc:  # noqa: BLE001
        logger.warning("add_init_script failed: %s", exc)

    for page in context.pages:
        await _inject_into_page(page)

    def _on_page(page: Page) -> None:
        asyncio.ensure_future(_inject_into_page(page))

    context.on("page", _on_page)


async def run() -> int:
    from action_builder.scenario_db import init_db

    init_db()
    logger.info("Scenario DB OK")

    async with async_playwright() as pw:  # noqa: SIM117
        logger.info("CDP connection -> %s", CDP_URL)
        browser = await pw.chromium.connect_over_cdp(CDP_URL)
        logger.info("Connected to persistent Chrome (%s tab(s) total)", sum(len(c.pages) for c in browser.contexts))

        for context in browser.contexts:
            await _wire_context(context)

        # New contexts (a different-profile window) are rare; cover the case
        # by rescanning periodically.
        known = {id(c) for c in browser.contexts}
        watcher_task = asyncio.ensure_future(_run_watcher(browser))
        while True:
            await asyncio.sleep(10)
            # Self-repair: any http(s) tab without the HUD gets injected
            # (tabs created outside this CDP connection do not always fire
            # the "page" event — only rely on the scan).
            for context in browser.contexts:
                for p in context.pages:
                    try:
                        if not _allowed(p.url or ""):
                            continue
                        if not (p.url or "").startswith("http"):
                            continue
                        has = await p.evaluate("!!window.__actionBuilderHud")
                        if not has:
                            await _inject_into_page(p)
                    except Exception:
                        continue
            for context in browser.contexts:
                if id(context) not in known:
                    known.add(id(context))
                    logger.info("New browser context detected")
                    await _wire_context(context)
        # browser.close() on exit only DISCONNECTS (it never closes Chrome)


def status() -> int:
    import urllib.request

    try:
        data = json.load(urllib.request.urlopen(f"{CDP_URL}/json", timeout=3))
        print(f"Chrome CDP {CDP_URL}: {len(data)} target(s)")
        for t in data[:10]:
            print(f"  - {t.get('title', '')[:60]} | {t.get('url', '')[:70]}")
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"Chrome CDP unreachable: {exc}")
        return 1


def check_mode() -> int:
    hud = (IG_TESTS / "action_builder" / "hud.js").read_text()
    ide = (IG_TESTS / "action_builder" / "ide.js").read_text()
    ok = "__actionBuilderHud" in hud and "setPicking" in hud and "__actionBuilderIde" in ide
    from action_builder import actions, scenario_db, scenario_store, selector_ai  # noqa: F401

    print("check HUD/IDE/modules:", "OK" if ok else "FAIL")
    return 0 if ok else 1


def amain() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--status", action="store_true")
    args = parser.parse_args()
    if args.check:
        return check_mode()
    if args.status:
        return status()
    try:
        return asyncio.run(run())
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(amain())
