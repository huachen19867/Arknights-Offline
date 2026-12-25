"""Table-backed native material selection, mastery and full-potential vouchers.

Pure ``apply`` functions never access accounts. ``handle`` reads one snapshot
and commits mutations with the existing coupon_use locked backup transaction.
Elite-II and level-max routes remain owned by voucherroutes.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import re
import time

from . import mailcore as mc
from . import voucherroutes as vr
from . import materialvouchers as mv

DETAIL_PATH = "/depot/getVoucherDetail"
OPTION_PATH = "/depot/useOptionVoucher"
FULL_POTENTIAL_PATH = "/depot/useFullPotentialItem"
MASTERY_PATH = "/charBuild/upgradeSpecializedSkillUseItem"
USE_ITEM_PATH = "/user/useItem"
USE_ITEMS_PATH = "/user/useItems"
RENAME_PATH = "/user/useRenameCard"
SUPPORTED_PATHS = ({DETAIL_PATH, OPTION_PATH, FULL_POTENTIAL_PATH, MASTERY_PATH,
                   USE_ITEM_PATH, USE_ITEMS_PATH, RENAME_PATH} | mv.PATHS)
# Other gacha vouchers require verified server pools absent from the tables.
# Refuse their known names explicitly instead of Java's empty success fallback.
UNSUPPORTED_PATHS = {"/depot/getCharGachaVoucherDetail", "/depot/useCharGachaVoucher",
                     "/depot/voucherGacha"}
PATHS = SUPPORTED_PATHS | UNSUPPORTED_PATHS


def _integer(value, label: str, *, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError(f"{label}必须是至少{minimum}的整数")
    return value


def _slot(value) -> str:
    # getVoucherDetail/useOptionVoucher carry string instId; the mastery
    # request carries integer itemInsId. Normalize without accepting bool.
    if type(value) is int and value >= 0:
        return str(value)
    if isinstance(value, str) and value.isdigit() and str(int(value)) == value:
        return value
    raise ValueError("道具实例编号格式无效")


def _item_table(tables: dict) -> dict:
    config = tables.get("item_table")
    if not isinstance(config, dict) or not isinstance(config.get("items"), dict):
        raise ValueError("道具配置不可用")
    return config


def _stock(user: dict, item_id: str, slot: str, now: int) -> tuple[str, int]:
    """Resolve the exact consumable slot, or legacy permanent inventory slot 0.

    Both branches are used by existing GM grants. Refuse ambiguous duplicate
    storage instead of selecting a balance the client did not choose.
    """
    inventory = user.get("inventory", {})
    consumable = user.get("consumable", {})
    if not isinstance(inventory, dict) or not isinstance(consumable, dict):
        raise ValueError("道具库存结构异常")
    stacks = consumable.get(item_id, {})
    if not isinstance(stacks, dict):
        raise ValueError("消耗道具实例结构异常")
    stack = stacks.get(slot)
    inv_count = _integer(inventory.get(item_id, 0), "道具库存") if slot == "0" else 0
    if stack is not None:
        if not isinstance(stack, dict):
            raise ValueError("消耗道具实例数据异常")
        count = _integer(stack.get("count"), "道具实例库存")
        expires = stack.get("ts")
        if type(expires) is not int or expires < -1:
            raise ValueError("道具有效期数据异常")
        if count and inv_count:
            raise ValueError("同一道具同时存在两种库存，请先核对来源；本次未消耗")
        if count:
            if expires > 0 and expires <= now:
                raise ValueError("所选道具实例已经过期")
            return "consumable", count
    if inv_count:
        return "inventory", inv_count
    raise ValueError("没有可用的所选道具实例")


def _consume(user: dict, item_id: str, slot: str, source: str, count: int) -> None:
    if source == "consumable":
        user["consumable"][item_id][slot]["count"] -= count
    else:
        user["inventory"][item_id] -= count


def _delta(before: dict, after: dict, **extra) -> dict:
    modified = {key: deepcopy(after[key]) for key in ("inventory", "consumable", "troop", "status")
                if before.get(key) != after.get(key)}
    return {"playerDataDelta": {"modified": modified, "deleted": {}}, **extra}


def material_choices(item_id: str, config: dict) -> list[dict]:
    """Use exact reverse voucherRelateList links, never rarity/name guesses."""
    items = config["items"]
    voucher = items.get(item_id)
    if not isinstance(voucher, dict) or voucher.get("itemType") not in (
            "MATERIAL_ISSUE_VOUCHER", "OPTIONAL_VOUCHER_PICK"):
        raise ValueError("当前仅支持有真实兑换映射的材料/芯片类提货券；该券尚未支持")
    voucher_type = voucher["itemType"]
    choices = []
    for candidate_id, definition in items.items():
        links = definition.get("voucherRelateList") or []
        matching = [link for link in links if isinstance(link, dict) and link.get("voucherId") == item_id]
        if not matching:
            continue
        if (len(matching) != 1 or matching[0].get("voucherItemType") != voucher_type):
            raise ValueError("提货券兑换配置不一致")
        if definition.get("itemType") != "MATERIAL":
            # 例如 voucher_chipPackage 链到 ITEM_PACK（礼包内容不在表内）。
            raise ValueError("该券兑换的目标类型尚未接入，未消耗")
        choices.append({"id": candidate_id, "count": 1, "type": "MATERIAL"})
    if not choices:
        raise ValueError("该提货券缺少真实可选材料配置，未消耗")
    return sorted(choices, key=lambda choice: (
        items[choice["id"]].get("sortId", 0), choice["id"]))


def voucher_detail(user: dict, body: dict, tables: dict, *, now: int) -> dict:
    config = _item_table(tables)
    item_id = body.get("itemId")
    if not isinstance(item_id, str):
        raise ValueError("缺少提货券编号")
    choices = material_choices(item_id, config)
    _stock(user, item_id, _slot(body.get("instId")), now)
    # The C# response is GetVoucherDetailResponse, not an arbitrary info wrapper.
    # MATERIAL_VOUCHER means one exact material choice per consumed voucher.
    return {"voucherType": "MATERIAL_VOUCHER", "pickNum": 1,
            "voucherBgDec": "", "extraDataDic": {}, "itemList": choices,
            "validTimeInfo": None,
            "voucherDescDetail": config["items"][item_id].get("usage") or ""}


def apply_material(user: dict, body: dict, tables: dict, *, now: int) -> tuple[dict, dict]:
    config = _item_table(tables)
    item_id = body.get("itemId")
    if not isinstance(item_id, str):
        raise ValueError("缺少提货券编号")
    allowed = {item["id"] for item in material_choices(item_id, config)}
    count = _integer(body.get("voucherCount"), "提货券使用数量", minimum=1)
    slot = _slot(body.get("instId"))
    source, owned = _stock(user, item_id, slot, now)
    if owned < count:
        raise ValueError("提货券数量不足，未消耗")
    requested = body.get("choices")
    if not isinstance(requested, list) or not requested or len(requested) > len(allowed):
        raise ValueError("缺少合法材料选择")
    chosen = {}
    for item in requested:
        if not isinstance(item, dict) or item.get("id") not in allowed:
            raise ValueError("所选材料不属于该提货券，未消耗")
        candidate_id = item["id"]
        amount = _integer(item.get("count"), "选择数量", minimum=1)
        if candidate_id in chosen:
            raise ValueError("材料选择包含重复条目，请合并数量")
        chosen[candidate_id] = amount
    if sum(chosen.values()) != count:
        raise ValueError("材料总份数与提货券数量不一致，未消耗")
    inventory = user.get("inventory", {})
    for candidate_id in chosen:
        _integer(inventory.get(candidate_id, 0), "材料库存")
    after = deepcopy(user)
    _consume(after, item_id, slot, source, count)
    output = []
    for candidate_id, amount in chosen.items():
        inv = after.setdefault("inventory", {})
        inv[candidate_id] = inv.get(candidate_id, 0) + amount
        output.append({"id": candidate_id, "count": amount, "type": "MATERIAL"})
    return after, _delta(user, after, itemGet=output)


def _owned_operator(user: dict, char_id: str | None = None, *, inst_id: int | None = None):
    chars = user.get("troop", {}).get("chars")
    if not isinstance(chars, dict):
        raise ValueError("账号干员数据不可用")
    matches = [(key, operator) for key, operator in chars.items()
               if isinstance(operator, dict) and
               (operator.get("charId") == char_id if char_id else key == str(inst_id))]
    if len(matches) != 1:
        raise ValueError("目标干员未拥有或存在重复实例")
    key, operator = matches[0]
    if not key.isdigit() or operator.get("instId") != int(key):
        raise ValueError("目标干员实例不一致")
    return key, operator


def apply_full_potential(user: dict, body: dict, tables: dict, *, now: int) -> tuple[dict, dict]:
    config = _item_table(tables)
    item_id = body.get("itemId")
    definition = config["items"].get(item_id)
    if not isinstance(definition, dict) or definition.get("itemType") != "VOUCHER_FULL_POTENTIAL":
        raise ValueError("不是受支持的满潜能道具")
    mapping = config.get("fullPotentialCharacters")
    if not isinstance(mapping, dict):
        raise ValueError("满潜能道具映射缺失")
    targets = [(cid, entry) for cid, entry in mapping.items()
               if isinstance(entry, dict) and entry.get("itemId") == item_id]
    if len(targets) != 1:
        raise ValueError("满潜能道具未精确对应唯一干员")
    char_id, availability = targets[0]
    if type(availability.get("ts")) is not int or availability["ts"] > now:
        raise ValueError("该满潜能道具当前尚未开放")
    characters = tables.get("characters")
    char = characters.get(char_id) if isinstance(characters, dict) else None
    if not isinstance(char, dict) or char.get("isNotObtainable"):
        raise ValueError("目标干员配置不可用")
    ranks = char.get("potentialRanks")
    maximum = char.get("maxPotentialLevel")
    if not isinstance(ranks, list) or type(maximum) is not int or maximum != len(ranks) or maximum < 1:
        raise ValueError("目标干员潜能上限配置不一致")
    char_key, operator = _owned_operator(user, char_id)
    current = _integer(operator.get("potentialRank"), "当前潜能")
    if current >= maximum:
        raise ValueError("目标干员已满潜能，未消耗道具")
    source, _ = _stock(user, item_id, "0", now)
    after = deepcopy(user)
    _consume(after, item_id, "0", source, 1)
    after["troop"]["chars"][char_key]["potentialRank"] = maximum
    return after, _delta(user, after)


def apply_mastery(user: dict, body: dict, tables: dict, *, now: int) -> tuple[dict, dict]:
    config = _item_table(tables)
    char_inst_id = _integer(body.get("charInsId"), "charInsId", minimum=1)
    skill_index = _integer(body.get("skillIndex"), "skillIndex")
    slot = _slot(body.get("itemInsId"))
    item_id = body.get("itemId")
    if not isinstance(item_id, str):
        raise ValueError("缺少专精训练券编号")
    char_key, operator = _owned_operator(user, inst_id=char_inst_id)
    characters = tables.get("characters")
    char = characters.get(operator.get("charId")) if isinstance(characters, dict) else None
    if not isinstance(char, dict) or char.get("isNotObtainable"):
        raise ValueError("干员配置不可用")
    star = vr._star(char.get("rarity"))
    voucher = config["items"].get(item_id)
    if (star not in (4, 5, 6) or not isinstance(voucher, dict)
            or voucher.get("itemType") != f"VOUCHER_SKILL_SPECIALLEVELMAX_{star}"):
        raise ValueError("该专精训练券不适用于目标干员星级")
    if vr._phase(operator.get("evolvePhase"), "当前精英阶段") != 2 or operator.get("mainSkillLvl") != 7:
        raise ValueError("专精训练券要求精英阶段2且技能等级7")
    skills, definitions = operator.get("skills"), char.get("skills")
    if (not isinstance(skills, list) or not isinstance(definitions, list)
            or len(skills) != len(definitions) or skill_index >= len(skills)):
        raise ValueError("目标技能索引或技能数据不一致")
    skill, skill_definition = skills[skill_index], definitions[skill_index]
    if (not isinstance(skill, dict) or not isinstance(skill_definition, dict)
            or skill.get("skillId") != skill_definition.get("skillId") or skill.get("unlock") != 1):
        raise ValueError("目标技能未解锁或与配置不一致")
    upgrade_steps = skill_definition.get("levelUpCostCond")
    if not isinstance(upgrade_steps, list) or len(upgrade_steps) != 3:
        raise ValueError("目标技能没有完整三阶专精配置")
    if _integer(skill.get("specializeLevel"), "当前专精等级") >= 3:
        raise ValueError("目标技能已经专精至最高等级，未消耗训练券")
    if skill.get("state") != 0 or skill.get("completeUpgradeTime") not in (-1, 0):
        raise ValueError("目标技能存在未结束的训练，请先完成训练")
    for step in upgrade_steps:
        unlock = step.get("unlockCond") if isinstance(step, dict) else None
        if (not isinstance(unlock, dict) or vr._phase(unlock.get("phase"), "专精解锁阶段") > 2
                or _integer(operator.get("level"), "干员等级", minimum=1) < _integer(unlock.get("level"), "专精解锁等级", minimum=1)):
            raise ValueError("目标干员尚未满足专精解锁条件")
    source, _ = _stock(user, item_id, slot, now)
    after = deepcopy(user)
    _consume(after, item_id, slot, source, 1)
    after["troop"]["chars"][char_key]["skills"][skill_index]["specializeLevel"] = 3
    return after, _delta(user, after)


_AP_SUPPLY = re.compile(r"ap_supply_lt_(\d+)(?:_|$)")


def _ap_gain(item_id: str, definition: dict) -> int:
    """理智恢复量按官方道具编号约定编码（ap_supply_lt_100 → +100）。"""
    match = _AP_SUPPLY.search(item_id) if isinstance(item_id, str) else None
    if not match or definition.get("itemType") != "AP_SUPPLY":
        raise ValueError("该道具的使用效果尚未接入，本次未消耗")
    gain = int(match.group(1))
    if gain <= 0 or gain > 1000:
        raise ValueError("理智道具配置异常，本次未消耗")
    return gain


def apply_use_item(user: dict, body: dict, tables: dict, *, now: int,
                   _internal: dict | None = None) -> tuple[dict, dict]:
    """/user/useItem：目前接入 AP_SUPPLY（理智药）等有确定性效果的道具。

    其余类型（礼包、皮肤箱等）缺真实内容配置，明确拒绝而非假成功。
    _internal 供 useItems 批量路径在同一快照上顺序累加，不落库。
    """
    config = _item_table(tables)
    item_id = body.get("itemId")
    if not isinstance(item_id, str):
        raise ValueError("缺少道具编号")
    definition = config["items"].get(item_id)
    if not isinstance(definition, dict):
        raise ValueError("道具不存在，本次未消耗")
    count = _integer(body.get("cnt"), "使用数量", minimum=1)
    slot = _slot(body.get("instId"))
    gain = _ap_gain(item_id, definition)
    working = _internal["after"] if _internal is not None else deepcopy(user)
    source, owned = _stock(working, item_id, slot, now)
    if owned < count:
        raise ValueError("道具数量不足，本次未消耗")
    _consume(working, item_id, slot, source, count)
    status = working.setdefault("status", {})
    if not isinstance(status, dict):
        raise ValueError("账号状态数据异常，本次未消耗")
    status["ap"] = _integer(status.get("ap", 0), "当前理智") + gain * count
    item_get = {"type": "AP_GAMEPLAY", "id": "AP_GAMEPLAY", "count": gain * count}
    if _internal is not None:
        _internal["gets"].append(item_get)
        return working, {}
    return working, _delta(user, working, items=[item_get])


def apply_use_items(user: dict, body: dict, tables: dict, *, now: int) -> tuple[dict, dict]:
    """/user/useItems：批量使用；整单原子，任一失败整单拒绝。"""
    entries = body.get("items")
    if not isinstance(entries, list) or not entries or len(entries) > 32:
        raise ValueError("批量使用列表无效，本次未消耗")
    internal = {"after": deepcopy(user), "gets": []}
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("批量使用条目无效，本次未消耗")
        apply_use_item(user, entry, tables, now=now, _internal=internal)
    return internal["after"], _delta(user, internal["after"], items=internal["gets"])


def apply_rename(user: dict, body: dict, tables: dict, *, now: int) -> tuple[dict, dict]:
    """/user/useRenameCard：扣一张改名卡并把 nickName 写进 status。"""
    config = _item_table(tables)
    item_id = body.get("itemId")
    if not isinstance(item_id, str):
        raise ValueError("缺少道具编号")
    definition = config["items"].get(item_id)
    if not isinstance(definition, dict) or not str(
            definition.get("itemType", "")).startswith("RENAMING_CARD"):
        raise ValueError("不是改名卡，本次未消耗")
    nick_name = body.get("nickName")
    if not isinstance(nick_name, str) or not (1 <= len(nick_name.strip()) <= 12):
        raise ValueError("新名字无效，本次未消耗")
    slot = _slot(body.get("instId"))
    after = deepcopy(user)
    source, owned = _stock(after, item_id, slot, now)
    if owned < 1:
        raise ValueError("改名卡数量不足，本次未消耗")
    _consume(after, item_id, slot, source, 1)
    status = after.setdefault("status", {})
    if not isinstance(status, dict):
        raise ValueError("账号状态数据异常，本次未消耗")
    status["nickName"] = nick_name.strip()
    return after, _delta(user, after)


def apply(user: dict, path: str, body: dict, tables: dict, *, now: int) -> tuple[dict, dict]:
    if not isinstance(user, dict) or not isinstance(body, dict):
        raise ValueError("道具请求或账号数据格式无效")
    _integer(now, "当前时间")
    if path in mv.PATHS:
        return mv.apply(user, path, body, tables, now=now)
    if path == DETAIL_PATH:
        return deepcopy(user), voucher_detail(user, body, tables, now=now)
    if path == OPTION_PATH:
        return apply_material(user, body, tables, now=now)
    if path == FULL_POTENTIAL_PATH:
        return apply_full_potential(user, body, tables, now=now)
    if path == MASTERY_PATH:
        return apply_mastery(user, body, tables, now=now)
    if path == USE_ITEM_PATH:
        return apply_use_item(user, body, tables, now=now)
    if path == USE_ITEMS_PATH:
        return apply_use_items(user, body, tables, now=now)
    if path == RENAME_PATH:
        return apply_rename(user, body, tables, now=now)
    raise ValueError("未知道具兼容路由")


def _request_fingerprint(uid: int, route: str, body: dict) -> str:
    payload = json.dumps({"uid": uid, "route": route, "body": body},
                         sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _request_sequence(session: str | None, seqnum: str | None) -> int:
    if (not isinstance(session, str) or len(session) != 32
            or any(c not in "0123456789abcdef" for c in session)):
        raise ValueError("兑换会话尚未建立，请重新登录后使用；本次未消耗")
    if (not isinstance(seqnum, str) or not seqnum.isascii() or not seqnum.isdigit()
            or len(seqnum) > 19 or str(int(seqnum)) != seqnum or int(seqnum) > 9223372036854775807):
        raise ValueError("缺少合法请求序号，本次未消耗")
    return int(seqnum)


def handle(path: str, body: dict, uid: int, *, session: str | None = None,
           seqnum: str | None = None) -> tuple[int, dict]:
    route = path.split("?", 1)[0]
    if route not in PATHS:
        raise ValueError("未知道具兼容路由")
    if route in UNSUPPORTED_PATHS:
        return 501, {"statusCode": 501, "error": "VoucherPoolNotImplemented",
                     "message": "该道具缺少已核实的完整随机或干员奖励池，尚未支持；本次未消耗道具。"}
    if type(uid) is not int or uid <= 0:
        raise ValueError("请先登录游戏账号")
    if not isinstance(body, dict):
        raise ValueError("道具请求必须是对象")
    spending = route not in {DETAIL_PATH, mv.DETAIL_PATH}
    if spending:
        # 消费请求必须具备真实登录会话与 Networker 全局序号，才能把
        # 重发与合法的第二次使用区分开。缺任一字段时在读取账号前拒绝。
        sequence = _request_sequence(session, seqnum)
    else:
        sequence = None
    before = mc.get_user_json(uid)
    if spending:
        fingerprint = _request_fingerprint(uid, route, body)
        receipts = before.get("_itemReplays") or {}
        # Successful login establishes a new persisted epoch: account secrets
        # are stable here, while client seqnum may restart on the next login.
        if receipts.get("version") != 2 or receipts.get("session") != session:
            receipts = {"version": 2, "session": session, "lastSeq": -1, "requests": {}}
        cached = receipts["requests"].get(str(sequence))
        if cached is not None:
            if cached["fingerprint"] != fingerprint:
                raise ValueError("请求序号已用于其它操作，本次未消耗")
            response = deepcopy(cached["response"])
            # A delayed transport replay must not restore old currency/troop
            # snapshots after newer legitimate operations have completed.
            modified = response.get("playerDataDelta", {}).get("modified", {})
            for key in modified:
                modified[key] = deepcopy(before.get(key, {}))
            return 200, response
        if sequence <= receipts["lastSeq"]:
            raise ValueError("请求序号已过期，请重新同步后重试；本次未消耗")
    after, response = apply(before, route, body, {
        "item_table": mc._load_json("item_table.json"),
        "characters": mc.load_characters(),
    }, now=int(time.time()))
    if spending:
        receipts = deepcopy(receipts)
        receipts["requests"][str(sequence)] = {
            "fingerprint": fingerprint, "response": deepcopy(response)}
        receipts["requests"] = dict(list(receipts["requests"].items())[-32:])
        receipts["lastSeq"] = sequence
        after["_itemReplays"] = receipts
        mc._save_module_change(uid, before, after, "coupon_use")
    return 200, response
