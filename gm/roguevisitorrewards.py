"""Battle-only visitor rewards from positive native settlement counters.

HP_ZERO/FALLDOWN count defeats. The Sarkaz chorus also drops on exit.
The hidden explorer has its own positive SIMPLE,<unit>,exit log, emitted by
CheckUnitAlive at ON_GAME_OVER. Missing death rows are never survival proof.
The caller must invoke this only inside an accepted victory's existing replay
transaction. No persistence, network, spawn rolls or account IO occur here.
"""
from copy import deepcopy

# PRTS unit pages explicitly specify one collectible per defeated instance.
VISITORS = frozenset(('enemy_2001_duckmi', 'enemy_2002_bearmi',
                      'enemy_2034_sythef', 'enemy_2085_skzjxd'))
EXPLORERS = frozenset(('trap_344_shadvr', 'trap_345_shadvt',
                       'trap_348_shadvr2', 'trap_349_shadvt2'))
ORDINARY_EXPLORERS = frozenset(('trap_344_shadvr', 'trap_348_shadvr2'))


def action_kill_rows(body):
    """Decode proven PC row ordering without guessing sub-scheduler identity.

FetchGameOverBattleSnapshot writes waveI, fragI, actionI, count, omitting
ActionID.subSchedulerI. These rows may be useful to match a checked stage
catalogue, but are not sufficient to resolve arbitrary sub-scheduler collisions.
Visitor rewards therefore use the native enemy-ID death counters below.
"""
    from .rogueboxes import inspect_finish_snapshot
    snapshot = inspect_finish_snapshot(body)
    rows = snapshot['actionKill']
    if any(len(row) != 4 or row[3] < 0 for row in rows):
        raise ValueError('原生actionKill不是已核对的四列击杀统计')
    return [{'wave': row[0], 'fragment': row[1], 'action': row[2],
             'killedCount': row[3]} for row in rows]


def visitor_kills(detail, stats, *, include_chorus=False):
    """Extract native positive death counters, once per enemy/reason key."""
    if not isinstance(stats, dict):
        return {}
    rows = stats.get('enemyStats')
    if rows is None:
        return {}
    if not isinstance(rows, list) or len(rows) > 10000:
        raise ValueError('特殊访客敌人统计格式无效')
    allowed = VISITORS.intersection((detail.get('gameConst') or {}).get('mimicEnemyIds') or [])
    found, seen = {}, set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('Key'), dict):
            continue
        key = row['Key']; enemy = key.get('enemyId'); reason = key.get('counterType')
        if type(reason) is str:
            reason = {'HP_ZERO': 0, 'FALLDOWN': 1, 'REACH_EXIT': 2, 'DEADLIKE_REACH_EXIT': 4}.get(reason)
        chorus = include_chorus and enemy == 'enemy_2093_skzams'
        if (type(reason) is not int or (not chorus and enemy not in allowed)
                or reason not in ((0, 1, 2, 4) if chorus else (0, 1))):
            continue
        count = row.get('Value')
        if type(count) is not int or not 0 <= count <= 999:
            raise ValueError('特殊访客击杀数量无效')
        identity = (enemy, reason)
        if identity in seen:
            raise ValueError('特殊访客击杀统计重复')
        seen.add(identity)
        # One shadow can be reported by both death-like and exit counters.
        found[enemy] = max(found.get(enemy, 0), count) if chorus else found.get(enemy, 0) + count
    if sum(found.values()) > 999:
        raise ValueError('特殊访客击杀总数无效')
    return {enemy: count for enemy, count in sorted(found.items()) if count}


def explorer_events(stats):
    """Read the exact native SIMPLE log; do not infer from victory or skills.

The native ListDict JSON serializer emits an object. Each explorer's on-game-
over exit log is a positive final-alive fact. On-owner-finish killed is kept
separate so death/revival routing may consume it without confusing enemies.
"""
    result = {'alive': [], 'dead': []}
    from .battlelogs import extra_info
    rows = extra_info(stats)
    for unit in sorted(EXPLORERS):
        for event, field in (('exit', 'alive'), ('killed', 'dead')):
            key = f'SIMPLE,{unit},{event}'
            value = rows.get(key, 0)
            if type(value) is not int or not 0 <= value <= 999:
                raise ValueError('探险者原生事件计数无效')
            if value:
                result[field].append(unit)
    # An explorer cannot both finish alive and have finished this battle.
    if set(result['alive']).intersection(result['dead']):
        raise ValueError('探险者同场存活和死亡统计冲突')
    return result


def apply_explorer_events(private, stats, *, detail=None):
    """Persist native positive death features; call within accepted settlement.

First-generation ordinary/Gray-Pit tokens trigger dead_1; revived-generation
tokens trigger dead_2. Living units never remove a prior death feature or
create an ending contract. The existing altar consumes dead_1 when reviving.
"""
    events = explorer_events(stats)
    features = private.get('rogue6Features')
    if features is not None and not isinstance(features, dict):
        raise ValueError('探险者本局特征状态无效')
    additions = {}
    for unit in events['dead']:
        suffix = ('1' if unit in ('trap_344_shadvr', 'trap_345_shadvt') else '2')
        additions[f'rogue_6_feature_adventurer_dead_{suffix}'] = True
    if detail is not None and additions.get('rogue_6_feature_adventurer_dead_1'):
        definition = (detail.get('relics') or {}).get('rogue_6_feature_adventurer_dead_1') or {}
        # Resolve only the real table's first-death immediate FEATURE reward.
        # The altar consumes dead_1; its acquired disable feature must survive.
        for buff in definition.get('buffs', []):
            if buff.get('key') != 'immediate_reward':
                continue
            board = {row.get('key'): row for row in buff.get('blackboard', [])}
            feature_id = (board.get('id') or {}).get('valueStr')
            count = (board.get('count') or {}).get('value')
            if (feature_id == 'rogue_6_feature_adventurer_disable'
                    and type(count) in (int, float) and count == 1
                    and feature_id in (detail.get('relics') or {})):
                additions[feature_id] = True
    if additions:
        private.setdefault('rogue6Features', {}).update(additions)
    return events


def battle_buffs(current, detail, private):
    """Forward only real hidden-group-disable leaves from active run features."""
    if current.get('game', {}).get('theme') != 'rogue_6':
        return []
    features = private.get('rogue6Features') or {}
    if not isinstance(features, dict):
        raise ValueError('探险者本局特征状态无效')
    result, seen = [], set()
    # Other feature families keep their own dispatchers; do not duplicate them.
    allowed = ('rogue_6_feature_adventurer_dead_1',
               'rogue_6_feature_adventurer_dead_2',
               'rogue_6_feature_adventurer_disable')
    for feature_id in allowed:
        if features.get(feature_id) is not True:
            continue
        definition = (detail.get('relics') or {}).get(feature_id) or {}
        for buff in definition.get('buffs', []):
            if buff.get('key') != 'level_hidden_group_disable':
                continue
            board = {row.get('key'): row for row in buff.get('blackboard', [])}
            group = (board.get('key') or {}).get('valueStr')
            if isinstance(group, str) and group and group not in seen:
                seen.add(group); result.append(deepcopy(buff))
    return result


def append_rewards(current, detail, active, stats, rewards, *, rng,
                   explorer_reward_count=0, unlocked_ids=()):
    """Append persisted visible rewards; the selected pool is offline policy.

    Enemy quantities are documented. Explorer amounts are explicitly supplied
    by the caller's documented offline rule; the native exit log proves survival,
    not its server-side drop table. Pool identities reuse the supported relic
pool, with choices already on this reward page removed to avoid duplicates.
"""
    from .roguerewards import relic_pool, next_reward_index
    kills = visitor_kills(detail, stats, include_chorus=current['game']['theme'] == 'rogue_4')
    explorers = (explorer_events(stats) if current.get('game', {}).get('theme') == 'rogue_6'
                 else {'alive': [], 'dead': []})
    if type(explorer_reward_count) is not int or not 0 <= explorer_reward_count <= 10:
        raise ValueError('探险者额外奖励规则无效')
    planned = [('TREASURE', count, enemy) for enemy, count in kills.items()]
    if explorer_reward_count:
        for unit in explorers['alive']:
            if unit in ORDINARY_EXPLORERS:
                planned.append(('ADVENTURER_EXTRA', explorer_reward_count, unit))
    used = {item.get('id') for reward in rewards for item in reward.get('items', [])}
    pool = [item for item in relic_pool(current, detail, unlocked_ids=unlocked_ids)
            if item not in used]
    staged = deepcopy(rewards)
    kettle = 'rogue_6_relic_legacy_1'
    kettle_count = 0
    if current.get('game', {}).get('theme') == 'rogue_6':
        for owned in (current.get('inventory', {}).get('relic') or {}).values():
            if isinstance(owned, dict) and owned.get('id') == kettle:
                count = owned.get('count', 1)
                if type(count) is not int or count < 0:
                    raise ValueError('热水壶库存数量无效')
                kettle_count += count
        for row in staged:
            for item in row.get('items', []):
                if item.get('id') == kettle and not row.get('done'):
                    count = item.get('count', 1)
                    if type(count) is not int or count < 0:
                        raise ValueError('热水壶待领奖数量无效')
                    kettle_count += count
        if kettle_count >= 100:
            pool = [item_id for item_id in pool if item_id != kettle]
    granted = []
    for tag, count, source in planned:
        for _ in range(count):
            if pool:
                item_id = rng.choice(pool)
                pool.remove(item_id)
            elif (current.get('game', {}).get('theme') == 'rogue_6'
                  and kettle_count < 100 and kettle in detail.get('relics', {})
                  and kettle in detail.get('items', {})):
                # The published catalogue uses this repeatable fallback once
                # the collectible pool is exhausted, up to 100 held in total.
                item_id = kettle
            else:
                break
            if item_id == kettle:
                kettle_count += 1
            staged.append({'index': next_reward_index(staged),
                           'items': [{'sub': 0, 'id': item_id, 'count': 1}],
                           'done': False, 'exDrop': True, 'exDropSrc': tag})
            granted.append({'source': source, 'itemId': item_id, 'tag': tag})
    rewards[:] = staged
    return {'visitorKills': kills, 'explorers': explorers, 'granted': granted}
