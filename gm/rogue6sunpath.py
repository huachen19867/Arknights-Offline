"""Evidence-constrained offline Sun-remnant island, separate from zone_7.

PRTS supplies seven nodes, right-side placement, geometric distance two and
no walking connection to the main area. Native relics enable/ban an island.
Neither source supplies exact coordinates, edges or the six non-story types:
the compact connected layout below is explicitly an offline compatibility rule.
Only native map-node fields are emitted; provenance stays in private state.
The four battles, one rest, one cartography event and one button are offline
compatibility choices because PRTS does not publish the island's exact layout.
"""
from copy import deepcopy

SUN_PRAYER = 'rogue_6_relic_final_7'
SUN_CONTRACT = 'rogue_6_relic_final_8'
STATE_KEY = 'ending4Sunpaths'
VERSION = 'sunpath_island_compat_v1'
GRAY_PIT = 'ro6_s_1'
BUTTON_SCENE = 'scene_ro6_end4_enter'
STORY = 32768
EVENT = 32

# Four battles, two rest nodes and a story node are compatibility choices.
# All Manhattan-neighbor pairs inside the island are walkable in both ways.
_SLOTS = ((0, 0), (1, 0), (2, 0), (2, 1), (1, 1), (0, 1), (1, 2))
_BATTLES = frozenset((0, 2, 4, 6))
_BUTTON = 3
_CARTOGRAPHY = 1


def _key(position):
    return str(position['x'] * 100 + position['y'])


def _has(current, relic_id):
    return any(isinstance(row, dict) and row.get('id') == relic_id and not row.get('used')
               for row in (current.get('inventory', {}).get('relic') or {}).values())


def eligible(current, zone):
    """Supported main/extra floors only; zone_7 is the final area, not an island."""
    return (current.get('game', {}).get('theme') == 'rogue_6'
            and type(zone) is int and 3 <= zone <= 6
            and _has(current, SUN_PRAYER) and not _has(current, SUN_CONTRACT))


def _has_buff(detail, relic_id, key, board_key, value):
    return any(buff.get('key') == key and any(
        row.get('key') == board_key
        and (row.get('valueStr') if isinstance(value, str) else row.get('value')) == value
        for row in buff.get('blackboard', []) if isinstance(row, dict))
        for buff in (detail.get('relics', {}).get(relic_id) or {}).get('buffs', []))


def state_for(private, zone):
    state = private.get(STATE_KEY, {}).get(str(zone))
    return state if isinstance(state, dict) else None


def contains(private, zone, node_key):
    return node_key in (state_for(private, zone) or {}).get('nodeKeys', [])


def button_at(private, zone, node_key):
    """Map only this island's story node to the native Big Red Button event."""
    state = state_for(private, zone)
    return state if state and state.get('buttonNode') == node_key else None


def place_nodes(current, detail, private, nodes, zone, *, rng):
    """Append an island while generating a floor, before grid/visibility setup.

    Run after main-area random replacements. Do not call on restored/live maps.
    Repeated calls preserve the island and its progression, including after a
    contract was obtained. A new floor with the contract gets no new island.
    Invalid native definitions fail before map/private mutation. The main
    cursor, entrance, exits, links and node contents are never changed here.
    """
    existing = state_for(private, zone)
    if existing:
        if (existing.get('version') != VERSION
                or len(existing.get('nodeKeys', [])) != 7
                or any(key not in nodes for key in existing['nodeKeys'])):
            raise ValueError('熄日余径已有记录与地图不一致，不能重生成')
        return existing
    if not eligible(current, zone):
        return None
    if (not _has_buff(detail, SUN_PRAYER, 'map_gen_delta', 'enable_island', 1)
            or not _has_buff(detail, SUN_CONTRACT, 'ban_buff', 'buff_key',
                             'map_gen_delta_enable_island')):
        raise ValueError('主题表缺少熄日余径真实启用/禁用定义')
    if (BUTTON_SCENE not in detail.get('choiceScenes', {})
            or GRAY_PIT not in detail.get('stages', {})
            or any(choice not in detail.get('choices', {}) for choice in
                   ('choice_ro6_end4_1', 'choice_ro6_end4_2', 'choice_ro6_end4_3'))):
        raise ValueError('主题表缺少熄日余径大红按钮/灰坑定义')
    stages = detail['stages']
    # A level definition alone does not prove the client has its scene bundle.
    # Prefer installed DLC1 variants (which contain the explorer groups), and
    # fall back to installed base stages when the DLC bundles are absent.
    from .rogueportalmap import _stage_has_scene
    def available(prefix):
        families = {}
        for key, stage in stages.items():
            if not key.startswith(prefix) or not isinstance(stage, dict):
                continue
            if not _stage_has_scene(stage.get('levelId')):
                continue
            family = key.removesuffix('_dlc1')
            if family not in families or key.endswith('_dlc1'):
                families[family] = key
        return sorted(families.values())
    # Published Tree-Sea rules place next-floor battles on the side island.
    # Zone 6 has no supported next-floor normal pool; retain its existing
    # compatibility behavior until that exceptional case is established.
    battle_zone = min(zone + 1, 6)
    normal = available(f'ro6_n_{battle_zone}_')
    elite = available(f'ro6_e_{battle_zone}_')
    if not normal or not elite:
        raise ValueError('熄日余径缺少已安装的当前层普通/紧急作战场景')
    if not nodes:
        raise ValueError('熄日余径必须附加到已有主区域')
    positions = []
    for key, node in nodes.items():
        pos = node.get('pos', {})
        if (any(type(pos.get(axis)) is not int or not 0 <= pos[axis] < 100
                for axis in ('x', 'y'))
                or key != str(pos['x'] * 100 + pos['y'])):
            raise ValueError('熄日余径主图坐标不符合原生网格索引')
        positions.append(pos)
    max_x = max(pos['x'] for pos in positions)
    # A rightmost occupied node guarantees min Manhattan distance exactly two.
    anchor_y = min(pos['y'] for pos in positions if pos['x'] == max_x)
    points = [{'x': max_x + 2 + dx, 'y': anchor_y + dy} for dx, dy in _SLOTS]
    if any(point['x'] >= 100 or point['y'] >= 100 for point in points):
        raise ValueError('熄日余径兼容布局超出网格坐标范围')
    keys = [str(point['x'] * 100 + point['y']) for point in points]
    if any(key in nodes for key in keys):
        raise ValueError('熄日余径兼容布局与已有节点冲突')
    additions = {}
    for index, (key, point) in enumerate(zip(keys, points)):
        node = {'pos': point, 'next': [deepcopy(other) for other in points
                if abs(other['x'] - point['x']) + abs(other['y'] - point['y']) == 1],
                'type': STORY if index == _BUTTON else 16,
                'refresh': {'count': 0, 'cost': 0}, 'visibility': 3}
        if index == _CARTOGRAPHY:
            node['type'] = EVENT
        if index in _BATTLES:
            # Match this project's explicit 20/80 offline battle preference.
            is_elite = rng.random() >= 0.2
            node['type'] = 2 if is_elite else 1
            node['stage'] = rng.choice(elite if is_elite else normal)
            node['visibility'] = 2
        additions[key] = node
    state = {'version': VERSION, 'compatibility': True, 'zone': zone,
             'nodeKeys': keys, 'buttonNode': keys[_BUTTON],
             'cartographyNode': keys[_CARTOGRAPHY],
             'entryNode': keys[0],
             'grayPitNode': keys[_BUTTON], 'grayPitStage': GRAY_PIT,
             'buttonScene': BUTTON_SCENE, 'grayPitWon': False}
    nodes.update(additions)
    private.setdefault(STATE_KEY, {})[str(zone)] = state
    return state


def transfer_target(current, private, position):
    """Resolve the explicit offline jump into/out of the isolated island.

    The native evidence says the island cannot be reached by walking, but the
    local client protocol exposes only node movement. This explicit offline
    compatibility jump bridges that gap without adding a graph edge or
    spending movement points. Its first return point is saved privately.
    """
    cursor = (current.get('player') or {}).get('cursor') or {}
    zone_num = cursor.get('zone')
    state = state_for(private, zone_num)
    if not isinstance(state, dict) or not isinstance(position, dict):
        return None
    nodes = ((current.get('map') or {}).get('zones') or {}).get(str(zone_num), {}).get('nodes') or {}
    key = str(position.get('x', -1) * 100 + position.get('y', -1))
    node = nodes.get(key)
    if not isinstance(node, dict) or node.get('pos') != position:
        return None
    cursor_pos = cursor.get('position')
    cursor_key = (str(cursor_pos['x'] * 100 + cursor_pos['y'])
                  if isinstance(cursor_pos, dict) else None)
    island = set(state.get('nodeKeys') or [])
    if cursor_key in island:
        return_pos = state.get('returnPosition')
        if (isinstance(return_pos, dict) and position == return_pos
                and key not in island):
            return {'kind': 'return', 'key': key, 'node': node,
                    'position': deepcopy(position), 'state': state}
        return None
    if key != state.get('entryNode') or key not in island:
        return None
    if cursor_key not in nodes or cursor_key in island:
        return None
    return {'kind': 'enter', 'key': key, 'node': node,
            'position': deepcopy(position), 'state': state,
            'returnPosition': deepcopy(cursor_pos)}


def route_transfer_target(current, private, route):
    """Resolve a direct native route jump without accepting intermediate hops."""
    if (not isinstance(route, list) or not route or len(route) > 2
            or any(not isinstance(key, str) for key in route)):
        return None
    cursor = (current.get('player') or {}).get('cursor') or {}
    origin = cursor.get('position')
    if not isinstance(origin, dict):
        return None
    origin_key = _key(origin)
    if len(route) == 2 and route[0] != origin_key:
        return None
    nodes = (((current.get('map') or {}).get('zones') or {}).get(
        str(cursor.get('zone')), {}).get('nodes') or {})
    node = nodes.get(route[-1])
    if not isinstance(node, dict) or not isinstance(node.get('pos'), dict):
        return None
    return transfer_target(current, private, node['pos'])


def record_vehicle_transfer(current, private, position):
    """Keep the return anchor when a valid vehicle jumps across the island boundary."""
    cursor = (current.get('player') or {}).get('cursor') or {}
    state = state_for(private, cursor.get('zone'))
    origin = cursor.get('position')
    if not isinstance(state, dict) or not isinstance(origin, dict) or not isinstance(position, dict):
        return
    island = set(state.get('nodeKeys') or [])
    origin_in_island = _key(origin) in island
    destination_in_island = _key(position) in island
    if not origin_in_island and destination_in_island:
        state['returnPosition'] = deepcopy(origin)
        state['entered'] = True
    elif origin_in_island and not destination_in_island:
        state['entered'] = False


def commit_transfer(private, transfer):
    """Persist the one non-walking entry/return point after validation."""
    if not isinstance(transfer, dict) or transfer.get('kind') not in ('enter', 'return'):
        raise ValueError('熄日余径传送记录无效')
    state = transfer.get('state')
    if not isinstance(state, dict) or state_for(private, state.get('zone')) is not state:
        # JSON rehydration may not preserve object identity; validate by value.
        stored = state_for(private, state.get('zone')) if isinstance(state, dict) else None
        if not isinstance(stored, dict) or stored.get('version') != VERSION:
            raise ValueError('熄日余径传送状态已失效')
        state = stored
    if transfer['kind'] == 'enter':
        origin = transfer.get('returnPosition')
        if not isinstance(origin, dict):
            raise ValueError('熄日余径入口缺少返回位置')
        # Each valid entry starts from the player's current main-map node.
        # Reusing the first entry's anchor strands later visits or returns
        # the player to a different location.
        state['returnPosition'] = deepcopy(origin)
        state['entered'] = True
    else:
        state['entered'] = False


def open_button(current, detail, private, node):
    """Open the table-defined Big Red Button on this generated island."""
    cursor = (current.get('player') or {}).get('cursor') or {}
    zone = cursor.get('zone')
    state = state_for(private, zone)
    if (not state or not eligible(current, zone)
            or cursor.get('position') != node.get('pos')
            or node.get('type') != STORY
            or button_at(private, zone, _key(node.get('pos') or {})) is not state
            or state.get('buttonPressed') is True
            or current.get('player', {}).get('pending')):
        return False
    from .rogue6ending4 import _button_scene
    current['player']['pending'] = [_button_scene(
        detail, BUTTON_SCENE, ('choice_ro6_end4_1', 'choice_ro6_end4_2'))]
    current['player']['state'] = 'PENDING'
    state['buttonOpened'] = True
    grid = (((current.get('module') or {}).get('gridZone') or {}).get(
        'zones', {}).get(f'zone_{zone}', {}).get('nodes', {}).get(
            str(node['pos']['x'] * 100 + node['pos']['y'])))
    if isinstance(grid, dict):
        grid['state'] = 1
    return True


def handles_button(current, private):
    cursor = (current.get('player') or {}).get('cursor') or {}
    zone = cursor.get('zone')
    state = state_for(private, zone)
    queue = (current.get('player') or {}).get('pending') or []
    scene = ((queue[0].get('content') or {}).get('scene') or {}) if queue else {}
    key = (_key(cursor.get('position') or {}) if isinstance(cursor.get('position'), dict)
           else None)
    return (isinstance(state, dict) and state.get('buttonOpened') is True
            and key == state.get('buttonNode') and scene.get('id') in
            (BUTTON_SCENE, 'scene_ro6_end4_1', 'scene_ro6_end4_2')
            and bool(queue) and queue[0].get('type') == 'SCENE')


def select_button(current, detail, private, choice):
    """Resolve the island button through the same native scene/choice IDs."""
    if not handles_button(current, private):
        raise ValueError('当前不是熄日余径大红按钮事件')
    from .rogue6ending4 import _button_scene
    scene = current['player']['pending'][0]['content']['scene']
    if scene.get('choices', {}).get(choice) is not True:
        raise ValueError('大红按钮事件选项无效')
    zone = current['player']['cursor']['zone']
    state = state_for(private, zone)
    if scene.get('id') == BUTTON_SCENE:
        if choice == 'choice_ro6_end4_1':
            current['player']['pending'][0] = _button_scene(
                detail, 'scene_ro6_end4_1', ('choice_ro6_end4_3',))
            return 'stay'
        if choice == 'choice_ro6_end4_2':
            current['player']['pending'][0] = _button_scene(
                detail, 'scene_ro6_end4_2', ('choice_leave',))
            return 'stay'
        raise ValueError('大红按钮入口选项与主题表不一致')
    if scene.get('id') == 'scene_ro6_end4_2' and choice == 'choice_leave':
        current['player']['pending'].pop(0)
        current['player']['state'] = 'WAIT_MOVE'
        state['buttonOpened'] = False
        return 'stay'
    if scene.get('id') != 'scene_ro6_end4_1' or choice != 'choice_ro6_end4_3':
        raise ValueError('当前大红按钮场景不能触发灰坑战斗')
    key = state.get('buttonNode')
    node = current['map']['zones'][str(zone)]['nodes'].get(key)
    if (not isinstance(node, dict) or node.get('type') != STORY
            or not eligible(current, zone)):
        raise ValueError('灰坑战斗与熄日余径按钮不匹配')
    node['type'] = 1
    node['stage'] = GRAY_PIT
    state['buttonOpened'] = False
    state['buttonPressed'] = True
    current['player']['pending'] = []
    from .roguebattle import _prepare_battle_node
    _prepare_battle_node(current, detail, private, key, node)
    return 'battle'


def finish_button_event(current, private):
    if not handles_button(current, private):
        raise ValueError('当前不是熄日余径大红按钮事件')
    scene = current['player']['pending'][0]['content']['scene']
    if scene.get('id') != 'scene_ro6_end4_2':
        raise ValueError('大红按钮仍有待选择选项，不能跳过')
    current['player']['pending'].pop(0)
    current['player']['state'] = 'WAIT_MOVE'
    state_for(private, current['player']['cursor']['zone'])['buttonOpened'] = False
    return 'stay'


def on_battle(current, detail, private, *, node_key, stage_id, success,
              stats=None, now=0):
    """Record the island Gray Pit result; only the exact skill grants the contract."""
    zone = (current.get('player') or {}).get('cursor', {}).get('zone')
    state = state_for(private, zone)
    if (not isinstance(state, dict) or stage_id != GRAY_PIT
            or state.get('grayPitNode') != node_key
            or state.get('buttonPressed') is not True):
        return False
    state['grayPitWon'] = success is True
    from .rogue6ending4 import _sun_contract_skill_triggered
    triggered = success is True and _sun_contract_skill_triggered(stats)
    state['sunContractSkillTriggered'] = triggered
    if triggered and not _has(current, SUN_CONTRACT):
        from .rogueengine import add_relic
        add_relic(current, detail, SUN_CONTRACT, now)
    state['sunContractGranted'] = _has(current, SUN_CONTRACT)
    return True
