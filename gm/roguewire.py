'''Project detached CurrentData objects and partial patches to the native JSON contract.'''

from .roguevehicles import _NODE_MASKS
from .roguecopper import repair_hit_map

PENDING = {name: index for index, name in enumerate((
    'GAME_INIT_MODE_RELIC GAME_INIT_TEAM GAME_INIT_RELIC GAME_INIT_GIFT GAME_INIT_SUPPORT '
    'GAME_INIT_SUPPORT_MULTI GAME_INIT_RECRUIT_SET GAME_INIT_RECRUIT GAME_INIT_EXPLORE_TOOL '
    'GAME_INIT_END RECRUIT BATTLE BATTLE_REWARD SCENE SHOP GAME_SETTLE DICE SACRIFICE '
    'EXPEDITION BATTLE_SHOP PREDICT ALCHEMY ALCHEMY_REWARD CHANGE_COPPER DRAW_COPPER '
    'USE_STASHED_TICKET GILD_COPPER').split())}
EXPEDITION = {name: index for index, name in enumerate(
    'EXPED TRAVEL CANDLE NO_UPGRADE GUIDED NON_GUIDED ENDING_RELIC'.split())}
NODE = {number: name for name, number in _NODE_MASKS.items()}


def _rename(row, member, wire):
    if isinstance(row, dict) and member in row:
        row[wire] = row.pop(member)
    elif isinstance(row, list) and member in row:
        row[row.index(member)] = wire


def _rows(mapping):
    return mapping.values() if isinstance(mapping, dict) else ()


def repair_defaults(current):
    if not current or not (current.get('game') or {}).get('theme'):
        return 0
    count = 0
    def fill(row, defaults):
        nonlocal count
        if isinstance(row, dict):
            for key, value in defaults.items():
                if row.get(key) is None:
                    row[key] = value
                    count += 1
    fill(current.get('player'), {'innerMission': [], 'zoneReward': {}, 'traderReturn': {}})
    fill(current.get('map'), {'verticalCostDelta': 0})
    fill(current.get('game'), {'outerBuff': {}})
    for ticket in _rows((current.get('inventory') or {}).get('recruit')):
        fill(ticket, {'assistList': {}, 'starFriendAssistList': {}})
    return count


def _character(char):
    if not isinstance(char, dict):
        return
    for template in (char, *_rows(char.get('tmpl'))):
        if not isinstance(template, dict):
            continue
        for equip in _rows(template.get('equip')):
            if not isinstance(equip, dict):
                continue
            for key in ('hide', 'locked'):
                if type(equip.get(key)) is int and equip[key] in (0, 1):
                    equip[key] = bool(equip[key])


def project(current):
    if not isinstance(current, dict):
        return
    inventory = current.get('inventory')
    _rename(inventory, 'stashedRecruit', 'stashRecruit')
    _rename(inventory, 'stashedRecruitLimit', 'stashRecruitLimit')
    if isinstance(inventory, dict):
        for ticket in _rows(inventory.get('recruit')):
            if isinstance(ticket, dict):
                _character(ticket.get('result'))
                for candidate in ticket.get('list') or ():
                    _character(candidate)
    troop = current.get('troop')
    if isinstance(troop, dict):
        for char in _rows(troop.get('chars')):
            _character(char)
        _rename(troop.get('expeditionReturn'), 'charList', 'char')
        details = troop.get('expeditionDetails')
        if isinstance(details, dict):
            for index, value in details.items():
                details[index] = EXPEDITION.get(value, value)
    module = current.get('module')
    if isinstance(module, dict):
        fragment = module.get('fragment')
        if isinstance(fragment, dict):
            for entry in _rows(fragment.get('fragments')):
                if isinstance(entry, dict):
                    entry.pop('_floorLoss', None)
        _rename(module.get('disaster'), 'curDisasterId', 'curDisaster')
        totem = module.get('totem')
        if isinstance(totem, dict):
            for piece in totem.get('totemPiece') or ():
                _rename(piece, 'instId', 'index')
    player = current.get('player')
    if isinstance(player, dict):
        mission = player.get('nodeMission')
        if isinstance(mission, dict) and isinstance(mission.get('state'), str):
            states = {'NOT_COMPLETED': 0, 'COMPLETED': 1, 'ALL_FINISHED': 2}
            mission['state'] = states.get(mission['state'], mission['state'])
        for entry in player.get('pending') or ():
            if isinstance(entry, dict) and 'type' in entry:
                entry['type'] = PENDING.get(entry['type'], entry['type'])
                if entry['type'] == PENDING['DRAW_COPPER']:
                    draw = (entry.get('content') or {}).get('drawCopper') or {}
                    repair_hit_map(draw.get('hitReason'))
    dungeon = current.get('map')
    if isinstance(dungeon, dict):
        for zone in _rows(dungeon.get('zones')):
            _rename(zone, 'zoneType', 'type')
            if not isinstance(zone, dict):
                continue
            if type(zone.get('type')) is int and zone['type'] in (0, 1):
                zone['type'] = ('NORMAL', 'SP')[zone['type']]
            for node in _rows(zone.get('nodes')):
                _rename(node, 'nodeDisplaySubType', 'style')
                if isinstance(node, dict) and type(node.get('type')) is int:
                    node['type'] = NODE.get(node['type'], node['type'])


def response(payload):
    repair_hit_map(payload.get('hitReason'))
    for char in payload.get('chars') or ():
        _character(char)
    if 'pushMessages' in payload:
        payload.setdefault('pushMessage', []).extend(payload.pop('pushMessages'))
    delta = payload.get('playerDataDelta') or {}
    for side in ('modified', 'deleted'):
        rlv2 = (delta.get(side) or {}).get('rlv2')
        if isinstance(rlv2, dict):
            project(rlv2.get('current'))
    modified = ((delta.get('modified') or {}).get('rlv2') or {}).get('current') or {}
    deleted = ((delta.get('deleted') or {}).get('rlv2') or {}).get('current') or {}
    if isinstance(deleted, dict) and isinstance(deleted.get('inventory'), list):
        for key in ('stashRecruit', 'stashRecruitLimit'):
            if key in deleted['inventory'] and key in (modified.get('inventory') or {}):
                deleted['inventory'].remove(key)
    return payload
