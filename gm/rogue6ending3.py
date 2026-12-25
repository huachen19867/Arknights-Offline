"""Black-flow Tree Sea third-ending route using current topic-table data.

The native table supplies the source relic, three STORY scenes, the three
chimera features, and ``ro6_b_6``. The VI-floor topology is not published in
the local map archive, so this module uses a small, explicit linear offline
route: entrance -> tuning STORY -> final battle. It does not claim that this
layout reproduces the official procedural generator.
"""
from copy import deepcopy


BEACON = 'rogue_6_relic_final_3'
SUN_CONTRACT = 'rogue_6_relic_final_8'
LIGHT = 'rogue_6_relic_final_5'
FINAL_BOSS = 'ro6_b_6'
ENDING = 'ro6_ending_3'
STORY = 32768
ENTRANCE = 268435456
BOSS = 4
FEATURES_KEY = 'rogue6Features'
ROUTE_KEY = 'ending3Route'
PRELUDE_KEY = 'ending3PreludeNodes'

_WEAKEN = {
    'choice_ro6_end3_3': ('rogue_6_relic_final_4', 'rogue_6_chimera_weaken_1'),
    'choice_ro6_end3_4': ('rogue_6_relic_cargo_13', 'rogue_6_chimera_weaken_1'),
    'choice_ro6_end3_6': ('rogue_6_relic_final_6', 'rogue_6_chimera_weaken_3'),
    'choice_ro6_end3_7': ('rogue_6_relic_cargo_13', 'rogue_6_chimera_weaken_3'),
    'choice_ro6_end3_9': ('rogue_6_relic_final_5', 'rogue_6_chimera_weaken_2'),
    'choice_ro6_end3_10': ('rogue_6_relic_cargo_13', 'rogue_6_chimera_weaken_2'),
}
_QUESTION_CHOICES = {
    1: ('choice_ro6_end3_3', 'choice_ro6_end3_4', 'choice_ro6_end3_5'),
    2: ('choice_ro6_end3_6', 'choice_ro6_end3_7', 'choice_ro6_end3_8'),
    3: ('choice_ro6_end3_9', 'choice_ro6_end3_10', 'choice_ro6_end3_11'),
}
_SCENES = {
    'scene_ro6_end3_enter', 'scene_ro6_end3_1', 'scene_ro6_end3_2',
    'scene_ro6_end3_3', 'scene_ro6_end3_4', 'scene_ro6_end3_5',
}


def _owned(current, item_id):
    return [(inst, row) for inst, row in
            (current.get('inventory', {}).get('relic') or {}).items()
            if isinstance(row, dict) and row.get('id') == item_id
            and not row.get('used')]


def _has(current, item_id):
    return bool(_owned(current, item_id))


def eligible(current):
    return ((current.get('game') or {}).get('theme') == 'rogue_6'
            and _has(current, BEACON) and not _has(current, SUN_CONTRACT))


def place_preparation_battle(current, private, nodes, entrance, exits, zone, rng):
    """Use the table's end-3 trigger to place one marked ISW-NO battle.

    The topic table binds ``ro6_t_12`` to one normal-battle node in zones
    III–V when the beacon is held and the light relic is absent.
    """
    if (zone not in (3, 4, 5) or not eligible(current)
            or _has(current, LIGHT)):
        return None
    entrance_key = str(entrance['x'] * 100 + entrance['y'])
    candidates = [key for key, node in nodes.items()
                  if key != entrance_key and key not in set(exits or ())
                  and node.get('type') == 1
                  and node.get('stage', '').startswith(f'ro6_n_{zone}_')]
    if not candidates:
        return None
    key = rng.choice(sorted(candidates))
    nodes[key]['stage'] = 'ro6_t_12'
    nodes[key]['attach'] = ['rogue_6_bubble_04']
    private.setdefault(PRELUDE_KEY, {})[str(zone)] = key
    return key


def add_preparation_reward(current, detail, private, active, rewards):
    """Offer the table-backed light relic only after a winning marked battle."""
    if (active.get('stageId') != 'ro6_t_12'
            or str(active.get('node')) != (private.get(PRELUDE_KEY) or {}).get(
                str(active.get('zone')))
            or _has(current, LIGHT)):
        return False
    if LIGHT not in (detail.get('items') or {}) or LIGHT not in (detail.get('relics') or {}):
        raise ValueError('光明之末缺少当前主题收藏品定义')
    indices = [int(row['index']) for row in rewards
               if isinstance(row.get('index'), str) and row['index'].isdigit()]
    rewards.append({'index': str(max(indices, default=-1) + 1),
                    'items': [{'sub': 0, 'id': LIGHT, 'count': 1}],
                    'done': False, 'exDrop': True, 'exDropSrc': 'TREASURE'})
    private.setdefault('ending3PreludeWon', []).append(
        f"{active.get('zone')}/{active.get('node')}")
    return True


def should_enter_zone6(current, private, zone, node_key):
    layout = (private.get('zoneLayouts') or {}).get('5') or {}
    exits = layout.get('exits') or ([layout['exit']] if layout.get('exit') else [])
    return zone == 5 and eligible(current) and str(node_key) in set(exits)


def enter_zone6(current, detail, private, *, now=0, module_config=None, rng=None):
    """Create the native zone_6 map and its table-backed boss battle node."""
    if current.get('game', {}).get('theme') != 'rogue_6' or not eligible(current):
        raise ValueError('第三结局缺少有效怦然信标或与第四结局道具冲突')
    if ('zone_6' not in (detail.get('zones') or {})
            or FINAL_BOSS not in (detail.get('stages') or {})
            or ENDING not in (detail.get('endings') or {})):
        raise ValueError('当前主题表缺少第三结局区域、首领或结局定义')
    required_scenes = _SCENES
    if any(scene not in (detail.get('choiceScenes') or {}) for scene in required_scenes):
        raise ValueError('调谐仪式缺少当前主题表场景，未进入第六层')

    start_key, ritual_key, boss_key = '303', '403', '503'
    start_pos, ritual_pos, boss_pos = ({'x': 3, 'y': 3}, {'x': 4, 'y': 3},
                                       {'x': 5, 'y': 3})
    nodes = {
        start_key: {'pos': start_pos, 'next': [ritual_pos], 'type': ENTRANCE,
                    'refresh': {'count': 0, 'cost': 0}, 'visibility': 0},
        ritual_key: {'pos': ritual_pos, 'next': [boss_pos], 'type': STORY,
                     'refresh': {'count': 0, 'cost': 0}, 'visibility': 0,
                     'attach': ['rogue_6_bubble_05']},
        boss_key: {'pos': boss_pos, 'next': [], 'type': BOSS,
                   'stage': FINAL_BOSS, 'refresh': {'count': 0, 'cost': 0},
                   'visibility': 2},
    }
    current.setdefault('map', {}).setdefault('zones', {})['6'] = {
        'id': 'zone_6', 'nodes': nodes, 'variation': [], 'zoneType': 'NORMAL'}
    grid = current.setdefault('module', {}).setdefault('gridZone', {})
    grid.setdefault('zones', {})['zone_6'] = {'nodes': {
        start_key: {'content': {'savage': None, 'shop': None}, 'state': 2, 'show': True},
        ritual_key: {'content': {'savage': None, 'shop': None}, 'state': 0, 'show': True},
        boss_key: {'content': {'savage': None, 'shop': None}, 'state': 0, 'show': True},
    }}
    from .roguepursuit import initial_steps
    grid['stepRemain'] = initial_steps(private, 6)
    grid['needConfirmStepZero'] = False
    current['player']['cursor'] = {'zone': 6, 'position': dict(start_pos)}
    current['player']['state'] = 'WAIT_MOVE'
    private.setdefault('zoneLayouts', {})['6'] = {
        'version': 'ending3_linear_v1', 'entrance': start_key, 'exit': boss_key,
        'exits': [boss_key], 'templateId': None}
    private.setdefault('cleared', {})['6'] = [start_key]
    private[ROUTE_KEY] = {'version': 1, 'zone': 6, 'ritualNode': ritual_key,
                          'bossNode': boss_key, 'bossWon': False}
    private['routeComplete'] = False
    from .roguebattle import _record_cursor
    _record_cursor(current)
    from .rogueexploration import initialize_visibility
    initialize_visibility(current, private, detail=detail,
                          config=module_config)


def handles(current, private):
    route = private.get(ROUTE_KEY) if isinstance(private, dict) else None
    queue = (current.get('player') or {}).get('pending') or []
    if (not isinstance(route, dict) or route.get('zone') != 6 or not queue
            or queue[0].get('type') != 'SCENE'):
        return False
    scene = ((queue[0].get('content') or {}).get('scene') or {})
    position = current.get('player', {}).get('cursor', {}).get('position')
    return (scene.get('id') in _SCENES and isinstance(position, dict)
            and current.get('player', {}).get('cursor', {}).get('zone') == 6
            and str(position.get('x', -1) * 100 + position.get('y', -1))
                == route.get('ritualNode'))


def _scene(detail, scene_id, choice_ids, enabled=None):
    if scene_id not in (detail.get('choiceScenes') or {}):
        raise ValueError('调谐仪式缺少真实场景: ' + scene_id)
    if any(choice != 'choice_leave' and choice not in (detail.get('choices') or {})
           for choice in choice_ids):
        raise ValueError('调谐仪式缺少真实选项')
    choices = {choice: True for choice in choice_ids}
    if enabled:
        choices.update(enabled)
    return {'type': 'SCENE', 'content': {
        'scene': {'id': scene_id, 'choices': choices,
                  'choiceAdditional': {choice: {'rewards': [], 'costs': []}
                                       for choice in choices}},
        'popReport': False, 'done': False}}


def open_node(current, detail, private, node):
    route = private.get(ROUTE_KEY) if isinstance(private, dict) else None
    cursor = current.get('player', {}).get('cursor') or {}
    key = str(node['pos']['x'] * 100 + node['pos']['y'])
    if (not isinstance(route, dict) or cursor.get('zone') != 6
            or key != route.get('ritualNode') or cursor.get('position') != node.get('pos')
            or node.get('type') != STORY):
        return False
    pending = _scene(
        detail, 'scene_ro6_end3_enter', ('choice_ro6_end3_1', 'choice_ro6_end3_2'),
        {'choice_ro6_end3_1': any(_has(current, iid) for iid in
                                  ('rogue_6_relic_final_4', 'rogue_6_relic_final_5',
                                   'rogue_6_relic_final_6', 'rogue_6_relic_cargo_13'))})
    private['ending3Pending'] = {'node': key, 'sceneId': 'scene_ro6_end3_enter',
                                 'step': 0}
    current['player']['pending'] = [pending]
    current['player']['state'] = 'PENDING'
    current['module']['gridZone']['zones']['zone_6']['nodes'][key]['state'] = 1
    return True


def _question_state(current, step):
    ids = _QUESTION_CHOICES[step]
    enabled = {}
    for choice in ids:
        required = _WEAKEN.get(choice)
        enabled[choice] = required is None or _has(current, required[0])
    return ids, enabled


def _select_choice_staged(current, detail, private, choice):
    if not handles(current, private):
        raise ValueError('当前不是第三结局调谐仪式')
    state = private.get('ending3Pending')
    scene = ((current['player']['pending'][0].get('content') or {}).get('scene') or {})
    if not isinstance(state, dict) or state.get('sceneId') != scene.get('id'):
        raise ValueError('调谐仪式状态与当前场景不一致')
    if not isinstance(choice, str) or scene.get('choices', {}).get(choice) is not True:
        raise ValueError('调谐仪式选项不可用')
    if choice == 'choice_leave':
        if scene.get('id') not in ('scene_ro6_end3_2', 'scene_ro6_end3_5'):
            raise ValueError('当前调谐仪式阶段不能直接离开')
        current['player']['pending'].pop(0)
        current['player']['state'] = 'WAIT_MOVE'
        private.pop('ending3Pending', None)
        return 'advance'
    if choice == 'choice_ro6_end3_1':
        next_scene = detail['choices'][choice]['nextSceneId']
        ids, enabled = _question_state(current, 1)
        pending = _scene(detail, next_scene, ids, enabled)
        state.update(sceneId=next_scene, step=1)
        current['player']['pending'][0] = pending
        return 'stay'
    if choice == 'choice_ro6_end3_2':
        next_scene = detail['choices'][choice]['nextSceneId']
        pending = _scene(detail, next_scene, ('choice_leave',))
        state.update(sceneId=next_scene, step='leave')
        current['player']['pending'][0] = pending
        return 'stay'

    step = state.get('step')
    ids = _QUESTION_CHOICES.get(step)
    if not ids or choice not in ids:
        raise ValueError('调谐仪式问题顺序无效')
    required = _WEAKEN.get(choice)
    feature_id = None
    if required:
        item_id, feature_id = required
        instances = _owned(current, item_id)
        if not instances:
            raise ValueError('调谐仪式所需藏品已不存在')
        if feature_id not in (detail.get('relics') or {}):
            raise ValueError('调谐仪式缺少真实首领削弱定义')

    next_scene = detail['choices'][choice].get('nextSceneId')
    if not isinstance(next_scene, str) or next_scene not in detail.get('choiceScenes', {}):
        raise ValueError('调谐仪式后续场景缺失')
    if required:
        inst, item = instances[0]
        if int(item.get('count', 1)) > 1:
            item['count'] -= 1
        else:
            del current['inventory']['relic'][inst]
        private.setdefault(FEATURES_KEY, {})[feature_id] = True
    # The same source key can pay for several questions. Compute the next
    # page after payment so its enabled choices reflect the remaining stock.
    if step == 1:
        next_ids, enabled = _question_state(current, 2)
        state.update(sceneId=next_scene, step=2)
    elif step == 2:
        next_ids, enabled = _question_state(current, 3)
        state.update(sceneId=next_scene, step=3)
    else:
        next_ids, enabled = ('choice_leave',), None
        state.update(sceneId=next_scene, step='leave')
    pending = _scene(detail, next_scene, next_ids, enabled)
    current['player']['pending'][0] = pending
    return 'stay'


def select_choice(current, detail, private, choice):
    """Apply an event choice atomically; invalid table data must not spend relics."""
    staged_current = deepcopy(current)
    staged_private = deepcopy(private)
    outcome = _select_choice_staged(staged_current, detail, staged_private, choice)
    current.clear()
    current.update(staged_current)
    private.clear()
    private.update(staged_private)
    return outcome


def finish_event(current, private):
    if not handles(current, private):
        raise ValueError('当前不是第三结局调谐仪式')
    state = private.get('ending3Pending') or {}
    scene = ((current['player']['pending'][0].get('content') or {}).get('scene') or {})
    if (state.get('sceneId') not in ('scene_ro6_end3_2', 'scene_ro6_end3_5')
            or scene.get('id') not in ('scene_ro6_end3_2', 'scene_ro6_end3_5')):
        raise ValueError('调谐仪式仍有待选择的选项，不能跳过')
    current['player']['pending'].pop(0)
    current['player']['state'] = 'WAIT_MOVE'
    private.pop('ending3Pending', None)
    return 'advance'


def battle_buffs(detail, private, stage_id):
    if stage_id != FINAL_BOSS:
        return []
    feature_state = private.get(FEATURES_KEY) or {}
    relics = detail.get('relics') or {}
    buffs = []
    for feature_id in ('rogue_6_chimera_weaken_1', 'rogue_6_chimera_weaken_2',
                       'rogue_6_chimera_weaken_3'):
        if feature_state.get(feature_id) is True:
            buffs.extend(deepcopy((relics.get(feature_id) or {}).get('buffs') or []))
    return buffs


def on_battle(current, private, *, node_key, stage_id, success):
    route = private.get(ROUTE_KEY) if isinstance(private, dict) else None
    if not isinstance(route, dict) or stage_id != FINAL_BOSS:
        return False
    if route.get('bossNode') != node_key or current['player']['cursor'].get('zone') != 6:
        raise ValueError('第三结局战斗与第六层首领节点不匹配')
    route['bossWon'] = success is True
    return True


def after_node_cleared(current, detail, private, node_key):
    route = private.get(ROUTE_KEY) if isinstance(private, dict) else None
    if ((current.get('game') or {}).get('theme') != 'rogue_6'
            or current.get('player', {}).get('cursor', {}).get('zone') != 6
            or not isinstance(route, dict) or route.get('bossNode') != node_key):
        return False
    won = route.get('bossWon') is True
    private.pop(ROUTE_KEY, None)
    private.pop('ending3Pending', None)
    if not won:
        return False
    if ENDING not in (detail.get('endings') or {}):
        raise ValueError('第三结局编号不在当前主题定义中')
    current['player']['toEnding'] = ENDING
    current['player']['chgEnding'] = True
    private['routeComplete'] = True
    return True
