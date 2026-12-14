"""Which items belong to the Phase 1 raids.

Forever's first raid tier is Hyjal Summit, Onyxia's Lair and The Barrow Deeps, and the
tier sets for it are the sets 2098-2115 in the game files (the Glory, Conviction,
Spiritcaller, Grovekeeper and similar sets). The database has no reliable phase flag
for these pieces: a tier token turn-in has no source at all and sits at phase 1, which
is how a raid tier piece ended up in a pre-raid pool.

This list is the line between "pre-raid" and "raid": pre-raid pools exclude it, raid
pools include it.

    python tools/make_raid_items.py
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'tools', 'data', 'raid_items.json')

RAID_ZONES = {
    '616': 'Mount Hyjal',
    '16597': 'Hyjal Summit',
    '16871': 'The Barrow Deeps',
    '2159': "Onyxia's Lair",
}
RAID_SETS = {2098, 2099, 2100, 2101, 2102, 2103, 2104, 2105, 2106, 2107, 2108,
             2109, 2110, 2111, 2112, 2113, 2114, 2115, 2133}


def main():
    db = json.load(open(os.path.join(ROOT, 'forever', 'assets', 'database', 'db.json'), encoding='utf-8'))
    zones = {str(z['id']): z['name'] for z in db['zones']}
    out = {}
    for it in db['items']:
        why = None
        if it.get('setId') in RAID_SETS:
            why = {'kind': 'set', 'set': it.get('setName')}
        else:
            for src in it.get('sources') or []:
                k, v = next(iter(src.items()))
                zid = str((v or {}).get('zoneId') or '')
                if k in ('drop', 'quest') and zid in RAID_ZONES:
                    why = {'kind': 'zone', 'zone': RAID_ZONES[zid]}
                    break
        if why:
            out[str(it['id'])] = why
    payload = {
        '_source': {
            'en': 'Phase 1 raid line: drops and quest rewards from Hyjal Summit, The Barrow Deeps, '
                  "Onyxia's Lair, plus the tier sets 2098-2115 (Glory, Conviction, Spiritcaller, "
                  'Grovekeeper and the rest) in the game files',
            'ru': 'Граница фазы 1: дроп и награды квестов из Hyjal Summit, The Barrow Deeps и '
                  "Onyxia's Lair, плюс сеты 2098-2115 (Glory, Conviction, Spiritcaller, Grovekeeper "
                  'и остальные) из файлов игры',
        },
        'zones': RAID_ZONES,
        'sets': sorted(RAID_SETS),
        'items': out,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
        f.write('\n')
    by_set = sum(1 for v in out.values() if v['kind'] == 'set')
    print(f'wrote {OUT}: {len(out)} items ({by_set} from tier sets, {len(out) - by_set} from raid zones)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
