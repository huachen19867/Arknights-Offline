"""Table-backed fourth-ending side scenes for the Black-flow Tree Sea.

This module handles the native cartography and surgery-altar scenes and
classifies the explorer's Gray Pit outcome. It deliberately does not create
the explorer-death FEATURE: the known RLV2_BATTLE_EVENT_SIMPLE payload is a
server-to-client notification, and no trusted HTTP death input is connected.
"""
from copy import deepcopy

from .rogue6ending4 import (
    BLUEPRINT,
    FINAL_BOSS,
    HARD_BOSS,
    ROUTE_KEY,
    SUN_CONTRACT,
    _sun_contract_skill_triggered,
)

DEAD_FIRST = 'rogue_6_feature_adventurer_dead_1'
DEAD_SECOND = 'rogue_6_feature_adventurer_dead_2'
REVIVE_RELIC = 'rogue_6_relic_final_9'
REVIVE_STATE = 'ending4ReviveEvent'
CARTOGRAPHY_STATE = 'ending4CartographyEvent'
CARTOGRAPHY_VISITED = 'ending4CartographyVisited'
FEATURES_KEY = 'rogue6Features'

CARTOGRAPHY_ENTER = 'scene_ro6_end5_enter'
CARTOGRAPHY_RESULT = 'scene_ro6_end5_2'
CARTOGRAPHY_SKIP_RESULT = 'scene_ro6_end5_3'
CARTOGRAPHY_CHOICE = 'choice_ro6_end5_3'
CARTOGRAPHY_SKIP = 'choice_ro6_end5_5'
CARTOGRAPHY_DONE = 'choice_ro6_end5_4'

REVIVE_ENTER = 'scene_ro6_revive_enter'
REVIVE_SUCCESS = 'scene_ro6_revive_1'
REVIVE_RESCUE = 'scene_ro6_revive_2'
REVIVE_CHOICE = 'choice_ro6_revive_1'
RESCUE_CHOICE = 'choice_ro6_revive_3'
REVIVE_DONE = 'choice_ro6_revive_2'


def _has(current, item_id):
    return any(isinstance(row, dict) and row.get('id') == item_id
               for row in (current.get('inventory', {}).get('relic') or {}).values())


def _features(private):
    features = private.get(FEATURES_KEY) if isinstance(private, dict) else None
    return features if isinstance(features, dict) else {}


def _route(current, private):
    route = private.get(ROUTE_KEY) if isinstance(private, dict) else None
    if ((current.get('game') or {}).get('theme') != 'rogue_6'
            or not isinstance(route, dict) or route.get('zone') != 7
            or current.get('player', {}).get('cursor', {}).get('zone') != 7):
        return None
    return route


def _gray_pit_context(current, private):
    """Return the native final-area or compatibility-island Gray Pit state."""
    route = _route(current, private)
    if route is not None:
        return route
    cursor = (current.get('player') or {}).get('cursor') or {}
    if cursor.get('zone') not in range(3, 7):
        return None
    from .rogue6sunpath import state_for
    state = state_for(private, cursor.get('zone'))
    position = cursor.get('position')
    if not isinstance(state, dict) or not isinstance(position, dict):
        return None
    key = str(position.get('x', -1) * 100 + position.get('y', -1))
    return state if key in state.get('nodeKeys', []) else None


def _scene(detail, scene_id, choices, additional=None):
    if scene_id not in (detail.get('choiceScenes') or {}):
        raise ValueError('第四结局缺少当前主题场景: ' + scene_id)
    if any(choice not in (detail.get('choices') or {}) for choice in choices):
        raise ValueError('第四结局缺少当前主题选项')
    extras = {choice: {'rewards': [], 'costs': []} for choice in choices}
    extras.update(additional or {})
    return {'type': 'SCENE', 'content': {
        'scene': {'id': scene_id,
                  'choices': {choice: True for choice in choices},
                  'choiceAdditional': extras},
        'popReport': False, 'done': False}}


def classify_gray_pit_outcome(current, private, *, success, stats=None):
    """Return survived/dead/unknown from positive evidence only.

    Survival is the table-backed force-end explorer skill already consumed by
    ``rogue6ending4.on_battle``. Death is recognized only when an upstream,
    trusted source has already placed the first-death FEATURE in private run
    state. Missing skill counters never imply death.
    """
    route = _gray_pit_context(current, private)
    if (route is None or route.get('grayPitWon') is not True or success is not True):
        return 'unknown'
    survived = _sun_contract_skill_triggered(stats)
    features = _features(private)
    died = (features.get(DEAD_FIRST) is True
            and features.get(DEAD_SECOND) is not True)
    if survived == died:
        return 'unknown'
    return 'survived' if survived else 'dead'


def stage_revival_scene(current, detail, private):
    """Stage the one-time altar scene only for an existing death FEATURE.

    No battle-win, missing-stat, or client notification is converted into the
    FEATURE. A caller must provide the already-established private run state.
    """
    if not isinstance(private, dict):
        return False
    route = _gray_pit_context(current, private)
    if (route is None or route.get('grayPitWon') is not True
            or route.get('sunContractSkillTriggered') is True
            or _has(current, SUN_CONTRACT)
            or _features(private).get(DEAD_FIRST) is not True
            or _features(private).get(DEAD_SECOND) is True):
        return False
    state = private.get(REVIVE_STATE)
    if isinstance(state, dict) and state.get('used') is True:
        return False
    pending = current.get('player', {}).get('pending') or []
    if pending:
        return False

    item = (detail.get('items') or {}).get(REVIVE_RELIC)
    relic = (detail.get('relics') or {}).get(REVIVE_RELIC)
    if not item or not relic:
        raise ValueError('手术祭坛缺少破碎噩兆定义')
    cost = _immediate_cost(relic)
    if cost != (DEAD_FIRST, 1) or not _enables_hidden_group(relic, 'shadvr2'):
        raise ValueError('破碎噩兆缺少真实的一次性复活效果')
    required_scenes = (REVIVE_ENTER, REVIVE_SUCCESS, REVIVE_RESCUE)
    required_choices = (REVIVE_CHOICE, RESCUE_CHOICE, REVIVE_DONE)
    if (any(s not in (detail.get('choiceScenes') or {}) for s in required_scenes)
            or any(c not in (detail.get('choices') or {}) for c in required_choices)):
        raise ValueError('手术祭坛缺少真实场景或选项')

    maximum = current.get('player', {}).get('property', {}).get('hp', {}).get('max')
    current_hp = current.get('player', {}).get('property', {}).get('hp', {}).get('current')
    hp_item = (detail.get('items') or {}).get('rogue_6_hpmax')
    can_pay = (type(maximum) is int and maximum >= 2
               and type(current_hp) is int and current_hp > 0
               and not _has(current, REVIVE_RELIC) and isinstance(hp_item, dict))
    choice_ids = [RESCUE_CHOICE]
    additional = {}
    if can_pay:
        choice_ids.insert(0, REVIVE_CHOICE)
        additional[REVIVE_CHOICE] = {
            'rewards': [{'id': REVIVE_RELIC, 'type': 'ITEM'}],
            'costs': [{'id': 'rogue_6_hpmax', 'instId': '',
                       'type': hp_item.get('type')}]}
    pending_scene = _scene(detail, REVIVE_ENTER, choice_ids, additional)
    current['player']['pending'] = [pending_scene]
    current['player']['state'] = 'PENDING'
    private[REVIVE_STATE] = {'version': 1, 'used': False,
                             'sceneId': REVIVE_ENTER,
                             'source': DEAD_FIRST}
    return True


def _immediate_cost(relic):
    for buff in relic.get('buffs', []):
        if not isinstance(buff, dict) or buff.get('key') != 'immediate_cost':
            continue
        board = {row.get('key'): row for row in buff.get('blackboard', [])
                 if isinstance(row, dict)}
        item_id = (board.get('id') or {}).get('valueStr')
        count = (board.get('count') or {}).get('value')
        if type(count) is int or (type(count) is float and count.is_integer()):
            return item_id, int(count)
    return None


def _enables_hidden_group(relic, group_id):
    return any(
        isinstance(buff, dict) and buff.get('key') == 'level_hidden_group_enable'
        and any(isinstance(row, dict) and row.get('key') == 'key'
                and row.get('valueStr') == group_id
                for row in buff.get('blackboard', []))
        for buff in relic.get('buffs', []))


def select_revival_choice(current, detail, private, choice_id, *, now=0):
    state = private.get(REVIVE_STATE) if isinstance(private, dict) else None
    queue = current.get('player', {}).get('pending') or []
    scene = ((queue[0].get('content') or {}).get('scene') or {}) if queue else {}
    if (not isinstance(state, dict) or state.get('used') is True
            or scene.get('id') != REVIVE_ENTER
            or scene.get('choices', {}).get(choice_id) is not True):
        raise ValueError('当前没有可结算的手术祭坛选项')
    if choice_id == RESCUE_CHOICE:
        if REVIVE_RESCUE not in (detail.get('choiceScenes') or {}):
            raise ValueError('手术祭坛缺少呼唤救援结果场景')
        result = {'type': 'SCENE', 'content': {
            'scene': {'id': REVIVE_RESCUE, 'choices': {},
                      'choiceAdditional': {}},
            'popReport': False, 'done': False}}
        state['used'] = True
        state['sceneId'] = REVIVE_RESCUE
        current['player']['pending'][0] = result
        return 'stay'
    if choice_id != REVIVE_CHOICE:
        raise ValueError('手术祭坛选项不匹配')

    features = _features(private)
    if features.get(DEAD_FIRST) is not True or features.get(DEAD_SECOND) is True:
        raise ValueError('缺少可消费的首次死亡特征，未复活探险者')
    hp = current.get('player', {}).get('property', {}).get('hp') or {}
    old_max, old_current = hp.get('max'), hp.get('current')
    if (type(old_max) is not int or old_max < 2
            or type(old_current) is not int or old_current <= 0
            or _has(current, REVIVE_RELIC)):
        raise ValueError('手术祭坛代价或奖励状态无效')

    relic = (detail.get('relics') or {}).get(REVIVE_RELIC)
    item = (detail.get('items') or {}).get(REVIVE_RELIC)
    if (not relic or not item or _immediate_cost(relic) != (DEAD_FIRST, 1)
            or not _enables_hidden_group(relic, 'shadvr2')):
        raise ValueError('破碎噩兆缺少主题表的一次性复活效果')

    staged_current, staged_private = deepcopy(current), deepcopy(private)
    staged_hp = staged_current['player']['property']['hp']
    # The native choice says to lose half of the target-life cap. Rounding the
    # loss upward matches the game's existing half-life event-cost convention.
    lost = (old_max + 1) // 2
    staged_hp['max'] = old_max - lost
    staged_hp['current'] = min(old_current, staged_hp['max'])
    from .rogueengine import add_relic
    add_relic(staged_current, detail, REVIVE_RELIC, now)
    staged_private[FEATURES_KEY].pop(DEAD_FIRST, None)
    staged_private[REVIVE_STATE]['used'] = True
    staged_private[REVIVE_STATE]['sceneId'] = REVIVE_SUCCESS
    staged_current['player']['pending'][0] = _scene(
        detail, REVIVE_SUCCESS, [REVIVE_DONE])
    current.clear()
    current.update(staged_current)
    private.clear()
    private.update(staged_private)
    return 'stay'


def finish_revival_scene(current, private, choice_id):
    state = private.get(REVIVE_STATE) if isinstance(private, dict) else None
    queue = current.get('player', {}).get('pending') or []
    scene = ((queue[0].get('content') or {}).get('scene') or {}) if queue else {}
    valid_result = (
        (scene.get('id') == REVIVE_SUCCESS
         and choice_id == REVIVE_DONE
         and scene.get('choices', {}).get(choice_id) is True)
        or (scene.get('id') == REVIVE_RESCUE and choice_id is None
            and scene.get('choices') == {}))
    if (not isinstance(state, dict) or state.get('used') is not True
            or not valid_result):
        raise ValueError('手术祭坛结果场景无效')
    current['player']['pending'].pop(0)
    current['player']['state'] = 'WAIT_MOVE'
    return 'advance'


def _blueprint_stage(detail):
    relic = (detail.get('relics') or {}).get(BLUEPRINT) or {}
    for buff in relic.get('buffs', []):
        if not isinstance(buff, dict) or buff.get('key') != 'change_stage':
            continue
        board = {row.get('key'): row.get('valueStr')
                 for row in buff.get('blackboard', []) if isinstance(row, dict)}
        if board.get('from') == FINAL_BOSS and board.get('to') == HARD_BOSS:
            return HARD_BOSS
    raise ValueError('生命蓝图缺少真实熄日困难关卡替换定义')


def open_cartography_node(current, detail, private, node):
    """Open the table-defined blueprint choice on its generated event node."""
    if not isinstance(node, dict) or not isinstance(node.get('pos'), dict):
        return False
    cursor = current.get('player', {}).get('cursor') or {}
    zone = cursor.get('zone')
    route = _route(current, private)
    if zone == 7:
        context = route
    else:
        from .rogue6sunpath import state_for
        context = state_for(private, zone)
    if (context is None or private.get('routeComplete') is True
            or private.get(CARTOGRAPHY_VISITED) is True
            or cursor.get('position') != node.get('pos')
            or node.get('type') != 32 or node.get('stage') is not None):
        return False
    key = str(node.get('pos', {}).get('x', -1) * 100
              + node.get('pos', {}).get('y', -1))
    actual = (((current.get('map') or {}).get('zones') or {}).get(str(zone)) or {}).get(
        'nodes', {}).get(key)
    if actual != node:
        return False
    if zone != 7 and key != context.get('cartographyNode'):
        return False
    if current.get('player', {}).get('pending'):
        return False
    choice = (detail.get('choices') or {}).get(CARTOGRAPHY_CHOICE) or {}
    if (choice.get('nextSceneId') != CARTOGRAPHY_RESULT
            or (choice.get('displayData') or {}).get('itemId') != BLUEPRINT
            or CARTOGRAPHY_ENTER not in (detail.get('choiceScenes') or {})
            or BLUEPRINT not in (detail.get('relics') or {})
            or BLUEPRINT not in (detail.get('items') or {})):
        raise ValueError('制图桌缺少生命蓝图的真实场景定义')
    skip = (detail.get('choices') or {}).get(CARTOGRAPHY_SKIP) or {}
    if (skip.get('nextSceneId') != CARTOGRAPHY_SKIP_RESULT
            or CARTOGRAPHY_SKIP_RESULT not in (detail.get('choiceScenes') or {})):
        raise ValueError('制图桌缺少真实的离开结果场景')
    _blueprint_stage(detail)
    if route is not None:
        _boss_node(current, route, private)
    choices = [CARTOGRAPHY_CHOICE, CARTOGRAPHY_SKIP]
    if _has(current, BLUEPRINT):
        choices.remove(CARTOGRAPHY_CHOICE)
    pending = _scene(detail, CARTOGRAPHY_ENTER, choices)
    if CARTOGRAPHY_CHOICE in choices:
        pending['content']['scene']['choiceAdditional'][CARTOGRAPHY_CHOICE] = {
            'rewards': [{'id': BLUEPRINT, 'type': 'ITEM'}], 'costs': []}
    current['player']['pending'] = [pending]
    current['player']['state'] = 'PENDING'
    grid_node = (((current.get('module') or {}).get('gridZone') or {}).get(
        'zones', {}).get(f'zone_{zone}', {}).get('nodes', {}).get(key))
    if isinstance(grid_node, dict):
        grid_node['state'] = 1
    private[CARTOGRAPHY_STATE] = {'version': 1, 'node': key,
                                  'sceneId': CARTOGRAPHY_ENTER}
    return True


def _boss_node(current, route, private=None):
    key = route.get('bossNode')
    node = (((current.get('map') or {}).get('zones') or {}).get('7') or {}).get(
        'nodes', {}).get(str(key))
    stage = node.get('stage') if isinstance(node, dict) else None
    if (not isinstance(node, dict) or stage not in (FINAL_BOSS, HARD_BOSS)
            or route.get('bossStage') not in (FINAL_BOSS, HARD_BOSS)):
        raise ValueError('第四结局缺少尚未启动的熄日首领节点')
    active = private.get('battle') if isinstance(private, dict) else None
    if (route.get('bossWon') is True or route.get('bossClearedWithoutContract') is True
            or (isinstance(active, dict) and str(active.get('node')) == str(key))):
        raise ValueError('熄日首领已经结算，生命蓝图不能回改战斗')
    return node


def handles_cartography(current, private):
    state = private.get(CARTOGRAPHY_STATE) if isinstance(private, dict) else None
    queue = current.get('player', {}).get('pending') or []
    scene = ((queue[0].get('content') or {}).get('scene') or {}) if queue else {}
    return (isinstance(state, dict) and scene.get('id') in
            (CARTOGRAPHY_ENTER, CARTOGRAPHY_RESULT, CARTOGRAPHY_SKIP_RESULT)
            and state.get('sceneId') == scene.get('id'))


def handles_revival(current, private):
    state = private.get(REVIVE_STATE) if isinstance(private, dict) else None
    queue = current.get('player', {}).get('pending') or []
    scene = ((queue[0].get('content') or {}).get('scene') or {}) if queue else {}
    return (isinstance(state, dict) and bool(queue)
            and scene.get('id') in (REVIVE_ENTER, REVIVE_SUCCESS, REVIVE_RESCUE)
            and state.get('sceneId') == scene.get('id'))


def select_cartography_choice(current, detail, private, choice_id, *, now=0):
    if not handles_cartography(current, private):
        raise ValueError('当前没有待处理的制图桌事件')
    state = private[CARTOGRAPHY_STATE]
    queue = current['player']['pending']
    scene = queue[0]['content']['scene']
    if scene.get('choices', {}).get(choice_id) is not True:
        raise ValueError('制图桌选项无效、条件不足或已处理')
    if scene.get('id') == CARTOGRAPHY_ENTER:
        if choice_id == CARTOGRAPHY_SKIP:
            definition = (detail.get('choices') or {}).get(CARTOGRAPHY_SKIP) or {}
            if definition.get('nextSceneId') != CARTOGRAPHY_SKIP_RESULT:
                raise ValueError('制图桌离开选项与主题表不一致')
            if CARTOGRAPHY_SKIP_RESULT not in (detail.get('choiceScenes') or {}):
                raise ValueError('制图桌缺少离开结果场景')
            state['sceneId'] = CARTOGRAPHY_SKIP_RESULT
            queue[0] = {'type': 'SCENE', 'content': {
                'scene': {'id': CARTOGRAPHY_SKIP_RESULT, 'choices': {},
                          'choiceAdditional': {}},
                'popReport': False, 'done': False}}
            return 'stay'
        if choice_id != CARTOGRAPHY_CHOICE or _has(current, BLUEPRINT):
            raise ValueError('生命蓝图选项已失效或重复领取')
        cursor = current.get('player', {}).get('cursor') or {}
        route = _route(current, private)
        if cursor.get('zone') == 7:
            if route is None:
                raise ValueError('制图桌已离开第四结局区域')
            _boss_node(current, route, private)
        else:
            from .rogue6sunpath import state_for
            island = state_for(private, cursor.get('zone'))
            if (not isinstance(island, dict)
                    or cursor.get('zone') not in range(3, 7)
                    or island.get('cartographyNode') != state.get('node')):
                raise ValueError('制图桌已离开熄日余径')
        hard_boss = _blueprint_stage(detail)
        choice = (detail.get('choices') or {}).get(CARTOGRAPHY_CHOICE) or {}
        if ((choice.get('displayData') or {}).get('itemId') != BLUEPRINT
                or choice.get('nextSceneId') != CARTOGRAPHY_RESULT):
            raise ValueError('生命蓝图选项与主题表不一致')
        staged_current, staged_private = deepcopy(current), deepcopy(private)
        from .rogueengine import add_relic
        add_relic(staged_current, detail, BLUEPRINT, now)
        staged_route = _route(staged_current, staged_private)
        if staged_route is not None:
            boss = _boss_node(staged_current, staged_route, staged_private)
            if boss.get('stage') == FINAL_BOSS:
                boss['stage'] = hard_boss
            staged_route['bossStage'] = hard_boss
        staged_private[CARTOGRAPHY_STATE]['sceneId'] = CARTOGRAPHY_RESULT
        staged_current['player']['pending'][0] = _scene(
            detail, CARTOGRAPHY_RESULT, [CARTOGRAPHY_DONE])
        current.clear()
        current.update(staged_current)
        private.clear()
        private.update(staged_private)
        return 'stay'
    if choice_id != CARTOGRAPHY_DONE:
        raise ValueError('制图桌结果场景选项无效')
    return finish_cartography(current, private)


def finish_cartography(current, private):
    if not handles_cartography(current, private):
        raise ValueError('当前没有待关闭的制图桌结果')
    scene_id = ((current['player']['pending'][0].get('content') or {}).get(
        'scene') or {}).get('id')
    if scene_id not in (CARTOGRAPHY_RESULT, CARTOGRAPHY_SKIP_RESULT):
        raise ValueError('制图桌仍在等待选择')
    current['player']['pending'].pop(0)
    current['player']['state'] = 'WAIT_MOVE'
    private.pop(CARTOGRAPHY_STATE, None)
    private[CARTOGRAPHY_VISITED] = True
    return 'advance'
