from .rogueclassicspecial import _pending_scene
from .roguerewards import relic_pool, unlocked_relic_ids


def _owned(current):
    return {row['id'] for row in current['inventory']['relic'].values() if not row.get('used')}


def handles(current):
    theme = current['game']['theme']
    if theme not in ('rogue_2', 'rogue_3', 'rogue_4', 'rogue_5'):
        return False
    scene = current['player']['pending'][0]['content']['scene']['id']
    return scene.startswith(tuple(f'scene_ro{theme[-1]}_{kind}' for kind in ('rest', 'wish_', 'chest')))


def _menu(detail, stem, numbers, previews=None, suffix='enter'):
    choices = {f'choice_{stem}_{number}': True for number in numbers}
    choices['choice_leave'] = True
    rewards = {f'choice_{stem}_{number}': [{'type': 'ITEM', 'id': item}]
               for number, item in (previews or {}).items()}
    return _pending_scene(detail, f'scene_{stem}_{suffix}', choices, rewards)


def _badge(current):
    return next((entry for entry in current['module']['fragment']['fragments'].values()
                 if entry['id'] == 'rogue_4_fragment_D_09' and not entry.get('used')), None)


def _rest(current, detail, config, rng):
    theme = current['game']['theme']
    if theme == 'rogue_2':
        return _menu(detail, 'ro2_rest', range(1, 7))
    if theme == 'rogue_3':
        pool = sorted(key for key, row in config['totemBuff']['totemBuffDatas'].items()
                      if row.get('combineGroupName') == 'normal' and key in detail['items'])
        return _menu(detail, 'ro3_rest1', range(1, 7), {6: rng.choice(pool)})
    if theme == 'rogue_4':
        info = current['module']['nodeUpgrade']['nodeTypeInfoMap'].get('REST') or {}
        upgrades = info.get('upgradeList') or []
        temporary = info.get('tempUpgrade')
        variant = {'temp_update_2': 2, 'temp_update_3': 3}.get(temporary, 1)
        numbers = [5 if 'node_update_1' in upgrades else 1, 2, 3,
                   6 if 'node_update_4' in upgrades else 4,
                   8 if 'node_update_2' in upgrades else 7,
                   10 if 'node_update_3' in upgrades else 9]
        if temporary == 'temp_update_1':
            current['player']['property']['shield'] += 3
        if _badge(current):
            variant += 3
            numbers.append(11)
        if temporary == 'temp_update_3':
            numbers.append(12 if variant == 6 else 11)
        return _menu(detail, f'ro4_rest{variant}', numbers)
    numbers = [1, 3, 5, 6, 7, 11]
    if any(row.get('isDrawn') and config['copper']['copperData'][row['id']]['groupId'] == 'rogue_5_copper_R_01'
           for row in current['module']['copper']['bag'].values()):
        numbers.insert(1, 2)
    sky = _owned(current) & {'rogue_5_band_19', 'rogue_5_band_20', 'rogue_5_band_28'}
    if current['inventory'].get('stashedRecruit'):
        numbers.append(4)
        if sky:
            numbers.append(8)
    elif sky:
        numbers.append(9)
    return _menu(detail, 'ro5_rest1', numbers)


def _wish(current, detail, config, private, rng):
    theme = current['game']['theme']
    owned = _owned(current)
    stem = f'ro{theme[-1]}_chest'
    numbers = [1, 2]
    if theme == 'rogue_2':
        stem = 'ro2_wish'
        if 'rogue_2_relic_grace_51' in owned:
            numbers.append(3)
        numbers.extend(index - 11 for index in range(15, 19) if f'rogue_2_band_{index}' in owned)
    elif theme == 'rogue_3':
        if 'rogue_3_relic_legacy_60' in owned:
            numbers.append(3)
    elif theme == 'rogue_4':
        if 'rogue_4_relic_explore_5' in owned:
            numbers.append(3)
        if 'rogue_4_relic_legacy_55' in owned:
            numbers.append(4)
        if 'rogue_4_relic_explore_6' in owned:
            stem = 'ro4_chest2'
            numbers.append(6)
    elif 'rogue_5_relic_return_8' in owned:
        numbers.append(11)
    pool = relic_pool(current, detail, unlocked_ids=unlocked_relic_ids(private))
    previews = dict(zip(numbers, rng.sample(pool, min(len(pool), len(numbers)))))
    offered = list(previews)
    if stem == 'ro4_chest2' and previews:
        fragments = current['module']['fragment']['fragments'].values()
        if sum(not row.get('used') and config['fragment']['fragmentData'][row['id']]['type'] == 'IDEA'
               for row in fragments) >= 3:
            offered.append(10)
    if theme == 'rogue_5' and len(previews) >= 2 and current['module']['copper']['bag']:
        offered.append(3)
    return _menu(detail, stem, offered, previews)


def open_room(current, detail, config, private, node_type, rng):
    if config is None:
        from .mailcore import load_roguelike_topic
        config = load_roguelike_topic()['modules'][current['game']['theme']]
    event = (_rest(current, detail, config, rng) if node_type == 16
             else _wish(current, detail, config, private, rng))
    current['player']['pending'].insert(0, event)
    current['player']['state'] = 'PENDING'


def _grant(current, detail, config, item, count, now, rng, private):
    from .rogueimmediate import grant_scalar
    from .rogueengine import add_relic
    from .roguetickets import grant_ticket
    from .rogueending45 import grant_fragment
    from .roguerewards import claim
    kind = detail['items'][item]['type']
    prop = current['player']['property']
    if kind == 'HPMAX':
        prop['hp']['max'] += count
        prop['hp']['current'] += count
    elif kind == 'HP':
        prop['hp']['current'] = min(prop['hp']['max'], prop['hp']['current'] + count)
    elif kind == 'GOLD':
        prop['gold'] += count
    elif kind == 'SQUAD_CAPACITY':
        prop['capacity'] += count
    elif kind == 'POPULATION':
        prop['population']['max'] += count
    elif kind in ('UPGRADE_TICKET', 'RECRUIT_TICKET'):
        grant_ticket(current, detail, item, now, source='relic')
    elif kind == 'FRAGMENT':
        for _ in range(count):
            grant_fragment(current, config, item, now)
    elif kind == 'TOTEM':
        claim(current, detail, {'items': [{'id': item, 'count': count, 'sub': 0}]},
              now=now, module_config=config)
    elif kind in ('RELIC', 'FEATURE'):
        if add_relic(current, detail, item, now, module_config=config, rng=rng,
                     unlocked_ids=unlocked_relic_ids(private)) is None:
            raise ValueError('该收藏品已达到上限')
    elif not grant_scalar(current, detail, item, count, config):
        raise ValueError('未识别的休整奖励')


def _water_wish(current, detail, config, private, choice, item, rng):
    from .roguemix23 import _dice_face_count, _resolve_dice_event
    group = config['dice']['diceChoices'][choice]
    roll = rng.randint(1, _dice_face_count(current, config))
    result, reroll = _resolve_dice_event(current, detail, config, group, roll, rng)
    private['activeDiceGroup'] = group
    private['waterWish'] = item
    current['player']['pending'].insert(0, {'type': 'DICE', 'content': {
        'dice': {'result': result, 'rerollCount': int(reroll)}}})


def resolve_wish(current, detail, config, private, result, now, rng):
    chosen = private.pop('waterWish')
    rule = config['dice']['diceEvents'][result['diceEventId']]
    if rule['diceGroupId'] != private['activeDiceGroup']:
        raise ValueError('许愿骰组不一致')
    pool = relic_pool(current, detail, unlocked_ids=unlocked_relic_ids(private))
    alternatives = [item for item in pool if item != chosen]
    grade = rule['diceResultClass']
    if grade != 'BAD':
        _grant(current, detail, config, chosen, 1, now, rng, private)
    if grade in ('BAD', 'BEST') and alternatives:
        _grant(current, detail, config, rng.choice(alternatives), 1, now, rng, private)


def _previews(scene):
    return [reward['id'] for data in scene['choiceAdditional'].values() for reward in data['rewards']]


def _copper_wish(current, detail, config, private, scene, number, now, rng):
    from .roguecopper import _lucky_counts, draw_count
    bag = current['module']['copper']['bag']
    keys = rng.sample(sorted(bag), min(len(bag), draw_count(current, detail, config)))
    counts = _lucky_counts(detail, config, bag, keys)
    success = counts['HIGH' if number == 4 else 'LOW'] > 0
    group = f'rogue_5_coppergame_{number - 1}'
    event = next(row for row in config['copper']['copperDivineData'].values()
                 if row['groupId'] == group and row['resultType'] == ('GOOD' if success else 'BAD'))
    queue = current['player']['pending']
    if not success:
        queue[0] = _pending_scene(detail, 'scene_ro5_chest_6', {'choice_ro5_chest_6': True})
    elif number == 4:
        queue[0] = _pending_scene(detail, 'scene_ro5_chest_4', {'choice_ro5_chest_7': True})
        for item in _previews(scene):
            _grant(current, detail, config, item, 1, now, rng, private)
    else:
        pool = relic_pool(current, detail, unlocked_ids=unlocked_relic_ids(private))
        rare = [item for item in pool if detail['items'][item]['rarity'] in ('RARE', 'SUPER_RARE')]
        queue[0] = _pending_scene(detail, 'scene_ro5_chest_5', {'choice_ro5_chest_8': True},
                                  {'choice_ro5_chest_8': [{'id': rng.choice(rare), 'type': 'ITEM'}]})
    queue.insert(0, {'type': 'DRAW_COPPER', 'content': {'drawCopper': {
        'copper': keys, 'divineEventId': event['eventId'], 'hitReason': dict.fromkeys(keys, 0),
        'exchangeInfo': []}}})


def select_room(current, detail, config, private, choice, now, rng, extra):
    queue = current['player']['pending']
    scene = queue[0]['content']['scene']
    if not isinstance(choice, str) or scene['choices'].get(choice) is not True:
        raise ValueError('该选项不属于当前休整或许愿场景')
    extra['items'] = []
    if choice == 'choice_leave':
        queue.pop(0)
        return True
    definition = detail['choices'][choice]
    target = definition['nextSceneId']
    theme = current['game']['theme']
    number = int(choice.rsplit('_', 1)[1])
    preview = scene['choiceAdditional'][choice]['rewards']
    if choice == 'choice_ro5_chest_3':
        pool = relic_pool(current, detail, unlocked_ids=unlocked_relic_ids(private))
        has_rare = any(detail['items'][item]['rarity'] in ('RARE', 'SUPER_RARE') for item in pool)
        variant = rng.choice((2, 3)) if has_rare else 2
        items = dict(zip((9, 10, 12), _previews(scene)))
        queue[0] = _menu(detail, 'ro5_chest', [*items, variant + 2], items, suffix=variant)
        return False
    if choice in ('choice_ro5_chest_4', 'choice_ro5_chest_5'):
        _copper_wish(current, detail, config, private, scene, number, now, rng)
        return False
    if choice in ('choice_ro2_rest_7', 'choice_ro2_rest_8', 'choice_ro2_rest_15'):
        queue[0] = _menu(detail, 'ro2_rest', range(9, 15), suffix=target.rsplit('_', 1)[1])
        return False
    if choice == 'choice_ro5_rest1_10':
        from .roguejieyuan import enter_sky_zone
        queue.pop(0)
        enter_sky_zone(current, detail, private, rng=rng, base_ap=2)
        return False
    follow = {'choice_leave': True}
    if theme == 'rogue_2' and '_rest_' in choice and number <= 6:
        for band, again in ((20, 7), (21, 8), (22, 15)):
            if f'rogue_2_band_{band}' in _owned(current):
                follow = {f'choice_ro2_rest_{again}': True, **follow}
                break
    if choice == 'choice_ro5_rest1_8':
        follow = {'choice_ro5_rest1_9': True, **follow}
    if choice == 'choice_ro5_rest1_9':
        follow = {'choice_ro5_rest1_10': True}
    queue[0] = _pending_scene(detail, target, follow)
    if definition['type'] == 'WISH_ALL':
        from .rogueending45 import _spend_ideas
        _spend_ideas(current, config, 3)
        for reward in _previews(scene):
            _grant(current, detail, config, reward, 1, now, rng, private)
            extra['items'].append({'id': reward, 'count': 1, 'sub': 0})
        return False
    if choice == 'choice_ro5_chest_7':
        return False
    if definition['type'] == 'USE_STASHED_TICKET':
        from .roguestash import open_stash
        open_stash(current, count=1)
        return False
    if choice == 'choice_ro5_rest1_9':
        return False
    if definition['type'] == 'WISH':
        _water_wish(current, detail, config, private, choice, preview[0]['id'], rng)
        return False
    item = preview[0]['id'] if preview else definition['displayData']['itemId']
    count = 8 if choice == 'choice_ro5_chest_6' else 1
    grants = []
    if '_rest' in choice:
        if theme == 'rogue_2':
            count = {1: 3, 3: 3, 5: 2, 6: 15}.get(number - 8 if number >= 9 else number, 1)
        elif theme == 'rogue_3':
            count = 3 if number in (1, 3) else 1
        elif theme == 'rogue_4':
            count = {1: 3, 3: 3, 5: 3, 6: 2, 7: 2, 8: 3, 9: 2, 10: 3}.get(number, 1)
            if number == 5:
                from .roguesarkaz import clear_disaster
                clear_disaster(current, config)
            if number == 11 and item == 'rogue_4_population':
                from .rogueending45 import _fragment_weights
                badge = _badge(current)
                if not badge:
                    raise ValueError('没有可交付的灌铅胸牌')
                badge['used'] = True
                _fragment_weights(current, config)
                count = 3
                grants.extend([('rogue_4_gold', 3), ('rogue_4_max_weight', 3), ('rogue_4_upgrade_ticket_all', 1)])
        else:
            count = {1: 3, 2: 5, 5: 3, 7: 5}.get(number, 1)
            if number == 2:
                grants.append(('rogue_5_hpmax', 3))
    for reward, amount in [*grants, (item, count)]:
        _grant(current, detail, config, reward, amount, now, rng, private)
        extra['items'].append({'id': reward, 'count': amount, 'sub': 0})
    return False
