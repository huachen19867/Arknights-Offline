"""Table-backed fourth-ending route compatibility for the Black-flow Tree Sea.

The Sun Prayer (final_7) only opens the isolated Sunpath on floors III–V. Its
Big Red Button and Gray Pit are handled by ``rogue6sunpath``; the fourth-ending
terminal area is entered only after that battle grants the Sun Contract
(final_8). The terminal map remains an explicitly offline linear compatibility
layout because the official procedural topology is unavailable locally.
"""
from copy import deepcopy

SUN_PRAYER = 'rogue_6_relic_final_7'
SUN_CONTRACT = 'rogue_6_relic_final_8'
BLUEPRINT = 'rogue_6_relic_final_10'
GRAY_PIT = 'ro6_s_1'
FINAL_BOSS = 'ro6_b_7'
HARD_BOSS = 'ro6_b_7_b'
ENDING = 'ro6_ending_4'
ROUTE_KEY = 'ending4Route'


def _has(current, item_id):
    return any(isinstance(row, dict) and row.get('id') == item_id and not row.get('used')
               for row in (current.get('inventory', {}).get('relic') or {}).values())


def eligible(current):
    return ((current.get('game') or {}).get('theme') == 'rogue_6'
            and _has(current, SUN_CONTRACT))


def _legacy_button_route_allowed(current, private):
    """Keep already-saved pre-v4 terminal maps playable without minting routes."""
    route = private.get(ROUTE_KEY) if isinstance(private, dict) else None
    return (isinstance(route, dict) and route.get('version', 0) < 4
            and bool(route.get('buttonNode'))
            and (current.get('game') or {}).get('theme') == 'rogue_6'
            and _has(current, SUN_PRAYER))


def _boss_stage(current, detail):
    if not _has(current, BLUEPRINT):
        return FINAL_BOSS
    for buff in ((detail.get('relics') or {}).get(BLUEPRINT) or {}).get('buffs', []):
        if buff.get('key') != 'change_stage':
            continue
        board = {row.get('key'): row.get('valueStr')
                 for row in buff.get('blackboard', []) if isinstance(row, dict)}
        if board.get('from') == FINAL_BOSS and board.get('to') == HARD_BOSS:
            return HARD_BOSS
    raise ValueError('生命蓝图缺少真实熄日困难关卡替换定义')


def enter_zone7(current, detail, private, *, now=0, module_config=None, rng=None):
    """Enter the terminal area after the Sunpath Gray Pit grants its Contract."""
    if not eligible(current):
        raise ValueError('第四结局路线缺少祭日之契，未进入盲目者所见')
    boss_stage = _boss_stage(current, detail)
    stages = detail.get('stages') or {}
    if ('zone_7' not in (detail.get('zones') or {})
            or ENDING not in (detail.get('endings') or {})
            or boss_stage not in stages):
        raise ValueError('当前主题表缺少第四结局区域、首领或结局定义')
    # Reuse the existing offline 20/80 normal/emergency preference. Missing
    # native stages fail before any current expedition state is changed.
    pairs = [('ro6_n_7_1', 'ro6_e_7_1'), ('ro6_n_7_2', 'ro6_e_7_2')]
    if any(stage not in stages for pair in pairs for stage in pair):
        raise ValueError('盲目者所见缺少当前主题真实作战定义')
    from random import SystemRandom
    generator = rng or SystemRandom()
    selected = [pair[0] if generator.random() < 0.2 else pair[1] for pair in pairs]
    # The Gray Pit belongs to the Sunpath island and is already completed
    # before final_8 can be obtained. Do not repeat its button/event in the
    # terminal area. Keep only two table-backed area battles and the boss.
    specs = [('303', 3, 268435456, None),
             ('403', 4, 2 if selected[0] == pairs[0][1] else 1, selected[0]),
             ('503', 5, 2 if selected[1] == pairs[1][1] else 1, selected[1]),
             ('603', 6, 4, boss_stage)]
    nodes = {}
    for index, (key, x, node_type, stage) in enumerate(specs):
        node = {'pos': {'x': x, 'y': 3},
                'next': ([{'x': specs[index + 1][1], 'y': 3}]
                         if index + 1 < len(specs) else []),
                'type': node_type, 'refresh': {'count': 0, 'cost': 0},
                'visibility': 0}
        if stage is not None:
            node['stage'] = stage
        nodes[key] = node

    current.setdefault('map', {}).setdefault('zones', {})['7'] = {
        'id': 'zone_7', 'nodes': nodes, 'variation': [], 'zoneType': 'NORMAL'}
    grid = current.setdefault('module', {}).setdefault('gridZone', {})
    grid.setdefault('zones', {})['zone_7'] = {'nodes': {
        key: {'content': {'savage': None, 'shop': None},
              'state': 2 if key == '303' else 0, 'show': True}
        for key in nodes}}
    from .roguepursuit import initial_steps
    grid['stepRemain'] = initial_steps(private, 7)
    grid['needConfirmStepZero'] = False
    current['player']['cursor'] = {'zone': 7, 'position': {'x': 3, 'y': 3}}
    current['player']['state'] = 'WAIT_MOVE'
    private.setdefault('zoneLayouts', {})['7'] = {
        'version': 'ending4_linear_v2', 'entrance': '303', 'exit': '603',
        'exits': ['603'], 'templateId': None}
    private.setdefault('cleared', {})['7'] = ['303']
    private[ROUTE_KEY] = {'version': 4, 'zone': 7,
                          'bossNode': '603',
                          'bossStage': boss_stage, 'bossWon': False}
    private['routeComplete'] = False
    from .roguebattle import _record_cursor
    _record_cursor(current)
    from .rogueexploration import initialize_visibility
    initialize_visibility(current, private, detail=detail,
                          config=module_config, rng=generator)


_BUTTON_SCENES = {'scene_ro6_end4_enter', 'scene_ro6_end4_1',
                  'scene_ro6_end4_2'}


def _button_scene(detail, scene_id, choice_ids):
    if scene_id not in (detail.get('choiceScenes') or {}):
        raise ValueError('大红按钮缺少真实场景: ' + scene_id)
    if any(choice not in (detail.get('choices') or {}) for choice in choice_ids):
        raise ValueError('大红按钮缺少真实选项')
    return {'type': 'SCENE', 'content': {'scene': {
        'id': scene_id, 'choices': {choice: True for choice in choice_ids},
        'choiceAdditional': {choice: {'rewards': [], 'costs': []}
                             for choice in choice_ids}},
        'done': False, 'popReport': False}}


def open_node(current, detail, private, node):
    route = private.get(ROUTE_KEY) if isinstance(private, dict) else None
    cursor = current.get('player', {}).get('cursor') or {}
    key = str(node.get('pos', {}).get('x', -1) * 100
               + node.get('pos', {}).get('y', -1))
    if (not isinstance(route, dict) or route.get('zone') != 7
            or cursor.get('zone') != 7 or cursor.get('position') != node.get('pos')
            or key != route.get('buttonNode') or node.get('type') != 32768
            or not _legacy_button_route_allowed(current, private)):
        return False
    current['player']['pending'] = [_button_scene(
        detail, 'scene_ro6_end4_enter',
        ('choice_ro6_end4_1', 'choice_ro6_end4_2'))]
    current['player']['state'] = 'PENDING'
    route['buttonOpened'] = True
    grid = current['module']['gridZone']['zones']['zone_7']['nodes'].get(key)
    if grid:
        grid['state'] = 1
    return True


def handles(current, private):
    route = private.get(ROUTE_KEY) if isinstance(private, dict) else None
    queue = (current.get('player') or {}).get('pending') or []
    if not isinstance(route, dict) or route.get('zone') != 7 or not queue:
        return False
    scene = ((queue[0].get('content') or {}).get('scene') or {})
    cursor = current.get('player', {}).get('cursor') or {}
    key = str(cursor.get('position', {}).get('x', -1) * 100
               + cursor.get('position', {}).get('y', -1))
    return (queue[0].get('type') == 'SCENE' and scene.get('id') in _BUTTON_SCENES
            and cursor.get('zone') == 7 and key == route.get('buttonNode'))


def select_choice(current, detail, private, choice):
    if not handles(current, private):
        raise ValueError('当前不是第四结局大红按钮事件')
    scene = current['player']['pending'][0]['content']['scene']
    if scene.get('choices', {}).get(choice) is not True:
        raise ValueError('大红按钮事件选项无效')
    if scene.get('id') == 'scene_ro6_end4_2' and choice == 'choice_leave':
        current['player']['pending'].pop(0)
        current['player']['state'] = 'WAIT_MOVE'
        return 'stay'
    if scene['id'] == 'scene_ro6_end4_enter':
        if choice == 'choice_ro6_end4_1':
            current['player']['pending'][0] = _button_scene(
                detail, 'scene_ro6_end4_1', ('choice_ro6_end4_3',))
            return 'stay'
        if choice == 'choice_ro6_end4_2':
            current['player']['pending'][0] = _button_scene(
                detail, 'scene_ro6_end4_2', ('choice_leave',))
            return 'stay'
        raise ValueError('大红按钮入口选项与当前主题表不一致')
    if scene['id'] != 'scene_ro6_end4_1' or choice != 'choice_ro6_end4_3':
        raise ValueError('当前大红按钮场景不能触发灰坑战斗')
    route = private[ROUTE_KEY]
    key = route['buttonNode']
    node = current['map']['zones']['7']['nodes'][key]
    if (node.get('type') != 32768
            or not _legacy_button_route_allowed(current, private)):
        raise ValueError('灰坑战斗与命运所指节点不匹配')
    node['type'] = 1
    node['stage'] = GRAY_PIT
    route['buttonOpened'] = False
    route['buttonPressed'] = True
    # on_battle 的灰坑分支按 grayPitNode 匹配结算节点；legacy 路由
    # （version<4）此键可能缺失，缺失会让结算无论胜负都抛错死锁。
    route['grayPitNode'] = key
    current['player']['pending'] = []
    from .roguebattle import _prepare_battle_node
    _prepare_battle_node(current, detail, private, key, node)
    return 'battle'


def finish_event(current, private):
    if not handles(current, private):
        raise ValueError('当前不是第四结局大红按钮事件')
    scene = current['player']['pending'][0]['content']['scene']
    if scene.get('id') != 'scene_ro6_end4_2':
        raise ValueError('大红按钮仍有待选择选项，不能跳过')
    current['player']['pending'].pop(0)
    current['player']['state'] = 'WAIT_MOVE'
    return 'stay'


def _sun_contract_skill_triggered(stats):
    """Recognize the table-backed 240-SP explorer skill in battle statistics.

    `skillTrigStats` is a native ListCounterPool of {Key, Value} rows. The
    exact character/skill pairs come from the two hidden explorer tokens in
    ro6_s_1; their table descriptions say that the skill force-ends the stage.
    A regular stage win alone is not evidence that the explorer survived.
    """
    if not isinstance(stats, dict):
        return False
    expected = {
        ('trap_345_shadvt', 'sktok_shadvt'),
        ('trap_349_shadvt2', 'sktok_shadvt2'),
    }
    rows = stats.get('skillTrigStats')
    if not isinstance(rows, list):
        return False
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('Key'), dict):
            continue
        key = row['Key']
        count = row.get('Value')
        if ((key.get('charId'), key.get('skillId')) in expected
                and type(count) is int and count > 0):
            return True
    return False


def on_battle(current, private, *, node_key, stage_id, success, stats=None,
              detail=None, now=0):
    route = private.get(ROUTE_KEY) if isinstance(private, dict) else None
    if not isinstance(route, dict):
        return False
    if stage_id == GRAY_PIT:
        if (route.get('grayPitNode') != node_key or not route.get('buttonPressed')
                or current.get('player', {}).get('cursor', {}).get('zone') != 7):
            raise ValueError('灰坑战斗与大红按钮事件不匹配')
        route['grayPitWon'] = success is True
        triggered = success is True and _sun_contract_skill_triggered(stats)
        route['sunContractSkillTriggered'] = triggered
        if triggered and not _has(current, SUN_CONTRACT):
            if not isinstance(detail, dict):
                raise ValueError('灰坑结算缺少主题表，未授予祭日之契')
            from .rogueengine import add_relic
            add_relic(current, detail, SUN_CONTRACT, now)
        route['sunContractGranted'] = _has(current, SUN_CONTRACT)
        return True
    if stage_id not in (FINAL_BOSS, HARD_BOSS):
        return False
    if (not eligible(current) or route.get('bossNode') != node_key
            or route.get('bossStage') != stage_id
            or current.get('player', {}).get('cursor', {}).get('zone') != 7):
        raise ValueError('第四结局战斗与盲目者所见首领节点不匹配')
    route['bossWon'] = success is True and _has(current, SUN_CONTRACT)
    route['bossClearedWithoutContract'] = success is True and not _has(
        current, SUN_CONTRACT)
    return True


def after_node_cleared(current, detail, private, node_key):
    route = private.get(ROUTE_KEY) if isinstance(private, dict) else None
    if (not isinstance(route, dict) or route.get('bossNode') != node_key
            or current.get('player', {}).get('cursor', {}).get('zone') != 7):
        return False
    if not eligible(current) or route.get('bossWon') is not True:
        if route.get('bossClearedWithoutContract') is True:
            private.pop(ROUTE_KEY, None)
            private['routeComplete'] = True
        return False
    if ENDING not in (detail.get('endings') or {}):
        raise ValueError('第四结局编号不在当前主题定义中')
    private.pop(ROUTE_KEY, None)
    current['player']['toEnding'] = ENDING
    current['player']['chgEnding'] = True
    private['routeComplete'] = True
    return True
