"""Pure persisted roguelike shop operations; no network or account storage.

Native fields/URI and repeat visits are evidenced; assortment sizes and prices
are explicit offline compatibility values, not unpublished official pools.
"""
from copy import deepcopy
import math
import random

SHOP_TYPES = (8, 4096, 2097152)
SHOP_PENDING_TYPES = ('SHOP', 'BATTLE_SHOP')
SCRAP_SHOP = 2097152
VERSION = 3
REFRESH_LIMIT = 4

# PRTS 黑流树海/引擎配件目录: base purchase prices, not sellPrice
# (the latter is the component's resale appraisal). Missing IDs are not sold
# by either trader or have no established base price in the current catalogue.
_SCRAP_SHOP_PRICES = {
    **{f'rogue_6_scrap_G_{n:02}': p for n, p in {
        1: 4, 2: 4, 3: 4, 4: 8, 5: 6, 6: 12, 7: 12,
        13: 6, 14: 6, 15: 4, 17: 8, 19: 6}.items()},
    **{f'rogue_6_scrap_M_{n:02}': p for n, p in {
        1: 2, 2: 2, 3: 4, 4: 6, 5: 4, 6: 4, 7: 4, 8: 8,
        9: 8, 10: 12, 13: 4, 14: 12, 15: 2, 16: 16}.items()},
    **{f'rogue_6_scrap_P_{n:02}': p for n, p in {
        1: 4, 2: 4, 3: 4, 4: 8, 5: 8, 6: 8, 7: 4, 8: 4, 9: 8}.items()},
}


def shop_key(current):
    cursor = current['player']['cursor']
    pos = cursor['position']
    return f"{cursor['zone']}/{pos['x'] * 100 + pos['y']}"


def pending_type(current, node_type):
    # RL06 selects its yellow/common controller by cursor node type, not ID.
    return 'BATTLE_SHOP' if node_type == 4096 else 'SHOP'


def _node_type(current, private):
    meta = private.get('shopMeta', {}).get(shop_key(current), {})
    return meta.get('nodeType', 4096 if current['game']['theme'] != 'rogue_1' else 8)


def current_shop(current):
    queue = current['player']['pending']
    if not queue or queue[0].get('type') not in SHOP_PENDING_TYPES:
        raise ValueError('当前没有打开商店，请先完成待处理流程')
    pending = queue[0]
    content = pending.get('content') or {}
    field = 'battleShop' if pending['type'] == 'BATTLE_SHOP' else 'shop'
    selected = content.get(field)
    if selected is None and field == 'battleShop':
        # Read-only support for this project's old malformed type19 snapshots.
        # Both native readers are synchronized before producing responses.
        selected = content.get('shop')
    if not isinstance(selected, dict):
        raise ValueError('当前商店内容缺失，请重新同步')
    return selected


_SHOP_STAGES = {'rogue_2': ('ro2_ev_4', 'ro2_ev_5'), 'rogue_3': ('ro3_ev_6', 'ro3_ev_7'),
                'rogue_4': ('ro4_ev_1', 'ro4_ev_2'), 'rogue_5': ('ro5_ev_1', 'ro5_ev_2')}


def battle_available(current, detail, private, node_type):
    game = current['game']
    if (game['theme'] not in _SHOP_STAGES or game.get('mode') != 'NORMAL' or node_type != 4096
            or private.get('shopRobbery') or not 1 <= current['player']['cursor']['zone'] <= 5):
        return False
    return True


def start_robbery(current, detail, private, body):
    from .roguebattle import _node, _prepare_battle_node
    shop = current_shop(current)
    cursor = current['player']['cursor']
    key, node = _node(current, cursor['position'])
    location = shop_key(current)
    if (body or current['player']['pending'][0]['type'] != 'BATTLE_SHOP'
            or len(current['player']['pending']) != 1 or not shop.get('canBattle') or not shop.get('hasBoss')
            or shop.get('id') == 'zone_sky_1_sacrifice'
            or not battle_available(current, detail, private, node['type'])
            or private.get('shopMeta', {}).get(location, {}).get('nodeType') != 4096
            or key in private.get('cleared', {}).get(str(cursor['zone']), [])
            or private.get('battle') or private.get('preparedNode')):
        raise ValueError('当前商店不允许挑战行商')
    stage = _SHOP_STAGES[current['game']['theme']][int(cursor['zone'] >= 4)]
    if stage not in detail['stages']:
        raise ValueError('缺少对应的行商关卡')
    cache_shop(current, private, shop)
    private['shopRobbery'] = {'location': location, 'stage': stage}
    node['stage'] = stage
    _prepare_battle_node(current, detail, private, key, node, stage_id=stage)


def robbery_victory(current, private, active):
    receipt = private.get('shopRobbery')
    if not receipt or receipt.get('won'):
        return
    location = shop_key(current)
    if (receipt['location'] != location or receipt['stage'] != active['stageId']
            or active['nodeType'] != 4096 or location != str(active['zone']) + '/' + active['node']):
        raise ValueError('行商战斗与原货架不匹配')
    shop = deepcopy(private['shops'][location])
    shop.update(hasBoss=False, canBattle=False, refreshCnt=0, showRefresh=False, refreshCost=0)
    shop['bank'].update(open=False, canPut=False, canWithdraw=False)
    shop['goods'] = [good for good in shop['goods'] if not phantom_refresh_entry(current, good)
                     and not good.get('_sold') and good.get('count', 0) > 0 and not good.get('ban')]
    for good in shop['goods']:
        good.update(priceCount=0, displayPriceChg=True)
    receipt.update(won=True, returning=True)
    cache_shop(current, private, shop)


def return_to_loot(current, private):
    receipt = private.get('shopRobbery') or {}
    if not receipt.get('returning'):
        return False
    if receipt['location'] != shop_key(current) or not receipt.get('won'):
        raise ValueError('洗劫货架与当前位置不匹配')
    shop = deepcopy(private['shops'][receipt['location']])
    receipt.pop('returning')
    current['player']['pending'].insert(0, {'type': 'BATTLE_SHOP', 'content': {
        'battleShop': shop, 'popReport': False, 'done': False}})
    current['player']['state'] = 'PENDING'
    return True


def synchronize_content(current, private=None):
    """Bridge the two native shop readers with the same current content.

    Public implementations disagree on type19's field. Main shop rendering
    and helper/plugin readers must see identical stock/controls; both fields
    are actual ShopContent fields, not invented extra UI flags.
    """
    for pending in current.get('player', {}).get('pending', []):
        if pending.get('type') not in SHOP_PENDING_TYPES:
            continue
        content = pending.get('content') or {}
        field = 'battleShop' if pending['type'] == 'BATTLE_SHOP' else 'shop'
        shop = content.get(field)
        if shop is None and field == 'battleShop':
            shop = content.get('shop')
        if isinstance(shop, dict):
            robbery = (private or {}).get('shopRobbery') or {}
            if robbery.get('won') and not (private or {}).get('skyReturn') and shop.get('id') != 'zone_sky_1_sacrifice':
                shop['hasBoss'] = False
            else:
                shop.setdefault('hasBoss', True)
            content[field] = shop
            if pending['type'] == 'BATTLE_SHOP':
                content['shop'] = shop


def _buffs(current, detail):
    for owned in (current.get('inventory', {}).get('relic') or {}).values():
        if not isinstance(owned, dict) or owned.get('used'):
            continue
        definition = (detail.get('relics') or {}).get(owned.get('id'), {})
        yield from definition.get('buffs', [])


def _price_buffs(current, detail, private):
    yield from _buffs(current, detail)
    if current['game']['theme'] == 'rogue_3' and (private or {}).get('samiTotemNodes'):
        entries = private['samiTotemNodes'].get(shop_key(current), [])
        for entry in entries:
            if entry['effect'] == 'rogue_3_totem_G_E2' and entry['synergy']:
                yield from detail['relics']['node_effect_G_E2_a']['buffs']
    if current['game']['theme'] == 'rogue_5':
        from .mailcore import load_roguelike_topic
        from .roguecopper import _buffs as coin_buffs
        for coin in ((current.get('module', {}).get('copper') or {}).get('bag') or {}).values():
            if coin.get('isDrawn'):
                config = load_roguelike_topic()['modules']['rogue_5']
                yield from coin_buffs(detail, config, coin['id'])


def _price(current, detail, item_id, *, private=None):
    item = detail['items'][item_id]
    # Fixed public reference explicitly labels 4/8/2 as its compatibility
    # pricing. SCRAP uses its own compatible 4; sellPrice is NOT a buy price.
    if item['type'] == 'SCRAP' and current['game']['theme'] == 'rogue_6':
        if item_id not in _SCRAP_SHOP_PRICES:
            raise ValueError('该黑流零件没有已核实的商店售价')
        base = _SCRAP_SHOP_PRICES[item_id]
    elif item['type'] == 'RELIC' and current['game']['theme'] == 'rogue_1':
        from .roguephantom import shop_prices
        base = shop_prices().get(item_id, 8)  # Old saved stock may contain event-only relics.
    elif item['type'] == 'RELIC' and current['game']['theme'] in (
            'rogue_2', 'rogue_3', 'rogue_4', 'rogue_5', 'rogue_6'):
        prices = {'NORMAL': 8, 'RARE': 12, 'SUPER_RARE': 16}
        if item.get('rarity') not in prices:
            raise ValueError('该藏品缺少已核实的稀有度售价')
        base = prices[item['rarity']]
    else:
        base = {'RECRUIT_TICKET': 4, 'RELIC': 8, 'ACTIVE_TOOL': 2, 'SCRAP': 4}[item['type']]
    ratio = 1.0
    gold_id = (detail.get('gameConst') or {}).get('goldItemId')
    for buff in _price_buffs(current, detail, private):
        bkey = buff.get('key')
        if bkey in ('shop_discount', 'shop_discount_rarity'):
            board = {b['key']: b for b in buff.get('blackboard', [])}
            if bkey == 'shop_discount_rarity' and board['rarity']['valueStr'] != item.get('rarity'):
                continue
            if board.get('id', {}).get('valueStr') != gold_id:
                continue
            up = board.get('up', {}).get('value')
            if isinstance(up, (float, int)) and -1 <= up <= 0:
                ratio *= max(0.0, 1.0 + up)
            continue
        if bkey != 'shop_discount_item':
            continue
        board = {b['key']: b for b in buff.get('blackboard', [])}
        if ('prob' in board or board.get('type', {}).get('valueStr') != item['type']
                or board.get('rarity', {}).get('valueStr') != item.get('rarity')):
            continue
        value = board.get('ratio', {}).get('value')
        if isinstance(value, (float, int)) and 0 <= value <= 1:
            ratio *= value
    if current['game']['theme'] == 'rogue_1':
        from .roguephantom import active_capsule_id
        cap = active_capsule_id(current)
        if cap == 'rogue_1_capsule_11':
            ratio *= 0.5
        elif cap == 'rogue_1_capsule_24' and isinstance(private, dict):
            ratio *= float(private.get('capsule24Ratio', 1.0))
    from .roguechaos import shop_price
    price = shop_price(current, max(0, math.ceil(base * ratio)), standard_price=base)
    if current['game']['theme'] == 'rogue_4':
        from .roguesarkaz import shop_price as sarkaz_shop_price
        price = sarkaz_shop_price(current, price)
    elif current['game']['theme'] == 'rogue_5':
        from .roguejieyuan import shop_price as jieyuan_shop_price
        price = jieyuan_shop_price(current, price)
    return base, price


def _good(current, detail, item_id, index, *, private=None):
    original, price = _price(current, detail, item_id, private=private)
    return {'index': str(index), 'itemId': item_id, 'count': 1,
            'priceId': detail['gameConst']['goldItemId'], 'priceCount': price,
            'origCost': original, 'displayPriceChg': price != original, 'ban': 0}


def add_investment_goods(current, detail, private, shop, count, *, rng=None, module_config=None):
    """Append newly unlocked investment goods without replacing current stock."""
    if type(count) is not int or count < 0:
        raise ValueError('投资商品位数量无效')
    if not count or current.get('game', {}).get('theme') != 'rogue_6':
        return 0
    from .roguerewards import relic_pool, class_ticket_pool, supported_scrap_pool, unlocked_relic_ids
    from .roguetraining import training_tickets
    goods = shop.get('goods')
    if not isinstance(goods, list) or any(not isinstance(row, dict)
            or not isinstance(row.get('index'), str) or not row['index'].isdigit() for row in goods):
        raise ValueError('当前商店商品编号无效，无法追加投资商品')
    hidden = (((private.get('shopMeta') or {}).get(shop_key(current)) or {})
              .get('weatherHiddenGoods') or [])
    if not isinstance(hidden, list) or any(not isinstance(row, dict) for row in hidden):
        raise ValueError('实托邦隐藏商品数据无效')
    scrap_cfg = (module_config or {}).get('scrap') or {}
    scraps = ([iid for iid in supported_scrap_pool(detail, module_config) if iid in _SCRAP_SHOP_PRICES]
              if isinstance(scrap_cfg.get('moveScrapData'), dict) else [])
    tools = [iid for iid in detail.get('traps', {})
             if detail.get('items', {}).get(iid, {}).get('type') == 'ACTIVE_TOOL']
    candidates = sorted((set(relic_pool(current, detail, unlocked_ids=unlocked_relic_ids(private)))
                         | set(class_ticket_pool(current, detail)) | set(tools) | set(scraps))
                        - {row.get('itemId') for row in [*goods, *hidden]} - set(training_tickets(detail)))
    selected = (rng or random.SystemRandom()).sample(candidates, min(count, len(candidates)))
    index = max((int(row['index']) for row in goods), default=-1) + 1
    for item_id in selected:
        goods.append(_good(current, detail, item_id, index))
        index += 1
    return len(selected)


def make_goods(current, detail, node_type, *, rng=None, module_config=None,
               private=None):
    """Finite supported assortment: 6 relics, 2 vouchers, 1 tool, 1 scrap.

    Yellow shops offer 8 supported nature goods. Official weights and slot
    counts are not in the public topic table. Never sell endings/system relics
    or unimplemented seed/passive/vehicle effects as if fully functional.
    """
    from .roguerewards import relic_pool, class_ticket_pool, supported_scrap_pool, unlocked_relic_ids
    rng = rng or random.SystemRandom()
    ids = []

    def sample(pool, count):
        ids.extend(rng.sample(pool, min(count, len(pool))))

    scraps = []
    if current['game']['theme'] == 'rogue_6':
        scrap_config = (module_config or {}).get('scrap')
        # Only black-flow tree-sea defines the separate processed-goods pool.
        # Other themes also have module config dictionaries, but their `scrap`
        # entry is null; treating that as a shared pool crashed normal shops.
        if isinstance(scrap_config, dict) and isinstance(scrap_config.get('moveScrapData'), dict):
            scraps = [iid for iid in supported_scrap_pool(detail, module_config)
                      if iid in _SCRAP_SHOP_PRICES]
    if node_type == SCRAP_SHOP:
        if current['game']['theme'] != 'rogue_6':
            raise ValueError('秘境行商仅适用于黑流树海')
        sample(scraps, 8)
    else:
        relics = relic_pool(current, detail, unlocked_ids=unlocked_relic_ids(private))
        if current['game']['theme'] == 'rogue_1':
            from .roguephantom import shop_prices
            relics = [key for key in relics if key in shop_prices()]
        if current['game']['theme'] == 'rogue_6' and node_type == 4096:
            from .roguetraining import training_tickets
            # relic_pool already excludes active owned relics but permits
            # exhausted one-shot copies. Excluding every historical copy here
            # leaves the sole unowned training as the offer on every refresh.
            # This is an offline assortment policy; server weights are unknown.
            training_ids = set(training_tickets(detail).values())
            training = sorted(training_ids & set(relics))
            ordinary = [rid for rid in relics if rid not in training_ids]
            sample(ordinary, 5 if training else 6)
            sample(training, 1)
        else:
            extra_slots = 0
            cur_theme = current['game']['theme']
            if cur_theme == 'rogue_1' and current['game'].get('mode') == 'NORMAL':
                record = (private or {}).get('phantomBankStartingRecord', 0)
                extra_slots = sum(row['rewardType'] == 'ADD_SHOP_POS' and record >= row['unlockGoldCnt']
                                  for row in detail['bankRewards'])
            elif cur_theme in ('rogue_2', 'rogue_3', 'rogue_4', 'rogue_5') and current['game'].get('mode') == 'NORMAL':
                bank = (private or {}).get('bankSnapshot') or {}
                metric = (bank.get('totalPut', 0)
                          if (detail.get('gameConst') or {}).get('bankRewardCountType') == 'TOTAL_SUM'
                          else bank.get('record', 0))
                if type(metric) is int and metric > 0:
                    extra_slots = sum(row.get('rewardType') == 'ADD_SHOP_POS'
                                      and type(row.get('unlockGoldCnt')) is int
                                      and metric >= row['unlockGoldCnt']
                                      for row in detail.get('bankRewards') or [])
            sample(relics, 6 + extra_slots)
        tickets = class_ticket_pool(current, detail)
        if current['game']['theme'] == 'rogue_1':
            from .roguephantom import upgrade_reward_item
            chosen_tickets = []
            for ticket_id in rng.sample(tickets, min(2, len(tickets))):
                upgraded = upgrade_reward_item(current, detail, ticket_id, 'shop')
                if upgraded not in chosen_tickets:
                    chosen_tickets.append(upgraded)
            ids.extend(chosen_tickets)
        elif any(row.get('valueStr') == 'pool_recruit_2:pool_recruit_temp_01'
                 for buff in _buffs(current, detail) if buff.get('key') == 'change_shop_slot_pool'
                 for row in buff['blackboard'] if row.get('key') == 'mapping'):
            sample(tickets, 1)
            ids.append(current['game']['theme'] + '_recruit_ticket_temp_6')
        else:
            sample(tickets, 2)
        tools = sorted(k for k in detail.get('traps', {})
                       if detail['items'].get(k, {}).get('type') == 'ACTIVE_TOOL')
        sample(tools, 1)
        sample(scraps, 1)
    beta_id = 'rogue_6_relic_final_2'
    beta_offer = False
    if node_type == 4096:
        from .rogue6ending2 import eligible_shop
        if eligible_shop(current, detail, private):
            # The player requested the early green-shop ending item reliably;
            # preserve the ordinary ending-unlock and floor eligibility gates.
            beta_offer = True
    if beta_offer and ids:
        # Replace one ordinary relic slot to retain the native assortment size.
        from .roguetraining import training_tickets
        training_ids = set(training_tickets(detail).values())
        replace = next((i for i, item_id in enumerate(ids)
                        if item_id in (detail.get('relics') or {})
                        and item_id not in training_ids), None)
        if replace is None:
            ids.append(beta_id)
        else:
            ids[replace] = beta_id
    if current['game']['theme'] == 'rogue_6' and node_type == 4096:
        extra = 0
        bank = (private or {}).get('bankSnapshot') or {}
        invested = bank.get('totalPut', 0)
        if type(invested) is not int or invested < 0:
            raise ValueError('商店投资累计数值无效')
        for reward in detail.get('bankRewards') or []:
            if reward.get('rewardType') != 'ADD_SHOP_POS':
                continue
            threshold = reward.get('unlockGoldCnt')
            if type(threshold) is not int or threshold < 0:
                raise ValueError('投资商品位解锁条件无效')
            extra += int(invested >= threshold)
        if (type(current['game'].get('modeGrade')) is int
                and current['game']['modeGrade'] >= 6
                and 'rogue_6_difficulty_2' in ((private or {}).get('outerUnlocked') or [])):
            extra += 2
        # Slot types and official weights are unavailable. Draw the unlocked
        # investment and difficulty goods from supported, distinct candidates.
        candidates = sorted((set(relic_pool(current, detail, unlocked_ids=unlocked_relic_ids(private)))
                             | set(class_ticket_pool(current, detail))
                             | set(tools) | set(scraps)) - set(ids) - training_ids)
        sample(candidates, extra)
    if not ids:
        raise ValueError('商店没有可用的真实主题商品')
    if current['game']['theme'] == 'rogue_1' and isinstance(private, dict):
        from .roguephantom import active_capsule_id
        if active_capsule_id(current) == 'rogue_1_capsule_24' and 'capsule24Ratio' not in private:
            private['capsule24Ratio'] = round(rng.uniform(0.1, 1.5), 2)
    goods = [_good(current, detail, item_id, i, private=private) for i, item_id in enumerate(ids)]
    if beta_offer:
        beta = next(row for row in goods if row['itemId'] == beta_id)
        beta['priceCount'] = 1
        beta['origCost'] = 1
        beta['displayPriceChg'] = False
    from .rogueweatherlocal import trim_goods
    if node_type == 4096:
        from .rogueending23 import shop_goods
        goods = shop_goods(current, detail, private, goods)
    return trim_goods(current, private, node_type, goods)


def _refresh_cost(current, used):
    if current['game']['theme'] == 'rogue_5':
        return 1 + used + int(current['game'].get('modeGrade', 0) >= 12)
    surcharge = 4 if (current['game']['theme'] == 'rogue_6'
                      and current['game'].get('modeGrade', 0) >= 16) else 0
    return 4 * (used + 1) + surcharge


def _refresh_fields(current, private, shop):
    meta = private.setdefault('shopMeta', {}).setdefault(shop_key(current), {})
    used = meta.setdefault('refreshes', 0)
    # refreshCnt is the count remaining for the native count-valid UI; the
    # copied reference's 0 -> 1 -> ... counter is not trusted as native proof.
    limit = REFRESH_LIMIT
    if current['game']['theme'] == 'rogue_5' and not private.get('skyReturn'):
        limit = 3 if 'rogue_5_outbuff_5' in private.get('outerUnlocked', []) else 0
    shop['refreshCnt'] = max(0, limit - used)
    shop['refreshCost'] = _refresh_cost(current, used) if used < limit else 0
    shop['showRefresh'] = limit > 0
    # Phantom (rogue_1) and Mizuki (rogue_2) have no native shop refresh button
    # in the client prefab. Reserve a distinct index per roll as a fallback
    # entry; rogue_3–rogue_6 rely on the native showRefresh + /rlv2/refreshShop.
    theme = current['game']['theme']
    if theme in ('rogue_1', 'rogue_2') and shop['refreshCnt']:
        index = str(900 + used)
        gold_id = f'{theme}_gold'
        if not any(g['index'] == index for g in shop['goods']):
            shop['goods'].append({
                'index': index, 'itemId': gold_id, 'count': 1,
                'priceId': gold_id, 'priceCount': shop['refreshCost'],
                'origCost': shop['refreshCost'], 'displayPriceChg': False, 'ban': 0})


def phantom_refresh_entry(current, good):
    theme = current['game']['theme']
    return (theme in ('rogue_1', 'rogue_2')
            and good.get('itemId') == f'{theme}_gold'
            and good.get('index') in ('900', '901', '902', '903'))


def _quotes(current, detail, module_config):
    if current['game']['theme'] != 'rogue_6' or module_config is None:
        return []
    from .rogue6nodes import scrap_kind
    result = []
    for inst, entry in current['module']['scrap']['inventory'].items():
        scrap_kind(detail, module_config, entry['id'])
        value = entry.get('value')
        if type(value) is not int or value < 0:
            raise ValueError('零件估价无效，未生成回收报价')
        from .rogueweatherlocal import scrap_quote
        quoted = scrap_quote(current, value)
        result.append({'index': inst, 'itemId': entry['id'], 'count': 1,
                       'priceId': detail['gameConst']['goldItemId'],
                       'priceCount': quoted, 'origCost': value,
                       'displayPriceChg': quoted != value, 'ban': 0})
    return result


def cache_shop(current, private, shop):
    """Persist inventory and native grid preview together after every change."""
    private.setdefault('shops', {})[shop_key(current)] = deepcopy(shop)
    cursor = current['player']['cursor']
    zone_id = current['map']['zones'].get(str(cursor['zone']), {}).get('id')
    grid = ((current.get('module') or {}).get('gridZone') or {}).get('zones', {}).get(zone_id)
    if grid is not None:
        node_key = shop_key(current).split('/', 1)[1]
        node = grid.get('nodes', {}).get(node_key)
        if node is not None:
            node.setdefault('content', {})['shop'] = {
                'goods': [g['itemId'] for g in shop.get('goods', [])
                          if g.get('count', 0) > 0 and not g.get('_sold')]}


def open_shop(current, detail, private, node_type, *, rng=None, module_config=None):
    """Return persisted content; caller inserts appropriate native pending."""
    if node_type not in SHOP_TYPES:
        raise ValueError('该节点不是已支持的商店')
    key = shop_key(current)
    saved = private.setdefault('shops', {}).get(key)
    meta = private.setdefault('shopMeta', {}).setdefault(key, {})
    shop = deepcopy(saved) if saved is not None else {}
    if shop:
        from .rogueweatherlocal import restore_goods
        restore_goods(current, meta, shop)
    if not shop:
        shop['goods'] = make_goods(current, detail, node_type, rng=rng,
                                   module_config=module_config, private=private)
    elif meta.get('version') != VERSION:
        # Repair the old relic-only stock once, without unselling/repricing old
        # rows or replacing a legitimately persisted assortment on each visit.
        additions = make_goods(current, detail, node_type, rng=rng,
                               module_config=module_config, private=private)
        known = {g['itemId'] for g in shop.get('goods', [])}
        indices = [g.get('index') for g in shop.get('goods', [])]
        if any(not isinstance(index, str) or not index.isdigit() for index in indices):
            raise ValueError('旧商店商品编号无效，未迁移货架')
        next_index = max((int(index) for index in indices), default=-1) + 1
        for good in additions:
            if good['itemId'] not in known:
                good['index'] = str(next_index)
                next_index += 1
                shop['goods'].append(good)
                known.add(good['itemId'])
    meta.update(version=VERSION, nodeType=node_type)
    zone = current['map']['zones'].get(str(current['player']['cursor']['zone']), {})
    # zone_1_shop is evidenced by public source; other zone/yellow IDs are
    # stable local identifiers, not claimed official IDs. Native UI uses type.
    shop['id'] = zone.get('id', 'zone_1') + ('_scrap_shop' if node_type == SCRAP_SHOP else '_shop')
    from .roguebank import update_fields
    update_fields(current, detail, private, shop, node_type)
    shop.update(canBattle=battle_available(current, detail, private, node_type),
                hasBoss=True, hasBuyLimit=False, buyLimit=0)
    _refresh_fields(current, private, shop)
    shop['recycleGoods'] = _quotes(current, detail, module_config)
    shop['recycleCount'] = len(shop['recycleGoods'])
    if node_type == 4096 and (private.get('shopRobbery') or {}).get('won') and not private.get('skyReturn'):
        shop.update(hasBoss=False, goods=[], refreshCnt=0, showRefresh=False, refreshCost=0,
                    recycleGoods=[], recycleCount=0)
        shop['bank'].update(open=False, canPut=False, canWithdraw=False)
    cache_shop(current, private, shop)
    return shop


def refresh_shop(current, detail, private, *, rng=None, module_config=None, free=False):
    shop = current_shop(current)
    if shop.get('hasBoss') is False:
        raise ValueError('洗劫后不能刷新货架')
    if current['game']['theme'] == 'rogue_5' and shop.get('id') == 'zone_sky_1_sacrifice':
        raise ValueError('易与没有刷新货架')
    _refresh_fields(current, private, shop)
    if not shop['showRefresh'] or shop['refreshCnt'] <= 0:
        raise ValueError('当前商店已无可用刷新次数')
    cost = shop['refreshCost']
    prop = current['player']['property']
    if not free:
        if current['game']['theme'] == 'rogue_5':
            cons = current.setdefault('inventory', {}).setdefault('consumable', {})
            have = int(cons.get('rogue_5_divinationkit') or 0)
            if have < cost:
                raise ValueError('票券不足，不能刷新商店')
        elif prop['gold'] < cost:
            raise ValueError('源石锭不足，不能刷新商店')
    goods = make_goods(current, detail, _node_type(current, private), rng=rng,
                       module_config=module_config, private=private)
    if not free:
        if current['game']['theme'] == 'rogue_5':
            cons = current.setdefault('inventory', {}).setdefault('consumable', {})
            cons['rogue_5_divinationkit'] = int(cons.get('rogue_5_divinationkit') or 0) - cost
        else:
            prop['gold'] -= cost
    private['shopMeta'][shop_key(current)]['refreshes'] += 1
    shop['goods'] = goods
    _refresh_fields(current, private, shop)
    shop['recycleGoods'] = _quotes(current, detail, module_config)
    shop['recycleCount'] = len(shop['recycleGoods'])
    from .roguebank import update_fields
    update_fields(current, detail, private, shop, _node_type(current, private))
    cache_shop(current, private, shop)
    return {}


def buy_good(current, detail, private, index, *, now, module_config=None):
    from .rogueending45 import buy_box
    special = buy_box(current, detail, module_config, private, index, now=now)
    if special is not None:
        return special
    """Validate before charging; caller commits its copied account atomically."""
    shop = current_shop(current)
    if isinstance(index, list):
        if len(index) != 1:
            raise ValueError('请一次选择一件商品')
        index = index[0]
    if type(index) not in (str, int) or not str(index).isdigit():
        raise ValueError('商品选择无效')
    good = next((g for g in shop['goods'] if g['index'] == str(index)), None)
    if good is None:
        raise ValueError('商品不存在')
    if good.get('_sold') or good.get('count') == 0:
        return {}
    if good.get('ban', 0):
        raise ValueError('该商品栏位不可购买')
    if phantom_refresh_entry(current, good):
        used = private['shopMeta'][shop_key(current)]['refreshes']
        if good['index'] != str(900 + used) or good['priceCount'] != _refresh_cost(current, used):
            raise ValueError('刷新报价已变化，请重新选择')
        return refresh_shop(current, detail, private, module_config=module_config)
    item_id = good['itemId']
    item_type = detail['items'].get(item_id, {}).get('type')
    if item_type not in ('RELIC', 'RECRUIT_TICKET', 'ACTIVE_TOOL', 'SCRAP', 'GOLD', 'COPPER'):
        raise ValueError('该商品类型尚未支持')
    if good['priceId'] != detail['gameConst']['goldItemId']:
        raise ValueError('该商品货币尚未支持')
    if type(good.get('priceCount')) is not int or good['priceCount'] < 0:
        raise ValueError('商品价格无效')
    if type(good.get('count')) is not int or good['count'] != 1:
        raise ValueError('该商品数量尚未支持')
    if item_type == 'ACTIVE_TOOL' and (current['inventory'].get('trap') or {}).get('count', 0):
        raise ValueError('已有战术道具，请先使用后购买')
    if item_type == 'SCRAP':
        if module_config is None:
            raise ValueError('零件商品缺少主题配置')
        from .rogue6nodes import scrap_kind
        scrap_kind(detail, module_config, item_id)
    if item_type == 'COPPER':
        from .roguecopper import capability_reason
        reason = capability_reason(detail, module_config, item_id)
        if reason:
            raise ValueError(reason)
    prop = current['player']['property']
    if prop['gold'] < good['priceCount']:
        raise ValueError('源石锭不足')
    # Stage effects too, so an unsupported relic effect cannot leave a charge.
    staged = deepcopy(current)
    extra = {}
    if item_type == 'RELIC':
        from .rogueengine import add_relic
        from .roguerewards import unlocked_relic_ids
        if add_relic(staged, detail, item_id, now, module_config=module_config,
                     unlocked_ids=unlocked_relic_ids(private)) is None:
            raise ValueError('该藏品已达持有上限，未扣除源石锭')
    elif item_type == 'RECRUIT_TICKET':
        from .rogueengine import add_ticket
        extra['_activateRecruitTicket'] = add_ticket(staged, item_id, now, source='shop')
    elif item_type == 'ACTIVE_TOOL':
        staged['inventory']['trap'] = {'index': item_id, 'id': item_id, 'count': 1, 'ts': now}
    elif item_type == 'SCRAP':
        from .rogue6nodes import grant_scrap
        grant_scrap(staged, detail, module_config, item_id, now=now)
    elif item_type == 'COPPER':
        from .roguecopper import gain
        gain(staged, detail, module_config, item_id, now=now)
    elif item_type == 'GOLD':
        staged['player']['property']['gold'] += 1
    staged['player']['property']['gold'] -= good['priceCount']
    from .roguereliceffects import gift
    gift(staged, detail, 'gift_on_buy', module_config)
    if current['game']['theme'] == 'rogue_1':
        from .roguephantom import on_shop_buy_capsule
        on_shop_buy_capsule(staged, detail, private, rng=random.SystemRandom(), now=now)
    # Keep pending object identities stable for the caller's queue/shop views.
    current['inventory'] = staged['inventory']
    if current['game']['theme'] == 'rogue_1' and isinstance(staged.get('buff'), dict):
        current['buff'] = staged['buff']
    if staged.get('map') != current.get('map'):
        current['map'] = staged['map']
    current['troop'] = staged['troop']
    pending = current['player']['pending']
    pending.extend(deepcopy(staged['player']['pending'][len(pending):]))
    current['module'] = staged['module']
    current['player']['property'] = staged['player']['property']
    good['count'] = 0
    good['_sold'] = True
    # A newly bought scrap is immediately sellable in this same shop. Quotes
    # computed only on entry left the native recycle panel empty until reentry.
    shop['recycleGoods'] = _quotes(current, detail, module_config)
    shop['recycleCount'] = len(shop['recycleGoods'])
    from .roguebank import update_fields
    update_fields(current, detail, private, shop, _node_type(current, private))
    cache_shop(current, private, shop)
    return extra
