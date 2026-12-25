"""V080 ordinary incidents. Scene rows do not contain outgoing choice IDs."""

import re

from . import roguechaos, roguecopper, roguerewards
from .rogueclassicrooms import _grant
from .rogueclassicspecial import _pending_scene


ENTRIES = {
    'rogue_3': {
        'res1': '12', 'res2': '12', 'res3': '12', 'res4': '123', 'res5': '123',
        'res2a': '123', 'res5a': '123', 'rec1': '123', 'rec2': '123',
        'relic1': '123', 'relic2': '13', 'spring': '1', 'height': '12',
        'pick1': '1234', 'pick2': '1234', 'normal1': '1', 'normal2': '123',
        'normal3': '123', 'bat1': '23', 'bat2': '23', 'bat3': '23', 'bat4': '23',
        'bat6': '23', 'bat7': '23',
    },
    'rogue_4': {
        'res1': '123', 'res2': '12', 'res3': '123', 'res4': '123', 'res5': '12',
        'rec1': '1234', 'rec2': '123', 'rec3': '12', 'pick1': '1234', 'spring': '12',
        'res6': '123', 'normal1': '123', 'normal2': '12', 'normal4': '12', 'normal5': '13',
        'normal7': '2', 'normal8': '24',
        'normal9': '23', 'normal11': '1234', 'normal12': '123',
    },
    'rogue_5': {
        'normal1': '1234', 'spring': '124', 'res1': '123', 'res3': '12', 'res4': '123',
        'relic1': '123', 'wait1': '12', 'ticket': '13', 'res6': '4', 'pick1': '123',
    },
}
FOLLOW = {'scene_ro3_res5_3': '456', 'scene_ro3_relic1_1': '456',
          'scene_ro4_normal1_1': '4', 'scene_ro4_normal1_2': '5', 'scene_ro4_normal5_1': '5'}
PASSIVE = {
    'ro3_res5_2', 'ro3_res5_3', 'ro3_res5_6', 'ro3_res2a_3', 'ro3_rec1_3', 'ro3_rec2_1',
    'ro3_pick1_2', 'ro3_pick2_4', 'ro3_normal2_3', 'ro3_bat1_3', 'ro3_bat2_3', 'ro3_relic1_6',
    'ro3_bat3_3', 'ro3_bat4_3', 'ro3_bat7_3', 'ro4_res3_3', 'ro4_res4_3', 'ro4_rec1_4',
    'ro4_rec2_2', 'ro4_normal1_3', 'ro4_normal2_2', 'ro4_normal5_3', 'ro4_normal5_5',
    'ro5_normal1_3', 'ro5_spring_2',
    'ro5_res3_2', 'ro5_wait1_2', 'ro5_pick1_2',
}
RESOURCES = {
    '源石锭': 'gold', '希望': 'population', '目标生命': 'hp', '目标生命上限': 'hpmax',
    '护盾': 'shield', '抗干扰指数': 'vision', '坍缩值': 'chaos', '票券': 'divinationkit',
    '构想': 'IDEA', '遗愿': 'WISH', '灵感': 'INSPIRATION', '烛火': 'sky',
}


def menus(theme):
    prefix = 'ro' + theme[-1] + '_'
    return {'scene_' + prefix + name + '_enter': ids(prefix + name, numbers)
            for name, numbers in ENTRIES[theme].items()}


def ids(stem, numbers):
    return ['choice_' + stem + '_' + number for number in numbers]


def phantom_route(current, detail, private, user, ordinary, rng, source):
    from .roguephantom import eligible_incidents
    routes = {sid: choices for sid, choices in source.items()
              if sid.startswith(('scene_side', 'scene_hidden', 'scene_writer'))
              and sid in detail['choiceScenes'] and choices
              and all(cid in detail['choices'] and cid.startswith('choice_' + sid[6:-6] + '_') for cid in choices)}
    eligible = eligible_incidents(current, private, routes, user)
    if eligible:
        slots = len(eligible_incidents(current, private, ordinary, user))
        selected = rng.choice([None] * slots + eligible)
        if selected:
            return {selected: routes[selected]}
    return None


def plain(text):
    return re.sub(r'<[^>]+>', '', text or '').replace('目标生命值', '目标生命').replace('护盾值', '护盾')


def water_cost_rule(detail, cid, rule):
    """Resolve deterministic prices without drawing any reward at menu time."""
    if cid == 'choice_ro2_king_3':
        return dict(rule, m_lose={'dice': {'count': 1}})
    if cid in ('choice_ro2_trade4_2', 'choice_ro2_trade4_3'):
        text = plain(detail['choices'][cid]['description'])
        return dict(rule, lose={'gold': int(re.match(r'消耗(\d+)源石锭', text)[1])})
    return rule


def water_rule(detail, cid, rule, rng):
    rule = water_cost_rule(detail, cid, rule)
    text = plain(detail['choices'][cid]['description'])
    if cid == 'choice_ro2_grace_1':
        return dict(rule, get='rogue_2_relic_')
    if cid == 'choice_ro2_grace_2':
        return dict(rule, get=None)
    if cid in ('choice_ro2_recruit1_1', 'choice_ro2_recruit2_1', 'choice_ro2_8_7'):
        return dict(rule, get=rng.choice(pool_for_double(detail)))
    if cid == 'choice_ro2_8_3' and rng.randrange(100) >= 50:
        return dict(rule, choices=['choice_ro2_8_8'])
    if cid in ('choice_ro2_9_3', 'choice_ro2_9_6'):
        return dict(rule, choices=['choice_ro2_9_13'])
    if cid.startswith('choice_ro2_trade4_') and '源石锭' in text:
        follow = [*rule['choices'], 'choice_leave']
        if cid.endswith('_1'):
            return dict(rule, get={'gold': int(re.fullmatch(r'获得(\d+)源石锭', text)[1])}, choices=follow)
        chance, gain = map(int, re.fullmatch(r'消耗\d+源石锭，有(\d+)%概率获得(\d+)源石锭', text).groups())
        return dict(rule, get={'gold': gain} if rng.randrange(100) < chance else None,
                    choices=follow)
    return rule


def pool_for_double(detail):
    return sorted(key for key in detail['recruitTickets'] if re.fullmatch(r'rogue_\d_recruit_ticket_double_\d+', key))


def parse(detail, cid):
    row = detail['choices'][cid]
    text = plain(row['description'] or row['title'])
    item = row['displayData']['itemId']
    if row['type'] == 'BATTLE' or '战斗' in text or '战斗' in (row['title'] or ''):
        raise ValueError('未映射事件战斗: ' + cid)
    if text in ('离开', '就此离开', '无事发生', '什么都不做', '多一事不如少一事') or cid[7:] in PASSIVE:
        return []
    effects = []
    limit = re.search(r'抗干扰指数大于(\d+)', plain(row['lockedCoverDesc']))
    if limit:
        effects.append(('vision_min', int(limit[1]) + 1))
    text = text.replace('下次进入岁兽残识时，额外', '').replace('及等量上限', '').replace('当前目标生命', '目标生命')
    for part in re.split(r'，|并回复|和(?=\d)|与(?=鲍老板|死仇葬送者)', text):
        match = re.fullmatch(r'(获得|消耗|提升|降低|回复)?(\d+|所有|一半|一)?[缕件]?(.*)', part)
        verb, number, resource = match.groups()
        count = int(number) if number and number.isdigit() else 1
        if resource + str(number) in ('源石锭所有', '源石锭一半', '目标生命所有'):
            effects.append((resource + number, 1))
        elif resource in RESOURCES and (number or resource == '遗愿'):
            effects.append((RESOURCES[resource], -count if verb in ('消耗', '降低') else count))
        elif resource in ('随机收藏品', '收藏品', '随机小玩意', '随机的小玩意', '珍贵的收藏品', '较为稀有的收藏品'):
            effects.append((item or ('rare' if '珍贵' in resource or '稀有' in resource else 'relic'), count))
        elif part == '获得一个随机密文板':
            effects.append(('totem', 1))
        elif part == '获得一个较为稀有的密文板':
            effects.append(('rare_totem', 1))
        elif part == '负荷临界点+5':
            effects.append(('max_weight', 5))
        elif resource == '死斗':
            effects.append(('rogue_4_fragment_F_26', count))
        elif part == '死仇葬送者':
            effects.append(('rogue_4_relic_fight_29', 1))
        elif part == '失去无话可说':
            effects.append(('rogue_4_fragment_D_16', -1))
        elif part == '获得并替换通宝':
            effects.append(('copper', 1))
        elif part == '招募券留存数量+1':
            effects.append(('stash', 1))
        elif part in ('招募一名干员', '招募任意一名干员', '招募一名随机职业的干员', '招募一名干员（从随机2个职业中选择）'):
            effects.append(('double' if '2个' in part else 'class' if '随机职业' in part else 'all', 1))
        elif part in ('获得进阶券', '进阶任意2名干员'):
            effects.append((item, 2 if '2名' in part else 1))
        elif part in ('仅有1目标生命', '抗干扰指数为0', '队伍中招募了电弧'):
            effects.append((part, 1))
        elif part.startswith(('持有', '失去')) or part == '鲍老板的凭证':
            name = part if part == '鲍老板的凭证' else part[2:]
            relic, = [key for key in detail['relics'] if detail['items'][key]['name'] == name]
            effects.append((relic, 0 if part.startswith('持有') else -1 if part.startswith('失去') else 1))
        else:
            raise ValueError(f'未识别事件效果 {cid}: {part}')
    return effects


def pool(current, detail, config, private, kind):
    if kind in ('relic', 'rare'):
        items = roguerewards.relic_pool(current, detail, unlocked_ids=roguerewards.unlocked_relic_ids(private))
        return [key for key in items if kind != 'rare' or detail['items'][key]['rarity'] in ('RARE', 'SUPER_RARE')]
    if kind in ('totem', 'rare_totem'):
        return sorted(key for key, row in config['totemBuff']['totemBuffDatas'].items()
                      if row['combineGroupName'] == 'normal' and key in detail['items']
                      and (kind == 'totem' or detail['items'][key]['rarity'] in ('RARE', 'SUPER_RARE')))
    if kind == 'copper':
        supported = set(roguecopper._pool(detail, config))
        return sorted(key for key, coin in config['copper']['changeCopperMap'].items() if coin in supported)
    if kind == 'class':
        return roguerewards.class_ticket_pool(current, detail)
    if kind == 'double':
        return pool_for_double(detail)
    if kind == 'all':
        return [current['game']['theme'] + '_recruit_ticket_all']
    if kind in ('IDEA', 'WISH', 'INSPIRATION'):
        return sorted(key for key, row in config['fragment']['fragmentData'].items() if row['type'] == kind)
    return None


def plan(current, detail, config, private, cid, rng=None, *, prices=None):
    prop, module = current['player']['property'], current['module']
    hp, hope = prop['hp'], prop['population']
    vision = (module.get('vision') or {}).get('value', 0)
    owned = {row['id'] for row in current['inventory']['relic'].values() if not row.get('used')}
    operations = []
    for kind, count in parse(detail, cid):
        if kind in ('源石锭所有', '源石锭一半'):
            count = -prop['gold'] if kind == '源石锭所有' else -((prop['gold'] + 1) // 2)
            kind = 'gold'
            if not count:
                return None
        if kind == '目标生命所有':
            kind, count = 'hp', hp['max']
        if kind in ('vision_min', '抗干扰指数为0', '仅有1目标生命', '队伍中招募了电弧'):
            if ((kind == 'vision_min' and vision < count) or (kind == '抗干扰指数为0' and vision != 0)
                    or (kind == '仅有1目标生命' and hp['current'] != 1)
                    or (kind == '队伍中招募了电弧' and not any(
                        char['charId'] == 'char_4195_radian' for char in current['troop']['chars'].values()))):
                return None
            continue
        if kind in detail['relics']:
            if (kind in owned) != (count <= 0):
                return None
            if not count:
                continue
        if kind == 'rogue_4_fragment_D_16' and not any(
                row['id'] == kind and not row['used'] for row in module['fragment']['fragments'].values()):
            return None
        if count < 0 and kind in ('gold', 'population', 'hp', 'vision', 'IDEA'):
            if kind in ('gold', 'population') and roguechaos.rank(current, 1):
                # A priced choice must cost exactly what its enabled check used.
                # Older saves have no quote, so roll once on submission there.
                if prices is not None:
                    if kind not in prices:
                        prices[kind] = roguechaos.event_cost(current, kind, -count, rng=rng)
                    count = -prices[kind]
                elif rng is not None:
                    count = -roguechaos.event_cost(current, kind, -count, rng=rng)
            available = {'gold': prop['gold'], 'population': hope['max'] - hope['cost'],
                         'hp': hp['current'] - 1, 'vision': vision}
            if kind == 'IDEA':
                available[kind] = sum(not row['used'] and config['fragment']['fragmentData'][row['id']]['type'] == kind
                                      for row in module['fragment']['fragments'].values())
            if available[kind] < -count:
                return None
        if kind == 'hp' and count > 0 and hp['current'] >= hp['max'] and '上限' not in plain(detail['choices'][cid]['description']):
            return None
        from .roguereliceffects import overflow
        if (kind == 'vision' and count > 0 and vision >= config['vision']['moduleConsts']['maxVision']
                and not overflow(current, detail)):
            return None
        if kind == 'chaos' and count < 0 and not module['chaos']['value']:
            return None
        candidates = pool(current, detail, config, private, kind) if count > 0 else None
        if candidates is not None and (not candidates or (len(candidates) < count and
                detail['choices'][cid]['displayData']['itemId'] not in candidates)):
            return None
        operations.append((kind, count, candidates))
    return operations


def scene(current, detail, config, private, sid, choices, *, rng=None):
    prices = {cid: {} for cid in choices}
    actions = {cid: plan(current, detail, config, private, cid, rng, prices=prices[cid]) for cid in choices}
    enabled = {cid: ops is not None for cid, ops in actions.items()}
    if sid.endswith('_enter') and not any(ops or enabled[cid] and detail['choices'][cid]['nextSceneId'] in FOLLOW
                                           for cid, ops in actions.items()):
        return None
    if sid in ('scene_ro4_normal4_enter', 'scene_ro4_normal9_enter'):
        enabled['choice_leave'] = True
    if current['game']['theme'] == 'rogue_3':
        quoted = {cid: costs for cid, costs in prices.items() if costs}
        private.pop('incidentQuote', None)
        if quoted:
            private['incidentQuote'] = {'scene': sid, 'costs': quoted}
    return _pending_scene(detail, sid, enabled)


def select(current, detail, config, private, cid, now, rng, extra):
    from .roguesarkaz import spend_ideas
    from .roguetickets import grant_ticket
    theme = current['game']['theme']
    queue = current['player']['pending']
    sid = queue[0]['content']['scene']['id']
    stem = sid[6:].rsplit('_', 1)[0]
    if cid not in menus(theme).get(sid, ids(stem, FOLLOW.get(sid, ''))):
        raise ValueError('非当前不期而遇选项')
    quote = private.get('incidentQuote') or {}
    prices = quote['costs'].get(cid) if quote.get('scene') == sid else None
    actions = plan(current, detail, config, private, cid, rng, prices=prices)
    if actions is None:
        raise ValueError('事件资源不足或不满足前置条件')
    private.pop('incidentQuote', None)
    next_id = detail['choices'][cid]['nextSceneId']
    if next_id:
        queue[0] = (scene(current, detail, config, private, next_id, ids(stem, FOLLOW[next_id]), rng=rng)
                    if next_id in FOLLOW else _pending_scene(detail, next_id, {'choice_leave': True}))
    else:
        queue.pop(0)
    prop = current['player']['property']
    for kind, count, candidates in actions:
        if kind == 'chaos':
            amount = roguechaos.event_cost(current, 'chaos', count, rng=rng) if count > 0 else count
            roguechaos.change(current, config, amount, rng=rng)
        elif kind == 'shield':
            prop['shield'] += count
        elif kind == 'sky':
            state = private['copperRun']
            state['nextSkyAp'] = state.get('nextSkyAp', 0) + count
        elif kind == 'IDEA' and count < 0:
            spend_ideas(current, config, -count)
        elif kind == 'rogue_4_fragment_D_16':
            from .rogueending45 import _fragment_weights
            fragments = current['module']['fragment']['fragments']
            next(row for row in fragments.values() if row['id'] == kind and not row['used'])['used'] = True
            _fragment_weights(current, config)
        elif kind in detail['relics'] and count < 0:
            relic = next(row for row in current['inventory']['relic'].values() if row['id'] == kind and not row.get('used'))
            relic['used'] = True
        elif kind == 'copper':
            roguecopper.gain(current, detail, config, rng.choice(candidates), now=now, rng=rng, private=private)
            queue.insert(0, queue.pop())
        elif kind in ('class', 'all', 'double'):
            extra['_activateRecruitTicket'] = grant_ticket(current, detail, rng.choice(candidates), now)
        elif kind in detail['upgradeTickets']:
            for _ in range(count):
                grant_ticket(current, detail, kind, now, source='relic')
        elif candidates is not None:
            item = detail['choices'][cid]['displayData']['itemId']
            rewards = [item] * count if item in candidates else rng.sample(candidates, count)
            for reward in rewards:
                _grant(current, detail, config, reward, 1, now, rng, private)
        else:
            item = kind if kind in detail['items'] else theme + '_' + kind
            if kind == 'stash':
                item = 'rogue_5_stash_recruit_limit'
            _grant(current, detail, config, item, count, now, rng, private)
    return not queue
