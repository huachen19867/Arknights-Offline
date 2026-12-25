"""Reachable IS4/IS5 ending prerequisites, with persisted native interactions.

Official event identities/costs/stages are table-backed. New route-map event
placement and the short ending subareas are explicit offline compatibility
layouts; old saved maps are never rewritten. No account/database/service IO.
"""
from copy import deepcopy
import re

R4_HORN = 'rogue_4_relic_final_2'
R4_TIME = 'rogue_4_relic_final_4'
R4_PETAL = 'rogue_4_relic_final_5'
R4_KARMA = 'rogue_4_relic_final_6'
R4_KEY = 'rogue_4_relic_final_11'
R4_PROPHECY = 'rogue_4_relic_final_7'
R5_INK = 'rogue_5_relic_final_3'
R5_DEVICE = 'rogue_5_relic_final_7'
R5_CLOUD = 'rogue_5_relic_final_1'
R5_CHESS = 'rogue_5_relic_final_2'
R5_BOX = 'rogue_5_relic_final_5'
R5_SCROLL = 'rogue_5_relic_final_6'
R5_SMALL = 'rogue_5_relic_final_8'
STATE = 'ending45'
HIDDEN_ZONE = 90
_DUEL_RESULT = re.compile(r'DETAILED,([123]),([123]),rlv2_duel_result')


def _config(current, config):
    if config is not None:
        return config
    from .mailcore import load_roguelike_topic
    return load_roguelike_topic()['modules'][_theme(current)]


def _state(private):
    return private.setdefault(STATE, {})


def _owned(current):
    return {item.get('id') for item in (current.get('inventory', {}).get('relic') or {}).values()
            if not item.get('used')}


def _theme(current):
    return current.get('game', {}).get('theme')


def _key(node):
    return str(node['pos']['x'] * 100 + node['pos']['y'])


def _location(current):
    cursor = current['player']['cursor']
    return f"{cursor['zone']}/{cursor['position']['x'] * 100 + cursor['position']['y']}"


def _progress(private, theme, ending=None):
    rows = (private.get('altEndingProgress') or {}).get(theme) or {}
    return bool(rows) if ending is None else f'ro{theme[-1]}_ending_{ending}' in rows


def _set_scene(current, detail, private, scene, choices):
    from .roguebattle import _scene_content
    current['player']['pending'] = [{'type': 'SCENE', 'content': _scene_content(scene, choices, detail)}]
    current['player']['state'] = 'PENDING'
    _state(private)['scene'] = scene


def _grant(current, detail, config, item_id, now):
    if item_id not in _owned(current):
        from .rogueengine import add_relic
        add_relic(current, detail, item_id, now, module_config=config)


def _put(nodes, private, zone, column, role, kind=32768):
    # One side of a branching column is enough; keep the player's alternatives.
    candidate = next((node for _, node in sorted(nodes.items())
                      if node['pos']['x'] == column and node.get('type') not in (4, 131072, 1048576)
                      and f'{zone}/{_key(node)}' not in _state(private).get('nodes', {})
                      and f'{zone}/{_key(node)}' not in private.get('altEndingRoute', {}).get('events', {})), None)
    if candidate is not None:
        candidate['type'] = kind
        if 'refresh' in candidate:
            candidate['refresh']['count'] = 0
        candidate.pop('stage', None)
        _state(private).setdefault('nodes', {})[f'{zone}/{_key(candidate)}'] = role
        return candidate


def place_nodes(current, detail, config, private, zone, nodes):
    """Call only while constructing a new main map, after old ending placement."""
    theme = _theme(current)
    if theme not in ('rogue_4', 'rogue_5') or not nodes or zone > 5:
        return
    config = _config(current, config)
    last = max(node['pos']['x'] for node in nodes.values())
    if last < 4:
        return
    if theme == 'rogue_4':
        if zone == 1:
            _put(nodes, private, zone, 1, 'encounter', 32)
        elif zone == 3:
            _put(nodes, private, zone, 1, 'idea', 32)
        if (zone == 2 and 'rogue_4_outbuff_9' in private.get('outerUnlocked', [])
                and _progress(private, theme)):
            _put(nodes, private, zone, 1, 'origin', 1024)
        if zone == 2 and _progress(private, theme, 1):
            crown = _put(nodes, private, zone, 1, 'coronation')
            if crown:
                target = nodes[str(200 + crown['next'][0]['y'])]
                target['type'] = 131072
                target.pop('stage', None)
        if _progress(private, theme) and R4_KEY not in _owned(current):
            if zone in (1, 3) and R4_PROPHECY not in _owned(current):
                _put(nodes, private, zone, 2, 'prophecy', 32)
            if zone >= 2:
                _put(nodes, private, zone, last - 2, 'forge', 32)
        if zone in (3, 4) and 'rogue_4_relic_final_1' in _owned(current):
            _put(nodes, private, zone, 2, 'commandments')
        if zone == 4:
            if R4_HORN in _owned(current):
                _put(nodes, private, zone, 1, 'truth')
            if R4_PETAL in _owned(current):
                _put(nodes, private, zone, 1, 'lotus', 262144)
    else:
        _put(nodes, private, zone, 1, 'candleCamp', 524288)
        if zone == 2 and _progress(private, theme):
            _put(nodes, private, zone, 2, 'boxVendor', 4096)
        if zone in (1, 2, 3, 4) and last >= 4:
            _put(nodes, private, zone, 3, 'scout', 2048)
        if zone in (4, 5) and R5_CHESS in _owned(current) and R5_SCROLL not in _owned(current):
            _put(nodes, private, zone, min(2, last - 2), 'candleCamp', 524288)


def candle_count(current, config):
    config = _config(current, config)
    candle = ((config or {}).get('candle') or {}).get('moduleConsts', {}).get('candleHolderBuffId')
    return sum(candle in (char.get('charBuff') or []) for char in current.get('troop', {}).get('chars', {}).values()) if candle else 0


def _fragment_module(current):
    value = (current.get('module') or {}).get('fragment')
    if not isinstance(value, dict) or not isinstance(value.get('fragments'), dict):
        raise ValueError('萨卡兹思绪背包格式无效，未消费构想')
    return value


def _fragment_weights(current, config, detail=None):
    from .roguereliceffects import effects
    from .roguesarkaz import _apply_carry_delta
    module = _fragment_module(current)
    definitions = config['fragment']['fragmentData']
    if detail is None:
        from .mailcore import load_roguelike_topic
        detail = load_roguelike_topic()['details']['rogue_4']
    changes = {}
    for data in effects(current, detail, 'change_fragment_type_weight'):
        kind = data['type']
        changes[kind] = changes.get(kind, 0) + int(data['change'])
    disaster = (current['module'].get('disaster') or {}).get('curDisasterId') or ''
    idea_bonus = (2 if disaster.endswith('_c') else 1) if disaster.startswith('rogue_4_disaster_5_') else 0
    changes['IDEA'] = changes.get('IDEA', 0) + idea_bonus
    total = 0
    available = 0
    for fragment in module['fragments'].values():
        if fragment.get('used'):
            continue
        definition = definitions.get(fragment.get('id'))
        if definition is None:
            total += max(0, int(fragment.get('weight') or 0))
            continue  # Preserve unknown historical fragments.
        available += 1
        fragment['weight'] = max(0, definition['weight'] + changes.get(definition['type'], 0)
                                 - fragment.get('_floorLoss', 0))
        total += fragment['weight']
    module['totalWeight'] = total
    _apply_carry_delta(module, config, 0)
    for pending in current['player'].get('pending') or ():
        if pending['type'] == 'ALCHEMY':
            pending['content']['alchemy']['canAlchemy'] = available >= config['fragment']['moduleConsts']['maxAlchemyField']


def grant_fragment(current, config, fragment_id, now):
    definition = config['fragment']['fragmentData'].get(fragment_id)
    if not definition:
        raise ValueError('当前主题没有该思绪定义')
    module = _fragment_module(current)
    index = 0
    while f'f_{index}' in module['fragments']:
        index += 1
    key = f'f_{index}'
    module['fragments'][key] = {'index': key, 'id': fragment_id, 'used': False,
                              'ts': now, 'weight': definition['weight'],
                              'value': definition['value'], 'price': 0}
    _fragment_weights(current, config)
    return key


def _spend_ideas(current, config, count):
    from .roguesarkaz import spend_ideas
    spend_ideas(current, config, count)


def _char_candidates(current, *, candle=False, config=None):
    troop = current['troop']
    candle_id = ((config or {}).get('candle') or {}).get('moduleConsts', {}).get('candleHolderBuffId')
    return {inst: char for inst, char in troop['chars'].items()
            if inst not in troop.get('expedition', []) and char.get('type') not in ('MERCENARY', 9)
            and (not candle or candle_id not in (char.get('charBuff') or []))}


def _candle_ticket_candidates(current, detail, config):
    stored = current['inventory'].get('stashedRecruit') or []
    return {inst: char for inst, char in _char_candidates(current, candle=True, config=config).items()
            if any(ticket in detail.get('recruitTickets', {}) and str(char.get('profession', '')).upper()
                   in detail['recruitTickets'][ticket].get('professionList', []) for ticket in stored)}


def open_node(current, detail, config, private, node):
    theme = _theme(current)
    if theme not in ('rogue_4', 'rogue_5'):
        return False
    config = _config(current, config)
    role = _state(private).get('nodes', {}).get(f"{current['player']['cursor']['zone']}/{_key(node)}")
    owned = _owned(current)
    if theme == 'rogue_5' and node.get('type') == 1048576 and R5_DEVICE in owned and R5_SMALL not in owned:
        _set_scene(current, detail, private, 'scene_ro5_portal1_enter', ['choice_ro5_portal1_5', 'choice_ro5_portal1_2'])
    elif role == 'market' and R5_DEVICE not in owned and R5_SMALL not in owned:
        _set_scene(current, detail, private, 'scene_ro5_market_enter', ['choice_ro5_market_31', 'choice_leave'])
    elif role == 'butterfly' and R5_INK not in owned and 'rogue_5_relic_final_4' not in owned:
        choices = ['choice_leave']
        if current['player']['property']['gold'] >= 30:
            choices.insert(0, 'choice_ro5_heaven3_1')
        _set_scene(current, detail, private, 'scene_ro5_heaven3_enter', choices)
    elif role == 'encounter':
        _set_scene(current, detail, private, 'scene_ro4_pick1_enter',
                   [f'choice_ro4_pick1_{i}' for i in (1, 2, 4, 3)])
    elif role == 'prophecy' and R4_PROPHECY not in owned and R4_KEY not in owned:
        _set_scene(current, detail, private, 'scene_ro4_fin3_enter', ['choice_ro4_fin3_1', 'choice_leave'])
    elif role == 'forge' and R4_KEY not in owned:
        wishes = {entry['id'] for entry in _fragment_module(current)['fragments'].values() if not entry.get('used')}
        branch = next((number for number in (4, 5, 6) if f'rogue_4_fragment_D_{number + 16}' in wishes), None)
        if not branch:
            return False
        _set_scene(current, detail, private, f'scene_ro4_fin{branch}_enter',
                   [f'choice_ro4_fin{branch}_1', f'choice_ro4_fin{branch}_3'])
    elif role == 'coronation':
        _set_scene(current, detail, private, 'scene_ro4_fin1_enter', ['choice_ro4_fin1_1', 'choice_leave'])
    elif role == 'commandments':
        _set_scene(current, detail, private, 'scene_ro4_fin2_enter',
                   ['choice_ro4_fin2_1', 'choice_ro4_fin2_2', 'choice_ro4_fin2_3', 'choice_ro4_fin2_4'])
    elif role == 'idea':
        _set_scene(current, detail, private, 'scene_ro4_nportal1_enter', ['choice_ro4_nportal1_2', 'choice_leave'])
    elif role == 'origin':
        choices = ['choice_ro4_sacrifice1_2', 'choice_ro4_sacrifice1_11', 'choice_leave']
        _set_scene(current, detail, private, 'scene_ro4_sacrifice1_enter', choices)
    elif role == 'truth':
        if R4_HORN not in owned:
            raise ValueError('待诉说的真相需要先知长角')
        _set_scene(current, detail, private, 'scene_ro4_eportal1_enter', ['choice_ro4_eportal1_1', 'choice_leave'])
    elif role == 'lotus':
        if R4_PETAL not in owned:
            raise ValueError('轻舟共渡需要片瓣')
        _set_scene(current, detail, private, 'scene_ro4_sala1_enter', ['choice_ro4_sala1_4', 'choice_leave'])
    elif role == 'time':
        _set_scene(current, detail, private, 'scene_ro4_end2_enter', ['choice_ro4_end2_1', 'choice_ro4_end2_2'])
    elif role == 'candleFinal':
        _set_scene(current, detail, private, 'scene_ro5_end2_enter', ['choice_ro5_end2_1'])
    elif role == 'chess':
        choices = ['choice_leave']
        if candle_count(current, config) >= 5 and _progress(private, theme, 2):
            choices.insert(0, 'choice_ro5_bosslokk_1')
        _set_scene(current, detail, private, 'scene_ro5_bosslokk_enter', choices)
    elif role == 'candleCamp' or (theme == 'rogue_5' and node.get('type') == 524288):
        from .rogueimmediate import board, reward_count
        for relic_id in owned:
            for buff in detail['relics'].get(relic_id, {}).get('buffs', []):
                if buff['key'] == 'node_into_reward':
                    values = board(buff)
                    if values.get('node') == 'STASHED_RECRUIT' and values.get('id') == 'rogue_5_population':
                        current['player']['property']['population']['max'] += reward_count(values)
        choices = ['choice_ro5_camp1_4']
        if current['inventory'].get('stashedRecruit'):
            choices.insert(0, 'choice_ro5_camp1_1')
        if not _state(private).get('borrowedCandle') and _char_candidates(current, candle=True, config=config):
            choices.insert(0, 'choice_ro5_camp1_3')
        if R5_CHESS in owned and R5_SCROLL not in owned and R5_CLOUD not in owned:
            choices.insert(0, 'choice_ro5_camp1_5')
        _set_scene(current, detail, private, 'scene_ro5_camp1_enter', choices)
    elif role == 'scout':
        choices = ['choice_ro5_scout_1', 'choice_ro5_scout_2', 'choice_ro5_scout_3']
        if R5_BOX in owned and R5_CLOUD not in owned:
            choices.insert(0, 'choice_ro5_scout_5' if R5_SCROLL in owned else 'choice_ro5_scout_4')
        _set_scene(current, detail, private, 'scene_ro5_scout_enter', choices)
    elif role == 'guidedFinal':
        _set_scene(current, detail, private, 'scene_ro5_end3_enter', ['choice_ro5_end3_1'])
    elif role == 'boxVendor':
        if not _progress(private, theme):
            raise ValueError('无封长盒需要完成本主题一次结局')
        from .rogueshop import open_shop, cache_shop
        shop = open_shop(current, detail, private, 4096, module_config=config)
        shop['id'] = 'zone_sky_1_sacrifice'
        shop['goods'] = [] if R5_BOX in owned else [{'index': '0', 'itemId': R5_BOX, 'count': 1,
            'priceId': 'rogue_5_hp', 'priceCount': 5, 'origCost': 5, 'displayPriceChg': False, 'ban': 0}]
        shop.update(canBattle=False, showRefresh=False, refreshCnt=0, recycleGoods=[], recycleCount=0)
        shop['bank']['open'] = shop['bank']['canPut'] = shop['bank']['canWithdraw'] = False
        current['player']['pending'] = [{'type': 'BATTLE_SHOP', 'content': {
            'battleShop': shop, 'shop': shop, 'done': False, 'popReport': False}}]
        current['player']['state'] = 'PENDING'
        cache_shop(current, private, shop)
        _state(private)['boxShop'] = _location(current)
    else:
        return False
    return True


def handles(current, private):
    if _theme(current) not in ('rogue_4', 'rogue_5'):
        return False
    pending = current.get('player', {}).get('pending') or []
    return bool(pending and pending[0].get('type') == 'SCENE'
                and (private.get(STATE) or {}).get('scene') == (pending[0].get('content', {}).get('scene') or {}).get('id'))


def _start_battle(current, detail, private, stage_id, reward_id=None):
    cursor = current['player']['cursor']
    key = str(cursor['position']['x'] * 100 + cursor['position']['y'])
    node = current['map']['zones'][str(cursor['zone'])]['nodes'][key]
    if stage_id not in detail['stages']:
        raise ValueError('当前主题没有该特殊战斗')
    _state(private)['battle'] = {'zone': cursor['zone'], 'node': key,
                                  'stage': stage_id, 'reward': reward_id}
    node.update(type=262144 if stage_id == 'ro4_duel_b' else 1, stage=stage_id)
    _state(private).pop('scene', None)
    from .roguebattle import _prepare_battle_node
    _prepare_battle_node(current, detail, private, key, node, stage_id=stage_id)


def _enter_truth(current, detail, private):
    if str(HIDDEN_ZONE) in current['map']['zones'] or private.get('portal'):
        raise ValueError('已有未关闭的诡谲断章，未重复进入')
    origin = deepcopy(current['player']['cursor'])
    origin_key = str(origin['position']['x'] * 100 + origin['position']['y'])
    emergencies = [key for key in sorted(detail['stages']) if key.startswith('ro4_e_4_')]
    if len(emergencies) < 2:
        raise ValueError('诡谲断章缺少第四层紧急战斗')
    nodes = {
        str(y): {'pos': {'x': 0, 'y': y}, 'type': 2, 'stage': emergencies[y],
                 'next': [{'x': 1, 'y': 0}, {'x': 1, 'y': 1}], 'refresh': {'count': 0, 'cost': 0}} for y in (0, 1)
    }
    nodes.update({str(100 + y): {'pos': {'x': 1, 'y': y}, 'type': 32768,
        'next': [{'x': 2, 'y': 0}], 'refresh': {'count': 0, 'cost': 0}} for y in (0, 1)})
    nodes['200'] = {'pos': {'x': 2, 'y': 0}, 'type': 4, 'stage': 'ro4_t_7', 'next': [], 'refresh': {'count': 0, 'cost': 0}}
    current['map']['zones'][str(HIDDEN_ZONE)] = {'id': 'zone_portal_end_1', 'zoneType': 'SP', 'nodes': nodes, 'variation': []}
    private.setdefault('zoneLayouts', {})[str(HIDDEN_ZONE)] = {'version': 'ending45_truth_v1', 'entrance': '0', 'exit': '200'}
    private.setdefault('cleared', {})[str(HIDDEN_ZONE)] = []
    source_cleared = private['cleared'].setdefault(str(origin['zone']), [])
    if origin_key not in source_cleared:
        source_cleared.append(origin_key)
    private['portal'] = {'owner': STATE, 'origin': origin, 'zoneIndex': HIDDEN_ZONE}
    _state(private)['nodes'].update({f'{HIDDEN_ZONE}/{key}': 'time' for key in ('100', '101')})
    current['player'].update(cursor={'zone': HIDDEN_ZONE, 'position': None}, state='WAIT_MOVE', pending=[])
    _state(private).pop('scene', None)


def _open_selector(current, detail, config, private, choice, mode):
    candidates = (_candle_ticket_candidates(current, detail, config) if mode == 'CANDLE' else
                  _char_candidates(current, candle=mode in ('BORROW', 'CANDLE_EXPED'), config=config))
    if not candidates:
        raise ValueError('没有可选择的在队干员')
    state = _state(private)
    state['selector'] = {'choice': choice, 'mode': mode, 'scene': deepcopy(current['player']['pending'][0])}
    # Keep the underlying SCENE at pending[1] so native RoguelikeChoiceState invokes
    # PendingEventHandler.HandleWhenChoiceSelected instead of quitting to the map.
    current['player']['pending'].insert(0, {'type': 'EXPEDITION', 'content': {'expedition': {
        'type': 'GUIDED' if mode == 'GUIDED' else 'CANDLE', 'priceId': 'rogue_5_hp' if mode == 'CANDLE_EXPED' else None,
        'cost': 1 if mode == 'CANDLE_EXPED' else 0, '_choiceId': choice}, 'done': False, 'popReport': False}})


def select_choice(current, detail, config, private, choice, *, now, body=None):
    if not handles(current, private):
        return None
    config = _config(current, config)
    scene = current['player']['pending'][0]['content']['scene']
    if scene.get('choices', {}).get(choice) is not True:
        raise ValueError('该选项不属于当前结局场景')
    state = _state(private)
    prop = current['player']['property']
    if choice in ('choice_leave', 'choice_ro4_fin4_3', 'choice_ro4_fin5_3', 'choice_ro4_fin6_3', 'choice_ro5_market_33'):
        current['player']['pending'] = []
        state.pop('scene', None)
        return 'advance'
    follows = None
    if choice.startswith('choice_ro4_pick1_'):
        item = detail['choices'][choice]['displayData'].get('itemId')
        if item:
            _grant(current, detail, config, item, now)
    elif choice == 'choice_ro5_market_31':
        follows = ['choice_ro5_market_32', 'choice_ro5_market_33']
    elif choice == 'choice_ro5_market_32':
        if R5_DEVICE in _owned(current) or R5_SMALL in _owned(current):
            raise ValueError('不能重复获取追忆仪')
        hp = prop['hp']
        hp['max'] = max(1, hp['max'] - 5)
        hp['current'] = min(hp['current'], hp['max'])
        _grant(current, detail, config, R5_DEVICE, now)
    elif choice == 'choice_ro5_heaven3_1':
        if prop['gold'] < 30 or R5_INK in _owned(current):
            raise ValueError('获取隐蝶墨需要30源石锭且不能重复')
        prop['gold'] -= 30
        _grant(current, detail, config, R5_INK, now)
    elif choice == 'choice_ro5_portal1_2':
        from .roguejieyuan import enter_sky_zone
        state.pop('scene', None)
        current['player']['pending'] = []
        enter_sky_zone(current, detail, private)
        return 'stay'
    elif choice == 'choice_ro5_portal1_5':
        follows = ['choice_ro5_portal1_6', 'choice_leave']
    elif choice == 'choice_ro5_portal1_6':
        if R5_DEVICE not in _owned(current) or R5_SMALL in _owned(current):
            raise ValueError('录忆前置不满足')
        _start_battle(current, detail, private, 'ro5_b_8', R5_SMALL)
        return 'stay'
    elif choice == 'choice_ro4_fin3_1':
        _grant(current, detail, config, R4_PROPHECY, now)
    elif choice in ('choice_ro4_fin4_1', 'choice_ro4_fin5_1', 'choice_ro4_fin6_1'):
        branch = int(choice[-3])
        wish = next((entry for entry in _fragment_module(current)['fragments'].values()
                     if not entry.get('used') and entry['id'] == f'rogue_4_fragment_D_{branch + 16}'), None)
        if not wish or R4_KEY in _owned(current):
            raise ValueError('无终之钥缺少对应遗愿或已经铸造')
        wish['used'] = True
        _fragment_weights(current, config)
        _grant(current, detail, config, f'rogue_4_relic_final_{branch + 4}', now)
        _grant(current, detail, config, R4_KEY, now)
    elif choice == 'choice_ro4_fin1_1':
        for fragment in ('rogue_4_fragment_D_01', 'rogue_4_fragment_D_02'):
            grant_fragment(current, config, fragment, now)
    elif choice == 'choice_ro4_fin2_1':
        prop['population']['max'] += 3
    elif choice == 'choice_ro4_fin2_2':
        prop['hp']['current'] = min(prop['hp']['max'], prop['hp']['current'] + 6)
    elif choice == 'choice_ro4_fin2_3':
        _grant(current, detail, config, 'rogue_4_relic_final_3', now)
    elif choice == 'choice_ro4_fin2_4':
        prop['gold'] += 5
    elif choice == 'choice_ro4_nportal1_2':
        follows = ['choice_ro4_nportal1_4']
    elif choice == 'choice_ro4_nportal1_4':
        grant_fragment(current, config, 'rogue_4_fragment_I_1', now)
    elif choice == 'choice_ro4_sacrifice1_2':
        follows = ['choice_ro4_sacrifice1_9', 'choice_leave']
    elif choice == 'choice_ro4_sacrifice1_11':
        follows = ['choice_ro4_sacrifice1_12', 'choice_leave']
    elif choice in ('choice_ro4_sacrifice1_9', 'choice_ro4_sacrifice1_12'):
        target = R4_HORN if choice.endswith('_9') else R4_PETAL
        _grant(current, detail, config, target, now)
        if target == R4_PETAL:
            prop['gold'] = 0
    elif choice == 'choice_ro4_eportal1_1':
        _spend_ideas(current, config, 2)
        follows = ['choice_ro4_eportal1_3']
    elif choice == 'choice_ro4_eportal1_3':
        _enter_truth(current, detail, private)
        from .roguereliceffects import enter_sarkaz
        import random
        enter_sarkaz(current, detail, config, private, HIDDEN_ZONE, random.SystemRandom(), now)
        return 'stay'
    elif choice == 'choice_ro4_end2_1':
        _grant(current, detail, config, R4_TIME, now)
        _fragment_weights(current, config)
    elif choice == 'choice_ro4_end2_2':
        pass
    elif choice == 'choice_ro4_sala1_4':
        if R4_PETAL not in _owned(current):
            raise ValueError('缺少片瓣，未消费构想')
        _spend_ideas(current, config, 2)
        follows = ['choice_ro4_sala1_5']
    elif choice == 'choice_ro4_sala1_5':
        _start_battle(current, detail, private, 'ro4_duel_b', R4_KARMA)
        return 'stay'
    elif choice == 'choice_ro5_end2_1':
        troop = current['troop']
        candle = config['candle']['moduleConsts']['candleHolderBuffId']
        selected = [index for index, char in troop['chars'].items() if candle in (char.get('charBuff') or [])
                    and index not in troop.get('expedition', [])]
        if not selected:
            raise ValueError('没有可出战的伺烛客')
        state['candleFinal'] = selected
        for index in troop['chars']:
            if index not in selected and index not in troop.setdefault('expedition', []):
                troop['expedition'].append(index)
        follows = ['choice_ro5_end2_2']
    elif choice == 'choice_ro5_end2_2':
        current['player']['pending'] = []
        state.pop('scene', None)
        return 'advance'
    elif choice == 'choice_ro5_bosslokk_1':
        if candle_count(current, config) < 5 or not _progress(private, 'rogue_5', 2):
            raise ValueError('执棋需要五名真实伺烛客及长卷留痕解锁')
        follows = ['choice_ro5_bosslokk_2']
    elif choice == 'choice_ro5_bosslokk_2':
        _grant(current, detail, config, R5_CHESS, now)
    elif choice == 'choice_ro5_camp1_5':
        if R5_CHESS not in _owned(current) or R5_SCROLL in _owned(current):
            raise ValueError('分明需要忘生珍珑，且不能持有无墨长卷')
        _start_battle(current, detail, private, 'ro5_dv_5', R5_CLOUD)
        return 'stay'
    elif choice == 'choice_ro5_camp1_1':
        from .roguestash import open_stash
        _set_scene(current, detail, private, detail['choices'][choice]['nextSceneId'], ['choice_leave'])
        open_stash(current)
        return 'stay'
    elif choice in ('choice_ro5_camp1_3', 'choice_ro5_scout_3', 'choice_ro5_scout_4', 'choice_ro5_scout_5'):
        mode = {'choice_ro5_camp1_3': 'BORROW',
                'choice_ro5_scout_3': 'CANDLE_EXPED', 'choice_ro5_scout_4': 'GUIDED', 'choice_ro5_scout_5': 'GUIDED'}[choice]
        _open_selector(current, detail, config, private, choice, mode)
        return 'stay'
    elif choice == 'choice_ro5_camp1_4':
        prop['hp']['current'] = min(prop['hp']['max'], prop['hp']['current'] + 2)
    elif choice == 'choice_ro5_scout_1':
        from .rogueclassicspecial import start_expedition_selector
        start_expedition_selector(current, detail, private, choice)
        return 'stay'
    elif choice == 'choice_ro5_scout_2':
        prop['population']['max'] += 2
    elif choice == 'choice_ro5_end3_1':
        _activate_guided(current, private)
    else:
        raise ValueError('该结局选项没有已接入的真实效果')
    next_scene = detail['choices'][choice].get('nextSceneId')
    if next_scene:
        _set_scene(current, detail, private, next_scene, follows or ['choice_leave'])
        return 'stay'
    current['player']['pending'] = []
    state.pop('scene', None)
    return 'advance'


def selector_handles(current, private):
    queue = current['player'].get('pending') or []
    return bool(_theme(current) == 'rogue_5' and queue and queue[0]['type'] == 'EXPEDITION'
                and (private.get(STATE) or {}).get('selector'))


def choose_expedition(current, detail, config, private, body, *, now, user=None, characters=None):
    if not selector_handles(current, private):
        return False
    config = _config(current, config)
    selector = _state(private)['selector']
    leave = body.get('leave', False)
    if type(leave) not in (bool, int) or leave not in (0, 1):
        raise ValueError('选择取消参数无效')
    inst = body.get('choice')
    if leave or inst in (None, ''):
        queue = current['player']['pending']
        if len(queue) > 1 and queue[1].get('type') == 'SCENE':
            queue.pop(0)
        else:
            current['player']['pending'] = [selector['scene']]
        _state(private).pop('selector')
        return True
    mode = selector['mode']
    char = _char_candidates(current, candle=mode != 'GUIDED', config=config).get(inst)
    if char is None:
        raise ValueError('选择的干员不可用或已伺烛/已离队')
    candle = config['candle']['moduleConsts']['candleHolderBuffId']
    troop = current['troop']
    state = _state(private)
    if mode == 'GUIDED':
        if R5_BOX not in _owned(current) or R5_CLOUD in _owned(current):
            raise ValueError('入卷需要无封长盒，且不能持有云与漆')
        _grant(current, detail, config, R5_SCROLL, now)
        troop.setdefault('expedition', []).append(inst)
        troop.setdefault('expeditionDetails', {})[inst] = 'GUIDED'
        state.setdefault('guided', []).append(inst)
        if user is not None and characters is not None and char.get('upgradePhase', 0) < 1:
            source = next((owned for owned in user.get('troop', {}).get('chars', {}).values()
                           if owned.get('charId') == char.get('charId') and owned.get('evolvePhase', 0) >= 2), None)
            char_def = characters.get(char.get('charId'))
            if source and char_def:
                from .rogueengine import _set_recruit_training
                upgraded = deepcopy(char)
                limit = detail['detailConst']['charUpgradeTable']['1']
                _set_recruit_training(upgraded, source, char_def, characters, limit)
                upgraded.update(upgradePhase=1, upgradeLimited=False)
                state.setdefault('guidedTraining', {})[inst] = upgraded
    elif mode == 'BORROW':
        if state.get('borrowedCandle'):
            raise ValueError('司岁台免费燃烛本局已经使用')
        char['charBuff'] = list(dict.fromkeys([*(char.get('charBuff') or []), candle]))
        state['borrowedCandle'] = True
    elif mode == 'CANDLE':
        stored = current['inventory'].setdefault('stashedRecruit', [])
        matching = next((ticket for ticket in stored if ticket in detail.get('recruitTickets', {})
                         and str(char.get('profession', '')).upper() in detail['recruitTickets'][ticket].get('professionList', [])), None)
        if matching is None:
            raise ValueError('没有可为该职业燃烛的真实留存券')
        stored.remove(matching)
        char['charBuff'] = list(dict.fromkeys([*(char.get('charBuff') or []), candle]))
    elif mode == 'CANDLE_EXPED':
        hp = current['player']['property']['hp']
        if hp['current'] <= 1:
            raise ValueError('引烛需要1目标生命，不能使探索死亡')
        hp['current'] -= 1
        troop.setdefault('expedition', []).append(inst)
        troop.setdefault('expeditionDetails', {})[inst] = 'CANDLE'
        state.setdefault('candleExpeditions', {})[inst] = current['player']['cursor']['zone']
    else:
        raise ValueError('未知结局干员选择类型')
    choice = selector['choice']
    state.pop('selector')
    _set_scene(current, detail, private, detail['choices'][choice]['nextSceneId'], ['choice_leave'])
    return True


def return_candle_expeditions(current, config, private, zone):
    if _theme(current) != 'rogue_5':
        return
    config = _config(current, config)
    state = _state(private)
    candle = config['candle']['moduleConsts']['candleHolderBuffId']
    troop = current['troop']
    for inst, departed in list(state.get('candleExpeditions', {}).items()):
        if zone <= departed:
            continue
        char = troop['chars'].get(inst)
        if char:
            char['charBuff'] = list(dict.fromkeys([*(char.get('charBuff') or []), candle]))
            if not troop.get('hasExpeditionReturn') or not troop.get('expeditionReturn'):
                troop['expeditionReturn'] = {'charList': [], 'rewards': []}
            troop['expeditionReturn']['charList'].append({
                'instId': inst, 'isUpgrade': False, 'isCure': False, 'isCandle': True})
            troop['hasExpeditionReturn'] = True
        if inst in troop.get('expedition', []):
            troop['expedition'].remove(inst)
        troop.setdefault('expeditionDetails', {}).pop(inst, None)
        del state['candleExpeditions'][inst]


def _activate_guided(current, private):
    state = _state(private)
    guided = state.get('guided') or []
    if not guided or not set(guided).issubset(current['troop']['chars']):
        raise ValueError('没有真实入卷干员，未放行明灭顶最终战斗')
    troop = current['troop']
    for inst in troop['chars']:
        if inst in guided:
            training = state.get('guidedTraining', {}).get(inst)
            char = troop['chars'][inst]
            if training and char.get('upgradePhase', 0) < 1:
                # A later real upgrade or newly acquired char buff must never
                # be undone by a snapshot prepared at departure.
                preserved = {key: deepcopy(char[key]) for key in ('instId', 'type', 'charBuff') if key in char}
                char.update(deepcopy(training))
                char.update(preserved)
            if inst in troop.get('expedition', []):
                troop['expedition'].remove(inst)
            troop.setdefault('expeditionDetails', {}).pop(inst, None)
        else:
            if inst not in troop.setdefault('expedition', []):
                troop['expedition'].append(inst)
            troop.setdefault('expeditionDetails', {})[inst] = 'NON_GUIDED'
    state['guidedFinalReady'] = True


def buy_box(current, detail, config, private, index, *, now):
    if (_theme(current) != 'rogue_5' or not current['player']['cursor'].get('position')
            or _state(private).get('boxShop') != _location(current)):
        return None
    config = _config(current, config)
    from .rogueshop import current_shop, cache_shop
    shop = current_shop(current)
    if isinstance(index, list) and len(index) == 1:
        index = index[0]
    good = next((g for g in shop.get('goods', []) if g['index'] == str(index)), None)
    if not good or good['itemId'] != R5_BOX:
        raise ValueError('易与当前没有该商品')
    if good.get('_sold') or good.get('count') == 0:
        return {}
    hp = current['player']['property']['hp']
    if hp['current'] <= 5:
        raise ValueError('目标生命不足以支付无封长盒，未扣款')
    _grant(current, detail, config, R5_BOX, now)
    hp['current'] -= 5
    good.update(count=0, _sold=True)
    cache_shop(current, private, shop)
    return {}


def extension_target(current):
    owned, zone, theme = _owned(current), current['player']['cursor']['zone'], _theme(current)
    if theme == 'rogue_4':
        if zone >= 6 and R4_KEY in owned:
            return 8, 'ro4_b_8'
        if zone <= 5 and R4_KARMA in owned:
            return 7, 'ro4_b_7'
        if zone <= 5 and R4_TIME in owned:
            return 6, 'ro4_b_6'
    elif theme == 'rogue_5':
        if zone >= 6 and R5_SMALL in owned:
            return 8, 'ro5_b_10'
        if zone <= 5 and R5_SCROLL in owned:
            return 7, 'ro5_b_7'
        if zone <= 5 and R5_CLOUD in owned:
            return 6, 'ro5_b_6'
    return None


def enter_extension(current, detail, config, private, rng, *, now=0):
    target = extension_target(current)
    if target is None or target[0] == 8:
        return False  # Existing alternate-ending owner already handles VIII.
    zone, boss = target
    if str(zone) in current['map']['zones']:
        raise ValueError('结局区域已存在，未重新生成存量地图')
    if boss not in detail['stages'] or f'zone_{zone}' not in detail['zones']:
        raise ValueError('当前主题没有该结局层或首领定义')
    if _theme(current) == 'rogue_5':
        types = [32768, 4] if zone == 7 else [16, 4096, 1, 32768, 4]
    else:
        types = [4096, 16, 1, 4]
    ordinary = sorted(key for key in detail['stages'] if key.startswith(f'ro{_theme(current)[-1]}_n_6_'))
    nodes = {}
    for x, kind in enumerate(types):
        node = {'pos': {'x': x, 'y': 0}, 'type': kind,
                'next': [{'x': x + 1, 'y': 0}] if x + 1 < len(types) else [], 'refresh': {'count': 0, 'cost': 0}}
        if kind in (1, 4):
            if kind == 1 and not ordinary:
                raise ValueError('结局区域缺少第六层普通战斗')
            node['stage'] = boss if kind == 4 else rng.choice(ordinary)
        nodes[str(x * 100)] = node
    current['map']['zones'][str(zone)] = {'id': f'zone_{zone}', 'zoneType': 'NORMAL', 'nodes': nodes, 'variation': []}
    private.setdefault('zoneLayouts', {})[str(zone)] = {'version': 'ending45_extension_v1', 'entrance': '0', 'exit': str((len(types) - 1) * 100)}
    private.setdefault('cleared', {})[str(zone)] = []
    if _theme(current) == 'rogue_5' and zone == 7:
        _state(private).setdefault('nodes', {})[f'{zone}/0'] = 'guidedFinal'
    elif _theme(current) == 'rogue_5' and zone == 6:
        _state(private).setdefault('nodes', {})['6/300'] = 'candleFinal'
    current['player'].update(cursor={'zone': zone, 'position': None}, state='WAIT_MOVE', pending=[])
    return True


def duel_result(stats, decoded, active):
    """Same native duel result log as the shared GameMode, scoped to lotus."""
    if active.get('stageId') != 'ro4_duel_b' or active.get('nodeType') != 262144:
        return None
    from .battlelogs import extra_info
    outcomes = [tuple(map(int, match.groups())) for key, value in extra_info(stats).items()
                if value > 0 and (match := _DUEL_RESULT.fullmatch(key))]
    if len(outcomes) != 1:
        if decoded.get('giveUp') == 1 or decoded.get('interrupt') == 1:
            return {'group': None, 'win': False, 'characters': [], 'ending45': True}
        raise ValueError('轻舟共渡缺少唯一真实对手及胜败记录，未扣血或发结局物')
    group, outcome = outcomes[0]
    win = (outcome == 3 and decoded.get('completeState') in (2, 3)
           and decoded.get('giveUp') == 0 and decoded.get('interrupt') == 0)
    return {'group': group, 'win': win, 'characters': [], 'ending45': True}


def duel_rewards(current, detail, config, outcome, rng):
    if not outcome.get('win'):
        return []
    from .roguerewards import generate
    return generate(current, detail, 'ro4_duel_b', node_type=1, rng=rng, module_config=config)


def validate_preparation(current, private, stage_id):
    if _theme(current) == 'rogue_5' and stage_id == 'ro5_b_7' and not _state(private).get('guidedFinalReady'):
        raise ValueError('请先在大狩维天送回未入卷干员')


def validate_squad(current, private, stage_id, slots):
    if _theme(current) == 'rogue_5' and stage_id == 'ro5_b_6' and 'candleFinal' in _state(private):
        selected = _state(private)['candleFinal']
        if any(slot is not None and str(slot.get('charInstId')) not in selected for slot in slots):
            raise ValueError('谋岁者只能由伺烛客出战')
    if _theme(current) == 'rogue_5' and stage_id == 'ro5_b_7':
        guided = set(_state(private).get('guided') or [])
        if not guided or any(slot is not None and (not isinstance(slot, dict)
                or str(slot.get('charInstId')) not in guided) for slot in slots):
            raise ValueError('明灭顶最终战斗只允许真实入卷的干员')


def on_battle(current, detail, config, private, *, node_key, stage_id, success, now, stats=None):
    if _theme(current) not in ('rogue_4', 'rogue_5'):
        return
    config = _config(current, config)
    state = _state(private)
    if not success:
        return
    context = state.get('battle')
    zone = current['player']['cursor']['zone']
    if context and (context['zone'], context['node'], context['stage']) == (zone, node_key, stage_id):
        if not context.get('rewarded') and context.get('reward'):
            if stage_id == 'ro4_duel_b':
                from .battlelogs import extra_info
                outcomes = [tuple(map(int, match.groups())) for key, value in extra_info(stats).items()
                            if value > 0 and (match := _DUEL_RESULT.fullmatch(key))]
                if outcomes != [(3, 3)]:
                    return
            _grant(current, detail, config, context['reward'], now)
            context['rewarded'] = True
    expected = {'rogue_4': {'ro4_b_6': (6, R4_TIME, 3), 'ro4_b_7': (7, R4_KARMA, 4)},
                'rogue_5': {'ro5_b_6': (6, R5_CLOUD, 3), 'ro5_b_7': (7, R5_SCROLL, 4)}}
    row = expected.get(_theme(current), {}).get(stage_id)
    node = current.get('map', {}).get('zones', {}).get(str(zone), {}).get('nodes', {}).get(node_key) or {}
    if row and zone == row[0] and row[1] in _owned(current) and node.get('type') == 4 and node.get('stage') == stage_id:
        state['victory'] = {'zone': zone, 'node': node_key, 'stage': stage_id, 'ending': f'ro{_theme(current)[-1]}_ending_{row[2]}'}


def on_node_cleared(current, detail, config, private, node_key, *, now=0, rng=None):
    """'handled' means hidden return; 'terminal' means verified final victory."""
    if _theme(current) not in ('rogue_4', 'rogue_5'):
        return None
    state = _state(private)
    portal = private.get('portal') or {}
    zone = current['player']['cursor']['zone']
    if portal.get('owner') == STATE and zone == HIDDEN_ZONE and node_key == '200':
        if node_key not in private.get('cleared', {}).get(str(zone), []):
            return None
        # Clearing the actual final node completes one 诡谲断章, which
        # contributes one passed floor at settlement. Record only at the
        # successful return boundary, never on entry or battle failure.
        from .roguescoreledger import initialize as initialize_score_ledger
        initialize_score_ledger(current, private, complete=False)
        ledger = private['scoreLedger']
        ledger['extraFloors'] = ledger.get('extraFloors', 0) + 1
        current['player'].update(cursor=deepcopy(portal['origin']), state='WAIT_MOVE', pending=[])
        private.pop('portal')
        private['specialZoneTransition'] = True
        return 'handled'
    receipt = state.get('victory')
    if not receipt or (receipt['zone'], receipt['node']) != (zone, node_key):
        return None
    if receipt.get('settled'):
        return 'terminal' if private.get('routeComplete') else None
    node = current['map']['zones'][str(zone)]['nodes'][node_key]
    if (node.get('type') != 4 or node.get('stage') != receipt['stage']
            or receipt['ending'] not in detail['endings']):
        raise ValueError('结局胜利记录与当前首领或主题不匹配')
    if _theme(current) == 'rogue_5' and receipt['stage'] == 'ro5_b_6':
        troop = current['troop']
        if state.pop('candleFinal', None):
            troop['expedition'] = [index for index in troop['expedition'] if index in troop.get('expeditionDetails', {})]
    if _theme(current) == 'rogue_5' and receipt['stage'] == 'ro5_b_7':
        troop = current['troop']
        for inst, kind in list(troop.get('expeditionDetails', {}).items()):
            if kind == 'NON_GUIDED':
                if inst in troop.get('expedition', []):
                    troop['expedition'].remove(inst)
                del troop['expeditionDetails'][inst]
    higher = R4_KEY if _theme(current) == 'rogue_4' else R5_SMALL
    if higher in _owned(current):
        return 'continue'
    current['player'].update(toEnding=receipt['ending'], chgEnding=True)
    private['routeComplete'] = True
    receipt['settled'] = True
    return 'terminal'
