"""Conservative tree-sea scenes with explicit, table-audited effects.

The current Excel contains text and nextSceneId, not server effect programs or
an official encounter pool. This is a supported offline subset, sampled evenly;
it never parses arbitrary prose or substitutes money for an unknown scene.
No persistence, account access or service lifecycle operations live here.
"""
from copy import deepcopy
import random
from .rogue6ordinary import SCENES as _DANCE_SCENES


def initialize_expedition_ending_unlock(user, detail, private, *, previous_private=None):
    """Seed the source-exploration choice from actual prior unlock evidence.

    PRTS and current Excel require a completed ending for final_3. The native
    collection enum is LOCKED=0, UNATTAINED=1, ATTAINED=2; table presence, full
    technology and unlocked difficulty are not equivalent unlock evidence.
    This pure helper must be called by the new-game owner before discarding
    the previous settlement. It never invents outer collection/history data.
    """
    current = ((user.get('rlv2') or {}).get('current') or {})
    if (current.get('game') or {}).get('theme') != 'rogue_6':
        return False
    relic_id = 'rogue_6_relic_final_3'
    if relic_id not in (detail.get('relics') or {}):
        raise ValueError('源头探索缺少当前主题怦然信标定义')
    outer = ((user.get('rlv2') or {}).get('outer') or {}).get('rogue_6') or {}
    entry = ((outer.get('collect') or {}).get('relic') or {}).get(relic_id) or {}
    state = entry.get('state') if isinstance(entry, dict) else None
    source = 'collection' if type(state) is int and state in (1, 2) else None
    previous = previous_private if previous_private is not None else (user.get('_rogueOffline') or {})
    prior_source = previous.get('expeditionEndingUnlockSource')
    if (source is None and previous.get('expeditionEndingUnlocked') is True
            and prior_source in ('collection', 'successfulSettlement')):
        source = prior_source
    settlement = previous.get('lastSettlement') or {}
    brief = ((settlement.get('game') or {}).get('brief') or {})
    if (source is None and type(brief.get('success')) is int and brief['success'] == 1
            and brief.get('theme') == 'rogue_6' and brief.get('mode') == 'NORMAL'
            and brief.get('ending') in (detail.get('endings') or {})):
        source = 'successfulSettlement'
    private['expeditionEndingUnlocked'] = source is not None
    if source is not None:
        private['expeditionEndingUnlockSource'] = source
    else:
        private.pop('expeditionEndingUnlockSource', None)
    return source is not None


_ENTRY_CHOICES = {
    'rest': tuple(range(1, 8)),
    'res1': (1, 2), 'res2': (1, 2, 3),
    'relic1': (1, 2, 3, 4), 'relic2': (1, 2, 3),
    'normal1': (1, 2, 3),
    'normal2': (1, 2, 3), 'normal3': (1, 2, 3), 'normal4': (1, 2),
    'res3': (1, 2, 3, 4), 'res4': (1, 2, 3), 'res5': (1, 2, 3),
    'normal5': (1, 2, 3, 4, 5),
    'bomb1': (1, 2, 3),
    'chimera2': (1, 2), 'bat1': (1, 2), 'bat2': (1, 2),
    'bat3': (1, 2, 4), 'bat4': (1, 2, 4), 'bat5': (1, 2),
    'bat6': (1, 2), 'bat6b': (1, 2),
    # Base barrels use the existing, explicitly offline ordinary-relic pool.
    'wish': (1, 2, 3),
}
_POOLS = {16: ('rest',), 32: ('res1', 'res2', 'relic1', 'relic2', 'normal1',
                            'res3', 'res4', 'res5', 'normal2', 'normal4',
                            'normal5', 'bat1', 'bat2', 'bat3', 'bat4', 'bat5', 'bat6',
                            'task1', 'task2'),
          512: ('wish',)}
# PRTS event list floor ranges. normal3 remains out of _POOLS until next-zone
# Hopeful Soil and its real variation effects are supported end to end.
_EVENT_FLOORS = {
    'res1': (1, 2), 'res2': (1, 2), 'res3': (2, 3, 4, 5, 6),
    'res4': (2, 3, 4, 5), 'res5': (1, 2, 3, 4, 5, 6),
    'relic1': (2, 3, 4, 5), 'relic2': (3, 4, 5, 6),
    'normal1': (1, 2, 3), 'normal2': (3, 4, 5),
    'normal3': (2, 3, 4), 'normal4': (2, 3, 4, 5, 6),
    'normal5': (4,),
    'bomb1': (2, 3, 4),
    'chimera2': (3, 4, 5),
    'bat1': (1, 2), 'bat2': (2, 3), 'bat3': (3, 4),
    'bat4': (4, 5, 6), 'bat5': (3, 4, 5), 'bat6': (3, 4), 'bat6b': (3, 4),
    'task1': (4, 5), 'task2': (2, 3, 4),
}
_REPEATABLE_EVENTS = {'res2', 'res3', 'res5'}


def _rotation_candidates(pool, history):
    """Prefer unseen eligible events; only repeat after this floor is exhausted.

    The official encounter weights are not published. This is the offline
    anti-repetition policy, not a statement about official probabilities.
    Retaining prior-floor history prevents repeatedly resetting the entire run.
    """
    unseen = [key for key in pool if key not in history]
    if unseen:
        return unseen
    repeatable = [key for key in pool if key in _REPEATABLE_EVENTS]
    candidates = repeatable or list(pool)
    if len(candidates) > 1 and history and history[-1] in candidates:
        candidates = [key for key in candidates if key != history[-1]]
    return candidates


# (reward item id, exact count, cost item id, exact count). None = unsupported.
_EFFECTS = {
    'choice_ro6_rest_1': ('rogue_6_hpmax', 3, None, 0),
    'choice_ro6_rest_2': ('rogue_6_squad_capacity', 1, None, 0),
    'choice_ro6_rest_3': ('rogue_6_population', 3, None, 0),
    'choice_ro6_rest_4': ('rogue_6_upgrade_ticket_all', 1, None, 0),
    'choice_ro6_rest_5': ('rogue_6_ap', 2, None, 0),
    'choice_ro6_rest_6': ('rogue_6_max_weight', 1, None, 0),
    'choice_ro6_rest_7': (None, 0, None, 0),
    'choice_ro6_res3_1': ('@random', 1, 'rogue_6_gold', 4),
    'choice_ro6_res3_2': ('@random', 1, 'rogue_6_gold', 4),
    'choice_ro6_res3_3': ('@random', 1, 'rogue_6_gold', 4),
    'choice_ro6_res3_4': (None, 0, None, 0),
    'choice_ro6_res4_1': ('rogue_6_ap', 2, None, 0),
    'choice_ro6_res4_2': ('rogue_6_ap', 5, 'rogue_6_hp', -1),
    'choice_ro6_res4_3': (None, 0, None, 0),
    'choice_ro6_res5_1': ('@random', 1, 'rogue_6_gold', 4),
    'choice_ro6_res5_2': ('@random', 3, 'rogue_6_gold', 10),
    'choice_ro6_res5_3': (None, 0, None, 0),
    'choice_ro6_normal5_1': ('rogue_6_relic_artifact_5', 1, 'rogue_6_ap', 3),
    'choice_ro6_normal5_2': ('rogue_6_relic_artifact_5', 1, None, 0),
    'choice_ro6_normal5_3': ('rogue_6_relic_artifact_5', 1, 'rogue_6_relic_cargo_13', 1),
    'choice_ro6_normal5_4': ('rogue_6_ap', 5, None, 0),
    'choice_ro6_normal5_5': ('rogue_6_ap', 1, None, 0),
    'choice_ro6_res1_1': ('rogue_6_population', 3, None, 0),
    'choice_ro6_res1_2': ('rogue_6_gold', 10, None, 0),
    'choice_ro6_res2_1': ('rogue_6_hpmax', 3, None, 0),
    'choice_ro6_res2_2': ('rogue_6_shield', 5, None, 0),
    'choice_ro6_res2_3': (None, 0, None, 0),
    'choice_ro6_relic1_1': ('rogue_6_relic_fight_11', 1, None, 0),
    'choice_ro6_relic1_2': ('rogue_6_relic_legacy_142', 1, None, 0),
    'choice_ro6_relic1_3': ('rogue_6_relic_legacy_141', 1, None, 0),
    'choice_ro6_relic1_4': ('rogue_6_hpmax', 2, None, 0),
    'choice_ro6_relic2_1': ('rogue_6_relic_fight_18', 1, None, 0),
    'choice_ro6_relic2_2': ('rogue_6_relic_fight_19', 1, None, 0),
    'choice_ro6_relic2_3': (None, 0, None, 0),
    'choice_ro6_normal1_1': ('rogue_6_scrap_G_12', 1, 'rogue_6_hp', 2),
    'choice_ro6_normal1_2': ('rogue_6_scrap_G_12', 1, 'rogue_6_gold', 8),
    'choice_ro6_normal1_3': (None, 0, None, 0),
    'choice_ro6_normal2_1': ('rogue_6_relic_cargo_12', 1, None, 0),
    'choice_ro6_normal2_3': (None, 0, 'rogue_6_hp', -3),
    'choice_ro6_bomb1_1': ('rogue_6_relic_final_1', 1, None, 0),
    'choice_ro6_bomb1_2': ('@random', 1, None, 0),
    'choice_ro6_bomb1_3': (None, 0, None, 0),
    # PRTS/current choice: spend all held ingots, not an invented flat price.
    'choice_ro6_chimera2_1': ('rogue_6_relic_final_4', 1, 'rogue_6_gold', -2),
    'choice_ro6_chimera2_2': (None, 0, None, 0),
    'choice_ro6_wish_1': None, 'choice_ro6_wish_2': None,
    'choice_ro6_wish_3': (None, 0, 'rogue_6_gold', 4),
    'choice_ro6_wish_4': None, 'choice_ro6_wish_5': None,
    'choice_ro6_wish_8': (None, 0, 'rogue_6_gold', 4),
    'choice_ro6_wish_9': None, 'choice_ro6_wish_10': None,
}
_ENTRIES = {f'scene_ro6_{key}_enter': key for key in _ENTRY_CHOICES}
_WISH_STAGES = {'scene_ro6_wish_enter': ((1, 2, 3), 'NORMAL'),
                'scene_ro6_wish_2': ((4, 5, 8), 'RARE'),
                'scene_ro6_wish_3': ((9, 10), 'SUPER_RARE')}
_ENTRIES.update({sid: 'wish' for sid in _WISH_STAGES})
_WISH_REWARDS = {f'choice_ro6_wish_{n}' for n in (1, 2, 4, 5, 6, 7, 9, 10, 11)}
_WISH_CLOVER = {'scene_ro6_wish_enter': 6, 'scene_ro6_wish_2': 7,
                'scene_ro6_wish_3': 11}
_WISH_REFRESH = {'choice_ro6_wish_3', 'choice_ro6_wish_8'}
_RESULTS = {f'scene_ro6_{key}_{n}' for key, numbers in _ENTRY_CHOICES.items()
            if key != 'wish' for n in numbers
            if _EFFECTS.get(f'choice_ro6_{key}_{n}') is not None}
_RESULTS.add('scene_ro6_wish_1')
_RESULTS.update(_DANCE_SCENES)
# Escape uses normal2_2, not a result scene numbered after its choice.
_RESULTS.discard('scene_ro6_normal2_3')
_RESULTS.add('scene_ro6_normal2_2')
_RESULTS.update(('scene_ro6_normal3_1', 'scene_ro6_normal3_2',
                 'scene_ro6_normal3_3'))
_RANDOM_KINDS = {'choice_ro6_res3_1': 'MOVE', 'choice_ro6_res3_2': 'PASSIVE',
                 'choice_ro6_res3_3': 'GOODS', 'choice_ro6_res5_1': 'RELIC',
                 'choice_ro6_res5_2': 'RELIC', 'choice_ro6_bomb1_2': 'MOVE'}
_HIDDEN_REWARD_PREVIEWS = {'choice_ro6_res5_1', 'choice_ro6_res5_2'}
_PENDING_EVENT_REWARDS = 'pendingEventRewards'


def _kettle_room(current):
    held = 0
    for item in (current.get('inventory', {}).get('relic') or {}).values():
        if isinstance(item, dict) and item.get('id') == 'rogue_6_relic_legacy_1':
            count = item.get('count', 1)
            if type(count) is not int or count < 0:
                raise ValueError('热水壶库存无效')
            held += count
    return max(0, 100 - held)


def _cost(current, effect):
    cost = effect[3]
    if cost == -3:
        return min(3, max(0, current['player']['property']['hp']['current'] - 1))
    if cost == -2:
        gold = current['player']['property']['gold']
        if type(gold) is not int or gold < 0:
            raise ValueError('源石锭余额无效，未按全部源石锭结算')
        return gold
    # Explicit compatible rounding for the table's "half current life" trade.
    return (current['player']['property']['hp']['current'] + 1) // 2 if cost == -1 else cost


def _random_pool(current, detail, module_config, choice_id, private=None):
    from .roguerewards import relic_pool, supported_scrap_pool, unlocked_relic_ids
    kind = _RANDOM_KINDS[choice_id]
    if kind == 'RELIC':
        return relic_pool(current, detail, unlocked_ids=unlocked_relic_ids(private))
    if module_config is None:
        return []
    from .rogue6nodes import scrap_kind
    pool = [iid for iid in supported_scrap_pool(detail, module_config)
            if scrap_kind(detail, module_config, iid) == kind]
    if choice_id == 'choice_ro6_bomb1_2':
        # The published choice says a precious processed item. Exact server
        # pool/weights are absent; draw uniformly from supported non-normal
        # processed items as an explicit offline compatibility reward.
        pool = [iid for iid in pool if detail['items'][iid]['rarity'] in ('RARE', 'SUPER_RARE')]
    return pool


def _content(current):
    queue = (current.get('player') or {}).get('pending') or []
    if queue and queue[0].get('type') == 'SCENE':
        return queue[0].get('content') or {}
    return {}


def handles(current):
    """Match exact owned scenes, including results; never claim other themes."""
    if (current.get('game') or {}).get('theme') != 'rogue_6':
        return False
    from .rogue6encounters import handles as encounter_handles
    if encounter_handles(current):
        return True
    scene_id = (_content(current).get('scene') or {}).get('id')
    return scene_id in _ENTRIES or scene_id in _RESULTS


def _source_key_instance(current):
    for instance, relic in current['inventory']['relic'].items():
        count = relic.get('count', 1)
        if (relic.get('id') == 'rogue_6_relic_cargo_13'
                and type(count) is int and count > 0):
            return instance
    return None


def _affordable(current, effect):
    if effect is None:
        return False
    _, _, cost_id, cost = effect
    if effect[0] == 'rogue_6_relic_cargo_12':
        if not any(row.get('id') == 'rogue_6_scrap_G_12'
                   for row in current['module']['scrap']['inventory'].values()):
            return False
    cost = _cost(current, effect)
    prop = current['player']['property']
    if cost_id == 'rogue_6_hp':
        return prop['hp']['current'] > cost  # Do not invent fatal trade behavior.
    if cost_id == 'rogue_6_gold':
        return prop['gold'] >= cost
    if cost_id == 'rogue_6_ap':
        return current['module']['gridZone']['stepRemain'] >= cost
    if cost_id == 'rogue_6_relic_cargo_13':
        return _source_key_instance(current) is not None
    return cost_id is None


def _preview(effect, detail):
    rewards, costs = [], []
    if effect is not None:
        item_id, count, cost_id, cost = effect
        if item_id:
            rewards.append({'id': item_id, 'type': 'ITEM'})
        if cost_id:
            costs.append({'id': cost_id, 'instId': '',
                          'type': detail['items'][cost_id]['type']})
    return {'rewards': rewards, 'costs': costs}


def _processed_instances(current, detail, module_config):
    if module_config is None:
        return {}
    from .rogue6nodes import scrap_kind
    return {inst: item for inst, item in current['module']['scrap']['inventory'].items()
            if scrap_kind(detail, module_config, item['id']) == 'MOVE'}


def _scene(current, detail, scene_id, choice_ids, *, module_config=None, rng=None,
           private=None):
    if scene_id not in (detail.get('choiceScenes') or {}):
        raise ValueError('黑流树海事件缺少真实场景定义: ' + scene_id)
    choices, additional, hidden_rewards = {}, {}, {}
    for cid in choice_ids:
        definition = (detail.get('choices') or {}).get(cid)
        if not definition:
            raise ValueError('黑流树海事件缺少真实选项定义: ' + cid)
        effect = _EFFECTS.get(cid)
        if cid == 'choice_ro6_normal2_1' and not _affordable(current, effect):
            # PRTS specifies this option only appears while holding the part.
            continue
        if effect is not None:
            reward_id, _, cost_id, _ = effect
            for item_id in (reward_id, cost_id):
                if item_id and item_id != '@random' and item_id not in (detail.get('items') or {}):
                    raise ValueError('黑流树海事件缺少真实道具定义: ' + item_id)
            next_id = definition.get('nextSceneId')
            if next_id not in _RESULTS | _ENTRIES.keys() or next_id not in detail['choiceScenes']:
                raise ValueError('黑流树海事件结果场景未支持: ' + str(next_id))
        choices[cid] = cid == 'choice_leave' or _affordable(current, effect)
        if cid == 'choice_ro6_normal2_2':
            from .rogue6ordinary import BLACK_BIRTH_STAGES
            if any(stage not in detail.get('stages', {}) for stage in BLACK_BIRTH_STAGES):
                raise ValueError('黑诞缺少真实追猎可遭遇关卡')
            choices[cid] = True
        additional[cid] = _preview(effect, detail)
        if cid == 'choice_ro6_normal5_2':
            candidates = _processed_instances(current, detail, module_config)
            choices[cid] = len(candidates) >= 2
            if choices[cid]:
                selected = (rng or random).sample(sorted(candidates), 2)
                additional[cid]['costs'] = [
                    {'id': candidates[inst]['id'], 'instId': inst, 'type': 'SCRAP'}
                    for inst in selected]
        if cid == 'choice_ro6_normal5_3':
            instance = _source_key_instance(current)
            if instance is not None:
                additional[cid]['costs'][0]['instId'] = str(instance)
        if cid in _RANDOM_KINDS:
            pool = _random_pool(current, detail, module_config, cid, private)
            amount = effect[1]
            can_fallback = cid in _HIDDEN_REWARD_PREVIEWS
            if len(pool) < amount and not can_fallback:
                choices[cid] = False
                additional[cid]['rewards'] = []
            else:
                selected = (rng or random).sample(pool, min(amount, len(pool)))
                if len(selected) < amount:
                    kettle = 'rogue_6_relic_legacy_1'
                    if kettle not in (detail.get('relics') or {}) or kettle not in (detail.get('items') or {}):
                        raise ValueError('敲动杠杆缺少热水壶兜底定义')
                    if (selected.count(kettle) + amount - len(selected)
                            > _kettle_room(current)):
                        choices[cid] = False
                        additional[cid]['rewards'] = []
                        continue
                    selected.extend([kettle] * (amount - len(selected)))
                if cid in _HIDDEN_REWARD_PREVIEWS:
                    if not isinstance(private, dict):
                        raise ValueError('敲动杠杆缺少服务端随机奖励记录，未开启事件')
                    # This choice is configured as NORMAL/unknown and the
                    # client preview model holds one item only. Keep the real
                    # fixed rewards private instead of showing only the first.
                    hidden_rewards[cid] = selected
                    additional[cid]['rewards'] = []
                else:
                    additional[cid]['rewards'] = [
                        {'id': iid, 'type': 'ITEM'} for iid in selected]
        if cid == 'choice_ro6_normal5_4':
            choices[cid] = any(s['id'] == 'rogue_6_scrap_G_12'
                for s in current['module']['scrap']['inventory'].values())
        elif cid == 'choice_ro6_rest_7':
            choices[cid] = bool(current['inventory'].get('stashedRecruit'))
    if not any(choices.values()):
        raise ValueError('黑流树海事件没有可行选项: ' + scene_id)
    if hidden_rewards:
        private[_PENDING_EVENT_REWARDS] = {
            'sceneId': scene_id,
            'choices': hidden_rewards,
        }
    return {'type': 'SCENE', 'content': {
        'scene': {'id': scene_id, 'choices': choices, 'choiceAdditional': additional},
        'popReport': False, 'done': False}}


def _wish_scene(current, detail, scene_id, rng, private=None):
    from .roguerewards import relic_pool, unlocked_relic_ids
    numbers, rarity = _WISH_STAGES[scene_id]
    ids = [f'choice_ro6_wish_{n}' for n in numbers]
    if any(isinstance(item, dict) and item.get('id') == 'rogue_6_relic_legacy_113'
           and not item.get('used') for item in (current.get('inventory', {}).get('relic') or {}).values()):
        ids.insert(2, f'choice_ro6_wish_{_WISH_CLOVER[scene_id]}')
    ids.append('choice_leave')
    pending = _scene(current, detail, scene_id, ids)
    # These three exact rarity tiers are an explicit offline interpretation of
    # "higher-grade"; the official per-barrel rarity weights remain unknown.
    available = relic_pool(current, detail, unlocked_ids=unlocked_relic_ids(private))
    tiers = ('NORMAL', 'RARE', 'SUPER_RARE')
    if rarity not in tiers:
        raise ValueError('无人商店藏品稀有度无效')
    kettle = 'rogue_6_relic_legacy_1'
    if kettle not in (detail.get('items') or {}) or kettle not in (detail.get('relics') or {}):
        raise ValueError('无人商店缺少热水壶兜底定义')
    kettle_count = 0
    for owned in (current.get('inventory', {}).get('relic') or {}).values():
        if isinstance(owned, dict) and owned.get('id') == kettle:
            amount = owned.get('count', 1)
            if type(amount) is not int or amount < 0:
                raise ValueError('无人商店热水壶库存无效')
            kettle_count += amount
    pool = list(available)
    scene = pending['content']['scene']
    for cid in ids:
        if cid in _WISH_REWARDS:
            candidates = []
            for target in reversed(tiers[:tiers.index(rarity) + 1]):
                candidates = [rid for rid in pool if detail['items'][rid]['rarity'] == target]
                if candidates:
                    break
            if not candidates and kettle_count >= 100:
                scene['choices'][cid] = False
                scene['choiceAdditional'][cid] = {'rewards': [], 'costs': []}
                continue
            rid = rng.choice(candidates) if candidates else kettle
            if candidates:
                pool.remove(rid)
            scene['choices'][cid] = True
            scene['choiceAdditional'][cid] = {
                'rewards': [{'id': rid, 'type': 'ITEM'}], 'costs': []}
        elif cid in _WISH_REFRESH:
            target = detail['choices'][cid].get('nextSceneId')
            if target not in _WISH_STAGES:
                raise ValueError('无人商店刷新场景无效，未扣除花费')
            # A lower rarity or the kettle remains a valid paid refresh.
    return pending


def incident_entries():
    return {f'scene_ro6_{key}_enter': [f'choice_ro6_{key}_{number}'
                                      for number in _ENTRY_CHOICES.get(key, (1, 2))]
            for key in (*_POOLS[32], 'normal3', 'bat6b')}


def open_event(current, detail, node_type, *, rng=None, private=None, module_config=None):
    """Return False only for foreign themes/types; missing supported data fails."""
    if ((current.get('game') or {}).get('theme') != 'rogue_6'
            or node_type not in _POOLS):
        return False
    rng = rng or random
    pool = _POOLS[node_type]
    routes = []
    if node_type == 32:
        try:
            from .rogueexp import reward_zone
            floor = int(reward_zone(current, private or {}))
        except (KeyError, TypeError, ValueError):
            raise ValueError('黑流树海事件缺少有效楼层，未开启场景')
        entries = incident_entries()
        pool = tuple(key for key in pool if floor in _EVENT_FLOORS.get(key, ()))
        portal = (private or {}).get('portal') or {}
        if portal and current['player']['cursor']['zone'] == portal.get('zoneIndex'):
            pool = tuple('bat6b' if key == 'bat6' else key for key in pool)
            pool = tuple(key for key in pool if key not in ('task1', 'task2'))
        else:
            from .rogue6tasks import nearest_target, RESIDENT, EMPLOY
            for key, kind in (('task1', RESIDENT), ('task2', EMPLOY)):
                if key in pool and nearest_target(current, private or {}, kind) is None:
                    pool = tuple(candidate for candidate in pool if candidate != key)
        if (isinstance(private, dict) and private.get('metSilentHouse') is True
                and floor in _EVENT_FLOORS['normal3']):
            pool = tuple(dict.fromkeys((*pool, 'normal3')))
        # PRTS ties 泪之聚落's ending-3 marker to a held 怦然信标.
        if floor in _EVENT_FLOORS['chimera2'] and any(
                item.get('id') == 'rogue_6_relic_final_3' and not item.get('used')
                for item in (current.get('inventory', {}).get('relic') or {}).values() if isinstance(item, dict)):
            routes.append('chimera2')
        # PRTS marks the informer / sand-table alpha scene as ending-unlocked.
        # Do not expose that prerequisite branch during a first run.
        if (floor in _EVENT_FLOORS['bomb1'] and isinstance(private, dict)
                and private.get('expeditionEndingUnlocked') is True
                and private.get('expeditionEndingUnlockSource')
                    in ('collection', 'successfulSettlement')):
            routes.append('bomb1')
        pool = tuple(key for key in pool if (sid := f'scene_ro6_{key}_enter') in detail['choiceScenes']
                     and entries[sid] and all(cid in detail['choices'] for cid in entries[sid]))
        if not pool:
            raise ValueError(f'黑流树海第{floor}层没有已接入的不期而遇事件')
    history = []
    if isinstance(private, dict) and node_type == 32:
        history = ((private.get('eventHistory') or {}).get('rogue_6') or [])
        if not isinstance(history, list):
            raise ValueError('黑流树海事件历史格式无效')
        pool = _rotation_candidates(pool, history)
    routes = [key for key in routes if key not in history and f'scene_ro6_{key}_enter' in detail['choiceScenes']
              and all(f'choice_ro6_{key}_{number}' in detail['choices'] for number in _ENTRY_CHOICES[key])]
    route = rng.choice([None] * len(pool) + routes) if routes else None
    key = route or rng.choice(pool)
    if key in ('task1', 'task2'):
        from .rogue6tasks import open_event as open_task
        open_task(current, detail, private, key)
        private.setdefault('eventHistory', {})['rogue_6'] = [*history, key]
        return True
    ids = [f'choice_ro6_{key}_{n}' for n in _ENTRY_CHOICES[key]]
    if key == 'rest':
        # PRTS: two equally sampled non-rest benefits followed by the fixed
        # sit-and-rest benefit. Stashed recruitment is a separate tech option.
        ids = [f'choice_ro6_rest_{n}' for n in rng.sample(range(2, 7), 2)]
        ids.append('choice_ro6_rest_1')
        if 'rogue_6_outbuff_59' in (private or {}).get('outerUnlocked', []):
            ids.append('choice_ro6_rest_7')
    if key == 'wish':
        pending = _wish_scene(current, detail, 'scene_ro6_wish_enter', rng, private)
    elif key in ('bat1', 'bat2', 'bat3', 'bat4', 'bat5', 'bat6', 'bat6b'):
        from .rogue6encounters import scene as encounter_scene
        pending = encounter_scene(current, detail, private, f'scene_ro6_{key}_enter', rng)
    elif key == 'normal4':
        from .rogue6ordinary import open_dance
        pending = open_dance(current, detail, module_config, private, rng)
    elif key == 'normal3':
        pending = _hopeful_soil_scene(current, detail)
    else:
        pending = _scene(current, detail, f'scene_ro6_{key}_enter', ids,
                         module_config=module_config, rng=rng, private=private)
    current['player']['pending'] = [pending]
    current['player']['state'] = 'PENDING'
    if isinstance(private, dict) and node_type == 32:
        private.setdefault('eventHistory', {})['rogue_6'] = [*history, key]
        if key == 'normal1':
            private['metSilentHouse'] = True
    return True


def _scrap_instances(current, item_id):
    inventory = ((current.get('module') or {}).get('scrap') or {}).get('inventory') or {}
    return {str(inst): row for inst, row in inventory.items()
            if isinstance(row, dict) and row.get('id') == item_id}


def _hopeful_soil_scene(current, detail):
    scene_id = 'scene_ro6_normal3_enter'
    choices = ('choice_ro6_normal3_1', 'choice_ro6_normal3_2',
               'choice_ro6_normal3_3')
    if scene_id not in (detail.get('choiceScenes') or {}) or any(
            choice not in (detail.get('choices') or {}) for choice in choices):
        raise ValueError('呼吸的红苔缺少真实场景或选项')
    cage = _scrap_instances(current, 'rogue_6_scrap_G_12')
    seeds = _scrap_instances(current, 'rogue_6_scrap_G_01')
    weather_enabled = current['game'].get('modeGrade', 0) > 1
    enabled = {choices[0]: weather_enabled and bool(cage),
               choices[1]: weather_enabled and bool(seeds), choices[2]: True}
    additional = {
        choices[0]: {'rewards': [{'id': 'rogue_6_gold', 'type': 'ITEM'}],
                     'costs': []},
        choices[1]: {'rewards': [], 'costs': []},
        choices[2]: {'rewards': [], 'costs': []},
    }
    if seeds:
        inst = sorted(seeds)[0]
        additional[choices[1]]['costs'] = [
            {'id': 'rogue_6_scrap_G_01', 'instId': inst, 'type': 'SCRAP'}]
    return {'type': 'SCENE', 'content': {
        'scene': {'id': scene_id,
                  'choices': enabled,
                  'choiceAdditional': additional},
        'popReport': False, 'done': False}}


def repair_hopeful_soil_preview(current):
    """Repair the one invalid reward enum emitted by older Red Moss scenes."""
    if (current.get('game') or {}).get('theme') != 'rogue_6':
        return False
    queue = (current.get('player') or {}).get('pending') or []
    changed = False
    for pending in queue:
        if not isinstance(pending, dict) or pending.get('type') != 'SCENE':
            continue
        scene = (pending.get('content') or {}).get('scene') or {}
        if scene.get('id') != 'scene_ro6_normal3_enter':
            continue
        preview = (scene.get('choiceAdditional') or {}).get('choice_ro6_normal3_1') or {}
        for reward in preview.get('rewards') or []:
            if isinstance(reward, dict) and reward.get('id') == 'rogue_6_gold' and reward.get('type') == 'GOLD':
                reward['type'] = 'ITEM'
                changed = True
    return changed


def _select_hopeful_soil(current, detail, private, choice_id):
    scene = _content(current).get('scene') or {}
    choices = {'choice_ro6_normal3_1', 'choice_ro6_normal3_2',
               'choice_ro6_normal3_3'}
    if (scene.get('id') != 'scene_ro6_normal3_enter'
            or choice_id not in choices or scene.get('choices', {}).get(choice_id) is not True):
        raise ValueError('呼吸的红苔选项无效或条件不足')
    if choice_id != 'choice_ro6_normal3_3' and current['game'].get('modeGrade', 0) <= 1:
        raise ValueError('当前难度未启用实托邦，请选择离开；未消耗种子或发放天气奖励')
    staged, staged_private = deepcopy(current), deepcopy(private)
    staged_scene = staged['player']['pending'][0]['content']['scene']
    from .rogueexp import reward_zone
    zone = reward_zone(staged, staged_private)
    definition = (detail.get('choices') or {}).get(choice_id) or {}
    next_id = definition.get('nextSceneId')
    if next_id not in ('scene_ro6_normal3_1', 'scene_ro6_normal3_2',
                       'scene_ro6_normal3_3'):
        raise ValueError('呼吸的红苔缺少真实结果场景，未扣除代价')
    if choice_id == 'choice_ro6_normal3_1':
        if not _scrap_instances(staged, 'rogue_6_scrap_G_12'):
            raise ValueError('驱赶猎犬需要笼控器，未获得奖励')
        staged['player']['property']['gold'] += 30
        from .rogue6utopia import queue_hopeful_soil
        queue_hopeful_soil(detail, staged_private, zone + 1)
    elif choice_id == 'choice_ro6_normal3_2':
        preview = staged_scene.get('choiceAdditional', {}).get(choice_id, {})
        costs = preview.get('costs')
        seeds = _scrap_instances(staged, 'rogue_6_scrap_G_01')
        if (not isinstance(costs, list) or len(costs) != 1
                or not isinstance(costs[0], dict)
                or costs[0].get('type') != 'SCRAP'
                or costs[0].get('id') != 'rogue_6_scrap_G_01'
                or costs[0].get('instId') not in seeds):
            raise ValueError('种子已不存在或消耗预览无效，未生成天气')
        del staged['module']['scrap']['inventory'][costs[0]['instId']]
        from .rogue6utopia import queue_hopeful_soil
        queue_hopeful_soil(detail, staged_private, zone + 1)
    result = _scene(staged, detail, next_id, ['choice_leave'])
    current.clear()
    current.update(staged)
    private.clear()
    private.update(staged_private)
    current['player']['pending'][0] = result
    return {}, False


def _grant(current, detail, module_config, item_id, count, now, *, unlocked_ids=(), rng=None):
    prop = current['player']['property']
    if item_id is None:
        return
    if item_id == 'rogue_6_hpmax':
        prop['hp']['max'] += count
        prop['hp']['current'] += count
    elif item_id == 'rogue_6_population':
        prop['population']['max'] += count
    elif item_id == 'rogue_6_squad_capacity':
        prop['capacity'] += count
    elif item_id in ('rogue_6_gold', 'rogue_6_shield'):
        prop[{'rogue_6_gold': 'gold', 'rogue_6_shield': 'shield'}[item_id]] += count
    elif item_id == 'rogue_6_ap':
        current['module']['gridZone']['stepRemain'] += count
        if current['module']['gridZone']['stepRemain'] > 0:
            current['module']['gridZone']['needConfirmStepZero'] = False
    elif item_id == 'rogue_6_max_weight':
        current['module']['scrap']['limit'] += count
    elif item_id in (detail.get('recruitTickets') or {}) or item_id in (detail.get('upgradeTickets') or {}):
        from .roguetickets import grant_ticket
        return grant_ticket(current, detail, item_id, now, source='event')
    elif item_id in (detail.get('relics') or {}):
        from .rogueengine import add_relic
        if add_relic(current, detail, item_id, now, module_config=module_config,
                     unlocked_ids=unlocked_ids, rng=rng) is None:
            raise ValueError('事件藏品已达持有上限，未结算')
    elif detail.get('items', {}).get(item_id, {}).get('type') == 'SCRAP':
        from .rogue6nodes import grant_scrap
        grant_scrap(current, detail, module_config, item_id, now=now)
    else:
        raise ValueError('事件收益尚未支持，未扣除花费: ' + item_id)


def select_choice(current, detail, module_config, choice_id, *, now, rng=None,
                  private=None):
    """Atomic exact reward, then native nextSceneId; leave ends the node."""
    if not handles(current):
        raise ValueError('当前不是已支持的黑流树海事件')
    from .rogue6encounters import handles as encounter_handles, select as encounter_select
    if encounter_handles(current):
        return encounter_select(current, detail, module_config, private, choice_id,
                                now=now, rng=rng or random)
    scene = _content(current)['scene']
    if scene.get('id') in _DANCE_SCENES:
        from .rogue6ordinary import select_dance
        return select_dance(current, detail, module_config, private, choice_id,
                            now=now, rng=rng or random)
    if not isinstance(choice_id, str) or scene.get('choices', {}).get(choice_id) is not True:
        raise ValueError('事件选项无效、条件不足或已结算，请重新同步')
    if choice_id == 'choice_ro6_rest_7':
        stashed = (current.get('inventory') or {}).get('stashedRecruit')
        if not isinstance(stashed, list) or not stashed:
            raise ValueError('留存招募券已不存在，请重新同步；事件未结算')
    if choice_id == 'choice_ro6_normal5_4' and not _scrap_instances(
            current, 'rogue_6_scrap_G_12'):
        raise ValueError('笼控器已不存在，请重新同步；事件未结算')
    if choice_id in _WISH_REFRESH:
        # Verify the configured destination before charging; lower tiers and
        # the kettle keep a depleted destination usable.
        next_id = (detail.get('choices') or {}).get(choice_id, {}).get('nextSceneId')
        if next_id not in _WISH_STAGES:
            raise ValueError('无人商店下一档不存在，未扣除花费')
    queue = current['player']['pending']
    if choice_id == 'choice_leave':
        cached = private.get(_PENDING_EVENT_REWARDS) if isinstance(private, dict) else None
        if isinstance(cached, dict) and cached.get('sceneId') == scene.get('id'):
            private.pop(_PENDING_EVENT_REWARDS, None)
        current['player']['pending'] = queue[1:]
        return {}, True
    if scene.get('id') == 'scene_ro6_normal3_enter':
        if not isinstance(private, dict):
            raise ValueError('呼吸的红苔缺少服务端探索状态')
        return _select_hopeful_soil(current, detail, private, choice_id)
    if scene.get('id') == 'scene_ro6_normal2_enter' and choice_id == 'choice_ro6_normal2_2':
        from .rogue6ordinary import prepare_event_battle
        return prepare_event_battle(current, detail, private, rng or random)
    key = _ENTRIES.get(scene['id'])
    allowed = {f'choice_ro6_{key}_{n}' for n in _ENTRY_CHOICES.get(key, ())}
    if key == 'wish':
        allowed = {f'choice_ro6_wish_{n}' for n in _WISH_STAGES[scene['id']][0]}
        clover_choice = f"choice_ro6_wish_{_WISH_CLOVER[scene['id']]}"
        if (scene.get('choices', {}).get(clover_choice) is True
                and any(isinstance(item, dict) and item.get('id') == 'rogue_6_relic_legacy_113'
                        and not item.get('used') for item in
                        (current.get('inventory', {}).get('relic') or {}).values())):
            allowed.add(clover_choice)
    effect = _EFFECTS.get(choice_id)
    if key == 'wish' and choice_id in _WISH_REWARDS and choice_id in allowed:
        from .roguerewards import relic_pool, unlocked_relic_ids
        preview = scene.get('choiceAdditional', {}).get(choice_id, {})
        rewards = preview.get('rewards')
        if (not isinstance(rewards, list) or len(rewards) != 1
                or not isinstance(rewards[0], dict) or rewards[0].get('type') != 'ITEM'
                or (rewards[0].get('id') != 'rogue_6_relic_legacy_1'
                    and rewards[0].get('id') not in relic_pool(current, detail, unlocked_ids=unlocked_relic_ids(private)))
                or preview.get('costs') != []):
            raise ValueError('无人商店未固定有效的服务端藏品奖励，未结算')
        if rewards[0]['id'] == 'rogue_6_relic_legacy_1':
            held = [item.get('count', 1) for item in
                    (current.get('inventory', {}).get('relic') or {}).values()
                    if isinstance(item, dict) and item.get('id') == 'rogue_6_relic_legacy_1']
            if any(type(count) is not int or count < 0 for count in held) or sum(held) >= 100:
                raise ValueError('热水壶已达上限，无人商店奖励未结算')
        effect = (rewards[0]['id'], 1, None, 0)
    if choice_id not in allowed or not _affordable(current, effect):
        raise ValueError('该事件选项尚未支持或条件不足，未扣除花费')
    cached_rewards = None
    if choice_id in _HIDDEN_REWARD_PREVIEWS:
        cached = private.get(_PENDING_EVENT_REWARDS) if isinstance(private, dict) else None
        if (isinstance(cached, dict) and cached.get('sceneId') == scene.get('id')
                and isinstance(cached.get('choices'), dict)):
            cached_rewards = cached['choices'].get(choice_id)
        # Keep an already-open event usable across a shim update. Older
        # pending scenes stored their fixed rewards in choiceAdditional.
        if cached_rewards is None:
            old_preview = scene.get('choiceAdditional', {}).get(choice_id, {})
            old_rewards = old_preview.get('rewards')
            if isinstance(old_rewards, list) and old_rewards:
                cached_rewards = [r.get('id') for r in old_rewards
                                  if isinstance(r, dict) and r.get('type') == 'ITEM']
        pool = _random_pool(current, detail, module_config, choice_id, private)
        required = effect[1]
        non_kettles = [iid for iid in (cached_rewards if isinstance(cached_rewards, list) else [])
                       if iid != 'rogue_6_relic_legacy_1']
        if (not isinstance(cached_rewards, list) or len(cached_rewards) != required
                or len(set(non_kettles)) != len(non_kettles)
                or any(not isinstance(item_id, str)
                       or (item_id != 'rogue_6_relic_legacy_1' and item_id not in pool)
                       for item_id in cached_rewards)):
            raise ValueError('敲动杠杆的服务端随机奖励无效，未扣除花费')
        if cached_rewards.count('rogue_6_relic_legacy_1') > _kettle_room(current):
            raise ValueError('热水壶已达持有上限，未扣除花费')
    definition = (detail.get('choices') or {}).get(choice_id)
    if not definition:
        raise ValueError('当前主题缺少事件选项定义')
    consumed_scraps = []
    if choice_id == 'choice_ro6_normal5_2':
        costs = scene.get('choiceAdditional', {}).get(choice_id, {}).get('costs', [])
        candidates = _processed_instances(current, detail, module_config)
        if (not isinstance(costs, list) or len(costs) != 2
                or any(not isinstance(c, dict) or c.get('type') != 'SCRAP'
                       or c.get('instId') not in candidates
                       or candidates[c['instId']]['id'] != c.get('id') for c in costs)
                or len({c['instId'] for c in costs}) != 2):
            raise ValueError('事件加工品消耗预览已失效，未扣除物品')
        consumed_scraps = [c['instId'] for c in costs]
    staged = deepcopy(current)
    if consumed_scraps:
        from .rogue6nodes import _reset_vehicle
        scrap = staged['module']['scrap']
        for inst in consumed_scraps:
            del scrap['inventory'][inst]
            _reset_vehicle(scrap, inst)
    prop = staged['player']['property']
    item_id, count, cost_id, cost = effect
    cost = _cost(staged, effect)
    if cost_id == 'rogue_6_hp':
        prop['hp']['current'] -= cost
    elif cost_id == 'rogue_6_gold':
        prop['gold'] -= cost
    elif cost_id == 'rogue_6_ap':
        staged['module']['gridZone']['stepRemain'] -= cost
        staged['module']['gridZone']['needConfirmStepZero'] = staged['module']['gridZone']['stepRemain'] == 0
    elif cost_id == 'rogue_6_relic_cargo_13':
        instance = _source_key_instance(staged)
        if instance is None:
            raise ValueError('源石钥已不存在，未扣除物品')
        owned = staged['inventory']['relic'][instance]
        if owned.get('count', 1) > 1:
            owned['count'] -= 1
        else:
            del staged['inventory']['relic'][instance]
    ticket = None
    if choice_id in _RANDOM_KINDS:
        if choice_id in _HIDDEN_REWARD_PREVIEWS:
            rewards = [{'id': item_id, 'type': 'ITEM'} for item_id in cached_rewards]
        else:
            rewards = scene.get('choiceAdditional', {}).get(choice_id, {}).get('rewards', [])
        pool = _random_pool(current, detail, module_config, choice_id, private)
        is_hidden = choice_id in _HIDDEN_REWARD_PREVIEWS
        regular = [r.get('id') for r in rewards
                   if not (is_hidden and r.get('id') == 'rogue_6_relic_legacy_1')]
        if (len(rewards) != count or any(
                r.get('type') != 'ITEM' or
                (r.get('id') not in pool and not (is_hidden and r.get('id') == 'rogue_6_relic_legacy_1'))
                for r in rewards) or len(set(regular)) != len(regular)):
            raise ValueError('事件随机收益预览与当前真实候选不一致，未扣除花费')
        from .roguerewards import unlocked_relic_ids
        for reward in rewards:
            _grant(staged, detail, module_config, reward['id'], 1, now,
                   unlocked_ids=unlocked_relic_ids(private), rng=rng)
    else:
        from .roguerewards import unlocked_relic_ids
        ticket = _grant(staged, detail, module_config, item_id, count, now,
                        unlocked_ids=unlocked_relic_ids(private), rng=rng)
    next_id = definition.get('nextSceneId')
    if choice_id in _WISH_REFRESH:
        if next_id not in _WISH_STAGES:
            raise ValueError('无人商店刷新场景无效，未扣除花费')
        result = _wish_scene(staged, detail, next_id, rng or random, private)
    elif next_id in _RESULTS:
        result = _scene(staged, detail, next_id, ['choice_leave'])
    else:
        raise ValueError('事件结果场景未支持，未扣除花费')
    # Keep the caller's current/player/property/queue references valid.
    for container, replacement in (
            (current['player']['property'], staged['player']['property']),
            (current['inventory'], staged['inventory']),
            (current['module'], staged['module'])):
        container.clear()
        container.update(replacement)
    if staged.get('map') != current.get('map'):
        current['map'] = staged['map']
    current['troop'] = staged['troop']
    queue[:] = [result, *queue[1:]]
    cached = private.get(_PENDING_EVENT_REWARDS) if isinstance(private, dict) else None
    if isinstance(cached, dict) and cached.get('sceneId') == scene.get('id'):
        private.pop(_PENDING_EVENT_REWARDS, None)
    if choice_id == 'choice_ro6_rest_7':
        from .roguestash import open_stash
        open_stash(current)
    return ({'_activateRecruitTicket': ticket} if ticket else {}), False


def restore_event_battle(current, private, *, node_key, stage_id, defer_reward=False):
    """Restore Black Birth's encounter node after a validated battle finish."""
    from .rogue6ordinary import restore_event_battle as restore
    return restore(current, private, node_key=node_key, stage_id=stage_id,
                   defer_reward=defer_reward)
