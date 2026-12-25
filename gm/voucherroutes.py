#!/usr/bin/env python3
"""精英Ⅱ与满级特训券兼容路由。

`apply` 只根据传入的 user/body/tables 计算新用户数据与响应，不读写外部状态；
`handle` 负责加载账号/表格，并通过乐观锁备份事务保存一次性变更。

依据：v078 item_table 将精英Ⅱ券与满级券按 4/5/6 星标为对应
VOUCHER_ELITE_II_n / VOUCHER_LEVELMAX_n；mailcore.grant_item 与 Admin.java
均将 VOUCHER 保存到 consumable[id]["0"].count。metadata 证实精英Ⅱ券字段为
charInstId/itemId/instId，满级券字段为 charInsId/itemId/itemInsId。
满级券目前仅接受 E2 干员，并将其设到当前阶段上限；没有可靠证据证明 E0/E1 可用。
没有实现尚无可信响应样例的 /depot/getVoucherDetail。
"""
from __future__ import annotations

import re
import time
from copy import deepcopy

from . import mailcore as mc

ELITE_II_PATH = "/charBuild/evolveCharUseItem"
LEVELMAX_PATH = "/charBuild/upgradeCharLevelMaxUseItem"
PATHS = {ELITE_II_PATH, LEVELMAX_PATH}
_ITEM_ID_KEYS = ("actualItemId", "itemId", "voucherId")


def _as_index(value, label: str) -> int:
    if type(value) is int:
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    raise ValueError(f"{label}格式无效")


def _phase(value, label: str) -> int:
    if type(value) is int and value in (0, 1, 2):
        return value
    if isinstance(value, str):
        value = value.strip()
        if value.startswith("PHASE_"):
            value = value[6:]
        if value in ("0", "1", "2"):
            return int(value)
    raise ValueError(f"{label}必须是 0、1 或 2 阶段")


def _star(rarity) -> int:
    """Support both this workspace's numeric rarity and TIER_n table values."""
    if type(rarity) is int and 0 <= rarity <= 5:
        return rarity + 1
    if isinstance(rarity, str):
        match = re.fullmatch(r"TIER_([1-6])", rarity)
        if match:
            return int(match.group(1))
    raise ValueError("干员星级配置异常")


def _tables(tables: dict) -> tuple[dict, dict]:
    if not isinstance(tables, dict):
        raise ValueError("券或干员配置不可用")
    characters = tables.get("characters") or tables.get("character_table")
    items = tables.get("items") or tables.get("item_table")
    if isinstance(characters, dict) and "characters" in characters:
        characters = characters["characters"]
    if isinstance(items, dict) and "items" in items:
        items = items["items"]
    if not isinstance(characters, dict) or not isinstance(items, dict):
        raise ValueError("券或干员配置不可用")
    return characters, items


def _requested_item_id(body: dict, expected: str) -> str:
    explicit = []
    for key in _ITEM_ID_KEYS:
        value = body.get(key)
        if value in (None, ""):
            continue
        if not isinstance(value, str):
            raise ValueError(f"{key}必须是券编号")
        explicit.append(value)
    if len(set(explicit)) > 1:
        raise ValueError("请求包含冲突的券编号")
    if explicit and explicit[0] != expected:
        raise ValueError("该券不适用于所选干员")
    # If this client request omits an item id, the target's table rarity selects
    # exactly one of the three supported coupons, avoiding arbitrary inventory use.
    return explicit[0] if explicit else expected


def apply(user: dict, body: dict, tables: dict) -> tuple[dict, dict]:
    """Apply one matching Elite II coupon to one owned character instance.

    Returns ``(updated_user, response)`` and never mutates ``user``. A missing
    coupon id is resolved solely from the target's star rating, since the item
    table defines one matching Elite II voucher for each supported star tier.
    ``instId`` is the voucher slot index (the supported client slot is 0), not
    the operator character instance id; GM requests may omit it.
    """
    if not isinstance(user, dict) or not isinstance(body, dict):
        raise ValueError("请求或账号数据格式无效")
    if "instId" in body and _as_index(body["instId"], "instId") != 0:
        raise ValueError("只支持券槽 instId=0")
    char_inst_id = _as_index(body.get("charInstId"), "charInstId")
    if char_inst_id < 0:
        raise ValueError("charInstId无效")
    for phase_key in ("destEvolvePhase", "targetEvolvePhase"):
        if phase_key in body and _phase(body[phase_key], phase_key) != 2:
            raise ValueError("精英Ⅱ特训券只能提升至精英阶段2")

    characters, items = _tables(tables)
    troop = user.get("troop")
    chars = troop.get("chars") if isinstance(troop, dict) else None
    if not isinstance(chars, dict):
        raise ValueError("账号干员数据不可用")
    char_key = str(char_inst_id)
    original_char = chars.get(char_key)
    if not isinstance(original_char, dict):
        raise ValueError("找不到该干员实例")
    char_id = original_char.get("charId")
    if not isinstance(char_id, str) or not char_id.startswith("char_"):
        raise ValueError("目标不是可进阶干员")
    definition = characters.get(char_id)
    if not isinstance(definition, dict):
        raise ValueError("干员配置不存在")

    phases = definition.get("phases")
    if not isinstance(phases, list) or len(phases) <= 2 or not isinstance(phases[2], dict):
        raise ValueError("该干员没有精英阶段2配置")
    max_level = phases[2].get("maxLevel")
    if type(max_level) is not int or max_level < 1:
        raise ValueError("精英阶段2等级配置异常")
    current_phase = _phase(original_char.get("evolvePhase"), "干员当前阶段")
    if current_phase >= 2:
        raise ValueError("该干员已经达到精英阶段2")
    current_phase_data = phases[current_phase]
    if not isinstance(current_phase_data, dict):
        raise ValueError("干员当前阶段配置异常")
    current_max = current_phase_data.get("maxLevel")
    level = original_char.get("level")
    if type(current_max) is not int or current_max < 1 or type(level) is not int or not 1 <= level <= current_max:
        raise ValueError("干员等级或当前阶段配置异常")

    star = _star(definition.get("rarity"))
    if star not in (4, 5, 6):
        raise ValueError("精英Ⅱ特训券仅支持四星至六星干员")
    item_id = _requested_item_id(body, f"voucher_elite_II_{star}")
    item = items.get(item_id)
    if not isinstance(item, dict):
        raise ValueError("精英Ⅱ特训券配置不存在")
    item_type = item.get("type") or item.get("itemType")
    if item_type != f"VOUCHER_ELITE_II_{star}":
        raise ValueError("精英Ⅱ特训券配置与星级不匹配")

    consumable = user.get("consumable")
    voucher = consumable.get(item_id) if isinstance(consumable, dict) else None
    slot = voucher.get("0") if isinstance(voucher, dict) else None
    count = slot.get("count") if isinstance(slot, dict) else None
    if type(count) is not int or count <= 0:
        raise ValueError("没有可用的对应精英Ⅱ特训券")
    expires = slot.get("ts") if isinstance(slot, dict) else None
    if type(expires) is not int or expires < -1:
        raise ValueError("精英Ⅱ特训券有效期配置异常")
    # Voucher grants use ts=-1 for permanent inventory. Accept 0 as the other
    # permanent sentinel; positive values are Unix-second expiry timestamps.
    if expires > 0 and expires <= int(time.time()):
        raise ValueError("精英Ⅱ特训券已过期")

    table_skills = definition.get("skills") or []
    user_skills = original_char.get("skills")
    if not isinstance(table_skills, list) or not isinstance(user_skills, list) or len(table_skills) != len(user_skills):
        raise ValueError("干员技能数据与配置不匹配")
    unlock_phase_by_id = {}
    for skill in table_skills:
        if not isinstance(skill, dict) or not isinstance(skill.get("skillId"), str):
            raise ValueError("干员技能配置异常")
        skill_id = skill["skillId"]
        unlock_cond = skill.get("unlockCond")
        if not isinstance(unlock_cond, dict) or "phase" not in unlock_cond:
            raise ValueError(f"技能解锁阶段缺失: {skill_id}")
        if skill_id in unlock_phase_by_id:
            raise ValueError("干员技能配置包含重复编号")
        unlock_phase_by_id[skill_id] = _phase(unlock_cond["phase"], f"技能 {skill_id} 解锁阶段")

    next_char = deepcopy(original_char)
    seen_skills = set()
    for skill in next_char["skills"]:
        if not isinstance(skill, dict) or not isinstance(skill.get("skillId"), str):
            raise ValueError("账号技能数据异常")
        skill_id = skill["skillId"]
        if skill_id not in unlock_phase_by_id or skill_id in seen_skills:
            raise ValueError("账号技能与干员配置不匹配")
        seen_skills.add(skill_id)
        if unlock_phase_by_id[skill_id] <= 2:
            skill["unlock"] = 1
    if seen_skills != set(unlock_phase_by_id):
        raise ValueError("账号技能与干员配置不匹配")

    skin = next_char.get("skin")
    if skin is not None and not isinstance(skin, str):
        raise ValueError("干员皮肤编号格式异常")
    # Match the existing /charBuild/evolveChar behavior: switch only the default
    # E1 skin to its E2 counterpart; preserve any selected alternate skin.
    if skin == f"{char_id}#1":
        next_char["skin"] = f"{char_id}#2"
    next_char["evolvePhase"] = 2
    next_char["level"] = 1
    next_char["exp"] = 0

    updated_user = deepcopy(user)
    updated_char = updated_user["troop"]["chars"][char_key]
    updated_char.clear()
    updated_char.update(next_char)
    updated_slot = updated_user["consumable"][item_id]["0"]
    updated_slot["count"] = count - 1

    modified = {
        "troop": {"chars": {char_key: deepcopy(updated_char)}},
        "consumable": {item_id: deepcopy(updated_user["consumable"][item_id])},
    }
    response = {"playerDataDelta": {"modified": modified, "deleted": {}}}
    return updated_user, response


def apply_levelmax(user: dict, body: dict, tables: dict) -> tuple[dict, dict]:
    """Apply one level-max voucher to an Elite II operator.

    The native request uses ``charInsId``, ``itemId`` and ``itemInsId``. This
    route changes only the target operator's level/exp and the selected voucher
    stack; it does not evolve the operator or touch skills, modules, or other
    account data.
    """
    if not isinstance(user, dict) or not isinstance(body, dict):
        raise ValueError("请求或账号数据格式无效")
    if "itemInsId" not in body or _as_index(body["itemInsId"], "itemInsId") != 0:
        raise ValueError("只支持券槽 itemInsId=0")
    char_inst_id = _as_index(body.get("charInsId"), "charInsId")
    if char_inst_id < 0:
        raise ValueError("charInsId无效")

    characters, items = _tables(tables)
    troop = user.get("troop")
    chars = troop.get("chars") if isinstance(troop, dict) else None
    if not isinstance(chars, dict):
        raise ValueError("账号干员数据不可用")
    char_key = str(char_inst_id)
    original_char = chars.get(char_key)
    if not isinstance(original_char, dict):
        raise ValueError("找不到该干员实例")
    char_id = original_char.get("charId")
    if not isinstance(char_id, str) or not char_id.startswith("char_"):
        raise ValueError("目标不是可升级干员")
    definition = characters.get(char_id)
    if not isinstance(definition, dict):
        raise ValueError("干员配置不存在")

    phases = definition.get("phases")
    if not isinstance(phases, list):
        raise ValueError("干员阶段配置不可用")
    current_phase = _phase(original_char.get("evolvePhase"), "干员当前阶段")
    if current_phase != 2:
        raise ValueError("满级特训券仅支持精英阶段2干员")
    if current_phase >= len(phases) or not isinstance(phases[current_phase], dict):
        raise ValueError("干员当前阶段配置异常")
    max_level = phases[current_phase].get("maxLevel")
    level = original_char.get("level")
    if type(max_level) is not int or max_level < 1 or type(level) is not int or not 1 <= level <= max_level:
        raise ValueError("干员等级或当前阶段配置异常")
    if level >= max_level:
        raise ValueError("干员当前阶段已经满级")

    star = _star(definition.get("rarity"))
    if star not in (4, 5, 6):
        raise ValueError("满级特训券仅支持四星至六星干员")
    item_id = _requested_item_id(body, f"voucher_levelmax_{star}")
    item = items.get(item_id)
    if not isinstance(item, dict):
        raise ValueError("满级特训券配置不存在")
    item_type = item.get("type") or item.get("itemType")
    if item_type != f"VOUCHER_LEVELMAX_{star}":
        raise ValueError("满级特训券配置与星级不匹配")

    consumable = user.get("consumable")
    voucher = consumable.get(item_id) if isinstance(consumable, dict) else None
    slot = voucher.get("0") if isinstance(voucher, dict) else None
    count = slot.get("count") if isinstance(slot, dict) else None
    if type(count) is not int or count <= 0:
        raise ValueError("没有可用的对应满级特训券")
    expires = slot.get("ts") if isinstance(slot, dict) else None
    if type(expires) is not int or expires < -1:
        raise ValueError("满级特训券有效期配置异常")
    if expires > 0 and expires <= int(time.time()):
        raise ValueError("满级特训券已过期")

    updated_user = deepcopy(user)
    updated_char = updated_user["troop"]["chars"][char_key]
    updated_char["level"] = max_level
    updated_char["exp"] = 0
    updated_slot = updated_user["consumable"][item_id]["0"]
    updated_slot["count"] = count - 1

    modified = {
        "troop": {"chars": {char_key: deepcopy(updated_char)}},
        "consumable": {item_id: deepcopy(updated_user["consumable"][item_id])},
    }
    response = {"playerDataDelta": {"modified": modified, "deleted": {}}}
    return updated_user, response


def handle(uid: int, body: dict, path: str = ELITE_II_PATH) -> tuple[int, dict]:
    """Load, apply and transactionally persist one voucher use."""
    before = mc.get_user_json(uid)
    tables = {
        "characters": mc.load_characters(),
        "items": mc.load_items(),
    }
    if path == ELITE_II_PATH:
        after, response = apply(before, body, tables)
    elif path == LEVELMAX_PATH:
        after, response = apply_levelmax(before, body, tables)
    else:
        raise ValueError("不支持的特训券接口")
    backup = mc._save_module_change(uid, before, after, "coupon_use")
    response["backup"] = backup
    return 200, response
