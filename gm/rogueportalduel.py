"""Tree-sea fair duels: real scenes, native result log and dedicated loot.

PRTS provides reward classes, not hidden probabilities. Random draws inside
those classes are an explicit offline policy. Native selection happens inside
the battle; the submitted preview squad is never treated as the chosen pair.
"""
from decimal import Decimal, ROUND_FLOOR
import re

DUEL = 262144
STAGES = ('ro6_duel_1', 'ro6_duel_2')
_RESULT = re.compile(r'DETAILED,([123]),([123]),rlv2_duel_result')


def open_node(current, detail, private, node, rng):
    if current['game']['theme'] != 'rogue_6' or node.get('type') != DUEL:
        return False
    stage = node.get('duelStage')
    if stage not in STAGES:
        raise ValueError('狭路相逢缺少已冻结的真实关卡')
    number = stage[-1]
    private['duelEvent'] = {'stageId': stage, 'node': str(node['pos']['x'] * 100 + node['pos']['y']),
                             'zone': current['player']['cursor']['zone']}
    _scene(current, detail, f'scene_ro6_sala{number}_enter',
           [f'choice_ro6_sala{number}_1', f'choice_ro6_sala{number}_2'])
    return True


def _scene(current, detail, sid, choices):
    if sid not in detail['choiceScenes'] or any(c != 'choice_leave' and c not in detail['choices'] for c in choices):
        raise ValueError('狭路相逢缺少原生事件定义')
    current['player']['pending'] = [{'type': 'SCENE', 'content': {'scene': {
        'id': sid, 'choices': dict.fromkeys(choices, True),
        'choiceAdditional': {c: {'rewards': [], 'costs': []} for c in choices}},
        'done': False, 'popReport': False}}]
    current['player']['state'] = 'PENDING'


def handles(current, private):
    q = current['player']['pending']
    return bool(private.get('duelEvent') and q and q[0]['type'] == 'SCENE'
                and str(q[0]['content']['scene']['id']).startswith('scene_ro6_sala'))


def select(current, detail, private, choice):
    if not handles(current, private):
        raise ValueError('当前没有狭路相逢事件')
    scene = current['player']['pending'][0]['content']['scene']
    if scene['choices'].get(choice) is not True:
        raise ValueError('狭路相逢选项不可用')
    ctx = private['duelEvent']
    prefix = f"choice_ro6_sala{ctx['stageId'][-1]}_"
    if choice in (prefix + '1', prefix + '2'):
        number = choice[-1]
        _scene(current, detail, f"scene_ro6_sala{ctx['stageId'][-1]}_{number}",
               [prefix + '3'] if number == '1' else ['choice_leave'])
        return 'stay'
    if choice == 'choice_leave':
        current['player']['pending'] = []
        private.pop('duelEvent')
        return 'advance'
    if choice == prefix + '3':
        cursor = current['player']['cursor']
        if cursor['zone'] != ctx['zone']:
            raise ValueError('狭路相逢与当前区域不一致')
        node = current['map']['zones'][str(ctx['zone'])]['nodes'][ctx['node']]
        if node['pos'] != cursor['position'] or node.get('duelStage') != ctx['stageId']:
            raise ValueError('狭路相逢与当前节点不一致')
        node['stage'] = ctx['stageId']
        current['player']['pending'] = []
        from .roguebattle import _prepare_battle_node
        _prepare_battle_node(current, detail, private, ctx['node'], node)
        private.pop('duelEvent')
        return 'battle'
    raise ValueError('狭路相逢分支未接入')


def result(stats, decoded, active):
    """Read precisely the native GameMode log, never infer a duel from HP."""
    if active.get('nodeType') != DUEL or active['stageId'] not in STAGES:
        return None
    from .battlelogs import extra_info
    info = extra_info(stats)
    results = []
    chars = set()
    for key, value in info.items():
        if type(value) is not int or value <= 0 or not isinstance(key, str):
            continue
        match = _RESULT.fullmatch(key)
        if match:
            results.append(tuple(map(int, match.groups())))
        if key.startswith('SIMPLE,') and key.endswith(',duel_candle_battle'):
            char = key[len('SIMPLE,'):-len(',duel_candle_battle')]
            if char and ',' not in char:
                chars.add(char)
    if len(results) != 1:
        # Explicit abandonment is a loss. Missing/malformed win evidence must
        # not mint rewards or permanently ban the entire preview squad.
        if decoded.get('giveUp') == 1 or decoded.get('interrupt') == 1:
            return {'group': None, 'win': False, 'characters': []}
        raise ValueError('狭路相逢结算缺少唯一对手及胜败记录，未结算或扣血')
    group, outcome = results[0]
    win = (outcome == 3 and decoded.get('completeState') in (2, 3)
           and decoded.get('giveUp') == 0 and decoded.get('interrupt') == 0)
    if win and (not chars or not chars.issubset(set(active.get('squadCharIds', [])))):
        raise ValueError('狭路相逢正式出战记录与本次编队不一致')
    return {'group': group, 'win': win, 'characters': sorted(chars)}


def experience(private, stage):
    from .rogueexp import EXP_NODES
    base = 13 if stage == STAGES[0] else 18
    return int((Decimal(base) * Decimal('1.1') ** sum(
        k in private.get('outerUnlocked', []) for k in EXP_NODES)).to_integral_value(rounding=ROUND_FLOOR))


def rewards(current, detail, module_config, outcome, rng, *, unlocked_ids=()):
    if not outcome['win']:
        return []
    from .roguerewards import class_ticket_pool, relic_pool, supported_scrap_pool
    rows = []
    def append(item):
        rows.append({'index': str(len(rows)), 'items': [
            {'sub': 0, 'id': item, 'count': 6 if item == 'rogue_6_gold' else 1}],
            'done': False, 'exDrop': False, 'exDropSrc': ''})
    append('rogue_6_gold')
    tickets = class_ticket_pool(current, detail)
    if not tickets:
        raise ValueError('狭路相逢缺少已接入的职业招募券')
    for _ in range(2):
        append(rng.choice(tickets))
    if outcome['group'] == 3:
        pool = relic_pool(current, detail, unlocked_ids=unlocked_ids)
        if not pool:
            kettle = 'rogue_6_relic_legacy_1'
            if kettle not in (detail.get('relics') or {}) or kettle not in (detail.get('items') or {}):
                raise ValueError('狭路相逢缺少热水壶兜底定义')
            pool = [kettle]
    else:
        rarities = {'NORMAL', 'RARE'} if outcome['group'] == 1 else {'RARE', 'SUPER_RARE'}
        pool = [item for item in supported_scrap_pool(detail, module_config)
                if detail['items'].get(item, {}).get('rarity') in rarities]
    if not pool:
        raise ValueError('狭路相逢当前奖励类别没有可兑现道具')
    append(rng.choice(pool))
    return rows
