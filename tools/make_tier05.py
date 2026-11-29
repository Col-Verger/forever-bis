"""Build the Tier 0.5 guide data for the site.

Everything here comes from two places, both cited in the generated file:
  * Wowhead's Forever tooltips (nether.wowhead.com/forever/tooltip/...), which give
    the quest names, the exact requirements and the gold costs of each step;
  * the ConquestCapped Tier 0.5 guide (updated 2026-11-27), which gives the order of
    the shared chain, the turn-in NPC coordinates and the Forever changes (Asharell).

Run it by hand when the chain or a class's turn-in quests change, then commit
tools/data/tier05.json. The daily data build only reads the JSON: no scraping in CI.

    python tools/make_tier05.py
"""
import json
import os
import re
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'tools', 'data', 'tier05.json')

# The shared story chain. Faction variants are listed as pairs where the quest text
# names the turn-in NPC (Deliana in Ironforge, Mokvar in Orgrimmar).
CHAIN = [
    # stage 1: turn in the bracers, then build the Ghost Revealer
    {'stage': 1, 'turnin': True},
    {'stage': 1, 'id': 8922},
    {'stage': 1, 'id': 8921},
    {'stage': 1, 'id': 8924},
    {'stage': 1, 'id': 8925},
    {'stage': 1, 'id': 8928},
    {'stage': 1, 'a': 8977, 'h': 8978},
    # stage 2: turn in the belt and gloves
    {'stage': 2, 'turnin': True},
    # stage 3: Anthion, Dire Maul, the Ring of Law
    {'stage': 3, 'id': 8929},
    {'stage': 3, 'id': 8945},
    {'stage': 3, 'id': 8946},
    {'stage': 3, 'id': 8947},
    {'stage': 3, 'id': 8948},
    {'stage': 3, 'id': 8949},
    {'stage': 3, 'id': 8950},
    {'stage': 3, 'id': 9015},
    {'stage': 3, 'turnin': True},
    # stage 4: Bodley, the amulet, Lord Valthalak
    {'stage': 4, 'id': 8960},
    {'stage': 4, 'id': 8961},
    {'stage': 4, 'id': 8962},
    {'stage': 4, 'id': 8966},
    {'stage': 4, 'id': 8970},
    {'stage': 4, 'id': 8985},
    {'stage': 4, 'id': 8989},
    {'stage': 4, 'id': 8994},
    {'stage': 4, 'id': 8995},
    {'stage': 4, 'id': 8996},
    {'stage': 4, 'id': 8997},
    {'stage': 4, 'turnin': True},
]

STAGES = [
    {'n': 1, 'slots': ['wrist'], 'gold': 20},
    {'n': 2, 'slots': ['waist', 'hands']},
    {'n': 3, 'slots': ['feet', 'legs', 'shoulder']},
    {'n': 4, 'slots': ['head', 'chest']},
]

NPCS = {
    'alliance': {'en': 'Deliana', 'ru': 'Делиана', 'ru_gen': 'Делианы', 'zone_en': 'Ironforge',
                 'zone_ru': 'Стальгорн', 'coords': '43.5, 52.6'},
    'horde': {'en': 'Mokvar', 'ru': 'Моквар', 'ru_gen': 'Моквара', 'zone_en': 'Orgrimmar',
              'zone_ru': 'Оргриммар', 'coords': '35.0, 38.3'},
}

# Tier 0.5 set -> the Tier 0 set its pieces are upgraded from.
SETS = {
    "Sorcerer's Regalia": "Magister's Regalia",
    'Feralheart Raiment': 'Wildheart Raiment',
    'Beastmaster Armor': 'Beaststalker Armor',
    'Soulforge Armor': 'Lightforge Armor',
    'Vestments of the Virtuous': 'Vestments of the Devout',
    'Darkmantle Armor': 'Shadowcraft Armor',
    'The Five Thunders': 'The Elements',
    'Deathmist Raiment': 'Dreadmist Raiment',
    'Battlegear of Heroism': 'Battlegear of Valor',
}

# Class turn-in quests are discovered from the tooltips: every class has four of them,
# and the requirement text names that class's Tier 0 pieces. Paladin has no Horde
# version and shaman no Alliance version, exactly like the original game.
CLASS_SETS = {
    'druid': ('Feralheart Raiment', 'Wildheart'),
    'hunter': ('Beastmaster Armor', 'Beaststalker'),
    'mage': ("Sorcerer's Regalia", 'Magister'),
    'paladin': ('Soulforge Armor', 'Lightforge'),
    'priest': ('Vestments of the Virtuous', 'Devout'),
    'rogue': ('Darkmantle Armor', 'Shadowcraft'),
    'shaman': ('The Five Thunders', 'Elements'),
    'warlock': ('Deathmist Raiment', 'Dreadmist'),
    'warrior': ('Battlegear of Heroism', 'Valor'),
}
STAGE_NAMES = {
    'An Earnest Proposition': 1,
    'Just Compensation': 2,
    "Anthion's Parting Words": 3,
    'Saving the Best for Last': 4,
}
QUEST_RANGE = range(84140, 84215)

NOTES = [
    {'en': 'Every quest is level 60. The turn-ins are Deliana at the High Seat in Ironforge '
           '(43.5, 52.6) or Mokvar in Grommash Hold, Orgrimmar (35.0, 38.3).',
     'ru': 'Все квесты 60 уровня. Сдавать Делиане на Высоком троне в Стальгорне (43.5, 52.6) '
           'или Моквару в крепости Громмаша, Оргриммар (35.0, 38.3).'},
    {'en': 'The Hallowed Brazier for stage 4 needs Argent Dawn — Honored (sold by the '
           'quartermaster at Light\'s Hope Chapel).',
     'ru': 'Для четвёртого этапа нужен Hallowed Brazier — его продаёт квартирмейстер '
           'Серебряного Рассвета в Часовне Последней Надежды при уважении.'},
    {'en': 'The Dire Maul library needs the Crescent Key; Upper Blackrock Spire needs the '
           'Seal of Ascension.',
     'ru': 'В библиотеку Древнего Даларана нужен Полумесячный ключ, в верхнюю часть '
           'Чёрной горы — Печать Восхождения.'},
    {'en': 'Components of Importance and More Components of Importance exist in four versions '
           '(Druidical Remains, Starbreeze Village Relic, Brilliant Sword of Zealotry, Soul Ashes '
           'of the Banished); you get one of them.',
     'ru': '«Components of Importance» и «More Components of Importance» существуют в четырёх '
           'версиях (останки друида, реликвия деревни Старбриз, меч Тирс-Хэнда, прах изгнанных) — '
           'даётся одна.'},
    {'en': 'The left and right amulet pieces come from a summoned boss: Mor Grayhoof (Lower '
           'Blackrock Spire), Isalien (Dire Maul East), Jarien and Sothos (Stratholme, Scarlet '
           'side) or Kormok (Scholomance). The brazier is lit in that boss room.',
     'ru': 'Части амулета дают призванные боссы: Мор Грейхуф (нижняя часть Чёрной горы), '
           'Изалиен (восточное Древнее Даларан), Джариен и Сотос (Стратхольм, алая сторона) или '
           'Кормок (Некроситет). Жаровню ставят в комнате этого босса.'},
    {'en': 'Forever replaced the third king for Three Kings of Flame: Executor Asharell is a new '
           'level 62 elite in a cave in southern Burning Steppes, about 74, 66, with ~92k health. '
           'The ash drops for the whole party.',
     'ru': 'Forever заменил третьего властелина огня: Executor Asharell — новый элитный моб '
           '62 уровня в пещере на юге Пылающих степей, примерно 74, 66, около 92 тыс. здоровья. '
           'Пепел падает всей группе.'},
    {'en': 'Turn-ins take the Tier 0 piece by name: keep spare copies out of your bags.',
     'ru': 'На сдаче забирают предмет Tier 0 по имени — лишние копии держи вне сумок.'},
]

SRC_EN = ('Wowhead Forever tooltips (nether.wowhead.com/forever/tooltip/quest/<id>) and the '
          'ConquestCapped Tier 0.5 questline guide, updated 2026-11-27')
SRC_RU = ('Подсказки Wowhead Forever (nether.wowhead.com/forever/tooltip/quest/<id>) и гайд '
          'ConquestCapped по цепочке Tier 0.5 от 27.11.2026')


def tooltip(kind, i, loc='en'):
    url = (f'https://nether.wowhead.com/forever/tooltip/{kind}/{i}?dataEnv=16'
           + (f'&locale={loc}' if loc != 'en' else ''))
    req = urllib.request.Request(url, headers={'User-Agent': 'prebis-bis-guide'})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def plain(html):
    return ' '.join(re.sub(r'<[^>]+>', ' ', html or '').replace('&nbsp;', ' ').split())


def req_text(text):
    """The 'Requirements: …' tail of a quest tooltip, or ''."""
    i = text.find('Requirements:')
    return text[i + len('Requirements:'):].strip(' -') if i >= 0 else ''


def derive_req(text):
    """Some Forever tooltips list no Requirements block: read the turn-in sentence."""
    m = re.search(r'(?:your|the)\s+(.+?)\.\s*$', text)
    if not m:
        return ''
    body = m.group(1)
    if ' and ' not in body:
        return ''
    parts = [p.strip() for p in body.split(' and ')]
    return ' - '.join(p for p in parts if p)


def tooltip_cached(kind, i, loc='en', cache={}):
    key = (kind, i, loc)
    if key not in cache:
        cache[key] = tooltip(kind, i, loc)
    return cache[key]


def discover_classes():
    """Find each class's four turn-in quests by their requirement text."""
    found = {}
    for qid in QUEST_RANGE:
        try:
            j = tooltip_cached('quest', qid)
        except Exception:
            continue
        stage = STAGE_NAMES.get(j.get('name') or '')
        if not stage:
            continue
        text = plain(j.get('tooltip'))
        cls = next((c for c, (_, kw) in CLASS_SETS.items() if kw in text), None)
        if not cls:
            continue
        if 'Deliana' in text or 'Ironforge' in text:
            fac = 'alliance'
        elif 'Mokvar' in text or 'Orgimmar' in text or 'Orgrimmar' in text:
            fac = 'horde'
        else:
            continue
        found.setdefault(cls, {}).setdefault(fac, {})[stage] = qid
    return found


def main():
    found = discover_classes()
    classes = {}
    for cls, (set_name, _) in CLASS_SETS.items():
        row = found.get(cls, {})
        a = row.get('alliance') or {}
        h = row.get('horde') or {}
        classes[cls] = {'set': set_name,
                        'alliance': [a.get(i) for i in (1, 2, 3, 4)],
                        'horde': [h.get(i) for i in (1, 2, 3, 4)]}
        if len(a) != 4 and len(h) != 4:
            print(f'!! {cls}: incomplete mapping A={sorted(a)} H={sorted(h)}')
        print(f"{cls:8} A={classes[cls]['alliance']} H={classes[cls]['horde']}")

    ids = {row[k] for row in CHAIN for k in ('id', 'a', 'h') if row.get(k)}
    for row in classes.values():
        ids.update(i for i in (row['alliance'] or []) + (row['horde'] or []) if i)
    quests = {}
    for qid in sorted(ids):
        en, ru = tooltip_cached('quest', qid), tooltip_cached('quest', qid, 'ru')
        t_en, t_ru = plain(en.get('tooltip')), plain(ru.get('tooltip'))
        name_ru = ru.get('name') or ''
        if name_ru.startswith('['):
            name_ru = ''  # Wowhead has no translation: fall back to English
        quests[str(qid)] = {
            'en': en.get('name') or '',
            'ru': name_ru,
            'req_en': req_text(t_en) or derive_req(t_en),
            'req_ru': req_text(t_ru),
            'text_en': t_en.split('Requirements:')[0].strip(),
            'text_ru': t_ru.split('Requirements:')[0].strip(),
        }

    for st in STAGES:
        st['npc'] = NPCS

    data = {
        '_source': {'en': SRC_EN, 'ru': SRC_RU},
        '_fetched': '2026-11-30',
        'sets': SETS,
        'stages': STAGES,
        'chain': CHAIN,
        'quests': quests,
        'classes': classes,
        'notes': NOTES,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write('\n')
    print('wrote', OUT, len(quests), 'quests')


if __name__ == '__main__':
    sys.exit(main())
