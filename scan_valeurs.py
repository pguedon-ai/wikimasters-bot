#!/usr/bin/env python3
"""Market value scanner: walks the WikiMasters collection, opens every card
detail and records its market average into valeurs.csv (rarity,name,average,
favorite,note). UI matchers are French.
"""
import json, urllib.request, asyncio, websockets, re, sys

from config import CDP_URL, BASE_URL, LOG_DIR

OUT = f"{LOG_DIR}/valeurs.csv"


async def main():
    tabs = json.load(urllib.request.urlopen(CDP_URL + '/json'))
    wiki = [t for t in tabs if t['type'] == 'page' and 'wiki-masters' in t.get('url', '')]
    ws_url = next(t['webSocketDebuggerUrl'] for t in wiki if '/collection' in t.get('url', '') or '/pulls' in t.get('url', ''))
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
        async def click_btn(pat):
            box = await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => PAT.test(x.textContent));
                if (!b) return null; const r = b.getBoundingClientRect(); return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2,d:b.disabled,t:b.textContent.trim()}); })()'''.replace('PAT', pat))
            if not box: return None
            b = json.loads(box)
            if b['d']: return 'disabled'
            await mouse(b['x'], b['y'])
            await asyncio.sleep(1.2)
            return b['t']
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
                gone = await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => x.querySelector('svg.lucide-star, svg[class*=star]') || /aux ench/i.test(x.textContent)); return b ? 'modal' : 'gone'; })()''')
                if gone == 'gone': return True
            return False

        await js(f'location.href = "{BASE_URL}/collection"')
        for _ in range(10):
            await asyncio.sleep(2)
            if 'Page 1 / 3' in (await js('document.body.innerText') or ''): break
        f = open(OUT, 'w')
        f.write('rarity,name,average,favorite,note\n')
        n = 0
        for page in range(1, 4):
            for _ in range(4):
                txt = await js('document.body.innerText')
                cur = re.search(r'Page (\d) / 3', txt)
                if cur and int(cur.group(1)) == page: break
                await click_btn(r'/Suivant/')
            info = None
            for _ in range(6):
                info = await js('''(() => { try {
                const ok = el => { const r = el.getBoundingClientRect(); return r.width > 140 && r.width < 260 && r.height > 180 && r.y > 120 && el.querySelector('img'); };
                const els = Array.from(document.querySelectorAll('div')).filter(el => ok(el) && !ok(el.parentElement));
                const out = [];
                for (const el of els) {
                    const r = el.getBoundingClientRect();
                    const lines = el.textContent.split(String.fromCharCode(10)).map(s => s.trim()).filter(Boolean);
                    out.push({x: Math.round(r.x + r.width/2), y: Math.round(r.y + r.height/2), rarete: lines[0] || '?', nom: (lines[1] || '?').slice(0, 40)});
                }
                return JSON.stringify(out);
            } catch(e) { return 'ERR:' + e.message; } })()''')
                if info and not info.startswith('ERR:') and json.loads(info): break
                await asyncio.sleep(3)
            if info and info.startswith('ERR:'): print('JS err:', info); break
            cards = json.loads(info)
            print(f'--- Page {page}: {len(cards)} cards', flush=True)
            for c in cards:
                # click LOWER-CENTER of the card (favorite star sits top-right)
                await mouse(c['x'], c['y'])
                await asyncio.sleep(2)
                # favorite star in the detail modal
                fav = await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => x.querySelector('svg.lucide-star, svg[class*=star]'));
                    if (!b) return '?';
                    const p = b.querySelector('svg path');
                    const fill = p ? (p.getAttribute('fill') || '') : '';
                    const cls = (b.querySelector('svg').getAttribute('class') || '');
                    return (fill && fill !== 'none') ? 'YES(' + fill.slice(0,12) + ')' : 'no(cls=' + cls.slice(0,20) + ')'; })()''')
                box = await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => /aux ench/i.test(x.textContent));
                    if (!b) return null; const r = b.getBoundingClientRect(); return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2}); })()''')
                moy = ''
                note = ''
                if not box:
                    note = 'no auction button'
                else:
                    b = json.loads(box); await mouse(b['x'], b['y'])
                    await asyncio.sleep(1.5)
                    for _ in range(12):
                        raw = await js('''(() => { const lbl = Array.from(document.querySelectorAll('span')).find(el => el.children.length === 0 && /^moyenne$/i.test(el.textContent.trim()));
                            if (!lbl) return null; const v = (lbl.parentElement.lastElementChild.textContent || '').trim().replace(/[^0-9]/g, ''); return v || null; })()''')
                        if raw: moy = int(raw); break
                        await asyncio.sleep(1)
                    if not moy: note = 'no average'
                    await click_btn(r'/annuler/i')
                    await asyncio.sleep(0.8)
                line = f'{c["rarete"]},{c["nom"]},{moy},{fav},{note}'
                f.write(line + '\n'); f.flush()
                n += 1
                print(line, flush=True)
                await close_modal()
        f.close()
        print(f'DONE: {n} cards -> {OUT}')

asyncio.run(main())
