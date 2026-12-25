"""Offline V080 map invariants and serialized shim calls with in-memory persistence."""
from copy import deepcopy
import json
from pathlib import Path
import random
import re
import struct
from unittest.mock import patch

from verify_classic_rogues_fixes import TABLE, _create
from gm import (collectbook, mailcore, roguealtendings, roguebank, roguebattle, roguecopper,
                rogueending, rogueending23, rogueending45, rogueengine, rogueexp, roguejieyuan,
                roguemilestones, roguemix23, roguephantom, roguerequestguard, rogueroutes, roguesarkaz,
                roguetotem, shim)

from gm.roguevehicles import _NODE_MASKS as TYPES
THEMES = tuple(f'rogue_{number}' for number in range(1, 6))


class Request:
    def __init__(self, user):
        self.user = user
        self.writes = 0
        self.seq = 0

    @property
    def current(self):
        return self.user['rlv2']['current']

    def save(self, uid, before, after, reason, **kwargs):
        assert uid == 99990002 and reason == 'rogue_run' and before == self.user
        self.user = json.loads(json.dumps(after))
        self.writes += 1

    def _json(self, status, data):
        self.result = status, json.loads(json.dumps(data))

    def post(self, action, body, status=200, repeat=False):
        self.path = '/rlv2/' + action + '?offline=1'
        self.seq += int(not repeat)
        self.headers = {'seqnum': str(self.seq)}
        payload = body if isinstance(body, bytes) else json.dumps(body).encode()
        writes = self.writes
        self.result = None
        with patch.multiple(shim, _current_uid=99990002, _item_session_epoch='a' * 32,
                            log=lambda *args: None), patch.multiple(
                mailcore, get_user_json=lambda uid: deepcopy(self.user), _save_module_change=self.save):
            shim.ShimHandler._handle_serialized(self, 'POST', payload)
        actual, result = self.result
        assert actual == status, (action, actual, str(result)[:300])
        assert self.writes == writes + int(status == 200 and not repeat), action
        if status == 200:
            assert result['result'] == 0 and set(result['playerDataDelta']) == {'modified', 'deleted'}
            assert '_rogueOffline' not in json.dumps(result)
        return result


def fixture(theme, zone=2):
    user, rng = _create(theme)
    current = user['rlv2']['current']
    current['player'].update(pending=[], state='WAIT_MOVE')
    roguebattle._make_zone(current, TABLE['details'][theme], user['_rogueOffline'], zone, rng,
                           module_config=TABLE['modules'].get(theme))
    return Request(user)


def check_map(theme, area):
    detail = TABLE['details'][theme]
    assert area['id'] in detail['zones']
    allowed = {TYPES[name] for name in detail['nodeTypeData']}
    nodes = area['nodes']
    if area['id'].startswith('zone_sky_') and '302' in nodes:
        for key, node in nodes.items():
            assert key == roguebattle._key(node['pos']) and node['type'] in allowed
            if node['type'] in (1, 2):
                assert node['stage'].startswith('ro5_sv_') and node['stage'] in detail['stages']
            for edge in node['next']:
                assert roguebattle._key(edge) in nodes
                assert sum(abs(edge[c] - node['pos'][c]) for c in ('x', 'y')) == 1
        return
    reached = set()
    for key, node in sorted(nodes.items(), key=lambda pair: pair[1]['pos']['x']):
        assert key == roguebattle._key(node['pos']) and node['type'] in allowed, (theme, area['id'], node)
        if node['type'] in (1, 2, 4) or node.get('stage'):
            assert node.get('stage') in detail['stages'], node
        if not node['pos']['x']:
            reached.add(key)
        assert key in reached, (theme, area['id'], key)
        forward = []
        for edge in node['next']:
            target = roguebattle._key(edge)
            assert target in nodes and target != key
            if edge['x'] == node['pos']['x']:
                assert edge.get('key') is True and abs(edge['y'] - node['pos']['y']) == 1
            else:
                assert edge['x'] > node['pos']['x']
                forward.append(target)
        assert forward or node['pos']['x'] == max(value['pos']['x'] for value in nodes.values())
        reached.update(forward)
    assert reached == set(nodes)


def maps():
    extensions = {'rogue_1': [roguephantom.PREFIX + suffix for suffix in ('m21', 'n02')],
                  'rogue_2': [rogueending23.HEART, *rogueending23.RESOLUTIONS],
                  'rogue_3': [rogueending23.GIFT, rogueending23.FLUID],
                  'rogue_4': [rogueending45.R4_TIME, rogueending45.R4_KARMA, rogueending45.R4_KEY],
                  'rogue_5': [rogueending45.R5_CLOUD, rogueending45.R5_SCROLL, rogueending45.R5_SMALL]}
    for theme in THEMES:
        detail = TABLE['details'][theme]
        config = TABLE['modules'].get(theme)
        user, rng = _create(theme)
        current, private = user['rlv2']['current'], user['_rogueOffline']
        private['altEndingProgress'] = {theme: dict.fromkeys(detail['endings'], 0)}
        for seed in range(8):
            rng.seed(seed)
            for zone in range(1, 6):
                trial, state = deepcopy(current), deepcopy(private)
                if theme == 'rogue_4' and zone == 4:
                    trial['inventory']['relic'].update({rid: {'id': rid} for rid in (rogueending45.R4_HORN, rogueending45.R4_PETAL)})
                if theme == 'rogue_3' and zone == 2 and seed % 2:
                    trial['inventory']['relic']['r_99'] = {'id': rogueending23.ROAD}
                    state.setdefault('ending23', {})['roadDueZone'] = zone
                roguebattle._make_zone(trial, detail, state, zone, rng, module_config=config)
                area = trial['map']['zones'][str(zone)]
                check_map(theme, area)
                if theme == 'rogue_4' and zone == 4:
                    assert {'truth', 'lotus'} <= set(state['ending45']['nodes'].values())
                if zone >= 2 and theme in THEMES[2:]:
                    signature = {'rogue_3': 8192, 'rogue_4': 131072, 'rogue_5': 1048576}[theme]
                    assert any(node['type'] == signature for node in area['nodes'].values()), (theme, zone, seed)
                for owner in ('altEndingRoute', 'ending23'):
                    for scene in state.get(owner, {}).get('events', {}).values():
                        assert scene in detail['choiceScenes'], scene
        for relic in extensions[theme]:
            trial, state = deepcopy(current), deepcopy(private)
            trial['inventory']['relic']['r_99'] = {'id': relic}
            trial['player']['cursor']['zone'] = 5
            if theme == 'rogue_1':
                roguebattle._make_zone(trial, detail, state, 6, rng, module_config=config)
            else:
                assert roguealtendings.enter_extension(trial, detail, state, rng)
            check_map(theme, trial['map']['zones'][str(trial['player']['cursor']['zone'])])
    print('PASS classic main maps and ending extensions')


def settlement():
    for theme in THEMES:
        request = fixture(theme, 5)
        outer = request.user['rlv2']['outer']
        outer.setdefault(theme, deepcopy(outer['rogue_2']))
        private = request.user['_rogueOffline']
        private['routeComplete'] = True
        rogueending.prepare(request.current, private, now=1770040000, success=True)
        before = deepcopy(request.user)
        body = {'theme': 'rogue_3', 'mode': 'NORMAL', 'modeGrade': 0}
        response = request.post('createGame', body)
        assert request.post('createGame', body, repeat=True) == response
        counts = request.user['rlv2']['outer'][theme]['record']['endingCnt']['NORMAL']
        assert sum(counts.values()) == 1 and request.current['game']['theme'] == 'rogue_3'
        counts[next(iter(counts))] += 1
        assert not roguebank.progress_unchanged(before, request.user, '/rlv2/createGame')
    print('PASS victory to createGame, exactly-once settlement and tamper rejection')


def alchemy():
    config = TABLE['modules']['rogue_4']
    for formula in config['fragment']['alchemyFormulaData'].values():
        request = fixture('rogue_4')
        indices = [rogueending45.grant_fragment(request.current, config, item, 1) for item in formula['fragmentIds']]
        roguesarkaz.open_alchemy_node(request.current)
        body = {'fragmentIndex': indices[::-1], 'leave': False}
        result = request.post('alchemy', body)
        assert request.post('alchemy', body, repeat=True) == result
        items = request.current['player']['pending'][0]['content']['alchemyReward']['items']
        assert items == [{'id': formula['rewardId'], 'count': formula['rewardCount']}]
        request.post('alchemyReward', {}, 400)
        request.post('alchemyReward', {'index': 0})
        assert request.current['player']['pending'][0]['type'] == 'ALCHEMY'
    request = fixture('rogue_4')
    current = request.current
    current['module']['disaster']['curDisasterId'] = 'rogue_4_disaster_5_c'
    indices = [rogueending45.grant_fragment(current, config, 'rogue_4_fragment_I_1', 1) for _ in range(3)]
    frag = current['module']['fragment']
    assert frag['totalWeight'] == 15
    frag.update(troopCarry=[999], troopWeights={'999': 3}, limitWeight=8)
    request.post('setTroopCarry', {'troopCarry': [999]}, 400)
    request.post('setTroopCarry', {'troopCarry': []})
    assert request.current['module']['fragment']['limitWeight'] == 5
    request.post('loseFragment', {'fragmentIndex': indices.pop()})
    assert request.current['module']['fragment']['totalWeight'] == 10
    roguesarkaz.open_alchemy_node(request.current)
    request.post('alchemy', {'leave': 'false'}, 400)
    request.post('alchemy', {'fragmentIndex': indices, 'leave': False})
    assert request.current['player']['pending'][0]['content']['alchemyReward']['items'][0]['id'] == 'rogue_4_population'
    print('PASS all fixed alchemy formulas, carry, disaster and zero-probability exclusion')



def water_and_sami():
    detail = TABLE['details']['rogue_3']
    for gold, hope, affordable in ((49, 19, False), (50, 20, True)):
        req = fixture('rogue_3')
        cur = req.current
        cur['player']['property'].update(gold=gold, population={'max': hope + 4, 'cost': 4})
        cur['module']['vision']['value'] = 2
        state = roguealtendings._state(req.user['_rogueOffline'])
        state['scene'] = 'scene_ro3_ex2_enter'
        roguealtendings._scene(cur, detail, state['scene'], ['choice_ro3_ex2_1', 'choice_ro3_ex2_2'])
        assert not cur['player']['pending'][0]['content']['scene']['choices']['choice_ro3_ex2_2']
        with patch('gm.roguechaos.event_cost', side_effect=lambda current, field, amount, **kw: amount) as roll:
            req.post('selectChoice', {'choice': 'choice_ro3_ex2_1'})
            assert req.current['player']['pending'][0]['content']['scene']['choices']['choice_ro3_ex2_5'] is affordable
            req.post('selectChoice', {'choice': 'choice_ro3_ex2_5' if affordable else 'choice_ro3_ex2_4'})
            assert req.current['player']['pending'][0]['content']['scene']['choices']['choice_ro3_ex2_9'] is affordable
            req.post('selectChoice', {'choice': 'choice_ro3_ex2_9' if affordable else 'choice_ro3_ex2_8'})
            assert roll.call_count == 2
        prop = req.current['player']['property']
        assert prop['gold'] == (0 if affordable else gold)
        assert prop['population']['max'] - prop['population']['cost'] == (0 if affordable else hope)
    request = fixture('rogue_2', 3)
    current = request.current
    node = current['map']['zones']['3']['nodes']['0']
    node.update(type=32768)
    node.pop('stage', None)
    dice = {'rerollCount': 1, 'result': {'diceEventId': 'rogue_2_diceEve_2', 'diceRoll': 2,
                                         'mutation': None, 'virtue': None}}
    current['player'].update(state='PENDING', pending=[{'type': 'DICE', 'content': {'dice': dice}}])
    request.post('diceChoice', {'choice': False}, 400)
    response = request.post('diceChoice', {'choice': 0})
    assert request.post('diceChoice', {'choice': 0}, repeat=True) == response
    request.post('diceChoice', {'choice': 1}, 400, repeat=True)
    request.post('diceChoice', {'choice': 1})
    assert request.current['map']['zones']['3']['nodes']['0']['type'] == 32
    assert not request.current['player']['pending']
    detail = TABLE['details']['rogue_3']
    request = fixture('rogue_3')
    tool = {'step': [4, 4], 'items': {'0': {'id': 'rogue_3_explore_tool_1', 'count': 1}}}
    request.current['player'].update(state='INIT', pending=[{
        'type': 'GAME_INIT_EXPLORE_TOOL', 'content': {'initExploreTool': tool}}])
    request.post('chooseInitialExploreTool', {'select': 0}, 400)
    request.post('chooseInitialExploreTool', {'select': '0'})
    roguebattle._enter_next_zone(request.current, detail, request.user['_rogueOffline'], 2,
                                 random.Random(2), now=1770040112, module_config=TABLE['modules']['rogue_3'])
    request.post('confirmPredict', {})
    current, private = request.current, request.user['_rogueOffline']
    current['module']['vision']['value'] = 3
    nodes = current['map']['zones']['2']['nodes']
    portal = next(node for node in nodes.values() if node['type'] == 8192)
    current['player']['cursor']['position'] = portal['pos']
    assert roguemix23.open_sami_portal_node(current, detail, private, rng=random.Random(2))
    meta = private['samiPortalScene']
    with patch.dict(meta, scene='scene_ro3_scout_enter'):
        assert not roguemix23.handles_sami_portal_scene(current, private)
    request.post('selectChoice', {'choice': meta['tpChoice']})
    check_map('rogue_3', request.current['map']['zones']['102'])
    assert rogueexp.reward_zone(request.current, request.user['_rogueOffline']) == 2
    assert roguemix23.leave_sami_portal_if_exit(request.current, request.user['_rogueOffline'], '200', True)
    for zone in range(2, 6):
        request = fixture('rogue_3', zone)
        current, private = request.current, request.user['_rogueOffline']
        current['inventory']['relic']['r_99'] = {'id': rogueending23.ROAD}
        state = private.setdefault('ending23', {})
        state['roadDueZone'] = zone
        area = current['map']['zones'][str(zone)]
        rogueending23.place_nodes(current, detail, private, zone, area['nodes'])
        check_map('rogue_3', area)
        pair = state['roadPair']
        candidates = roguetotem._valid_candidates(current, private, {})[1]
        assert pair['battle'] not in candidates and pair['cage'] not in candidates
    print('PASS water repair, dice replay, explore tool, predict, portal and road pair')


def rerolls():
    request = fixture('rogue_4')
    current, private = request.current, request.user['_rogueOffline']
    node = current['map']['zones']['2']['nodes']['0']
    node['refresh'] = {'cost': 0, 'count': 1}
    body = {'nodeIndex': '0'}
    with patch.dict(private, preparedNode={'position': node['pos']}):
        request.post('rerollNode', body, 400)
    with patch.dict(private, ending45={'nodes': {'2/0': 'idea'}}):
        request.post('rerollNode', body, 400)
    with patch.dict(TABLE['details']['rogue_4']['rollNodeData'], {}, clear=True):
        request.post('rerollNode', body, 400)
    request.post('rerollNode', body)
    area = request.current['map']['zones']['2']
    assert area['nodes']['0']['refresh'] == {'cost': 0, 'count': 0}
    check_map('rogue_4', area)
    try:
        roguebattle._node(request.current, {'x': 1, 'y': -100})
    except ValueError:
        pass
    else:
        raise AssertionError('coordinate alias accepted')
    print('PASS free reroll, missing pool, protected nodes and coordinate collision')


def jieyuan():
    detail = TABLE['details']['rogue_5']
    config = TABLE['modules']['rogue_5']
    fixture_current = fixture('rogue_5').current
    offers = [key for key, choice in detail['choices'].items() if choice['type'] == 'GILD_COPPER']
    assert len(offers) == 63
    for key in offers:
        assert roguejieyuan._gild_offer(detail, config, key)
        assert roguejieyuan.gild_scene(fixture_current, detail, config, detail['choices'][key]['nextSceneId'])
    request = fixture('rogue_5')
    current = request.current
    current['player']['property']['gold'] = 10
    current['player']['cursor']['position'] = {'x': 0, 'y': 0}
    assert 'scene_ro5_gild1_enter' not in roguebattle._event_scenes('rogue_5')
    content = roguejieyuan.gild_scene(current, detail, config, 'scene_ro5_gild1_enter')
    current['player'].update(state='PENDING', pending=[{'type': 'SCENE', 'content': content}])
    body = {'choice': 'choice_ro5_gild1_1'}
    request.post('selectChoice', body)
    request.post('copper/gild', {'leave': True})
    assert request.current['player']['property']['gold'] == 10
    request.post('selectChoice', body)
    gild = {'choice': 'c_0', 'leave': False}
    response = request.post('copper/gild', gild)
    assert request.post('copper/gild', gild, repeat=True) == response
    assert request.current['player']['property']['gold'] == 7
    assert request.user['_rogueOffline']['copperRun']['nextSkyAp'] == 1
    assert request.current['player']['pending'][0]['content']['scene']['id'] == 'scene_ro5_gild1_2'
    for zone in range(1, 6):
        request = fixture('rogue_5', zone)
        current, private = request.current, request.user['_rogueOffline']
        private['copperRun']['visits'].append(str(zone))
        current['player']['cursor']['position'] = {'x': 0, 'y': 0}
        assert roguejieyuan.enter_sky_zone(current, detail, private)
        area = current['map']['zones'][str(zone + 2000)]
        sky = current['module']['sky']['zones'][str(zone + 2000)]
        assert set(area['nodes']) == set(sky['nodes'])
        assert {k for k, row in sky['nodes'].items() if row['state'] == 1} == {'202','402','301','303'}
        assert current['player']['cursor']['position'] == {'x': 3, 'y': 2}
        from gm.roguearea import growth_depth
        assert growth_depth(current, private, stage_id=area['nodes']['402']['stage']) == zone
        if zone == 2:
            request.post('moveTo', {'to': {'x': 0, 'y': 2}}, 400)
            request.post('moveTo', {'to': {'x': 2, 'y': 2}})
            request.post('selectChoice', {'choice': 'choice_leave'})
            current, private = request.current, request.user['_rogueOffline']
            area = current['map']['zones'][str(zone + 2000)]
            plane = current['module']['sky']['zones'][str(zone + 2000)]
            assert plane['ap'] == sky['ap'] - 1 and plane['nodes']['202']['state'] == 2
            assert plane['nodes']['102']['state'] == 1
            assert roguebattle._reachable(current, private, {'x': 4, 'y': 2}, for_battle=True)[0] == '402'
            request.post('moveTo', {'to': {'x': 2, 'y': 2}}, 400)
        check_map('rogue_5', area)
        assert rogueexp.reward_zone(current, private) == zone
        result = rogueending.prepare(deepcopy(current), deepcopy(private), now=1770040112)
        assert result['brief']['endZoneId'] == f'zone_{zone}'
        assert sum(result['record']['copperCounter'].values()) == len(current['module']['copper']['bag'])
        with patch.dict(current['player'], pending=[{'type': 'GAME_SETTLE', 'content': {'result': result}}]):
            request.post('specialZone/leave', {}, 400)
        area['nodes']['101']['type'] = 64
        request.post('specialZone/leave', {})
        assert request.current['player']['cursor']['zone'] == zone
        assert '0' in request.user['_rogueOffline']['cleared'][str(zone)]
        check_map('rogue_5', request.current['map']['zones'][str(zone + 2000)])
    for use in ('finish', 'empty', 'missing', 'null', 'take'):
        request = fixture('rogue_5')
        current, private = request.current, request.user['_rogueOffline']
        private['copperRun']['visits'].append('2')
        ticket = detail['stashableTickets']['rogue_5_recruit_ticket_pioneer']['stashedTicketId']
        current['inventory']['stashedRecruit'] = [ticket]
        node = current['map']['zones']['2']['nodes']['0']
        node['type'] = 16
        node.pop('stage', None)
        current['player']['cursor']['position'] = node['pos']
        assert roguebattle._open_node(current, detail, node, 1, random.Random(2), module_config=config, private=private)
        assert current['player']['pending'][0]['content']['scene']['id'] == 'scene_ro5_rest1_enter'
        request.post('selectChoice', {'choice': 'choice_ro5_rest1_4'})
        assert request.current['player']['pending'][0]['type'] == 'USE_STASHED_TICKET'
        if use == 'take':
            request.post('useStashedTicket', {'id': ticket})
            index = request.current['player']['pending'][0]['content']['recruit']['ticket']
            request.post('closeRecruitTicket', {'id': index})
        elif use == 'finish':
            request.post('finishEvent', {})
        else:
            request.post('useStashedTicket', {'id': 'unknown'}, 400)
            request.post('useStashedTicket', {'empty': {'id': ''}, 'missing': {}, 'null': {'id': None}}[use])
            request.post('useStashedTicket', {'id': ''}, 400)
        assert request.current['player']['pending'][0]['content']['scene']['id'] == 'scene_ro5_rest1_4'
        request.post('finishEvent', {})
        assert request.current['player']['state'] == 'WAIT_MOVE' and not request.current['player']['pending']
        assert request.user['_rogueOffline']['cleared']['2'] == ['0']
        assert request.current['inventory']['stashedRecruit'] == ([] if use == 'take' else [ticket])
    request = fixture('rogue_5')
    current, private = request.current, request.user['_rogueOffline']
    private['altEndingProgress'] = {'rogue_5': {'ro5_ending_1': 1}}
    private.setdefault('ending45', {}).setdefault('nodes', {})['2/0'] = 'boxVendor'
    current['player']['cursor']['position'] = {'x': 0, 'y': 0}
    assert rogueending45.open_node(current, detail, config, private, current['map']['zones']['2']['nodes']['0'])
    for action in ('refreshShop', 'bankPut', 'bankWithdraw'):
        assert '易与' in request.post(action, {}, 400)['error']
    print('PASS gild, sky maps and return, retained tickets and restricted shop')


def sarkaz_rewards():
    config = TABLE['modules']['rogue_4']
    detail = TABLE['details']['rogue_4']
    for suffix, rarity in (('01', 'SUPER_RARE'), ('03', 'RARE'), ('04', 'NORMAL')):
        request = fixture('rogue_4')
        indices = [rogueending45.grant_fragment(request.current, config, 'rogue_4_fragment_D_' + suffix, 1)
                   for _ in range(2)]
        roguesarkaz.open_alchemy_node(request.current)
        request.post('alchemy', {'fragmentIndex': indices, 'leave': False})
        items = request.current['player']['pending'][0]['content']['alchemyReward']['items']
        assert items and all(detail['items'][item['id']]['rarity'] == rarity for item in items)
        request.post('alchemyReward', {'index': 0})
    request = fixture('rogue_4')
    index = rogueending45.grant_fragment(request.current, config, 'rogue_4_fragment_F_01', 1)
    request.post('useInspiration', {'fragmentIndex': index})
    request.post('useInspiration', {'fragmentIndex': index}, 400)
    for kind, code in (('REST', 16), ('BATTLE_SHOP', 4096), ('ALCHEMY', 131072)):
        rogueending45.grant_fragment(request.current, config, 'rogue_4_fragment_I_1', 1)
        response = request.post('upgradeNode', {'nodeType': code})
        assert request.post('upgradeNode', {'nodeType': code}, repeat=True) == response
        upgrades = request.current['module']['nodeUpgrade']['nodeTypeInfoMap'][kind]['upgradeList']
        assert upgrades == [config['nodeUpgrade']['nodeUpgradeDataMap'][kind]['permItemList'][0]['upgradeId']]
    print('PASS alchemy rarity pools, inspiration and three upgrade types')


def movement_costs():
    request = fixture('rogue_4')
    request.post('setTroopCarry', {'troopCarry': []})
    frag = request.current['module']['fragment']
    assert (frag['limitWeight'], frag['overWeight']) == (7, 10)
    for _ in range(4):
        rogueending45.grant_fragment(request.current, TABLE['modules']['rogue_4'], 'rogue_4_fragment_I_1', 1)
    assert '超载' in request.post('moveTo', {'to': {'x': 0, 'y': 0}}, 400)['error']
    for theme in ('rogue_2', 'rogue_3'):
        request = fixture(theme)
        current = request.current
        nodes = current['map']['zones']['2']['nodes']
        current['player']['cursor']['position'] = nodes['0']['pos']
        request.user['_rogueOffline']['cleared'] = {'2': ['0', '100']}
        assert any(edge.get('key') and roguebattle._key(edge) == '101' for edge in nodes['100']['next'])
        nodes['101']['type'] = 16
        nodes['101'].pop('stage', None)
        if theme == 'rogue_2':
            resource, key = current['inventory']['consumable'], 'rogue_2_key'
        else:
            resource, key = current['module']['vision'], 'value'
        resource[key] = 0
        body = {'to': nodes['101']['pos']}
        request.post('moveTo', body, 400)
        resource[key] = 2
        result = request.post('moveTo', body)
        assert request.post('moveTo', body, repeat=True) == result
        remaining = (request.current['inventory']['consumable'] if theme == 'rogue_2'
                     else request.current['module']['vision'])
        assert remaining[key] == 1
    print('PASS first-step overload, carry stability and stale-cursor vertical costs')


if __name__ == '__main__':
    maps()
    settlement()
    alchemy()
    movement_costs()
    sarkaz_rewards()
    jieyuan()
    water_and_sami()
    rerolls()
