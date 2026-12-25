"""Table-backed doll route for Phantom, after the doll has been acquired.

This module does not invent event spawn/unlock rules. Map replacement follows
the held relic's exact change_stage board. Ending selection requires an actual
successful boss battle and closing its rewards, never merely holding the doll.
"""
from copy import deepcopy
import re

DOLL = 'rogue_1_relic_m16'
SOURCE = 'ro1_b_6'
BOSS = 'ro1_b_7'
ENDING = 'ro_ending_2'
_RECEIPT = 'rogue1Ending2Victory'


def apply_choice_effect(current, detail, choice_id):
    """Exact official-text hope semantics; unrelated ODPY cost shapes untouched."""
    expected = {'choice_side1_1': ('消耗1希望及等量上限', -1),
                'choice_side1_2': ('获得1希望', 1)}
    if ((current.get('game') or {}).get('theme') != 'rogue_1'
            or choice_id not in expected):
        return False
    text, delta = expected[choice_id]
    description = (detail.get('choices', {}).get(choice_id) or {}).get('description') or ''
    if re.sub(r'<[^>]*>', '', description) != text:
        raise ValueError('解脱事件希望效果与当前主题表不匹配，未扣除资源')
    population = current['player']['property']['population']
    maximum, spent = population.get('max'), population.get('cost')
    if type(maximum) is not int or type(spent) is not int or maximum < spent:
        raise ValueError('希望状态无效，未处理解脱事件')
    if delta < 0 and maximum - spent < 1:
        raise ValueError('希望不足，无法选择该选项')
    population['max'] = maximum + delta
    return True


def _eligible(current, detail):
    if ((current.get('game') or {}).get('theme') != 'rogue_1'
            or (current.get('game') or {}).get('mode') != 'NORMAL'
            or ENDING not in (detail.get('endings') or {})
            or BOSS not in (detail.get('stages') or {})):
        return False
    if not any(r.get('id') == DOLL and not r.get('used') for r in
               (current.get('inventory', {}).get('relic') or {}).values()):
        return False
    for buff in (detail.get('relics', {}).get(DOLL) or {}).get('buffs') or []:
        board = {r.get('key'): r.get('valueStr') for r in buff.get('blackboard') or []}
        if buff.get('key') == 'change_stage' and board.get('from') == SOURCE and board.get('to') == BOSS:
            return True
    return False


def sync_boss_nodes(current, detail, private):
    """Repair generated floor V before returning its map; do not change ending.

    Repeated calls are inert. Completed and in-flight battle nodes are excluded
    so restoring an old expedition cannot rewrite its actual battle history.
    """
    if not _eligible(current, detail):
        return 0
    zone = (current.get('map', {}).get('zones') or {}).get('5') or {}
    cleared = (private.get('cleared') or {}).get('5') or []
    active = private.get('battle') or {}
    cursor = current.get('player', {}).get('cursor') or {}
    prepared = private.get('preparedNode') if cursor.get('zone') == 5 else None
    position = cursor.get('position') or {}
    reward_node = None
    if (cursor.get('zone') == 5 and type(position.get('x')) is int
            and type(position.get('y')) is int
            and any(p.get('type') == 'BATTLE_REWARD' for p in
                    current.get('player', {}).get('pending') or [])):
        reward_node = str(position['x'] * 100 + position['y'])
    count = 0
    for key, node in (zone.get('nodes') or {}).items():
        if (key in cleared or key == prepared or key == reward_node
                or (active.get('zone') == 5 and active.get('node') == key)
                or node.get('type') != 4 or node.get('stage') != SOURCE):
            continue
        node['stage'] = BOSS
        count += 1
    return count


def after_battle(current, detail, private, *, node_key, stage_id, success):
    """Called only after the engine validated the saved active battle result."""
    if (success is not True or stage_id != BOSS or not _eligible(current, detail)
            or (current.get('player', {}).get('cursor') or {}).get('zone') != 5):
        return False
    node = (current.get('map', {}).get('zones', {}).get('5', {}).get('nodes') or {}).get(node_key) or {}
    if node.get('type') != 4 or node.get('stage') != BOSS:
        raise ValueError('伤心的大锁胜利与当前第五层首领节点不匹配')
    private[_RECEIPT] = {'zone': 5, 'node': node_key, 'stage': stage_id}
    return True


def after_node_cleared(current, detail, private, node_key):
    """Select ending 2 once the verified boss's rewards have been closed."""
    receipt = private.get(_RECEIPT)
    if (not isinstance(receipt, dict) or receipt.get('node') != node_key
            or receipt.get('zone') != 5 or receipt.get('stage') != BOSS
            or not _eligible(current, detail)
            or current.get('player', {}).get('cursor', {}).get('zone') != 5):
        return False
    node = (current.get('map', {}).get('zones', {}).get('5', {}).get('nodes') or {}).get(node_key) or {}
    if node.get('stage') != BOSS or node.get('type') != 4:
        raise ValueError('伤心的大锁结算节点与已验证胜利不匹配')
    current['player']['toEnding'] = ENDING
    current['player']['chgEnding'] = True
    private['routeComplete'] = True
    # Preserve a private receipt for idempotent closure; never create outer data.
    private[_RECEIPT] = {**deepcopy(receipt), 'settled': True}
    return True
