from copy import deepcopy
from functools import lru_cache
import random
import sys

from verify_classic_round2 import TABLE, THEMES, roguealtendings, roguebattle, rogueengine, rogueending45, rogueshop
from verify_classic_rogues_fixes import CHARS, _enc, _make_user
from gm import rogueending23


def route_node(current, private, route):
    zone = current['player']['cursor']['zone']
    nodes = current['map']['zones'][str(zone)]['nodes']
    cleared = private['cleared'].get(str(zone), [])
    owned = roguealtendings._owned(current)
    wanted = {'22': ('bossa',), '23': ('bossb',), '24': ('bossb1', 'bossc'),
              '32': ('sacrifice', 'story2'), '33': ('scout', 'story3'), '34': ('ex1',),
              '42': ('coronation',), '43': ('idea', 'origin', 'truth', 'time'),
              '44': ('idea', 'origin', 'lotus'), '45': ('forge', 'prophecy'),
              '52': ('market', 'butterfly'), '53': ('candleCamp', 'scout', 'chess'),
              '54': ('boxVendor', 'scout', 'guidedFinal'), '55': ('market',)}.get(route, ())

    if private.get('skyReturn'):
        sky = current['module']['sky']['zones'][str(zone)]
        options = [k for k, row in sky['nodes'].items() if row['state'] == 1 and k not in cleared]
        targets = [n['pos'] for k, n in nodes.items()
                   if private['ending45']['nodes'].get(f'{zone}/{k}') in wanted and k not in cleared]
        def distance(key):
            return min((sum(abs(pos[c] - nodes[key]['pos'][c]) for c in ('x', 'y'))
                        for pos in targets), default=0)
        return min(options, key=distance)

    def following(key):
        return [roguebattle._key(edge) for edge in nodes[key]['next'] if edge['x'] > nodes[key]['pos']['x']]

    @lru_cache(None)
    def score(key):
        location = f'{zone}/{key}'
        kind = nodes[key]['type']
        role = (private.get('ending45', {}).get('nodes', {}).get(location)
                or private.get('ending23', {}).get('events', {}).get(location)
                or private.get('altEndingRoute', {}).get('events', {}).get(location, ''))
        if route == '53' and kind == 1048576 and rogueending45.R5_CHESS not in owned and zone == 4:
            value = 500
        elif any(token in role for token in wanted):
            value = 100
        elif route == '34' and kind == 4096 and rogueending23.INVITE not in owned:
            value = 100
        elif route == '42' and kind == 131072 and zone == 2:
            value = 25
        elif route in ('52', '55') and kind == 1048576 and rogueending45.R5_SMALL not in owned and rogueending45.R5_INK not in owned:
            value = 100
        else:
            value = 3 if kind in (1, 2) else -10 if kind in (8192, 1048576, 32) else 0
        return value + max((score(other) for other in following(key)), default=0)

    options = following(cleared[-1]) if cleared else [key for key in nodes if nodes[key]['pos']['x'] == 0]
    return max(options, key=score)


def scene_choice(current, scene, route):
    owned = roguealtendings._owned(current)
    choices = scene['choices']
    wanted = {'ro2_blood2_enter': 3, 'ro2_bossa1_enter': 1 if route == '22' else 3, 'ro2_bossa2_enter': 3,
              'ro2_bossb1_enter': {'23': 1, '24': 3}.get(route, 2), 'ro2_bossb2_enter': 6,
              'ro2_bossc2_enter': 2, 'ro2_bossc3_enter': 3,
              'ro3_scout_enter': 3 if route == '33' else 2, 'ro3_story1_enter': 2 if route == '32' else 1,
              'ro3_sacrifice1_enter': 14 if route == '32' else 0, 'ro3_story2_enter': 1, 'ro3_story3_enter': 1,
              'ro3_ex1_enter': 1, 'ro3_ex1_1': 3, 'ro3_ex2_enter': 1, 'ro3_ex2_1': 4, 'ro3_ex2_2': 8,
              'ro3_ex3_enter': 1, 'ro3_ex3_1': 2, 'ro4_fin1_enter': 1 if route == '42' else 0,
              'ro4_nportal1_enter': 2 if route in ('43', '44') else 0, 'ro4_nportal1_2': 4,
              'ro4_sacrifice1_enter': {'43': 2, '44': 11}.get(route, 0), 'ro4_sacrifice1_9': 9,
              'ro4_sacrifice1_14': 12, 'ro4_eportal1_enter': 1, 'ro4_eportal1_1': 3, 'ro4_end2_enter': 1,
              'ro4_sala1_enter': 4, 'ro4_sala1_3': 5, 'ro4_end1_enter': 1, 'ro4_fin3_enter': 1 if route == '45' else 0,
              'ro4_fin4_enter': 1, 'ro5_market_enter': 31 if route == '55' else 0, 'ro5_market_19': 32,
              'ro2_sacrifice_enter': 2, 'ro2_expedition_enter': 2, 'ro4_scout_enter': 2,
              'ro5_sacrifice1_enter': 5,
              'ro5_heaven3_enter': 1, 'ro5_portal1_enter': 5, 'ro5_portal1_3': 6, 'ro5_end1_enter': 1,
              'ro5_end4_enter': 2, 'ro5_bosslokk_enter': 1, 'ro5_bosslokk_1': 2, 'ro5_end3_enter': 1}
    if route == '53':
        wanted['ro5_camp1_enter'] = next((num for num in (5, 3, 1, 4) if choices.get(f'choice_ro5_camp1_{num}')), 4)
        wanted['ro5_scout_enter'] = 3 if choices.get('choice_ro5_scout_3') else 2
    else:
        wanted['ro5_camp1_enter'] = 4
        wanted['ro5_scout_enter'] = (5 if rogueending45.R5_SCROLL in owned else 4) if (route == '54' and (choices.get('choice_ro5_scout_4') or choices.get('choice_ro5_scout_5'))) else 2
    if 'choice_ro4_sacrifice1_3' in choices and route not in ('43', '44'):
        wanted['ro4_sacrifice1_enter'] = 3
    if 'choice_ro3_sacrifice1_5' in choices and route != '32':
        wanted['ro3_sacrifice1_enter'] = 5
    ident = scene['id'][6:]
    choice = 'choice_' + ident.rsplit('_', 1)[0] + '_' + str(wanted.get(ident, 0))
    return next((key for key in (choice, 'choice_leave', *choices) if choices.get(key)), None)


def replay(route, seed=45):
    theme = 'rogue_' + route[0]
    ending = f'ro{route[0]}_ending_{route[1]}'
    detail, config = TABLE['details'][theme], TABLE['modules'][theme]
    rng = random.Random(seed)
    user = _make_user()
    record = user['rlv2']['outer'][theme]['record']
    record['endingCnt']['NORMAL'] = {f'ro{route[0]}_ending_{number}': 1 for number in range(1, int(route[1]))}
    clock = 1770010000
    stages = []
    trace = []

    def call(name, **body):
        nonlocal clock, user
        clock += 2
        user, result = rogueengine.apply(user, '/rlv2/' + name, body, TABLE, CHARS, now=clock, rng=rng)
        return result

    call('createGame', theme=theme, mode='NORMAL', modeGrade=0)
    current = user['rlv2']['current']
    current['player'].update(pending=[], state='WAIT_MOVE')
    for index, char in user['troop']['chars'].items():
        current['troop']['chars'][index] = dict(deepcopy(char), profession=CHARS[char['charId']]['profession'],
                                               charBuff=[], type='NORMAL', upgradePhase=0, upgradeLimited=False)
    roguebattle._make_zone(current, detail, user['_rogueOffline'], 1, rng, module_config=config)
    for turn in range(600):
        current, private = user['rlv2']['current'], user['_rogueOffline']
        player = current['player']
        zone = player['cursor']['zone']
        pending = player['pending']
        owned = roguealtendings._owned(current)
        if private.get('routeComplete'):
            assert player['toEnding'] == ending, (route, player['toEnding'], stages, trace)
            result = call('gameSettle')['game']
            assert result['brief']['success'] == 1 and result['brief']['ending'] == ending
            assert result['record']['cntZone'] == (7 if route == '43' else 6 if zone > 5 else 5)
            call('finishEvent')
            assert user['rlv2']['outer'][theme]['record']['endingCnt']['NORMAL'][ending] == 1
            print('PASS', ending, stages[-1], turn, 'requests')
            return
        if not pending:
            if zone > 2000 and (rogueending45.R5_DEVICE in owned or rogueending45.R5_INK in owned):
                call('specialZone/leave')
                continue
            if route == '45' and zone == 2 and not private.get('cleared', {}).get('2'):
                assert rogueending45.R4_PROPHECY in owned
                rogueending45.grant_fragment(current, config, 'rogue_4_fragment_D_20', clock)
            if route == '52' and zone == 5 and 'rogue_5_relic_final_4' not in owned:
                assert rogueending45.R5_INK in owned
                rogueengine.add_relic(current, detail, 'rogue_5_relic_final_4', clock, module_config=config)
            key = route_node(current, private, route)
            nodes = current['map']['zones'][str(zone)]['nodes']
            if route == '32' and roguealtendings.HELMET not in owned:
                pieces = [row['instId'] for row in current['module']['totem']['totemPiece'] if not row['used']]
                if len(pieces) == 2:
                    call('useTotem', totemIndex=pieces, nodeIndex=[key])
            call('moveTo', to=nodes[key]['pos'])
            continue
        kind, content = pending[0]['type'], pending[0]['content']
        if kind == 'SCENE':
            choice = scene_choice(current, content['scene'], route)
            trace.append((zone, choice))
            if choice:
                call('selectChoice', choice=choice)
            else:
                call('finishEvent')
        elif kind == 'BATTLE':
            active = private.get('battle')
            if not active:
                stage = private['preparedStageId']
                stages.append(stage)
                inst = next(index for index in current['troop']['chars'] if index not in current['troop']['expedition'])
                call('moveAndBattleStart', to=player['cursor']['position'], stageId=stage, squad={'slots': [{'charInstId': int(inst)}]})
            else:
                stats = {'beginTs': active['startedAt'], 'endTs': clock + 1, 'leftHp': active['life'], 'charStats': []}
                if active['stageId'] == 'ro4_duel_b':
                    stats['extraBattleInfo'] = {'DETAILED,3,3,rlv2_duel_result': 1}
                call('battleFinish', data=_enc({'stageId': active['stageId'], 'completeState': 2, 'giveUp': 0,
                                                'interrupt': 0, 'battleData': {'stats': stats}}))
        elif kind == 'BATTLE_REWARD':
            wanted = {theme + '_gold', rogueending23.FLUID}
            if route == '53' and len(current['inventory']['stashedRecruit']) < 3:
                wanted.update(detail['stashableTickets'])
            reward = next((row for row in content['battleReward']['rewards'] if not row['done'] and row['items'][0]['id'] in wanted), None)
            if reward:
                call('chooseBattleReward', index=reward['index'], sub=0)
            else:
                call('finishBattleReward')
        elif kind in ('SHOP', 'BATTLE_SHOP'):
            item = {'34': rogueending23.INVITE, '54': rogueending45.R5_BOX}.get(route)
            good = next((good for good in rogueshop.current_shop(current)['goods'] if good['itemId'] == item and good['count']), None)
            if good:
                call('buyGoods', select=good['index'])
            else:
                call('leaveShop')
        elif kind == 'EXPEDITION':
            selector = (private.get('ending45') or {}).get('selector')
            if selector:
                mode = selector['mode']
                candidates = (rogueending45._candle_ticket_candidates(current, detail, config) if mode == 'CANDLE' else
                              rogueending45._char_candidates(current, candle=mode != 'GUIDED', config=config))
                call('expeditionChoice', choice=next(iter(candidates)), leave=False)
            else:
                call('expeditionChoice', leave=True)
        elif kind == 'SACRIFICE':
            call('sacrificeChoice', leave=True)
        elif kind == 'RECRUIT':
            index = content['recruit']['ticket']
            ticket = current['inventory']['recruit'][index]
            if route == '53' and ticket.get('from') == 'stash':
                candle = config['candle']['moduleConsts']['candleHolderBuffId']
                chars = current['troop']['chars']
                options = [(row['population'], number) for number, row in enumerate(ticket['list'])
                           if candle not in chars.get(str(row['troopInstId']), {}).get('charBuff', [])]
                if options:
                    call('recruitChar', ticketIndex=index, optionId=str(min(options)[1]))
                else:
                    call('closeRecruitTicket', id=index)
            elif route == '53':
                call('stashRecruitTicket', index=content['recruit']['ticket'])
            else:
                call('closeRecruitTicket', id=content['recruit']['ticket'])
        elif kind == 'USE_STASHED_TICKET':
            if route == '53':
                call('useStashedTicket', id=current['inventory']['stashedRecruit'][0])
            else:
                call('finishEvent')
        elif kind == 'ALCHEMY':
            indices = [key for key, row in current['module']['fragment']['fragments'].items() if not row['used']]
            if route == '42' and len(indices) == 2:
                call('alchemy', fragmentIndex=indices, leave=False)
            else:
                call('alchemy', leave=True)
        elif kind == 'ALCHEMY_REWARD':
            call('alchemyReward', index=0)
        elif kind == 'DICE':
            call('diceChoice', choice=1)
        elif kind == 'PREDICT':
            call('confirmPredict')
        elif kind == 'DRAW_COPPER':
            call('copper/confirmDraw')
        else:
            raise AssertionError((route, kind, trace))
    raise AssertionError((route, 'loop', trace[-5:]))


if __name__ == '__main__':
    for target in sys.argv[1:] or [theme[-1] + ending[-1] for theme in THEMES[1:]
                                  for ending in TABLE['details'][theme]['endings'] if ending[-1].isdigit()]:
        replay(target)
