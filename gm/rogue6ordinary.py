"""Table-backed multi-step dog dance and the Black Birth battle adapter.

Branch quantities and transitions are explicit PRTS/current-table evidence.
Unpublished random branch and reward weights use uniform offline sampling.
No accounts, persistence, services, or automatic pursuit transitions live here.
"""
from copy import deepcopy

PREFIX = 'scene_ro6_normal4_'
CHOICE = 'choice_ro6_normal4_'
STATE = 'dogDance'
KETTLE = 'rogue_6_relic_legacy_1'
_FINISH_RECEIPT = 'dogDanceFinishReceipt'
DOG_SAP = 'rogue_6_relic_artifact_4'
PLANT_SAP = 'rogue_6_relic_artifact_3'
# The table's special-event aliases point at the three c-5/6/7 level files.
# Keep t-stage identities: c IDs belong to pursuit-only relic stage lists.
BLACK_BIRTH_STAGES = ('ro6_t_13', 'ro6_t_14', 'ro6_t_15')
BATTLE_STATE = 'blackBirthBattle'

# Decision scene -> (dance choice, exact HP cost, random reward scenes).
_DANCE = {
    'enter': (1, 1, (1, 3)), '4': (5, 1, (5, 6)),
    '8': (9, 2, (9, 10)), '11': (12, 2, (12, 13, 14)),
    '15': (16, 2, (16, 17)), '18': (19, 3, (19, 20, 21)),
    '22': (23, 3, (23,)),
}
# Reward scene -> (real choice, reward item, quantity).
_REWARDS = {
    '1': (3, 'rogue_6_gold', 4), '3': (4, 'rogue_6_hp', 1),
    '5': (6, 'rogue_6_population', 2), '6': (7, 'rogue_6_hp', 1),
    '9': (10, '@GOODS', 1), '10': (11, 'rogue_6_hp', 2),
    '12': (13, '@MOVE', 1), '13': (14, 'rogue_6_gold', 12),
    '14': (15, 'rogue_6_hp', 2), '16': (17, '@RELIC', 1),
    '17': (18, 'rogue_6_hp', 5), '19': (20, 'rogue_6_population', 8),
    '20': (21, 'rogue_6_squad_capacity', 1), '21': (22, 'rogue_6_hp', 3),
    '23': (24, '@RELIC', 3), '25': (26, DOG_SAP, 1),
    '26': (27, 'rogue_6_ap', 1),
}
_TERMINAL = {'2', '7', '27'}
SCENES = {PREFIX + suffix for suffix in (
    set(_DANCE) | set(_REWARDS) | _TERMINAL | {'24'})}


def _has(current, item_id):
    return any(isinstance(row, dict) and row.get('id') == item_id
               for row in (current.get('inventory', {}).get('relic') or {}).values())


def _pool(current, detail, config, kind, private=None):
    from .roguerewards import relic_pool, supported_scrap_pool, unlocked_relic_ids
    if kind == '@RELIC':
        return relic_pool(current, detail, unlocked_ids=unlocked_relic_ids(private))
    from .rogue6nodes import scrap_kind
    return [item for item in supported_scrap_pool(detail, config)
            if scrap_kind(detail, config, item) == kind[1:]]


def _available_results(current, detail, config, results, private=None):
    """Exclude random reward scenes whose pool cannot satisfy the full reward."""
    available = []
    for number in results:
        reward = _REWARDS.get(str(number))
        if (reward is not None and reward[1] == '@RELIC'
                and KETTLE in (detail.get('relics') or {})
                and KETTLE in (detail.get('items') or {})):
            from .rogue6events import _kettle_room
            pool = _pool(current, detail, config, '@RELIC', private)
            unique_other = len({item for item in pool if item != KETTLE})
            if unique_other + _kettle_room(current) >= reward[2]:
                available.append(number)
        elif reward is None or not reward[1].startswith('@') or len(
                _pool(current, detail, config, reward[1], private)) >= reward[2]:
            available.append(number)
    return tuple(available)


def _pending(current, detail, config, private, suffix, rng):
    scene_id = PREFIX + suffix
    if scene_id not in detail.get('choiceScenes', {}):
        raise ValueError('被歌颂的影子缺少真实场景: ' + scene_id)
    hp = current['player']['property']['hp']['current']
    choices, rewards = {}, {}
    state = private.get(STATE)
    if not isinstance(state, dict):
        raise ValueError('被歌颂的影子缺少入场上下文')
    state.pop('rewards', None)
    if suffix in _DANCE or suffix == '24':
        number, cost = (_DANCE[suffix][:2] if suffix in _DANCE else
                        (25 if state['canReceiveDogSap'] else 28, 3))
        results = _DANCE[suffix][2] if suffix in _DANCE else (25, 26)
        choices[CHOICE + str(number)] = hp > cost and bool(
            _available_results(current, detail, config, results, private))
        choices[CHOICE + ('2' if suffix == 'enter' else '8')] = True
    elif suffix in _REWARDS:
        number, item, count = _REWARDS[suffix]
        cid = CHOICE + str(number)
        if item == '@RELIC':
            pool = _pool(current, detail, config, item, private)
            fixed = rng.sample(pool, min(count, len(pool)))
            if len(fixed) < count:
                if KETTLE not in (detail.get('relics') or {}) or KETTLE not in (detail.get('items') or {}):
                    raise ValueError('被歌颂的影子缺少热水壶兜底定义')
                fixed.extend([KETTLE] * (count - len(fixed)))
            from .rogue6events import _kettle_room
            if fixed.count(KETTLE) > _kettle_room(current):
                raise ValueError('热水壶容量不足，被歌颂的影子未结算')
        else:
            fixed = rng.sample(_pool(current, detail, config, item, private), count) if item.startswith('@') else [item] * count
        if len(fixed) != count:
            raise ValueError('被歌颂的影子缺少足够的合法随机奖励')
        state['rewards'] = fixed
        choices[cid] = True
        # Random rewards stay private: the native NORMAL preview holds only
        # one item and cannot faithfully represent the three-relic outcome.
        if not item.startswith('@'):
            rewards[cid] = [{'id': item, 'type': 'ITEM'}]
    elif suffix in _TERMINAL:
        choices['choice_leave'] = True
    else:
        raise ValueError('被歌颂的影子场景未接入')
    if any(cid not in detail.get('choices', {}) for cid in choices):
        raise ValueError('被歌颂的影子缺少真实选项定义')
    state['sceneId'] = scene_id
    return {'type': 'SCENE', 'content': {'scene': {
        'id': scene_id, 'choices': choices,
        'choiceAdditional': {cid: {'rewards': rewards.get(cid, []), 'costs': []}
                             for cid in choices}}, 'done': False, 'popReport': False}}


def open_dance(current, detail, config, private, rng):
    if not isinstance(private, dict):
        raise ValueError('被歌颂的影子缺少私有探索状态')
    staged_private = deepcopy(private)
    staged_private[STATE] = {
        'canReceiveDogSap': not _has(current, PLANT_SAP)
                           and not private.get('dogDanceSapGranted', False)}
    result = _pending(current, detail, config, staged_private, 'enter', rng)
    private.clear()
    private.update(staged_private)
    return result


def _commit(current, staged):
    # Relic acquisition may change more than inventory (for example a ticket,
    # a troop effect, or another module). Commit the full staged current while
    # preserving the caller's commonly held player/property/queue references.
    for field in list(current):
        if field not in staged:
            del current[field]
    for field, value in staged.items():
        if field == 'player':
            player = current['player']
            for key in list(player):
                if key not in value:
                    del player[key]
            for key, replacement in value.items():
                if key == 'pending':
                    player[key][:] = replacement
                elif key == 'property':
                    player[key].clear()
                    player[key].update(replacement)
                else:
                    player[key] = replacement
        elif isinstance(value, dict) and isinstance(current.get(field), dict):
            current[field].clear()
            current[field].update(value)
        else:
            current[field] = value


def select_dance(current, detail, config, private, choice, *, now, rng):
    """Commit a whole transition, including fixed rewards, only after validation."""
    if not isinstance(private, dict):
        raise ValueError('被歌颂的影子缺少私有探索状态')
    scene = current['player']['pending'][0]['content']['scene']
    scene_id = scene['id']
    state = private.get(STATE)
    if (scene_id not in SCENES or not isinstance(state, dict)
            or state.get('sceneId') != scene_id
            or scene.get('choices', {}).get(choice) is not True):
        raise ValueError('被歌颂的影子选项或场景状态已失效')
    suffix = scene_id[len(PREFIX):]
    staged, staged_private = deepcopy(current), deepcopy(private)
    staged_private.pop(_FINISH_RECEIPT, None)
    hp = staged['player']['property']['hp']
    if suffix in _TERMINAL and choice == 'choice_leave':
        staged['player']['pending'].pop(0)
        staged_private.pop(STATE, None)
        _commit(current, staged)
        private.clear()
        private.update(staged_private)
        return {}, True
    if suffix in _DANCE or suffix == '24':
        number, cost, results = (_DANCE[suffix] if suffix in _DANCE else
                                 (25 if state['canReceiveDogSap'] else 28, 3,
                                  (25,) if state['canReceiveDogSap'] else (26,)))
        if choice == CHOICE + ('2' if suffix == 'enter' else '8'):
            next_id = detail['choices'][choice].get('nextSceneId')
        elif choice == CHOICE + str(number) and hp['current'] > cost:
            results = _available_results(current, detail, config, results, private)
            if not results:
                raise ValueError('当前没有足够的合法奖励，本次未消耗生命')
            hp['current'] -= cost
            next_id = PREFIX + str(rng.choice(results))
            if number == 28 and detail['choices'][choice].get('nextSceneId') != next_id:
                raise ValueError('最后一舞行动力分支的真实场景不一致')
        else:
            raise ValueError('被歌颂的影子生命不足或舞蹈选项不匹配')
    elif suffix in _REWARDS:
        number, item, count = _REWARDS[suffix]
        fixed = state.get('rewards')
        pool = _pool(current, detail, config, item, private) if item.startswith('@') else [item]
        normal_fixed = [i for i in fixed if not (item == '@RELIC' and i == KETTLE)] if isinstance(fixed, list) else []
        kettle_valid = KETTLE in (detail.get('relics') or {}) and KETTLE in (detail.get('items') or {})
        if (choice != CHOICE + str(number) or not isinstance(fixed, list)
                or len(fixed) != count or any(i not in pool for i in normal_fixed)
                or (item == '@RELIC' and KETTLE in fixed and not kettle_valid)
                or (item.startswith('@') and len(set(normal_fixed)) != len(normal_fixed))):
            raise ValueError('被歌颂的影子固定奖励无效，未发放收益')
        from .rogue6events import _grant
        for reward in fixed:
            if reward == 'rogue_6_hp':
                hp['current'] = min(hp['max'], hp['current'] + 1)
            else:
                from .roguerewards import unlocked_relic_ids
                _grant(staged, detail, config, reward, 1, now,
                       unlocked_ids=unlocked_relic_ids(staged_private), rng=rng)
        if item == DOG_SAP:
            staged_private['dogDanceSapGranted'] = True
            staged_private[STATE]['canReceiveDogSap'] = False
        next_id = detail['choices'][choice].get('nextSceneId')
    else:
        raise ValueError('被歌颂的影子当前阶段不接受该选项')
    if not isinstance(next_id, str) or next_id not in SCENES:
        raise ValueError('被歌颂的影子后续场景未接入，未扣发资源')
    staged['player']['pending'][0] = _pending(
        staged, detail, config, staged_private, next_id[len(PREFIX):], rng)
    _commit(current, staged)
    private.clear()
    private.update(staged_private)
    return {}, False


def finish_dance(current, detail, config, private, *, now, rng):
    """Claim a single fixed dance reward when finishEvent closes its scene.

    Return ``None`` for unrelated scenes, ``'advance'`` for an unpaid decision
    page that the player explicitly abandons, or ``'stay'`` after paying the
    fixed reward and staging its real next page. A private receipt makes a
    retried finishEvent idempotent until the player acts on that next page.
    """
    if ((current.get('game') or {}).get('theme') != 'rogue_6'):
        return None
    queue = (current.get('player') or {}).get('pending') or []
    if not queue or queue[0].get('type') != 'SCENE':
        return None
    scene = ((queue[0].get('content') or {}).get('scene') or {})
    scene_id = scene.get('id')
    if not isinstance(scene_id, str) or not scene_id.startswith(PREFIX):
        return None
    if not isinstance(private, dict):
        raise ValueError('被歌颂的影子缺少私有探索状态')
    state = private.get(STATE)
    if (not isinstance(state, dict) or state.get('sceneId') != scene_id):
        raise ValueError('被歌颂的影子关闭场景与固定状态不匹配')

    receipt = private.get(_FINISH_RECEIPT)
    if receipt is not None:
        if (not isinstance(receipt, dict)
                or receipt.get('sceneId') != scene_id):
            raise ValueError('被歌颂的影子关闭回执与当前场景不一致')
        # The first request already granted this reward. A retry must not also
        # abandon the newly staged page before the client has acted on it.
        return 'stay'

    suffix = scene_id[len(PREFIX):]
    if suffix in _REWARDS:
        number = _REWARDS[suffix][0]
        choice = CHOICE + str(number)
        if scene.get('choices', {}).get(choice) is not True:
            raise ValueError('被歌颂的影子固定奖励选项缺失，未关闭事件')
        select_dance(current, detail, config, private, choice, now=now, rng=rng)
        next_scene = current['player']['pending'][0]['content']['scene'].get('id')
        if not isinstance(next_scene, str) or next_scene == scene_id:
            raise ValueError('被歌颂的影子奖励领取后没有进入真实后续场景')
        private[_FINISH_RECEIPT] = {
            'fromSceneId': scene_id, 'sceneId': next_scene}
        return 'stay'

    if state.get('rewards') is not None:
        raise ValueError('被歌颂的影子固定奖励与当前场景不匹配，未关闭事件')
    if suffix not in _DANCE and suffix not in _TERMINAL and suffix != '24':
        raise ValueError('被歌颂的影子关闭场景未接入')

    # Decision and terminal pages carry no unpaid reward. Preserve the old
    # explicit-abandon behavior and discard only this event's private state.
    private.pop(STATE, None)
    private.pop(_FINISH_RECEIPT, None)
    return 'advance'


def prepare_event_battle(current, detail, private, rng):
    """Replace only the current encounter until the validated finish hook runs."""
    if not isinstance(private, dict) or private.get(BATTLE_STATE):
        raise ValueError('黑诞战斗上下文缺失或已经存在')
    if any(stage not in detail.get('stages', {}) for stage in BLACK_BIRTH_STAGES):
        raise ValueError('黑诞缺少真实追猎可遭遇关卡')
    staged, staged_private = deepcopy(current), deepcopy(private)
    cursor = staged['player']['cursor']
    key = str(cursor['position']['x'] * 100 + cursor['position']['y'])
    zone = staged['map']['zones'][str(cursor['zone'])]
    node = zone['nodes'][key]
    grid = staged['module']['gridZone']['zones'][zone['id']]['nodes'][key]
    if node.get('type') != 32 or staged_private.get('pursuit'):
        raise ValueError('黑诞战斗与当前不期而遇节点不一致')
    stage = rng.choice(BLACK_BIRTH_STAGES)
    staged_private[BATTLE_STATE] = {
        'zone': cursor['zone'], 'node': key, 'stageId': stage,
        'originalNode': deepcopy(node), 'originalGrid': deepcopy(grid)}
    node['stage'] = stage
    from .roguebattle import _prepare_battle_node
    _prepare_battle_node(staged, detail, staged_private, key, node)
    _commit(current, staged)
    private.clear()
    private.update(staged_private)
    return {}, False


def restore_event_battle(current, private, *, node_key, stage_id, defer_reward=False):
    """Call after battle identity validation, before either finish outcome.

    No fake result scene exists for this branch (native nextSceneId is null).
    The normal BATTLE_REWARD -> _advance chain completes the restored event;
    a failure continues through the existing failed-run settlement instead.
    """
    state = private.get(BATTLE_STATE)
    if not isinstance(state, dict):
        return False
    if (state.get('node') != node_key or state.get('stageId') != stage_id
            or current['player']['cursor']['zone'] != state.get('zone')):
        raise ValueError('黑诞结算与临时事件战斗不一致')
    if defer_reward:
        # Reward UI resolves the current node again. Keep its battle stage
        # until the player leaves BATTLE_REWARD, just as the pursuit adapter.
        private['blackBirthReward'] = deepcopy(state)
        private.pop(BATTLE_STATE)
        return True
    _restore_node(current, state)
    private.pop(BATTLE_STATE)
    return True


def _restore_node(current, state):
    node_key = state['node']
    zone = current['map']['zones'][str(state['zone'])]
    zone['nodes'][node_key] = deepcopy(state['originalNode'])
    current['module']['gridZone']['zones'][zone['id']]['nodes'][node_key] = deepcopy(state['originalGrid'])


def finish_event_reward(current, private):
    """Restore the encounter only once its validated battle reward is closed."""
    state = private.get('blackBirthReward')
    if not isinstance(state, dict):
        raise ValueError('黑诞领奖缺少原节点上下文')
    cursor = current['player']['cursor']
    key = str(cursor['position']['x'] * 100 + cursor['position']['y'])
    if cursor['zone'] != state['zone'] or key != state['node']:
        raise ValueError('黑诞领奖返回位置不一致')
    _restore_node(current, state)
    private.pop('blackBirthReward')


def black_birth_exp(private):
    """PRTS explicitly lists 30 XP for this event, before unlocked XP tech."""
    from decimal import Decimal, ROUND_FLOOR
    from .rogueexp import EXP_NODES
    multiplier = Decimal('1.1') ** sum(
        item in private.get('outerUnlocked', []) for item in EXP_NODES)
    return int((Decimal(30) * multiplier).to_integral_value(rounding=ROUND_FLOOR))


def black_birth_rewards(current, detail, stage_id, rng, *, module_config=None, unlocked_ids=(),
                        private=None):
    """Keep the existing offline random loot policy, but grant the proven 3 gold."""
    if stage_id not in BLACK_BIRTH_STAGES:
        raise ValueError('黑诞奖励关卡不属于已核实的特殊战斗')
    from .roguerewards import generate
    from .rogueexp import reward_zone
    # 黑诞发生在树洞/事件映射层：generate 的奖励档必须按宿主楼层取，
    # 否则 cursor.zone（树洞索引 8）不在奖励表内直接抛错（真实闪退）。
    host_zone = reward_zone(current, private or {}) if private is not None else None
    rewards = generate(current, detail, stage_id, node_type=32, rng=rng,
                       module_config=module_config, unlocked_ids=unlocked_ids,
                       base_gold=6, reward_zone=host_zone)
    gold_id = (detail.get('gameConst') or {}).get('goldItemId', 'rogue_6_gold')
    gold = [item for row in rewards for item in row['items'] if item['id'] == gold_id]
    if len(gold) != 1:
        raise ValueError('黑诞奖励缺少唯一源石锭条目')
    return rewards
