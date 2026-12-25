"""IS3/IS4 natural ending prerequisites, with explicit offline event placement.

No database, network or client operations. PRTS and fixed native table facts
are recorded under tools/_dump/ending23-20261026. Appearance guarantees and
uniform mutation selection below are compatibility policies, not server odds.
"""
from copy import deepcopy
import random

THEMES = ('rogue_2', 'rogue_3')
STUDY = 'rogue_2_relic_curse_7'
HEART = 'rogue_2_relic_curse_8'
MEMORY = 'rogue_2_relic_curse_9'
TREE = 'rogue_2_relic_curse_10'
RESOLUTIONS = ('rogue_2_relic_grace_88', 'rogue_2_relic_grace_89', 'rogue_2_relic_grace_90')
ROAD = 'rogue_3_relic_boss_2b'
GIFT = 'rogue_3_relic_boss_2'
INVITE = 'rogue_3_relic_boss_4a'
FLUID = 'rogue_3_relic_boss_4b'
SAND = 'ro3_ev_8'
_STATE = 'ending23'


def _state(private):
    return private.setdefault(_STATE, {})


def _owned(current):
    return {r.get('id') for r in current.get('inventory', {}).get('relic', {}).values()
            if isinstance(r, dict) and not r.get('used')}


def _progress(private, theme):
    return (private.get('altEndingProgress') or {}).get(theme) or {}


def _unlocked(current, private, ending):
    return ending in _progress(private, current['game']['theme'])


def initialize(user, detail, private):
    """Recover unlocks from native collection states, never tech completion."""
    current = (user.get('rlv2') or {}).get('current') or {}
    theme = (current.get('game') or {}).get('theme')
    if theme not in THEMES:
        return
    outer = ((user.get('rlv2') or {}).get('outer') or {}).get(theme) or {}
    collected = ((outer.get('collect') or {}).get('relic') or {})
    proof = STUDY if theme == 'rogue_2' else ROAD
    status = (collected.get(proof) or {}).get('state')
    if type(status) is int and status in (1, 2):
        ending = f'ro{theme[-1]}_ending_2'
        private.setdefault('altEndingProgress', {}).setdefault(theme, {}).setdefault(ending, 0)
        _state(private)['secondClearProof'] = {'kind': 'collection', 'item': proof}
    if theme == 'rogue_3':
        status = (collected.get(INVITE) or {}).get('state')
        if type(status) is int and status in (1, 2):
            _state(private)['anyClearUnlocked'] = True


def _key(node):
    return str(node['pos']['x'] * 100 + node['pos']['y'])


def _node(current):
    cursor = current['player']['cursor']
    nodes = current['map']['zones'][str(cursor['zone'])]['nodes']
    return next(((k, n) for k, n in nodes.items() if n['pos'] == cursor['position']), (None, None))


def _scene(current, detail, private, scene, choices):
    from .roguebattle import _scene_content
    current['player']['pending'] = [{'type': 'SCENE', 'content': _scene_content(scene, list(choices), detail)}]
    current['player']['state'] = 'PENDING'
    _state(private)['scene'] = scene


def _place(nodes, private, zone, x, scene, kind=32768):
    existing = (private.get('altEndingRoute') or {}).get('events', {})
    events = _state(private).setdefault('events', {})
    candidates = [(key, node) for key, node in nodes.items() if node['pos']['x'] == x
                  and node.get('type') not in (4, 8192) and f'{zone}/{key}' not in events]
    if not candidates:
        return None
    key, node = max(candidates, key=lambda pair: (f'{zone}/{pair[0]}' not in existing, pair[1]['pos']['y']))
    existing.pop(f'{zone}/{key}', None)
    node['type'] = kind
    node.pop('stage', None)
    events[f'{zone}/{key}'] = scene
    return key


def place_nodes(current, detail, private, zone, nodes):
    """Call after the existing alternate-ending placer, only on new maps."""
    theme = current['game']['theme']
    if theme not in THEMES or not nodes:
        return
    last = max(n['pos']['x'] for n in nodes.values())
    if last < 3:
        return
    state = _state(private)
    owned = _owned(current)
    if theme == 'rogue_2':
        # 水月主题 nodeTypeData 无 STORY(32768)，统一使用 INCIDENT(32)。
        if zone == 3 and _unlocked(current, private, 'ro2_ending_2'):
            _place(nodes, private, zone, last - 1, 'scene_ro2_bossb1_enter', 32)
        if zone == 4 and MEMORY in owned and not set(RESOLUTIONS) & owned:
            _place(nodes, private, zone, 1, 'scene_ro2_bossc2_enter', 32)
            _place(nodes, private, zone, last - 1, 'scene_ro2_bossc3_enter', 32)
        elif (zone == 4 and STUDY in owned and HEART not in owned
              and current['module']['san']['sanity'] >= 20):
            # The event catalogue explicitly permits IV and V. Waiting until
            # the very end of V would lose all light to the research penalty
            # on this compatibility map's long emergency route.
            _place(nodes, private, zone, 1, 'scene_ro2_bossb2_enter', 32)
        if zone == 5:
            if STUDY in owned and HEART not in owned and current['module']['san']['sanity'] >= 20:
                _place(nodes, private, zone, last - 1, 'scene_ro2_bossb2_enter', 32)
            elif MEMORY in owned and not set(RESOLUTIONS) & owned:
                _place(nodes, private, zone, last - 1, 'scene_ro2_bossc3_enter', 32)
        return
    # PRTS culture comparison: 正相观察/outbuff_7 unlocks natural scout nodes.
    if (state.get('roadDueZone', zone) < zone and ROAD in owned and GIFT not in owned):
        state['roadMissed'] = True
    if (zone in (2, 3, 4) and _unlocked(current, private, 'ro3_ending_2')
            and 'rogue_3_outbuff_7' in (private.get('outerUnlocked') or [])
            and ROAD not in owned and GIFT not in owned and not state.get('roadMissed')):
        _place(nodes, private, zone, 1, 'scene_ro3_scout_enter', 2048)
    if ROAD in owned and state.get('roadDueZone') == zone and GIFT not in owned:
        # One native emergency -> fate pair on the bottom route, without
        # vertical shortcuts; no in-progress route is rewritten.
        x = last - 2
        candidates = [(key, node) for key, node in nodes.items() if node['pos']['x'] == x
                      and node.get('type') not in (4, 8192)
                      and f'{zone}/{key}' not in (private.get('altEndingRoute') or {}).get('events', {})
                      and f'{zone}/{key}' not in state.get('events', {})]
        if not candidates:
            return
        battle_key, battle = max(candidates, key=lambda pair: pair[1]['pos']['y'])
        cage_key = _place(nodes, private, zone, x + 1, 'scene_ro3_story3_enter')
        if cage_key is None:
            return
        cage = nodes[cage_key]
        stages = sorted(k for k, v in detail['stages'].items()
                        if v.get('isElite') and not v.get('isBoss')
                        and (k.startswith(f'ro3_e_{zone}_') or k.startswith('ro3_e_4_')))
        if not stages:
            raise ValueError('路网缺少当前主题的原生紧急关卡')
        battle.update(type=2, stage=stages[0], next=[deepcopy(cage['pos'])])
        for key, node in nodes.items():
            if key == battle_key:
                continue
            node['next'] = [p for p in node.get('next', []) if (p['x'], p['y']) != (x + 1, cage['pos']['y'])]
            if node['pos']['x'] == x:
                node['next'] = [p for p in node['next'] if (p['x'], p['y']) != (x, battle['pos']['y'])]
        cage['next'] = [p for p in cage.get('next', []) if p['x'] > cage['pos']['x']]
        state['roadPair'] = {'zone': zone, 'battle': battle_key, 'cage': cage_key,
                             'stage': battle['stage'], 'won': False}
    if INVITE in owned and FLUID not in owned and 1 <= zone <= 6:
        # Changes is an ordinary encounter, never a SECRET-zone entry.
        x = 2 if last > 4 else 1
        if state.get('roadPair', {}).get('zone') == zone and x in (last - 2, last - 1):
            x = 1
        _place(nodes, private, zone, x, 'scene_ro3_ex1_enter', 32)


def _choices(current, private, scene):
    owned = _owned(current)
    san = ((current.get('module') or {}).get('san') or {}).get('sanity', 0)
    if scene == 'scene_ro2_bossb1_enter':
        return ['choice_ro2_bossb1_1', 'choice_ro2_bossb1_2', 'choice_ro2_bossb1_3']
    if scene == 'scene_ro2_bossb2_enter':
        if san < 20 or STUDY not in owned:
            return ['choice_ro2_bossb1_4']
        # Wiki gives four choices, with the garden always present. Preserve
        # this scene's first draw for repeats; no probabilities are invented.
        selected = _state(private).setdefault('heartOptions', [
            'choice_ro2_bossb2_6', *random.SystemRandom().sample(
                [f'choice_ro2_bossb2_{n}' for n in range(1, 6)], 3)])
        return list(selected)
    if scene == 'scene_ro2_bossc2_enter':
        return ['choice_ro2_bossc2_1', 'choice_ro2_bossc2_2']
    if scene == 'scene_ro2_bossc3_enter':
        return [*(['choice_ro2_bossc3_1'] if san >= 90 else []),
                *(['choice_ro2_bossc3_2'] if san >= 50 else []), 'choice_ro2_bossc3_3']
    if scene == 'scene_ro3_scout_enter':
        return ['choice_ro3_scout_1', 'choice_ro3_scout_3', 'choice_ro3_scout_2']
    if scene == 'scene_ro3_story3_enter':
        return ['choice_ro3_story3_1', 'choice_ro3_story3_2']
    if scene == 'scene_ro3_ex1_enter':
        return [*(['choice_ro3_ex1_1'] if INVITE in owned else []), 'choice_ro3_ex1_2']
    return None


def open_node(current, detail, private, node):
    if current.get('game', {}).get('theme') not in THEMES:
        return False
    cursor = current['player']['cursor']
    state = _state(private)
    scene = state.get('events', {}).get(f"{cursor['zone']}/{_key(node)}")
    # Invitation bought on this same floor must enable a later natural
    # encounter without regenerating the old map or replacing a visited node.
    if (not scene and current['game']['theme'] == 'rogue_3' and node.get('type') == 32
            and INVITE in _owned(current) and FLUID not in _owned(current)
            and not state.get('sandBattle') and not str(current['map']['zones'][str(cursor['zone'])].get('id', '')).startswith('zone_s_')):
        scene = 'scene_ro3_ex1_enter'
    if not scene:
        return False
    if scene == 'scene_ro3_ex1_enter' and (
            FLUID in _owned(current) or (state.get('sandBattle') or {}).get('won')):
        # A later pre-generated Changes node must not replay the completed
        # challenge or manufacture another fluid reward in this same run.
        return False
    if scene == 'scene_ro3_story3_enter':
        pair = state.get('roadPair') or {}
        if (pair.get('zone') != cursor['zone'] or pair.get('cage') != _key(node)
                or pair.get('won') is not True or ROAD not in _owned(current)):
            raise ValueError('请先沿路网完成紧急作战，不能跳过囚笼的前置')
    choices = _choices(current, private, scene)
    if choices is None:
        return False
    _scene(current, detail, private, scene, choices)
    return True


def handles(current, private):
    pending = current.get('player', {}).get('pending') or []
    if current.get('game', {}).get('theme') not in THEMES or not pending or pending[0].get('type') != 'SCENE':
        return False
    return ((pending[0].get('content') or {}).get('scene') or {}).get('id') == (private.get(_STATE) or {}).get('scene')


def mutation_pool(current, detail):
    game = current['game']
    mode = game.get('mode')
    grade = int(game.get('modeGrade', 0) or 0)
    if mode == 'NORMAL' and grade >= 17:
        numbers = range(13, 19)
    elif (mode == 'NORMAL' and grade == 16) or 'rogue_2_relic_fight_159' in _owned(current):
        numbers = range(9, 13)
    else:
        numbers = range(1, 5)
    definitions = detail.get('charBuffData') or {}
    return [key for key in (f'rogue_2_mutation_{number}' for number in numbers)
            if definitions.get(key, {}).get('buffType') == 'MUTATION']


def run_mutation_id(current, detail, private=None, *, rng=None):
    """Return the single fixed mutation ID for the entire Mizuki run."""
    candidates = mutation_pool(current, detail)
    if not candidates:
        return None
    state = _state(private) if isinstance(private, dict) else None
    mutation = state.get('mutationId') if state is not None else None
    if mutation not in candidates:
        chars = (current.get('troop') or {}).get('chars') or {}
        existing = sorted({buff for char in chars.values() if isinstance(char, dict)
                           for buff in (char.get('charBuff') or []) if buff in candidates})
        mutation = existing[0] if existing else (rng or random.SystemRandom()).choice(candidates)
        if state is not None:
            state['mutationId'] = mutation
    return mutation


def mutation_blockers(detail):
    return {key for key, row in detail['charBuffData'].items()
            if row.get('buffType') in ('MUTATION', 'EVOLUTION')}


def cure_mutation(char, detail):
    buffs = char.get('charBuff') or []
    definitions = detail['charBuffData']
    remaining = [buff for buff in buffs if definitions.get(buff, {}).get('buffType') != 'MUTATION']
    if remaining == buffs:
        return False
    char['charBuff'] = remaining
    return True


def purify_options(current, detail):
    from .rogueclassicspecial import _char_candidates
    options = []
    for char in _char_candidates(current).values():
        candidate = deepcopy(char)
        if cure_mutation(candidate, detail):
            candidate.update(instId=len(options), troopInstId=char['instId'], population=0, isUpgrade=False)
            options.append(candidate)
    return options


def purify_selected(current, detail, ticket, option):
    if (ticket.get('state') != 1 or type(option) not in (int, str) or not str(option).isdigit()
            or int(option) >= len(ticket['list'])):
        raise ValueError('排异抑制选项无效')
    candidate = ticket['list'][int(option)]
    inst = str(candidate['troopInstId'])
    from .rogueclassicspecial import _char_candidates
    target = _char_candidates(current).get(inst)
    if not target or target['charId'] != candidate['charId'] or not cure_mutation(target, detail):
        raise ValueError('该目标不再适用排异抑制')
    ticket['result'] = deepcopy(target)
    return deepcopy(target)


def evolve(current, detail, item_id, count, *, rng=None):
    definitions = detail['charBuffData']
    evolution = 'rogue_2_mutation_19'
    kind = detail['items'][item_id]['type']
    if (current['game']['theme'] != 'rogue_2' or kind not in ('PILL', 'BIGPILL')
            or definitions.get(evolution, {}).get('buffType') != 'EVOLUTION'
            or type(count) is not int or count <= 0):
        raise ValueError('改良基因或进化定义无效')
    mutations = {key for key, row in definitions.items() if row['buffType'] == 'MUTATION'}
    chars = current['troop']['chars']
    eligible = sorted(key for key, char in chars.items()
                      if mutations.intersection(char.get('charBuff') or ())
                      and evolution not in char['charBuff'])
    if kind == 'PILL':
        eligible = (rng or random.SystemRandom()).sample(eligible, min(count, len(eligible)))
    for key in eligible:
        char = chars[key]
        char['charBuff'] = [buff for buff in char['charBuff'] if buff not in mutations] + [evolution]
    return eligible


def apply_immediate_mutation(current, detail, count=1, *, private=None, rng=None):
    """Assign one native mutation per previously unaffected recruited operator.

    The run uses one mutation family. Existing mutation/evolution buffs are
    never stacked or replaced by a second independent infection. Uniform
    family and recipient choice is the explicit offline selection policy.
    """
    if current.get('game', {}).get('theme') != 'rogue_2':
        raise ValueError('排异反应只适用于水月与深蓝之树')
    if type(count) is not int or not 0 <= count <= 999:
        raise ValueError('排异反应数量无效')
    rng = rng or random.SystemRandom()
    candidates = mutation_pool(current, detail)
    blocked = mutation_blockers(detail)
    chars = current.get('troop', {}).get('chars') or {}
    if any(not isinstance(c.get('charBuff', []), list)
           or any(not isinstance(b, str) for b in c.get('charBuff', []))
           for c in chars.values()):
        raise ValueError('干员排异反应字段无效，未更改干员')
    if not candidates:
        raise ValueError('当前主题表没有可用的排异反应定义')
    mutation = run_mutation_id(current, detail, private, rng=rng)
    eligible = sorted(k for k, c in chars.items()
                      if c.get('charId') and not blocked.intersection(c.get('charBuff', [])))
    chosen = rng.sample(eligible, min(count, len(eligible)))
    for key in chosen:
        chars[key]['charBuff'] = [*chars[key].get('charBuff', []), mutation]
    if isinstance(private, dict):
        state = _state(private)
        state['mutationId'] = mutation
        state.setdefault('mutatedChars', []).extend(k for k in chosen if k not in state.get('mutatedChars', []))
    return {'id': mutation, 'chars': chosen}


def _grant(current, detail, private, item, now, rng):
    from .rogueengine import add_relic
    if item in _owned(current):
        return
    definition = detail['relics'][item]
    immediate = [b for b in definition.get('buffs', []) if b.get('key') == 'immediate_mutation']
    if not immediate:
        add_relic(current, detail, item, now, rng=rng)
        return
    # Dedicated acquisition owner handles this real immediate opcode; all
    # other immediate costs still pass through the existing scalar engine.
    clean = {**definition, 'buffs': [b for b in definition.get('buffs', []) if b.get('key') != 'immediate_mutation']}
    local = {**detail, 'relics': {**detail['relics'], item: clean}}
    add_relic(current, local, item, now, rng=rng)
    for buff in immediate:
        values = {b['key']: b.get('value') for b in buff.get('blackboard', [])}
        amount = values.get('count')
        if type(amount) not in (int, float) or not float(amount).is_integer():
            raise ValueError('即时排异反应数量缺少原生定义')
        apply_immediate_mutation(current, detail, int(amount), private=private, rng=rng)


def _select(current, detail, private, choice, now, rng):
    if not handles(current, private):
        return None
    state = _state(private)
    scene = current['player']['pending'][0]['content']['scene']
    if scene.get('choices', {}).get(choice) is not True:
        raise ValueError('该选项不属于当前结局事件')
    scene_id = scene['id']
    prop = current['player']['property']
    if choice in ('choice_leave', 'choice_ro2_bossb1_4', 'choice_ro2_bossb2_8'):
        current['player']['pending'].pop(0)
        state.pop('scene', None)
        return 'advance'
    next_choices = ['choice_leave']
    item = None
    if scene_id == 'scene_ro2_bossb1_enter':
        if not _unlocked(current, private, 'ro2_ending_2'):
            raise ValueError('尚未完成静谧时代，未解锁开端')
        if choice == 'choice_ro2_bossb1_1':
            item = STUDY
        elif choice == 'choice_ro2_bossb1_3':
            item = MEMORY
        elif choice == 'choice_ro2_bossb1_2':
            prop['population']['max'] += 3
        else:
            raise ValueError('开端选项无效')
    elif scene_id == 'scene_ro2_bossb2_enter' and choice == 'choice_ro2_bossb2_6':
        if STUDY not in _owned(current) or current['module']['san']['sanity'] < 20:
            raise ValueError('主教的研究与至少20灯火是深蓝之心的前置')
        item = HEART
        next_choices = ['choice_ro2_bossb2_8']
    elif scene_id == 'scene_ro2_bossb2_enter' and choice in (
            'choice_ro2_bossb2_1', 'choice_ro2_bossb2_2', 'choice_ro2_bossb2_3',
            'choice_ro2_bossb2_4', 'choice_ro2_bossb2_5'):
        if STUDY not in _owned(current) or current['module']['san']['sanity'] < 20:
            raise ValueError('灯火不足20，不能搜寻补给')
        if choice == 'choice_ro2_bossb2_2':
            from .roguerewards import relic_pool
            pool = relic_pool(current, detail)
            if not pool:
                raise ValueError('搜寻科研区缺少可获得的收藏品')
            item = rng.choice(pool)
        current['module']['san']['sanity'] -= 20
        if choice == 'choice_ro2_bossb2_1':
            prop['population']['max'] += 5
        elif choice == 'choice_ro2_bossb2_3':
            prop['gold'] += 13
        elif choice == 'choice_ro2_bossb2_4':
            current['module']['dice']['count'] += 5
        elif choice == 'choice_ro2_bossb2_5':
            prop['hp']['max'] += 6
            prop['hp']['current'] += 6
    elif scene_id == 'scene_ro2_bossc2_enter' and MEMORY in _owned(current):
        if choice == 'choice_ro2_bossc2_1':
            from .rogueimmediate import grant_scalar
            from .mailcore import load_roguelike_topic
            grant_scalar(current, detail, 'rogue_2_san', 30, load_roguelike_topic()['modules']['rogue_2'])
        elif choice == 'choice_ro2_bossc2_2':
            item = TREE
        else:
            raise ValueError('深蓝仪式选项无效')
    elif scene_id == 'scene_ro2_bossc3_enter' and MEMORY in _owned(current):
        ids = {'choice_ro2_bossc3_1': (RESOLUTIONS[0], 90),
               'choice_ro2_bossc3_2': (RESOLUTIONS[1], 50),
               'choice_ro2_bossc3_3': (RESOLUTIONS[2], 0)}
        if choice not in ids or current['module']['san']['sanity'] < ids[choice][1]:
            raise ValueError('灯火不足，不能选择该升华结果')
        # Table-backed replacement: there must only be one chosen resolution.
        for key in list(current['inventory']['relic']):
            if current['inventory']['relic'][key].get('id') in RESOLUTIONS:
                del current['inventory']['relic'][key]
        item = ids[choice][0]
    elif scene_id == 'scene_ro3_scout_enter':
        if choice == 'choice_ro3_scout_1':
            from .rogueclassicspecial import start_expedition_selector
            ending_relic = (ROAD if _unlocked(current, private, 'ro3_ending_2') and ROAD not in _owned(current) else None)
            start_expedition_selector(current, detail, private, choice, ending_relic=ending_relic)
            return 'stay'
        if choice == 'choice_ro3_scout_3':
            if not _unlocked(current, private, 'ro3_ending_2'):
                raise ValueError('尚未完成直至冬夜降临，不能取得路网')
            item = ROAD
            state['roadDueZone'] = current['player']['cursor']['zone'] + 1
        elif choice == 'choice_ro3_scout_2':
            prop['population']['max'] += 2
        else:
            raise ValueError('先行一步选项无效')
    elif scene_id == 'scene_ro3_story3_enter':
        pair = state.get('roadPair') or {}
        if pair.get('won') is not True or ROAD not in _owned(current):
            raise ValueError('路网紧急作战尚未完成')
        if choice == 'choice_ro3_story3_1':
            item = GIFT
        elif choice == 'choice_ro3_story3_2':
            from .roguechaos import change
            from .mailcore import load_roguelike_topic
            change(current, load_roguelike_topic()['modules']['rogue_3'], -3, rng=rng)
            state['roadMissed'] = True
        else:
            raise ValueError('悲观者囚笼选项无效')
    elif scene_id == 'scene_ro3_ex1_enter':
        if choice == 'choice_ro3_ex1_1':
            if (INVITE not in _owned(current) or FLUID in _owned(current)
                    or (state.get('sandBattle') or {}).get('won')):
                raise ValueError('缺少视界邀约')
            next_choices = ['choice_ro3_ex1_3']
        elif choice != 'choice_ro3_ex1_2':
            raise ValueError('变化选项无效')
    elif scene_id == 'scene_ro3_ex1_1' and choice == 'choice_ro3_ex1_3':
        if INVITE not in _owned(current) or SAND not in detail['stages']:
            raise ValueError('黄沙幻境缺少真实关卡或视界邀约')
        key, node = _node(current)
        if node is None:
            raise ValueError('黄沙幻境必须从当前真实事件节点进入')
        state['sandBattle'] = {'zone': current['player']['cursor']['zone'], 'node': key,
                                'stage': SAND, 'won': False, 'originalType': node['type']}
        node.update(type=1, stage=SAND)
        state.pop('scene', None)
        from .roguebattle import _prepare_battle_node
        _prepare_battle_node(current, detail, private, key, node, stage_id=SAND)
        return 'battle'
    else:
        raise ValueError('该结局事件与前置不匹配')
    if item:
        _grant(current, detail, private, item, now, rng)
        state.setdefault('acquired', {})[item] = {'zone': current['player']['cursor']['zone'], 'choice': choice}
    next_scene = detail['choices'][choice].get('nextSceneId')
    if not next_scene:
        current['player']['pending'].pop(0)
        state.pop('scene', None)
        return 'advance'
    _scene(current, detail, private, next_scene, next_choices)
    return 'stay'


def select_choice(current, detail, private, choice, *, now, rng=None):
    """Stage the full choice so malformed costs/definitions cannot part-pay."""
    staged, staged_private = deepcopy(current), deepcopy(private)
    outcome = _select(staged, detail, staged_private, choice, now, rng or random.SystemRandom())
    if outcome is not None:
        current.clear()
        current.update(staged)
        private.clear()
        private.update(staged_private)
    return outcome


def on_battle(current, detail, private, *, node_key, stage_id, success, stats, now):
    if current.get('game', {}).get('theme') not in THEMES:
        return
    state = _state(private)
    zone = current['player']['cursor']['zone']
    pair = state.get('roadPair') or {}
    if (pair.get('zone'), pair.get('battle'), pair.get('stage')) == (zone, node_key, stage_id):
        pair['won'] = success is True
    sand = state.get('sandBattle') or {}
    if (sand.get('zone'), sand.get('node'), sand.get('stage')) == (zone, node_key, stage_id):
        sand['won'] = success is True
        sand['rewardReady'] = success is True


def append_battle_rewards(current, detail, private, active, rewards):
    """Call once when constructing the persisted true battle reward page."""
    sand = (private.get(_STATE) or {}).get('sandBattle') or {}
    if (current.get('game', {}).get('theme') != 'rogue_3' or sand.get('won') is not True
            or FLUID in _owned(current)
            or (sand.get('zone'), sand.get('node'), sand.get('stage'))
               != (active.get('zone'), active.get('node'), active.get('stageId'))):
        return False
    if any(any(item.get('id') == FLUID for item in r.get('items', [])) for r in rewards):
        return False
    if sand.get('rewardAdded'):
        return False
    if FLUID not in detail.get('relics', {}):
        raise ValueError('黄沙幻境战后缺少维度流质定义')
    from .roguerewards import next_reward_index
    rewards.append({'index': next_reward_index(rewards), 'items': [{'sub': 0, 'id': FLUID, 'count': 1}],
                    'done': False, 'exDrop': True, 'exDropSrc': 'TREASURE'})
    sand['rewardAdded'] = True
    return True


def shop_goods(current, detail, private, goods):
    """New ordinary shop only: one genuine 1-gold invitation after a clear.

    Guaranteed listing is an explicit offline policy replacing unpublished
    high occurrence probability. Existing/sold inventories are never repaired.
    """
    if (current.get('game', {}).get('theme') != 'rogue_3'
            or not (_progress(private, 'rogue_3') or (private.get(_STATE) or {}).get('anyClearUnlocked'))
            or INVITE in _owned(current)
            or FLUID in _owned(current) or any(g.get('itemId') == INVITE for g in goods)):
        return goods
    if INVITE not in detail.get('relics', {}):
        raise ValueError('视界邀约缺少真实收藏品定义')
    from .roguechaos import shop_price
    result = deepcopy(goods)
    price = shop_price(current, 1, standard_price=1)
    result.append({'index': str(max((int(g['index']) for g in result), default=-1) + 1),
                   'itemId': INVITE, 'count': 1, 'priceId': detail['gameConst']['goldItemId'],
                   'priceCount': price, 'origCost': 1,
                   'displayPriceChg': price != 1, 'ban': 0})
    return result


def extension_target(current):
    owned = _owned(current)
    theme = current.get('game', {}).get('theme')
    if theme == 'rogue_2':
        if set(RESOLUTIONS) & owned:
            return 6, 'ro2_b_7'
        if HEART in owned:
            return 6, 'ro2_b_6'
    if theme == 'rogue_3':
        hard = current['game'].get('modeGrade', 0) >= 12
        if FLUID in owned:
            return 7, 'ro3_b_7_b' if hard else 'ro3_b_7'
        if GIFT in owned:
            return 6, 'ro3_b_6_b' if hard else 'ro3_b_6'
    return None


def enter_extension(current, detail, private, rng):
    """Same evidenced terminal columns as old altendings, without recursion."""
    target = extension_target(current)
    if not target:
        return False
    zone, boss = target
    theme = current['game']['theme']
    if str(zone) in current['map']['zones']:
        raise ValueError('额外结局层已生成，未覆盖既有地图')
    if boss not in detail['stages'] or f'zone_{zone}' not in detail['zones']:
        raise ValueError('额外结局层缺少当前主题真实定义')
    types = ([[4096], [32768], [1], [32768], [4]] if zone == 7 else
             [[4096], [16], [1], [4]] if theme == 'rogue_2' else
             [[4096], [16, 512], [1, 1], [4]])
    normal = sorted(s for s in detail['stages'] if s.startswith(f'ro{theme[-1]}_n_6_'))
    if not normal:
        raise ValueError('额外结局层缺少真实普通作战')
    nodes = {}
    for x, column in enumerate(types):
        for y, kind in enumerate(column):
            node = {'pos': {'x': x, 'y': y}, 'type': kind,
                    'next': ([{'x': x + 1, 'y': n} for n in range(len(types[x + 1]))]
                             if x + 1 < len(types) else []), 'refresh': {'count': 0, 'cost': 0}}
            if kind in (1, 4):
                node['stage'] = boss if kind == 4 else rng.choice(normal)
            nodes[str(x * 100 + y)] = node
    current['map']['zones'][str(zone)] = {'id': f'zone_{zone}', 'nodes': nodes,
                                         'variation': [], 'zoneType': 'NORMAL'}
    private.setdefault('zoneLayouts', {})[str(zone)] = {'version': 'evidenced_ending_columns_v1',
        'entrance': '0', 'exit': str((len(types) - 1) * 100)}
    private.setdefault('cleared', {})[str(zone)] = []
    if zone == 7:
        # Existing paid reconstruction and final-step consumers own these.
        events = private.setdefault('altEndingRoute', {}).setdefault('events', {})
        events['7/100'], events['7/300'] = 'scene_ro3_ex2_enter', 'scene_ro3_ex3_enter'
    current['player']['cursor'] = {'zone': zone, 'position': None}
    current['player']['state'] = 'WAIT_MOVE'
    from .roguearea import apply_region_values
    apply_region_values(current, detail, private)
    return True
