"""Per-item "how to get it" details for the guide: crafting reagents, quest goals and
the Reals prices at Pix Xizzix.

The game files already say *that* an item is crafted or comes from a quest; what a
player needs is the reagent list and what the quest actually asks for. Both come from
Wowhead's Forever tooltips (spell and quest), fetched here once and committed as
tools/data/item_extras.json. The daily data build only reads that file.

    python tools/make_item_extras.py
"""
import json
import os
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'tools', 'data', 'item_extras.json')

# Pix Xizzix, Booty Bay, sells these for Tarnished Undermine Reals (ConquestCapped,
# 2026-11-27). Only gear that shows up in BiS lists is listed; the vendor costs are
# not in the game files.
PIX = {
    272437: 125, 272438: 125, 272439: 125, 272440: 125,
    272406: 75, 272407: 75, 272408: 75, 272409: 75,
    272411: 75, 272413: 75, 272414: 75, 272415: 75,
    272393: 100, 272394: 100, 272395: 100, 272396: 100, 272397: 100, 272398: 100,
    272399: 100, 272401: 100, 272402: 100, 272403: 100, 272404: 100, 272405: 100,
    272410: 100,
    272427: 50, 272428: 50, 272429: 50, 272430: 50, 272431: 50, 272432: 50, 272433: 50,
    272434: 50, 272435: 50, 272436: 50, 228175: 15, 228176: 15,
}
PIX_WHERE = {
    'en': 'Booty Bay, Stranglethorn Vale, 28.4, 75.8',
    'ru': 'Бухта Торговцев, Тернистая долина, 28.4, 75.8',
}
REAL = {'en': 'Tarnished Undermine Real', 'ru': 'Tarnished Undermine Real'}


def tooltip(kind, i, loc='en'):
    url = (f'https://nether.wowhead.com/forever/tooltip/{kind}/{i}?dataEnv=16'
           + (f'&locale={loc}' if loc != 'en' else ''))
    req = urllib.request.Request(url, headers={'User-Agent': 'prebis-bis-guide'})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def plain(html):
    return ' '.join(re.sub(r'<[^>]+>', ' ', html or '').replace('&nbsp;', ' ').split())


def reagents(j, marks):
    t = plain(j.get('tooltip'))
    start = -1
    for m in marks:
        start = t.find(m)
        if start >= 0:
            start += len(m)
            break
    if start < 0:
        return ''
    name = j.get('name') or ''
    end = t.find(name, start)
    chunk = t[start:end if end > 0 else start + 300].strip(' :,')
    return chunk[:300]


def quest_goal(j):
    t = plain(j.get('tooltip'))
    t = t.split('Requirements:')[0].strip()
    t = re.sub(r'^.*?(?:Level \d+\s*)', '', t, count=1)
    return t[:260].strip()


def www(url):
    time.sleep(0.5)
    req = urllib.request.Request(url, headers={
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36'})
    return urllib.request.urlopen(req, timeout=25).read().decode('utf-8', 'replace')


def quest_giver(qid):
    """Giver, its coordinates and the required level from the Forever quest page."""
    h = ''
    for attempt in range(3):
        try:
            h = www(f'https://wow-forever.gg/db/quests/{qid}/')
            break
        except Exception:
            h = ''
            time.sleep(1.5 * (attempt + 1))
    if not h:
        return {}
    flat = ' '.join(re.sub(r'<[^>]+>', ' ', h).split())
    m = re.search(r'Starts at\s*<a href="/db/npcs/(\d+)-[^"]*"[^>]*>([^<]+)</a>', h)
    giver_en, npc_id = (m.group(2).strip(), m.group(1)) if m else ('', '')
    if not giver_en:
        m2 = re.search(r'Starts at(.{2,60}?)\s*,', flat)
        giver_en = m2.group(1).strip() if m2 else ''
    coords = ''
    if giver_en:
        mc = re.search(rf'Start\s+{re.escape(giver_en)}\s+(\d+\.\d+),\s*(\d+\.\d+)', flat)
        if mc:
            coords = f'{mc.group(1)}, {mc.group(2)}'
    lvl = re.search(r'Requires level (\d+)', flat)
    giver_ru = ''
    if npc_id:
        try:
            giver_ru = tooltip('npc', npc_id, 'ru').get('name') or ''
        except Exception:
            giver_ru = ''
    return {'giver_en': giver_en, 'giver_ru': giver_ru if giver_ru and not giver_ru.startswith('[') else '',
            'giver_coords': coords, 'quest_level': int(lvl.group(1)) if lvl else 0}


def main():
    data_js = os.path.join(ROOT, 'data.js')
    s = open(data_js, encoding='utf-8').read()
    G = json.loads(s[s.index('{'):].rstrip().rstrip(';'))
    db = json.load(open(os.path.join(ROOT, 'forever', 'assets', 'database', 'db.json'), encoding='utf-8'))
    items = {it['id']: it for it in db['items']}

    jobs = {}
    for key in G['items']:
        iid = int(key)
        it = items.get(iid) or {}
        craft = quest = None
        for src in it.get('sources') or []:
            k, v = next(iter(src.items()))
            if k == 'crafted' and v.get('spellId') and craft is None:
                craft = v['spellId']
            if k == 'quest' and v.get('id') and v.get('faction') != 1 and quest is None:
                quest = v['id']
        if craft:
            jobs[iid] = ('craft', craft)
        elif quest:
            jobs[iid] = ('quest', quest)

    def work(pair):
        iid, (kind, qid) = pair
        api = 'spell' if kind == 'craft' else 'quest'
        try:
            en = tooltip(api, qid)
            ru = tooltip(api, qid, 'ru')
        except Exception as e:
            print(iid, kind, qid, 'ERR', e)
            return iid, None
        if kind == 'craft':
            return iid, {'mats_en': reagents(en, ('Reagents:',)),
                         'mats_ru': reagents(ru, ('Ингредиенты:', 'Reagents:'))}
        extra = {'goal_en': quest_goal(en), 'goal_ru': quest_goal(ru)}
        extra.update(quest_giver(qid))
        return iid, extra

    out = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        for iid, extra in ex.map(work, jobs.items()):
            if extra and (extra.get('mats_en') or extra.get('goal_en')):
                out[str(iid)] = extra
    # Givers are the flakiest part: the site rate-limits parallel hits, so fill the
    # missing ones one by one, slowly, after the parallel pass.
    for iid, (kind, qid) in jobs.items():
        if kind != 'quest' or str(iid) not in out or out[str(iid)].get('giver_en'):
            continue
        g = quest_giver(qid)
        if g:
            out[str(iid)].update(g)
    for iid, price in PIX.items():
        if str(iid) in G['items']:
            extra = out.setdefault(str(iid), {})
            extra['price'] = price
            extra['where_en'] = PIX_WHERE['en']
            extra['where_ru'] = PIX_WHERE['ru']
            extra['currency_en'] = REAL['en']
            extra['currency_ru'] = REAL['ru']

    payload = {
        '_source': {
            'en': 'Wowhead Forever tooltips (spell reagents, quest goals); Pix Xizzix prices from the ConquestCapped Tarnished Undermine Real guide, 2026-11-27',
            'ru': 'Подсказки Wowhead Forever (реагенты крафта, цели квестов); цены Пикс Ксиззикс — гайд ConquestCapped по Tarnished Undermine Real от 27.11.2026',
        },
        'items': out,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
        f.write('\n')
    print('wrote', OUT, 'items', len(out), 'craft', sum(1 for v in out.values() if v.get('mats_en')),
          'quest', sum(1 for v in out.values() if v.get('goal_en')),
          'priced', sum(1 for v in out.values() if v.get('price')))
    return 0


if __name__ == '__main__':
    sys.exit(main())
