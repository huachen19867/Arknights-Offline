"""Exploration/merchant effects of an actually placed ideal domain.

Coverage uses the current native map node keys. Merchant integer prices retain
this offline shop's ceil convention; unpublished original rounding is unknown.
"""
from decimal import Decimal, ROUND_CEILING

from .rogueweather import covers, clear

from .rogueweathercombat import SUPPORTED_TYPES as COMBAT_TYPES

SUPPORTED_TYPES = ('rogue_6_weather_5', 'rogue_6_weather_7', 'rogue_6_weather_9') + COMBAT_TYPES


def active_type(current, base, *, position=None):
    if not covers(current, position=position):
        return False
    return current['module']['weather']['currentMain'].rsplit('_', 1)[0] == base


def storage_phase(current):
    if not active_type(current, 'rogue_6_weather_5'):
        return 0
    return {'a': 1, 'b': 2, 'c': 3}[current['module']['weather']['currentMain'][-1]]


def scrap_quote(current, value):
    phase = storage_phase(current)
    if not phase:
        return value
    ratio = {1: Decimal('.9'), 2: Decimal('.7'), 3: Decimal('.5')}[phase]
    return int((Decimal(value) * ratio).to_integral_value(rounding=ROUND_CEILING))


def trim_goods(current, private, node_type, goods):
    """Withhold physical slots, retaining the unsold goods for source removal."""
    if not isinstance(private, dict) or node_type not in (4096, 2097152):
        return goods
    from .rogueshop import shop_key
    meta = private.setdefault('shopMeta', {}).setdefault(shop_key(current), {})
    meta.pop('weatherHiddenGoods', None)
    count = min(storage_phase(current), max(0, len(goods) - 1))
    if count:
        meta['weatherHiddenGoods'] = goods[-count:]
        return goods[:-count]
    return goods


def restore_goods(current, meta, shop):
    if storage_phase(current):
        return
    hidden = meta.pop('weatherHiddenGoods', [])
    if hidden:
        goods = shop.setdefault('goods', [])
        next_index = max((int(row['index']) for row in goods), default=-1) + 1
        for row in hidden:
            row['index'] = str(next_index)
            next_index += 1
            goods.append(row)


def blocks_reveal(current, position):
    return active_type(current, 'rogue_6_weather_9', position=position)


def complete_source(current, detail, private, key, *, now, rng):
    """Called only on accepted node completion, after battle rewards close."""
    removed = clear(current, key)
    if removed is None:
        return None
    from .roguerewards import relic_pool, unlocked_relic_ids
    from .rogueengine import add_relic
    unlocked = unlocked_relic_ids(private)
    awarded = []
    for owned in list(current['inventory']['relic'].values()):
        if owned.get('used'):
            continue
        for buff in (detail['relics'].get(owned.get('id')) or {}).get('buffs') or []:
            if buff.get('key') != 'immediate_reward_on_weather_clear':
                continue
            board = {r['key']: r.get('valueStr') if r.get('valueStr') is not None
                     else r.get('value') for r in buff.get('blackboard') or []}
            count = board.get('count')
            if type(count) not in (int, float) or not float(count).is_integer() or count < 0:
                raise ValueError('实托邦清除奖励数量无效')
            count = int(count)
            if board.get('id') == 'rogue_6_ap':
                current['module']['gridZone']['stepRemain'] += count
                current['module']['gridZone']['needConfirmStepZero'] = False
            elif board.get('id') == 'pool_treasure':
                # Retain the existing explicit uniform supported relic pool;
                # do not claim unpublished server rarity/drop weights.
                for _ in range(count):
                    pool = relic_pool(current, detail, unlocked_ids=unlocked)
                    if not pool:
                        kettle = 'rogue_6_relic_legacy_1'
                        if kettle not in (detail.get('relics') or {}) or kettle not in (detail.get('items') or {}):
                            raise ValueError('实托邦清除奖励缺少热水壶兜底定义')
                        pool = [kettle]
                    item_id = rng.choice(pool)
                    if add_relic(current, detail, item_id, now, rng=rng,
                                 unlocked_ids=unlocked) is not None:
                        awarded.append(item_id)
            else:
                raise ValueError('尚未支持的实托邦清除奖励')
    serial = private.get('weatherClearSerial', 0) + 1
    private['weatherClearSerial'] = serial
    private.setdefault('weatherClears', []).append({**removed, 'serial': serial,
                                                   'zone': current['player']['cursor']['zone'],
                                                   'node': key, 'relics': awarded})
    private['weatherClears'] = private['weatherClears'][-32:]
    return removed
