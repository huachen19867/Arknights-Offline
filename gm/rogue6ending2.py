"""Black-flow Tree Sea second-ending state and STORY-node flow.

Native item, node, scene, and stage IDs come from the current topic table.
FEATURE progress is deliberately kept in the server-private expedition state;
the 2.7.81 CurrentData.Inventory dump has no public ``feature`` collection.
The exact hidden-node badge payload is not present in the saved protocol dump,
so this module preserves the correct STORY/STORY_HIDDEN type and target state
without inventing an undocumented client field.
"""
from copy import deepcopy
import random


ALPHA = 'rogue_6_relic_final_1'
BETA = 'rogue_6_relic_final_2'
FEATURE_PAIR = 'rogue_6_end_2_trigger_1'
FEATURE_REVEALED = 'rogue_6_end_2_trigger_4'
FEATURE_VISITED = 'rogue_6_end_2_trigger_2'
FEATURE_BOSS_REWARD = 'rogue_6_end_2_trigger_3'
ENDING = 'ro6_ending_2'
NORMAL_BOSS = 'ro6_b_5'
HARD_BOSS = 'ro6_b_5_b'
STORY = 32768
STORY_HIDDEN = 65536
BATTLE_BOSS = 4
_STATE = 'rogue6Ending2'
_FEATURES = 'rogue6Features'

_SCENES = {
    'scene_ro6_end1_enter', 'scene_ro6_end1_1', 'scene_ro6_end1_2',
    'scene_ro6_end2_enter', 'scene_ro6_end2_1', 'scene_ro6_end2_2',
    'scene_ro6_end2_3',
}


def _valid_unlock(private):
    return (isinstance(private, dict)
            and private.get('expeditionEndingUnlocked') is True
            and private.get('expeditionEndingUnlockSource')
                in ('collection', 'successfulSettlement'))


def _owned(current, item_id):
    return any(row.get('id') == item_id
               for row in (current.get('inventory', {}).get('relic') or {}).values())


def _active(current, item_id):
    return any(isinstance(row, dict) and row.get('id') == item_id and not row.get('used')
               for row in (current.get('inventory', {}).get('relic') or {}).values())


def _has_pair(current):
    return _owned(current, ALPHA) and _owned(current, BETA)


def _feature_state(private):
    features = private.get(_FEATURES)
    if not isinstance(features, dict):
        features = {}
        private[_FEATURES] = features
    return features


def sync_feature(current, private):
    """Record the paired-sand-table FEATURE in private state, never Inventory."""
    if ((current.get('game') or {}).get('theme') != 'rogue_6'
            or not isinstance(private, dict) or not _valid_unlock(private)):
        return False
    if not _has_pair(current):
        features = private.get(_FEATURES)
        return isinstance(features, dict) and features.get(FEATURE_PAIR) is True
    _feature_state(private)[FEATURE_PAIR] = True
    return True


def eligible_shop(current, detail, private):
    if ((current.get('game') or {}).get('theme') != 'rogue_6'
            or not _valid_unlock(private)
            or BETA not in (detail.get('relics') or {})
            or BETA not in (detail.get('items') or {})
            or _owned(current, BETA)):
        return False
    cursor = (current.get('player') or {}).get('cursor') or {}
    return type(cursor.get('zone')) is int and 1 <= cursor['zone'] <= 3


def place_nodes(current, detail, private, nodes, entrance, exits, rng=None, *, zone=5):
    """Place the table-backed two decoys and one true STORY node on floor V."""
    if (zone != 5 or (current.get('game') or {}).get('theme') != 'rogue_6'
            or not _valid_unlock(private)
            or not (_owned(current, ALPHA) or _owned(current, BETA))):
        return []
    required = (ALPHA, BETA, FEATURE_PAIR, 'scene_ro6_end1_enter',
                'scene_ro6_end2_enter', 'choice_ro6_end1_1',
                'choice_ro6_end1_2', 'choice_ro6_end2_1',
                'choice_ro6_end2_2', 'choice_ro6_end2_3')
    if (any(item not in (detail.get('items') or {})
            and item not in (detail.get('relics') or {}) for item in required[:3])
            or any(scene not in (detail.get('choiceScenes') or {})
                   for scene in required[3:5])
            or any(choice not in (detail.get('choices') or {})
                   for choice in required[5:])):
        raise ValueError('黑流树海第二结局缺少主题表定义，未生成命运所指节点')

    entrance_key = str(entrance['x'] * 100 + entrance['y'])
    exit_keys = set(exits or ())
    reachable, frontier = {entrance_key}, [entrance_key]
    while frontier:
        for edge in nodes[frontier.pop()]['next']:
            key = str(edge['x'] * 100 + edge['y'])
            if key not in exit_keys and key not in reachable:
                reachable.add(key)
                frontier.append(key)
    candidates = [key for key, node in nodes.items()
                  if key != entrance_key and key in reachable
                  and node.get('stage') is None
                  and node.get('type') in (1, 2, 16, 32, 512)]
    if len(candidates) < 3:
        raise ValueError('第五层地图没有足够的非战斗位置，未生成结局节点')
    generator = rng or random.SystemRandom()
    selected = generator.sample(sorted(candidates), 3)
    target = selected[0]
    previous = private.get(_STATE) if isinstance(private.get(_STATE), dict) else {}
    feature_state = private.get(_FEATURES)
    if not isinstance(feature_state, dict):
        feature_state = {}
    paired = _has_pair(current)
    revealed = (paired or feature_state.get(FEATURE_REVEALED) is True
                or previous.get('targetRevealed') is True)
    visited = previous.get('visitedBox') is True
    for key in selected:
        nodes[key]['type'] = STORY if key == target and revealed else STORY_HIDDEN
    private[_STATE] = {
        'version': 1,
        'zone': 5,
        'targetNode': target,
        'decoyNodes': selected[1:],
        'targetRevealed': revealed,
        'visitedBox': visited,
        'pendingNode': None,
        'boss': None,
    }
    if paired:
        sync_feature(current, private)
    return selected


def _current_scene(current):
    queue = (current.get('player') or {}).get('pending') or []
    if not queue or queue[0].get('type') != 'SCENE':
        return None
    return ((queue[0].get('content') or {}).get('scene') or {})


def handles(current, private):
    state = private.get(_STATE) if isinstance(private, dict) else None
    pending = state.get('pendingNode') if isinstance(state, dict) else None
    scene = _current_scene(current)
    return (current.get('game', {}).get('theme') == 'rogue_6'
            and isinstance(pending, dict)
            and scene is not None and scene.get('id') in _SCENES
            and pending.get('sceneId') == scene.get('id'))


def _scene(detail, scene_id, choice_ids, additional=None):
    if scene_id not in (detail.get('choiceScenes') or {}):
        raise ValueError('黑流树海结局缺少真实事件场景: ' + scene_id)
    if any(choice not in (detail.get('choices') or {}) for choice in choice_ids):
        raise ValueError('黑流树海结局缺少真实事件选项')
    choice_additional = {choice: {'rewards': [], 'costs': []}
                         for choice in choice_ids}
    if additional:
        choice_additional.update(additional)
    return {'type': 'SCENE', 'content': {
        'scene': {'id': scene_id,
                  'choices': {choice: True for choice in choice_ids},
                  'choiceAdditional': choice_additional},
        'popReport': False, 'done': False}}


def open_node(current, detail, private, node, *, module_config=None, rng=None):
    if not isinstance(private, dict):
        raise ValueError('第二结局缺少服务端探索状态')
    state = private.get(_STATE)
    if (not isinstance(state, dict) or state.get('zone') != 5
            or current['player']['cursor'].get('zone') != 5):
        raise ValueError('第五层命运所指状态缺失，请重新同步')
    key = str(node['pos']['x'] * 100 + node['pos']['y'])
    cursor = current['player']['cursor']
    if cursor.get('zone') != 5 or cursor.get('position') != node.get('pos'):
        raise ValueError('命运所指节点与当前位置不一致')
    target = key == state.get('targetNode')
    if not target and key not in state.get('decoyNodes', []):
        raise ValueError('当前命运所指不属于第二结局地图')
    grid_zone = current['module'].get('gridZone', {}).get('zones', {}).get('zone_5')
    if grid_zone and key in grid_zone.get('nodes', {}):
        grid_zone['nodes'][key]['state'] = 1
    current['player']['state'] = 'PENDING'
    if target:
        state['visitedBox'] = True
        _feature_state(private)[FEATURE_VISITED] = True
        choice_ids = ['choice_ro6_end2_1', 'choice_ro6_end2_2']
        if _active(current, 'rogue_6_relic_final_8'):
            choice_ids.insert(0, 'choice_ro6_end2_5')
        current['player']['pending'] = [_scene(
            detail, 'scene_ro6_end2_enter', choice_ids)]
        state['pendingNode'] = {
            'key': key, 'role': 'target', 'sceneId': 'scene_ro6_end2_enter'}
        return True

    from .roguerewards import relic_pool, unlocked_relic_ids
    pool = relic_pool(current, detail, unlocked_ids=unlocked_relic_ids(private))
    fallback = not pool
    if fallback:
        kettle = 'rogue_6_relic_legacy_1'
        if kettle not in (detail.get('relics') or {}) or kettle not in (detail.get('items') or {}):
            raise ValueError('命运所指缺少热水壶兜底定义')
        pool = [kettle]
    generator = rng or random.SystemRandom()
    has_hint = (state.get('targetRevealed') is True or _has_pair(current)
                or state.get('visitedBox') is True)
    choice_ids = ['choice_ro6_end1_2']
    additional = {'choice_ro6_end1_2': {'rewards': [], 'costs': []}}
    if pool:
        reward = generator.choice(pool)
        choice_ids = ['choice_ro6_end1_2']
        additional['choice_ro6_end1_2']['rewards'] = [
            {'id': reward, 'type': 'ITEM'}]
        state['pendingNode'] = {
            'key': key, 'role': 'decoy', 'sceneId': 'scene_ro6_end1_enter',
            'relicReward': reward}
    else:
        choice_ids = []
    if not has_hint:
        choice_ids.insert(0, 'choice_ro6_end1_1')
        additional['choice_ro6_end1_1'] = {
            'rewards': [], 'costs': [{'id': 'rogue_6_gold', 'instId': '',
                                      'type': (detail.get('items', {}).get(
                                          'rogue_6_gold') or {}).get('type', 'GOLD')}]}
    if not choice_ids:
        raise ValueError('命运所指没有可用选项，未打开节点')
    current['player']['pending'] = [_scene(
        detail, 'scene_ro6_end1_enter', choice_ids, additional)]
    if 'choice_ro6_end1_1' in choice_ids:
        gold = current['player']['property'].get('gold')
        current['player']['pending'][0]['content']['scene']['choices'][
            'choice_ro6_end1_1'] = type(gold) is int and gold >= 50
    state['pendingNode'] = {
        'key': key, 'role': 'decoy', 'sceneId': 'scene_ro6_end1_enter',
        **({'relicReward': reward, 'relicFallback': fallback} if pool else {})}
    return True


def _change_node_to_boss(current, private, state, stage_id):
    key = state['targetNode']
    zone = current['map']['zones'].get('5') or {}
    node = (zone.get('nodes') or {}).get(key)
    if (node is None or key != state.get('targetNode')
            or stage_id not in (NORMAL_BOSS, HARD_BOSS)):
        raise ValueError('第二结局首领节点状态无效，未启动战斗')
    node['type'] = BATTLE_BOSS
    node['stage'] = stage_id
    state['boss'] = {'node': key, 'stage': stage_id,
                     'endingEligible': stage_id == NORMAL_BOSS}
    private['ending2Boss'] = deepcopy(state['boss'])
    _feature_state(private)['rogue_6_end_2_change'] = True


def select_choice(current, detail, module_config, private, choice_id, *, now,
                  rng=None):
    """Apply one persisted story choice; return advance/stay/battle."""
    if not handles(current, private):
        raise ValueError('当前不是第二结局的命运所指事件')
    state = private[_STATE]
    pending_node = state['pendingNode']
    scene = _current_scene(current)
    if scene['choices'].get(choice_id) is not True:
        raise ValueError('结局事件选项无效、未解锁或已处理')
    scene_id, role, key = scene['id'], pending_node['role'], pending_node['key']
    queue = current['player']['pending']

    if choice_id == 'choice_leave':
        queue.pop(0)
        current['player']['state'] = 'WAIT_MOVE'
        state['pendingNode'] = None
        if role == 'decoy':
            return 'advance'
        state['visitedBox'] = True
        _feature_state(private)[FEATURE_VISITED] = True
        return 'stay'

    if role == 'decoy' and scene_id == 'scene_ro6_end1_enter':
        if choice_id == 'choice_ro6_end1_1':
            if state.get('targetRevealed') or _has_pair(current) or state.get('visitedBox'):
                raise ValueError('目标已经揭露，无需再次支付')
            prop = current['player']['property']
            if type(prop.get('gold')) is not int or prop['gold'] < 50:
                raise ValueError('源石锭不足，未扣除费用')
            prop['gold'] -= 50
            state['targetRevealed'] = True
            _feature_state(private)[FEATURE_REVEALED] = True
            target = current['map']['zones']['5']['nodes'].get(state['targetNode'])
            if target is None:
                raise ValueError('真实命运所指节点丢失，未扣除费用')
            target['type'] = STORY
            from .rogueexploration import reveal
            reveal(current, target['pos'], 0,
                   detail=detail, config=module_config)
            result_id = 'scene_ro6_end1_1'
        elif choice_id == 'choice_ro6_end1_2':
            reward = pending_node.get('relicReward')
            from .roguerewards import relic_pool, unlocked_relic_ids
            fallback = pending_node.get('relicFallback') is True and reward == 'rogue_6_relic_legacy_1'
            if (not isinstance(reward, str)
                    or (not fallback and reward not in relic_pool(
                        current, detail, unlocked_ids=unlocked_relic_ids(private)))
                    or not any(row.get('id') == reward
                               for row in scene.get('choiceAdditional', {})
                               .get(choice_id, {}).get('rewards', []))):
                raise ValueError('命运所指奖励预览失效，未发放奖励')
            from .rogueengine import add_relic
            add_relic(current, detail, reward, now,
                      module_config=module_config, rng=rng,
                      unlocked_ids=unlocked_relic_ids(private))
            result_id = 'scene_ro6_end1_2'
        else:
            raise ValueError('该好奇心与死选项不属于当前事件')
        current['player']['pending'][0] = _scene(
            detail, result_id, ['choice_leave'])
        pending_node['sceneId'] = result_id
        return 'stay'

    if role == 'target' and scene_id == 'scene_ro6_end2_enter':
        if choice_id == 'choice_ro6_end2_1':
            if choice_id not in (detail.get('choices') or {}):
                raise ValueError('主题表缺少第二结局前置选项')
            _change_node_to_boss(current, private, state, NORMAL_BOSS)
            result_id, result_choices = 'scene_ro6_end2_2', ['choice_ro6_end2_3']
        elif choice_id == 'choice_ro6_end2_2':
            _feature_state(private)[FEATURE_VISITED] = True
            result_id, result_choices = 'scene_ro6_end2_1', ['choice_leave']
        elif choice_id == 'choice_ro6_end2_5':
            if not _active(current, 'rogue_6_relic_final_8'):
                raise ValueError('缺少祭日之契，未开启困难战斗')
            result_id, result_choices = 'scene_ro6_end2_3', ['choice_ro6_end2_6']
            state['boss'] = {'node': key, 'stage': HARD_BOSS,
                             'endingEligible': False}
        else:
            raise ValueError('该窥视箱中选项不属于当前事件')
        current['player']['pending'][0] = _scene(
            detail, result_id, result_choices)
        pending_node['sceneId'] = result_id
        return 'stay'

    if role == 'target' and scene_id == 'scene_ro6_end2_2':
        if choice_id != 'choice_ro6_end2_3':
            raise ValueError('必须选择当前区域首领战斗')
        boss = state.get('boss') or {}
        if boss.get('stage') != NORMAL_BOSS:
            raise ValueError('第二结局首领状态失效，未启动战斗')
        from .roguebattle import _prepare_battle_node
        node = current['map']['zones']['5']['nodes'][key]
        _prepare_battle_node(current, detail, private, key, node)
        state['pendingNode'] = None
        return 'battle'

    if role == 'target' and scene_id == 'scene_ro6_end2_3':
        if choice_id != 'choice_ro6_end2_6':
            raise ValueError('必须选择当前区域的困难首领战斗')
        if not _active(current, 'rogue_6_relic_final_8'):
            raise ValueError('缺少祭日之契，未启动困难战斗')
        _change_node_to_boss(current, private, state, HARD_BOSS)
        from .roguebattle import _prepare_battle_node
        node = current['map']['zones']['5']['nodes'][key]
        _prepare_battle_node(current, detail, private, key, node)
        state['pendingNode'] = None
        return 'battle'

    raise ValueError('该第二结局场景或选项尚未接入')


def finish_event(current, detail, private):
    """Handle direct scene dismissal without skipping the true-node battle."""
    if not handles(current, private):
        raise ValueError('当前不是第二结局的命运所指事件')
    state = private[_STATE]
    scene = _current_scene(current)
    scene_id = scene['id']
    pending = state['pendingNode']
    if scene_id in ('scene_ro6_end2_2', 'scene_ro6_end2_3'):
        raise ValueError('请选择命运所指中的首领战斗，不能跳过')
    current['player']['pending'].pop(0)
    current['player']['state'] = 'WAIT_MOVE'
    state['pendingNode'] = None
    if pending['role'] == 'decoy':
        return 'advance'
    state['visitedBox'] = True
    _feature_state(private)[FEATURE_VISITED] = True
    return 'stay'


def after_battle(current, private, *, node_key, stage_id, success):
    """Record only the actual ending-boss victory for the matching story node."""
    boss = private.get('ending2Boss') if isinstance(private, dict) else None
    if not isinstance(boss, dict):
        return False
    if (boss.get('node') != node_key or boss.get('stage') != stage_id
            or stage_id not in (NORMAL_BOSS, HARD_BOSS)):
        raise ValueError('第二结局战斗与已保存的命运所指首领不匹配')
    eligible = (success is True and stage_id == NORMAL_BOSS
                and not _active(current, 'rogue_6_relic_final_3')
                and not _active(current, 'rogue_6_relic_final_8'))
    boss['won'] = success is True
    boss['endingEligible'] = eligible
    return eligible


def after_node_cleared(current, detail, private, node_key):
    """Finish ending 2 only after the matching normal boss reward is closed."""
    boss = private.get('ending2Boss') if isinstance(private, dict) else None
    if not isinstance(boss, dict) or boss.get('node') != node_key:
        return False
    won = bool(boss.get('won'))
    beacon_returning = any(plan.get('ending') and inst in current['troop']['expedition']
                           for inst, plan in (private.get('expeditionPlans') or {}).items())
    eligible = (won and boss.get('endingEligible') and not beacon_returning
                and not _active(current, 'rogue_6_relic_final_3')
                and not _active(current, 'rogue_6_relic_final_8'))
    if won and boss.get('stage') == NORMAL_BOSS:
        _feature_state(private)[FEATURE_BOSS_REWARD] = True
    private.pop('ending2Boss', None)
    if eligible:
        if ENDING not in (detail.get('endings') or {}):
            raise ValueError('第二结局编号不在当前主题定义中')
        current['player']['toEnding'] = ENDING
        current['player']['chgEnding'] = True
        private['routeComplete'] = True
        return True
    return False
