"""Table-filtered offline roguelike battle rewards, without persistence.

Item identities and metadata come from the selected theme's current table.
The public table does not publish the server's drop pools or rarity weights:
the base gold, one class ticket and normal/elite relic chance below are explicit
offline compatibility rules, not official probabilities. Stage capsuleProb,
vutresProb and boxProb describe battlefield objects, not collected rewards.
"""
from copy import deepcopy
import random

_DIMENSION_RELICS = frozenset(('rogue_6_relic_cargo_5', 'rogue_6_relic_cargo_6'))


def dimension_unlocked(private):
    """Only a recorded successful dimension-reconstruction ending counts."""
    return _DIMENSION_RELICS if (isinstance(private, dict)
            and private.get('dimensionEndingCleared') is True) else frozenset()


def unlocked_relic_ids(private):
    if isinstance(private, dict):
        theme = private.get('theme')
        if theme == 'rogue_1':
            return frozenset(private.get('phantomUnlockedRelics', ()))
        if theme in ('rogue_2', 'rogue_3', 'rogue_4', 'rogue_5'):
            return frozenset(private.get('themeUnlockedRelics', ()))
    unlocked = set(dimension_unlocked(private))
    if isinstance(private, dict):
        records = private.get('collectionUnlockedRelics')
        if isinstance(records, list):
            unlocked.update(item for item in records
                            if isinstance(item, str) and item.startswith('rogue_6_relic_'))
    if isinstance(private, dict) and private.get('partnerMeetingRelicUnlocked') is True:
        unlocked.add('rogue_6_relic_legacy_99')
    # The native Tree-Sea bank table unlocks 金酒之杯 at 250 cumulative
    # deposits. The transaction owner refreshes this snapshot from outer.bank.
    bank = private.get('bankSnapshot') if isinstance(private, dict) else None
    total = bank.get('totalPut') if isinstance(bank, dict) else None
    if type(total) is int and total >= 250:
        unlocked.add('rogue_6_relic_legacy_60')
    return frozenset(unlocked)


def snapshot_phantom_collection(user, private):
    outer = ((user.get('rlv2') or {}).get('outer') or {}).get('rogue_1') or {}
    records = (outer.get('collect') or {}).get('relic') or {}
    private['phantomUnlockedRelics'] = sorted(
        key for key, row in records.items() if key.startswith('rogue_1_relic_')
        and isinstance(row, dict) and type(row.get('state')) is int and row['state'] in (1, 2))


def snapshot_theme_collection(user, private, theme):
    if theme == 'rogue_1':
        snapshot_phantom_collection(user, private)
        return
    if theme not in ('rogue_2', 'rogue_3', 'rogue_4', 'rogue_5'):
        return
    outer = ((user.get('rlv2') or {}).get('outer') or {}).get(theme) or {}
    records = (outer.get('collect') or {}).get('relic') or {}
    prefix = f'{theme}_relic_'
    private['themeUnlockedRelics'] = sorted(
        key for key, row in records.items() if isinstance(key, str) and key.startswith(prefix)
        and isinstance(row, dict) and type(row.get('state')) is int and row['state'] in (1, 2))


def preserve_dimension_unlock(source, target, brief=None):
    """Preserve the proven clear across new games, abandonment and settlement."""
    prior = isinstance(source, dict) and source.get('dimensionEndingCleared') is True
    win = (isinstance(brief, dict) and type(brief.get('success')) is int
           and brief['success'] == 1 and brief.get('theme') == 'rogue_6'
           and brief.get('mode') == 'NORMAL' and brief.get('ending') == 'ro6_ending_2')
    if prior or win:
        target['dimensionEndingCleared'] = True
    if isinstance(source, dict) and source.get('partnerMeetingRelicUnlocked') is True:
        target['partnerMeetingRelicUnlocked'] = True


def recover_dimension_collection(user, target):
    """Native collection state 1/2 is independent proof of this unlock."""
    outer = (((user.get('rlv2') or {}).get('outer') or {}).get('rogue_6') or {})
    records = ((outer.get('collect') or {}).get('relic') or {})
    if not isinstance(records, dict):
        raise ValueError('黑流树海藏品图鉴数据无效')
    # Archive status: LOCKED=0, UNATTAINED=1, ATTAINED=2. Restrict the
    # snapshot to the current theme; relic_pool still enforces item type,
    # ending exclusions, acquisition support and currently held instances.
    target['collectionUnlockedRelics'] = sorted(
        item_id for item_id, entry in records.items()
        if isinstance(item_id, str) and item_id.startswith('rogue_6_relic_')
        and isinstance(entry, dict) and type(entry.get('state')) is int
        and entry['state'] in (1, 2))
    if any(isinstance(records.get(iid), dict)
           and type(records[iid].get('state')) is int
           and records[iid]['state'] in (1, 2) for iid in _DIMENSION_RELICS):
        target['dimensionEndingCleared'] = True
    meeting = records.get('rogue_6_relic_legacy_99')
    if (isinstance(meeting, dict) and type(meeting.get('state')) is int
            and meeting['state'] in (1, 2)):
        target['partnerMeetingRelicUnlocked'] = True


def record_acquired_relics(user, before, current, detail):
    """Record acquisitions in themes whose normal exploration updates the archive."""
    theme = (current.get('game') or {}).get('theme')
    if theme not in ('rogue_1', 'rogue_2', 'rogue_3', 'rogue_4', 'rogue_5', 'rogue_6'):
        return {}
    if theme != 'rogue_6' and current['game'].get('mode') != 'NORMAL':
        return {}
    outer = ((user.get('rlv2') or {}).get('outer') or {}).get(theme)
    if not isinstance(outer, dict):
        return {}
    previous = ((before or {}).get('inventory') or {}).get('relic') or {}
    inventory = ((current.get('inventory') or {}).get('relic') or {})
    if not isinstance(previous, dict) or not isinstance(inventory, dict):
        raise ValueError('藏品图鉴缺少有效背包数据')
    obtained = set()
    for key, item in inventory.items():
        if not isinstance(item, dict):
            continue
        item_id = item.get('id')
        old = previous.get(key)
        if (isinstance(old, dict) and old.get('id') == item_id
                and old.get('ts') == item.get('ts')):
            continue
        if ((detail.get('items', {}).get(item_id) or {}).get('type') == 'RELIC'
                and item_id in (detail.get('relics') or {})):
            obtained.add(item_id)
    if not obtained:
        return {}
    collection = outer.setdefault('collect', {})
    if not isinstance(collection, dict):
        raise ValueError('藏品图鉴数据无效')
    records = collection.setdefault('relic', {})
    if not isinstance(records, dict):
        raise ValueError('藏品图鉴记录无效')
    changed = {}
    for item_id in sorted(obtained):
        old = records.get(item_id)
        if old is not None and not isinstance(old, dict):
            raise ValueError('藏品图鉴条目无效')
        if isinstance(old, dict) and type(old.get('state')) is int and old['state'] == 2:
            continue
        record = deepcopy(old) if isinstance(old, dict) else {'progress': []}
        record['state'] = 2
        records[item_id] = record
        changed[item_id] = deepcopy(record)
    return changed


def next_reward_index(rewards):
    """Choose a fresh native numeric index, including after sparse entries."""
    indices = []
    for row in rewards:
        index = row.get('index') if isinstance(row, dict) else None
        if not isinstance(index, str) or not index.isdigit():
            raise ValueError('战斗奖励编号无效，未追加奖励')
        indices.append(int(index))
    return str(max(indices, default=-1) + 1)


def unsupported_pool_relics(detail):
    """Compatibility name: filter all unsupported acquisition rewards.

    Used by shops, battle rewards and initial bands. Combat buffs and ordinary
    FEATURE definitions without immediate_reward are deliberately untouched.
    """
    from .rogueimmediate import relic_reason
    return {rid for rid, definition in (detail.get('relics') or {}).items()
            if relic_reason(detail, definition, seen=(rid,))}


# V080 marks the Sami reconstruction penalties and route items as NONE.
# Acquisition through the corresponding story choice remains unrestricted.
_ROUTE_RELICS = frozenset({
    *(f'rogue_2_relic_grace_{n}' for n in (83, 84, 85, 86, 88, 89, 90)),
    *(f'rogue_2_relic_curse_{n}' for n in (7, 8, 9, 10)),
    *(f'rogue_3_relic_boss_{n}' for n in ('1', '2', '2b', '4a', '4b')),
})


def curse_pool(current, detail, *, exclude_used=False):
    """Keep random curses separate from explicit ending choices."""
    from .rogueimmediate import relic_reason
    prefix = current['game']['theme'] + '_relic_curse_'
    held = {row.get('id') for row in current['inventory']['relic'].values()
            if exclude_used or not row.get('used')}
    return sorted(key for key, row in detail['relics'].items()
                  if key.startswith(prefix) and key not in _ROUTE_RELICS and key not in held
                  and detail['items'].get(key, {}).get('subType') == 'CURSE'
                  and not relic_reason(detail, row))


def relic_pool(current, detail, *, unlocked_ids=()):
    """Conservative positive relic candidates, never bands/system/ending items.

    No unlock ownership is inferred from a localized description. A caller with
    verified unlock state may explicitly supply its unlocked item IDs.
    """
    inventory = (current.get('inventory', {}).get('relic') or {}).values()
    owned = {entry.get('id') for entry in inventory if not entry.get('used')}
    if (current.get('game') or {}).get('theme') == 'rogue_6':
        kettle = 'rogue_6_relic_legacy_1'
        counts = [entry.get('count', 1) for entry in
                  (current.get('inventory', {}).get('relic') or {}).values()
                  if isinstance(entry, dict) and entry.get('id') == kettle]
        if any(type(count) is not int or count < 0 for count in counts):
            raise ValueError('热水壶库存数量无效')
        if sum(counts) >= 100:
            owned.add(kettle)
    unlocked = set(unlocked_ids)
    blocked = unsupported_pool_relics(detail)
    if (current.get('game') or {}).get('theme') == 'rogue_1':
        # 长生者宝盒 lists a specific acquisition for each of these entries.
        # Ordinary non-shop relics without such a restriction remain eligible.
        blocked.update('rogue_1_relic_' + suffix for suffix in (
            'a01', 'r01', 'n01', 'n02',
            *(f'm{n:02}' for n in range(1, 22)), *(f'c{n:02}' for n in range(1, 17))))
    definitions = detail.get('relics') or {}
    return sorted(item_id for item_id, item in (detail.get('items') or {}).items()
                  if item_id in definitions and item_id not in owned
                  and item_id not in blocked and item_id not in _ROUTE_RELICS
                  and '_relic_curse_' not in item_id
                  and item.get('type') == 'RELIC'
                  and item.get('subType') in (None, 'NONE')
                  and item.get('rarity') in ('NORMAL', 'RARE', 'SUPER_RARE')
                  and '_final_' not in item_id and '_ending_' not in item_id
                  and (not item.get('unlockCondDesc') or item_id in unlocked))


def class_ticket_pool(current, detail):
    """Only ordinary full-rarity class vouchers, excluding special offers."""
    theme = current['game']['theme']
    professions = {'pioneer', 'warrior', 'tank', 'sniper', 'caster',
                   'support', 'medic', 'special'}
    return sorted(ticket_id for ticket_id, definition in
                  (detail.get('recruitTickets') or {}).items()
                  if ticket_id in {f'{theme}_recruit_ticket_{p}' for p in professions}
                  and len(definition.get('professionList') or []) == 1
                  and not definition.get('extraFreeRarity')
                  and not definition.get('extraEliteNum')
                  and definition.get('rarity') == 'ALL')


def add_note_relic_rewards(current, detail, rewards, *, rng, base_points=0, unlocked_ids=()):
    """Add baseline and user-requested layer chance, retaining overflow."""
    theme = current['game']['theme']
    note_layers = 0
    if theme == 'rogue_6':
        for owned in (current.get('inventory', {}).get('relic') or {}).values():
            if isinstance(owned, dict) and owned.get('id') == 'rogue_6_relic_cargo_14' and not owned.get('used'):
                layer = owned.get('layer', 0)
                if type(layer) is not int or layer < 0:
                    raise ValueError('黑流树海笔记叠层数据无效')
                note_layers += layer
    offered = {item.get('id') for row in rewards for item in row.get('items', [])}
    relics = [iid for iid in relic_pool(current, detail, unlocked_ids=unlocked_ids) if iid not in offered]
    kettle = 'rogue_1_relic_r01' if theme == 'rogue_1' else 'rogue_6_relic_legacy_1'
    kettle_count = 0
    if theme == 'rogue_6':
        for owned in (current.get('inventory', {}).get('relic') or {}).values():
            if isinstance(owned, dict) and owned.get('id') == kettle:
                amount = owned.get('count', 1)
                if type(amount) is not int or amount < 0:
                    raise ValueError('热水壶库存数量无效')
                kettle_count += amount
        for row in rewards:
            if not row.get('done'):
                for item in row.get('items', []):
                    if item.get('id') == kettle:
                        amount = item.get('count', 1)
                        if type(amount) is not int or amount < 0:
                            raise ValueError('热水壶待领奖数量无效')
                        kettle_count += amount
        if kettle_count >= 100:
            relics = [iid for iid in relics if iid != kettle]
    guaranteed, remainder = divmod(base_points + 10 * note_layers, 100)
    count = (guaranteed + (1 if remainder and rng.random() < remainder / 100 else 0)
             if (relics or note_layers or (theme == 'rogue_1' and kettle in detail.get('relics', {})) or
                 (theme == 'rogue_6' and base_points > 0 and kettle_count < 100)) else 0)
    for _ in range(count):
        if relics:
            picked = rng.choice(relics)
            relics.remove(picked)
        elif theme == 'rogue_1':
            picked = kettle
        elif theme == 'rogue_6' and (note_layers or base_points) and kettle_count < 100:
            picked = kettle
            if picked not in detail.get('relics', {}) or picked not in detail.get('items', {}):
                raise ValueError('黑流树海笔记奖励缺少热水壶定义')
        else:
            break
        if picked == kettle and theme == 'rogue_6':
            kettle_count += 1
        rewards.append({'index': next_reward_index(rewards),
                        'items': [{'sub': 0, 'id': picked, 'count': 1}],
                        'done': False, 'exDrop': False, 'exDropSrc': ''})


def battle_reward_bonus(current, detail, item_id):
    """Sum table-defined battle reward increases from active relics."""
    from decimal import Decimal
    ratio = Decimal(0)
    if (current.get('game') or {}).get('theme') not in (
            'rogue_1', 'rogue_2', 'rogue_3', 'rogue_4', 'rogue_5', 'rogue_6'):
        return ratio
    for owned in (current.get('inventory', {}).get('relic') or {}).values():
        if not isinstance(owned, dict) or owned.get('used'):
            continue
        for buff in ((detail.get('relics') or {}).get(owned.get('id')) or {}).get('buffs') or []:
            if not isinstance(buff, dict) or buff.get('key') != 'up_reward':
                continue
            values = {row.get('key'): row.get('valueStr') if row.get('valueStr') is not None
                      else row.get('value') for row in buff.get('blackboard') or []}
            if values.get('id') != item_id or values.get('mask') != 'battle':
                continue
            amount = values.get('up')
            if type(amount) not in (int, float) or not -1 <= amount < float('inf'):
                raise ValueError('战斗奖励加成配置无效')
            ratio += Decimal(str(amount))
    return ratio


def battle_gold_with_relics(current, detail, gold):
    """Apply supported battle gold multipliers to an existing base reward."""
    if type(gold) is not int or gold < 0:
        raise ValueError('战斗基础源石锭数量无效')
    # The collectible carries its accumulated layer on the native inventory
    # instance. Apply the table's per-layer gold effect to the base battle
    # reward; node-type tracking is handled separately and must not be guessed
    # from the current floor or other unrelated counters.
    from decimal import Decimal, ROUND_FLOOR
    theme = current.get('game', {}).get('theme')
    bonus_ratio = battle_reward_bonus(current, detail, f'{theme}_gold')
    for owned in (current.get('inventory', {}).get('relic') or {}).values():
        if not isinstance(owned, dict) or owned.get('used'):
            continue
        definition = (detail.get('relics') or {}).get(owned.get('id')) or {}
        for buff in definition.get('buffs') or []:
            if buff.get('key') != 'battle_extra_gold_per_layer':
                continue
            layer = owned.get('layer', 0)
            if type(layer) is not int or layer < 0:
                raise ValueError('藏品叠层数据无效')
            board = {row.get('key'): row.get('value') for row in buff.get('blackboard') or []}
            ratio = board.get('ratio')
            if type(ratio) not in (int, float) or ratio < 0:
                raise ValueError('叠层源石锭奖励配置无效')
            bonus_ratio += Decimal(str(ratio)) * layer
    if bonus_ratio:
        # The original server's rounding has not been established; floor is
        # the offline compatibility rule, not a claim about official behavior.
        gold = int((Decimal(gold) * (1 + bonus_ratio)).to_integral_value(rounding=ROUND_FLOOR))
    return max(0, gold)


def generate(current, detail, stage_id, *, node_type=0, rng=None,
             chest_counts=None, module_config=None, reward_zone=None, unlocked_ids=(),
             base_gold=None, perfect=False, private=None):
    """Build persisted rewards once on settlement; claiming never rerolls.

chest_counts is reserved until battlefield collection reports are mapped to
verified reward definitions. Nonzero counts are rejected rather than treating
stage spawn probabilities or unopened chests as collected relics.
"""
    stage = (detail.get('stages') or {}).get(stage_id)
    if not stage:
        raise ValueError('战斗奖励关卡不存在')
    if chest_counts and any(chest_counts.values()):
        raise ValueError('战场额外掉落尚未完成真实拾取数据映射')
    rng = rng or random.SystemRandom()
    elite = bool(stage.get('isElite') or stage.get('isBoss') or node_type in (2, 4))
    theme = current['game']['theme']
    if theme == 'rogue_6':
        from .rogueexp import base_rewards
        _, base = base_rewards(reward_zone if reward_zone is not None else current['player']['cursor']['zone'],
                               4 if stage.get('isBoss') else 2 if elite else 1)
        # 本项目的离线规则：全主题作战源石锭奖励统一 2 倍（非官服数值）。
        gold = base * 2
    elif theme in ('rogue_2', 'rogue_3', 'rogue_4', 'rogue_5'):
        zone = reward_zone if reward_zone is not None else (current['player']['cursor'].get('zone') or 1)
        if stage.get('isBoss') or node_type == 4:
            base = 8 if zone <= 3 else 10
        elif elite:
            base = 5 if zone <= 2 else 6 if zone <= 4 else 8
        else:
            base = 3 if zone <= 2 else 4 if zone <= 4 else 5
        # 本项目的离线规则：全主题作战源石锭奖励统一 2 倍（非官服数值）。
        gold = base * 2
    else:
        gold = (5 if elite else 3) * 2
    if base_gold is not None:
        gold = base_gold
    gold = battle_gold_with_relics(current, detail, gold)
    if theme == 'rogue_4':
        from .roguesarkaz import active_inspiration
        inspiration = active_inspiration(current)
        gold = gold * {'F_17': 150, 'F_18': 200}.get(inspiration, 100) // 100
    gold_id = (detail.get('gameConst') or {}).get('goldItemId', f'{theme}_gold')
    rewards = []

    def append(item_id, count=1):
        rewards.append({'index': str(len(rewards)),
                        'items': [{'sub': 0, 'id': item_id, 'count': count}],
                        'done': False, 'exDrop': False, 'exDropSrc': ''})

    if gold:
        append(gold_id, gold)
    if theme == 'rogue_2':
        from .roguenumeric23 import gene_drops
        for item_id, count in gene_drops(current, detail, zone, node_type, rng):
            append(item_id, count)
    tickets = class_ticket_pool(current, detail)
    if tickets:
        from .roguephantom import upgrade_reward_item
        append(upgrade_reward_item(current, detail, rng.choice(tickets), 'battle'))
        if theme == 'rogue_1':
            from .rogueimmediate import board
            for relic in current['inventory']['relic'].values():
                if relic.get('used') or relic['id'] != 'rogue_1_relic_r29':
                    continue
                for buff in detail['relics'][relic['id']]['buffs']:
                    if buff['key'] == 'battle_extra_recruit' and rng.random() < board(buff)['up']:
                        append(upgrade_reward_item(current, detail, rng.choice(tickets), 'battle'))
    # User policy: add ten percentage points per layer, with each full 100%
    # yielding one relic and the remainder rolled once. Existing baseline is
    # this project's offline 50% normal / 100% elite rule.
    add_note_relic_rewards(current, detail, rewards, rng=rng, base_points=100 if elite else 50,
                           unlocked_ids=unlocked_ids)
    if theme == 'rogue_6' and module_config is not None:
        from .rogue6utopia import active as utopia_active
        guaranteed_by_utopia = utopia_active(current, stage_id=stage_id)
        # Hopeful Soil guarantees a random component on a victory. Other
        # ordinary Tree-Sea battles retain the explicit offline 0.8 policy.
        if guaranteed_by_utopia or rng.random() < 0.8:
            pool = supported_scrap_pool(detail, module_config)
            if pool:
                append(rng.choice(pool))
    elif theme == 'rogue_3' and module_config is not None:
        totems = sorted(
            tid for tid, row in ((module_config.get('totemBuff') or {}).get('totemBuffDatas') or {}).items()
            if row.get('combineGroupName') == 'normal' and tid in (detail.get('items') or {}))
        if totems:
            for _ in range(2 if elite else 1):
                append(rng.choice(totems))
        if (elite or rng.random() < 0.5) and 'rogue_3_vision' in (detail.get('items') or {}):
            append('rogue_3_vision')
    elif theme == 'rogue_4' and module_config is not None:
        from .rogueincidents import pool as fragment_pool
        if inspiration == 'F_06':
            append(rng.choice(fragment_pool(current, detail, module_config, private, 'INSPIRATION')))
        if (elite or rng.random() < 0.5) and 'rogue_4_fragment_I_1' in (detail.get('items') or {}):
            append('rogue_4_fragment_I_1')
        if elite:
            frag_defs = (module_config.get('fragment') or {}).get('fragmentData') or {}
            extra_frags = sorted(
                fid for fid, row in frag_defs.items()
                if row.get('type') in ('INSPIRATION', 'WISH') and fid in (detail.get('items') or {}))
            if extra_frags:
                append(rng.choice(extra_frags))
    elif theme == 'rogue_2' and module_config is not None:
        if elite or rng.random() < 0.5:
            extras = [iid for iid in ('rogue_2_dice', 'rogue_2_key') if iid in (detail.get('items') or {})]
            if extras:
                append(rng.choice(extras))
    elif theme == 'rogue_5' and module_config is not None:
        kit = (detail.get('gameConst') or {}).get('divinationKitItemId') or 'rogue_5_divinationkit'
        if kit in (detail.get('items') or {}):
            append(kit, 2 if elite else 1)
    if theme in ('rogue_4', 'rogue_5') and module_config is not None:
        from .rogueimmediate import board
        for owned in current['inventory']['relic'].values():
            if owned.get('used'):
                continue
            for buff in detail['relics'].get(owned['id'], {}).get('buffs') or []:
                if buff['key'] != 'battle_extra_drop':
                    continue
                values = board(buff)
                item = values.get('id')
                if item == 'pool_recruit_1' and values.get('per_zone') == 1 and theme == 'rogue_5':
                    if private is None or not tickets or node_type not in (1, 2) or stage.get('isBoss'):
                        continue
                    claimed = private.setdefault('extraRecruitZones', [])
                    if zone not in claimed:
                        append(rng.choice(tickets))
                        claimed.append(zone)
                elif theme == 'rogue_4' and item == 'pool_fragment_3' and values.get('inspiration') and inspiration:
                    for _ in range(int(values['count'])):
                        append(rng.choice(fragment_pool(current, detail, module_config, private, 'INSPIRATION')))
                elif (theme == 'rogue_4' and item in ('rogue_4_fragment_I_1', 'rogue_4_fragment_F_26')
                      and (not values.get('certain_inspiration') or values['certain_inspiration'] == 'rogue_4_fragment_' + inspiration)
                      and item in module_config['fragment']['fragmentData'] and (perfect or not values.get('perfect'))
                      and ('rate' not in values or rng.random() < values['rate'])):
                    append(item, int(values['count']))
    return rewards


def supported_nature_pool(detail, module_config):
    from .rogue6nodes import nature_reward_candidates
    # G03 reveal and G05 movement appraisal are now connected; this remains a
    # supported offline pool, not an assertion about the official drop weights.
    return nature_reward_candidates(detail, module_config)


def supported_scrap_pool(detail, module_config):
    from .roguecultivation import supported_scrap_pool as pool
    return sorted(set(pool(detail, module_config,
                move_ids=tuple(module_config['scrap']['moveScrapData'])) + ['rogue_6_scrap_G_01']))


def _resident_observed_pools():
    """Load the fixed observed-candidate extract once per process."""
    global _RESIDENT_OBSERVED_POOLS
    if _RESIDENT_OBSERVED_POOLS is None:
        import json
        from pathlib import Path
        path = Path(__file__).with_name('rogue6_resident_pools.json')
        _RESIDENT_OBSERVED_POOLS = json.loads(path.read_text(encoding='utf-8'))
    return _RESIDENT_OBSERVED_POOLS


_RESIDENT_OBSERVED_POOLS = None


def resident_ticket_pool(current, detail):
    """Resident battles also offer the four two-profession protocol vouchers.

    The four observed elite protocol vouchers are supported by explicit ID;
    their extraEliteNum is zero and does not encode their direct promotion.
    Candidates are weighted separately when a resident reward is generated.
    """
    from .roguerewards import class_ticket_pool
    pool = set(class_ticket_pool(current, detail))
    tickets = detail.get('recruitTickets') or {}
    for index in range(1, 5):
        for suffix in ('', '_vip'):
            ticket_id = f"{current['game']['theme']}_recruit_ticket_double_{index}{suffix}"
            definition = tickets.get(ticket_id)
            if (definition and len(definition.get('professionList') or []) == 2
                    and definition.get('rarity') == 'ALL'
                    and not definition.get('extraFreeRarity')
                    and not definition.get('extraEliteNum')):
                pool.add(ticket_id)
    return sorted(pool)


def resident_ticket_choice(current, detail, kind, rng):
    """Use conditional observed frequencies, not claimed official drop rates.

    Convergence has only two observed tickets; reuse the forced-encounter
    distribution as a documented fallback rather than treating them as a pool.
    """
    if kind not in ('forced', 'convergence', 'settlement'):
        raise ValueError('居民奖励类型无效')
    weights = _resident_observed_pools()['ticketWeights'][
        'settlement' if kind == 'settlement' else 'forced']
    candidates = [(item_id, weights.get(item_id, 0))
                  for item_id in resident_ticket_pool(current, detail)]
    if any(type(weight) is not int or weight < 0 for _, weight in candidates):
        raise ValueError('居民招募券观察权重无效')
    candidates = [(item_id, weight) for item_id, weight in candidates if weight]
    total = sum(weight for _, weight in candidates)
    if not total:
        return None
    draw = rng.random() * total
    for item_id, weight in candidates:
        if draw < weight:
            return item_id
        draw -= weight
    return candidates[-1][0]


def resident_scrap_pool(detail, module_config):
    """Regular resident component slot: observed candidates, supported subset.

    The lubiao snapshot lists the same 17 candidates for 强买强卖 and the
    settlement's regular (left) slot. The settlement's right slot is the
    battlefield 丰饶树冢·无主的财富 source and is NOT a base reward here.
    """
    observed = _resident_observed_pools()['scrap']['forced']
    supported = set(supported_scrap_pool(detail, module_config))
    return [item for item in observed if item in supported]


def append_resident_rewards(current, detail, module_config, private, rewards,
                            *, rng, kind):
    """Attach voucher/relic/component rows to a resident battle's gold row.

    kind is 'forced' (强买强卖), 'convergence' (进退趋同) or 'settlement'
    (居民据点). Explicit offline policies, not official drop rates:
    - one voucher per battle from resident_ticket_pool (offline policy; the
      observed samples cannot establish per-battle appearance frequency);
    - relic chance reuses the ordinary 50% + notebook-layer rule, restricted
      to the observed candidate list for forced/settlement battles. The
      convergence observations (1 relic sample) are too sparse to define a
      pool, so convergence keeps the generic supported relic pool;
    - the regular component slot always offers two distinct alternatives
      (sub 0/1), matching the settlement-page source references; 2740 and
      7150 sampled two-candidate results do not establish the chance that
      a battle produces this slot. Per-item weights stay uniform.
    """
    from .roguerewards import (add_note_relic_rewards, next_reward_index,
                               relic_pool)

    def append(item_id):
        rewards.append({'index': next_reward_index(rewards),
                        'items': [{'sub': 0, 'id': item_id, 'count': 1}],
                        'done': False, 'exDrop': False, 'exDropSrc': ''})

    ticket = resident_ticket_choice(current, detail, kind, rng)
    if ticket:
        append(ticket)
    unlocked = unlocked_relic_ids(private)
    allowed = None
    if kind in ('forced', 'settlement'):
        # Observed candidate names fixed in gm/rogue6_resident_pools.json (from
        # the lubiao snapshot); the runtime intersection with relic_pool keeps
        # locked/owned/unsupported items out.
        allowed = set(_resident_observed_pools()['relics'][kind])
    # The regular component slot below is unconditional (observed always
    # present), so Hopeful Soil coverage needs no extra grant here.
    before = len(rewards)
    add_note_relic_rewards(current, detail, rewards, rng=rng, base_points=50,
                           unlocked_ids=unlocked)
    if allowed is not None:
        pool = set(relic_pool(current, detail, unlocked_ids=unlocked)) & allowed
        offered = {item.get('id') for row in rewards for item in row.get('items', [])}
        kettle = 'rogue_6_relic_legacy_1'
        # Count pre-existing holdings and unclaimed rows, then account for each
        # newly generated row as it is kept. The generic pool can be nonempty
        # while the resident-specific intersection is exhausted.
        kettle_count = sum(entry.get('count', 1) for entry in
                           (current.get('inventory', {}).get('relic') or {}).values()
                           if isinstance(entry, dict) and entry.get('id') == kettle)
        kettle_count += sum(item.get('count', 1) for row in rewards[:before]
                            if not row.get('done') for item in row.get('items', [])
                            if item.get('id') == kettle)
        kettle_count += sum(item.get('count', 1) for row in rewards[before:]
                            for item in row.get('items', []) if item.get('id') == kettle)
        kept = []
        for row in rewards[before:]:
            item = row['items'][0]
            if item['id'] in allowed or item['id'] == kettle:
                kept.append(row)
                continue
            candidates = sorted(pool - offered)
            if not candidates:
                if (kettle_count >= 100 or kettle not in detail.get('relics', {})
                        or kettle not in detail.get('items', {})):
                    continue
                picked = kettle
                kettle_count += 1
            else:
                picked = rng.choice(candidates)
            offered.discard(item['id'])
            offered.add(picked)
            item['id'] = picked
            kept.append(row)
        rewards[before:] = kept
    if module_config is not None:
        pool = resident_scrap_pool(detail, module_config)
        if len(pool) >= 2:
            first = rng.choice(pool)
            second = rng.choice([item for item in pool if item != first])
            rewards.append({'index': next_reward_index(rewards),
                            'items': [{'sub': 0, 'id': first, 'count': 1},
                                      {'sub': 1, 'id': second, 'count': 1}],
                            'done': False, 'exDrop': False, 'exDropSrc': ''})
        elif pool:
            append(pool[0])
    # Indices must stay a dense native sequence after any dropped relic row.
    for position, row in enumerate(rewards):
        row['index'] = str(position)


def add_relic_alternatives(current, detail, rewards, *, rng, unlocked_ids=(), duel=None):
    """Add clover alternatives to ordinary battle collectible reward slots."""
    theme = current.get('game', {}).get('theme')
    source = {'rogue_1': 'rogue_1_relic_r36', 'rogue_6': 'rogue_6_relic_legacy_113'}.get(theme)
    if source is None or duel is not None:
        return
    count = 0
    for relic in (current.get('inventory', {}).get('relic') or {}).values():
        if not isinstance(relic, dict) or relic.get('used') or relic.get('id') != source:
            continue
        buffs = [buff for buff in (detail.get('relics', {}).get(relic['id']) or {}).get('buffs', [])
                 if isinstance(buff, dict) and buff.get('key') == 'battle_extra_relic']
        from .roguegifts import board
        amount = board(buffs[0]).get('count') if len(buffs) == 1 else None
        if type(amount) not in (int, float) or not float(amount).is_integer() or amount < 0:
            raise ValueError('四叶草化石战利品选项配置无效')
        count += int(amount)
    if not count:
        return
    tiers = ('NORMAL', 'RARE', 'SUPER_RARE')
    items = detail.get('items') or {}
    offered = {item.get('id') for row in rewards for item in row.get('items', []) if isinstance(item, dict)}
    pool = [item for item in relic_pool(current, detail, unlocked_ids=unlocked_ids) if item not in offered]
    kettle = 'rogue_1_relic_r01' if theme == 'rogue_1' else 'rogue_6_relic_legacy_1'
    kettle_count = sum(item.get('count', 1) for item in (current.get('inventory', {}).get('relic') or {}).values()
                       if isinstance(item, dict) and item.get('id') == kettle)
    for row in rewards:
        options = row.get('items')
        if not isinstance(options, list) or len(options) != 1:
            continue
        item = options[0]
        if not isinstance(item, dict) or item.get('sub') != 0 or item.get('count') != 1:
            continue
        rid = item.get('id')
        definition = items.get(rid) or {}
        rarity = definition.get('rarity')
        if (rid not in (detail.get('relics') or {}) or definition.get('type') != 'RELIC'
                or definition.get('subType') not in (None, 'NONE') or rarity not in tiers
                or '_final_' in rid or '_ending_' in rid):
            continue
        for sub in range(1, count + 1):
            candidates = []
            for tier in reversed(tiers[:tiers.index(rarity) + 1]):
                candidates = [candidate for candidate in pool if items[candidate].get('rarity') == tier]
                if candidates:
                    break
            if candidates:
                picked = rng.choice(candidates)
                pool.remove(picked)
            elif ((theme == 'rogue_1' and rid != kettle or theme == 'rogue_6' and kettle_count < 100)
                  and kettle in items and kettle in detail.get('relics', {})):
                picked = kettle
            else:
                break
            options.append({'sub': sub, 'id': picked, 'count': 1})


def add_ticket_alternatives(current, detail, rewards, *, rng, duel=None):
    """Add radio choices to ordinary battle ticket slots, not duel prizes."""
    source = {'rogue_1': 'rogue_1_relic_n17', 'rogue_6': 'rogue_6_relic_legacy_21'}.get(
        current.get('game', {}).get('theme'))
    if source is None or duel is not None:
        return
    count = 0
    for relic in (current.get('inventory', {}).get('relic') or {}).values():
        if not isinstance(relic, dict) or relic.get('used') or relic.get('id') != source:
            continue
        buffs = [buff for buff in (detail.get('relics', {}).get(relic['id']) or {}).get('buffs', [])
                 if isinstance(buff, dict) and buff.get('key') == 'battle_extra_recruit_ticket']
        from .roguegifts import board
        amount = board(buffs[0]).get('count') if len(buffs) == 1 else None
        if type(amount) not in (int, float) or not float(amount).is_integer() or amount < 0:
            raise ValueError('战术电台招募券选项配置无效')
        count += int(amount)
    if not count:
        return
    pool = class_ticket_pool(current, detail)
    from .roguephantom import upgrade_reward_item
    for row in rewards:
        items = row.get('items')
        if not isinstance(items, list) or len(items) != 1:
            continue
        item = items[0]
        if (not isinstance(item, dict)
                or (item.get('id') not in pool and item.get('id') != 'rogue_1_recruit_ticket_all')
                or item.get('sub') != 0 or item.get('count') != 1):
            continue
        offered = {item['id']}
        candidates = [ticket for ticket in pool if upgrade_reward_item(current, detail, ticket, 'battle') not in offered]
        for sub in range(1, count + 1):
            if not candidates:
                break
            picked = rng.choice(candidates)
            upgraded = upgrade_reward_item(current, detail, picked, 'battle')
            offered.add(upgraded)
            candidates = [t for t in candidates if upgrade_reward_item(current, detail, t, 'battle') not in offered]
            items.append({'sub': sub, 'id': upgraded, 'count': 1})


def add_scrap_alternatives(current, detail, module_config, private, rewards, *, rng, duel=None):
    """Add one selectable component to each eligible battle reward slot."""
    if (current.get('game', {}).get('theme') != 'rogue_6' or module_config is None
            or 'rogue_6_outbuff_36' not in (private.get('outerUnlocked') or [])):
        return
    pool = supported_scrap_pool(detail, module_config)
    if duel is not None and duel.get('group') in (1, 2):
        rarities = {'NORMAL', 'RARE'} if duel['group'] == 1 else {'RARE', 'SUPER_RARE'}
        pool = [item for item in pool if detail['items'][item].get('rarity') in rarities]
    for row in rewards:
        items = row.get('items')
        if not isinstance(items, list) or not items:
            continue
        item = items[0]
        if (not isinstance(item, dict) or item.get('sub') != 0 or item.get('count') != 1
                or (detail.get('items', {}).get(item.get('id')) or {}).get('type') != 'SCRAP'):
            continue
        # Existing resident rows already have two alternatives. Only extend a
        # well-formed single-component choice group, never a multi-item bundle.
        if any(not isinstance(option, dict) or type(option.get('sub')) is not int
               or option['sub'] < 0 or option.get('count') != 1
               or (detail.get('items', {}).get(option.get('id')) or {}).get('type') != 'SCRAP'
               for option in items):
            continue
        subs = [option['sub'] for option in items]
        if len(set(subs)) != len(subs):
            continue
        offered = {option['id'] for option in items}
        candidates = [item_id for item_id in pool if item_id not in offered]
        if candidates:
            items.append({'sub': max(subs) + 1, 'id': rng.choice(candidates), 'count': 1})


def claim(current, detail, reward, sub=0, now=None, module_config=None, unlocked_ids=()):
    """Claim the selected sub bundle atomically and at most once.

Items sharing the requested sub form one bundle; different sub values are
alternatives. This supports multi-item bundles without granting all choices.
The existing engine activates one recruit voucher at a time, so a bundle with
multiple vouchers is rejected before changing any state.
"""
    if reward.get('done'):
        return {}
    if type(sub) is not int or sub < 0:
        raise ValueError('战斗奖励子选项无效')
    if type(now) is not int:
        raise ValueError('战斗奖励领取时间无效')
    selected = [item for item in reward.get('items', []) if item.get('sub') == sub]
    if not selected:
        raise ValueError('所选战斗奖励子选项不存在')
    staged = deepcopy(current)
    tickets = detail.get('recruitTickets') or {}
    relics = detail.get('relics') or {}
    items = detail.get('items') or {}
    ticket_count = 0
    for item in selected:
        count = item.get('count')
        if type(count) is not int or count <= 0 or count > 999:
            raise ValueError('战斗奖励数量无效')
        item_id = item.get('id')
        if item_id in tickets:
            ticket_count += count
        elif items.get(item_id, {}).get('type') == 'SCRAP':
            if module_config is None:
                raise ValueError('零件奖励缺少主题模块定义')
            from .rogue6nodes import scrap_kind
            scrap_kind(detail, module_config, item_id)
        elif items.get(item_id, {}).get('type') == 'COPPER':
            from .roguecopper import capability_reason
            reason = capability_reason(detail, module_config, item_id)
            if reason:
                raise ValueError(reason)
        elif items.get(item_id, {}).get('type') == 'TOTEM':
            if (staged.get('game', {}).get('theme') != 'rogue_3' or module_config is None
                    or item_id not in ((module_config.get('totemBuff') or {}).get('totemBuffDatas') or {})):
                raise ValueError('密文板奖励缺少萨米主题定义')
        elif items.get(item_id, {}).get('type') == 'FRAGMENT':
            frag_defs = ((module_config or {}).get('fragment') or {}).get('fragmentData') or {}
            if staged.get('game', {}).get('theme') != 'rogue_4' or item_id not in frag_defs:
                raise ValueError('思绪奖励缺少萨卡兹主题定义')
        elif items.get(item_id, {}).get('type') == 'DIVINATION_KIT':
            if staged.get('game', {}).get('theme') != 'rogue_5':
                raise ValueError('票券奖励仅适用于界园主题')
        elif items.get(item_id, {}).get('type') == 'VISION':
            if staged.get('game', {}).get('theme') != 'rogue_3':
                raise ValueError('抗干扰指数奖励仅适用于萨米主题')
        elif items.get(item_id, {}).get('type') in ('DICE_POINT', 'KEY_POINT', 'PILL', 'BIGPILL'):
            if staged.get('game', {}).get('theme') != 'rogue_2':
                raise ValueError('该资源奖励仅适用于水月主题')
        elif item_id not in relics and items.get(item_id, {}).get('type') not in (
                'GOLD', 'HP', 'POPULATION', 'SQUAD_CAPACITY'):
            raise ValueError('该类型的战斗奖励尚未实现')
    if ticket_count > 1:
        raise ValueError('同一奖励组暂不支持同时激活多张招募券')
    from .rogueengine import add_relic, add_ticket
    extra = {}
    prop = staged['player']['property']
    for item in selected:
        item_id, count = item['id'], item['count']
        if item_id in tickets:
            extra['_activateRecruitTicket'] = add_ticket(
                staged, item_id, now, source='battle')
        elif item_id in relics:
            for _ in range(count):
                add_relic(staged, detail, item_id, now, module_config=module_config,
                          unlocked_ids=unlocked_ids)
        elif items.get(item_id, {}).get('type') == 'SCRAP':
            from .rogue6nodes import grant_scrap
            for _ in range(count):
                grant_scrap(staged, detail, module_config, item_id, now=now)
        elif items.get(item_id, {}).get('type') == 'COPPER':
            from .roguecopper import gain
            for _ in range(count):
                gain(staged, detail, module_config, item_id, now=now)
        elif items.get(item_id, {}).get('type') == 'TOTEM':
            pieces = staged['module']['totem']['totemPiece']
            for _ in range(count):
                idx = 0
                used_ids = {row.get('instId') for row in pieces}
                while f'totem_{idx}' in used_ids:
                    idx += 1
                pieces.append({'id': item_id, 'instId': f'totem_{idx}',
                               'used': False, 'affix': None, 'ts': now})
        elif items.get(item_id, {}).get('type') == 'FRAGMENT':
            from .rogueending45 import grant_fragment
            for _ in range(count):
                grant_fragment(staged, module_config, item_id, now)
        elif items.get(item_id, {}).get('type') in ('PILL', 'BIGPILL'):
            from .rogueending23 import evolve
            evolve(staged, detail, item_id, count)
        elif items.get(item_id, {}).get('type') in ('DICE_POINT', 'KEY_POINT', 'VISION', 'DIVINATION_KIT'):
            from .rogueimmediate import grant_scalar
            grant_scalar(staged, detail, item_id, count, module_config)
        else:
            kind = items[item_id]['type']
            if kind == 'GOLD':
                prop['gold'] += count
            elif kind == 'POPULATION':
                prop['population']['max'] += count
            elif kind == 'SQUAD_CAPACITY':
                prop['capacity'] += count
            elif kind == 'HP':
                hp = prop['hp']
                hp['current'] += count
                if hp['max'] > 0:
                    hp['current'] = min(hp['current'], hp['max'])
    # Update referenced dictionaries in place: the caller retains queue/reward
    # references while the nested engine activates a voucher after this call.
    current['inventory'].clear()
    current['inventory'].update(staged['inventory'])
    if staged.get('map') != current.get('map'):
        current['map'] = staged['map']
    current['troop'] = staged['troop']
    pending = current['player']['pending']
    pending.extend(deepcopy(staged['player']['pending'][len(pending):]))
    current['player']['property'].clear()
    current['player']['property'].update(staged['player']['property'])
    if module_config is not None and staged['game']['theme'] == 'rogue_6':
        current['module']['scrap'] = staged['module']['scrap']
    # _immediate 会写 module（视域/行动力/载具等主题机制），整体回写，
    # 与 buy_good 的 staged→module 回写一致，否则奖励藏品效果静默丢失。
    if staged.get('module') != current.get('module'):
        current['module'] = staged['module']
    reward['done'] = True
    return extra
