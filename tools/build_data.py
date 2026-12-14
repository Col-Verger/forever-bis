#!/usr/bin/env python3
"""Builds data.js from the sim runs (tools/run_sims.py) and the sim's item database.

    python tools/build_data.py --forever ../forever --runs runs --configs configs --out data.js [--commit abc123]

Honest data policy: a spec with no run files gets status 'pending' (or 'no-preset' when its
config is disabled) and the site shows its empty state. Nothing is estimated or invented;
the footer pins the sim commit and the date of the runs.
"""
import argparse, datetime, hashlib, json, os, re, subprocess, urllib.request
from concurrent.futures import ThreadPoolExecutor

STAT = ['Strength', 'Agility', 'Stamina', 'Intellect', 'Healing Power', 'Spell Damage', 'Arcane Damage',
        'Fire Damage', 'Frost Damage', 'Holy Damage', 'Nature Damage', 'Shadow Damage', 'Spell Piercing',
        'Spirit', 'Attack Power', 'Ranged Attack Power', 'Feral Attack Power', '', 'Hit Rating', 'Crit Rating',
        'Haste Rating', 'Armor Penetration', 'Expertise Rating', 'Defense Rating', 'Block Rating', 'Block Value',
        'Dodge Rating', 'Parry Rating', 'Armor', 'Bonus Armor', 'Health', 'Mana', 'Mana per 5 sec.',
        'Arcane Resistance', 'Fire Resistance', 'Frost Resistance', 'Nature Resistance', 'Shadow Resistance',
        'Physical Damage']
TYPE = {1: 'Head', 2: 'Neck', 3: 'Shoulder', 4: 'Back', 5: 'Chest', 6: 'Wrist', 7: 'Hands', 8: 'Waist', 9: 'Legs',
        10: 'Feet', 11: 'Finger', 12: 'Trinket', 13: 'Weapon', 14: 'Ranged'}
ARMOR = {1: 'Cloth', 2: 'Leather', 3: 'Mail', 4: 'Plate'}
WEAPON = {1: 'Axe', 2: 'Dagger', 3: 'Fist Weapon', 4: 'Mace', 5: 'Off Hand', 6: 'Polearm', 7: 'Shield', 8: 'Staff', 9: 'Sword'}
HAND = {1: 'Main Hand', 2: 'One-Hand', 3: 'Off Hand', 4: 'Two-Hand'}
RANGED = {1: 'Bow', 2: 'Crossbow', 3: 'Gun', 4: 'Thrown', 5: 'Wand', 6: 'Idol', 7: 'Libram', 8: 'Totem', 9: 'Sigil'}
SLOT_TYPE = {'head': 1, 'neck': 2, 'shoulder': 3, 'back': 4, 'chest': 5, 'wrist': 6, 'hands': 7, 'waist': 8, 'legs': 9,
             'feet': 10, 'finger1': 11, 'finger2': 11, 'trinket1': 12, 'trinket2': 12, 'main_hand': 13, 'off_hand': 13, 'ranged': 14}
SLOT_ORDER = ['head', 'neck', 'shoulder', 'back', 'chest', 'wrist', 'hands', 'waist', 'legs', 'feet',
              'finger1', 'finger2', 'trinket1', 'trinket2', 'main_hand', 'off_hand', 'ranged']
PROF = {1: 'Alchemy', 2: 'Blacksmithing', 3: 'Enchanting', 4: 'Engineering', 8: 'Leatherworking', 11: 'Tailoring'}
REP = {4: 'Neutral', 5: 'Friendly', 6: 'Honored', 7: 'Revered', 8: 'Exalted'}
PROF_RU = {1: 'Алхимия', 2: 'Кузнечное дело', 3: 'Наложение чар', 4: 'Инженерное дело',
           8: 'Кожевничество', 11: 'Портняжное дело'}
REP_RU = {4: 'нейтрально', 5: 'дружелюбно', 6: 'уважение', 7: 'почтение', 8: 'превознесение'}
# Reputation factions in the Phase 1 pool (Wowhead serves no tooltip for factions).
FACTION_RU = {
    509: 'Лига Аратора', 510: 'Осквернители', 576: 'Древобрюхи',
    2798: 'Налётчики Тёмного Копья', 2799: 'Тераморский экспедиционный корпус', 2819: 'Наблюдатели',
}

# What the site shows under a set: the sim's ComputeStats values (gear + enchants +
# talents + buffs + consumables), labelled in both languages. Percent entries are
# already percentage points.
STAT_LABELS = {
    'SpellDamage': ('Сила заклинаний', 'Spell power', 'flat'),
    'HealingPower': ('Сила исцеления', 'Healing power', 'flat'),
    'AttackPower': ('Сила атаки', 'Attack power', 'flat'),
    'RangedAttackPower': ('Сила атаки (дальний бой)', 'Ranged attack power', 'flat'),
    'FireDamage': ('Урон огня', 'Fire damage', 'flat'),
    'FrostDamage': ('Урон льда', 'Frost damage', 'flat'),
    'ShadowDamage': ('Урон тьмы', 'Shadow damage', 'flat'),
    'NatureDamage': ('Урон природы', 'Nature damage', 'flat'),
    'ArcaneDamage': ('Урон тайной магии', 'Arcane damage', 'flat'),
    'HolyDamage': ('Урон света', 'Holy damage', 'flat'),
    'SpellHitPercent': ('Меткость заклинаний', 'Spell hit', 'pct'),
    'SpellCritPercent': ('Крит заклинаний', 'Spell crit', 'pct'),
    'MeleeHitPercent': ('Меткость', 'Hit', 'pct'),
    'MeleeCritPercent': ('Крит', 'Crit', 'pct'),
    'RangedHitPercent': ('Меткость (дальний бой)', 'Ranged hit', 'pct'),
    'RangedCritPercent': ('Крит (дальний бой)', 'Ranged crit', 'pct'),
    'DodgePercent': ('Уклонение', 'Dodge', 'pct'),
    'ParryPercent': ('Парирование', 'Parry', 'pct'),
    'BlockPercent': ('Блок', 'Block', 'pct'),
    'ExpertisePercent': ('Мастерство', 'Expertise', 'pct'),
    'Stamina': ('Выносливость', 'Stamina', 'flat'),
    'Intellect': ('Интеллект', 'Intellect', 'flat'),
    'Strength': ('Сила', 'Strength', 'flat'),
    'Agility': ('Ловкость', 'Agility', 'flat'),
    'Spirit': ('Дух', 'Spirit', 'flat'),
    'MP5': ('Мана в 5 сек', 'MP5', 'flat'),
    'Health': ('Здоровье', 'Health', 'flat'),
    'Mana': ('Мана', 'Mana', 'flat'),
    'Armor': ('Броня', 'Armor', 'flat'),
    'DefenseRating': ('Рейтинг защиты', 'Defense rating', 'flat'),
}

SCHOOL_STATS = ['FireDamage', 'FrostDamage', 'ShadowDamage', 'NatureDamage', 'ArcaneDamage', 'HolyDamage']
SCHOOL_BY_PREFIX = {
    'mage-fire': 'FireDamage', 'mage-ffb': 'FrostDamage', 'mage-frost': 'FrostDamage',
    'mage-arcane': 'ArcaneDamage', 'mage-arcanefire': 'ArcaneDamage',
    'warlock-smruin': 'ShadowDamage', 'warlock-affwrack': 'ShadowDamage',
    'warlock-demo-shadow': 'ShadowDamage', 'warlock-demo-fire': 'FireDamage', 'warlock-destro': 'FireDamage',
    'priest-shadow': 'ShadowDamage', 'priest-smite': 'HolyDamage',
    'shaman-elemental': 'NatureDamage', 'shaman-enhancement': 'NatureDamage',
    'druid-balance': 'NatureDamage', 'paladin-retribution': 'HolyDamage',
    'paladin-retribution-holyshock': 'HolyDamage',
}
STAT_ORDER = {
    'caster': ['SpellDamage'] + SCHOOL_STATS + ['SpellHitPercent', 'SpellCritPercent', 'Intellect', 'Spirit',
                                                'MP5', 'Stamina', 'Health', 'Armor'],
    'hunter': ['RangedAttackPower', 'RangedHitPercent', 'RangedCritPercent', 'Agility', 'Stamina', 'Health', 'Armor'],
    'melee': ['AttackPower'] + SCHOOL_STATS + ['MeleeHitPercent', 'MeleeCritPercent', 'Strength', 'Agility',
                                               'Stamina', 'Health', 'Armor'],
    'tank': ['Armor', 'Stamina', 'Health', 'DodgePercent', 'ParryPercent', 'BlockPercent', 'DefenseRating',
             'MeleeHitPercent', 'ExpertisePercent', 'AttackPower'],
}

# Item stat indices → short key and rating divisor (10 hit rating = 1% hit,
# 14 crit = 1%, 12 dodge = 1%, 15 parry = 1%, 5 block = 1%).
ITEM_MOD_KEYS = {
    0: ('str', 1), 1: ('agi', 1), 2: ('sta', 1), 3: ('int', 1),
    4: ('heal', 1), 5: ('sp', 1),
    6: ('arcane', 1), 7: ('fire', 1), 8: ('frost', 1), 9: ('holy', 1), 10: ('nature', 1), 11: ('shadow', 1),
    13: ('spirit', 1),
    14: ('ap', 1), 15: ('rap', 1),
    17: ('hit', 10), 18: ('crit', 14), 19: ('haste', 10), 21: ('exp', 10),
    22: ('def', 1), 23: ('block', 5), 24: ('bv', 1), 25: ('dodge', 12), 26: ('parry', 15),
    27: ('armor', 1), 28: ('armor', 1), 29: ('hp', 1), 30: ('mana', 1), 31: ('mp5', 1),
}
MOD_PCT = {'hit', 'crit', 'haste', 'exp', 'block', 'dodge', 'parry'}


def item_mods(st):
    """Gear stats in display units: percentages for ratings, raw points otherwise.

    Index 27 is base armor and 28 the extra "bonus armor" some items and armor
    kits carry; both count towards armor, so they are summed.
    """
    acc = {}
    for idx, (key, div) in ITEM_MOD_KEYS.items():
        v = st.get(idx)
        if not v:
            continue
        acc[key] = acc.get(key, 0) + v / div
    return [[k, round(v, 2) if k in MOD_PCT else int(round(v))] for k, v in acc.items()]


def enchant_mods(db):
    """Per enchant effect: its stats by the item type it can be applied to.

    A gear slot is always enchanted with one effect id, and the same effect can
    hold different numbers for different item types (a cloak enchant vs a weapon
    enchant), so the map keeps a list per type. The try-on delta needs these to
    describe what an enchant change does.
    """
    out = {}
    for e in db['enchants']:
        md = item_mods({i: v for i, v in enumerate(e.get('stats') or []) if v})
        if not md:
            continue
        types = ([e['type']] if e.get('type') else []) + list(e.get('extraTypes') or [])
        for t in types:
            if t:
                out.setdefault(str(e['effectId']), {})[str(t)] = md
    return out


def stat_category(prefix):
    if prefix.endswith('-protection') or prefix == 'druid-feralbear':
        return 'tank'
    if prefix.startswith('hunter-'):
        return 'hunter'
    cls = prefix.split('-', 1)[0]
    if cls in ('mage', 'warlock', 'priest') or prefix in ('shaman-elemental', 'druid-balance'):
        return 'caster'
    return 'melee'


def stat_rows(prefix, data):
    """Pick the stats worth showing for this spec, in a stable order."""
    flat, pct = data.get('stats') or {}, data.get('pseudo') or {}
    order = list(STAT_ORDER.get(stat_category(prefix), STAT_ORDER['melee']))
    school = SCHOOL_BY_PREFIX.get(prefix)
    order = ([order[0], school] + [k for k in order[1:] if k not in SCHOOL_STATS]) if school \
        else [k for k in order if k not in SCHOOL_STATS]
    rows = []
    for key in order:
        if key not in STAT_LABELS:
            continue
        ru, en, kind = STAT_LABELS[key]
        v = pct.get(key) if kind == 'pct' else flat.get(key)
        if v is None or abs(v) < 0.05:
            continue
        if kind == 'pct':
            rows.append({'ru': ru, 'en': en, 'v': round(v, 1), 'pct': True})
        else:
            rows.append({'ru': ru, 'en': en, 'v': int(round(v)) if abs(v) >= 10 else round(v, 1), 'pct': False})
        if len(rows) == 8:
            break
    return rows

DUNGEONS = {1584, 1583, 2017, 2057, 2557, 2100, 1477, 1176, 1337, 722, 491, 796, 209, 719, 721, 1581, 717, 2437, 718,
            16620, 16554, 16842, 17191, 16550, 16919, 16651}
WING_RU, WING_EN = {}, {}
BG_VENDORS = {'Samuel Hawke', 'Rutherford Twing', 'Kelm Hargunth', 'Illiyana Moonblaze', 'Grunnda Wolfheart',
              'Jekyll Flandring', 'Gaelden Hammersmith', 'Thanthaldis Snowgleam'}
BG_REP = {509, 510}
BG_QUESTS = ('Korrak', 'Hero of the Frostwolf', 'Hero of the Stormpike')


def pct(v, per):
    return f'{v / per:g}%'

def loadout_talents(meta, bc, forever):
    """Talents for a loadout: the meta's own, else the .siml template's line, else the
    build JSON's player. Older runs wrote empty talents for .siml/buildJson builds."""
    tal = meta.get('talents', '')
    if not tal:
        tm = re.search(r'talents "([^"]+)"', bc.get('template') or '')
        if tm:
            return tm.group(1)
    if not tal and bc.get('buildJson'):
        try:
            bj = json.load(open(os.path.join(forever, bc['repoFolder'], bc['buildJson']), encoding='utf-8'))
            return bj['player'].get('talentsString', '')
        except Exception:
            return ''
    return tal


def side_of(it):
    if it.get('factionRestriction'):
        return it['factionRestriction']
    fs = {v.get('faction') or v.get('factionId') or 0 for src in it.get('sources') or []
          for v in src.values() if v}
    return fs.pop() if len(fs) == 1 else 0


def sources(it, zones, npcs, factions, tr):
    """Where the item comes from, in both languages.

    Names (zone, NPC, quest, faction) come from the game files in English and from
    Wowhead's Russian tooltips (cached in tools/ru_geo.json); anything Wowhead does
    not translate stays as the English name so nothing turns into a placeholder.
    """
    en, ru, kinds = [], [], set()

    def add(a, b):
        en.append(a)
        ru.append(b)

    for s in it.get('sources') or []:
        k, v = next(iter(s.items()))
        if k == 'drop':
            n = npcs.get(v.get('npcId'), {})
            zid = v.get('zoneId') or n.get('zoneId')
            who = n.get('name') or v.get('otherName') or ''
            if any(c in who for c in '"[]()%'):
                who = ''
            if v.get('otherName') == 'World Drop':
                add('World drop', 'Мировой дроп')
                kinds.add('world')
            else:
                z_en = zones.get(zid) or ''
                z_ru = tr.zone(zid, z_en) if zid in zones else ''
                wr = WING_RU.get(str(v.get('npcId')), '')
                we = WING_EN.get(str(v.get('npcId')), '')
                place_en = ', '.join(x for x in (z_en, we) if x)
                place_ru = ', '.join(x for x in (z_ru, wr) if x)
                if who.strip():
                    who_ru = tr.npc(v.get('npcId'), who.strip()) if v.get('npcId') else ('Треш' if who.strip() == 'Trash' else who.strip())
                    add(f'Drop: {who.strip()}' + (f' ({place_en})' if place_en else ''),
                        f'Дроп: {who_ru}' + (f' ({place_ru})' if place_ru else ''))
                else:
                    add('Drop' + (f' ({place_en})' if place_en else ''),
                        'Дроп' + (f' ({place_ru})' if place_ru else ''))
                kinds.add('dungeon' if zid in DUNGEONS else 'world')
        elif k == 'quest':
            if v.get('faction') == 1:
                continue
            name = v.get('name') or ''
            zid = v.get('zoneId')
            where = f' ({zones[zid]})' if zid in zones else ''
            where_ru = f' ({tr.zone(zid, zones[zid])})' if zid in zones else ''
            add(f'Quest: {name}{where}', f'Квест: {tr.quest(v.get("id"), name)}{where_ru}')
            kinds.add('bg' if any(q in name for q in BG_QUESTS) else 'quest')
        elif k == 'soldBy':
            if v.get('faction') == 1:
                continue
            where = f' ({zones[v["zoneId"]]})' if v.get('zoneId') in zones else ''
            where_ru = f' ({tr.zone(v.get("zoneId"), zones.get(v.get("zoneId"), ""))})' if v.get('zoneId') in zones else ''
            add(f'Vendor: {v.get("npcName")}{where}', f'Продаёт: {tr.npc(v.get("npcId"), v.get("npcName") or "")}{where_ru}')
            kinds.add('bg' if v.get('npcName') in BG_VENDORS else 'vendor')
        elif k == 'rep':
            fid = v.get('repFactionId')
            fname = factions.get(fid) or f'#{fid}'
            add(f'Reputation: {fname} {REP.get(v.get("repLevel"), "")}'.strip(),
                f'Репутация: {FACTION_RU.get(fid, fname)} — {REP_RU.get(v.get("repLevel"), "")}'.strip())
            kinds.add('bg' if fid in BG_REP else 'rep')
        elif k == 'crafted':
            prof = PROF.get(v.get('profession'), 'Profession')
            add(f'Crafted: {prof}', f'Крафт: {PROF_RU.get(v.get("profession"), prof)}')
            kinds.add('craft')
        elif k == 'pvp':
            kinds.add('bg')
    en, ru = list(dict.fromkeys(en)), list(dict.fromkeys(ru))
    if not en:
        if it.get('randomSuffixOptions'):
            en, ru, kinds = ['World drop (random suffix, Auction House)'], ['Мировой дроп (случайный суффикс, аукцион)'], {'world'}
        elif it.get('id', 0) < 200000:
            en, ru, kinds = ['World drop (Auction House)'], ['Мировой дроп (аукцион)'], {'world'}
        else:
            en, ru, kinds = (['New Forever item: no source in the game files yet'],
                             ['Новый предмет Forever: источника в файлах игры пока нет'], {'unknown'})
    return en[:4], ru[:4], sorted(kinds)


def green_lines(so):
    st = {int(k): v for k, v in (so.get('stats') or {}).items()}
    green = []
    if st.get(4) or st.get(5):
        green.append(f'Equip: Increases damage and healing done by magical spells and effects by up to {st.get(5, st.get(4, 0))}.')
    for k, name in ((6, 'Arcane'), (7, 'Fire'), (8, 'Frost'), (9, 'Holy'), (10, 'Nature'), (11, 'Shadow')):
        if st.get(k):
            green.append(f'Equip: Increases damage done by {name} spells and effects by up to {st[k]}.')
    if st.get(17):
        green.append(f'Equip: Improves your chance to hit with spells by {pct(st[17], 10)}.')
    if st.get(18):
        green.append(f'Equip: Improves your chance to get a critical strike with spells by {pct(st[18], 14)}.')
    if st.get(19):
        green.append(f'Equip: Decreases the casting time of your spells by {pct(st[19], 10)}.')
    if st.get(14):
        green.append(f'Equip: +{st[14]} Attack Power.')
    if st.get(12):
        green.append(f'Equip: Increases your Spell Piercing by {st[12]}.')
    return green


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--forever', required=True)
    ap.add_argument('--runs', required=True)
    ap.add_argument('--configs', default='configs')
    ap.add_argument('--out', default='data.js')
    ap.add_argument('--commit', default='')
    ap.add_argument('--repo', default='', help='owner/name of this site repo: fills the site\'s Action button link')
    ap.add_argument('--linkhash', default='linkhash.exe',
                    help='linkhash binary: turns runs/<id>.settings.json into a WoWSims share link')
    a = ap.parse_args()

    from spec_routes import SPEC_ROUTES
    link_cache = {}

    def sim_link(lid, bid):
        """A WoWSims share link that opens this exact set (gear, talents, buffs, rotation).

        Built from runs/<lid>.settings.json by tools/linkhash; None when the export
        or the tool is missing, so the site simply shows no button.
        """
        if lid in link_cache:
            return link_cache[lid]
        url = None
        route = SPEC_ROUTES.get(bid)
        settings = os.path.join(a.runs, lid + '.settings.json')
        if not os.path.exists(settings):
            settings = os.path.join(a.runs, bid + '.settings.json')  # older single-budget export
        if route and os.path.exists(settings) and a.linkhash and os.path.exists(a.linkhash):
            try:
                proc = subprocess.run([a.linkhash, '-in', settings, '-route', route, '-url'],
                                      capture_output=True, text=True, timeout=60)
                if proc.returncode == 0 and proc.stdout.strip():
                    url = proc.stdout.strip()
                else:
                    print(f'simLink: {lid}: {proc.stderr.strip()[:200]}')
            except Exception as e:  # a broken tool must not stop the data build
                print(f'simLink: {lid}: {e}')
        link_cache[lid] = url
        return url

    db = json.load(open(os.path.join(a.forever, 'assets/database/db.json'), encoding='utf-8'))
    wings_path = os.path.join(os.path.dirname(__file__), 'data', 'dungeon_wings.json')
    if os.path.exists(wings_path):
        wings = (json.load(open(wings_path, encoding='utf-8')).get('npcs') or {})
        WING_RU.update({k: v.get('ru', '') for k, v in wings.items()})
        WING_EN.update({k: v.get('en', '') for k, v in wings.items()})
    items = {it['id']: it for it in db['items']}
    zones = {z['id']: z['name'] for z in db['zones']}
    npcs = {n['id']: n for n in db.get('npcs', [])}
    suffixes = {s['id']: s for s in db['randomSuffixes']}
    factions = {f['id']: f.get('name') for f in db.get('factions', [])}
    ench_by_eff = {}
    for e in db['enchants']:
        ench_by_eff.setdefault(e['effectId'], []).append(e)

    icon_cache_path = os.path.join(os.path.dirname(__file__), 'icons.json')
    icon_cache = json.load(open(icon_cache_path, encoding='utf-8')) if os.path.exists(icon_cache_path) else {}

    # Russian item names, fetched once from Wowhead's tooltip API and cached.
    # Custom Forever items stay English (Wowhead returns them untranslated).
    ru_cache_path = os.path.join(os.path.dirname(__file__), 'ru_names.json')
    ru_cache = json.load(open(ru_cache_path, encoding='utf-8')) if os.path.exists(ru_cache_path) else {}

    def ru_fetch(iid, en_name):
        try:
            url = f'https://nether.wowhead.com/tooltip/item/{iid}?locale=ru&dataEnv=16'
            req = urllib.request.Request(url, headers={'User-Agent': 'prebis-bis-build'})
            with urllib.request.urlopen(req, timeout=8) as r:
                name = json.load(r).get('name', '')
            return name if name and not name.startswith('[') and name != en_name else ''
        except Exception:
            return ''

    def ru_name(iid, en_name):
        return ru_cache.get(str(iid), '')

    # Russian zone / NPC / quest names for the "where to get it" lines, cached the
    # same way as item names. A name Wowhead does not translate stays English.
    geo_path = os.path.join(os.path.dirname(__file__), 'ru_geo.json')
    geo = json.load(open(geo_path, encoding='utf-8')) if os.path.exists(geo_path) else {}

    def geo_name(kind, i, en):
        if not i:
            return en or ''
        bucket = geo.setdefault(kind, {})
        key = str(i)
        if key not in bucket:
            try:
                url = f'https://nether.wowhead.com/tooltip/{kind}/{i}?locale=ru&dataEnv=16'
                req = urllib.request.Request(url, headers={'User-Agent': 'prebis-bis-build'})
                with urllib.request.urlopen(req, timeout=8) as r:
                    name = json.load(r).get('name', '')
                bucket[key] = name if name and not name.startswith('[') and name != en else ''
            except Exception:
                bucket[key] = ''
        return bucket[key] or en or ''

    class Tr:
        zone = staticmethod(lambda i, en: geo_name('zone', i, en))
        npc = staticmethod(lambda i, en: geo_name('npc', i, en))
        quest = staticmethod(lambda i, en: geo_name('quest', i, en))

    tr = Tr()

    def icon(it):
        if it.get('icon'):
            return it['icon']
        key = str(it['id'])
        if key not in icon_cache:
            try:
                url = f'https://nether.wowhead.com/forever/tooltip/item/{it["id"]}?lvl=60&dataEnv=16'
                req = urllib.request.Request(url, headers={'User-Agent': 'prebis-bis-build'})
                with urllib.request.urlopen(req, timeout=15) as r:
                    icon_cache[key] = json.load(r).get('icon', '')
            except Exception:
                icon_cache[key] = ''
        return icon_cache[key]

    def enchant_label(eid, slot):
        rows = ench_by_eff.get(eid) or []
        t = SLOT_TYPE.get(slot)
        pick = next((e for e in rows if e.get('type') == t), None) or next((e for e in rows if t in (e.get('extraTypes') or [])), None) or (rows[0] if rows else None)
        if not pick:
            return f'Enchant {eid}'
        name = re.sub(r'^Enchant [^-]+ - ', '', pick['name'])
        st = pick.get('stats') or []
        parts = [f'+{v} {n}' for n, v in zip(['Str', 'Agi', 'Sta', 'Int'], st[:4]) if v]
        if len(parts) == 4:
            parts = [f'+{st[1]} all stats']
        for k, lbl in ((5, 'Spell Power'), (4, 'Healing Power'), (31, 'MP5'), (17, 'Hit'), (18, 'Crit')):
            if len(st) > k and st[k]:
                parts.append(f'+{st[k]} {lbl}')
        return name + (f' ({", ".join(parts)})' if parts and not name.startswith('+') else '')

    def spec_l(slot, v):
        return [v[0], v[1] or 0, v[2] or 0, enchant_label(v[1], slot) if v[1] else '']

    def item_data(iid, used_suffixes):
        it = items[iid]
        so = (it.get('scalingOptions') or {}).get('0', {})
        st = {int(k): v for k, v in (so.get('stats') or {}).items()}
        white = [[STAT[k], st[k]] for k in (0, 1, 2, 3) if st.get(k)]
        if st.get(13):
            white.append(['Spirit', st[13]])
        if st.get(31):
            white.append(['Mana per 5 sec.', st[31]])
        green = green_lines(so)
        if it.get('itemEffects'):
            green.append('Has an equip, proc or use effect (see Wowhead).')
        t = it.get('type')
        slot, kind = TYPE.get(t, ''), ''
        if t == 13:
            slot, kind = HAND.get(it.get('handType'), 'Weapon'), WEAPON.get(it.get('weaponType'), '')
        elif t == 14:
            slot, kind = 'Ranged', RANGED.get(it.get('rangedWeaponType'), '')
        elif it.get('armorType') and t not in (2, 11, 12):
            kind = ARMOR.get(it['armorType'], '')
        weapon = None
        if so.get('unroundedDps'):
            weapon = {'min': so.get('weaponDamageMin', 0), 'max': so.get('weaponDamageMax', 0),
                      'speed': it.get('weaponSpeed', 0), 'dps': so.get('unroundedDps', 0)}
        srcs, srcs_ru, kinds = sources(it, zones, npcs, factions, tr)
        sfx = {}
        for sid in used_suffixes.get(iid, set()):
            s = suffixes[sid]
            sfx[sid] = [[STAT[i] if i < len(STAT) else f'stat {i}', round(x * so.get('randPropPoints', 0) / 10000)]
                        for i, x in enumerate(s['stats']) if x]
        return {'name': it['name'], 'name_ru': ru_name(iid, it['name']), 'q': it.get('quality', 1), 'ilvl': so.get('ilvl', 0), 'icon': icon(it),
                'slot': slot, 'kind': kind, 'armor': st.get(27, 0), 'white': white, 'green': green, 'weapon': weapon,
                'set': it.get('setName', ''), 'unique': bool(it.get('unique')),
                'side': {1: 'Alliance', 2: 'Horde'}.get(side_of(it), ''), 'sources': srcs, 'sources_ru': srcs_ru, 'kinds': kinds,
                'mods': item_mods(st), 'suffixStats': sfx}

    # ---------- configs & runs ----------
    classes_cfg = []
    used_items, used_suffixes, loadouts = set(), {}, {}
    statuses = {}
    values = {}  # (id, budget) -> headline value, for the "vs other budget" fact
    sim_stamps = []  # (when the sim finished, which sim commit) per run
    for cf in sorted(os.listdir(a.configs)):
        if not cf.endswith('.json') or cf.startswith('_'):
            continue
        cfg = json.load(open(os.path.join(a.configs, cf), encoding='utf-8'))
        cls_id = cfg.get('class') or cf[:-5]
        cls_name = cfg.get('className') or {'ru': cls_id.capitalize(), 'en': cls_id.capitalize()}
        cls_specs = []
        for bc in cfg.get('builds') or []:
            bid = bc['id']
            status = 'ok'
            if bc.get('disabled'):
                status = 'no-preset'
            else:
                found_budget = False
                for budget in ('max', 'cheap'):
                    if os.path.exists(os.path.join(a.runs, f'{bid}-{budget}.meta.json')) or \
                       (budget == 'max' and os.path.exists(os.path.join(a.runs, f'{bid}.meta.json'))):
                        found_budget = True
                if not found_budget:
                    status = 'pending'
                    st_path = os.path.join(a.runs, f'{bid}.status.json')
                    if os.path.exists(st_path):
                        try:
                            st = json.load(open(st_path, encoding='utf-8'))
                        except Exception:
                            st = {}
                        if st.get('status') == 'failed':
                            status = 'failed'
            statuses[bid] = status
            note = {'ru': bc.get('disabledReason', '') if bc.get('disabled') else '',
                    'en': bc.get('disabledReasonEn', '') if bc.get('disabled') else ''}
            if status == 'failed':
                note = {'ru': 'Этот билд не просчитался в последнем обновлении — данные появятся, как только прогон пройдёт целиком.',
                        'en': 'This loadout did not finish in the last refresh — it appears as soon as a run completes.'}
            spec = {
                'id': bc['id'].split('-', 1)[1], 'prefix': bid,
                'metric': bc.get('metric', 'dps'),
                'name': bc.get('title'), 'build': bc.get('buildName'), 'rotation': bc.get('rotation'),
                'note': note,
            }
            if status in ('no-preset', 'failed'):
                spec['status'] = status
            cls_specs.append(spec)
            if status != 'ok':
                continue
            for variant in ('max', 'cheap', 'raid'):
                lid = f'{bid}-{variant}' if variant != 'raid' else f'{bid}-raid'
                mp = os.path.join(a.runs, f'{lid}.meta.json')
                legacy = variant == 'max' and not os.path.exists(mp)
                if legacy:
                    mp = os.path.join(a.runs, f'{bid}.meta.json')
                if not os.path.exists(mp):
                    continue
                meta = json.load(open(mp, encoding='utf-8'))
                if meta.get('simmedAt'):
                    sim_stamps.append((meta['simmedAt'], meta.get('simCommit') or ''))
                gp = os.path.join(a.runs, (f'{bid}.gear.json' if legacy else f'{lid}.gear.json'))
                jgp = os.path.join(a.runs, (f'{bid}.guide.json' if legacy else f'{lid}.guide.json'))
                gear = json.load(open(gp, encoding='utf-8'))
                guide = json.load(open(jgp, encoding='utf-8'))
                full = {s: spec_l(s, v) for s, v in gear.items() if v and v[0]}
                groups = []
                for gslot in SLOT_ORDER:
                    if gslot not in guide or gslot not in gear or not gear[gslot][0]:
                        continue
                    rows = []
                    for r in (guide[gslot].get('rows') or []):
                        move = {s: spec_l(s, v) for s, v in r['move'].items() if v and v[0]}
                        if not move:
                            continue
                        rows.append({'move': move, 'd': round(r['d'], 2), 'm': round(r['m'], 2)})
                    groups.append({'id': gslot, 'best': {gslot: spec_l(gslot, gear[gslot])}, 'rows': rows})
                loadouts[lid] = {
                    'title': bc.get('title') or meta.get('title'),
                    'build': bc.get('buildName') or meta.get('buildName'),
                    'rotation': bc.get('rotation') or meta.get('rotation'),
                    'metric': meta.get('metric', 'dps'),
                    'budget': variant if variant != 'raid' else None,
                    'phase': 'raid' if variant == 'raid' else 'preraid',
                    'value': meta.get('value'), 'margin': meta.get('margin'),
                    'simmedAt': meta.get('simmedAt') or '',
                    'talents': loadout_talents(meta, bc, a.forever),
                    'simLink': meta.get('simLink') or sim_link(lid, bid),
                    'stats': stat_rows(bid, json.load(open(os.path.join(a.runs, f'{lid}.stats.json'), encoding='utf-8')))
                             if os.path.exists(os.path.join(a.runs, f'{lid}.stats.json')) else None,
                    'gear': full, 'groups': groups,
                }
                values[(bid, variant)] = meta.get('value')
                for s, sp in full.items():
                    used_items.add(sp[0])
                    if sp[2]:
                        used_suffixes.setdefault(sp[0], set()).add(sp[2])
                for gr in groups:
                    for r in gr['rows']:
                        for s, sp in r['move'].items():
                            used_items.add(sp[0])
                            if sp[2]:
                                used_suffixes.setdefault(sp[0], set()).add(sp[2])
        # Best numbers first: spec tabs and the class matrix follow the sim's own
        # ranking (max budget, then cheap). Specs without a run go last.
        def spec_rank(s):
            v = values.get((s['prefix'], 'max'))
            if v is None:
                v = values.get((s['prefix'], 'cheap'))
            return (-(v if v is not None else -1), 1 if s.get('status') in ('pending', 'failed') else 0, s['id'])
        cls_specs.sort(key=spec_rank)
        classes_cfg.append({'id': cls_id, 'name': cls_name, 'specs': cls_specs})

    # The "vs other budget" fact: honest both ways.
    for (bid, budget), val in list(values.items()):
        if budget not in ('max', 'cheap'):
            continue
        other = 'cheap' if budget == 'max' else 'max'
        oval = values.get((bid, other))
        if oval is None:
            continue
        diff = round((val - oval), 1)
        if budget == 'max':
            loadouts[f'{bid}-max']['vsOther'] = {'ru': f'«Дёшево» отстаёт на {abs(diff)}', 'en': f'Cheap is {abs(diff)} behind'}
        else:
            loadouts[f'{bid}-cheap']['vsOther'] = {'ru': f'«Максимум» даёт +{abs(diff)}', 'en': f'Max adds +{abs(diff)}'}

    has_data = bool(loadouts)
    # When the sims themselves finished (not when this file was built): a deploy
    # that only touches CSS must not pretend the numbers are new.
    simmed_at = max((s for s, _ in sim_stamps), default='') or datetime.datetime.now(
        datetime.timezone.utc).strftime('%Y-%m-%dT%H:%MZ')
    sim_commit = next((c for _, c in sorted(sim_stamps, reverse=True) if c), a.commit)
    today = simmed_at[:10]
    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%MZ')

    # Wowhead-guide BiS fallback for specs the simulator does not support yet (healers).
    # Sims always win: a spec with any sim loadout ignores these lists.
    wh_path = os.path.join(os.path.dirname(__file__), 'wowhead_bis.json')
    wh_bis = json.load(open(wh_path, encoding='utf-8')) if os.path.exists(wh_path) else {}
    SLOT_ITEM_TYPE = {'head': 1, 'neck': 2, 'shoulder': 3, 'back': 4, 'chest': 5, 'wrist': 6, 'hands': 7,
                      'waist': 8, 'legs': 9, 'feet': 10, 'finger1': 11, 'finger2': 11, 'trinket1': 12,
                      'trinket2': 12, 'main_hand': 13, 'off_hand': 13, 'ranged': 14}

    def wowhead_gear(entry):
        gear = {}
        for slot, ids in (entry.get('slots') or {}).items():
            want = SLOT_ITEM_TYPE.get(slot)
            for iid in ids:
                it = items.get(iid)
                if it and it.get('type') == want:
                    gear[slot] = [iid, 0, 0]
                    break
        return {s: spec_l(s, v) for s, v in gear.items()}

    for cls in classes_cfg:
        for sp in cls['specs']:
            if sp['prefix'] in loadouts:
                sp['source'] = 'sims'
                continue
            entry = wh_bis.get(sp['prefix'])
            if not entry:
                continue
            gear = wowhead_gear(entry)
            if not gear:
                continue
            loadouts[sp['prefix'] + '-wowhead'] = {
                'title': sp['name'], 'build': {'ru': 'BiS по гайду Wowhead', 'en': 'Wowhead guide BiS'},
                'rotation': {'ru': '', 'en': ''}, 'metric': sp.get('metric', 'hps'),
                'value': None, 'margin': None, 'talents': '', 'source': 'wowhead',
                'wowheadUrl': entry.get('url'), 'fetched': entry.get('fetched'),
                'gear': gear, 'groups': [],
            }
            sp['source'] = 'wowhead'
            for s, spec in gear.items():
                used_items.add(spec[0])
                if spec[2]:
                    used_suffixes.setdefault(spec[0], set()).add(spec[2])

    for lid, L in loadouts.items():
        L.setdefault('source', 'sims')

    # ---------- prose ----------
    howto = {
        'ru': ('<h2>Как одеваться</h2><p>Симы уже расставили всё за тебя: каждая строка карточек — реальный прогон. '
               'Принципы чтения:</p><ul>'
               '<li>Сначала кап меткости заклинаний (16% против босса 63 уровня; талант Точность считается).</li>'
               '<li>Дальше не смотри на «стат-приоритет из головы» — открой слот: полосы показывают, что реально даёт каждый предмет против лучшего.</li>'
               '<li>Всё внутри светлой полосы вокруг лучшей линии — то же значение с точки зрения сима: бери, что уже есть.</li>'
               '<li>Оружие и палочка/либрам — тоже строки карточек: их вклад измерен, а не угадан.</li></ul>'),
        'en': ('<h2>How to gear</h2><p>The sims did the ranking: every card row is a real run. The honest '
               'principles:</p><ul>'
               '<li>Reach the spell hit cap first (16% against a level 63 boss; Precision counts).</li>'
               '<li>Do not follow a stat priority from memory — open the slot: the bars show what each item is actually worth against the best.</li>'
               '<li>Anything inside the shading around the best line is the same value as the best: wear what you have.</li>'
               '<li>Weapons and wand/libram are card rows too: measured, not guessed.</li></ul>'),
    }
    method = {
        'ru': ('<h2>Откуда числа</h2><p>Каждая цифра — прогон <a href="https://www.wowsims.com/forever/" target="_blank" rel="noopener">WoWSims Forever</a>: '
               '180 секунд, один босс 63 уровня, рейд-бафы, расходники и стандартная ротация симулятора; условия одинаковы для всех вариантов. '
               'Поиск: каждый слот перебирает заранее отобранных кандидатов; замена принимается, только если выигрыш больше погрешности сима (95%). '
               'Проходы повторяются, пока сет не перестаёт меняться. Затем сет и лучшие опции каждого слота прогоняются ещё раз, '
               'и каждая строка получает Δ ± погрешность против лучшей. '
               'Оружие: сет держит один класс оружия (двуручный сет смотрит только двуручки и наоборот). '
               'Что не прогнано — показано как не прогнанное; выдуманных чисел на странице нет.</p>'),
        'en': ('<h2>Where the numbers come from</h2><p>Every number is a <a href="https://www.wowsims.com/forever/" target="_blank" rel="noopener">WoWSims Forever</a> run: '
               '180 seconds, one level 63 boss, the raid buffs, consumables and the sim\'s standard rotation; every option is measured under the same conditions. '
               'Search: each slot sweeps a hand-picked candidate pool; a swap is kept only when it beats the sim\'s margin (95%). '
               'Passes repeat until the set stops moving. The finished set and each slot\'s top options then run once more, '
               'and every row carries Δ ± margin against the best. Weapons: a set keeps one weapon class. '
               'What was not simmed is shown as not simmed — no invented numbers anywhere on this page.</p>'),
    }
    if not has_data:
        method['ru'] += '<p><b>Сейчас на странице нет чисел: прогоны ещё не сделаны.</b></p>'
        method['en'] += '<p><b>There are no numbers on this page yet: the runs have not been made.</b></p>'

    footer = {
        'ru': (f'Числа — прогон WoWSims Forever от {today}' + (f', версия симулятора {a.commit}' if a.commit else '') +
               '. Ссылки на предметы ведут на Wowhead.'),
        'en': (f'Simmed with WoWSims Forever on {today}' + (f' (sim version {a.commit})' if a.commit else '') +
               '. Item links go to Wowhead.'),
    }
    footer_norun = {
        'ru': 'Каждая цифра появится здесь только после реального прогона WoWSims Forever.',
        'en': 'Every number on this page comes from a real WoWSims Forever run.',
    }

    # Fetch the Russian names for every used item once, in parallel, then cache them.
    missing = [i for i in sorted(used_items) if str(i) not in ru_cache]
    if missing:
        print(f'fetching RU names for {len(missing)} items...')
        with ThreadPoolExecutor(max_workers=8) as ex:
            for iid, name in ex.map(lambda i: (i, ru_fetch(i, items[i]['name'])), missing):
                ru_cache[str(iid)] = name
        print(f'RU names done ({sum(1 for i in missing if ru_cache.get(str(i)))} translated)')

    # ---------- Tier 0.5 acquisition guide ----------
    # The chain, its quest text and the turn-in quest ids live in tools/data/tier05.json
    # (generated by tools/make_tier05.py from Wowhead Forever tooltips). Here we attach
    # the class's Tier 0 drops, so the site can say what to hand in and where it drops.
    tier05 = {}
    t05_sets, t05_slots, t05_tier0, t05_sets_map = set(), {}, {}, {}
    t05_path = os.path.join(os.path.dirname(__file__), 'data', 'tier05.json')
    type_slot_rev = {v: k for k, v in SLOT_TYPE.items()}
    if os.path.exists(t05_path):
        raw = json.load(open(t05_path, encoding='utf-8'))
        quests = raw.get('quests') or {}
        sets = raw.get('sets') or {}
        t05_sets = set(sets)
        type_slot = {v: k for k, v in SLOT_TYPE.items()}
        tier0 = {}
        for iid, it in items.items():
            sn = it.get('setName')
            if sn in set(sets.values()):
                slot = type_slot.get(it.get('type'))
                if slot:
                    tier0.setdefault(sn, {})[slot] = iid
        t05_tier0 = tier0
        t05_sets_map = sets
        t05_slots = {s: st['n'] for st in raw.get('stages') or [] for s in st.get('slots') or []}

        def q_data(qid):
            if not qid:
                return None
            q = quests.get(str(qid)) or {}
            return {'id': qid, 'en': q.get('en') or '', 'ru': q.get('ru') or '',
                    'req_en': q.get('req_en') or '', 'req_ru': q.get('req_ru') or ''}

        def need(slot, t0set):
            iid = (tier0.get(t0set) or {}).get(slot)
            if not iid:
                return None
            it = items[iid]
            if str(iid) not in ru_cache:
                ru_cache[str(iid)] = ru_fetch(iid, it['name'])
            src_en, src_ru, _ = sources(it, zones, npcs, factions, tr)
            return {'id': iid, 'slot': slot, 'en': it['name'], 'ru': ru_cache.get(str(iid), ''),
                    'where_en': src_en[:2], 'where_ru': src_ru[:2]}

        classes_t05 = {}
        for cid, qs in (raw.get('classes') or {}).items():
            cset = qs.get('set') or ''
            t0set = sets.get(cset, '')

            def cls_quest(fac, n):
                lst = qs.get(fac) or []
                return lst[n - 1] if 0 <= n - 1 < len(lst) else None

            stages = []
            for st in raw.get('stages') or []:
                n = st['n']
                stages.append({
                    'n': n, 'slots': st.get('slots') or [], 'gold': st.get('gold') or 0,
                    'quests': {'alliance': q_data(cls_quest('alliance', n)),
                               'horde': q_data(cls_quest('horde', n))},
                    'need': [x for x in (need(s, t0set) for s in st.get('slots') or []) if x],
                })
            chain = []
            for row in raw.get('chain') or []:
                if row.get('turnin'):
                    chain.append({'stage': row['stage'], 'turnin': True,
                                  'alliance': q_data(cls_quest('alliance', row['stage'])),
                                  'horde': q_data(cls_quest('horde', row['stage']))})
                elif row.get('a') or row.get('h'):
                    chain.append({'stage': row['stage'], 'turnin': False,
                                  'alliance': q_data(row['a']) if row.get('a') else None,
                                  'horde': q_data(row['h']) if row.get('h') else None})
                else:
                    chain.append({'stage': row['stage'], 'turnin': False, 'both': q_data(row['id'])})
            classes_t05[cid] = {'set': cset, 'tier0': t0set, 'stages': stages, 'chain': chain}

        tier05 = {
            'sets': sets,
            'slots': {s: st['n'] for st in raw.get('stages') or [] for s in st.get('slots') or []},
            'npcs': (raw.get('stages') or [{}])[0].get('npc') or {},
            'notes': raw.get('notes') or [],
            'source': raw.get('_source') or {},
            'classes': classes_t05,
        }

    # Per-item details for the guide: crafting reagents, quest goals, vendor prices.
    # Generated once by tools/make_item_extras.py and committed; the daily build only reads it.
    item_extras = {}
    extras_path = os.path.join(os.path.dirname(__file__), 'data', 'item_extras.json')
    if os.path.exists(extras_path):
        item_extras = (json.load(open(extras_path, encoding='utf-8')).get('items') or {})

    # Dungeon entrance/route notes (wow-forever.gg). Items point at their instance so the
    # guide can show where to walk in and in which order the bosses come.
    dungeon_guides = {}
    guides_path = os.path.join(os.path.dirname(__file__), 'data', 'dungeon_guides.json')
    if os.path.exists(guides_path):
        dungeon_guides = (json.load(open(guides_path, encoding='utf-8')).get('zones') or {})

    def item_out(iid):
        """item_data plus the honest source line for a Tier 0.5 piece.

        These pieces are quest rewards from the chain, but the game files list them
        as sold by Deliana and Mokvar. Showing "vendor" would be wrong; the line says
        which stage upgrades which Tier 0 piece instead.
        """
        d = item_data(iid, used_suffixes)
        it = items[iid]
        sn = it.get('setName')
        if sn in t05_sets:
            slot = type_slot_rev.get(it.get('type'))
            stage = t05_slots.get(slot)
            base = (t05_tier0.get(t05_sets_map.get(sn, '')) or {}).get(slot)
            base_en = items[base]['name'] if base else ''
            base_ru = ru_cache.get(str(base), '') if base else ''
            t0_label_en = base_en or 'the Tier 0 piece'
            t0_label_ru = base_ru or base_en or 'вещь Tier 0'
            if stage:
                d['sources'] = [f'Tier 0.5 upgrade — stage {stage} of 4 · hand in: {t0_label_en}']
                d['sources_ru'] = [f'Апгрейд Tier 0.5 — этап {stage} из 4 · сдаётся: {t0_label_ru}']
            else:
                d['sources'] = ['Tier 0.5: reward from the four-stage quest chain (Deliana or Mokvar)']
                d['sources_ru'] = ['Tier 0.5: награда за цепочку из четырёх сдач (Делиана или Моквар)']
            d['kinds'] = ['quest']
        extra = item_extras.get(str(iid))
        if extra:
            d['extras'] = extra
        for src in it.get('sources') or []:
            zid = (src.get('drop') or {}).get('zoneId')
            if zid and str(zid) in dungeon_guides:
                d['dungeon'] = str(zid)
                break
        return d

    data = {
        'meta': {
            'hasData': has_data, 'simmed': today if has_data else '', 'simmedAt': simmed_at if has_data else '',
            'simCommit': sim_commit, 'builtAt': now_utc,
            'simRepo': 'wowsims/forever',
            'repoUrl': f'https://github.com/{a.repo}' if a.repo else '',
            'workflowUrl': f'https://github.com/{a.repo}/actions/workflows/resim.yml' if a.repo else '',
            'staleAfterDays': 7,
            'setStaleAfterDays': 2,
            'lede': {'ru': 'WoW Forever · Фаза 1 · BIS по симам для каждого класса и спека: рейд и пререйд',
                     'en': 'WoW Forever · Phase 1 · simmed best in slot for every class and spec: raid and pre-raid'},
            'target': {'ru': 'Сим: один босс 63 уровня, 180 секунд, рейд-бафы и расходники.',
                       'en': 'One level 63 boss, 180 seconds, raid buffs and consumables.'},
            'footer': footer if has_data else footer_norun,
        },
        'classes': classes_cfg,
        'loadouts': loadouts,
        'items': {str(i): item_out(i) for i in sorted(used_items)},
        'enchants': enchant_mods(db),
        'suffixes': {str(sid): suffixes[sid]['name'] for sid in suffixes},
        'howto': howto,
        'method': method,
        'tier05': tier05,
        'dungeonGuides': dungeon_guides,
    }

    with open(a.out, 'w', encoding='utf-8') as f:
        f.write('// Generated by tools/build_data.py. Do not edit by hand.\n')
        f.write('window.GUIDE = ')
        json.dump(data, f, ensure_ascii=False, separators=(',', ':'))
        f.write(';\n')

    json.dump(icon_cache, open(icon_cache_path, 'w', encoding='utf-8'), indent=1, sort_keys=True)
    json.dump(ru_cache, open(ru_cache_path, 'w', encoding='utf-8'), indent=1, sort_keys=True)
    json.dump(geo, open(geo_path, 'w', encoding='utf-8'), indent=1, sort_keys=True)

    # cache-bust the data script tag in index.html
    index = os.path.join(os.path.dirname(os.path.abspath(a.out)), 'index.html')
    if os.path.exists(index):
        digest = hashlib.sha256(open(a.out, 'rb').read()).hexdigest()[:10]
        html = open(index, encoding='utf-8').read()
        html = re.sub(r'data\.js\?v=[0-9a-zA-Z]+', f'data.js?v={digest}', html)
        open(index, 'w', encoding='utf-8').write(html)

    print(f'wrote {a.out}: {len(used_items)} items, {len(loadouts)} loadouts, hasData={has_data}')
    for bid, st in statuses.items():
        print(f'  {bid}: {st}')

    # Data sanity audit (empty slots that should have been filled, duplicated specials...).
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location('audit_data', os.path.join(os.path.dirname(__file__), 'audit_data.py'))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        problems, notes = mod.run_audit(a.runs, a.configs, a.forever,
                                        a.out, os.path.join(os.path.dirname(os.path.abspath(a.out)), 'assets/style.css'))
        print(f'audit: {len(problems)} problems, {len(notes)} notes')
        for p in problems[:10]:
            print('  PROBLEM:', p)
    except Exception as e:
        print(f'audit: skipped ({e})')


if __name__ == '__main__':
    main()
