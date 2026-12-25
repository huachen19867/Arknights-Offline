"""Signature gameplay systems for Mizuki (rogue_2) and Sami (rogue_3).

- rogue_2: floor-entry sanCheck DICE pending, /rlv2/diceChoice (scalar int
  diceRoll, remaining rerollCount, virtue/mutation commit), vertical key cost.
- rogue_3: floor-entry PREDICT pending + /rlv2/confirmPredict,
  /rlv2/chooseInitialExploreTool, vertical vision cost, PORTAL (8192) hidden
  zone_s_* enter & return lifecycle.
"""
from __future__ import annotations

from copy import deepcopy
import random


# ---------------------------------------------------------------------------
# rogue_2 (水月): sanCheck & /rlv2/diceChoice
# ---------------------------------------------------------------------------

def _san_dice_group(config, sanity):
    ranges = ((config or {}).get('sanCheck') or {}).get('sanRanges') or []
    ordered = sorted(ranges, key=lambda r: int(r.get('sanMax', 0)))
    for row in ordered:
        if sanity <= int(row.get('sanMax', 0)):
            return row.get('diceGroupId')
    return ordered[-1].get('diceGroupId') if ordered else 'rogue_2_dicegroup_1'


def _dice_face_count(current, config):
    dice_mod = (current.get('module') or {}).get('dice') or {}
    dice_id = dice_mod.get('id')
    defs = ((config or {}).get('dice') or {}).get('dice') or {}
    row = defs.get(dice_id) or (next(iter(defs.values())) if defs else {})
    return max(1, int(row.get('diceFaceCount') or 6))


def _resolve_dice_event(current, detail, config, group_id, roll, rng, private=None):
    raw_events = ((config or {}).get('dice') or {}).get('diceEvents') or {}
    events = list(raw_events.values()) if isinstance(raw_events, dict) else list(raw_events)
    group_rules = [r for r in events if isinstance(r, dict) and r.get('diceGroupId') == group_id]
    group_rules.sort(key=lambda r: int(r.get('dicePointMax', 99)))
    rule = next((r for r in group_rules if roll <= int(r.get('dicePointMax', 99))), None)
    if rule is None and group_rules:
        rule = group_rules[-1]
    if rule is None:
        return {
            'diceEventId': '',
            'diceRoll': int(roll),
            'mutation': None,
            'virtue': None,
        }, False

    show_type = rule.get('showType')
    mutation = None
    virtue = None
    if show_type in ('VIRTUE', 2):
        held = set((current.get('buff') or {}).get('squadBuff') or ())
        pool = sorted(k for k in (detail.get('squadBuffData') or {}) if k not in held)
        if not pool:
            pool = sorted((detail.get('squadBuffData') or {}).keys())
        if pool:
            virtue = [rng.choice(pool)]
    elif show_type in ('MUTATION', 1):
        from .rogueending23 import mutation_blockers, run_mutation_id
        mut_id = run_mutation_id(current, detail, private, rng=rng)
        blocked = mutation_blockers(detail)
        chars = (current.get('troop') or {}).get('chars') or {}
        eligible = sorted(cid for cid, char in chars.items() if isinstance(char, dict)
                          and not blocked.intersection(char.get('charBuff') or ()))
        need = 2 if rule.get('diceEventId') == 'rogue_2_diceEve_8' else 1
        if mut_id and eligible:
            picked_chars = rng.sample(eligible, min(need, len(eligible)))
            mutation = {'id': mut_id, 'chars': picked_chars}

    return {
        'diceEventId': rule['diceEventId'],
        'diceRoll': int(roll),
        'mutation': mutation,
        'virtue': virtue,
    }, bool(rule.get('canReroll'))


def start_san_check(current, detail, config, private, *, rng=None):
    """Push native DICE pending on entering Mizuki floor 2+."""
    if current.get('game', {}).get('theme') != 'rogue_2' or current['game'].get('mode') != 'NORMAL':
        return False
    san_mod = (current.get('module') or {}).get('san')
    if not isinstance(san_mod, dict):
        return False
    generator = rng or random.SystemRandom()
    sanity = int(san_mod.get('sanity', 100))
    group_id = _san_dice_group(config, sanity)
    faces = _dice_face_count(current, config)
    roll = generator.randint(1, faces)
    result, can_reroll = _resolve_dice_event(current, detail, config, group_id, roll, generator, private=private)
    private['activeDiceGroup'] = group_id
    current['player']['pending'].insert(0, {
        'type': 'DICE',
        'content': {
            'dice': {
                'result': result,
                'rerollCount': 1 if can_reroll else 0,
            }
        }
    })
    current['player']['state'] = 'PENDING'
    return True


def dice_choice(current, detail, config, private, body, *, rng=None, now=0):
    """Handle /rlv2/diceChoice with native scalar diceRoll and remaining rerollCount."""
    if current.get('game', {}).get('theme') != 'rogue_2':
        raise ValueError('掷骰选择仅适用于水月与深蓝之树')
    queue = current['player']['pending']
    if not queue or queue[0].get('type') != 'DICE':
        raise ValueError('当前没有待处理的掷骰事件')
    choice = body.get('choice')
    if type(choice) not in (int, str):
        raise ValueError('掷骰选择参数无效')
    dice_pending = queue[0].setdefault('content', {}).setdefault('dice', {})
    generator = rng or random.SystemRandom()

    if choice in (0, 'REROLL'):
        remaining = int(dice_pending.get('rerollCount') or 0)
        if remaining <= 0:
            raise ValueError('当前掷骰事件不可重投')
        dice_mod = (current.get('module') or {}).get('dice')
        if not isinstance(dice_mod, dict) or int(dice_mod.get('count') or 0) <= 0:
            raise ValueError('骰子次数不足，无法重投')
        dice_mod['count'] -= 1
        dice_pending['rerollCount'] = remaining - 1
        group_id = private.get('activeDiceGroup')
        if not group_id:
            sanity = int(((current.get('module') or {}).get('san') or {}).get('sanity', 100))
            group_id = _san_dice_group(config, sanity)
        faces = _dice_face_count(current, config)
        roll = generator.randint(1, faces)
        result, _ = _resolve_dice_event(current, detail, config, group_id, roll, generator, private=private)
        dice_pending['result'] = result
        return {}

    if choice in (1, 'LEAVE'):
        result = dice_pending.get('result') or {}
        virtues = result.get('virtue') or []
        if virtues:
            buff_block = current.setdefault('buff', {'tmpHP': 0, 'capsule': None, 'squadBuff': []})
            sb = buff_block.setdefault('squadBuff', [])
            for vid in virtues:
                if vid and vid not in sb:
                    sb.append(vid)
        mut = result.get('mutation')
        from .rogueending23 import mutation_blockers, mutation_pool
        if isinstance(mut, dict) and mut.get('id') in mutation_pool(current, detail):
            blocked = mutation_blockers(detail)
            chars = (current.get('troop') or {}).get('chars') or {}
            for cid in mut.get('chars') or []:
                ch = chars.get(str(cid))
                if isinstance(ch, dict):
                    cb = ch.setdefault('charBuff', [])
                    if not blocked.intersection(cb):
                        cb.append(mut['id'])
        # relic_grace_71: gain +5 sanity on dice roll completion.
        owned = {r.get('id') for r in (current.get('inventory', {}).get('relic') or {}).values()
                 if isinstance(r, dict) and not r.get('used')}
        if 'rogue_2_relic_grace_71' in owned and isinstance((current.get('module') or {}).get('san'), dict):
            from .rogueimmediate import grant_scalar
            grant_scalar(current, detail, 'rogue_2_san', 5, config)
        queue.pop(0)
        if 'waterWish' in private:
            from .rogueclassicrooms import resolve_wish
            resolve_wish(current, detail, config, private, result, now, generator)
        private.pop('activeDiceGroup', None)
        current['player']['state'] = 'PENDING' if queue else 'WAIT_MOVE'
        return {}

    raise ValueError('掷骰选择参数无效')


# ---------------------------------------------------------------------------
# Vertical movement cost for rogue_2 (key) and rogue_3 (vision)
# ---------------------------------------------------------------------------

def charge_vertical_move(current, detail, config, origin, destination, parent_node, *, rng=None):
    """Charge a locked classic route using the corresponding theme resource."""
    theme = current.get('game', {}).get('theme')
    if theme not in ('rogue_2', 'rogue_3', 'rogue_4', 'rogue_5') or not isinstance(origin, dict) or not isinstance(destination, dict):
        return 0
    is_vert = (origin.get('x') == destination.get('x')
               and abs(int(origin.get('y', 0)) - int(destination.get('y', 0))) == 1)
    edge = next((e for e in (parent_node.get('next') or [])
                 if e.get('x') == destination.get('x') and e.get('y') == destination.get('y')), None)
    if theme == 'rogue_4':
        if not is_vert or not edge or not edge.get('key'):
            return 0
        from .roguesarkaz import spend_ideas, vertical_cost
        cost = vertical_cost(current, detail)
        spend_ideas(current, config, cost)
        return cost
    if not is_vert and not (isinstance(edge, dict) and edge.get('key')):
        return 0
    base_cost = int((detail.get('gameConst') or {}).get('unlockRouteItemCount') or 1)
    delta = int((current.get('map') or {}).get('verticalCostDelta') or 0)
    cost = max(0, base_cost + delta)
    if cost == 0:
        return 0
    if theme == 'rogue_2':
        consumable = current.setdefault('inventory', {}).setdefault('consumable', {})
        have = int(consumable.get('rogue_2_key') or 0)
        if have < cost:
            raise ValueError('钥匙不足，无法进行纵向移动')
        consumable['rogue_2_key'] = have - cost
        return cost
    if theme == 'rogue_5':
        item_id = (detail.get('gameConst') or {}).get('unlockRouteItemId') or 'rogue_5_divinationkit'
        consumable = current.setdefault('inventory', {}).setdefault('consumable', {})
        have = int(consumable.get(item_id) or 0)
        if have < cost:
            raise ValueError('票券不足，无法进行纵向移动')
        consumable[item_id] = have - cost
        return cost
    vision = (current.get('module') or {}).get('vision')
    if not isinstance(vision, dict) or int(vision.get('value') or 0) < cost:
        raise ValueError('抗干扰指数不足，无法进行纵向移动')
    before = int(vision['value'])
    maximum = (((config or {}).get('vision') or {}).get('moduleConsts') or {}).get('maxVision')
    after = before - cost
    vision['value'] = after
    if type(maximum) is int:
        vision['isMax'] = after >= maximum
    from .roguechaos import on_vision_drop
    on_vision_drop(current, before, after, detail)
    # 指路藤偶 (rogue_3_relic_explore_3): 30% chance to refund 1 vision on vertical move.
    owned = {r.get('id') for r in (current.get('inventory', {}).get('relic') or {}).values()
             if isinstance(r, dict) and not r.get('used')}
    if 'rogue_3_relic_explore_3' in owned and (rng or random.SystemRandom()).random() < 0.3:
        from .rogueimmediate import grant_scalar
        grant_scalar(current, detail, 'rogue_3_vision', 1, config)
    from .roguereliceffects import sync
    sync(current, detail, config)
    return cost


# ---------------------------------------------------------------------------
# rogue_3 (萨米): PREDICT + /rlv2/confirmPredict, /rlv2/chooseInitialExploreTool,
# and PORTAL (8192 -> zone_s_*) enter/return
# ---------------------------------------------------------------------------

def trigger_sami_predict(current, detail, config, *, rng=None):
    """Set predictTotemId or chaos.predict and push native PREDICT pending on floor 2+."""
    if current.get('game', {}).get('theme') != 'rogue_3' or current['game'].get('mode') != 'NORMAL':
        return False
    chaos = (current.get('module') or {}).get('chaos')
    totem = (current.get('module') or {}).get('totem')
    if not isinstance(chaos, dict) or not isinstance(totem, dict):
        return False
    generator = rng or random.SystemRandom()
    # 生活至上分队 (band_12) always predicts totem (division=99); otherwise division=3.
    owned = {r.get('id') for r in (current.get('inventory', {}).get('relic') or {}).values()
             if isinstance(r, dict) and not r.get('used')}
    division = 99 if 'rogue_3_band_12' in owned else 3
    if int(chaos.get('level') or 0) < division:
        totems = sorted(
            tid for tid, row in (((config or {}).get('totemBuff') or {}).get('totemBuffDatas') or {}).items()
            if row.get('combineGroupName') == 'normal' and tid in (detail.get('items') or {}))
        if totems:
            totem['predictTotemId'] = generator.choice(totems)
            chaos['predict'] = ''
    else:
        from .roguechaos import predict as predict_chaos
        predicted = predict_chaos(current, config, rng=generator)
        if predicted:
            totem['predictTotemId'] = ''
    current['player']['pending'].insert(0, {'type': 'PREDICT', 'content': {}})
    current['player']['state'] = 'PENDING'
    return True


def confirm_predict(current):
    if current.get('game', {}).get('theme') != 'rogue_3':
        raise ValueError('远见确认仅适用于探索者的银凇止境')
    queue = current['player']['pending']
    if not queue or queue[0].get('type') != 'PREDICT':
        raise ValueError('当前没有待确认的远见预知')
    queue.pop(0)
    current['player']['state'] = 'PENDING' if queue else 'WAIT_MOVE'
    return {}


def choose_initial_explore_tool(current, detail, body, *, now=0):
    if current.get('game', {}).get('theme') != 'rogue_3':
        raise ValueError('当前主题不支持初始探索道具')
    queue = current['player']['pending']
    if not queue or queue[0].get('type') != 'GAME_INIT_EXPLORE_TOOL':
        raise ValueError('当前没有初始探索道具选择流程')
    items = (queue[0].get('content', {}).get('initExploreTool') or {}).get('items') or {}
    key = body.get('select')
    if not isinstance(key, str) or key not in items or items[key].get('id') not in detail['exploreTools']:
        raise ValueError('所选探索道具不存在')
    item_id = items[key]['id']
    tools = current['inventory'].setdefault('exploreTool', {})
    idx = 0
    while f'et_{idx}' in tools:
        idx += 1
    tools[f'et_{idx}'] = {'id': item_id, 'ts': now}
    queue.pop(0)
    current['player']['state'] = 'INIT' if queue else 'WAIT_MOVE'
    return {}


_PORTAL_TELEPORT_SUFFIXES = ('2', '7', '8', '9', '10', '11')


def open_sami_portal_node(current, detail, private, *, rng=None):
    """Open native scene_ro3_portal{z:02d}{layout}_enter on Sami PORTAL (8192)."""
    if current.get('game', {}).get('theme') != 'rogue_3':
        return False
    zone = int(current['player']['cursor']['zone'])
    clamped = max(2, min(6, zone))
    generator = rng or random.SystemRandom()
    scenes = detail.get('choiceScenes') or {}
    choices_table = detail.get('choices') or {}
    layouts = [lay for lay in ('01a', '01b', '01c', '01d', '01e', '02a', '02b', '02c', '03a', '03b', '03c')
               if f'scene_ro3_portal{clamped:02d}{lay}_enter' in scenes]
    if not layouts:
        return False
    layout = generator.choice(layouts)
    variant = generator.randint(1, 6)
    scene_id = f'scene_ro3_portal{clamped:02d}{layout}_enter'
    axe_choice = f'choice_ro3_portal{clamped:02d}{layout}_1'
    tp_choice = f'choice_ro3_portal{clamped:02d}{layout}_{_PORTAL_TELEPORT_SUFFIXES[variant - 1]}'
    vision_val = int(((current.get('module') or {}).get('vision') or {}).get('value') or 0)
    choice_map = {}
    if axe_choice in choices_table:
        choice_map[axe_choice] = True
    if tp_choice in choices_table:
        choice_map[tp_choice] = vision_val >= 1
    if not choice_map:
        return False
    from .roguebattle import _scene_content
    content = _scene_content(scene_id, list(choice_map.keys()), detail, current=current, rng=generator)
    content['scene']['choices'] = choice_map
    current['player']['pending'].insert(0, {'type': 'SCENE', 'content': content})
    current['player']['state'] = 'PENDING'
    private['samiPortalScene'] = {
        'scene': scene_id,
        'floor': clamped,
        'layout': layout,
        'variant': variant,
        'axeChoice': axe_choice,
        'tpChoice': tp_choice,
        'resultScene': f'scene_ro3_portal{clamped:02d}{layout}_1',
    }
    return True


def handles_sami_portal_scene(current, private):
    if current.get('game', {}).get('theme') != 'rogue_3':
        return False
    queue = current['player'].get('pending') or []
    meta = private.get('samiPortalScene')
    return bool(queue and queue[0].get('type') == 'SCENE' and isinstance(meta, dict)
                and queue[0]['content']['scene']['id'] == meta.get('scene'))


def select_sami_portal_choice(current, detail, config, private, choice, *, now=0, rng=None):
    """Resolve axe vs teleport choice in a Sami PORTAL (8192) scene."""
    meta = private.get('samiPortalScene')
    if not isinstance(meta, dict):
        return None
    scene = current['player']['pending'][0]['content']['scene']
    if scene.get('choices', {}).get(choice) is not True:
        raise ValueError('该树篱之途选项不可选')
    generator = rng or random.SystemRandom()

    if choice == meta['axeChoice']:
        # Transition to axe trade result scene.
        res_scene = meta['resultScene']
        prefix = f"choice_ro3_portal{meta['floor']:02d}{meta['layout']}_"
        trades = [f'{prefix}{s}' for s in ('3', '4', '5', '6') if f'{prefix}{s}' in (detail.get('choices') or {})]
        picked = [generator.choice(trades)] if trades else ['choice_leave']
        from .roguebattle import _scene_content
        content = _scene_content(res_scene, picked, detail, current=current, rng=generator)
        current['player']['pending'][0] = {'type': 'SCENE', 'content': content}
        meta['scene'] = res_scene
        return 'stay'

    if choice == meta['tpChoice']:
        vision = (current.get('module') or {}).get('vision')
        if not isinstance(vision, dict) or int(vision.get('value') or 0) < 1:
            raise ValueError('抗干扰指数不足，无法进入深埋迷境')
        before = int(vision['value'])
        vision['value'] = before - 1
        maximum = (((config or {}).get('vision') or {}).get('moduleConsts') or {}).get('maxVision')
        if type(maximum) is int:
            vision['isMax'] = vision['value'] >= maximum
        from .roguechaos import on_vision_drop, on_secret_enter
        on_vision_drop(current, before, vision['value'], detail)

        origin = deepcopy(current['player']['cursor'])
        host_zone = int(origin['zone'])
        portal_idx = 100 + host_zone
        zone_id = f"zone_s_{meta['floor']}_{meta['layout'].lstrip('0')}_{meta['variant']}"
        if zone_id not in (detail.get('zones') or {}):
            zone_id = next((z for z in (detail.get('gameConst') or {}).get('portalZones') or ()
                            if z.startswith(f"zone_s_{meta['floor']}_")), zone_id)

        normal = sorted(s for s in detail.get('stages', {}) if s.startswith(f'ro3_n_{host_zone}_'))
        elite = sorted(s for s in detail.get('stages', {}) if s.startswith(f'ro3_e_{host_zone}_'))
        nodes = {
            '0': {'pos': {'x': 0, 'y': 0}, 'next': [{'x': 1, 'y': 0}, {'x': 1, 'y': 1}],
                  'type': 1, 'stage': generator.choice(normal) if normal else None,
                  'refresh': {'count': 0, 'cost': 0}},
            '100': {'pos': {'x': 1, 'y': 0}, 'next': [{'x': 2, 'y': 0}],
                    'type': 2 if elite else 1,
                    'stage': generator.choice(elite or normal) if (elite or normal) else None,
                    'refresh': {'count': 0, 'cost': 0}},
            '101': {'pos': {'x': 1, 'y': 1}, 'next': [{'x': 2, 'y': 0}],
                    'type': 512, 'refresh': {'count': 0, 'cost': 0}},
            '200': {'pos': {'x': 2, 'y': 0}, 'next': [],
                    'type': 4096, 'refresh': {'count': 0, 'cost': 0}},
        }
        current['map']['zones'][str(portal_idx)] = {
            'id': zone_id, 'zoneType': 'SP', 'nodes': nodes, 'variation': []}
        private.setdefault('zoneLayouts', {})[str(portal_idx)] = {
            'version': 'sami_portal_v1', 'entrance': '0', 'exit': '200'}
        private.setdefault('cleared', {})[str(portal_idx)] = []
        private['portal'] = {'origin': origin, 'zoneIndex': portal_idx, 'theme': 'rogue_3', 'zoneId': zone_id}
        current['player']['cursor'] = {'zone': portal_idx, 'position': None}
        current['player']['pending'].pop(0)
        current['player']['state'] = 'WAIT_MOVE'
        private.pop('samiPortalScene', None)
        on_secret_enter(current, detail, config, private, f'{host_zone}/{portal_idx}/{now}', rng=generator)
        return 'entered'

    # Trade result or leave
    prop = current['player']['property']
    if choice.endswith('_3'):
        prop['gold'] += 2
    elif choice.endswith('_4'):
        prop['population']['max'] += 1
    elif choice.endswith('_5'):
        hp = prop['hp']
        hp['current'] = min(hp['max'], hp['current'] + 1) if hp.get('max', 0) > 0 else hp['current'] + 1
    elif choice.endswith('_6'):
        from .roguerewards import relic_pool, unlocked_relic_ids
        from .rogueengine import add_relic
        pool = relic_pool(current, detail, unlocked_ids=unlocked_relic_ids(private))
        if pool:
            add_relic(current, detail, generator.choice(pool), now, module_config=config, rng=generator)
    current['player']['pending'].pop(0)
    private.pop('samiPortalScene', None)
    return 'advance'


def leave_sami_portal_if_exit(current, private, key, is_exit):
    """Return to host floor cursor when exiting a Sami zone_s_* portal."""
    portal = private.get('portal')
    if (current.get('game', {}).get('theme') != 'rogue_3' or not isinstance(portal, dict)
            or portal.get('theme') != 'rogue_3' or not is_exit):
        return False
    if current['player']['cursor']['zone'] != portal.get('zoneIndex'):
        return False
    origin = deepcopy(portal['origin'])
    host_zone = str(origin['zone'])
    origin_pos = origin.get('position')
    if isinstance(origin_pos, dict):
        origin_key = str(origin_pos['x'] * 100 + origin_pos['y'])
        cleared = private.setdefault('cleared', {}).setdefault(host_zone, [])
        if origin_key not in cleared:
            cleared.append(origin_key)
    current['player']['cursor'] = origin
    current['player']['state'] = 'WAIT_MOVE'
    private.pop('portal', None)
    return True


_BATTLE_DICE_TRAPS = ('trap_067_dice', 'trap_088_dice2', 'trap_089_dice3')


def battle_dice_setup(current, detail, config=None, *, rng=None):
    """Build Mizuki (rogue_2) in-battle dice card buff, pre-rolled diceRoll list, and sanity."""
    if current.get('game', {}).get('theme') != 'rogue_2':
        return [], [], 0
    if config is None:
        from .mailcore import load_roguelike_topic
        config = load_roguelike_topic()['modules']['rogue_2']
    dice_mod = (current.get('module') or {}).get('dice') or {}
    san_val = int(((current.get('module') or {}).get('san') or {}).get('sanity') or 0)
    dice_id = dice_mod.get('id')
    dice_count = max(0, int(dice_mod.get('count') or 0))
    defs = ((config or {}).get('dice') or {}).get('dice') or {}
    dice_def = defs.get(dice_id) or (next(iter(defs.values())) if defs else {})
    face_count = max(1, int(dice_def.get('diceFaceCount') or 6))
    battle_dice_id = dice_def.get('battleDiceId') or 'rogue_2_dice_battle1'

    extra_battle_dice = 0
    for relic in (current.get('inventory', {}).get('relic') or {}).values():
        if not isinstance(relic, dict) or relic.get('used'):
            continue
        rdef = (detail.get('relics') or {}).get(relic.get('id')) or {}
        for buff in rdef.get('buffs') or []:
            if buff.get('key') == 'battle_dice_up':
                for row in buff.get('blackboard') or []:
                    if row.get('key') == 'count':
                        extra_battle_dice += int(row.get('value') or 0)

    buffs = []
    if dice_count > 0:
        bdef = (detail.get('relics') or {}).get(battle_dice_id) or {}
        for buff in bdef.get('buffs') or []:
            clone = deepcopy(buff)
            if clone.get('key') == 'misc_insert_token_card':
                for row in clone.get('blackboard') or []:
                    if row.get('key') == 'cnt':
                        base_cnt = max(1, int(row.get('value') or 1))
                        row['value'] = float(min(dice_count, base_cnt + extra_battle_dice))
            buffs.append(clone)

    generator = rng or random.SystemRandom()
    dice_roll = [generator.randint(1, face_count) for _ in range(max(20, dice_count + 4))]
    return buffs, dice_roll, san_val


def consume_battle_dice(current, detail, decoded):
    """Deduct Mizuki dice traps actually deployed during battle from module.dice.count."""
    if current.get('game', {}).get('theme') != 'rogue_2' or not isinstance(decoded, dict):
        return 0
    dice_mod = (current.get('module') or {}).get('dice')
    if not isinstance(dice_mod, dict):
        return 0
    stats = (decoded.get('battleData') or {}).get('stats') or {}
    used = 0
    for entry in stats.get('charList') or []:
        if not isinstance(entry, dict):
            continue
        if entry.get('charId') in _BATTLE_DICE_TRAPS:
            deploys = entry.get('deployList')
            used += len(deploys) if isinstance(deploys, list) and deploys else 1
    if used <= 0:
        return 0
    before = max(0, int(dice_mod.get('count') or 0))
    deducted = min(before, used)
    dice_mod['count'] = before - deducted
    if deducted > 0:
        # Trigger gain_on_dice_roll relics (e.g. rogue_2_relic_grace_71: +5 san per roll).
        from .rogueimmediate import grant_scalar
        for relic in (current.get('inventory', {}).get('relic') or {}).values():
            if not isinstance(relic, dict) or relic.get('used'):
                continue
            rdef = (detail.get('relics') or {}).get(relic.get('id')) or {}
            for buff in rdef.get('buffs') or []:
                if buff.get('key') != 'gain_on_dice_roll':
                    continue
                vals = {r['key']: r.get('valueStr') if r.get('valueStr') is not None else r.get('value')
                        for r in buff.get('blackboard') or []}
                if vals.get('id'):
                    grant_scalar(current, detail, vals['id'], int(vals.get('count') or 0) * deducted)
    return deducted
