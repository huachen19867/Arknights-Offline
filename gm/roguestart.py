"""Black-flow-tree-sea opening support and cross-run cradle carry.

Only table-backed starting rewards are offered. Cultivation legacy rates are
not present in the public Excel, so their compatibility chance is a named
offline setting rather than a claim about the official server.
"""
from copy import deepcopy
import random


# PRTS identifies legacyPool but does not publish its weights. Keep this
# conservative and visible; the value can be tuned without changing protocol.
LEGACY_COMPAT_CHANCE = 0.20
_BASE = tuple(f'choice_ro6_startbuff_{n}' for n in range(1, 7))
_SUPPORTED_LEGACY = {'rogue_6_legacy_01', 'rogue_6_legacy_01_1', 'rogue_6_legacy_01_2',
    'rogue_6_legacy_02', 'rogue_6_legacy_02_1', 'rogue_6_legacy_02_2',
    'rogue_6_legacy_03', 'rogue_6_legacy_04', 'rogue_6_legacy_05',
    'rogue_6_legacy_06', 'rogue_6_legacy_07', 'rogue_6_legacy_08', 'rogue_6_legacy_09'}
_BLUE = {
    'rogue_6_legacy_04': 'choice_ro6_startbuff_7',
    'rogue_6_legacy_05': 'choice_ro6_startbuff_8',
    'rogue_6_legacy_06': 'choice_ro6_startbuff_9',
    'rogue_6_legacy_07': 'choice_ro6_startbuff_10',
    'rogue_6_legacy_08': 'choice_ro6_startbuff_11',
    'rogue_6_legacy_09': 'choice_ro6_startbuff_12',
}


def _legacy_groups(ids):
    return [item_id for item_id in ids if item_id in (
        'rogue_6_legacy_01', 'rogue_6_legacy_01_1', 'rogue_6_legacy_01_2',
        'rogue_6_legacy_02', 'rogue_6_legacy_02_1', 'rogue_6_legacy_02_2',
        'rogue_6_legacy_03', 'rogue_6_legacy_04', 'rogue_6_legacy_05',
        'rogue_6_legacy_06', 'rogue_6_legacy_07', 'rogue_6_legacy_08',
        'rogue_6_legacy_09')]


def _grant_initial_gifts(current, detail, legacy_ids):
    gifts = []
    prop = current['player']['property']
    for item_id in _legacy_groups(legacy_ids):
        if item_id.startswith('rogue_6_legacy_01'):
            prop['gold'] += 5
            gifts.append({'id': 'rogue_6_gold', 'count': 5, 'sub': 0})
        elif item_id.startswith('rogue_6_legacy_02'):
            prop['population']['max'] += 1
            gifts.append({'id': 'rogue_6_population', 'count': 1, 'sub': 0})
    return gifts


def _relic_pool(current, detail, rarity, *, unlocked_ids=()):
    from .roguerewards import relic_pool
    return [rid for rid in relic_pool(current, detail, unlocked_ids=unlocked_ids)
            if (detail.get('items', {}).get(rid) or {}).get('rarity') == rarity]


def _move_pool(detail, config):
    from .rogue6nodes import scrap_kind
    from .roguerewards import supported_scrap_pool
    return [iid for iid in supported_scrap_pool(detail, config)
            if scrap_kind(detail, config, iid) == 'MOVE']


def _support_actions(current, detail, config, ids, rng, *, unlocked_ids=()):
    actions = {}
    normal = _relic_pool(current, detail, 'NORMAL', unlocked_ids=unlocked_ids)
    rare = _relic_pool(current, detail, 'SUPER_RARE', unlocked_ids=unlocked_ids)
    from .roguerewards import relic_pool
    any_relic = relic_pool(current, detail, unlocked_ids=unlocked_ids)
    moves = _move_pool(detail, config)
    for choice in _BASE:
        n = int(choice.rsplit('_', 1)[1])
        if n == 1 and normal:
            actions[choice] = {'kind': 'relic', 'id': rng.choice(normal)}
        elif n == 2:
            actions[choice] = {'kind': 'gold', 'count': 8}
        elif n == 3 and current['player']['property']['gold'] >= 6:
            actions[choice] = {'kind': 'rent'}
        elif n == 4 and any_relic:
            actions[choice] = {'kind': 'hp_relic', 'id': rng.choice(any_relic)}
        elif n == 5 and moves:
            actions[choice] = {'kind': 'scrap', 'id': rng.choice(moves)}
        elif n == 6 and rare and current['module']['scrap']['limit'] > 1:
            actions[choice] = {'kind': 'weight_relic', 'id': rng.choice(rare)}

    relic_for_choice = {
        7: 'rogue_6_start_1', 8: 'rogue_6_start_2',
        9: 'rogue_6_start_3', 10: 'rogue_6_start_4',
        11: 'rogue_6_start_5', 12: 'rogue_6_start_6',
    }
    for choice in (_BLUE[item] for item in ids if item in _BLUE):
        n = int(choice.rsplit('_', 1)[1])
        relic_id = relic_for_choice.get(n)
        if relic_id and relic_id in detail.get('relics', {}):
            actions[choice] = {'kind': 'relic', 'id': relic_id}
    return actions


def queue_after_initial_relic(current, private, detail, config, *, rng=None):
    """Consume prior-run legacy once and queue native opening-support events."""
    if (current.get('game') or {}).get('theme') != 'rogue_6':
        return
    rng = rng or random.SystemRandom()
    carry = private.pop('startCarry', {})
    legacy_ids = _legacy_groups(carry.get('legacy', []))
    gifts = _grant_initial_gifts(current, detail, legacy_ids)
    passed = max(0, int(carry.get('passedZones', 0)))
    blue = [item_id for item_id in legacy_ids if item_id in _BLUE]
    support_eligible = passed >= 2
    unresolved = [item_id for item_id in legacy_ids
                  if item_id not in ('rogue_6_legacy_01', 'rogue_6_legacy_01_1', 'rogue_6_legacy_01_2',
                                     'rogue_6_legacy_02', 'rogue_6_legacy_02_1', 'rogue_6_legacy_02_2')
                  and (not support_eligible or item_id not in _SUPPORTED_LEGACY)]
    if unresolved:
        private.setdefault('carryByTheme', {}).setdefault('rogue_6', {
            'passedZones': passed, 'legacy': []})['legacy'] = unresolved
    if support_eligible:
        from .roguerewards import unlocked_relic_ids
        actions = _support_actions(current, detail, config, blue, rng,
                                   unlocked_ids=unlocked_relic_ids(private))
        pool = list(actions)
        if len(pool) > 3:
            forced = [cid for cid in pool if cid.startswith('choice_ro6_startbuff_')
                      and int(cid.rsplit('_', 1)[1]) >= 7]
            ordinary = [cid for cid in pool if cid not in forced]
            offered = rng.sample(ordinary, min(3, len(ordinary))) + forced
        else:
            offered = pool
        if offered:
            queue = current['player']['pending']
            old_pending = len(queue)
            insert = []
            if gifts:
                insert.append({'type': 'GAME_INIT_GIFT', 'content': {
                    'initGift': {'step': [2, old_pending + 3], 'items': gifts}}})
            support_type = 'GAME_INIT_SUPPORT_MULTI' if 'rogue_6_legacy_03' in legacy_ids else 'GAME_INIT_SUPPORT'
            scene = {'id': 'scene_ro6_startbuff_enter',
                     'choices': {cid: True for cid in offered}}
            support = {'step': [3 if gifts else 2, old_pending + (3 if gifts else 2)],
                       'scene': scene}
            if support_type == 'GAME_INIT_SUPPORT_MULTI':
                support['scene']['chance'] = 2
            else:
                scene['choiceAdditional'] = {cid: {'costs': [], 'rewards': []} for cid in offered}
            insert.append({'type': support_type, 'content': {'initSupport' if support_type ==
                'GAME_INIT_SUPPORT' else 'initSupportMulti': support}})
            queue[0:0] = insert
            total = old_pending + len(insert) + 1  # include already-selected relic
            for index, event in enumerate(queue):
                payload = event.get('content') or {}
                key = {'GAME_INIT_RECRUIT_SET': 'initRecruitSet',
                       'GAME_INIT_RECRUIT': 'initRecruit'}.get(event.get('type'))
                if key and isinstance(payload.get(key), dict):
                    payload[key]['step'] = [total - len(queue) + index + 1, total]
            private['startSupportActions'] = actions
            private['startSupportMultiRemain'] = 2 if support_type == 'GAME_INIT_SUPPORT_MULTI' else 1
    elif gifts:
        queue = current['player']['pending']
        total = len(queue) + 2
        queue.insert(0, {'type': 'GAME_INIT_GIFT', 'content': {
            'initGift': {'step': [2, total], 'items': gifts}}})
        for index, event in enumerate(queue):
            payload = event.get('content') or {}
            key = {'GAME_INIT_RECRUIT_SET': 'initRecruitSet',
                   'GAME_INIT_RECRUIT': 'initRecruit'}.get(event.get('type'))
            if key and isinstance(payload.get(key), dict):
                payload[key]['step'] = [total - len(queue) + index + 1, total]


def select_support(current, detail, config, private, choice_id, *, now):
    queue = current['player'].get('pending') or []
    if (not queue or queue[0].get('type') not in
            ('GAME_INIT_SUPPORT', 'GAME_INIT_SUPPORT_MULTI')):
        raise ValueError('当前没有开局支援选择')
    if not isinstance(choice_id, str):
        raise ValueError('开局支援选项无效')
    content = queue[0]['content']
    key = 'initSupport' if queue[0]['type'] == 'GAME_INIT_SUPPORT' else 'initSupportMulti'
    scene = content[key]['scene']
    if scene['choices'].get(choice_id) is not True:
        raise ValueError('开局支援选项不存在或已经选择')
    action = (private.get('startSupportActions') or {}).get(choice_id)
    if not action:
        raise ValueError('开局支援效果缺失，没有消耗选择次数')
    prop = current['player']['property']
    kind = action['kind']
    if kind == 'gold':
        prop['gold'] += action['count']
    elif kind == 'rent':
        if prop['gold'] < 6:
            raise ValueError('源石锭不足，没有消耗开局支援')
        prop['gold'] -= 6
        current['module']['scrap']['limit'] += 2
    elif kind in ('hp_relic', 'weight_relic'):
        if kind == 'hp_relic':
            hp = prop['hp']
            hp['max'] = max(1, hp['max'] - 2)
            hp['current'] = max(1, min(hp['current'] - 2, hp['max']))
        else:
            if current['module']['scrap']['limit'] <= 1:
                raise ValueError('零件箱容量不足，没有消耗开局支援')
            current['module']['scrap']['limit'] -= 1
        from .rogueengine import add_relic
        from .roguerewards import unlocked_relic_ids
        add_relic(current, detail, action['id'], now, module_config=config,
                  unlocked_ids=unlocked_relic_ids(private))
    elif kind == 'relic':
        from .rogueengine import add_relic
        from .roguerewards import unlocked_relic_ids
        add_relic(current, detail, action['id'], now, module_config=config,
                  unlocked_ids=unlocked_relic_ids(private))
    elif kind == 'scrap':
        from .rogue6nodes import grant_scrap
        grant_scrap(current, detail, config, action['id'], now=now)
    else:
        raise ValueError('开局支援效果类型无效')
    del scene['choices'][choice_id]
    private['startSupportActions'].pop(choice_id, None)
    remain = max(0, int(private.get('startSupportMultiRemain', 1)) - 1)
    private['startSupportMultiRemain'] = remain
    if queue[0]['type'] == 'GAME_INIT_SUPPORT_MULTI' and remain > 0:
        scene['chance'] = remain
        if scene['choices']:
            return
    queue.pop(0)
    private.pop('startSupportActions', None)
    private.pop('startSupportMultiRemain', None)
    current['player']['state'] = 'INIT' if queue else 'WAIT_MOVE'


def repair_initial_state(current):
    """Keep the opening controller active until its queued phases finish.

    Previous support/gift callbacks switched to the dungeon event controller
    while GAME_INIT_RECRUIT_SET was still first in the queue. No reward is
    replayed and no pending choice is consumed by this repair.
    """
    if (current.get('game') or {}).get('theme') != 'rogue_6':
        return
    player = current.get('player') or {}
    queue = player.get('pending') or []
    if (queue and queue[0].get('type', '').startswith('GAME_INIT_')
            and player.get('state') == 'PENDING'):
        player['state'] = 'INIT'


def carry_from_run(private, *, passed_zones):
    """Return the next-run carry without touching outer progression records."""
    carry = deepcopy(private.get('carryByTheme') or {})
    theme = private.get('theme')
    if theme != 'rogue_6':
        return carry
    slot = carry.setdefault(theme, {'passedZones': 0, 'legacy': []})
    slot['passedZones'] = max(int(slot.get('passedZones', 0)), int(passed_zones))
    deferred = (((private.get('cultivation') or {}).get('deferredLegacy')) or [])
    for item_id in deferred:
        if item_id in _legacy_groups([item_id]):
            slot.setdefault('legacy', []).append(item_id)
    slot['legacy'] = _legacy_groups(slot.get('legacy', []))
    return carry
