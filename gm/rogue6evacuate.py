"""Black-tree safe shortcut scenes, with server-owned reward and AP carry.

The three scene variants are current-table identities. Their probability and
the precious MOVE pool weights are not published, so uniform selection from
the supported pool is an explicit offline compatibility strategy.

This module does not create map nodes or advance floors. Its caller must
consume the staged AP carry only after the actual new-area transition.
"""
from copy import deepcopy
from collections import deque

EVACUATE = 16777216
_PREFIXES = ('evacuate', 'evacuate2', 'evacuate3')
_STATES = 'evacuateNodes'
CARRY_KEY = 'evacuateCarry'


def place(nodes, entrance, exit_keys, zone, rng):
    """Place a safe shortcut on floors II/IV using observed path distances.

    Replaces only an ordinary event, rest or wish node, never the entrance,
    existing exits, merchant, special nodes, or an unreachable node. Returns
    the selected key; the caller must add it to the floor's valid exit keys.
    Actual appearance frequency and topology are an offline compatibility
    strategy, not an inference from the public map archive.
    """
    bounds = {2: (5, 6), 4: (5, 15)}
    if zone not in bounds:
        return None
    if (not isinstance(nodes, dict) or not isinstance(entrance, dict)
            or any(type(entrance.get(k)) is not int or entrance[k] < 0 for k in ('x', 'y'))
            or not isinstance(exit_keys, (list, tuple)) or not hasattr(rng, 'choice')):
        raise ValueError('险路小径地图参数无效')
    if any(isinstance(node, dict) and node.get('type') == EVACUATE
           for node in nodes.values()):
        return None
    start = str(entrance['x'] * 100 + entrance['y'])
    if start not in nodes:
        raise ValueError('险路小径入口不在地图中')
    distances, queue = {start: 0}, deque([start])
    while queue:
        key = queue.popleft()
        for point in nodes[key].get('next') or []:
            if (not isinstance(point, dict)
                    or any(type(point.get(k)) is not int or point[k] < 0 for k in ('x', 'y'))):
                raise ValueError('险路小径地图连线无效')
            neighbor = str(point['x'] * 100 + point['y'])
            if neighbor not in nodes:
                raise ValueError('险路小径地图连线缺少节点')
            if neighbor not in distances:
                distances[neighbor] = distances[key] + 1
                queue.append(neighbor)
    low, high = bounds[zone]
    blocked = {start, *map(str, exit_keys)}
    candidates = sorted(key for key, node in nodes.items()
                        if key not in blocked and isinstance(node, dict)
                        and node.get('type') in (16, 32, 512)
                        and low <= distances.get(key, -1) <= high)
    if not candidates:
        return None
    key = rng.choice(candidates)
    nodes[key]['type'] = EVACUATE
    nodes[key].pop('stage', None)
    return key


def _location(current):
    if (current.get('game') or {}).get('theme') != 'rogue_6':
        raise ValueError('险路小径仅适用于黑流树海')
    player = current.get('player') or {}
    cursor = player.get('cursor') or {}
    zone, position = cursor.get('zone'), cursor.get('position')
    if (type(zone) is not int or not isinstance(position, dict)
            or any(type(position.get(k)) is not int or position[k] < 0 for k in ('x', 'y'))):
        raise ValueError('险路小径位置无效')
    key = str(position['x'] * 100 + position['y'])
    node = (((current.get('map') or {}).get('zones') or {}).get(str(zone)) or {}).get('nodes', {}).get(key)
    if not isinstance(node, dict) or node.get('type') != EVACUATE or node.get('pos') != position:
        raise ValueError('当前不在有效的险路小径')
    return zone, key


def _state_key(zone, key):
    return f'{zone}/{key}'


def _pending(detail, scene_id, choices):
    if (scene_id not in (detail.get('choiceScenes') or {})
            or any(choice != 'choice_leave' and choice not in (detail.get('choices') or {})
                   for choice in choices)):
        raise ValueError('险路小径场景或选项缺少主题定义')
    return {'type': 'SCENE', 'content': {'scene': {
        'id': scene_id, 'choices': {choice: True for choice in choices},
        'choiceAdditional': {choice: {'rewards': [], 'costs': []} for choice in choices}},
        'done': False, 'popReport': False}}


def _entry_choice(current, private, prefix):
    grade = (current.get('game') or {}).get('modeGrade')
    enhanced = (type(grade) is int and grade >= 9
                and 'rogue_6_difficulty_3' in (private.get('outerUnlocked') or []))
    return f'choice_ro6_{prefix}_{3 if enhanced else 1}'


def open_node(current, detail, private, rng):
    """Open one persistent variant at the current node; return no resources."""
    zone, key = _location(current)
    if not isinstance(private, dict) or not hasattr(rng, 'choice'):
        raise ValueError('险路小径缺少探索状态或随机源')
    queue = (current.get('player') or {}).get('pending')
    if not isinstance(queue, list) or queue:
        raise ValueError('请先完成当前事件')
    states = private.get(_STATES)
    if states is not None and not isinstance(states, dict):
        raise ValueError('险路小径状态无效')
    states = states or {}
    token = _state_key(zone, key)
    state = states.get(token)
    if state is None:
        prefix = rng.choice(_PREFIXES)
        state = {'prefix': prefix, 'status': 'available'}
    if (not isinstance(state, dict) or state.get('prefix') not in _PREFIXES
            or state.get('status') not in ('available', 'accepted', 'departed')):
        raise ValueError('险路小径状态损坏')
    prefix = state['prefix']
    if state['status'] == 'departed':
        raise ValueError('该险路小径已完成离层')
    if state['status'] == 'accepted':
        event = _pending(detail, f'scene_ro6_{prefix}_1', [f'choice_ro6_{prefix}_4'])
    else:
        event = _pending(detail, f'scene_ro6_{prefix}_enter',
                         [_entry_choice(current, private, prefix), f'choice_ro6_{prefix}_2'])
    private.setdefault(_STATES, {})[token] = state
    queue.append(event)
    current['player']['state'] = 'PENDING'


def handles(current):
    queue = ((current.get('player') or {}).get('pending') or [])
    if (current.get('game') or {}).get('theme') != 'rogue_6' or not queue:
        return False
    row = queue[0]
    if not isinstance(row, dict):
        return False
    scene = ((row.get('content') or {}).get('scene') or {})
    return row.get('type') == 'SCENE' and scene.get('id') in {
        f'scene_ro6_{prefix}_{suffix}' for prefix in _PREFIXES for suffix in ('enter', '1', '2')}


def _context(current, private):
    if not handles(current):
        raise ValueError('当前不是险路小径场景')
    zone, key = _location(current)
    state = (private.get(_STATES) or {}).get(_state_key(zone, key))
    if not isinstance(state, dict) or state.get('prefix') not in _PREFIXES:
        raise ValueError('险路小径缺少服务端状态')
    return zone, key, state


def _pool(detail, config):
    from .rogue6nodes import scrap_kind
    from .roguerewards import supported_scrap_pool
    moves = tuple(((config.get('scrap') or {}).get('moveScrapData') or {}).keys())
    return [item for item in supported_scrap_pool(detail, config)
            if item in moves and scrap_kind(detail, config, item) == 'MOVE'
            and (detail.get('items', {}).get(item) or {}).get('rarity') in ('RARE', 'SUPER_RARE')]


def select(current, detail, config, private, choice_id, *, now, rng):
    """Consume one scene choice; return 'back', 'advance', or None.

    The caller owns _advance and should only call it for 'advance'. On that
    branch take_carry() must be used as part of the same guarded transaction.
    """
    zone, key, state = _context(current, private)
    scene = current['player']['pending'][0]['content']['scene']
    prefix = state['prefix']
    if not isinstance(choice_id, str) or scene.get('choices', {}).get(choice_id) is not True:
        raise ValueError('险路小径选项无效或已处理')
    if scene['id'] == f'scene_ro6_{prefix}_enter':
        if choice_id == f'choice_ro6_{prefix}_2':
            current['player']['pending'][0] = _pending(detail, f'scene_ro6_{prefix}_2', ['choice_leave'])
            return None
        if (choice_id != _entry_choice(current, private, prefix)
                or state.get('status') != 'available'):
            raise ValueError('险路小径奖励已领取或选项不符')
        pool = _pool(detail, config)
        if not pool or not hasattr(rng, 'choice'):
            raise ValueError('险路小径没有可用珍贵加工品')
        staged = deepcopy(current)
        from .rogue6nodes import grant_scrap
        item_id = rng.choice(pool)
        inst_id = grant_scrap(staged, detail, config, item_id, now=now)
        result = _pending(detail, f'scene_ro6_{prefix}_1', [f'choice_ro6_{prefix}_4'])
        # Preserve references held by the engine's current/queue variables.
        current['module'].clear()
        current['module'].update(staged['module'])
        current['player']['pending'][0] = result
        state.update(status='accepted', itemId=item_id, instId=inst_id)
        return None
    if scene['id'] == f'scene_ro6_{prefix}_2' and choice_id == 'choice_leave':
        current['player']['pending'].pop(0)
        current['player']['state'] = 'WAIT_MOVE'
        return 'back'
    if scene['id'] == f'scene_ro6_{prefix}_1' and choice_id == f'choice_ro6_{prefix}_4':
        if state.get('status') != 'accepted' or private.get(CARRY_KEY) is not None:
            raise ValueError('险路小径离层状态无效')
        grid = (current.get('module') or {}).get('gridZone') or {}
        steps = grid.get('stepRemain')
        if type(steps) is not int or steps < 0:
            raise ValueError('险路小径行动力无效')
        private[CARRY_KEY] = {'zone': zone, 'node': key, 'steps': steps}
        state['status'] = 'departed'
        current['player']['pending'].pop(0)
        return 'advance'
    raise ValueError('险路小径选项与当前场景不一致')


def finish_scene(current, detail, private):
    """Close rejected result; never discard the paid exit result."""
    if not handles(current):
        return None
    _, _, state = _context(current, private)
    scene_id = current['player']['pending'][0]['content']['scene']['id']
    if scene_id == f"scene_ro6_{state['prefix']}_2":
        current['player']['pending'].pop(0)
        current['player']['state'] = 'WAIT_MOVE'
        return 'back'
    return 'stay'


def take_carry(private, *, zone, node):
    """Consume the prepared AP once; caller must commit with the new map."""
    carry = private.get(CARRY_KEY)
    if (not isinstance(carry, dict) or carry.get('zone') != zone
            or carry.get('node') != node or type(carry.get('steps')) is not int
            or carry['steps'] < 0):
        raise ValueError('险路小径行动力传承上下文不一致')
    del private[CARRY_KEY]
    return carry['steps']
