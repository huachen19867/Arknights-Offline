"""Temporary battle nodes for audited tree-sea encounter branches.

Only the two event battle pairs identified in the topic table are accepted.
The original encounter stays available until the victory reward is closed.
"""
from copy import deepcopy

_STAGES = {'ro6_t_1', 'ro6_t_2', 'ro6_t_3', 'ro6_e_t_3',
           'ro6_t_4', 'ro6_e_t_4', 'ro6_t_5', 'ro6_e_t_5'}
_ACTIVE = 'ordinaryEventBattle'
_REWARD = 'ordinaryEventBattleReward'
_BASE_REWARDS = {'ro6_t_1': (10, (2, 3)), 'ro6_t_2': (12, 2),
                 'ro6_t_3': (13, 2), 'ro6_e_t_3': (24, 3),
                 'ro6_t_4': (25, 3), 'ro6_e_t_4': (36, 3),
                 'ro6_t_5': (25, 4), 'ro6_e_t_5': (36, 8)}


def base_rewards(stage_id, rng=None, private=None):
    if stage_id in _BASE_REWARDS:
        exp, gold = _BASE_REWARDS[stage_id]
    else:
        state = (private or {}).get(_REWARD) or {}
        floor = state.get('nextFloor')
        if state.get('stageId') != stage_id or floor not in (4, 5):
            raise ValueError('特殊事件战斗奖励关卡未核实')
        from .rogueexp import base_rewards as floor_rewards
        exp, gold = floor_rewards(floor, 1)
    if isinstance(gold, tuple):
        from random import SystemRandom
        gold = (rng or SystemRandom()).choice(gold)
    return exp, gold


def experience(stage_id, private):
    from decimal import Decimal, ROUND_FLOOR
    from .rogueexp import EXP_NODES
    if stage_id in _BASE_REWARDS:
        exp = _BASE_REWARDS[stage_id][0]
    else:
        exp = base_rewards(stage_id, private=private)[0]
    multiplier = Decimal('1.1') ** sum(
        key in (private.get('outerUnlocked') or []) for key in EXP_NODES)
    return int((Decimal(exp) * multiplier).to_integral_value(rounding=ROUND_FLOOR))


def prepare(current, detail, private, stage_id, *, next_floor=None):
    if next_floor is None:
        valid = stage_id in _STAGES
    else:
        from .rogueexp import reward_zone
        from .rogueportalmap import stage_families
        valid = (next_floor in (4, 5) and next_floor == reward_zone(current, private) + 1
                 and stage_id in {item for family in stage_families(detail, next_floor).values()
                                  for item in family})
    if not valid or stage_id not in (detail.get('stages') or {}):
        raise ValueError('特殊事件战斗关卡未核实')
    if not isinstance(private, dict) or private.get(_ACTIVE) or private.get(_REWARD):
        raise ValueError('特殊事件战斗上下文冲突')
    staged, staged_private = deepcopy(current), deepcopy(private)
    cursor = staged['player']['cursor']
    key = str(cursor['position']['x'] * 100 + cursor['position']['y'])
    zone = staged['map']['zones'][str(cursor['zone'])]
    node = zone['nodes'][key]
    grid = staged['module']['gridZone']['zones'][zone['id']]['nodes'][key]
    if node.get('type') != 32 or staged_private.get('pursuit'):
        raise ValueError('特殊事件战斗不在当前不期而遇节点')
    staged_private[_ACTIVE] = {'zone': cursor['zone'], 'node': key,
        'stageId': stage_id, 'originalNode': deepcopy(node), 'originalGrid': deepcopy(grid)}
    if next_floor is not None:
        staged_private[_ACTIVE]['nextFloor'] = next_floor
    node['stage'] = stage_id
    from .roguebattle import _prepare_battle_node
    _prepare_battle_node(staged, detail, staged_private, key, node)
    from .rogue6ordinary import _commit
    _commit(current, staged)
    private.clear()
    private.update(staged_private)


def restore(current, private, *, node_key, stage_id, defer_reward):
    state = private.get(_ACTIVE)
    if state is None:
        return False
    if (not isinstance(state, dict) or state.get('node') != node_key
            or state.get('stageId') != stage_id
            or (stage_id not in _STAGES and not (
                state.get('nextFloor') in (4, 5)
                and stage_id.startswith(f"ro6_n_{state['nextFloor']}_")))
            or current['player']['cursor']['zone'] != state.get('zone')):
        raise ValueError('特殊事件战斗结算与原节点不一致')
    if defer_reward:
        private[_REWARD] = deepcopy(state)
    else:
        _restore_node(current, state)
    del private[_ACTIVE]
    return True


def _restore_node(current, state):
    zone = current['map']['zones'][str(state['zone'])]
    key = state['node']
    zone['nodes'][key] = deepcopy(state['originalNode'])
    current['module']['gridZone']['zones'][zone['id']]['nodes'][key] = deepcopy(state['originalGrid'])


def finish_reward(current, private):
    state = private.get(_REWARD)
    if not isinstance(state, dict):
        raise ValueError('特殊事件领奖缺少原节点上下文')
    cursor = current['player']['cursor']
    key = str(cursor['position']['x'] * 100 + cursor['position']['y'])
    if cursor['zone'] != state['zone'] or key != state['node']:
        raise ValueError('特殊事件领奖返回位置不一致')
    _restore_node(current, state)
    del private[_REWARD]
