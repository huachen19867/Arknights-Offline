"""Bounded native squad equipment evidence; no account identifiers or writes.

The roster's default module does not prove what RequestSquadSlot selected.
Keep explicit null distinct from an omitted field so diagnostics never turn
an unequipped slot into an implicit equipment grant.
"""

WATCHED = frozenset(('char_4230_mcnist', 'char_172_svrash'))


def battle_summary(current, body):
    roster = (current.get('troop') or {}).get('chars') or {}
    slots = (body.get('squad') or {}).get('slots') or []
    result = []
    for slot in slots:
        if not isinstance(slot, dict):
            continue
        char = roster.get(str(slot.get('charInstId'))) or {}
        if char.get('charId') not in WATCHED:
            continue
        # Native dump names S_currentEquip; public JSON uses currentEquip.
        # Preserve field spelling in the report rather than assuming a alias.
        selections = {key: slot[key] for key in ('currentEquip', 'S_currentEquip')
                      if key in slot and (slot[key] is None or isinstance(slot[key], str))}
        defaults = char.get('equip') or {}
        selected = char.get('currentEquip')
        entry = defaults.get(selected) or {}
        result.append({
            'charId': char['charId'], 'evolvePhase': char.get('evolvePhase'),
            'level': char.get('level'), 'defaultEquip': selected,
            'defaultEquipLevel': entry.get('level'),
            'defaultEquipLocked': entry.get('locked'),
            'slotEquipment': selections,
            'slotEquipmentFieldPresent': any(k in slot for k in ('currentEquip', 'S_currentEquip')),
        })
    return {'theme': (current.get('game') or {}).get('theme'),
            'stageId': body.get('stageId'), 'operators': result}
