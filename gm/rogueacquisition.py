"""Exact acquisition-time scrap effects whose pools are named in the table.

Pool identities, item kind, rarity and count are table-backed. Candidate weights
are not public; uniform draws from already implemented items are an explicit
offline policy. Callers own their transaction snapshot; no DB or service IO.
"""
import random


_ACQUISITION_POOLS = {
    # The first three weights are historical observed sample counts. G18 is
    # confirmed by PRTS as a possible marked-node drop but lacks a sample
    # weight; 1 is an explicit offline placeholder, not an official rate.
    'pool_scrap_7': ('GOODS', (
        ('rogue_6_scrap_G_09', 14), ('rogue_6_scrap_G_10', 18),
        ('rogue_6_scrap_G_11', 6), ('rogue_6_scrap_G_18', 1))),
    'pool_scrap_8': ('MOVE', (
        ('rogue_6_scrap_M_01', 1), ('rogue_6_scrap_M_02', 1),
        ('rogue_6_scrap_M_03', 1), ('rogue_6_scrap_M_04', 1),
        ('rogue_6_scrap_M_05', 1), ('rogue_6_scrap_M_07', 1))),
    'pool_scrap_9': ('GOODS', (
        ('rogue_6_scrap_G_02', 19), ('rogue_6_scrap_G_03', 11),
        ('rogue_6_scrap_G_04', 17), ('rogue_6_scrap_G_05', 32),
        ('rogue_6_scrap_G_06', 18), ('rogue_6_scrap_G_07', 17))),
}


def board(buff):
    return {entry['key']: entry.get('valueStr') if entry.get('valueStr') is not None
            else entry.get('value') for entry in buff.get('blackboard', [])}


def _require_scrap(current, config, now):
    if (current.get('game') or {}).get('theme') != 'rogue_6':
        raise ValueError('黑流树海获得类零件效果不能发到其他主题')
    scrap = (current.get('module') or {}).get('scrap')
    if not isinstance(scrap, dict) or not isinstance(scrap.get('inventory'), dict):
        raise ValueError('获得类效果缺少真实零件背包')
    if not isinstance(config, dict) or not isinstance(config.get('scrap'), dict):
        raise ValueError('获得类效果缺少真实零件模块定义')
    if type(now) is not int:
        raise ValueError('获得类效果取得时间无效')
    return scrap


def grant_pool(current, detail, config, item_id, count, *, now, rng=None):
    """Grant only audited tree-sea acquisition pools."""
    pool = _ACQUISITION_POOLS.get(item_id)
    if pool is None:
        return False
    _require_scrap(current, config, now)
    if type(count) is not int or count < 0 or count > 999:
        raise ValueError('获得类效果的零件数量无效')
    from .rogue6nodes import grant_scrap, scrap_kind
    kind, weighted = pool
    items = detail.get('items') or {}
    candidates = [iid for iid, _ in weighted if iid in items
                  and scrap_kind(detail, config, iid) == kind]
    if len(candidates) != len(weighted):
        raise ValueError(item_id + ' 候选缺少当前主题定义，未发放')
    rng = rng or random.SystemRandom()
    for _ in range(count):
        chosen = rng.choices(candidates, weights=[weight for _, weight in weighted], k=1)[0]
        grant_scrap(current, detail, config, chosen, now=now)
    # Preserve overflow so native capacity confirmation can resolve it.
    return True


def apply_buff(current, detail, config, buff, *, now):
    """Return True only when a known acquisition-only buff was fully handled."""
    if buff.get('key') != 'scrap_fill_up':
        return False
    scrap = _require_scrap(current, config, now)
    values = board(buff)
    iid = values.get('id')
    # The current table has exactly the blood-child G08 fill effect. Reject
    # arbitrary unknown fill semantics instead of replacing them with G08.
    if iid != 'rogue_6_scrap_G_08':
        raise ValueError('尚未核对的零件填满效果，未替换为其他物品')
    limit = scrap.get('limit')
    if type(limit) is not int or limit < 0:
        raise ValueError('零件箱容量无效，未按默认容量伪造填满')
    from .rogue6nodes import grant_scrap
    remaining = max(0, limit - len(scrap['inventory']))
    for _ in range(remaining):
        grant_scrap(current, detail, config, iid, now=now)
    return True
