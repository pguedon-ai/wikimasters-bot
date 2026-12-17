#!/usr/bin/env python3
"""Per-card discard sweep of WikiMasters commons (legacy; prefer sweep_rpc.py).

Walks the collection grid, reads the market average of each card through the
auction modal, and discards C cards / R+PC whose value is below the floor,
while keeping SR/UR/L and favorites intact. UI matchers are French.
"""
import json, urllib.request, asyncio, websockets, base64, re

from config import CDP_URL, BASE_URL, FAVORITES, PRICE_FLOOR


async def main():
    tabs = json.load(urllib.request.urlopen(CDP_URL + '/json'))
    wiki = [t for t in tabs if t['type'] == 'page' and 'wiki-masters' in t.get('url', '')]
    ws_url = next(t['webSocketDebuggerUrl'] for t in wiki if '/collection' in t.get('url', '') or '/pulls' in t.get('url', '') or '/marketplace' in t.get('url', ''))
    async with websockets.connect(ws_url, max_size=50*1024*1024) as ws:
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
                if await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => /aux ench|fauss/i.test(x.textContent)); return b ? 'modal' : 'gone'; })()''') == 'gone':
                    return True
            return False
        async def wait_moyenne():
            for _ in range(8):
                raw = await js('''(() => { const lbl = Array.from(document.querySelectorAll('span')).find(el => el.children.length === 0 && /^moyenne$/i.test(el.textContent.trim()));
                    if (!lbl) return null; const v = (lbl.parentElement.lastElementChild.textContent || '').trim().replace(/[^0-9]/g, ''); return v || null; })()''')
                if raw: return int(raw)
                await asyncio.sleep(1)
            return None

        await js(f'location.href = "{BASE_URL}/collection"')
        for _ in range(10):
            await asyncio.sleep(2)
            if 'Page 1 / 3' in (await js('document.body.innerText') or ''): break
        discarded, kept = [], []
        for page in range(1, 4):
            txt = await js('document.body.innerText') or ''
            cur = re.search(r'Page (\d) / 3', txt)
            if cur and int(cur.group(1)) != page:
                for _ in range(6):
                    box = await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => /Suivant/.test(x.textContent) && !x.disabled);
                        if (!b) return null; const r = b.getBoundingClientRect(); return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2}); })()''')
                    if not box:
                        await asyncio.sleep(2); continue
                    b = json.loads(box); await mouse(b['x'], b['y']); await asyncio.sleep(2.5)
                    cur2 = re.search(r'Page (\d) / 3', await js('document.body.innerText') or '')
                    if cur2 and int(cur2.group(1)) == page: break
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
                        const nom = raw.slice(rarete.length).slice(0, 35);
                        out.push({x: Math.round(r.x + r.width/2), y: Math.round(r.y + r.height/2), rarete: rarete, nom: nom});
                    }
                    return JSON.stringify(out);
                } catch(e) { return 'ERR:' + e.message; } })()''')
                if info and not info.startswith('ERR:') and json.loads(info): break
                await asyncio.sleep(3)
            if not info or info.startswith('ERR:'):
                print(f'page {page}: unreadable'); continue
            cards = json.loads(info)
            print(f'--- Page {page}: {len(cards)} cards', flush=True)
            for c in cards:
                print(f'  card: {c["rarete"]} {c["nom"]}', flush=True)
                if any(f in c['nom'] for f in FAVORITES): continue
                if c['rarete'] not in ('C', 'PC', 'R'): continue  # SR+/L untouched
                # click LOWER-CENTER of the card (favorite star sits top-right)
                await mouse(c['x'], c['y'])
                await asyncio.sleep(2.2)
                # read the average through the auction modal
                box = await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => /aux ench/i.test(x.textContent));
                    if (!b) return null; const r = b.getBoundingClientRect(); return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2}); })()''')
                moy = None
                if box:
                    b = json.loads(box); await mouse(b['x'], b['y'])
                    await asyncio.sleep(1.5)
                    moy = await wait_moyenne()
                decision = None
                if c['rarete'] == 'C': decision = 'discard (common)'
                elif moy is None: decision = 'discard (no sales history)'
                elif moy < PRICE_FLOOR: decision = f'discard (average {moy} < {PRICE_FLOOR})'
                else: decision = f'keep (average {moy})'
                # close the auction modal if open
                if box:
                    await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => /annuler/i.test(x.textContent)); if (b) b.click(); })()''')
                    await asyncio.sleep(1)
                if decision.startswith('keep'):
                    kept.append(f"{c['rarete']}:{c['nom']}:{moy}")
                    print('KEPT:', kept[-1], flush=True)
                    await close_modal(); continue
                # click Discard
                box = await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => /fauss/i.test(x.textContent));
                    if (!b) return null; const r = b.getBoundingClientRect(); return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2,d:b.disabled}); })()''')
                if not box or json.loads(box)['d']:
                    print(f"  {c['nom']}: cannot discard -> keep", flush=True)
                    kept.append(f"{c['rarete']}:{c['nom']}:discard-impossible")
                    await close_modal(); continue
                b = json.loads(box); await mouse(b['x'], b['y'])
                await asyncio.sleep(2)
                # possible confirmation screen
                for _ in range(3):
                    conf = await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => /confirm|oui|defauss/i.test(x.textContent) && !/annuler/i.test(x.textContent));
                        if (!b) return null; const r = b.getBoundingClientRect(); return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2,t:b.textContent.trim()}); })()''')
                    if not conf: break
                    b = json.loads(conf)
                    if b['t'].strip().lower() in ('défausser', 'defausser', 'confirmer', 'oui'):
                        print('  confirmation:', b['t'], flush=True)
                        await mouse(b['x'], b['y']); await asyncio.sleep(2)
                    else: break
                # verify: the modal is gone / card removed
                txt = await js('document.body.innerText') or ''
                okd = '/ aux ench' not in txt and 'Défausser' not in txt
                discarded.append(f"{c['rarete']}:{c['nom']} ({decision})")
                print('DISCARDED:', discarded[-1], flush=True)
                if not okd:
                    await close_modal()
        print(f'\n=== SUMMARY: {len(discarded)} discarded, {len(kept)} kept ===')
        for d in discarded: print(' -', d)
        for k in kept: print(' ~', k)
        r = await cmd('Page.captureScreenshot', {'format': 'png'})
        open('/tmp/cdp_sweep.png', 'wb').write(base64.b64decode(r['result']['data']))

asyncio.run(main())
