"""Table-backed Tree-Sea special battle encounter state machines."""
from copy import deepcopy

_SCENES = {
    'scene_ro6_bat1_enter': (1, 2), 'scene_ro6_bat1_1': (3,),
    'scene_ro6_bat1_2': (),
    'scene_ro6_bat2_enter': (1, 2), 'scene_ro6_bat2_1': (3,),
    'scene_ro6_bat2_2': (),
    'scene_ro6_bat3_enter': (1, 2, 4), 'scene_ro6_bat3_1': (3,),
    'scene_ro6_bat3_2': (5,), 'scene_ro6_bat3_3': (),
    'scene_ro6_bat4_enter': (1, 2, 4), 'scene_ro6_bat4_1': (3,),
    'scene_ro6_bat4_2': (5,), 'scene_ro6_bat4_3': (),
    'scene_ro6_bat5_enter': (1, 2), 'scene_ro6_bat5_1': (3, 4, 6),
    'scene_ro6_bat5_2': (), 'scene_ro6_bat5_3': (5,),
    'scene_ro6_bat5_4': (), 'scene_ro6_bat5_5': (7, 4, 6),
    'scene_ro6_bat5_6': (8, 4, 6), 'scene_ro6_bat5_7': (9,),
    'scene_ro6_bat5_8': (10,), 'scene_ro6_bat5_9': (),
}
_BATTLES = {'choice_ro6_bat1_3': 'ro6_t_1', 'choice_ro6_bat2_3': 'ro6_t_2',
            'choice_ro6_bat3_3': 'ro6_t_3', 'choice_ro6_bat3_5': 'ro6_e_t_3',
            'choice_ro6_bat4_3': 'ro6_t_4', 'choice_ro6_bat4_5': 'ro6_e_t_4',
            'choice_ro6_bat5_5': 'ro6_t_5', 'choice_ro6_bat5_9': 'ro6_e_t_5'}
_PAY_ONE = {'choice_ro6_bat5_3', 'choice_ro6_bat5_7', 'choice_ro6_bat5_8'}
_REWARD = 'ladyLakeReward'
_FINISH_RECEIPT = 'ladyLakeFinishReceipt'
_CAVE_REWARD = 'caveTreasureReward'
_CAVE_RECEIPT = 'caveTreasureFinishReceipt'

for _key in ('bat6', 'bat6b'):
    _prefix = f'scene_ro6_{_key}_'
    _SCENES[_prefix + 'enter'] = (1, 2)
    _SCENES.update({_prefix + str(i): choices for i, choices in {
        1: (), 2: (3,), 3: (4,), 4: (5,), 5: (6,), 6: (7, 8),
        7: (), 8: (9,), 9: (10,), 10: (11,), 11: (12,), 12: (13,),
        13: (14,), 14: (15,), 15: (16,), 16: (17,), 17: (18,),
        18: (19,), 19: (20,), 20: (21,), 21: (22,), 22: ()}.items()})


def handles(current):
    q = (current.get('player') or {}).get('pending') or []
    return bool(q and q[0].get('type') == 'SCENE' and
                ((q[0].get('content') or {}).get('scene') or {}).get('id') in _SCENES)


def scene(current, detail, private, scene_id, rng):
    if scene_id not in _SCENES or scene_id not in detail.get('choiceScenes', {}):
        raise ValueError('特殊事件缺少真实场景')
    prefix = 'choice_ro6_' + scene_id.split('_')[2] + '_'
    ids = [prefix + str(n) for n in _SCENES[scene_id]] or ['choice_leave']
    gold = current['player']['property']['gold']
    if type(gold) is not int or gold < 0:
        raise ValueError('特殊事件源石锭数据无效')
    if scene_id == 'scene_ro6_bat4_enter' and gold <= 50:
        ids.remove('choice_ro6_bat4_2')
    choices = {cid: (gold >= 1 if cid in _PAY_ONE else True) for cid in ids}
    if any(cid not in detail.get('choices', {}) for cid in ids):
        raise ValueError('特殊事件缺少真实选项')
    if scene_id == 'scene_ro6_bat5_8':
        from .roguerewards import relic_pool, unlocked_relic_ids
        available = relic_pool(current, detail, unlocked_ids=unlocked_relic_ids(private))
        pool = [rid for rid in available if detail['items'][rid].get('rarity') == 'RARE']
        if not pool:
            # User policy: fall back to lower rarity before the kettle.
            pool = [rid for rid in available if rid != 'rogue_6_relic_legacy_1'
                    and detail['items'][rid].get('rarity') == 'NORMAL']
        if not pool:
            # Keep the paid scene reachable; the kettle is the final fallback.
            pool = ['rogue_6_relic_legacy_1']
        private[_REWARD] = rng.choice(pool)
    if scene_id.split('_')[2] in ('bat6', 'bat6b') and scene_id.rsplit('_', 1)[1] in ('3', '9', '14', '19'):
        from .roguerewards import relic_pool, unlocked_relic_ids
        pool = relic_pool(current, detail, unlocked_ids=unlocked_relic_ids(private))
        private[_CAVE_REWARD] = {'sceneId': scene_id,
                                 'relicId': rng.choice(pool) if pool else 'rogue_6_relic_legacy_1'}
    return {'type': 'SCENE', 'content': {'scene': {'id': scene_id, 'choices': choices,
            'choiceAdditional': {cid: {'rewards': [], 'costs': []} for cid in ids}},
            'done': False, 'popReport': False}}


def select(current, detail, config, private, choice, *, now, rng):
    if not handles(current) or not isinstance(private, dict):
        raise ValueError('特殊事件当前场景无效')
    displayed = current['player']['pending'][0]['content']['scene']
    if displayed.get('choices', {}).get(choice) is not True:
        raise ValueError('特殊事件选项不可用')
    staged, state = deepcopy(current), deepcopy(private)
    state.pop(_FINISH_RECEIPT, None)
    state.pop(_CAVE_RECEIPT, None)
    scene_id = displayed['id']
    event = scene_id.split('_')[2]
    cave = event in ('bat6', 'bat6b')
    number = int(choice.rsplit('_', 1)[1]) if cave and choice != 'choice_leave' else None
    if choice == 'choice_leave':
        staged['player']['pending'].pop(0)
        state.pop(_REWARD, None)
        state.pop(_CAVE_REWARD, None)
        finished = True
    elif choice in _BATTLES or (cave and number in (6, 12, 17, 22)):
        from .rogue6eventcombat import prepare
        if cave:
            from .rogueexp import reward_zone
            from .rogueportalmap import draw_stages
            floor = reward_zone(staged, state) + 1
            stage = draw_stages(detail, floor, 1, rng)[0]
            prepare(staged, detail, state, stage, next_floor=floor)
        else:
            prepare(staged, detail, state, _BATTLES[choice])
        finished = False
    else:
        gold = staged['player']['property']['gold']
        if cave and number in (3, 9, 14, 19):
            staged['player']['property']['gold'] += 5
        if cave and number in (4, 10, 15, 20):
            reward = state.get(_CAVE_REWARD) or {}
            rid = reward.get('relicId')
            if reward.get('sceneId') != scene_id or rid not in detail.get('relics', {}):
                raise ValueError('洞中宝奖励与当前场景不一致')
            from .rogueengine import add_relic
            from .roguerewards import unlocked_relic_ids
            add_relic(staged, detail, rid, now, module_config=config, rng=rng,
                      unlocked_ids=unlocked_relic_ids(state))
            state.pop(_CAVE_REWARD)
        if choice in _PAY_ONE:
            if type(gold) is not int or gold < 1:
                raise ValueError('源石锭不足，未支付')
            staged['player']['property']['gold'] -= 1
        if choice == 'choice_ro6_bat4_4':
            # The upstream rounding for half an odd balance is unpublished.
            staged['player']['property']['gold'] -= gold // 2
        if choice == 'choice_ro6_bat5_10':
            rid = state.get(_REWARD)
            if not isinstance(rid, str) or rid not in detail.get('relics', {}):
                raise ValueError('湖中仙女奖励缺失，未结算')
            from .rogueengine import add_relic
            from .roguerewards import unlocked_relic_ids
            add_relic(staged, detail, rid, now, module_config=config, rng=rng,
                      unlocked_ids=unlocked_relic_ids(state))
            state.pop(_REWARD)
        if cave and number in (1, 7, 13, 18):
            start = {1: 2, 7: 8, 13: 13, 18: 18}[number]
            next_id = f'scene_ro6_{event}_{rng.choice(tuple(range(start, start + 4)))}'
        elif choice == 'choice_ro6_bat5_8':
            # Published data confirms two outcomes but not their weights.
            next_id = rng.choice(('scene_ro6_bat5_7', 'scene_ro6_bat5_8'))
        else:
            next_id = (detail.get('choices', {}).get(choice) or {}).get('nextSceneId')
        staged['player']['pending'][0] = scene(staged, detail, state, next_id, rng)
        finished = False
    from .rogue6ordinary import _commit
    _commit(current, staged)
    private.clear()
    private.update(state)
    return {}, finished


def finish_scene(current, detail, config, private, *, now, rng):
    """Do not discard a paid reward when the client closes its page."""
    if not handles(current):
        return None
    if not isinstance(private, dict):
        raise ValueError('特殊事件缺少探索状态')
    scene_id = current['player']['pending'][0]['content']['scene']['id']
    event = scene_id.split('_')[2]
    if event in ('bat6', 'bat6b'):
        receipt = private.get(_CAVE_RECEIPT)
        if receipt is not None:
            if receipt != scene_id:
                raise ValueError('洞中宝领奖回执与当前场景不一致')
            return 'stay'
        index = scene_id.rsplit('_', 1)[1]
        rewards = {'2': 3, '3': 4, '8': 9, '9': 10, '13': 14,
                   '14': 15, '18': 19, '19': 20}
        if index in rewards:
            select(current, detail, config, private, f'choice_ro6_{event}_{rewards[index]}', now=now, rng=rng)
            private[_CAVE_RECEIPT] = current['player']['pending'][0]['content']['scene']['id']
            return 'stay'
        if _CAVE_REWARD in private:
            raise ValueError('洞中宝奖励与当前场景不一致')
        if index not in ('1', '7', '22'):
            raise ValueError('洞中宝仍有待选择选项')
        return 'advance'
    receipt = private.get(_FINISH_RECEIPT)
    if receipt is not None:
        if not isinstance(receipt, dict) or receipt.get('sceneId') != scene_id:
            raise ValueError('湖中仙女领奖回执与当前场景不一致')
        return 'stay'
    if scene_id == 'scene_ro6_bat5_8':
        select(current, detail, config, private, 'choice_ro6_bat5_10', now=now, rng=rng)
        next_scene = current['player']['pending'][0]['content']['scene']['id']
        if next_scene != 'scene_ro6_bat5_9':
            raise ValueError('湖中仙女领取后场景不一致')
        private[_FINISH_RECEIPT] = {'sceneId': next_scene}
        return 'stay'
    if _REWARD in private:
        raise ValueError('湖中仙女奖励与当前场景不一致')
    choices = current['player']['pending'][0]['content']['scene'].get('choices')
    if choices != {'choice_leave': True}:
        raise ValueError('特殊事件仍有待选择选项')
    return 'advance'
