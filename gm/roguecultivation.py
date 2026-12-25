"""Table-backed seed conversion and concept activation, without persistence.

Official server scrapPool/legacyPool are absent from the public Excel. Random
outputs use explicitly compatible, implemented candidates. A host-owned receipt
binds retries to one committed action. No database, IO or outer-record writes.
"""
from copy import deepcopy
import random

from .rogue6nodes import grant_scrap, scrap_kind

SCRAP_SHOP = 2097152
_MASKS = {'BATTLES': 134217735, 'EVENTS': 402521848, 'ALL': 536739583,
          'WISH': 512, 'SACRIFICE': 1024, 'LIGHT': 67108864, 'REST': 16}
_ONCE = {1, 2, 3, 7, 8}
# The public wiki confirms a nonzero chance but does not publish the server's
# legacyPool weights. This named value is the offline compatibility policy.
LEGACY_COMPAT_CHANCE = 0.20


def _config(config):
    return config.get('scrap', config)


def _inventory(current):
    if (current.get('game') or {}).get('theme') != 'rogue_6':
        raise ValueError('培育与概念体仅适用于黑流树海')
    inventory = ((current.get('module') or {}).get('scrap') or {}).get('inventory')
    if not isinstance(inventory, dict):
        raise ValueError('零件箱尚未初始化')
    return inventory


_RECEIPT_LEDGER_CAP = 512


def _receipt(private, kind, receipt_id):
    if not isinstance(private, dict) or not isinstance(receipt_id, str) or not receipt_id:
        raise ValueError('零件操作需要服务端事务凭据')
    ledger = private.setdefault('cultivation', {}).setdefault('receipts', {})
    receipt = kind + ':' + receipt_id
    # 每次车辆抵达/≥50 出售/鉴定都新写一条；不截断会随游玩时长无界膨胀。
    # 重试去重靠最近 512 条足够（丢失响应的重试发生在同一会话内）。
    if receipt not in ledger and len(ledger) >= _RECEIPT_LEDGER_CAP:
        for stale in list(ledger)[:len(ledger) - _RECEIPT_LEDGER_CAP + 1]:
            del ledger[stale]
    return ledger, receipt


def _commit(current, private, staged, state):
    for target, source in ((current['player']['property'], staged['player']['property']),
                           (current['inventory'], staged['inventory']),
                           (current['troop'], staged['troop']),
                           (current['module'], staged['module']),
                           (current['map'], staged['map'])):
        target.clear()
        target.update(source)
    private.clear()
    private.update(state)


def supported_scrap_pool(detail, module_config, *, move_ids=()):
    """Only implemented nature/concepts plus host-confirmed working vehicles.

    Never includes the seed itself. The whitelist is a compatibility pool,
    not the missing official scrapPool or its probability distribution.
    """
    from .roguerewards import supported_nature_pool
    nature = [item for item in supported_nature_pool(detail, module_config)
              if item != 'rogue_6_scrap_G_01']
    config = _config(module_config)
    move_ids = tuple(move_ids)
    concepts = [f'rogue_6_scrap_P_{i:02}' for i in range(1, 10)
                if i != 9 or move_ids]
    for item_id in concepts:
        if scrap_kind(detail, config, item_id) != 'PASSIVE' or item_id not in config['passiveScrapData']:
            raise ValueError('当前表缺少已实现概念体定义')
    vehicles = []
    for item_id in move_ids:
        if scrap_kind(detail, config, item_id) != 'MOVE' or item_id not in config['moveScrapData']:
            raise ValueError('车辆白名单含无效的当前主题加工品')
        vehicles.append(item_id)
    return sorted(set(nature + concepts + vehicles))


def identify(current, detail, module_config, private, body, *, now,
             receipt_id, rng=None, move_ids=(), legacy_chance=LEGACY_COMPAT_CHANCE):
    """Consume count real seeds in the yellow shop, atomically.

    Returns native {scrap:[{sub,id,count}],legacy:[...]} for the response.
    The explicit offline compatibility chance is not the unknown official
    weight. Legacy results queue in private.deferredLegacy for next-run carry.
    It NEVER writes outer. Caller refreshes native shop quotes after commit.
    """
    inventory = _inventory(current)
    count = body.get('count') if isinstance(body, dict) else None
    if type(count) is not int or not 1 <= count <= 999:
        raise ValueError('培育种子数量无效')
    if type(now) is not int:
        raise ValueError('种子培育时间无效')
    state = deepcopy(private)
    ledger, receipt = _receipt(state, 'identify', receipt_id)
    if receipt in ledger:
        saved = ledger[receipt]
        if saved['count'] != count:
            raise ValueError('培育事务凭据与原请求数量不一致')
        return deepcopy(saved['response'])
    queue = current['player'].get('pending') or []
    if not queue or queue[0].get('type') != 'SHOP' or not isinstance(
            (queue[0].get('content') or {}).get('shop'), dict):
        raise ValueError('请先进入秘境行商再培育种子')
    cursor = current['player']['cursor']
    pos = cursor['position']
    zone = current['map']['zones'].get(str(cursor['zone']), {})
    node = zone.get('nodes', {}).get(str(pos['x'] * 100 + pos['y']), {})
    if node.get('type') != SCRAP_SHOP:
        raise ValueError('种子只能在秘境行商的园圃培育')
    seed_id = _config(module_config)['moduleConsts']['identifyScrapId']
    if scrap_kind(detail, module_config, seed_id) != 'GOODS':
        raise ValueError('当前表种子定义无效')
    seeds = sorted(key for key, owned in inventory.items() if owned.get('id') == seed_id)
    if len(seeds) < count:
        raise ValueError('持有的种子数量不足，未消耗种子')
    if type(legacy_chance) not in (int, float) or not 0 <= legacy_chance <= 1:
        raise ValueError('培育兼容概率无效')
    scraps = supported_scrap_pool(detail, module_config, move_ids=move_ids)
    # legacy_08 now carries a working temporary-recruit chance effect;
    # probability conversion remains an explicit offline policy.
    legacies = [rid for rid in ('rogue_6_legacy_01', 'rogue_6_legacy_02',
                                'rogue_6_legacy_03', 'rogue_6_legacy_04',
                                'rogue_6_legacy_05', 'rogue_6_legacy_06',
                                'rogue_6_legacy_07', 'rogue_6_legacy_08', 'rogue_6_legacy_09')
                if rid in detail.get('legacyItems', {}) and rid in detail.get('relics', {})]
    if not scraps or legacy_chance and not legacies:
        raise ValueError('培育没有可兑现的真实奖励候选')
    staged = deepcopy(current)
    rng = rng or random.SystemRandom()
    result = {'scrap': [], 'legacy': []}
    for key in seeds[:count]:
        del staged['module']['scrap']['inventory'][key]
        if legacy_chance and rng.random() < legacy_chance:
            item_id = rng.choice(legacies)
            result['legacy'].append({'sub': 0, 'id': item_id, 'count': 1})
            state.setdefault('cultivation', {}).setdefault('deferredLegacy', []).append(item_id)
            if 'rogue_6_outbuff_61' in (state.get('outerUnlocked') or []):
                gold = staged['player']['property'].get('gold')
                if type(gold) is not int or gold < 0:
                    raise ValueError('培育奖励缺少有效源石锭余额')
                staged['player']['property']['gold'] = gold + 2
        else:
            item_id = rng.choice(scraps)
            grant_scrap(staged, detail, module_config, item_id, now=now)
            result['scrap'].append({'sub': 0, 'id': item_id, 'count': 1})
    ledger[receipt] = {'count': count, 'response': deepcopy(result)}
    _commit(current, private, staged, state)
    return result


def _relics(current, detail, count, now, rng, *, precious=False, allow_empty=False,
            unlocked_ids=()):
    from .roguerewards import relic_pool
    from .rogueengine import add_relic
    result = []
    for _ in range(count):
        pool = relic_pool(current, detail, unlocked_ids=unlocked_ids)
        if precious:
            # Prefer precious, then progressively lower rarities when the
            # supported pool is depleted, as requested for empty reward pools.
            pool = next(([rid for rid in pool if detail['items'][rid]['rarity'] == rarity]
                         for rarity in ('SUPER_RARE', 'RARE', 'NORMAL')
                         if any(detail['items'][rid]['rarity'] == rarity for rid in pool)), [])
        if not pool:
            if (current.get('game', {}).get('theme') == 'rogue_6'
                    and 'rogue_6_relic_legacy_1' in (detail.get('relics') or {})
                    and 'rogue_6_relic_legacy_1' in (detail.get('items') or {})):
                pool = ['rogue_6_relic_legacy_1']
            elif allow_empty:
                continue
            else:
                raise ValueError('概念体没有可用的真实主题收藏品，未消耗次数')
        item_id = rng.choice(pool)
        if add_relic(current, detail, item_id, now, rng=rng,
                     unlocked_ids=unlocked_ids) is not None:
            result.append(item_id)
    return result


def append_bird_rewards(current, detail, rewards, count, rng, *, unlocked_ids=()):
    """Append the white bird's persisted choices, including empty-pool fallback."""
    from .roguerewards import relic_pool, next_reward_index
    if type(count) is not int or count < 0:
        raise ValueError('白模鸟战后奖励数量无效')
    if count == 0:
        return
    kettle = 'rogue_6_relic_legacy_1'
    held = 0
    for row in (current.get('inventory', {}).get('relic') or {}).values():
        if isinstance(row, dict) and row.get('id') == kettle:
            amount = row.get('count', 1)
            if type(amount) is not int or amount < 0:
                raise ValueError('热水壶库存数量无效')
            held += amount
    for row in rewards:
        if not row.get('done'):
            for item in row.get('items', []):
                if item.get('id') == kettle:
                    amount = item.get('count', 1)
                    if type(amount) is not int or amount < 0:
                        raise ValueError('热水壶待领奖数量无效')
                    held += amount
    offered = {item.get('id') for row in rewards for item in row.get('items', [])}
    pool = [item for item in relic_pool(current, detail, unlocked_ids=unlocked_ids)
            if item not in offered and (item != kettle or held < 100)]
    for _ in range(count):
        if pool:
            item = rng.choice(pool)
            pool.remove(item)
        elif held >= 100:
            break
        else:
            if kettle not in (detail.get('relics') or {}) or kettle not in (detail.get('items') or {}):
                raise ValueError('白模鸟奖励缺少热水壶兜底定义')
            item = kettle
        if item == kettle:
            held += 1
        rewards.append({'index': next_reward_index(rewards),
                        'items': [{'sub': 0, 'id': item, 'count': 1}],
                        'done': False, 'exDrop': True, 'exDropSrc': 'TREASURE'})


def _consume(current, inst_id, number):
    inventory = _inventory(current)
    if number in _ONCE:
        del inventory[inst_id]
    else:
        inventory[inst_id]['useCnt'] = inventory[inst_id].get('useCnt', 0) + 1


def new_arrival_scraps(before, after):
    """Return only scraps from a newly committed vehicle-arrival receipt."""
    before = before if isinstance(before, dict) else {}
    after = after if isinstance(after, dict) else {}
    old = before.get('vehicleArrival') or {}
    arrival = after.get('vehicleArrival') or {}
    if not isinstance(old, dict) or not isinstance(arrival, dict):
        return []
    receipt = arrival.get('receipt')
    if not isinstance(receipt, str) or not receipt or receipt == old.get('receipt'):
        return []
    result = (((after.get('cultivation') or {}).get('receipts') or {})
              .get('arrival:' + receipt) or {})
    scraps = result.get('scraps') if isinstance(result, dict) else None
    return list(scraps) if isinstance(scraps, list) and all(
        isinstance(item, str) and item for item in scraps) else []


def on_vehicle_arrival(current, detail, module_config, private, *, node_type,
                       now, receipt_id, using_vehicle, rng=None, move_ids=()):
    """Invoke once for an actual successful vehicle arrival, never a walk.

    Returns battleBuffs copied from current feature definitions (only this
    battle), relics, scraps, consumed and newly revealed grid-node count.
    战后白模鸟额外收藏品由 roguebattle._finish 内联发放（cultivation 账本
    只记录 arrival 凭据），不要把 receipt_id 传给 settle_battle——那会
    在内联路径之外重复发放。
    """
    _inventory(current)
    if type(using_vehicle) is not bool or type(node_type) is not int or type(now) is not int:
        raise ValueError('概念体激活必须绑定真实移动方式、目的节点及时间')
    state = deepcopy(private)
    ledger, receipt = _receipt(state, 'arrival', receipt_id)
    if receipt in ledger:
        return deepcopy(ledger[receipt])
    result = {'battleBuffs': [], 'relics': [], 'scraps': [], 'consumed': [], 'revealed': 0}
    if not using_vehicle:
        return result
    staged = deepcopy(current)
    inventory = _inventory(staged)
    config = _config(module_config)
    from .roguerewards import unlocked_relic_ids
    rng = rng or random.SystemRandom()
    for inst_id, item in list(inventory.items()):
        if not item.get('id', '').startswith('rogue_6_scrap_P_'):
            continue
        number = int(item['id'].rsplit('_', 1)[1])
        definition = config['passiveScrapData'].get(item['id'])
        if not definition or number == 8:
            continue
        mask = definition['node']
        if isinstance(mask, str):
            mask = _MASKS.get(mask)
        if type(mask) is not int:
            raise ValueError('概念体缺少已核对的节点掩码')
        if not node_type & mask:
            continue
        # The native EVENTS union includes BATTLE_SAVAGE. White Dog's
        # description explicitly requires a non-battle node, so a resident
        # camp must not consume it or grant the non-battle reward.
        if number == 2 and node_type & _MASKS['BATTLES']:
            continue
        if number in (1, 4):
            feature = detail['relics'].get(f'rogue_6_feature_scrap_P_{number:02}', {})
            buffs = [deepcopy(b) for b in feature.get('buffs', []) if b.get('key') == 'char_attribute_add']
            if not buffs:
                raise ValueError('当前表缺少概念体战斗增益定义')
            result['battleBuffs'].extend(buffs)
            if number == 1:
                drops = state.setdefault('cultivation', {}).setdefault('battleDrops', {})
                drops[receipt_id] = drops.get(receipt_id, 0) + 1
        elif number in (2, 5, 6):
            result['relics'].extend(_relics(staged, detail, 2 if number == 6 else 1, now, rng,
                                             unlocked_ids=unlocked_relic_ids(state)))
        elif number == 3:
            staged['player']['property']['shield'] += 3
        elif number == 7:
            zone = staged['map']['zones'].get(str(staged['player']['cursor']['zone']), {})
            grid = staged['module']['gridZone']['zones'].get(zone.get('id'), {})
            native_nodes = grid.get('nodes', {})
            for key, node in zone.get('nodes', {}).items():
                native = native_nodes.get(key)
                # Match _reveal_keys: a node hidden in both fields is still
                # one reveal. Only matched map/native nodes are counted; an
                # orphaned legacy grid entry is not evidence of a real node.
                if (isinstance(native, dict)
                        and (native.get('show') is False
                             or node.get('visibility') not in (None, 0, 'NORMAL'))):
                    result['revealed'] += 1
                node['visibility'] = 0
            for node in native_nodes.values():
                if isinstance(node, dict):
                    node['show'] = True
        elif number == 9:
            pool = [item_id for item_id in supported_scrap_pool(detail, config, move_ids=move_ids)
                    if scrap_kind(detail, config, item_id) == 'MOVE']
            if not pool:
                raise ValueError('安全角落概念体没有已接入的加工品候选，未消耗次数')
            item_id = rng.choice(pool)
            grant_scrap(staged, detail, config, item_id, now=now)
            result['scraps'].append(item_id)
        else:
            continue
        _consume(staged, inst_id, number)
        if number in _ONCE:
            result['consumed'].append(inst_id)
    ledger[receipt] = deepcopy(result)
    _commit(current, private, staged, state)
    return result


def settle_battle(current, detail, private, *, now, receipt_id, rng=None):
    """Pay consumed white-bird's one extra relic once after the actual battle."""
    _inventory(current)
    state = deepcopy(private)
    ledger, receipt = _receipt(state, 'settle', receipt_id)
    if receipt in ledger:
        return deepcopy(ledger[receipt])
    staged = deepcopy(current)
    drops = state.setdefault('cultivation', {}).setdefault('battleDrops', {})
    count = drops.pop(receipt_id, 0)
    from .roguerewards import unlocked_relic_ids
    result = _relics(staged, detail, count, now, rng or random.SystemRandom(),
                     unlocked_ids=unlocked_relic_ids(state))
    ledger[receipt] = deepcopy(result)
    _commit(current, private, staged, state)
    return result


def on_nature_sale(current, detail, module_config, private, *, item_id,
                   price, now, receipt_id, rng=None):
    """Call within the same atomic transaction as a validated >=50 gold sale."""
    _inventory(current)
    if type(price) is not int or price < 0:
        raise ValueError('自然物成交价无效')
    state = deepcopy(private)
    ledger, receipt = _receipt(state, 'sale', receipt_id)
    if receipt in ledger:
        return deepcopy(ledger[receipt])
    if price < 50 or scrap_kind(detail, module_config, item_id) != 'GOODS':
        return []
    staged = deepcopy(current)
    rng = rng or random.SystemRandom()
    result = []
    from .roguerewards import unlocked_relic_ids
    for inst_id, item in list(_inventory(staged).items()):
        if item.get('id') == 'rogue_6_scrap_P_08':
            result.extend(_relics(staged, detail, 2, now, rng, precious=True,
                                  allow_empty=True, unlocked_ids=unlocked_relic_ids(state)))
            _consume(staged, inst_id, 8)
    ledger[receipt] = deepcopy(result)
    _commit(current, private, staged, state)
    return result
