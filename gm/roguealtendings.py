"""Evidence-backed alternate-ending routes for IS3–IS6.

Only new compatibility maps receive event placement. Existing maps, active
battles and reward pages are never regenerated. See the 2026-10-25 recon for
the deliberately incomplete event prerequisites of themes 3–5.
"""
THEMES = {'rogue_2', 'rogue_3', 'rogue_4', 'rogue_5'}
TIDE = 'rogue_2_relic_grace_83'
RETIRED = 'rogue_2_relic_grace_84'
HEART = 'rogue_2_relic_curse_8'
RESOLUTIONS = {'rogue_2_relic_grace_88', 'rogue_2_relic_grace_89', 'rogue_2_relic_grace_90'}
HELMET = 'rogue_3_relic_boss_1'
GIFT = 'rogue_3_relic_boss_2'
FLUID = 'rogue_3_relic_boss_4b'
KEY = 'rogue_4_relic_final_11'
SMALL = 'rogue_5_relic_final_8'
SCAR = 'rogue_3_totem_boss2_a'
VOID = 'rogue_3_totem_boss2_b'
SAMI_SACRIFICE_UNLOCK = 'rogue_3_outbuff_5'
_PROGRESS = 'altEndingProgress'
_STATE = 'altEndingRoute'


def _owned(current):
    return {row.get('id') for row in (current.get('inventory', {}).get('relic') or {}).values()
            if not row.get('used')}


def _valid_progress(value):
    out = {}
    for theme, rows in (value.items() if isinstance(value, dict) else []):
        if theme not in THEMES or not isinstance(rows, dict):
            continue
        accepted = {ending: grade for ending, grade in rows.items()
                    if ending.startswith('ro' + theme[-1] + '_ending_')
                    and ending.rsplit('_', 1)[-1] in ('1', '2', '3', '4', '5')
                    and type(grade) is int and grade >= 0}
        if accepted:
            out[theme] = accepted
    return out


def preserve_progress(private, target, detail, brief=None):
    """Copy verified prior clears; abandonment never manufactures a clear."""
    progress = _valid_progress(private.get(_PROGRESS))
    if (isinstance(brief, dict) and brief.get('success') == 1
            and brief.get('theme') in THEMES and brief.get('mode') == 'NORMAL'
            and brief.get('ending') in (detail.get('endings') or {})):
        theme, ending = brief['theme'], brief['ending']
        grade = brief.get('modeGrade')
        # The old lastSettlement response omits difficulty. A NORMAL result
        # proves at least grade zero, never a higher difficulty.
        grade = grade if type(grade) is int and grade >= 0 else 0
        rows = progress.setdefault(theme, {})
        rows[ending] = max(rows.get(ending, 0), grade)
    target[_PROGRESS] = progress


def initialize(user, detail, private, *, previous_private=None):
    previous = previous_private or {}
    prior_brief = (((previous.get('lastSettlement') or {}).get('game') or {}).get('brief'))
    preserve_progress(previous, private, detail, prior_brief)
    theme = (user.get('rlv2', {}).get('current', {}).get('game') or {}).get('theme')
    if theme not in THEMES:
        return
    # Collection states are the established native UNLOCKED/COLLECTED values,
    # used here only as evidence that a route's unlock already happened.
    topic = (user['rlv2'].get('outer') or {}).get(theme) or {}
    counts = ((topic.get('record') or {}).get('endingCnt') or {}).get('NORMAL') or {}
    for ending, count in counts.items():
        if (ending in detail['endings'] and not ending.endswith('_c') and type(count) is int and count > 0
                and _valid_progress({theme: {ending: 0}})):
            private[_PROGRESS].setdefault(theme, {}).setdefault(ending, 0)
    collect = topic.get('collect') or {}
    relics = collect.get('relic') or {}
    proofs = {'rogue_2': (TIDE, 'ro2_ending_1'),
              'rogue_3': (HELMET, 'ro3_ending_1')}
    if theme in proofs:
        relic, ending = proofs[theme]
        row = relics.get(relic) or {}
        if isinstance(row, dict) and type(row.get('state')) is int and row['state'] in (1, 2):
            private[_PROGRESS].setdefault(theme, {}).setdefault(ending, 0)


def _state(private):
    return private.setdefault(_STATE, {})


def _put_event(nodes, x, scene, private, zone, *, kind=32768):
    for key, node in nodes.items():
        if node['pos']['x'] == x:
            node['type'] = kind
            node.pop('stage', None)
            _state(private).setdefault('events', {})[f'{zone}/{key}'] = scene


def place_nodes(current, detail, private, zone, nodes):
    """Add documented floor-specific events only to newly generated maps.

    Event appearance probability is an explicit offline guarantee, not the
    official random distribution. The branch topology remains compatibility.
    """
    theme = current['game']['theme']
    if theme not in THEMES or not nodes:
        return
    last = max(n['pos']['x'] for n in nodes.values())
    if last < 2:
        return
    owned = _owned(current)
    if theme == 'rogue_2':
        # 水月主题 nodeTypeData 不包含 STORY(32768)，结局事件必须落成 INCIDENT(32)，
        # 否则客户端三层进入前会因未知节点类型卡死。
        unlocked = 'ro2_ending_1' in (private.get(_PROGRESS, {}).get(theme) or {})
        if zone == 3 and unlocked:
            _put_event(nodes, last - 1, 'scene_ro2_bossa1_enter', private, zone, kind=32)
        elif zone == 4 and TIDE in owned and RETIRED not in owned:
            _put_event(nodes, 1, 'scene_ro2_bossa2_enter', private, zone, kind=32)
    elif theme == 'rogue_3':
        # Wiki: natural SACRIFICE starts on floor II after the culture node.
        # The special pair additionally requires the first ending's unlock.
        unlocked = 'ro3_ending_1' in (private.get(_PROGRESS, {}).get(theme) or {})
        if (zone in (2, 3, 4) and unlocked
                and SAMI_SACRIFICE_UNLOCK in (private.get('outerUnlocked') or [])
                and HELMET not in owned):
            for key, node in nodes.items():
                if node['pos']['x'] == 1 and node.get('type') not in (2, 8192):
                    node['type'] = 1024
                    node.pop('stage', None)
                    _state(private).setdefault('events', {})[f'{zone}/{key}'] = 'scene_ro3_sacrifice1_enter'
        if zone == 5:
            _put_event(nodes, last - 1, 'scene_ro3_story1_enter', private, zone)
    elif zone == 5:
        scene = {'rogue_3': 'scene_ro3_story1_enter',
                 'rogue_4': 'scene_ro4_end1_enter',
                 'rogue_5': 'scene_ro5_end1_enter'}[theme]
        _put_event(nodes, last - 1, scene, private, zone)


def _scene(current, detail, scene_id, choices, *, state=None, rng=None):
    from .roguebattle import _scene_content
    content = _scene_content(scene_id, choices, detail, current=current)
    enabled = content['scene']['choices']
    if 'choice_ro3_ex2_2' in enabled:
        enabled['choice_ro3_ex2_2'] = current['module']['vision']['value'] >= 3
    if state is not None:
        from .roguechaos import event_cost
        state.pop('reconstructionQuote', None)
        for cid, field, base in (('choice_ro3_ex2_5', 'gold', 50), ('choice_ro3_ex2_9', 'hope', 20)):
            if cid in enabled:
                cost = event_cost(current, field, base, rng=rng)
                prop = current['player']['property']
                available = prop['gold'] if field == 'gold' else prop['population']['max'] - prop['population']['cost']
                enabled[cid] = available >= cost
                state['reconstructionQuote'] = {cid: cost}
    current['player']['pending'] = [{'type': 'SCENE', 'content': content}]
    current['player']['state'] = 'PENDING'


def open_node(current, detail, private, node):
    from .rogueending23 import open_node as open23
    if open23(current, detail, private, node):
        return True
    from .rogueending45 import open_node as open45
    from .mailcore import load_roguelike_topic
    config = load_roguelike_topic()['modules'].get(current.get('game', {}).get('theme'))
    if open45(current, detail, config, private, node):
        return True
    theme = (current.get('game') or {}).get('theme')
    if theme not in THEMES or not isinstance(private, dict):
        return False
    cursor = current['player']['cursor']
    key = str(node['pos']['x'] * 100 + node['pos']['y'])
    scene = _state(private).get('events', {}).get(f"{cursor['zone']}/{key}")
    if not scene:
        return False
    owned = _owned(current)
    if scene == 'scene_ro2_bossa1_enter':
        # 呼号's roll threshold is not in the fixed table/available evidence;
        # it is disabled instead of the former free, guaranteed knight grant.
        choices = ['choice_ro2_bossa1_1', 'choice_ro2_bossa1_3']
    elif scene == 'scene_ro2_bossa2_enter':
        choices = ['choice_ro2_bossa2_1', 'choice_ro2_bossa2_2', 'choice_ro2_bossa2_3']
    elif scene == 'scene_ro3_story1_enter':
        choices = ['choice_ro3_story1_1']
        if HELMET in owned:
            choices.append('choice_ro3_story1_2')
    elif scene == 'scene_ro3_sacrifice1_enter':
        choices = ['choice_ro3_sacrifice1_14', 'choice_leave']
    elif scene == 'scene_ro3_story2_enter':
        choices = ['choice_ro3_story2_1', 'choice_ro3_story2_2']
    elif scene == 'scene_ro4_end1_enter':
        choices = ['choice_leave']
        if 'rogue_4_relic_final_1' in owned:
            choices.insert(0, 'choice_ro4_end1_1')
    elif scene == 'scene_ro5_end1_enter':
        choices = ['choice_ro5_end1_2']
        if 'rogue_5_relic_final_4' in owned:
            choices.insert(0, 'choice_ro5_end1_1')
    elif scene == 'scene_ro3_ex2_enter':
        choices = ['choice_ro3_ex2_1', 'choice_ro3_ex2_2']
        if 'rogue_3_relic_explore_6' in owned:
            choices.append('choice_ro3_ex2_3')
    elif scene == 'scene_ro3_ex3_enter':
        choices = ['choice_ro3_ex3_1']
    elif scene == 'scene_ro5_end4_enter':
        # The normal 定乾坤 branch is fully specified. Shadow variants remain
        # unavailable until their six exact feature mappings are verified.
        choices = ['choice_ro5_end4_2']
    else:
        return False
    _scene(current, detail, scene, choices)
    _state(private)['scene'] = scene
    return True


def handles(current, private):
    from .rogueending23 import handles as handles23
    from .rogueending45 import handles as handles45
    if handles23(current, private) or handles45(current, private):
        return True
    pending = current.get('player', {}).get('pending') or []
    if not pending or pending[0].get('type') != 'SCENE':
        return False
    scene = (pending[0].get('content') or {}).get('scene') or {}
    return (current.get('game', {}).get('theme') in THEMES
            and _state(private).get('scene') == scene.get('id'))


def select_choice(current, detail, private, choice, *, now, rng=None):
    from . import rogueending23, rogueending45
    if rogueending23.handles(current, private):
        return rogueending23.select_choice(current, detail, private, choice, now=now, rng=rng)
    if rogueending45.handles(current, private):
        from .mailcore import load_roguelike_topic
        return rogueending45.select_choice(current, detail,
            load_roguelike_topic()['modules'][current['game']['theme']], private, choice, now=now)
    if not handles(current, private):
        return None
    state = _state(private)
    scene = current['player']['pending'][0]['content']['scene']
    if scene.get('choices', {}).get(choice) is not True:
        raise ValueError('该选项不属于当前结局事件')
    if choice == 'choice_leave':
        current['player']['pending'].pop(0)
        state.pop('scene', None)
        return 'advance'
    prop = current['player']['property']
    if choice == 'choice_ro3_sacrifice1_14':
        if current['game']['theme'] != 'rogue_3' or scene['id'] != 'scene_ro3_sacrifice1_enter':
            raise ValueError('当前不是萨米特别密文板的失与得事件')
        config = _sami_config()
        from .roguechaos import change, event_cost
        change(current, config, event_cost(current, 'chaos', 4, rng=rng), rng=rng)
        pieces = current['module']['totem']['totemPiece']
        for relic_id in (SCAR, VOID):
            index = 0
            used_ids = {row.get('instId') for row in pieces}
            while f'totem_{index}' in used_ids:
                index += 1
            pieces.append({'id': relic_id, 'instId': f'totem_{index}',
                           'used': False, 'affix': None, 'ts': now})
        _scene(current, detail, 'scene_ro3_sacrifice1_6', ['choice_leave'])
        state['scene'] = 'scene_ro3_sacrifice1_6'
        state['samiPairObtained'] = True
        return 'stay'
    if choice.startswith('choice_ro3_ex2_'):
        phase = {'scene_ro3_ex2_enter': 1, 'scene_ro3_ex2_1': 2,
                 'scene_ro3_ex2_2': 3}.get(scene['id'])
        groups = {1: range(1, 4), 2: range(4, 8), 3: range(8, 12)}
        number = int(choice.rsplit('_', 1)[1])
        if phase not in groups or number not in groups[phase]:
            raise ValueError('重构选项不属于当前修复阶段')
        negative = {1: 'rogue_3_relic_curse_1', 4: 'rogue_3_relic_curse_2',
                    8: 'rogue_3_relic_curse_3'}
        consumed = {3: 'rogue_3_relic_explore_6', 6: HELMET,
                    7: 'rogue_3_relic_explore_6', 10: GIFT,
                    11: 'rogue_3_relic_explore_6'}
        if number in negative:
            from .rogueengine import add_relic
            add_relic(current, detail, negative[number], now)
        elif number in consumed:
            relic = consumed[number]
            inventory = current['inventory']['relic']
            key = next((k for k, row in inventory.items() if row.get('id') == relic and not row.get('used')), None)
            if key is None:
                raise ValueError('缺少重构所需收藏品，未推进修复')
            if inventory[key].get('count', 1) > 1:
                inventory[key]['count'] -= 1
            else:
                del inventory[key]
        elif number == 2:
            vision = current['module']['vision']
            if vision['value'] < 3:
                raise ValueError('抗干扰指数不足3，未推进重构')
            before = vision['value']
            vision['value'] -= 3
            vision['isMax'] = False
            from .roguechaos import on_vision_drop
            on_vision_drop(current, before, vision['value'], detail)
        elif number == 5:
            from .roguechaos import event_cost
            cost = (state.get('reconstructionQuote') or {}).get(choice)
            if cost is None:
                cost = event_cost(current, 'gold', 50, rng=rng)
            if prop['gold'] < cost:
                raise ValueError(f'源石锭不足{cost}，未推进重构')
            prop['gold'] -= cost
        elif number == 9:
            from .roguechaos import event_cost
            cost = (state.get('reconstructionQuote') or {}).get(choice)
            if cost is None:
                cost = event_cost(current, 'hope', 20, rng=rng)
            if prop['population']['max'] - prop['population']['cost'] < cost:
                raise ValueError(f'希望不足{cost}，未推进重构')
            prop['population']['max'] -= cost
        next_scene = detail['choices'][choice]['nextSceneId']
        next_choices = {1: ['choice_ro3_ex2_4', 'choice_ro3_ex2_5'],
                        2: ['choice_ro3_ex2_8', 'choice_ro3_ex2_9'],
                        3: ['choice_leave']}[phase]
        owned = _owned(current)
        if phase == 1:
            if HELMET in owned:
                next_choices.append('choice_ro3_ex2_6')
            if 'rogue_3_relic_explore_6' in owned:
                next_choices.append('choice_ro3_ex2_7')
        elif phase == 2:
            if GIFT in owned:
                next_choices.append('choice_ro3_ex2_10')
            if 'rogue_3_relic_explore_6' in owned:
                next_choices.append('choice_ro3_ex2_11')
        _scene(current, detail, next_scene, next_choices, state=state, rng=rng)
        state['scene'] = next_scene
        if phase == 3:
            state['reconstructionComplete'] = True
        return 'stay'
    if choice == 'choice_ro3_ex3_1':
        # Explicit offline selection of the documented shield-support result;
        # no official outcome probability is asserted.
        _scene(current, detail, 'scene_ro3_ex3_1', ['choice_ro3_ex3_2'])
        state['scene'] = 'scene_ro3_ex3_1'
        return 'stay'
    if choice == 'choice_ro3_ex3_2':
        prop['shield'] += 5
        state['smallStepComplete'] = True
        _scene(current, detail, 'scene_ro3_ex3_6', ['choice_leave'])
        state['scene'] = 'scene_ro3_ex3_6'
        return 'stay'
    relic = None
    boss = None
    if choice == 'choice_ro2_bossa1_1':
        pop = prop['population']
        if pop['max'] - pop['cost'] < 2:
            raise ValueError('希望不足，不能请骑士同行')
        pop['max'] -= 2
        relic = TIDE
        state['knightStatus'] = 'alive'
    elif choice == 'choice_ro2_bossa1_3':
        prop['population']['max'] += 2
    elif choice == 'choice_ro2_bossa2_1':
        if prop['hp']['current'] <= 2:
            raise ValueError('目标生命不足，不能反抗')
        prop['hp']['current'] -= 2
        relic = 'rogue_2_relic_grace_85'
    elif choice == 'choice_ro2_bossa2_2':
        relic = 'rogue_2_relic_grace_86'
    elif choice == 'choice_ro2_bossa2_3':
        pass
    elif choice == 'choice_ro3_story1_2' and HELMET in _owned(current):
        boss = 'ro3_b_5_b' if current['game'].get('modeGrade', 0) >= 12 else 'ro3_b_5'
    elif choice == 'choice_ro3_story1_1':
        pass
    elif choice == 'choice_ro3_story2_1':
        relic = HELMET
    elif choice == 'choice_ro3_story2_2':
        prop['hp']['current'] = min(prop['hp']['max'], prop['hp']['current'] + 3)
    elif choice == 'choice_ro4_end1_1' and 'rogue_4_relic_final_1' in _owned(current):
        owned = _owned(current)
        variant = int('rogue_4_relic_explore_7' in owned) + 2 * int('rogue_4_relic_final_6' in owned)
        boss = ('ro4_b_5', 'ro4_b_5_b', 'ro4_b_5_c', 'ro4_b_5_d')[variant]
    elif choice == 'choice_ro5_end1_1' and 'rogue_5_relic_final_4' in _owned(current):
        boss = 'ro5_b_5_b' if 'rogue_5_relic_final_6' in _owned(current) else 'ro5_b_5'
    elif choice == 'choice_ro5_end1_2':
        pass
    elif choice == 'choice_ro5_end4_2' and SMALL in _owned(current):
        state['mouDingSelected'] = True
    else:
        raise ValueError('该结局事件仍缺少前置，未推进路线')
    if relic:
        from .rogueengine import add_relic
        if relic not in _owned(current):
            add_relic(current, detail, relic, now)
    if boss:
        state['floor5Boss'] = boss
        sync_boss_nodes(current, detail, private)
    next_scene = detail['choices'][choice].get('nextSceneId')
    if next_scene:
        _scene(current, detail, next_scene, ['choice_leave'])
        state['scene'] = next_scene
        return 'stay'
    current['player']['pending'].pop(0)
    state.pop('scene', None)
    return 'advance'


def _sami_config():
    from .mailcore import load_roguelike_topic
    return load_roguelike_topic()['modules']['rogue_3']


def _change_sami_chaos(current, config, amount):
    from .roguechaos import change
    return change(current, config, amount)


def battle_buffs(current):
    from .roguechaos import battle_buffs as collapse_buffs
    return collapse_buffs(current)


def use_totem(current, detail, module_config, private, body, *, now=0, rng=None):
    """The native /rlv2/useTotem contract for both boss (SCAR+VOID) and normal pairs."""
    if current.get('game', {}).get('theme') != 'rogue_3':
        raise ValueError('密文宣告仅适用于探索者的银凇止境')
    player = current['player']
    if player.get('pending') or player.get('state') != 'WAIT_MOVE':
        raise ValueError('请先完成当前事件或战斗，再宣告密文')
    indices = body.get('totemIndex')
    targets = body.get('nodeIndex')
    if (not isinstance(indices, list) or len(indices) != 2
            or any(not isinstance(x, str) or not x for x in indices)
            or len(set(indices)) != 2):
        raise ValueError('密文宣告需要两块不同密文板实例')
    if targets is None:
        targets = []
    if not isinstance(targets, list) or any(not isinstance(x, str) or not x for x in targets):
        raise ValueError('密文宣告目标节点索引格式无效')
    zone = player['cursor']['zone']
    if type(zone) is not int or zone < 1:
        raise ValueError('当前区域无效，无法宣告密文')
    pieces = current['module']['totem']['totemPiece']
    selected = [row for row in pieces if row.get('instId') in indices]
    if len(selected) != 2 or any(row.get('used') is not False for row in selected):
        raise ValueError('必须持有两块未使用的密文板，未消耗任何密文板')
    config = module_config or _sami_config()
    definitions = config['totemBuff']['totemBuffDatas']
    ids = {row.get('id') for row in selected}
    if ids != {SCAR, VOID}:
        if all((definitions.get(tid) or {}).get('combineGroupName') == 'normal' for tid in ids):
            from .roguetotem import use_normal_totem
            return use_normal_totem(current, detail, config, private, selected, targets, now=now, rng=rng)
        raise ValueError('必须持有未使用的伤痕与空无，或一块常规本因与一块常规效果密文板')
    if len(targets) != 1:
        raise ValueError('密文宣告需要两块不同实例与一个真实节点索引')
    if not 1 <= zone <= 5:
        raise ValueError('木裂前兆只能在第五层结束前的常规层宣告')
    state = _state(private)
    receipt_key = f"{zone}/{'|'.join(sorted(indices))}/{targets[0]}"
    if receipt_key in state.get('samiTotemReplays', []):
        return {'nodeIndex': list(targets)}
    if (definitions[SCAR]['combineGroupName'] != 'boss'
            or definitions[VOID]['combineGroupName'] != 'boss'
            or definitions[SCAR]['distanceMin'] != 1 or definitions[SCAR]['distanceMax'] != 1):
        raise ValueError('当前表的结局密文组合规则发生变化，未消费')
    nodes = current['map']['zones'][str(zone)]['nodes']
    cleared = private.get('cleared', {}).get(str(zone)) or []
    origin_key = cleared[-1] if cleared else None
    origin = nodes.get(origin_key) if origin_key else None
    target_key = targets[0]
    target = nodes.get(target_key)
    pair = (private.get('ending23') or {}).get('roadPair') or {}
    layout = private.get('zoneLayouts', {}).get(str(zone)) or {}
    if (not origin or not target or target_key in cleared
            or target_key == layout.get('exit') or target.get('type') in (4, 8192, 32768, 65536)
            or (pair.get('zone') == zone and pair.get('battle') == target_key)
            or f'{zone}/{target_key}' in (private.get('altEndingRoute') or {}).get('events', {})
            or f'{zone}/{target_key}' in (private.get('ending23') or {}).get('events', {})
            or not any((edge['x'], edge['y']) == (target['pos']['x'], target['pos']['y'])
                       for edge in origin.get('next', []))
            or target['pos']['x'] != origin['pos']['x'] + 1):
        raise ValueError('伤痕只能选择当前进度右侧相邻且未完成的普通节点')
    last_depth = max(node['pos']['x'] for node in nodes.values())
    if zone == 5 and origin['pos']['x'] >= last_depth - 2:
        raise ValueError('已抵达第五层倒数第三节点，不能再宣告木裂前兆')
    if private.get('battle') or private.get('preparedNode'):
        raise ValueError('不能覆盖已准备或正在进行的战斗')
    _change_sami_chaos(current, config, -1)
    for row in selected:
        row['used'] = True
    target['type'] = 32768
    target.pop('stage', None)
    state.setdefault('events', {})[f'{zone}/{target_key}'] = 'scene_ro3_story2_enter'
    replays = state.setdefault('samiTotemReplays', [])
    replays.append(receipt_key)
    state['samiTotemReplays'] = replays[-32:]
    return {'nodeIndex': list(targets)}


def sync_boss_nodes(current, detail, private):
    theme = current.get('game', {}).get('theme')
    if theme not in THEMES:
        return 0
    owned = _owned(current)
    target = _state(private).get('floor5Boss')
    if theme == 'rogue_2':
        target = ('ro2_b_5' if TIDE in owned and RETIRED not in owned
                  and _state(private).get('knightStatus') == 'alive' else 'ro2_b_4')
    elif theme == 'rogue_5' and not target and 'rogue_5_relic_final_6' in owned:
        target = 'ro5_b_4_b'
    elif theme == 'rogue_4' and not target and 'rogue_4_relic_final_6' in owned:
        target = 'ro4_b_4_c'
    if not target or target not in detail.get('stages', {}):
        return 0
    cleared = private.get('cleared', {}).get('5') or []
    active = private.get('battle') or {}
    cursor = current['player']['cursor']
    reward = any(p.get('type') == 'BATTLE_REWARD' for p in current['player'].get('pending') or [])
    replaceable = {f'ro{theme[-1]}_b_4{suffix}' for suffix in ('', '_b', '_c', '_d')}
    if theme == 'rogue_2':
        replaceable.add('ro2_b_5')
    count = 0
    for key, node in (current.get('map', {}).get('zones', {}).get('5', {}).get('nodes') or {}).items():
        if (node.get('type') != 4 or key in cleared
                or (active.get('zone') == 5 and active.get('node') == key)
                or (cursor.get('zone') == 5 and (key == private.get('preparedNode') or reward))):
            continue
        if node.get('stage') in replaceable and node['stage'] != target:
            node['stage'] = target
            count += 1
    return count


def on_battle(current, detail, private, *, node_key, stage_id, success, stats, now):
    theme = current.get('game', {}).get('theme')
    if theme not in THEMES:
        return
    zone = current['player']['cursor']['zone']
    owned = _owned(current)
    if theme == 'rogue_2' and zone < 5 and TIDE in owned and RETIRED not in owned:
        rows = stats.get('charStats')
        if not isinstance(rows, list):
            raise ValueError('骑士同行战斗缺少原生干员统计，未推定骑士存活')
        dead = any(isinstance(r, dict) and isinstance(r.get('Key'), dict)
                   and r['Key'].get('charId') == 'trap_079_allydonq'
                   and (r['Key'].get('counterType') == 'DEAD'
                        or (type(r['Key'].get('counterType')) is int
                            and r['Key']['counterType'] == 1))
                   and type(r.get('Value')) is int and r['Value'] > 0 for r in rows)
        if dead:
            from .rogueengine import add_relic
            add_relic(current, detail, RETIRED, now)
            _state(private)['knightStatus'] = 'dead'
        elif success:
            _state(private)['knightStatus'] = 'alive'
    if not success:
        return
    endings = {
        'rogue_2': {'ro2_b_5': (5, 2), 'ro2_b_6': (6, 3), 'ro2_b_7': (6, 4)},
        'rogue_3': {'ro3_b_5': (5, 2), 'ro3_b_5_b': (5, 2),
                    'ro3_b_6': (6, 3), 'ro3_b_6_b': (6, 3),
                    'ro3_b_7': (7, 4), 'ro3_b_7_b': (7, 4)},
        'rogue_4': {'ro4_b_5': (5, 2), 'ro4_b_5_b': (5, 2), 'ro4_b_5_c': (5, 2),
                    'ro4_b_5_d': (5, 2), 'ro4_b_8': (8, 5)},
        'rogue_5': {'ro5_b_5': (5, 2), 'ro5_b_5_b': (5, 2), 'ro5_b_10': (8, 5)},
    }
    expected = endings[theme].get(stage_id)
    eligible = True
    if theme == 'rogue_2':
        if stage_id == 'ro2_b_5':
            eligible = (TIDE in owned and RETIRED not in owned
                        and _state(private).get('knightStatus') == 'alive')
        elif stage_id == 'ro2_b_6':
            eligible = HEART in owned and not RESOLUTIONS & owned
        elif stage_id == 'ro2_b_7':
            eligible = bool(RESOLUTIONS & owned)
    elif theme == 'rogue_3':
        eligible = ((stage_id in ('ro3_b_5', 'ro3_b_5_b')
                     and HELMET in owned and _state(private).get('floor5Boss') == stage_id)
                    or (stage_id in ('ro3_b_6', 'ro3_b_6_b') and GIFT in owned and FLUID not in owned)
                    or (stage_id in ('ro3_b_7', 'ro3_b_7_b') and FLUID in owned))
    elif theme == 'rogue_4':
        eligible = ((stage_id in ('ro4_b_5', 'ro4_b_5_b', 'ro4_b_5_c', 'ro4_b_5_d')
                     and 'rogue_4_relic_final_1' in owned and _state(private).get('floor5Boss') == stage_id)
                    or (stage_id == 'ro4_b_8' and KEY in owned))
    elif theme == 'rogue_5':
        eligible = (('rogue_5_relic_final_4' in owned and _state(private).get('floor5Boss') == stage_id)
                    or (stage_id == 'ro5_b_10' and SMALL in owned))
    node = current.get('map', {}).get('zones', {}).get(str(zone), {}).get('nodes', {}).get(node_key) or {}
    if eligible and expected and expected[0] == zone and node.get('type') == 4 and node.get('stage') == stage_id:
        _state(private)['victory'] = {'node': node_key, 'stage': stage_id, 'zone': zone,
                                     'ending': f'ro{theme[-1]}_ending_{expected[1]}'}


def after_node_cleared(current, detail, private, node_key):
    theme = current.get('game', {}).get('theme')
    if theme not in THEMES:
        return False
    receipt = _state(private).get('victory')
    if (not isinstance(receipt, dict) or receipt.get('node') != node_key
            or receipt.get('zone') != current['player']['cursor']['zone']):
        return False
    node = current.get('map', {}).get('zones', {}).get(str(receipt['zone']), {}).get('nodes', {}).get(node_key) or {}
    if node.get('type') != 4 or node.get('stage') != receipt.get('stage'):
        raise ValueError('结局战斗胜利收据与当前首领节点不匹配')
    # A floor-V alternate boss still leads onward when a higher route key is
    # held; it must not prematurely settle ending two.
    if receipt['zone'] == 5 and requires_extension(current):
        return False
    if receipt['ending'] not in detail.get('endings', {}):
        raise ValueError('结局胜利对应的结局定义不存在')
    current['player']['toEnding'] = receipt['ending']
    current['player']['chgEnding'] = True
    private['routeComplete'] = True
    receipt['settled'] = True
    return True


def validate_preparation(current, private, stage_id):
    """Do not allow direct battle-start requests to bypass paid story nodes."""
    from .rogueending45 import validate_preparation as validate45
    validate45(current, private, stage_id)
    state = private.get(_STATE) or {}
    theme = current.get('game', {}).get('theme')
    if theme == 'rogue_3' and stage_id in ('ro3_b_7', 'ro3_b_7_b'):
        if state.get('reconstructionComplete') is not True or state.get('smallStepComplete') is not True:
            raise ValueError('请先完成重构的三次修复和探索者的一小步')
    elif theme == 'rogue_5' and stage_id == 'ro5_b_10':
        if state.get('mouDingSelected') is not True:
            raise ValueError('请先在谋定中确定最终战斗分支')


def extension_target(current):
    from .rogueending23 import extension_target as target23
    from .rogueending45 import extension_target as target45
    if current.get('game', {}).get('theme') in ('rogue_2', 'rogue_3'):
        return target23(current)
    target = target45(current)
    if target is not None:
        return target
    owned = _owned(current)
    theme = current.get('game', {}).get('theme')
    zone = current.get('player', {}).get('cursor', {}).get('zone')
    if (theme == 'rogue_4' and KEY in owned
          and (zone in (6, 7) or not {'rogue_4_relic_final_4', 'rogue_4_relic_final_6'} & owned)):
        return 8, 'ro4_b_8'
    elif (theme == 'rogue_5' and SMALL in owned
          and (zone in (6, 7) or not {'rogue_5_relic_final_1', 'rogue_5_relic_final_6'} & owned)):
        return 8, 'ro5_b_10'
    return None


def continues_after_zone(current):
    zone = current.get('player', {}).get('cursor', {}).get('zone')
    theme = current.get('game', {}).get('theme')
    owned = _owned(current)
    return ((theme == 'rogue_3' and zone == 6 and FLUID in owned)
            or (theme == 'rogue_4' and zone in (6, 7) and KEY in owned)
            or (theme == 'rogue_5' and zone in (6, 7) and SMALL in owned))


def requires_extension(current):
    """Wiki's possession conditions; these keys exclude ending one/two."""
    owned = _owned(current)
    keys = {'rogue_2': {HEART, *RESOLUTIONS}, 'rogue_3': {GIFT, FLUID},
            'rogue_4': {'rogue_4_relic_final_4', 'rogue_4_relic_final_6', KEY},
            'rogue_5': {'rogue_5_relic_final_1', 'rogue_5_relic_final_6', SMALL}}
    return bool(keys.get(current.get('game', {}).get('theme'), set()) & owned)


def enter_extension(current, detail, private, rng):
    from . import rogueending23, rogueending45
    if current['game']['theme'] in rogueending23.THEMES:
        return rogueending23.enter_extension(current, detail, private, rng)
    target45 = rogueending45.extension_target(current)
    if target45 is not None and target45[0] != 8:
        from .mailcore import load_roguelike_topic
        config = load_roguelike_topic()['modules'][current['game']['theme']]
        if rogueending45.enter_extension(current, detail, config, private, rng):
            from .roguearea import apply_region_values
            apply_region_values(current, detail, private, config)
            return True
    target = extension_target(current)
    if not target:
        if requires_extension(current):
            theme = current['game']['theme']
            missing = ('辉光天顶/逍遥兰若的去伪存真与遗愿解读'
                       if theme == 'rogue_4' else '始末陵/明灭顶的燃烛、入卷与最终编队切换')
            raise ValueError('该藏品已指定额外结局层，但离线环境尚未实现' + missing
                             + '；保留本场奖励，未误结算为第一或第二结局')
        return False
    zone, boss = target
    if str(zone) in current.get('map', {}).get('zones', {}):
        raise ValueError('额外结局层已存在，未重新生成旧探索地图')
    theme = current['game']['theme']
    if boss not in detail.get('stages', {}) or f'zone_{zone}' not in detail.get('zones', {}):
        raise ValueError('额外结局层缺少当前主题真实关卡')
    types = [[32768], [4]] if theme == 'rogue_5' else [[4]]
    nodes = {}
    for x, column in enumerate(types):
        for y, kind in enumerate(column):
            key = str(x * 100 + y)
            node = {'pos': {'x': x, 'y': y}, 'type': kind, 'next': [],
                    'refresh': {'count': 0, 'cost': 0}}
            if kind == 4:
                node['stage'] = boss
            if x + 1 < len(types):
                node['next'] = [{'x': x + 1, 'y': n} for n in range(len(types[x + 1]))]
            nodes[key] = node
    current['map']['zones'][str(zone)] = {'id': f'zone_{zone}', 'nodes': nodes,
                                         'variation': [], 'zoneType': 'NORMAL'}
    private.setdefault('zoneLayouts', {})[str(zone)] = {
        'version': 'evidenced_ending_columns_v1', 'entrance': '0',
        'exit': str((len(types) - 1) * 100)}
    private.setdefault('cleared', {})[str(zone)] = []
    events = _state(private).setdefault('events', {})
    if theme == 'rogue_5':
        events[f'{zone}/0'] = 'scene_ro5_end4_enter'
    current['player']['cursor'] = {'zone': zone, 'position': None}
    current['player']['state'] = 'WAIT_MOVE'
    from .roguearea import apply_region_values
    apply_region_values(current, detail, private)
    return True
