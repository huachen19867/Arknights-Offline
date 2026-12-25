from copy import deepcopy
import random
import socket
from unittest.mock import patch

import pymysql


def forbidden(*args, **kwargs):
    raise AssertionError('No network or database in offline tests')


socket.socket.connect = socket.create_connection = pymysql.connect = forbidden
from verify_classic_protocol import TABLE, THEMES, fixture, roguebattle, roguecopper, rogueengine, rogueending45
from gm import rogueshop, roguealtendings


def open_node(request, kind):
    current = request.current
    theme = current['game']['theme']
    cursor = current['player']['cursor']
    node = current['map']['zones'][str(cursor['zone'])]['nodes']['0']
    node['type'] = kind
    node.pop('stage', None)
    cursor['position'] = node['pos']
    assert roguebattle._open_node(current, TABLE['details'][theme], node, 1, random.Random(2),
                                  module_config=TABLE['modules'][theme], private=request.user['_rogueOffline'])


def win(request):
    private = request.user['_rogueOffline']
    stage = private['preparedStageId']
    request.current['troop']['chars']['1'] = deepcopy(request.user['troop']['chars']['1'])
    request.post('moveAndBattleStart', {'to': request.current['player']['cursor']['position'],
                 'stageId': stage, 'squad': {'slots': [{'charInstId': 1}]}})
    active = request.user['_rogueOffline']['battle']
    decoded = {'stageId': stage, 'completeState': 2, 'giveUp': 0, 'interrupt': 0, 'battleData': {'stats': {
        'beginTs': active['startedAt'], 'endTs': active['startedAt'] + 1, 'leftHp': active['life'], 'charStats': []}}}
    with patch.object(roguebattle, 'decrypt_data', return_value=decoded):
        request.post('battleFinish', {'data': 'offline'})
    request.post('finishBattleReward', {})
    return stage


def shops():
    for theme in THEMES[1:]:
        for zone in (2, 4):
            request = fixture(theme, zone)
            open_node(request, 4096)
            original = rogueshop.current_shop(request.current)
            assert original['canBattle']
            response = request.post('shopBattleStart', {})
            assert request.post('shopBattleStart', {}, repeat=True) == response
            assert win(request) == rogueshop._SHOP_STAGES[theme][int(zone == 4)]
            shop = rogueshop.current_shop(request.current)
            assert not shop['canBattle'] and not shop['hasBoss'] and not shop['bank']['open']
            assert shop['goods'] and all(good['priceCount'] == 0 for good in shop['goods'])
            request.post('shopBattleStart', {}, 400)
            request.post('refreshShop', {}, 400)
            gold = request.current['player']['property']['gold']
            good = next(item for item in shop['goods'] if '_relic_' in item['itemId'])
            request.post('buyGoods', {'select': good['index']})
            assert request.current['player']['property']['gold'] >= gold
            assert good['itemId'] in roguealtendings._owned(request.current)
            request.post('leaveShop', {})
            assert not rogueshop.open_shop(request.current, TABLE['details'][theme], request.user['_rogueOffline'],
                                           4096, module_config=TABLE['modules'][theme])['goods']
    print('PASS eight shop battles, free goods, no refresh or repeat')


def outer():
    request = fixture('rogue_2')
    request.current['player']['nodeMission'] = {'id': 'rogue_2_task_001', 'state': 0, 'tip': True, 'progress': [0]}
    for action in ('nodeMission/closeTip', 'nodeMission/giveUp'):
        response = request.post(action, {})
        assert request.post(action, {}, repeat=True) == response
        request.post(action, {}, 400)
    assert request.current['player']['nodeMission'] is None
    for theme in THEMES[1:]:
        request = fixture(theme)
        request.user['rlv2']['current'] = {}
        response = request.post('setPinned', {'id': theme})
        assert request.post('setPinned', {'id': theme}, repeat=True) == response
        assert request.user['rlv2']['pinned'] == theme
        request.user['rlv2']['outer'][theme]['buff'].update(pointCost=0, pointOwned=1, unlocked={})
        body = {'theme': theme, 'buff': theme + '_outbuff_1'}
        request.post('normal/unlockBuff', dict(body, buff=theme + '_outbuff_2'), 400)
        response = request.post('normal/unlockBuff', body)
        assert request.post('normal/unlockBuff', body, repeat=True) == response
        assert request.user['rlv2']['outer'][theme]['buff']['pointCost'] == 1
        request.post('normal/unlockBuff', body, 400)
    print('PASS pin and unlock outside runs, prerequisite and replay')


def gild():
    config = TABLE['modules']['rogue_5']['copper']['copperData']
    for slot in (1, 2, 6, 7, 8, 9, 10, 11):
        request = fixture('rogue_5')
        with patch.object(roguebattle, '_event_scenes', return_value={'scene_ro5_gild8_enter': []}):
            open_node(request, 32)
        before = request.current['module']['copper']['bag']
        gold = request.current['player']['property']['gold']
        branch = 3 if slot <= 2 else slot - 1
        with patch.object(random.SystemRandom, 'choice', return_value=(1 if slot == 2 else slot, branch)):
            request.post('selectChoice', {'choice': 'choice_ro5_gild8_4'})
        body = {'choice': f'choice_ro5_gild8_{slot}'}
        response = request.post('selectChoice', body)
        assert request.post('selectChoice', body, repeat=True) == response
        after = request.current['module']['copper']['bag']
        if slot == 1:
            assert request.user['_rogueOffline']['copperRun']['nextSkyAp'] == len(after)
        if slot == 6:
            for entry in after.values():
                entry['isDrawn'] = True
            inventory = request.current['inventory']['consumable']
            count = inventory.get('rogue_5_divinationkit', 0)
            for attempt in range(2):
                roguecopper.on_node_finish(request.current, TABLE['details']['rogue_5'], TABLE['modules']['rogue_5'],
                                          request.user['_rogueOffline'], receipt='2/100', node_type=1)
            assert inventory['rogue_5_divinationkit'] == count + len(after)
            for entry in after.values():
                entry['isDrawn'] = False
        assert before.keys() == after.keys() and request.current['player']['property']['gold'] == gold
        for key, entry in after.items():
            assert config[entry['id']]['groupId'] == config[before[key]['id']]['groupId']
            assert config[entry['id']]['gildTypeId'] and not entry['isDrawn']
    print('PASS all fixed and random gild choices')


def difficulty():
    for theme, threshold, rarity in [('rogue_2', 4, 2), ('rogue_3', 6, 3), ('rogue_4', 13, 4),
                                     ('rogue_4', 15, 5), ('rogue_5', 8, 4), ('rogue_5', 15, 5)]:
        current = fixture(theme).current
        detail = TABLE['details'][theme]
        candidate = {'rarity': rarity}
        base = rogueengine._hope_cost(current, detail, candidate, upgrade=False)
        for grade in range(19):
            current['game']['modeGrade'] = grade
            assert rogueengine._hope_cost(current, detail, candidate, upgrade=False) == base + int(grade >= threshold)
            if theme != 'rogue_5':
                continue
            bag = current['module']['copper']['bag'] = {}
            roguecopper.initialize(current, detail, TABLE['modules'][theme], {}, now=1)
            assert len(bag) == (6 if grade < 3 else 9)
            assert sum(entry['id'].endswith('B_01_a') for entry in bag.values()) == (1 if grade < 3 else 4 if grade < 7 else 0)
            assert roguecopper._redraw_cost(current, 3) == (1 if grade < 12 else 2 if grade < 18 else 4)
            assert rogueshop._refresh_cost(current, 2) == 3 + int(grade >= 12)
    print('PASS recruitment and copper grade boundaries')


if __name__ == '__main__':
    outer()
    gild()
    shops()
    difficulty()
