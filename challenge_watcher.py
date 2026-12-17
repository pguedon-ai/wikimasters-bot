#!/usr/bin/env python3
"""WikiMasters challenge watcher: detects the 'Verification rapide'
(Cloudflare Turnstile) modal, tries to tick the checkbox, then DETACHES from
CDP immediately and reconnects 10 s later.

Why detach: Cloudflare tracks CDP connections; keeping a debugging client
attached while the challenge runs gets the session flagged. The watcher
connects only to READ the state, and attaches as briefly as possible.
"""
import asyncio, sys, time
from playwright.async_api import async_playwright

from config import CDP_URL

STATE_JS = '''(() => { const t = document.body.innerText;
    const enc = Array.from(document.querySelectorAll('button')).find(x => /^Encore/.test(x.textContent.trim()));
    return {url: location.pathname, verif: t.includes('Vérification rapide'), ouvrir: t.includes('Ouvrir'),
            enc: enc ? enc.textContent.trim()+(enc.disabled?' (grayed)':' (ACTIVE)') : null}; })()'''

async def quick_state():
    """Flash connection to read the state, disconnect immediately."""
    try:
        async with async_playwright() as pw:
            b = await pw.chromium.connect_over_cdp(CDP_URL)
            pages = [p for c in b.contexts for p in c.pages if "wiki-masters" in (p.url or "")]
            if not pages:
                await b.close(); return None
            r = await pages[0].evaluate(STATE_JS)
            await b.close()
            return r
    except Exception as e:
        print(f"quick_state err: {str(e)[:60]}", flush=True)
        return None

async def attempt_and_detach():
    """Attach, tick the checkbox if possible, detach. Returns a log string."""
    log = []
    async with async_playwright() as pw:
        b = await pw.chromium.connect_over_cdp(CDP_URL)
        try:
            pages = [p for c in b.contexts for p in c.pages if "wiki-masters" in (p.url or "")]
            if not pages:
                return "no wiki tab"
            page = pages[0]
            await page.bring_to_front()
            # Turnstile checkbox: historical offsets (center -187 px, cy = h/2+27).
            # Coordinates are VIEWPORT-RELATIVE — the window size changes between
            # sessions, so never hardcode absolute pixels.
            box = await page.evaluate("({w: innerWidth, h: innerHeight})")
            for dx in (-187, -127, -160):
                try:
                    await page.mouse.click(box["w"]/2 + dx, box["h"]/2 + 27)
                    log.append(f"checkbox click dx={dx}")
                    await asyncio.sleep(1.5)
                except Exception as e:
                    log.append(f"click err dx={dx}: {str(e)[:40]}")
        finally:
            await b.close()   # DETACH immediately
    return " | ".join(log) or "nothing done"

async def main():
    print(f"[{time.strftime('%H:%M:%S')}] challenge watcher started", flush=True)
    prev, cooldown_until = None, 0
    while True:
        try:
            async with async_playwright() as pw:
                b = await pw.chromium.connect_over_cdp(CDP_URL)
                print(f"[{time.strftime('%H:%M:%S')}] === CONNECTED ===", flush=True)
                while True:
                    try:
                        pages = [p for c in b.contexts for p in c.pages if "wiki-masters" in (p.url or "")]
                        if not pages:
                            await asyncio.sleep(5); continue
                        r = await pages[0].evaluate(STATE_JS)
                        if str(r) != prev:
                            print(f"[{time.strftime('%H:%M:%S')}] state -> {r}", flush=True)
                            prev = str(r)
                        if r["verif"] and time.time() > cooldown_until:
                            tentatives = 0
                            while tentatives < 5:
                                tentatives += 1
                                mode = "pure detach" if tentatives == 1 else "checkbox click + detach"
                                print(f"[{time.strftime('%H:%M:%S')}] CHALLENGE — attempt {tentatives}/5 ({mode})", flush=True)
                                res = "no click (pure detach)" if tentatives == 1 else await attempt_and_detach()
                                if tentatives == 1:
                                    # pure detach: close the monitoring connection directly
                                    try: await b.close()
                                    except Exception: pass
                                print(f"[{time.strftime('%H:%M:%S')}] detached. actions: {res}", flush=True)
                                pause = 60 if tentatives == 1 else 30
                                print(f"[{time.strftime('%H:%M:%S')}] reconnecting in {pause} s…", flush=True)
                                await asyncio.sleep(pause)
                                # check the state after the pause (flash connection)
                                etat = await quick_state()
                                print(f"[{time.strftime('%H:%M:%S')}] state after pause: {etat}", flush=True)
                                if not (etat and etat.get("verif")):
                                    print(f"[{time.strftime('%H:%M:%S')}] challenge resolved after {tentatives} attempt(s)", flush=True)
                                    break
                                cooldown_until = time.time()
                            cooldown_until = time.time() + 60
                            break  # leave to reconnect in monitor mode
                    except Exception as e:
                        print(f"[{time.strftime('%H:%M:%S')}] loop err: {str(e)[:70]}", flush=True)
                        break
                    await asyncio.sleep(3)
        except Exception as e:
            print(f"[{time.strftime('%H:%M:%S')}] reconnect in 5s… {str(e)[:60]}", flush=True)
            await asyncio.sleep(5)

asyncio.run(main())
