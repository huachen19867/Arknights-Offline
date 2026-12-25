"""Tree-sea sacrifice and expedition nodes using the native selector protocol.

The table publishes item eligibility, rarity and scene identities, not the
server's conversion pools. Same-rarity offers and ordinary expedition's two
hope are explicit offline compatibility policies. No account persistence here.
"""
from copy import deepcopy

SACRIFICE, EXPEDITION = 1024, 2048
_RARITIES = ('NORMAL', 'RARE', 'SUPER_RARE')
_FINISH_RECEIPT = 'specialFinishReceipt'


def place(current, private, nodes, entrance, zone, weights, rng):
    """Restrict the generator's new nodes to the documented floors and tech."""
    allowed = {SACRIFICE: zone in (2, 3, 4, 5),
               EXPEDITION: zone in (2, 3, 4)
               and 'rogue_6_outbuff_9' in private.get('outerUnlocked', [])}
    for node in nodes.values():
        if node['type'] in allowed and not allowed[node['type']]:
            node['type'] = 32
    candidates = [node for node in nodes.values() if node['type'] in (16, 32, 512)
                  and node['pos'] != entrance]
    rng.shuffle(candidates)
    for kind in (SACRIFICE, EXPEDITION):
        if kind in weights and allowed[kind] and candidates:
            if not any(n['type'] == kind for n in nodes.values()):
                node = candidates.pop()
                node['type'] = kind
                node.pop('stage', None)


def _pending(detail, scene_id, choices, rewards=None):
    if scene_id not in detail['choiceScenes'] or any(
            cid != 'choice_leave' and cid not in detail['choices'] for cid in choices):
        raise ValueError('特殊节点缺少真实场景或选项定义')
    return {'type': 'SCENE', 'content': {'scene': {
        'id': scene_id, 'choices': choices,
        'choiceAdditional': {cid: {'rewards': (rewards or {}).get(cid, []), 'costs': []}
                             for cid in choices}}, 'done': False, 'popReport': False}}


def _set_scene(current, detail, scene_id, choices, rewards=None):
    current['player']['pending'][0] = _pending(detail, scene_id, choices, rewards)
    current['player']['state'] = 'PENDING'


def handles(current):
    queue = current['player']['pending']
    return (current['game']['theme'] == 'rogue_6' and bool(queue)
            and queue[0]['type'] == 'SCENE'
            and queue[0]['content']['scene']['id'].startswith(
                ('scene_ro6_sacrifice1_', 'scene_ro6_sacrifice2_', 'scene_ro6_scout_')))


def _civilization_available(current, private=None):
    owned = {r['id'] for r in current['inventory']['relic'].values()
             if isinstance(r, dict) and not r.get('used') and 'id' in r}
    from .rogueexp import reward_zone
    return (reward_zone(current, private or {}) in (3, 4, 5)
            and 'rogue_6_relic_final_3' in owned
            and 'rogue_6_relic_final_6' not in owned)


def _nature_instances(current, detail, config):
    from .rogue6nodes import scrap_kind
    return [inst for inst, item in current['module']['scrap']['inventory'].items()
            if scrap_kind(detail, config, item['id']) == 'GOODS']


def _owned(current, kind):
    return (current['inventory']['relic'] if kind == 'RELIC'
            else current['module']['scrap']['inventory'])


def _offer_pool(current, detail, config, kind, rarity, removed, private=None):
    from .roguerewards import relic_pool, supported_scrap_pool, unlocked_relic_ids
    pool = (relic_pool(current, detail, unlocked_ids=unlocked_relic_ids(private))
            if kind == 'RELIC' else supported_scrap_pool(detail, config))
    def matching(candidates, target_rarity):
        return [iid for iid in candidates if (kind == 'SCRAP' or iid != removed)
                and detail['items'].get(iid, {}).get('rarity') == target_rarity
                and (kind == 'RELIC' or (iid not in ('rogue_6_scrap_G_01',
                    'rogue_6_scrap_G_08', 'rogue_6_scrap_G_12')
                    and detail['items'][iid].get('canSacrifice') is True))]
    if kind != 'RELIC':
        if removed == 'rogue_6_scrap_G_13':
            # PRTS: thin burial grass exchanges for higher-rarity nature goods.
            # Relative weights between the two higher tiers are unpublished.
            from .rogue6nodes import scrap_kind
            goods = [iid for iid in pool if scrap_kind(detail, config, iid) == 'GOODS']
            return matching(goods, 'RARE') + matching(goods, 'SUPER_RARE')
        return matching(pool, rarity)
    if rarity not in _RARITIES:
        return []
    # Boss's policy: prefer this rarity, then progressively lower rarities.
    for target in reversed(_RARITIES[:_RARITIES.index(rarity) + 1]):
        available = matching(pool, target)
        if available:
            return available
    kettle = 'rogue_6_relic_legacy_1'
    if kettle not in detail.get('relics', {}) or kettle not in detail.get('items', {}):
        raise ValueError('热水壶定义缺失，未交出藏品')
    held = []
    for item in (current.get('inventory', {}).get('relic') or {}).values():
        if isinstance(item, dict) and item.get('id') == kettle:
            count = item.get('count', 1)
            if type(count) is not int or count < 0:
                raise ValueError('失与得热水壶库存无效')
            held.append(count)
    # The offered kettle is consumed before the replacement is granted.
    after_exchange = sum(held) - (1 if removed == kettle else 0)
    return [kettle] if after_exchange < 100 else []


def _eligible(current, detail, config, kind, private=None):
    result = {}
    for inst, item in _owned(current, kind).items():
        # The native relic selector includes held canSacrifice relics even
        # after their one-shot effect has expired. They still occupy an owned
        # instance and must remain exchangeable (e.g. used 追忆).
        if not isinstance(item, dict) or (kind != 'RELIC' and item.get('used')):
            continue
        count = item.get('count', 1)
        if type(count) is not int or count <= 0:
            continue
        definition = detail['items'].get(item.get('id'), {})
        if (definition.get('canSacrifice') is True
                and definition.get('rarity') in _RARITIES
                and _offer_pool(current, detail, config, kind,
                                definition['rarity'], item['id'], private)):
            result[inst] = item
    return result


def _char_candidates(current):
    troop = current['troop']
    return {inst: char for inst, char in troop['chars'].items()
            if isinstance(char, dict) and type(char.get('instId')) is int
            and char['instId'] > 0 and inst not in troop.get('expedition', [])
            and char.get('type') not in ('MERCENARY', 9)}


def selector_diagnostic(current, private, body):
    """Read-only selector facts; never emit IDs, arbitrary values or bodies.

    Call before dispatch and after a successful save with the same request.
    Empty choice and explicit leave can both restore the scene, so the saved
    state alone cannot tell which request the client actually sent.
    """
    def value_type(value):
        return {bool: 'bool', int: 'int', float: 'float', str: 'str',
                list: 'list', dict: 'dict', type(None): 'null'}.get(type(value), 'other')

    current = current if isinstance(current, dict) else {}
    private = private if isinstance(private, dict) else {}
    body = body if isinstance(body, dict) else {}
    troop = current.get('troop') or {}
    queue = (current.get('player') or {}).get('pending') or []
    pending = queue[0] if queue and isinstance(queue[0], dict) else {}
    pending_type = pending.get('type')
    content = pending.get('content') or {}
    selector = content.get('expedition') or {}
    kind = selector.get('type')
    choice = body.get('choice')
    leave = body.get('leave')
    valid_leave = type(leave) in (bool, int) and leave in (0, 1)
    candidates = _char_candidates(current) if isinstance(troop.get('chars'), dict) else {}
    choice_string = isinstance(choice, str)
    return {
        'leavePresent': 'leave' in body,
        'leaveType': value_type(leave) if 'leave' in body else 'missing',
        'leaveFlag': bool(leave) if valid_leave else None,
        'choicePresent': 'choice' in body,
        'choiceType': value_type(choice) if 'choice' in body else 'missing',
        'choiceEmpty': choice == '' if choice_string else None,
        'choiceIsCandidate': choice in candidates if choice_string else False,
        'choiceIsDispatched': choice in (troop.get('expedition') or []) if choice_string else False,
        'pendingType': pending_type if pending_type in ('EXPEDITION', 'SACRIFICE', 'SCENE')
                       else ('other' if pending else 'none'),
        'expeditionType': kind if kind in ('NORMAL', 'CANDLE', 'GUIDED', 'ENDING_RELIC', 0, 1, 2, 3)
                          else None,
        'hasSelector': bool(private.get('specialSelector')),
        'candidateCount': len(candidates),
        'dispatchedCount': len(troop.get('expedition') or []),
        'planCount': len(private.get('expeditionPlans') or {}),
    }


def _exchange_scene(current, detail, config, private, *, again=False, kind=None):
    choices = {}
    unlocked = private.get('outerUnlocked', [])
    if not again or kind == 'RELIC':
        choices['choice_ro6_sacrifice1_' + ('6' if again else '1')] = bool(
            _eligible(current, detail, config, 'RELIC', private))
    if 'rogue_6_outbuff_8' in unlocked and (not again or kind == 'SCRAP'):
        choices['choice_ro6_sacrifice1_' + ('14' if again else '11')] = bool(
            _eligible(current, detail, config, 'SCRAP', private))
    choices['choice_ro6_sacrifice1_' + ('17' if kind == 'SCRAP' else '10')
            if again else 'choice_ro6_sacrifice1_5'] = True
    sid = ('scene_ro6_sacrifice1_13' if kind == 'SCRAP' else 'scene_ro6_sacrifice1_1') if again else 'scene_ro6_sacrifice1_enter'
    if private.get('sacrificeNode', {}).get('civilization'):
        sid = sid.replace('sacrifice1_', 'sacrifice2_')
        choices = {cid.replace('sacrifice1_', 'sacrifice2_'): value
                   for cid, value in choices.items()}
        if not again and _civilization_available(current, private):
            choices['choice_ro6_sacrifice2_20'] = len(_nature_instances(current, detail, config)) >= 2
    _set_scene(current, detail, sid, choices)


def open_node(current, detail, config, private, node_type):
    current['player']['pending'] = [{}]
    if node_type == SACRIFICE:
        private['sacrificeNode'] = {'exchanges': 0,
                                  'civilization': _civilization_available(current, private)}
        _exchange_scene(current, detail, config, private)
    else:
        choices = {'choice_ro6_scout_1': bool(_char_candidates(current)),
                   'choice_ro6_scout_2': True}
        from .rogue6ending2 import _valid_unlock
        # Ending unlock provenance is deliberately explicit, never inferred
        # from the mere presence of the ending relic's definition in Excel.
        if _valid_unlock(private) and not any(
                isinstance(r, dict) and not r.get('used')
                and r.get('id') == 'rogue_6_relic_final_3'
                for r in current['inventory']['relic'].values()):
            choices['choice_ro6_scout_3'] = bool(_char_candidates(current))
        _set_scene(current, detail, 'scene_ro6_scout_enter', choices)


def select(current, detail, config, private, choice, *, now, rng):
    scene = current['player']['pending'][0]['content']['scene']
    if not isinstance(choice, str) or scene['choices'].get(choice) is not True:
        raise ValueError('特殊节点选项不可用或已处理')
    # A finishEvent retry after a unique fixed reward was auto-claimed must
    # remain on that response page instead of closing it as a second action.
    private.pop(_FINISH_RECEIPT, None)
    if choice in ('choice_leave', 'choice_ro6_scout_4'):
        # Offers are paid already and cannot be abandoned through finishEvent.
        if private.get('sacrificeOffer'):
            raise ValueError('请先接过已交换的物品')
        current['player']['pending'].pop(0)
        private.pop('sacrificeNode', None)
        return True
    definition = detail['choices'][choice]
    if choice == 'choice_ro6_sacrifice2_20':
        candidates = _nature_instances(current, detail, config)
        if not _civilization_available(current, private) or len(candidates) < 2:
            raise ValueError('复原文明需要怦然信标和两件自然物')
        next_pending = _pending(detail, definition['nextSceneId'],
                                {'choice_ro6_sacrifice2_21': True})
        consumed = rng.sample(sorted(candidates), 2)
        for inst in consumed:
            del current['module']['scrap']['inventory'][inst]
        private['sacrificeNode']['civilizationPaid'] = consumed
        current['player']['pending'][0] = next_pending
    elif choice == 'choice_ro6_sacrifice2_21':
        state = private.get('sacrificeNode', {})
        if not state.get('civilizationPaid') or state.get('civilizationClaimed'):
            raise ValueError('复原文明尚未支付或已经领取')
        next_pending = _pending(detail, definition['nextSceneId'], {'choice_leave': True})
        from .rogueengine import add_relic
        add_relic(current, detail, 'rogue_6_relic_final_6', now,
                  module_config=config, rng=rng)
        state['civilizationClaimed'] = True
        current['player']['pending'][0] = next_pending
    elif choice.startswith(('choice_ro6_sacrifice1_', 'choice_ro6_sacrifice2_')):
        state = private.get('sacrificeNode')
        if state is None:
            raise ValueError('失与得缺少交换上下文')
        number = int(choice.rsplit('_', 1)[1])
        if number in (1, 6, 11, 14):
            kind = 'SCRAP' if number in (11, 14) else 'RELIC'
            maximum = 2 if 'rogue_6_outbuff_32' in private.get('outerUnlocked', []) else 1
            if state['exchanges'] >= maximum or (state.get('kind') and state['kind'] != kind):
                raise ValueError('已达到交换上限或与首次交换类型不同')
            if kind == 'SCRAP' and 'rogue_6_outbuff_8' not in private.get('outerUnlocked', []):
                raise ValueError('尚未解锁零件交换')
            if not _eligible(current, detail, config, kind, private):
                raise ValueError('没有可交换的物品')
            private['specialSelector'] = {'returnScene': deepcopy(current['player']['pending'][0])}
            # Keep the underlying SCENE in pending[1] while SACRIFICE is at pending[0]:
            # native RoguelikeChoiceState._UpdateDataAndRender calls _QuitChoiceScene()
            # and skips PendingEventHandler.HandleWhenChoiceSelected whenever no SCENE
            # remains in player.pending.
            current['player']['pending'].insert(0, {'type': 'SACRIFICE', 'content': {
                'sacrifice': {'type': kind, 'priceId': None, 'cost': 0, '_choiceId': choice},
                'done': False, 'popReport': False}})
        elif private.get('sacrificeOffer'):
            offer = private['sacrificeOffer']
            item_id = offer['choices'].get(choice)
            if item_id is None:
                raise ValueError('交换奖励不属于本次已固定候选')
            if offer['kind'] == 'RELIC':
                from .rogueengine import add_relic
                from .roguerewards import unlocked_relic_ids
                index = add_relic(current, detail, item_id, now, module_config=config, rng=rng,
                                  unlocked_ids=unlocked_relic_ids(private),
                                  reserved_indices=state.get('consumedInstances', ()))
                if index is None:
                    raise ValueError('交换奖励已达持有上限，保留待领取奖励')
            else:
                from .rogue6nodes import grant_scrap
                grant_scrap(current, detail, config, item_id, now=now)
            del private['sacrificeOffer']
            maximum = 2 if 'rogue_6_outbuff_32' in private.get('outerUnlocked', []) else 1
            if state['exchanges'] < maximum:
                _exchange_scene(current, detail, config, private, again=True, kind=offer['kind'])
            else:
                _set_scene(current, detail, definition['nextSceneId'], {'choice_leave': True})
        elif number in (5, 10, 17):
            _set_scene(current, detail, definition['nextSceneId'], {'choice_leave': True})
        else:
            raise ValueError('失与得分支缺少待领取奖励，未空成功')
    elif choice in ('choice_ro6_scout_1', 'choice_ro6_scout_3'):
        if choice == 'choice_ro6_scout_3':
            from .rogue6ending2 import _valid_unlock
            if not _valid_unlock(private):
                raise ValueError('先行一步结局派遣尚未解锁')
        if not _char_candidates(current):
            raise ValueError('没有可派遣的干员')
        private['specialSelector'] = {'returnScene': deepcopy(current['player']['pending'][0])}
        # Keep SCENE at pending[1] so native RoguelikeChoiceState does not quit to
        # the map before PendingEventHandler.HandleWhenChoiceSelected opens EXPEDITION.
        current['player']['pending'].insert(0, {'type': 'EXPEDITION', 'content': {
            'expedition': {'type': 'ENDING_RELIC' if choice.endswith('_3') else 'NORMAL',
                           'priceId': None, 'cost': 0, '_choiceId': choice},
            'done': False, 'popReport': False}})
    elif choice == 'choice_ro6_scout_2':
        current['player']['property']['population']['max'] += 2
        _set_scene(current, detail, definition['nextSceneId'], {'choice_leave': True})
    else:
        raise ValueError('先行一步分支尚未实现，未空成功')
    return False


def finish_scene(current, detail, config, private, *, now, rng):
    """Finish a special scene without losing an already-paid single reward.

    Return ``None`` for scenes owned by another module, ``'advance'`` when an
    ordinary decision page is explicitly abandoned, and ``'stay'`` after a
    unique fixed reward is claimed and its real follow-up scene is staged.
    Multiple sacrifice offers remain a user choice and cannot be auto-selected.
    """
    if not handles(current):
        return None
    if not isinstance(private, dict):
        raise ValueError('特殊节点缺少服务端探索状态')
    queue = current['player']['pending']
    if not queue or queue[0].get('type') != 'SCENE':
        raise ValueError('特殊节点事件待办格式无效')
    scene = (queue[0].get('content') or {}).get('scene') or {}
    scene_id = scene.get('id')
    receipt = private.get(_FINISH_RECEIPT)
    if receipt is not None:
        if (not isinstance(receipt, dict)
                or receipt.get('sceneId') != scene_id):
            raise ValueError('特殊节点关闭回执与当前场景不一致')
        # The prior finishEvent already claimed the fixed reward and saved this
        # page. A retried request is not permission to close the new page too.
        return 'stay'

    offer = private.get('sacrificeOffer')
    if offer is not None:
        choices = offer.get('choices') if isinstance(offer, dict) else None
        if not isinstance(choices, dict):
            raise ValueError('失与得已支付奖励上下文无效')
        available = [choice for choice in choices
                     if scene.get('choices', {}).get(choice) is True]
        if len(choices) != 1 or len(available) != 1:
            raise ValueError('请先选择失与得已支付的交换奖励')
        source_scene = scene_id
        select(current, detail, config, private, available[0], now=now, rng=rng)
        next_scene = current['player']['pending'][0]['content']['scene'].get('id')
        if not isinstance(next_scene, str) or next_scene == source_scene:
            raise ValueError('失与得奖励领取后没有进入真实后续场景')
        private[_FINISH_RECEIPT] = {
            'fromSceneId': source_scene, 'sceneId': next_scene}
        return 'stay'

    state = private.get('sacrificeNode')
    paid = state.get('civilizationPaid') if isinstance(state, dict) else None
    claimed = state.get('civilizationClaimed', False) if isinstance(state, dict) else False
    civilization_choice = 'choice_ro6_sacrifice2_21'
    payment_choice = 'choice_ro6_sacrifice2_20'
    payment_definition = (detail.get('choices') or {}).get(payment_choice) or {}
    claim_definition = (detail.get('choices') or {}).get(civilization_choice) or {}
    claim_scene = payment_definition.get('nextSceneId')
    result_scene = claim_definition.get('nextSceneId')
    if paid is not None:
        if (not isinstance(paid, list) or len(paid) != 2
                or any(not isinstance(inst, str) or not inst for inst in paid)
                or len(set(paid)) != 2 or type(claimed) is not bool
                or any(inst in current['module']['scrap']['inventory']
                       for inst in paid)):
            raise ValueError('复原文明的已支付状态无效')
        if not claimed:
            if (scene_id != claim_scene
                    or scene.get('choices', {}).get(civilization_choice) is not True):
                raise ValueError('复原文明已支付奖励页不匹配，未关闭事件')
            select(current, detail, config, private, civilization_choice,
                   now=now, rng=rng)
            next_scene = current['player']['pending'][0]['content']['scene'].get('id')
            if not isinstance(next_scene, str) or next_scene != result_scene:
                raise ValueError('复原文明领奖后没有进入真实结果场景')
            private[_FINISH_RECEIPT] = {
                'fromSceneId': scene_id, 'sceneId': next_scene}
            return 'stay'
        if (scene_id != result_scene
                or scene.get('choices', {}).get('choice_leave') is not True):
            raise ValueError('复原文明已领取结果页不匹配，未关闭事件')
        private.pop('sacrificeNode', None)
        return 'advance'
    if scene_id == claim_scene:
        raise ValueError('复原文明奖励页缺少已支付凭据，未关闭事件')

    # No resource was paid on these introduction/decision pages. Preserve the
    # existing abandon behavior while clearing only this node's private state.
    private.pop('sacrificeNode', None)
    return 'advance'


def choose_sacrifice(current, detail, config, private, body, *, rng):
    queue = current['player']['pending']
    if not queue or queue[0]['type'] != 'SACRIFICE' or not private.get('specialSelector'):
        raise ValueError('当前没有失与得物品选择')
    leave = body.get('leave', False)
    if type(leave) not in (bool, int) or leave not in (0, 1):
        raise ValueError('取消交换参数无效')
    if leave:
        saved = private.pop('specialSelector')
        if len(queue) > 1 and queue[1].get('type') == 'SCENE':
            queue.pop(0)
        else:
            queue[0] = saved['returnScene']
        return
    kind = queue[0]['content']['sacrifice']['type']
    inst = body.get('choice')
    item = _eligible(current, detail, config, kind, private).get(inst) if isinstance(inst, str) else None
    if item is None:
        raise ValueError('选定物品不能交换或已不存在')
    rarity = detail['items'][item['id']]['rarity']
    pool = _offer_pool(current, detail, config, kind, rarity, item['id'], private)
    count = min(len(pool), _RARITIES.index(rarity) + 1)
    rewards = rng.sample(sorted(pool), count)
    state = private['sacrificeNode']
    second = state['exchanges'] > 0
    numbers = ((15, 16, 19) if second else (12, 13, 18)) if kind == 'SCRAP' else ((7, 8, 9) if second else (2, 3, 4))
    mapping = {f'choice_ro6_sacrifice1_{n}': item_id for n, item_id in zip(numbers, rewards)}
    sid = ('scene_ro6_sacrifice1_14' if second else 'scene_ro6_sacrifice1_11') if kind == 'SCRAP' else ('scene_ro6_sacrifice1_6' if second else 'scene_ro6_sacrifice1_2')
    if state.get('civilization'):
        sid = sid.replace('sacrifice1_', 'sacrifice2_')
        mapping = {cid.replace('sacrifice1_', 'sacrifice2_'): iid
                   for cid, iid in mapping.items()}
    # Build and validate all candidates before taking the offered instance.
    result = _pending(detail, sid, dict.fromkeys(mapping, True), {
        cid: [{'type': 'ITEM', 'id': iid, 'count': 1}] for cid, iid in mapping.items()})
    owned = _owned(current, kind)
    if int(item.get('count', 1)) > 1 and kind == 'RELIC':
        item['count'] -= 1
    else:
        del owned[inst]
    if kind == 'SCRAP':
        scrap = current['module']['scrap']
        if (scrap.get('activeVehicle') or {}).get('instId') == inst:
            scrap['activeVehicle'] = {'instId': '', 'isWalk': True}
    state.update(kind=kind, exchanges=state['exchanges'] + 1)
    state.setdefault('consumedInstances', []).append(inst)
    private['sacrificeOffer'] = {'kind': kind, 'choices': mapping}
    private.pop('specialSelector')
    if len(queue) > 1 and queue[1].get('type') == 'SCENE':
        queue.pop(0)
    queue[0] = result


def choose_expedition(user, current, detail, config, private, body):
    queue = current['player']['pending']
    if not queue or queue[0]['type'] != 'EXPEDITION' or not private.get('specialSelector'):
        raise ValueError('当前没有先行一步干员选择')
    leave = body.get('leave', False)
    if type(leave) not in (bool, int) or leave not in (0, 1):
        raise ValueError('取消派遣参数无效')
    inst = body.get('choice')
    # Native selector can be closed without committing; the separate rest
    # choice grants the documented two hope exactly once.
    if leave or inst in (None, ''):
        saved = private.pop('specialSelector')
        if len(queue) > 1 and queue[1].get('type') == 'SCENE':
            queue.pop(0)
        else:
            queue[0] = saved['returnScene']
        return
    char = _char_candidates(current).get(inst) if isinstance(inst, str) else None
    if char is None:
        raise ValueError('派遣干员不可用、属于应急雇佣或已经离队')
    choice = queue[0]['content']['expedition']['_choiceId']
    ending = choice == 'choice_ro6_scout_3'
    if ending:
        from .rogue6ending2 import _valid_unlock
        if not _valid_unlock(private):
            raise ValueError('先行一步结局派遣尚未解锁')
    plan = {'ending': ending, 'departedZone': current['player']['cursor']['zone']}
    if not ending and not char.get('upgradeLimited') and not char.get('upgradePhase'):
        source = next((c for c in (user.get('troop', {}).get('chars') or {}).values()
                       if c.get('charId') == char['charId'] and c.get('evolvePhase', 0) >= 2), None)
        if char.get('type') == 'FREE':
            # A temporary recruit may not be owned, or the account copy may
            # be undertrained. Its exploration template is independently maxed.
            from .mailcore import load_characters, load_roguelike_topic
            from .rogueengine import _temporary_source
            characters = load_characters()
            if char['charId'] in characters:
                source = _temporary_source(char['charId'], characters, load_roguelike_topic())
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
    troop.setdefault('expeditionDetails', {})[inst] = 'ENDING_RELIC' if ending else 'EXPED'
    private.setdefault('expeditionPlans', {})[inst] = plan
    private.pop('specialSelector')
    if len(queue) > 1 and queue[1].get('type') == 'SCENE':
        queue.pop(0)
    _set_scene(current, detail, detail['choices'][choice]['nextSceneId'], {'choice_ro6_scout_4': True})


def return_expeditions(current, detail, config, private, *, now, rng):
    """Called only on normal floor transitions, never portal entry/return."""
    troop = current['troop']
    plans = private.get('expeditionPlans') or {}
    if not plans:
        return
    char_list, rewards = [], []
    for inst, plan in list(plans.items()):
        char = troop['chars'].get(inst)
        if char is None:
            raise ValueError('先行一步归来干员丢失，未静默发奖')
        upgraded = plan.get('upgraded')
        if upgraded:
            # The departure snapshot may predate relics acquired while this
            # operator was away. Keep their current buffs when applying the
            # precomputed promotion instead of restoring stale buff state.
            upgraded = deepcopy(upgraded)
            if 'charBuff' in char:
                upgraded['charBuff'] = deepcopy(char['charBuff'])
            troop['chars'][inst] = upgraded
        char_list.append({'instId': inst, 'isUpgrade': bool(upgraded), 'isCure': False, 'isCandle': False})
        current['player']['property']['population']['max'] += 2
        rewards.append({'id': 'rogue_6_population', 'count': 2, 'instId': ''})
        if plan['ending']:
            from .rogueengine import add_relic
            index = add_relic(current, detail, 'rogue_6_relic_final_3', now, module_config=config, rng=rng)
            rewards.append({'id': 'rogue_6_relic_final_3', 'count': 1, 'instId': index})
        if 'rogue_6_outbuff_33' in private.get('outerUnlocked', []):
            from .roguerewards import supported_scrap_pool
            from .rogue6nodes import grant_scrap
            moves = config['scrap']['moveScrapData']
            pool = [iid for iid in supported_scrap_pool(detail, config) if iid in moves]
            if not pool:
                raise ValueError('先行一步额外加工品奖励池为空')
            iid = rng.choice(pool)
            index = grant_scrap(current, detail, config, iid, now=now)
            rewards.append({'id': iid, 'count': 1, 'instId': index})
        troop['expedition'].remove(inst)
        troop.setdefault('expeditionDetails', {}).pop(inst, None)
        del plans[inst]
    previous = troop.get('expeditionReturn') if troop.get('hasExpeditionReturn') else None
    troop['expeditionReturn'] = {'charList': (previous or {}).get('charList', []) + char_list,
                                 'rewards': (previous or {}).get('rewards', []) + rewards}
    troop['hasExpeditionReturn'] = True


def confirm_return(current):
    current['troop']['hasExpeditionReturn'] = False
    current['troop']['expeditionReturn'] = None
