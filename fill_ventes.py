#!/usr/bin/env python3
"""Keep the 5 marketplace listing slots of WikiMasters filled.

Lists the best available cards (excluding favorites) at average x0.98, with a
degressive retry policy (x0.95 per past failure). Cards worth less than the
price floor are discarded instead of being listed.

Run it from a cron job every 30 min. Log: <LOG_DIR>/ventes.log
IMPORTANT: UI matchers are French — they match the game's French interface.
"""
import json, urllib.request, asyncio, websockets, base64, re, math
from datetime import datetime

from config import (CDP_URL, BASE_URL, LOG_DIR, LOG_MARKET, FAVORITES,
                    PRICE_FACTOR_FIRST, PRICE_FACTOR_FAIL, PRICE_FLOOR,
                    DISCARDABLE_RARITIES, LOCK_FILE, LOCK_STALE_SECONDS)

LOG = f"{LOG_DIR}/{LOG_MARKET}"


def log(msg, echo=True):
    line = f"{datetime.now().isoformat(timespec='seconds')} {msg}"
    if echo: print(msg)
    with open(LOG, 'a') as f: f.write(line + '\n')


async def main():
    # anti-overlap lock (hourly cycle + 10 min check can overlap)
    import os, atexit, sys
    try:
        fd = os.open(LOCK_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        atexit.register(lambda: os.path.exists(LOCK_FILE) and os.remove(LOCK_FILE))
    except FileExistsError:
        age = 0
        try: age = __import__('time').time() - os.path.getmtime(LOCK_FILE)
        except OSError: pass
        if age > LOCK_STALE_SECONDS:
            os.remove(LOCK_FILE)  # orphan lock older than 15 min
        else:
            print('already running, skip'); return
    tabs = json.load(urllib.request.urlopen(CDP_URL + '/json'))
    wiki = [t for t in tabs if t['type'] == 'page' and 'wiki-masters' in t.get('url', '')]
    tab = next((t for t in wiki if '/pulls' in t.get('url') or '/collection' in t.get('url', '') or '/marketplace' in t.get('url', '')), wiki[0] if wiki else None)
    if not tab:
        req = urllib.request.Request(CDP_URL + '/json/new?' + BASE_URL + '/marketplace', method='PUT')
        tab = json.load(urllib.request.urlopen(req))
    async with websockets.connect(tab['webSocketDebuggerUrl'], max_size=50*1024*1024) as ws:
        mid = 0
        async def cmd(method, params=None):
            nonlocal mid; mid += 1
            await ws.send(json.dumps({'id': mid, 'method': method, 'params': params or {}}))
            while True:
                r = json.loads(await ws.recv())
                if r.get('id') == mid: return r
        async def js(e):
            return (await cmd('Runtime.evaluate', {'expression': e, 'awaitPromise': True}))['result']['result'].get('value')
        async def mouse(x, y):
            for t, bt in [('mouseMoved', 0), ('mousePressed', 1), ('mouseReleased', 0)]:
                await cmd('Input.dispatchMouseEvent', {'type': t, 'x': x, 'y': y, 'button': 'left', 'clickCount': 1, 'buttons': bt})
        async def close_modal():
            for _ in range(3):
                box = await js('''(() => { const bs = Array.from(document.querySelectorAll('button')).filter(b => b.querySelector('svg.lucide-x, svg[class*=x]') && b.getBoundingClientRect().width < 60);
                    if (!bs.length) return null; const r = bs[0].getBoundingClientRect(); return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2}); })()''')
                if box:
                    b = json.loads(box); await mouse(b['x'], b['y'])
                else:
                    await cmd('Input.dispatchKeyEvent', {'type': 'keyDown', 'key': 'Escape', 'code': 'Escape', 'windowsVirtualKeyCode': 27})
                    await cmd('Input.dispatchKeyEvent', {'type': 'keyUp', 'key': 'Escape', 'code': 'Escape', 'windowsVirtualKeyCode': 27})
                await asyncio.sleep(1.2)
                if await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => x.querySelector('svg.lucide-star, svg[class*=star]') || /aux ench/i.test(x.textContent)); return b ? 'modal' : 'gone'; })()''') == 'gone':
                    return True
            return False
        async def ventes_count():
            await js(f'location.href = "{BASE_URL}/marketplace"')
            for _ in range(10):
                await asyncio.sleep(2)
                txt = await js('document.body.innerText') or ''
                m = re.search(r'Mes ventes \((\d)/5\)', txt)  # "My listings (n/5)"
                if m: return int(m.group(1))
            return None

        async def wait_moyenne():
            # "Moyenne" label = market average, loads asynchronously (~3-5 s)
            for _ in range(12):
                raw = await js('''(() => { const lbl = Array.from(document.querySelectorAll('span')).find(el => el.children.length === 0 && /^moyenne$/i.test(el.textContent.trim()));
                    if (!lbl) return null; const v = (lbl.parentElement.lastElementChild.textContent || '').trim().replace(/[^0-9]/g, ''); return v || null; })()''')
                if raw: return int(raw)
                await asyncio.sleep(1)
            return None

        async def defausser_carte():
            # from the card detail: Discard -> dialog -> confirm
            box = await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => /fauss/i.test(x.textContent));
                if (!b) return null; const r = b.getBoundingClientRect(); return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2,d:b.disabled}); })()''')
            if not box or json.loads(box)['d']: return False
            b = json.loads(box); await mouse(b['x'], b['y'])
            await asyncio.sleep(2)
            for _ in range(15):
                box = await js('''(() => { const cancel = Array.from(document.querySelectorAll('button')).find(x => x.textContent.trim() === 'Annuler');
                    if (!cancel) return null;
                    const b = Array.from(document.querySelectorAll('button')).filter(x => x.textContent.trim().startsWith('Défausser') && x !== cancel && !x.textContent.includes('(+')).pop();
                    if (!b) return null; const rr = b.getBoundingClientRect(); return JSON.stringify({x:rr.x+rr.width/2,y:rr.y+rr.height/2,d:b.disabled}); })()''')
                if box and not json.loads(box)['d']:
                    b = json.loads(box); await mouse(b['x'], b['y'])
                    await asyncio.sleep(2)
                    return True
                await asyncio.sleep(1)
            return False
        async def parse_historique():
            # open the History tab, count NON VENDUE (unsold) entries and the
            # lowest price tried per card name
            await js(f'location.href = "{BASE_URL}/marketplace"')
            for _ in range(10):
                await asyncio.sleep(2)
                if 'Mes ventes' in (await js('document.body.innerText') or ''): break
            await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => /Historique/i.test(x.textContent)); if (b) b.click(); })()''')
            await asyncio.sleep(3)
            txt = await js('document.body.innerText') or ''
            lines = txt.split('\n')
            echecs = {}
            for i, l in enumerate(lines):
                if l.strip() == 'NON VENDUE':
                    # price = first numeric line after; name = line after the rarity line
                    mise = None
                    for j in range(i+1, min(i+4, len(lines))):
                        if lines[j].strip().isdigit(): mise = int(lines[j].strip()); break
                    for j in range(i-1, max(0, i-8), -1):
                        m = re.match(r'^(L|UR|SR|PC|R|C)$', lines[j].strip())
                        if m and j+1 < len(lines):
                            nom = lines[j+1].strip()[:30]
                            echecs.setdefault(nom, []).append(mise if mise is not None else 999999)
                            break
            return echecs

        # --- degressive pricing: failures read from the History tab ---
        echecs = await parse_historique()
        log(f'Recent NON VENDUE: {echecs if echecs else "{}"}')
        deja = None
        for _ in range(8):
            m = re.search(r'Mes ventes \((\d)/5\)', await js('document.body.innerText') or '')
            if m: deja = int(m.group(1)); break
            await asyncio.sleep(2)
        if deja is None: deja = 0
        fautif = 5 - deja
        log(f'My listings: {deja}/5 -> {fautif} to fill')
        if fautif <= 0:
            log('5/5 listings active, nothing to do')
            return
        await js(f'location.href = "{BASE_URL}/collection"')
        for _ in range(10):
            await asyncio.sleep(2)
            if 'Page 1 /' in (await js('document.body.innerText') or ''): break
        listed = 0
        for page in range(1, 4):
            if listed >= fautif: break
            for _ in range(4):
                txt = await js('document.body.innerText') or ''
                cur = re.search(r'Page (\d) / \d', txt)
                if cur and int(cur.group(1)) == page: break
                box = await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => /Suivant/.test(x.textContent));
                    if (!b || b.disabled) return null; const r = b.getBoundingClientRect(); return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2}); })()''')
                if not box: break
                b = json.loads(box); await mouse(b['x'], b['y']); await asyncio.sleep(2)
            info = None
            for _ in range(6):
                info = await js('''(() => { try {
                    const ok = el => { const r = el.getBoundingClientRect(); return r.width > 140 && r.width < 260 && r.height > 180 && r.y > 120 && el.querySelector('img'); };
                    const els = Array.from(document.querySelectorAll('div')).filter(el => ok(el) && !ok(el.parentElement));
                    const out = [];
                    for (const el of els) {
                        const r = el.getBoundingClientRect();
                        const raw = el.textContent.trim();
                        const m = raw.match(/^(UR|SR|PC|L|R|C)/);
                        const rarete = m ? m[1] : '?';
                        out.push({x: Math.round(r.x + r.width/2), y: Math.round(r.y + r.height/2), rarete: rarete, nom: raw.slice(rarete.length).slice(0, 35)});
                    }
                    return JSON.stringify(out);
                } catch(e) { return 'ERR:' + e.message; } })()''')
                if info and not info.startswith('ERR:') and json.loads(info): break
                await asyncio.sleep(3)
            if not info or info.startswith('ERR:'): continue
            for c in json.loads(info):
                if listed >= fautif: break
                if any(f in c['nom'] for f in FAVORITES): continue
                # click the card on its LOWER-CENTER: the favorite star sits top-right
                await mouse(c['x'], c['y'])
                await asyncio.sleep(2.2)
                box = await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => /aux ench/i.test(x.textContent));
                    if (!b) return null; const r = b.getBoundingClientRect(); return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2}); })()''')
                if not box:
                    await close_modal(); continue
                b = json.loads(box); await mouse(b['x'], b['y'])
                await asyncio.sleep(1.5)
                moy = None
                for _ in range(10):
                    raw = await js('''(() => { const lbl = Array.from(document.querySelectorAll('span')).find(el => el.children.length === 0 && /^moyenne$/i.test(el.textContent.trim()));
                        if (!lbl) return null; const v = (lbl.parentElement.lastElementChild.textContent || '').trim().replace(/[^0-9]/g, ''); return v || null; })()''')
                    if raw: moy = int(raw); break
                    await asyncio.sleep(1)
                if not moy:
                    if c['rarete'] in DISCARDABLE_RARITIES:
                        await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => /annuler/i.test(x.textContent)); if (b) b.click(); })()''')
                        await asyncio.sleep(1)
                        ok = await defausser_carte()
                        if ok: listed += 1
                        log(f'{"DISCARDED" if ok else "DISCARD FAILED"}: {c["nom"]} ({c["rarete"]} without history) [{listed}/{fautif}]')
                        if not ok: await close_modal()
                    else:
                        log(f'  {c["rarete"]} {c["nom"]}: no history, protected rarity -> skip')
                        await close_modal()
                    continue
                # degressive policy: -5% per past failure; below floor -> discard
                attempts = len(echecs.get(c['nom'][:30], []))
                raw_price = math.floor(moy * PRICE_FACTOR_FIRST * (PRICE_FACTOR_FAIL ** attempts))
                if attempts > 0 and min(echecs.get(c['nom'][:30], [999999])) <= PRICE_FLOOR or raw_price < PRICE_FLOOR:
                    await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => /annuler/i.test(x.textContent)); if (b) b.click(); })()''')
                    await asyncio.sleep(1)
                    ok = await defausser_carte()
                    if ok: listed += 1
                    log(f'{"DISCARDED" if ok else "DISCARD FAILED"}: {c["nom"]} (value {raw_price or moy}, below {PRICE_FLOOR} wikibidous)')
                    if not ok: await close_modal()
                    continue
                price = raw_price
                await js('''(() => { const i = document.querySelector('input[type=number]');
                    const p = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                    p.call(i, 'PRICE'); i.dispatchEvent(new Event('input', {bubbles:true})); return i.value; })()'''.replace('PRICE', str(price)))
                box = await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => /lancer/i.test(x.textContent));
                    if (!b) return null; const r = b.getBoundingClientRect(); return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2,d:b.disabled}); })()''')
                if not box or json.loads(box)['d']:
                    await close_modal(); continue
                b = json.loads(box); await mouse(b['x'], b['y'])
                await asyncio.sleep(3)
                listed += 1
                log(f'LISTED: {c["nom"]} (average {moy}, failures {attempts} -> price {price})')
                # the app navigates to the market page -> go back to the collection
                # and re-reach the current page, otherwise the loop ends after one card
                await js(f'location.href = "{BASE_URL}/collection"')
                for _ in range(10):
                    await asyncio.sleep(2)
                    if 'Page 1 /' in (await js('document.body.innerText') or ''): break
                for _ in range(4):
                    cur = re.search(r'Page (\d) / \d', await js('document.body.innerText') or '')
                    if cur and int(cur.group(1)) == page: break
                    box = await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => /Suivant/.test(x.textContent) && !x.disabled);
                        if (!b) return null; const r = b.getBoundingClientRect(); return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2}); })()''')
                    if not box: break
                    b = json.loads(box); await mouse(b['x'], b['y']); await asyncio.sleep(2)
        # guarantee 5/5: loop again until the counter shows 5/5 (max 4 extra passes)
        for passe in range(2, 6):
            await asyncio.sleep(3)
            final = await ventes_count()
            if final is None or final >= 5:
                break
            log(f'pass {passe}: only {final}/5, running again')
            await js(f'location.href = "{BASE_URL}/collection"')
            for _ in range(10):
                await asyncio.sleep(2)
                if 'Page 1 /' in (await js('document.body.innerText') or ''): break
            listed = 0
            for page in range(1, 5):
                if listed >= 5 - final: break
                for _ in range(4):
                    txt = await js('document.body.innerText') or ''
                    cur = re.search(r'Page (\d) / \d', txt)
                    if cur and int(cur.group(1)) == page: break
                    box = await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => /Suivant/.test(x.textContent));
                        if (!b || b.disabled) return null; const r = b.getBoundingClientRect(); return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2}); })()''')
                    if not box: break
                    b = json.loads(box); await mouse(b['x'], b['y']); await asyncio.sleep(2)
                info = None
                for _ in range(6):
                    info = await js('''(() => { try {
                        const ok = el => { const r = el.getBoundingClientRect(); return r.width > 140 && r.width < 260 && r.height > 180 && r.y > 120 && el.querySelector('img'); };
                        const els = Array.from(document.querySelectorAll('div')).filter(el => ok(el) && !ok(el.parentElement));
                        const out = [];
                        for (const el of els) {
                            const r = el.getBoundingClientRect();
                            const raw = el.textContent.trim();
                            const m = raw.match(/^(UR|SR|PC|L|R|C)/);
                            out.push({x: Math.round(r.x + r.width/2), y: Math.round(r.y + r.height/2), rarete: m ? m[1] : '?', nom: raw.slice(m ? m[1].length : 0).slice(0, 30)});
                        }
                        return JSON.stringify(out);
                    } catch(e) { return 'ERR:' + e.message; } })()''')
                    if info and not info.startswith('ERR:') and json.loads(info): break
                    await asyncio.sleep(3)
                if not info or info.startswith('ERR:'): continue
                for c in json.loads(info):
                    if listed >= 5 - final: break
                    if any(f in c['nom'] for f in FAVORITES): continue
                    await mouse(c['x'], c['y'])
                    await asyncio.sleep(2.2)
                    box = await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => /aux ench/i.test(x.textContent));
                        if (!b) return null; const r = b.getBoundingClientRect(); return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2}); })()''')
                    if not box:
                        await close_modal(); continue
                    b = json.loads(box); await mouse(b['x'], b['y'])
                    await asyncio.sleep(1.5)
                    moy = await wait_moyenne()
                    attempts = len(echecs.get(c['nom'][:30], []))
                    if not moy:
                        if c['rarete'] in DISCARDABLE_RARITIES:
                            await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => /annuler/i.test(x.textContent)); if (b) b.click(); })()''')
                            await asyncio.sleep(1)
                            ok = await defausser_carte()
                            log(f'{"DISCARDED" if ok else "DISCARD FAILED"}: {c["nom"]} ({c["rarete"]} without history)')
                            if not ok: await close_modal()
                        else:
                            await close_modal()
                        continue
                    raw_price = math.floor(moy * PRICE_FACTOR_FIRST * (PRICE_FACTOR_FAIL ** attempts))
                    if raw_price < PRICE_FLOOR or (attempts > 0 and min(echecs.get(c['nom'][:30], [999999])) <= PRICE_FLOOR):
                        await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => /annuler/i.test(x.textContent)); if (b) b.click(); })()''')
                        await asyncio.sleep(1)
                        ok = await defausser_carte()
                        log(f'{"DISCARDED" if ok else "DISCARD FAILED"}: {c["nom"]} (value {raw_price}, below {PRICE_FLOOR})')
                        if not ok: await close_modal()
                        continue
                    await js('''(() => { const i = document.querySelector('input[type=number]');
                        const p = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                        p.call(i, 'PRICE'); i.dispatchEvent(new Event('input', {bubbles:true})); return i.value; })()'''.replace('PRICE', str(raw_price)))
                    box = await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => /lancer/i.test(x.textContent));
                        if (!b) return null; const r = b.getBoundingClientRect(); return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2,d:b.disabled}); })()''')
                    if not box or json.loads(box)['d']:
                        await close_modal(); continue
                    b = json.loads(box); await mouse(b['x'], b['y'])
                    await asyncio.sleep(3)
                    listed += 1
                    log(f'LISTED (pass {passe}): {c["nom"]} (average {moy} -> price {raw_price})')
                    await js(f'location.href = "{BASE_URL}/collection"')
                    for _ in range(8):
                        await asyncio.sleep(2)
                        if 'Page 1 /' in (await js('document.body.innerText') or ''): break
        final = await ventes_count()
        log(f'FINAL STATE: {final}/5 listings active')

asyncio.run(main())
