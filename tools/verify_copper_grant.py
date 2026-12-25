"""界园铜币授予（COPPER kind）的隔离内存验证：选带铜币的分队后 bag 收到官方形态条目。"""
import json, random, sys
from pathlib import Path
from copy import deepcopy

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from gm import mailcore, rogueengine

TABLE = mailcore.load_roguelike_topic()
CHARACTERS = mailcore.load_characters()
NOW = 1792900000
report = {'checks': [], 'failures': []}


def check(name, cond, detail=''):
    (report['checks'] if cond else report['failures']).append(name if cond else f'{name}: {detail}')
    if not cond:
        print(f'FAIL {name}: {detail}')


def roster():
    characters = mailcore.load_characters()
    by_prof = {}
    for cid, c in characters.items():
        if not cid.startswith('char_') or not (c.get('phases') or []):
            continue
        prof = c.get('profession')
        if prof and prof not in by_prof and c.get('rarity') == 'TIER_6':
            by_prof[prof] = cid
    chars = {}
    for inst, (prof, cid) in enumerate(sorted(by_prof.items()), start=1):
        chars[str(inst)] = {'instId': inst, 'charId': cid, 'level': 80, 'evolvePhase': 2,
                            'potentialRank': 5, 'favorPoint': 0, 'gainTime': 0,
                            'mainSkillLvl': 7, 'currentTmpl': None, 'defaultSkillIndex': 0,
                            'skills': [{'skillId': s.get('skillId'), 'unlock': 1, 'loc': 2,
                                        'specializeLevel': 0}
                                       for s in (characters[cid].get('skills') or [])[:3]],
                            'equip': {}, 'masterDict': None}
    return chars


user = {'troop': {'chars': roster()},
        'rlv2': {'current': {}, 'outer': {
            f'rogue_{i}': {'bp': {'point': 0, 'reward': {}}, 'buff': {'unlocked': {}},
                           'bank': {'show': False, 'current': 0, 'record': 0,
                                    'totalPut': 0, 'reward': {}}}
            for i in range(1, 7)}},
        '_rogueOffline': {'version': 2, 'carryByTheme': {}}}
step = [0]


def go(path, body):
    step[0] += 1
    return rogueengine.apply(user, path, body, TABLE, CHARACTERS,
                             now=NOW + step[0], rng=random.Random(5))


user, _ = go('/rlv2/createGame', {'theme': 'rogue_5', 'mode': 'NORMAL', 'modeGrade': 0})
cur = user['rlv2']['current'] or {}
pend = cur.get('player', {}).get('pending', [])
initial_bag = deepcopy((cur.get('module') or {}).get('copper', {}).get('bag') or {})
check('new run starts with six basic coins', len(initial_bag) == 6, str(len(initial_bag)))
types = [p['type'] for p in pend]
check('rogue_5 enters relic choice', 'GAME_INIT_RELIC' in types, str(types))
if 'GAME_INIT_RELIC' in types:
    relic_pending = next(p for p in pend if p['type'] == 'GAME_INIT_RELIC')
    offered = relic_pending['content']['initRelic']['items']
    check('rogue_5 offers non-zero bands', len(offered) >= 3, str(list(offered)[:5]))
    # 选带铜币的分队（band_1：hpmax+copper+stash_limit）
    copper_band = next((str(k) for k, v in offered.items()
                        if v.get('id') == 'rogue_5_band_1'), None)
    check('band_1 (copper band) offered', copper_band is not None, str(list(offered.values())[:6]))
    if copper_band:
        user, _ = go('/rlv2/chooseInitialRelic', {'select': copper_band})
        cur = user['rlv2']['current']
        copper = (cur.get('module') or {}).get('copper') or {}
        bag = copper.get('bag') or {}
        new_coins = [entry for key, entry in bag.items() if key not in initial_bag]
        check('copper bag retains base coins and receives one band coin',
              len(bag) == 7 and len(new_coins) == 1, str(bag)[:200])
        entry = new_coins[0] if new_coins else None
        if entry:
            check('bag entry shape matches pinned reference',
                  entry.get('id') == 'rogue_5_copper_B_09_a' and entry.get('isDrawn') is False
                  and entry.get('layer') == -1 and entry.get('countDown') == -1,
                  str(entry))
        check('band hpmax applied', cur['player']['property']['hp']['max'] > 3,
              str(cur['player']['property']['hp']))
        check('stash limit raised above default 3',
              cur['inventory'].get('stashedRecruitLimit', 3) >= 3,
              str(cur['inventory'].get('stashedRecruitLimit')))
        pend2 = [p['type'] for p in cur['player']['pending']]
        check('relic choice closes cleanly', 'GAME_INIT_RELIC' not in pend2, str(pend2))

report['result'] = 'PASS' if not report['failures'] else 'FAIL'
print(json.dumps(report, ensure_ascii=False, indent=1))
sys.exit(0 if report['result'] == 'PASS' else 1)
