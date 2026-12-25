"""Pure module normalization; no database or network access.

Reference: OpenDoctoratePy-EX-Public server/account.py at fcce42d48b8c4ead.
Use charEquip ownership and separate existing template inventories. Never create
an operator template: possession/unlocking of forms belongs to game progression.
"""
from __future__ import annotations

from copy import deepcopy


def legal_levels(module_id: str, table: dict, battle: dict) -> tuple[int, ...]:
    definition = table.get("equipDict", {}).get(module_id, {})
    if definition.get("type") == "INITIAL":
        return (1,)
    if definition.get("type") != "ADVANCED":
        return ()
    costs = definition.get("itemCost") or {}
    cost_levels = {int(key) for key in costs if str(key).isdigit() and int(key) > 0}
    # Some event/support modules have no upgrade costs: upstream initializes
    # these at level 1. Still require an actual level-1 battle definition.
    if not costs:
        cost_levels = {1}
    phases = battle.get(module_id, {}).get("phases") or []
    battle_levels = {phase.get("equipLevel") for phase in phases
                     if isinstance(phase, dict) and type(phase.get("equipLevel")) is int}
    return tuple(sorted(cost_levels & battle_levels))


def module_ids(char_id: str, scope_id: str, table: dict) -> list[str]:
    """Validate both the charEquip index and each module's owner/template."""
    result = []
    definitions = table.get("equipDict", {})
    for module_id in table.get("charEquip", {}).get(scope_id, []) or []:
        definition = definitions.get(module_id, {})
        owner_scope = definition.get("tmplId") or definition.get("charId")
        if (definition.get("charId") == char_id and owner_scope == scope_id
                and module_id not in result):
            result.append(module_id)
    return result


def _normalize_scope(scope: dict, char_id: str, scope_id: str,
                     table: dict, battle: dict, maximize: bool) -> None:
    old = scope.get("equip")
    old = old if isinstance(old, dict) else {}
    equipment = {}
    advanced = []
    ordinary_advanced = []
    for module_id in module_ids(char_id, scope_id, table):
        levels = legal_levels(module_id, table, battle)
        if not levels:
            continue
        definition = table["equipDict"][module_id]
        initial = definition["type"] == "INITIAL"
        previous = old.get(module_id)
        entry = dict(previous) if isinstance(previous, dict) else {}
        level = entry.get("level")
        if maximize:
            level = levels[-1]
        elif type(level) is not int:
            level = levels[0]
        else:
            level = max((value for value in levels if value <= level), default=levels[0])
        locked = entry.get("locked")
        if initial or maximize:
            locked = 0
        elif type(locked) is not int or locked not in (0, 1):
            locked = 1
        hide = entry.get("hide")
        entry.update(level=level, locked=locked,
                     hide=hide if not maximize and type(hide) is int and hide in (0, 1) else 0)
        equipment[module_id] = entry
        if not initial and locked == 0:
            advanced.append(module_id)
            if definition.get("isSpecialEquip") is not True:
                ordinary_advanced.append(module_id)
    selected = scope.get("currentEquip")
    valid_selection = (isinstance(selected, str) and selected in equipment
                       and equipment[selected]["locked"] == 0)
    if maximize and advanced:
        # Preserve the player's existing choice, including a special module;
        # never automatically equip a mode-limited one in ordinary play.
        selected = (selected if selected in advanced else
                    ordinary_advanced[0] if ordinary_advanced else None)
    elif not valid_selection:
        selected = None
    scope["equip"] = equipment
    scope["currentEquip"] = selected


def normalize_operator(inst: dict, table: dict, battle: dict,
                       maximize: bool = False) -> bool:
    before = deepcopy(inst)
    char_id = inst.get("charId")
    _normalize_scope(inst, char_id, char_id, table, battle, maximize)
    templates = inst.get("tmpl")
    if isinstance(templates, dict):
        for scope_id, scope in templates.items():
            if isinstance(scope, dict):
                _normalize_scope(scope, char_id, scope_id, table, battle, maximize)
    return inst != before


def clear_operator(inst: dict) -> bool:
    """Explicit emergency rollback, including already-owned template scopes."""
    before = deepcopy(inst)
    scopes = [inst]
    templates = inst.get("tmpl")
    if isinstance(templates, dict):
        scopes.extend(scope for scope in templates.values() if isinstance(scope, dict))
    for scope in scopes:
        scope["equip"] = {}
        scope["currentEquip"] = None
    return inst != before
