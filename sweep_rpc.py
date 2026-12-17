#!/usr/bin/env python3
"""Bulk discard of ALL common cards (rarities R / PC / C) in WikiMasters.

Uses the collection's BULK selection flow (filter by rarity -> select page ->
discard), which is far more reliable than the per-card discard modal.
Run it repeatedly until it reports 'selected: 0'.
UI matchers are French — they match the game's French interface.
"""
import json, urllib.request, asyncio, websockets, re

from config import CDP_URL, BASE_URL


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
        async def click_exact(label, contains=False):
            # locate by text, read geometry, then TRUSTED mouse click
            pat = re.escape(label) if not contains else label
            box = await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => CONTAINS ? new RegExp(PAT).test(x.textContent) : x.textContent.trim() === PAT);
                if (!b) return null; const r = b.getBoundingClientRect(); return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2,d:b.disabled,t:b.textContent.trim()}); })()'''
                .replace('CONTAINS', 'true' if contains else 'false').replace('PAT', json.dumps(label)))
            if not box: return None
            b = json.loads(box)
            if b['d']: return 'disabled'
            await mouse(b['x'], b['y']); await asyncio.sleep(1.8)
            return b['t']

        await js(f'location.href = "{BASE_URL}/collection"')
        for _ in range(10):
            await asyncio.sleep(2)
            if 'Rareté' in (await js('document.body.innerText') or ''): break
        total = 0
        for rarity in ['R', 'PC', 'C']:
            # filter by rarity
            if await click_exact('Réinitialiser rareté') is None:
                pass
            await asyncio.sleep(1)
            r = await click_exact(rarity)
            print(f'--- Filter {rarity}: click={r}', flush=True)
            for _ in range(10):
                await asyncio.sleep(2)
                if 'Page 1 /' in (await js('document.body.innerText') or ''): break
            # loop over the pages of this filtered view
            page_guard = 0
            while page_guard < 12:
                page_guard += 1
                pages = await js('((document.body.innerText.match(/Page (\\d) \\/ (\\d)/)||[]).slice(1).join("/"))')
                print(f'  page: {pages}', flush=True)
                if pages is None: break
                # enter selection mode if needed
                sel = await js('''(() => { const b = Array.from(document.querySelectorAll('button')).find(x => /D.s.lectionner la page/i.test(x.textContent)); return b ? 'already' : 'no'; })()''')
                if sel != 'already':
                    await click_exact('Sélectionner', contains=True)
                r = await click_exact('Tout sélectionner (page)')
                print('  select all:', r, flush=True)
                if r != 'Tout sélectionner (page)':
                    break  # nothing left to select
                await asyncio.sleep(1.5)
                # how many are selected?
                n = await js('((document.body.innerText.match(/D.fausser \\(\\+(\\d+)\\)/)||[])[1])')
                print(f'  selected: {n}', flush=True)
                if not n or n == '0':
                    break
                await click_exact('Défausser', contains=True)  # opens the confirm dialog
                await asyncio.sleep(2)
                # confirmation: red 'Défausser...' dialog button (sibling of 'Annuler'),
                # wait for its countdown to finish
                confirmed = False
                for _ in range(20):
                    box = await js('''(() => { const cancel = Array.from(document.querySelectorAll('button')).find(x => x.textContent.trim() === 'Annuler');
                        if (!cancel) return null;
                        const bs = Array.from(document.querySelectorAll('button')).filter(b => /^Défausser/.test(b.textContent.trim()) && b !== cancel && !b.textContent.includes('(+'));
                        const b = bs.find(x => x.compareDocumentPosition(cancel) & Node.DOCUMENT_POSITION_FOLLOWING) || bs[bs.length-1];
                        if (!b) return null; const r = b.getBoundingClientRect(); return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2,d:b.disabled,t:b.textContent.trim()}); })()''')
                    if box and not json.loads(box)['d']:
                        b = json.loads(box); await mouse(b['x'], b['y'])
                        confirmed = True
                        break
                    await asyncio.sleep(1)
                if not confirmed:
                    print('  confirmation not found -> cancel', flush=True)
                    await click_exact('Annuler')
                    break
                await asyncio.sleep(3)
                txt = await js('document.body.innerText') or ''
                m = re.search(r'(\d+) cartes défaussées \(\+(\d+) wikibidous\)', txt)
                if m:
                    total += int(m.group(1))
                    print(f'  DISCARDED: {m.group(0)} (total {total})', flush=True)
                else:
                    print('  no discard message -> stop this filter', flush=True)
                    break
        print(f'=== TOTAL DISCARDED: {total} ===')

asyncio.run(main())
