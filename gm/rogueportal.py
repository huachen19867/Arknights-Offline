"""Tree-Sea portals: fixed observed layouts and isolated sub-area lifecycle."""
from copy import deepcopy

PORTAL = 8192
ZONE_ID = 'zone_portal_normal_7_1'
VARIATION = 'variation_7'
PREFIX = 'choice_ro6_portal7a_'
ENTRY = 'scene_ro6_portal7a_enter'
ZONE_INDEX = 8  # Offline reserved slot, after supported ordinary floors 1..7.
LEGACY_LAYOUT_VERSION = 'portal_gold_compat_v1'
LAYOUT_VERSION = 'portal_gold_compat_v2'
OBSERVED_LAYOUT_VERSION = 'portal_observed_v3'
# Only variations with a working node/effect chain can enter the draw.
ENABLED_VARIATIONS = {'variation_1', 'variation_2', 'variation_3', 'variation_4',
                      'variation_5', 'variation_6', 'variation_7', 'variation_9'}


def repair_saved_zone(current, private):
    """Move our legacy map off the client's reserved cursor.zone=0 sentinel.

    Match only our v1 gold-mist map, then rekey its existing state, without
    regenerating anything or spending/rewarding resources. All conflicts are
    checked before mutation. SP is valid and is deliberately preserved.
    """
    if (current.get('game', {}).get('theme') != 'rogue_6'
            or private.get('zoneLayouts', {}).get('0', {}).get('version') != LEGACY_LAYOUT_VERSION):
        return False
    zone = current.get('map', {}).get('zones', {}).get('0')
    if (not isinstance(zone, dict) or zone.get('id') != ZONE_ID
            or zone.get('variation') != [VARIATION]):
        return False
    nodes = zone.get('nodes')
    native = current.get('module', {}).get('gridZone', {}).get('zones', {}).get(ZONE_ID, {}).get('nodes')
    if (not isinstance(nodes, dict) or not nodes or not isinstance(native, dict)
            or set(nodes) != set(native)):
        return False
    for key, node in nodes.items():
        if not isinstance(node, dict):
            return False
        pos = node.get('pos', {})
        if (not isinstance(pos, dict)
                or any(type(pos.get(axis)) is not int for axis in ('x', 'y'))
                or key != str(pos['x'] * 100 + pos['y'])):
            return False
    target = str(ZONE_INDEX)
    portal = private.get('portal')
    player = current['player']
    if portal and (portal.get('zoneIndex') != 0
                   or portal.get('origin', {}).get('zone') not in (4, 5)):
        raise ValueError('旧金雾区域返回上下文不一致，未迁移探索')
    if player.get('cursor', {}).get('zone') == 0 and not portal:
        raise ValueError('旧金雾区域缺少返回上下文，未迁移探索')
    zone_ledgers = ('zoneLayouts', 'cleared', 'doorPairs', 'roamingResidents', 'ending4Sunpaths')
    node_ledgers = ('shops', 'shopMeta', 'employShops')
    moves = []
    for mapping in [current['map']['zones']] + [private.get(name, {}) for name in zone_ledgers]:
        if '0' in mapping:
            if target in mapping:
                raise ValueError('金雾保留区域索引8已被占用，未迁移旧探索')
            moves.append((mapping, '0', target))
    for name in node_ledgers:
        mapping = private.get(name, {})
        for key in list(mapping):
            if isinstance(key, str) and key.startswith('0/'):
                renamed = target + key[1:]
                if renamed in mapping:
                    raise ValueError('金雾区域节点缓存冲突，未迁移旧探索')
                moves.append((mapping, key, renamed))
    for mapping, old, new in moves:
        mapping[new] = mapping.pop(old)
    private['zoneLayouts'][target]['version'] = LAYOUT_VERSION
    if portal:
        portal['zoneIndex'] = ZONE_INDEX
    for cursor in [player.get('cursor', {})] + player.get('trace', []):
        if isinstance(cursor, dict) and cursor.get('zone') == 0:
            cursor['zone'] = ZONE_INDEX
    for name in ('battle', 'vehicleArrival', 'pursuit'):
        context = private.get(name)
        if isinstance(context, dict) and context.get('zone') == 0:
            context['zone'] = ZONE_INDEX
    if isinstance(private.get('lookoutVisited'), list):
        private['lookoutVisited'] = [target + value[1:] if isinstance(value, str)
                                    and value.startswith('0/') else value
                                    for value in private['lookoutVisited']]
    return True


def eligible(current, private, zone):
    return (current['game']['theme'] == 'rogue_6' and zone in (3, 4, 5)
            and 'rogue_6_outbuff_7' in private.get('outerUnlocked', []))


def place(current, private, nodes, entrance, zone, weights, rng):
    if PORTAL not in weights or not eligible(current, private, zone):
        return
    from .rogue6resident import _distance
    low, high = {3: (5, 6), 4: (5, 8), 5: (3, 8)}[zone]
    candidates = [key for key, node in nodes.items()
                  if node['type'] in (1, 2, 16, 32, 512)
                  and (distance := _distance(nodes, entrance, node['pos'])) is not None
                  and low <= distance <= high]
    if candidates:
        node = nodes[rng.choice(candidates)]
        node['type'] = PORTAL
        node.pop('stage', None)


def _pending(detail, scene_id, choices, costs=None):
    if scene_id not in detail['choiceScenes'] or any(
            cid != 'choice_leave' and cid not in detail['choices'] for cid in choices):
        raise ValueError('误入奇境缺少真实事件场景')
    return {'type': 'SCENE', 'content': {'scene': {
        'id': scene_id, 'choices': choices,
        'choiceAdditional': {cid: {'rewards': [], 'costs': (costs or {}).get(cid, [])}
                             for cid in choices}}, 'popReport': False, 'done': False}}


def open_portal(current, detail, config, private, rng):
    cursor = current['player']['cursor']
    if not eligible(current, private, cursor['zone']):
        raise ValueError('当前楼层或科技尚未开放误入奇境')
    from .rogueportalvariants import choose_layout, entry_for_variation, build_map
    layout = choose_layout(detail, cursor['zone'], rng,
                           enabled_variations=ENABLED_VARIATIONS)
    entry = entry_for_variation(detail, layout['variation'])
    prefix = entry.replace('scene_', 'choice_').removesuffix('enter')
    nodes, overlays, entrance, entrance_key = build_map(detail, cursor['zone'], layout, rng)
    # Validate and freeze the complete destination before asking for payment.
    # Reloading or selecting a different displayed vehicle cannot reroll it.
    private['portalEntry'] = {
        'sceneId': entry, 'variation': layout['variation'],
        'layoutId': layout['id'], 'nodes': nodes, 'overlays': overlays,
        'entrance': entrance, 'entranceKey': entrance_key,
        'initialAp': layout['initialApObserved'], 'source': layout['source'],
        'origin': deepcopy(cursor)}
    moves = config['scrap']['moveScrapData']
    inventory = current['module']['scrap']['inventory']
    candidates = [inst for inst, item in inventory.items() if item['id'] in moves]
    rng.shuffle(candidates)
    selected = candidates[:3]
    choices, costs = {}, {}
    for index, inst in enumerate(selected, 1):
        cid = prefix + str(index)
        choices[cid] = True
        costs[cid] = [{'id': inventory[inst]['id'], 'instId': inst, 'type': 'SCRAP'}]
    if not selected:
        choices[prefix + '5'] = True
    choices[prefix + '6'] = True
    current['player']['pending'] = [_pending(detail, entry, choices, costs)]
    current['player']['state'] = 'PENDING'


def handles(current):
    queue = current['player']['pending']
    from .rogueportalvariants import variation_of_scene
    return (current['game']['theme'] == 'rogue_6' and bool(queue)
            and queue[0]['type'] == 'SCENE'
            and variation_of_scene(queue[0]['content']['scene']['id']) is not None)


def select(current, detail, config, private, choice, rng, *, now=0):
    """Return 'complete' only for an actual no-entry finish; teleport is separate."""
    scene = current['player']['pending'][0]['content']['scene']
    base = scene['id'].rsplit('_', 1)[0]
    prefix = base.replace('scene_', 'choice_') + '_'
    if scene['choices'].get(choice) is not True:
        raise ValueError('误入奇境选项不可用或已处理')
    if choice in (prefix + '1', prefix + '2', prefix + '3'):
        costs = scene['choiceAdditional'][choice]['costs']
        if len(costs) != 1:
            raise ValueError('误入奇境加工品费用上下文无效')
        cost = costs[0]
        scrap = current['module']['scrap']
        item = scrap['inventory'].get(cost['instId'])
        if (not item or item['id'] != cost['id']
                or item['id'] not in config['scrap']['moveScrapData']):
            raise ValueError('选定加工品已不存在，未扣除其他零件')
        # This is an explicit sacrifice, not a discard (no discard reward).
        del scrap['inventory'][cost['instId']]
        if (scrap.get('activeVehicle') or {}).get('instId') == cost['instId']:
            scrap['activeVehicle'] = {'instId': '', 'isWalk': True}
        private['portalPaid'] = True
        current['player']['pending'][0] = _pending(detail, base + '_1',
                                                  {prefix + '4': True})
    elif choice == prefix + '4':
        if not private.pop('portalPaid', False):
            raise ValueError('误入奇境尚未支付加工品，未进入特殊区域')
        enter(current, detail, private, rng, config=config, now=now)
    elif choice in (prefix + '5', prefix + '6'):
        suffix = '2' if choice.endswith('_5') else '3'
        current['player']['pending'][0] = _pending(detail, base + '_' + suffix,
                                                  {'choice_leave': True})
    elif choice == 'choice_leave':
        private.pop('portalEntry', None)
        current['player']['pending'].pop(0)
        current['player']['state'] = 'WAIT_MOVE'
        return 'complete'
    else:
        raise ValueError('误入奇境分支未接入，未空成功')
    return None


def enter(current, detail, private, rng, *, config=None, now=0):
    cursor = current['player']['cursor']
    origin = deepcopy(cursor)
    origin_zone = current['map']['zones'][str(cursor['zone'])]
    origin_key = str(cursor['position']['x'] * 100 + cursor['position']['y'])
    grid = current['module']['gridZone']
    if private.get('portal'):
        raise ValueError('不能在树洞内部再次进入树洞')
    from .rogueportalvariants import choose_layout, build_map
    destination = private.get('portalEntry')
    if destination is None:
        # A pre-upgrade, already-paid gold entry has no frozen portalEntry.
        layout = choose_layout(detail, cursor['zone'], rng,
                               enabled_variations={'variation_7'})
        nodes, overlays, entrance, entrance_key = build_map(detail, cursor['zone'], layout, rng)
        destination = {'variation': layout['variation'], 'layoutId': layout['id'],
                       'initialAp': layout['initialApObserved'], 'source': layout['source'],
                       'nodes': nodes, 'overlays': overlays,
                       'entrance': entrance, 'entranceKey': entrance_key, 'origin': origin}
    if destination.get('origin') != origin:
        raise ValueError('树洞付费入口与当前地图位置不一致')
    variation = destination['variation']
    zone_ids = [zone for zone in detail.get('gameConst', {}).get('portalZones', [])
                if zone.startswith('zone_portal_normal_' + variation.removeprefix('variation_') + '_')
                or zone == 'zone_portal_normal_' + variation.removeprefix('variation_')]
    if not zone_ids:
        raise ValueError('树洞缺少当前客户端真实区域定义')
    zone_id = zone_ids[0]
    previous = current['map']['zones'].get(str(ZONE_INDEX))
    if previous is not None:
        version = private.get('zoneLayouts', {}).get(str(ZONE_INDEX), {}).get('version')
        if (previous.get('id') not in detail['gameConst']['portalZones']
                or version not in (LAYOUT_VERSION, OBSERVED_LAYOUT_VERSION)):
            raise ValueError('树洞保留区域索引8被其它地图占用')
    nodes = deepcopy(destination['nodes'])
    entrance_key = destination['entranceKey']
    private['portal'] = {'origin': origin, 'stepRemain': grid['stepRemain'],
                         'needConfirmStepZero': grid['needConfirmStepZero'],
                         'weather': deepcopy(current['module'].get('weather')),
                         'claimed': [], 'variation': variation, 'zoneIndex': ZONE_INDEX,
                         'layoutId': destination['layoutId'], 'entrance': entrance_key}
    # Isolate per-visit ledgers: a new hidden map must not inherit a prior
    # hidden shop's sold goods, completed nodes, doors, or resident positions.
    for field in ('shops', 'shopMeta', 'employShops'):
        cache = private.get(field, {})
        for key in list(cache):
            if key.startswith(str(ZONE_INDEX) + '/'):
                del cache[key]
    for field in ('doorPairs', 'roamingResidents'):
        private.get(field, {}).pop(str(ZONE_INDEX), None)
    if previous is not None:
        grid['zones'].pop(previous['id'], None)
    grid['zones'][origin_zone['id']]['nodes'][origin_key]['state'] = 2
    cleared = private.setdefault('cleared', {}).setdefault(str(cursor['zone']), [])
    if origin_key not in cleared:
        node = origin_zone['nodes'][origin_key]
        if 'rogue_6_bubble_07' in (node.get('attach') or []):
            if config is None:
                from .mailcore import load_roguelike_topic
                config = load_roguelike_topic()['modules']['rogue_6']
            from .rogueacquisition import grant_pool
            grant_pool(current, detail, config, 'pool_scrap_7', 1,
                       now=now, rng=rng)
        cleared.append(origin_key)
    current['map']['zones'][str(ZONE_INDEX)] = {
        'id': zone_id, 'nodes': nodes, 'variation': [variation], 'zoneType': 'SP'}
    grid['zones'][zone_id] = {'nodes': {
        key: {'content': {'savage': ({'stageId': destination['overlays'][key]}
                                     if key in destination['overlays'] else None), 'shop': None},
              'state': 2 if key == entrance_key else 0, 'show': True}
        for key in nodes}}
    grid.update(stepRemain=destination['initialAp'], needConfirmStepZero=False)
    from .rogue6nodes import empty_weather
    current['module']['weather'] = empty_weather()
    cursor.update(zone=ZONE_INDEX, position=deepcopy(destination['entrance']))
    current['player'].setdefault('trace', []).append(deepcopy(cursor))
    current['player']['pending'] = []
    current['player']['state'] = 'WAIT_MOVE'
    private['cleared'][str(ZONE_INDEX)] = [entrance_key]
    private.setdefault('zoneLayouts', {})[str(ZONE_INDEX)] = {
        'version': OBSERVED_LAYOUT_VERSION, 'entrance': entrance_key, 'exit': None,
        'layoutId': destination['layoutId'], 'source': destination['source']}
    private['specialZoneTransition'] = True
    private.pop('vehicleArrival', None)
    private.pop('portalEntry', None)


def maybe_return(current, private):
    portal = private.get('portal')
    if not portal:
        return False
    player, grid = current['player'], current['module']['gridZone']
    if (player['state'] != 'WAIT_MOVE' or player['pending']
            or grid['stepRemain'] != 0 or grid.get('needConfirmStepZero')):
        return False
    # Returning after exhausting this special area completes one cradle.
    # Store the count with the run, not on the temporary portal (which is
    # removed below); a repeated return cannot count it twice.
    from .roguescoreledger import initialize as initialize_score_ledger
    initialize_score_ledger(current, private, complete=False)
    ledger = private['scoreLedger']
    ledger['cradles'] = max(0, int(ledger.get('cradles', 0))) + 1
    player['cursor'] = deepcopy(portal['origin'])
    player.setdefault('trace', []).append(deepcopy(player['cursor']))
    grid.update(stepRemain=portal['stepRemain'], needConfirmStepZero=portal['needConfirmStepZero'])
    current['module']['weather'] = deepcopy(portal['weather'])
    private.pop('portal')
    private['specialZoneTransition'] = True
    private.pop('vehicleArrival', None)
    return True


def on_complete(current, private, key):
    portal = private.get('portal')
    if not portal or current['player']['cursor']['zone'] != portal['zoneIndex']:
        return
    claimed = portal['claimed']
    if key not in claimed:
        node = current['map']['zones'][str(portal['zoneIndex'])]['nodes'][key]
        # Empty cells are completed nodes too. Only the already-cleared entry
        # is excluded; revisiting any claimed cell must never award twice.
        entrance = portal.get('entrance', '303')
        if portal.get('variation') == 'variation_7' and key != entrance:
            current['player']['property']['gold'] += 10
        elif portal.get('variation') == 'variation_9' and node.get('type') == 1024:
            current['player']['property']['gold'] += 5
        claimed.append(key)


def battle_buffs(current):
    from .rogueportalbuffs import battle_buffs as build_buffs
    return build_buffs(current)
