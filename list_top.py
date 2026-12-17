#!/usr/bin/env python3
"""Targeted lister: lists SPECIFIC cards of the WikiMasters collection
(configured by name in TARGETS below) at market average x0.98.
UI matchers are French.
"""
import json, urllib.request, asyncio, websockets, re, math

from config import CDP_URL, BASE_URL, PRICE_FACTOR_FIRST

# Replace with the card names you want to list right away.
TARGETS = ['Example Card One', 'Example Card Two']


async def main():
    tabs = json.load(urllib.request.urlopen(CDP_URL + '/json'))
    wiki = [t for t in tabs if t['type'] == 'page' and 'wiki-masters' in t.get('url', '')]
    ws_url = next(t['webSocketDebuggerUrl'] for t in wiki if '/collection' in t.get('url', '') or '/marketplace' in t.get('url', '') or '/pulls' in t.get('url', ''))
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
            for _ in range(4):
                box = await js('''(() => { const bs = Array.from(document.querySelectorAll('button')).filter(b => b.querySelector('svg.lucide-x, svg[class*=x]') && b.getBoundingClientRect().width < 60);
                    if (!bs.length) return null; const r = bs[0].getBoundingClientRect(); return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2}); })()''')
                if box:
                    b = json.loads(box); await mouse(b['x'], b['y'])
                else:
                    await cmd('Input.dispatchKeyEvent', {'type': 'keyDown', 'key': 'Escape', 'code': 'Escape', 'windowsVirtualKeyCode': 27})
                    await cmd('Input.dispatchKeyEvent', {'type': 'keyUp', 'key': 'Escape', 'code': 'Escape', 'windowsVirtualKeyCode': 27})
                await asyncio.sleep(1.5)
                if await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => x.querySelector('svg.lucide-star, svg[class*=star]') || /aux ench/i.test(x.textContent)); return b ? 'modal' : 'gone'; })()''') == 'gone':
                    return True
            return False
        async def wait_moyenne():
            for _ in range(12):
                raw = await js('''(() => { const lbl = Array.from(document.querySelectorAll('span')).find(el => el.children.length === 0 && /^moyenne$/i.test(el.textContent.trim()));
                    if (!lbl) return null; const v = (lbl.parentElement.lastElementChild.textContent || '').trim().replace(/[^0-9]/g, ''); return v || null; })()''')
                if raw: return int(raw)
                await asyncio.sleep(1)
            return None

        remaining = list(TARGETS)
        for page in range(1, 4):
            if not remaining: break
            await js(f'location.href = "{BASE_URL}/collection"')
            for _ in range(10):
                await asyncio.sleep(2)
                txt = await js('document.body.innerText') or ''
                cur = re.search(r'Page (\d) / 3', txt)
                if cur and int(cur.group(1)) == page: break
            for _ in range(4):
                txt = await js('document.body.innerText') or ''
                cur = re.search(r'Page (\d) / 3', txt)
                if cur and int(cur.group(1)) == page: break
                box = await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => /Suivant/.test(x.textContent));
                    if (!b || b.disabled) return null; const r = b.getBoundingClientRect(); return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2}); })()''')
                if not box: break
                b = json.loads(box); await mouse(b['x'], b['y'])
                await asyncio.sleep(2)
            info = None
            for _ in range(6):
                info = await js('''(() => { try {
                    const ok = el => { const r = el.getBoundingClientRect(); return r.width > 140 && r.width < 260 && r.height > 180 && r.y > 120 && el.querySelector('img'); };
                    const els = Array.from(document.querySelectorAll('div')).filter(el => ok(el) && !ok(el.parentElement));
                    const out = [];
                    for (const el of els) {
                        const r = el.getBoundingClientRect();
                        out.push({x: Math.round(r.x + r.width/2), y: Math.round(r.y + r.height/2), nom: el.textContent.slice(0, 60)});
                    }
                    return JSON.stringify(out);
                } catch(e) { return 'ERR:' + e.message; } })()''')
                if info and not info.startswith('ERR:') and json.loads(info): break
                await asyncio.sleep(3)
            if not info or info.startswith('ERR:'):
                print(f'page {page}: no cards read'); continue
            for c in json.loads(info):
                hit = next((t for t in remaining if t in c['nom']), None)
                if not hit: continue
                await mouse(c['x'], c['y'])
                await asyncio.sleep(2.5)
                box = await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => /aux ench/i.test(x.textContent));
                    if (!b) return null; const r = b.getBoundingClientRect(); return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2,d:b.disabled}); })()''')
                if not box:
                    print(f"{hit}: no auction button -> skip"); await close_modal(); continue
                b = json.loads(box); await mouse(b['x'], b['y'])
                await asyncio.sleep(2)
                moy = await wait_moyenne()
                if not moy:
                    print(f"{hit}: unreadable average -> skip"); await close_modal(); continue
                price = math.floor(moy * PRICE_FACTOR_FIRST)
                await js('''(() => { const i = document.querySelector('input[type=number]');
                    const p = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                    p.call(i, 'PRICE'); i.dispatchEvent(new Event('input', {bubbles:true})); return i.value; })()'''.replace('PRICE', str(price)))
                box = await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => /lancer/i.test(x.textContent));
                    if (!b) return null; const r = b.getBoundingClientRect(); return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2,d:b.disabled}); })()''')
                if not box or json.loads(box)['d']:
                    print(f"{hit}: launch unavailable -> skip"); await close_modal(); continue
                b = json.loads(box); await mouse(b['x'], b['y'])
                await asyncio.sleep(3)
                remaining.remove(hit)
                print(f"LISTED: {hit} (average {moy} -> price {price})", flush=True)
        print('Remaining unprocessed:', remaining)

asyncio.run(main())
