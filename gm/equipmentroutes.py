"""Local compatibility for equipment selection and pending-order enumeration."""
from __future__ import annotations

from copy import deepcopy

from . import mailcore as mc
from . import modules

PATHS = {"/charBuild/setEquipment", "/charBuild/unlockEquipment",
         "/charBuild/upgradeEquipment", "/pay/getUnconfirmedOrderIdList"}


def _resolve_scope(user: dict, body: dict):
    instance_id = body.get("charInstId")
    if isinstance(instance_id, bool) or not str(instance_id).isdigit():
        raise ValueError("无效的干员实例")
    key = str(int(instance_id))
    operator = (user.get("troop") or {}).get("chars", {}).get(key)
    if not isinstance(operator, dict):
        raise ValueError("干员不存在")
    char_id = operator.get("charId")
    template_id = body.get("templateId")
    templates = operator.get("tmpl")
    if isinstance(templates, dict) and templates:
        template_id = template_id or operator.get("currentTmpl") or char_id
        scope = templates.get(template_id)
        if not isinstance(scope, dict):
            raise ValueError("该干员形态尚未拥有")
        scope_id = template_id
    else:
        if template_id not in (None, "", char_id):
            raise ValueError("该干员没有指定形态")
        scope, scope_id = operator, char_id
    if "equipId" not in body:
        raise ValueError("缺少模组编号")
    return key, operator, scope, scope_id


def _delta(key: str, operator: dict) -> dict:
    return {"playerDataDelta": {"modified": {"troop": {"chars": {key: deepcopy(operator)}}}, "deleted": {}}}


def select_equipment(user: dict, body: dict, table: dict, battle: dict) -> dict:
    """Update only a valid, unlocked module in an already-owned character form."""
    key, operator, scope, scope_id = _resolve_scope(user, body)
    char_id = operator.get("charId")
    module_id = body["equipId"]
    if module_id not in (None, ""):
        if not isinstance(module_id, str) or module_id not in modules.module_ids(char_id, scope_id, table):
            raise ValueError("模组不属于该干员形态")
        entry = (scope.get("equip") or {}).get(module_id)
        if (not isinstance(entry, dict) or entry.get("locked") != 0
                or entry.get("level") not in modules.legal_levels(module_id, table, battle)):
            raise ValueError("模组尚未解锁或等级数据异常，请先修复模组数据")
    scope["currentEquip"] = module_id or None
    return _delta(key, operator)


def _phase(value) -> int:
    if type(value) is int:
        return value
    if isinstance(value, str) and value.startswith("PHASE_") and value[6:].isdigit():
        return int(value[6:])
    raise ValueError("精英化条件数据异常")


def change_equipment(user: dict, body: dict, table: dict, battle: dict, *, upgrade: bool) -> dict:
    """Apply configured costs/requirements; mission completion is not fabricated."""
    key, operator, scope, scope_id = _resolve_scope(user, body)
    char_id = operator.get("charId")
    module_id = body["equipId"]
    if not isinstance(module_id, str) or module_id not in modules.module_ids(char_id, scope_id, table):
        raise ValueError("模组不属于该干员形态")
    definition = table["equipDict"][module_id]
    levels = modules.legal_levels(module_id, table, battle)
    if not levels or 1 not in levels:
        raise ValueError("模组等级配置不完整")
    equipment = scope.get("equip")
    if equipment is None:
        equipment = {}
    if not isinstance(equipment, dict):
        raise ValueError("模组数据异常，请先修复")
    previous = equipment.get(module_id)
    if previous is not None and not isinstance(previous, dict):
        raise ValueError("模组数据异常，请先修复")
    entry = dict(previous) if previous is not None else {"hide": 0, "locked": 1, "level": 1}
    if type(entry.get("locked")) is not int or entry["locked"] not in (0, 1):
        raise ValueError("模组解锁状态异常，请先修复")
    if entry["locked"] == 0 and (type(entry.get("level")) is not int or entry["level"] not in levels):
        raise ValueError("模组等级异常，请先修复")
    if not upgrade and entry["locked"] == 0:
        return _delta(key, operator)  # Retried unlock must not spend twice.
    if upgrade:
        if definition.get("type") == "INITIAL":
            raise ValueError("默认证章固定一级，不能升级")
        if entry["locked"] != 0:
            raise ValueError("模组尚未解锁")
        next_levels = [level for level in levels if level > entry["level"]]
        # UpgradeEquipmentRequest carries targetLevel. The client supports
        # selecting a later board, so charge every intervening configured level.
        # Retrying the same target after a lost response must not spend twice.
        destination = body.get("targetLevel")
        if "targetLevel" not in body:
            if not next_levels:
                raise ValueError("模组已达最高等级")
            destination = next_levels[0]
        if type(destination) is not int or destination not in levels:
            raise ValueError("无效的模组目标等级")
        if destination < entry["level"]:
            raise ValueError("模组不能降级")
        if destination == entry["level"]:
            return _delta(key, operator)
        purchased_levels = [level for level in next_levels if level <= destination]
    else:
        destination = 1
        purchased_levels = [1]
        if definition.get('hasUnlockMission'):
            progress = (user.get('equipment') or {}).get('missions') or {}
            for mission_id in definition.get('missionList') or []:
                state = progress.get(mission_id)
                if (not isinstance(state, dict) or type(state.get('value')) is not int
                        or type(state.get('target')) is not int or state['target'] <= 0
                        or state['value'] < state['target']):
                    raise ValueError('模组专属任务尚未完成')

    if _phase(operator.get("evolvePhase", 0)) < _phase(definition.get("unlockEvolvePhase", 0)):
        raise ValueError("精英化阶段不足")
    current_level = operator.get("level", 0)
    if type(current_level) is not int or current_level < definition.get("unlockLevel", 0):
        raise ValueError("干员等级不足")
    char_group = (user.get("troop") or {}).get("charGroup") or {}
    group = char_group.get(char_id) or {}
    favor = group.get("favorPoint", operator.get("favorPoint", 0))
    required_favor = max((definition.get("unlockFavors") or {}).get(str(level), 0)
                         for level in purchased_levels)
    if type(favor) is not int or favor < required_favor:
        raise ValueError("干员信赖不足")

    material_costs = {}
    gold_cost = 0
    for level in purchased_levels:
        for item in (definition.get("itemCost") or {}).get(str(level), []) or []:
            count = item.get("count")
            if type(count) is not int or count < 0:
                raise ValueError("模组材料数量配置异常")
            if item.get("type") == "MATERIAL":
                item_id = item.get("id")
                if not isinstance(item_id, str):
                    raise ValueError("模组材料编号配置异常")
                material_costs[item_id] = material_costs.get(item_id, 0) + count
            elif item.get("type") == "GOLD" and item.get("id") == "4001":
                gold_cost += count
            else:
                raise ValueError("不支持的模组费用类型")
    inventory = user.get("inventory") or {}
    status = user.get("status") or {}
    for item_id, count in material_costs.items():
        available = inventory.get(item_id, 0)
        if type(available) is not int or available < count:
            raise ValueError(f"模组材料不足：{item_id}")
    if gold_cost and (type(status.get("gold")) is not int or status["gold"] < gold_cost):
        raise ValueError("龙门币不足")

    # Every precondition is checked before mutating the supplied user object.
    entry.update(locked=0, level=destination, hide=0)
    equipment[module_id] = entry
    scope["equip"] = equipment
    changed_inventory = {}
    for item_id, count in material_costs.items():
        if count:
            inventory[item_id] -= count
            changed_inventory[item_id] = inventory[item_id]
    if changed_inventory:
        user["inventory"] = inventory
    if gold_cost:
        status["gold"] -= gold_cost
        user["status"] = status
    response = _delta(key, operator)
    modified = response["playerDataDelta"]["modified"]
    if changed_inventory:
        modified["inventory"] = changed_inventory
    if gold_cost:
        modified["status"] = {"gold": status["gold"]}
    return response


def handle(path: str, body: dict, uid: int) -> tuple[int, dict]:
    path = path.split("?", 1)[0]
    if path == "/pay/getUnconfirmedOrderIdList":
        accounts = mc._rows("SELECT secret FROM account WHERE uid=%s", (uid,))
        if len(accounts) != 1:
            raise ValueError("账号不存在或不唯一")
        # Running server marks checkTimes <= 2 unpaid; do not trigger client
        # confirmation for these rows or placeholder orders. Preserve all rows.
        rows = mc._rows("SELECT order_id FROM orders WHERE secret=%s AND times>=3 "
                        "AND order_id IS NOT NULL AND order_id<>'' ORDER BY id", (accounts[0]["secret"],))
        order_ids = list(dict.fromkeys(row["order_id"] for row in rows if row.get("order_id")))
        return 200, {"orderIdList": order_ids, "pushMessage": [],
                     "playerDataDelta": {"modified": {}, "deleted": {}}}
    if path not in PATHS:
        raise ValueError("未知兼容路由")
    user = mc.get_user_json(uid)
    before = deepcopy(user)
    if path == "/charBuild/setEquipment":
        response = select_equipment(user, body, mc.load_uniequip(), mc.load_battle_equip())
        reason = "set_equipment"
    else:
        upgrade = path == "/charBuild/upgradeEquipment"
        response = change_equipment(user, body, mc.load_uniequip(), mc.load_battle_equip(), upgrade=upgrade)
        reason = "upgrade_equipment" if upgrade else "unlock_equipment"
    if user != before:
        mc._save_module_change(uid, before, user, reason)
    return 200, response
