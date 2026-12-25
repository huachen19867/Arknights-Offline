"""Proven Tree-Sea scrap combat leaves and positive native box rewards.

G17 is sent to the client's registered life-point modifier; settlement already
uses leftHp, so there is deliberately no second server-side damage deduction.
An opened tree is its successful skill log, never its death/actionKill quota.
The tree grants one component; the existing supported pool is offline policy.
"""
from copy import deepcopy
from functools import lru_cache
import json
from pathlib import Path

from .battlelogs import extra_info

TREE = 'trap_320_shtlbx'
NORMAL = 'trap_321_shnbox'
RARE = 'trap_322_shrbox'
_COLLECTED = (TREE, NORMAL, RARE)


def battle_buffs(current):
    """One native additive loss modifier per actual held G17 instance."""
    if current.get('game', {}).get('theme') != 'rogue_6':
        return []
    inventory = ((current.get('module') or {}).get('scrap') or {}).get('inventory')
    if not isinstance(inventory, dict):
        raise ValueError('黑流作战缺少真实零件背包')
    count = sum(isinstance(item, dict) and item.get('id') == 'rogue_6_scrap_G_17'
                for item in inventory.values())
    return ([{'key': 'level_life_point_modify_add',
              'blackboard': [{'key': 'value', 'value': count}]}] if count else [])


@lru_cache(maxsize=1)
def _catalogue():
    return json.loads((Path(__file__).parent / 'rlv2/data/rogue6_box_catalogue.json').read_text(encoding='utf8'))


def collected_boxes(detail, stage_id, stats, *, catalogue=None):
    """Positive skill/death logs, bounded by the selected real level catalogue.

    The bounds only reject impossible reports; an allowance alone awards zero.
    Tree skill completion and a tree destroyed by enemies are different events.
    """
    logs = extra_info(stats)
    found = {}
    for trap in _COLLECTED:
        # Box kill and tree opening actions use SIMPLE with target id and
        # explicit key. Preserve older two-component snapshots. For trees,
        # the key must be the opening skill's own key, not a death event.
        short_key = 'SIMPLE,' + trap
        long_key = short_key + ',' + trap
        if (short_key in logs and long_key in logs
                and logs[short_key] != logs[long_key]):
            raise ValueError('战场箱子新旧日志计数冲突')
        count = logs.get(long_key, logs.get(short_key, 0))
        if type(count) is not int or not 0 <= count <= 999:
            raise ValueError('战场箱子原生取得计数无效')
        if count:
            found[trap] = count
    if not found:
        return {}
    catalogue = _catalogue() if catalogue is None else catalogue
    level_id = (detail.get('stages', {}).get(stage_id) or {}).get('levelId')
    record = (catalogue.get('levels') or {}).get(level_id)
    if not isinstance(record, dict) or record.get('levelId') != level_id:
        raise ValueError('当前作战缺少真实箱子目录，未猜测拾取来源')
    caps = record.get('boxInfo') or {}
    for trap, count in found.items():
        maximum = caps.get(trap, 0)
        if type(maximum) is not int or count > maximum:
            raise ValueError('战场取得箱子数量超过该关卡真实可能实例')
    total = record.get('maximumBoxSlots')
    if type(total) is not int or sum(found.values()) > total:
        raise ValueError('战场取得箱子总数超过该关卡真实可能随机点')
    return found


def append_rewards(current, detail, module_config, active, stats, rewards, *, rng,
                   body=None, catalogue=None):
    """Append actual pickups in the host's accepted-victory replay transaction.

    body is the plain HTTP battleFinish body (rlv2Data is outside AES). Its
    snapshot format is not needed to prove a pickup: clients may send an
    opaque snapshot rather than JSON. Only positive tree skill logs determine
    rewards. Caller owns replay idempotency and persists this battle's receipt.
    """
    if current.get('game', {}).get('theme') != 'rogue_6':
        return {}
    found = collected_boxes(detail, active['stageId'], stats, catalogue=catalogue)
    if not found:
        return {'collected': {}, 'granted': []}
    staged = deepcopy(rewards)
    granted = []
    from .roguerewards import next_reward_index

    def append(item_id, count, source):
        staged.append({'index': next_reward_index(staged),
                       'items': [{'sub': 0, 'id': item_id, 'count': count}],
                       'done': False, 'exDrop': True, 'exDropSrc': ''})
        granted.append({'source': source, 'id': item_id, 'count': count})

    gold = found.get(NORMAL, 0) * 2 + found.get(RARE, 0) * 5
    if gold:
        append(detail['gameConst']['goldItemId'], gold, 'destroyed_growing_boxes')
    if found.get(TREE):
        from .roguerewards import supported_scrap_pool
        pool = supported_scrap_pool(detail, module_config)
        if not pool:
            raise ValueError('丰饶树冢没有已接入零件候选，未消耗拾取记录')
        for _ in range(found[TREE]):
            append(rng.choice(pool), 1, TREE)
    rewards[:] = staged
    return {'collected': found, 'granted': granted}
