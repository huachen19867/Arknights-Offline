"""Ordinary SACRIFICE (1024) and EXPEDITION (2048) nodes for rogue_2..rogue_5.

Uses exact V080 choiceScenes/choices from roguelike_topic_table.json and keeps
the underlying SCENE at pending[1] while SACRIFICE or EXPEDITION is at
pending[0] so native RoguelikeChoiceState invokes HandleWhenChoiceSelected
instead of quitting back to the map.
"""
from __future__ import annotations

from copy import deepcopy
import random

SACRIFICE, EXPEDITION = 1024, 2048
THEMES = ('rogue_2', 'rogue_3', 'rogue_4', 'rogue_5')
_RARITIES = ('NORMAL', 'RARE', 'SUPER_RARE')
_STATE = 'classicSpecial'
_PLANS = 'classicExpeditionPlans'

_SACRIFICE_ENTER = {
    'rogue_2': ('scene_ro2_sacrifice_enter', 'choice_ro2_sacrifice_1', 'choice_ro2_sacrifice_2'),
    'rogue_3': ('scene_ro3_sacrifice1_enter', 'choice_ro3_sacrifice1_1', 'choice_ro3_sacrifice1_5'),
    'rogue_4': ('scene_ro4_sacrifice1_enter', 'choice_ro4_sacrifice1_1', 'choice_ro4_sacrifice1_3'),
    'rogue_5': ('scene_ro5_sacrifice1_enter', 'choice_ro5_sacrifice1_1', 'choice_ro5_sacrifice1_5'),
}

_EXPEDITION_ENTER = {
    'rogue_2': ('scene_ro2_expedition_enter', 'choice_ro2_expedition_1', 'choice_ro2_expedition_2', 3),
    'rogue_3': ('scene_ro3_scout_enter', 'choice_ro3_scout_1', 'choice_ro3_scout_2', 2),
    'rogue_4': ('scene_ro4_scout_enter', 'choice_ro4_scout_1', 'choice_ro4_scout_2', 2),
    'rogue_5': ('scene_ro5_scout_enter', 'choice_ro5_scout_1', 'choice_ro5_scout_2', 2),
}


def _theme(current) -> str:
    return (current.get('game') or {}).get('theme') or ''


def _pending_scene(detail, scene_id, choices, rewards=None):
    if scene_id not in detail['choiceScenes'] or any(
            cid != 'choice_leave' and cid not in detail['choices'] for cid in choices):
        raise ValueError(f'经典特殊节点缺少真实场景或选项定义: {scene_id}')
    return {
        'type': 'SCENE',
        'content': {
            'scene': {
                'id': scene_id,
                'choices': choices,
                'choiceAdditional': {
                    cid: {'rewards': (rewards or {}).get(cid, []), 'costs': []}
                    for cid in choices
                },
            },
            'done': False,
            'popReport': False,
        },
    }


def _set_scene(current, detail, private, scene_id, choices, rewards=None):
    entry = _pending_scene(detail, scene_id, choices, rewards)
    queue = current['player']['pending']
    if queue:
        queue[0] = entry
    else:
        queue.append(entry)
    current['player']['state'] = 'PENDING'
    private.setdefault(_STATE, {})['scene'] = scene_id


def _eligible_relics(current, detail):
    items = detail.get('items') or {}
    out = {}
    for inst, row in (current.get('inventory', {}).get('relic') or {}).items():
        if not isinstance(row, dict) or row.get('used'):
            continue
        iid = row.get('id')
        if iid and items.get(iid, {}).get('canSacrifice') is True:
            out[inst] = row
    return out


def _char_candidates(current):
    troop = current.get('troop') or {}
    dispatched = set(troop.get('expedition') or [])
    out = {}
    for inst, char in (troop.get('chars') or {}).items():
        if (isinstance(char, dict)
                and type(char.get('instId')) is int and char['instId'] > 0
                and inst not in dispatched
                and char.get('type') not in ('MERCENARY', 9)):
            out[inst] = char
    return out


def _offer_pool(current, detail, rarity, removed_id, private):
    from .roguerewards import relic_pool, unlocked_relic_ids
    pool = relic_pool(current, detail, unlocked_ids=unlocked_relic_ids(private))
    items = detail.get('items') or {}
    candidates = [iid for iid in pool if iid != removed_id]
    same = [iid for iid in candidates if items.get(iid, {}).get('rarity') == rarity]
    if same:
        return same
    if rarity in _RARITIES:
        idx = _RARITIES.index(rarity)
        for lower in reversed(_RARITIES[:idx]):
            hit = [iid for iid in candidates if items.get(iid, {}).get('rarity') == lower]
            if hit:
                return hit
    return candidates or list(pool)


def place_nodes(current, private, zone, nodes):
    """Place at most one ordinary SACRIFICE or EXPEDITION node on floors 2..4.

    Never overwrites entrance, exit, combat, shop, or pre-placed ending nodes.
    Uses an independent deterministic RNG so _branch_nodes streams stay stable.
    """
    theme = _theme(current)
    if theme not in THEMES or zone not in (2, 3, 4) or not nodes:
        return
    protected = set()
    for bucket, field in (('ending45', 'nodes'), ('ending23', 'events'), ('altEndingRoute', 'events')):
        for loc in ((private.get(bucket) or {}).get(field) or {}):
            if isinstance(loc, str) and loc.startswith(f'{zone}/'):
                protected.add(loc.split('/', 1)[1])
    xs = sorted({n['pos']['x'] for n in nodes.values()})
    if len(xs) < 3:
        return
    interior_xs = set(xs[1:-1])
    candidates = sorted(
        key for key, n in nodes.items()
        if key not in protected and n['pos']['x'] in interior_xs
        and n.get('type') in (16, 32, 512)
    )
    if not candidates:
        return
    local_rng = random.Random(f"classic_special:{theme}:{current['game'].get('start', 0)}:{zone}")
    local_rng.shuffle(candidates)
    for kind in (SACRIFICE, EXPEDITION):
        if not candidates:
            break
        if any(n.get('type') == kind for n in nodes.values()):
            continue
        key = candidates.pop()
        nodes[key]['type'] = kind
        nodes[key].pop('stage', None)


def open_node(current, detail, config, private, node_type):
    theme = _theme(current)
    if theme not in THEMES or node_type not in (SACRIFICE, EXPEDITION):
        return False
    if node_type == SACRIFICE:
        scene_id, sac_choice, alt_choice = _SACRIFICE_ENTER[theme]
        choices = {
            sac_choice: bool(_eligible_relics(current, detail)),
            alt_choice: True,
        }
        private[_STATE] = {'kind': 'SACRIFICE', 'scene': scene_id, 'consumedInstances': []}
        current['player']['pending'] = []
        _set_scene(current, detail, private, scene_id, choices)
        return True
    scene_id, exp_choice, alt_choice, _ = _EXPEDITION_ENTER[theme]
    choices = {
        exp_choice: bool(_char_candidates(current)),
        alt_choice: True,
    }
    private[_STATE] = {'kind': 'EXPEDITION', 'scene': scene_id}
    current['player']['pending'] = []
    _set_scene(current, detail, private, scene_id, choices)
    return True


def handles(current, private):
    if _theme(current) not in THEMES:
        return False
    queue = current.get('player', {}).get('pending') or []
    state = private.get(_STATE) or {}
    return bool(
        queue and queue[0].get('type') == 'SCENE'
        and state.get('scene')
        and ((queue[0].get('content') or {}).get('scene') or {}).get('id') == state.get('scene')
    )


def select_choice(current, detail, config, private, choice, *, now, rng):
    if not handles(current, private):
        return None
    theme = _theme(current)
    state = private[_STATE]
    scene = current['player']['pending'][0]['content']['scene']
    if not isinstance(choice, str) or scene['choices'].get(choice) is not True:
        raise ValueError('经典特殊节点选项不可用或已处理')

    if choice == 'choice_leave':
        if state.get('offer'):
            raise ValueError('请先领取失与得已支付的交换奖励')
        current['player']['pending'].pop(0)
        private.pop(_STATE, None)
        return True

    sac_enter = _SACRIFICE_ENTER[theme]
    exp_enter = _EXPEDITION_ENTER[theme]
    if choice == sac_enter[1]:
        if not _eligible_relics(current, detail):
            raise ValueError('没有可交换的藏品')
        state['selector'] = {
            'kind': 'SACRIFICE',
            'choice': choice,
            'returnScene': deepcopy(current['player']['pending'][0]),
        }
        # Keep SCENE at pending[1] so native RoguelikeChoiceState invokes
        # HandleWhenChoiceSelected instead of quitting to the map.
        current['player']['pending'].insert(0, {
            'type': 'SACRIFICE',
            'content': {
                'sacrifice': {'type': 'RELIC', 'priceId': None, 'cost': 0, '_choiceId': choice},
                'done': False,
                'popReport': False,
            },
        })
        return False

    if choice == exp_enter[1]:
        if not _char_candidates(current):
            raise ValueError('没有可派遣的干员')
        state['selector'] = {
            'kind': 'EXPEDITION',
            'choice': choice,
            'returnScene': deepcopy(current['player']['pending'][0]),
        }
        current['player']['pending'].insert(0, {
            'type': 'EXPEDITION',
            'content': {
                'expedition': {'type': 'NORMAL', 'priceId': None, 'cost': 0, '_choiceId': choice},
                'done': False,
                'popReport': False,
            },
        })
        return False

    definition = detail['choices'][choice]
    next_scene = definition.get('nextSceneId')

    if choice == sac_enter[2]:
        if theme == 'rogue_2':
            hp = current['player']['property']['hp']
            hp['current'] = min(hp['max'], hp['current'] + 4)
        _set_scene(current, detail, private, next_scene, {'choice_leave': True})
        return False

    if choice == exp_enter[2]:
        current['player']['property']['population']['max'] += exp_enter[3]
        _set_scene(current, detail, private, next_scene, {'choice_leave': True})
        return False

    offer = state.get('offer')
    if offer and choice in offer:
        action = offer[choice]
        if action['kind'] == 'RELIC':
            from .rogueengine import add_relic
            from .roguerewards import unlocked_relic_ids
            index = add_relic(
                current, detail, action['id'], now,
                module_config=config, rng=rng,
                unlocked_ids=unlocked_relic_ids(private),
                reserved_indices=state.get('consumedInstances') or (),
            )
            if index is None:
                raise ValueError('交换藏品已达持有上限，保留待领取奖励')
            if action.get('second'):
                add_relic(current, detail, action['second'], now, module_config=config, rng=rng,
                          unlocked_ids=unlocked_relic_ids(private),
                          reserved_indices=state.get('consumedInstances') or ())
            if action.get('hope'):
                current['player']['property']['population']['max'] += action['hope']
        elif action['kind'] == 'HP':
            hp = current['player']['property']['hp']
            hp['current'] = min(hp['max'], hp['current'] + action['count'])
        elif action['kind'] == 'GOLD':
            current['player']['property']['gold'] += action['count']
        state.pop('offer', None)
        _set_scene(current, detail, private, next_scene, {'choice_leave': True})
        return False

    raise ValueError('该经典特殊节点分支尚未实现')


def finish_scene(current, private):
    if not handles(current, private):
        return None
    if (private.get(_STATE) or {}).get('offer'):
        raise ValueError('请先领取失与得已支付的交换奖励')
    private.pop(_STATE, None)
    return 'advance'


def choose_sacrifice(current, detail, config, private, body, *, rng):
    theme = _theme(current)
    state = private.get(_STATE) or {}
    selector = state.get('selector') or {}
    if theme not in THEMES or selector.get('kind') != 'SACRIFICE':
        return False
    queue = current['player']['pending']
    if not queue or queue[0].get('type') != 'SACRIFICE':
        raise ValueError('当前没有失与得藏品选择')
    leave = body.get('leave', False)
    if type(leave) not in (bool, int) or leave not in (0, 1):
        raise ValueError('取消交换参数无效')
    if leave:
        saved = state.pop('selector')
        if len(queue) > 1 and queue[1].get('type') == 'SCENE':
            queue.pop(0)
        else:
            queue[0] = saved['returnScene']
        return True
    inst = body.get('choice')
    eligible = _eligible_relics(current, detail)
    item = eligible.get(inst) if isinstance(inst, str) else None
    if item is None:
        raise ValueError('选定藏品不能交换或已不存在')
    rarity = detail['items'][item['id']].get('rarity') or 'NORMAL'
    pool = _offer_pool(current, detail, rarity, item['id'], private)
    if not pool:
        raise ValueError('没有可换取的藏品候选')

    offer = {}
    rewards_meta = {}
    if theme == 'rogue_2':
        cfg = {
            'NORMAL': ('scene_ro2_sacrifice_1', ('choice_ro2_sacrifice_3', 'choice_ro2_sacrifice_4')),
            'RARE': ('scene_ro2_sacrifice_2', ('choice_ro2_sacrifice_5', 'choice_ro2_sacrifice_6')),
            'SUPER_RARE': ('scene_ro2_sacrifice_3', ('choice_ro2_sacrifice_7',)),
        }.get(rarity, ('scene_ro2_sacrifice_1', ('choice_ro2_sacrifice_3', 'choice_ro2_sacrifice_4')))
        sid, cids = cfg
        picked = rng.sample(sorted(pool), min(len(pool), len(cids)))
        for cid, iid in zip(cids, picked):
            offer[cid] = {'kind': 'RELIC', 'id': iid}
            rewards_meta[cid] = [{'type': 'ITEM', 'id': iid, 'count': 1}]
    elif theme == 'rogue_3':
        cfg = {
            'NORMAL': ('scene_ro3_sacrifice1_1', 'choice_ro3_sacrifice1_2', 'choice_ro3_sacrifice1_3', 4, 'choice_ro3_sacrifice1_4', 6),
            'RARE': ('scene_ro3_sacrifice1_2', 'choice_ro3_sacrifice1_6', 'choice_ro3_sacrifice1_7', 6, 'choice_ro3_sacrifice1_8', 8),
            'SUPER_RARE': ('scene_ro3_sacrifice1_3', 'choice_ro3_sacrifice1_9', 'choice_ro3_sacrifice1_10', 8, 'choice_ro3_sacrifice1_11', 12),
        }.get(rarity, ('scene_ro3_sacrifice1_1', 'choice_ro3_sacrifice1_2', 'choice_ro3_sacrifice1_3', 4, 'choice_ro3_sacrifice1_4', 6))
        sid, relic_cid, hp_cid, hp_val, gold_cid, gold_val = cfg
        iid = rng.choice(sorted(pool))
        offer[relic_cid] = {'kind': 'RELIC', 'id': iid}
        rewards_meta[relic_cid] = [{'type': 'ITEM', 'id': iid, 'count': 1}]
        offer[hp_cid] = {'kind': 'HP', 'count': hp_val}
        offer[gold_cid] = {'kind': 'GOLD', 'count': gold_val}
    elif theme == 'rogue_4':
        sid = 'scene_ro4_sacrifice1_1'
        cids = ('choice_ro4_sacrifice1_4', 'choice_ro4_sacrifice1_5', 'choice_ro4_sacrifice1_6')
        count = min(len(pool), (_RARITIES.index(rarity) + 1) if rarity in _RARITIES else 1)
        if item['id'] in ('rogue_4_relic_explore_4', 'rogue_4_relic_explore_9'):
            pair = item['id'] == 'rogue_4_relic_explore_4'
            cid = 'choice_ro4_sacrifice1_10' if pair else 'choice_ro4_sacrifice1_13'
            if pair and len(pool) < 2:
                raise ValueError('沉眠同胞需两件不同的交换奖励')
            picked = rng.sample(sorted(pool), 2 if pair else 1)
            offer[cid] = {'kind': 'RELIC', 'id': picked[0]}
            if pair:
                offer[cid]['second'] = picked[1]
            else:
                offer[cid]['hope'] = 8
        else:
            picked = rng.sample(sorted(pool), count)
            for cid, iid in zip(cids, picked):
                offer[cid] = {'kind': 'RELIC', 'id': iid}
                rewards_meta[cid] = [{'type': 'ITEM', 'id': iid, 'count': 1}]
    else:  # rogue_5
        cfg = {
            'NORMAL': ('scene_ro5_sacrifice1_2', 'choice_ro5_sacrifice1_2'),
            'RARE': ('scene_ro5_sacrifice1_3', 'choice_ro5_sacrifice1_3'),
            'SUPER_RARE': ('scene_ro5_sacrifice1_4', 'choice_ro5_sacrifice1_4'),
        }.get(rarity, ('scene_ro5_sacrifice1_2', 'choice_ro5_sacrifice1_2'))
        sid, cid = cfg
        iid = rng.choice(sorted(pool))
        offer[cid] = {'kind': 'RELIC', 'id': iid}
        rewards_meta[cid] = [{'type': 'ITEM', 'id': iid, 'count': 1}]

    # Validate scene/choices before removing the sacrificed relic.
    result = _pending_scene(detail, sid, dict.fromkeys(offer, True), rewards_meta)
    relics = current['inventory']['relic']
    if int(item.get('count', 1)) > 1:
        item['count'] -= 1
    else:
        del relics[inst]
    state.setdefault('consumedInstances', []).append(inst)
    from .roguereliceffects import gift, sync
    gift(current, detail, 'gift_on_sacrifice', config)
    sync(current, detail, config)
    state['offer'] = offer
    state['scene'] = sid
    state.pop('selector', None)
    if len(queue) > 1 and queue[1].get('type') == 'SCENE':
        queue.pop(0)
    queue[0] = result
    return True


def start_expedition_selector(current, detail, private, choice, *, ending_relic=None):
    """Push native [EXPEDITION, SCENE] selector stack from ending/classic scout scenes."""
    theme = _theme(current)
    if theme not in THEMES:
        raise ValueError('当前主题不支持经典先行一步派遣')
    if not _char_candidates(current):
        raise ValueError('当前没有可派遣的干员')
    queue = current['player']['pending']
    if not queue or queue[0].get('type') != 'SCENE':
        raise ValueError('先行一步缺少底层场景')
    state = private.setdefault(_STATE, {'kind': 'EXPEDITION', 'scene': queue[0]['content']['scene']['id']})
    state['selector'] = {
        'kind': 'EXPEDITION',
        'choice': choice,
        'endingRelic': ending_relic,
        'returnScene': deepcopy(queue[0]),
    }
    queue.insert(0, {
        'type': 'EXPEDITION',
        'content': {
            'expedition': {
                'type': 'ENDING_RELIC' if ending_relic else 'NORMAL',
                'priceId': None,
                'cost': 0,
            },
            'done': False,
            'popReport': False,
        },
    })
    current['player']['state'] = 'PENDING'


def choose_expedition(user, current, detail, config, private, body, *, characters=None):
    theme = _theme(current)
    state = private.get(_STATE) or {}
    selector = state.get('selector') or {}
    if theme not in THEMES or selector.get('kind') != 'EXPEDITION':
        return False
    queue = current['player']['pending']
    if not queue or queue[0].get('type') != 'EXPEDITION':
        raise ValueError('当前没有先行一步干员选择')
    leave = body.get('leave', False)
    if type(leave) not in (bool, int) or leave not in (0, 1):
        raise ValueError('取消派遣参数无效')
    inst = body.get('choice')
    if leave or inst in (None, ''):
        saved = state.pop('selector')
        if len(queue) > 1 and queue[1].get('type') == 'SCENE':
            queue.pop(0)
        else:
            queue[0] = saved['returnScene']
        return True
    char = _char_candidates(current).get(inst) if isinstance(inst, str) else None
    if char is None:
        raise ValueError('派遣干员不可用或已经离队')
    choice = selector['choice']
    ending_relic = selector.get('endingRelic')
    _dispatch(user, current, detail, private, inst, char, characters, ending_relic)
    state.pop('selector', None)
    if len(queue) > 1 and queue[1].get('type') == 'SCENE':
        queue.pop(0)
    (private.get('ending23') or {}).pop('scene', None)
    (private.get('ending45') or {}).pop('scene', None)
    next_scene = detail['choices'][choice]['nextSceneId']
    _set_scene(current, detail, private, next_scene, {'choice_leave': True})
    return True


def gate_expedition(user, current, detail, private, active, stats):
    """Only a unique, positive last-deploy event can send an operator away."""
    from .battlelogs import extra_info
    from .roguereliceffects import effects
    rule = next(effects(current, detail, 'battle_expedition'), None)
    if not rule or rule.get('event_id') != 'rogue_last_deploy':
        return
    suffix = ',' + rule['event_id']
    ids = {key[len('SIMPLE,'):-len(suffix)] for key, count in extra_info(stats).items()
           if count > 0 and key.startswith('SIMPLE,') and key.endswith(suffix)}
    if len(ids) != 1:
        return
    matches = [(inst, char) for inst, char in _char_candidates(current).items()
               if char['charId'] in ids and inst in active.get('gateSquad', current['troop']['chars'])]
    if len(matches) == 1:
        _dispatch(user, current, detail, private, *matches[0])


def _dispatch(user, current, detail, private, inst, char, characters=None, ending_relic=None):
    plan = {'departedZone': current['player']['cursor']['zone']}
    if ending_relic:
        plan['endingRelic'] = ending_relic
    if not char.get('upgradeLimited') and not char.get('upgradePhase'):
        source = next((
            c for c in (user.get('troop', {}).get('chars') or {}).values()
            if c.get('charId') == char['charId'] and c.get('evolvePhase', 0) >= 2
        ), None)
        if char.get('type') == 'FREE':
            from .mailcore import load_characters, load_roguelike_topic
            from .rogueengine import _temporary_source
            chars_tbl = characters or load_characters()
            if char['charId'] in chars_tbl:
                source = _temporary_source(char['charId'], chars_tbl, load_roguelike_topic())
        if source:
            upgraded = deepcopy(source)
            for field in ('instId', 'type', 'charBuff', 'currentEquip', 'defaultSkillIndex'):
                if field in char:
                    upgraded[field] = deepcopy(char[field])
            upgraded.update(upgradePhase=1, upgradeLimited=False)
            limit = detail['detailConst']['charUpgradeTable']['1']
            upgraded['mainSkillLvl'] = min(upgraded.get('mainSkillLvl', 1), limit['skillLevel'])
            for skill in upgraded.get('skills', []):
                skill['specializeLevel'] = min(skill.get('specializeLevel', 0), limit['skillSpecializeLevel'])
            plan['upgraded'] = upgraded
    troop = current['troop']
    troop.setdefault('expedition', []).append(inst)
    troop.setdefault('expeditionDetails', {})[inst] = 'ENDING_RELIC' if ending_relic else 'EXPED'
    private.setdefault(_PLANS, {})[inst] = plan


def return_expeditions(current, detail, config, private, *, now=0, rng=None):
    """Return classic expedition operators on normal floor transition."""
    theme = _theme(current)
    if theme not in THEMES:
        return
    plans = private.get(_PLANS) or {}
    if not plans:
        return
    troop = current['troop']
    char_list, rewards = [], []
    for inst, plan in list(plans.items()):
        char = troop['chars'].get(inst)
        if char is None:
            del plans[inst]
            continue
        upgraded = plan.get('upgraded')
        if upgraded:
            upgraded = deepcopy(upgraded)
            if 'charBuff' in char:
                upgraded['charBuff'] = deepcopy(char['charBuff'])
            troop['chars'][inst] = upgraded
        cured = False
        if theme == 'rogue_2' and detail['gameConst'].get('expeditionReturnDescCure'):
            from .rogueending23 import cure_mutation
            cured = cure_mutation(troop['chars'][inst], detail)
        char_list.append({'instId': inst, 'isUpgrade': bool(upgraded), 'isCure': cured, 'isCandle': False})
        current['player']['property']['population']['max'] += 2
        rewards.append({'id': f'{theme}_population', 'count': 2, 'instId': ''})
        if theme == 'rogue_4':
            from .roguereliceffects import effects
            for bonus in effects(current, detail, 'expedition_extra_random_reward'):
                if bonus['id'] == 'rogue_4_gold' and bonus['min'] == bonus['max']:
                    amount = int(bonus['min'])
                    current['player']['property']['gold'] += amount
                    rewards.append({'id': bonus['id'], 'count': amount, 'instId': ''})
        ending_relic = plan.get('endingRelic')
        if ending_relic and ending_relic in (detail.get('relics') or {}):
            owned_ids = {r.get('id') for r in (current.get('inventory', {}).get('relic') or {}).values()
                         if isinstance(r, dict) and not r.get('used')}
            if ending_relic not in owned_ids:
                from .rogueengine import add_relic
                idx = add_relic(current, detail, ending_relic, now, module_config=config, rng=rng)
                if idx is not None:
                    rewards.append({'id': ending_relic, 'count': 1, 'instId': idx})
                    if theme == 'rogue_3' and ending_relic == 'rogue_3_relic_boss_2b':
                        private.setdefault('ending23', {})['roadDueZone'] = current['player']['cursor']['zone'] + 1
        if inst in (troop.get('expedition') or []):
            troop['expedition'].remove(inst)
        troop.setdefault('expeditionDetails', {}).pop(inst, None)
        del plans[inst]
    if char_list:
        previous = troop.get('expeditionReturn') if troop.get('hasExpeditionReturn') else None
        troop['expeditionReturn'] = {
            'charList': (previous or {}).get('charList', []) + char_list,
            'rewards': (previous or {}).get('rewards', []) + rewards,
        }
        troop['hasExpeditionReturn'] = True
