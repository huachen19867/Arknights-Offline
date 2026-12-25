"""Tree-Sea task-event target lookup and scene state, without persistence.

The local wiki confirms the target types but not the official tie-break or
distance metric. Shortest map-edge distance with key order for ties is an
explicit offline rule. The exploration router owns movement and persistence.
"""
from collections import deque

RESIDENT = 134217728
EMPLOY = 33554432
_EVENTS = {'task1': (RESIDENT, 'rogue_6_relic_cargo_11'),
           'task2': (EMPLOY, 'rogue_6_relic_cargo_10')}
_STATE = 'rogue6TaskEvent'


def nearest_target(current, private, node_type):
    """Return a reachable target and completion state, or None.

    Traverse the actual map edges. Do not invent a target when none exists or
    cross into another zone. A completed target stays identifiable so the
    resident event can follow its documented no-movement branch.
    """
    if node_type not in (RESIDENT, EMPLOY):
        raise ValueError('任务事件目标类型无效')
    cursor = current['player']['cursor']
    zone_number = cursor['zone']
    nodes = current['map']['zones'][str(zone_number)]['nodes']
    pos = cursor['position']
    origin = str(pos['x'] * 100 + pos['y'])
    if origin not in nodes:
        raise ValueError('任务事件当前位置不在地图中')
    distances = {origin: 0}
    todo = deque([origin])
    while todo:
        key = todo.popleft()
        for point in nodes[key].get('next') or []:
            if not isinstance(point, dict) or type(point.get('x')) is not int or type(point.get('y')) is not int:
                raise ValueError('任务事件地图连接无效')
            neighbor = str(point['x'] * 100 + point['y'])
            if neighbor not in nodes:
                raise ValueError('任务事件地图连接缺少节点')
            if neighbor not in distances:
                distances[neighbor] = distances[key] + 1
                todo.append(neighbor)
    candidates = [(distance, key) for key, distance in distances.items()
                  if key != origin and nodes[key].get('type') == node_type]
    if not candidates:
        return None
    distance, key = min(candidates)
    cleared = (private.get('cleared') or {}).get(str(zone_number), [])
    return {'zone': zone_number, 'key': key, 'position': dict(nodes[key]['pos']),
            'distance': distance, 'cleared': key in cleared}


def _scene(detail, event, suffix, choices, reward=None):
    scene_id = f'scene_ro6_{event}_{suffix}'
    if scene_id not in (detail.get('choiceScenes') or {}) or any(
            choice not in (detail.get('choices') or {}) for choice in choices):
        raise ValueError('任务事件场景或选项定义缺失')
    return {'type': 'SCENE', 'content': {'scene': {
        'id': scene_id, 'choices': dict.fromkeys(choices, True),
        'choiceAdditional': {choice: {'rewards': ([{'id': reward, 'type': 'ITEM'}]
                                                  if reward and choice.endswith('_1') else []),
                                      'costs': []} for choice in choices}},
        'done': False, 'popReport': False}}


def open_event(current, detail, private, event):
    if event not in _EVENTS or not isinstance(private, dict):
        raise ValueError('任务事件类型或上下文无效')
    target = nearest_target(current, private, _EVENTS[event][0])
    if target is None:
        raise ValueError('任务事件没有可达的目标节点')
    choices = [f'choice_ro6_{event}_1', f'choice_ro6_{event}_2']
    pending = _scene(detail, event, 'enter', choices, _EVENTS[event][1])
    private[_STATE] = {'event': event, 'target': target, 'sceneId': pending['content']['scene']['id']}
    current['player']['pending'] = [pending]
    current['player']['state'] = 'PENDING'


def handles(current, private):
    queue = (current.get('player') or {}).get('pending') or []
    scene = ((queue[0].get('content') or {}).get('scene') or {}) if queue else {}
    return (queue and queue[0].get('type') == 'SCENE'
            and scene.get('id') in {f'scene_ro6_{event}_{suffix}'
                                    for event in _EVENTS for suffix in ('enter', '1', '2')})


def select(current, detail, config, private, choice, *, now, rng):
    """Transition an isolated caller-owned snapshot; return optional move plan."""
    if not handles(current, private):
        raise ValueError('当前任务事件上下文不一致')
    state = private.get(_STATE) if isinstance(private, dict) else None
    scene = current['player']['pending'][0]['content']['scene']
    if (not isinstance(state, dict) or state.get('event') not in _EVENTS
            or state.get('sceneId') != scene.get('id')):
        raise ValueError('任务事件上下文缺失或与场景不一致')
    event = state['event']
    queue = current['player']['pending']
    if scene.get('choices', {}).get(choice) is not True:
        raise ValueError('任务事件选项不可用')
    if choice == 'choice_leave':
        if scene['id'] != f'scene_ro6_{event}_2':
            raise ValueError('任务事件尚有待选择选项')
        queue.pop(0)
        private.pop(_STATE)
        return 'advance', None
    prefix = f'choice_ro6_{event}_'
    if choice == prefix + '1':
        next_pending = _scene(detail, event, '1', [prefix + '3', prefix + '4'])
        from .rogueengine import add_relic
        from .roguerewards import unlocked_relic_ids
        if add_relic(current, detail, _EVENTS[event][1], now, module_config=config,
                     rng=rng, unlocked_ids=unlocked_relic_ids(private)) is None:
            raise ValueError('任务事件藏品未能发放')
    elif choice == prefix + '2':
        next_pending = _scene(detail, event, '2', ['choice_leave'])
    elif choice in (prefix + '3', prefix + '4'):
        target = nearest_target(current, private, _EVENTS[event][0])
        queue.pop(0)
        private.pop(_STATE)
        # A map effect or an old save may remove the original target while
        # this page is open. Never strand an already-awarded relic: choose a
        # currently valid nearest target, or finish without a fictitious move.
        if target is not None:
            target['move'] = choice.endswith('_3') and not (event == 'task1' and target['cleared'])
        return 'advance', target
    else:
        raise ValueError('任务事件选项无效')
    queue[0] = next_pending
    state['sceneId'] = next_pending['content']['scene']['id']
    return 'stay', None
