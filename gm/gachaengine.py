"""Atomic, in-memory ordinary headhunting calculation.

No database, network, file access, or account mutation. Exact pool details are
required; unsupported rules fail before a caller can charge or persist. Private
bookkeeping is stored in user.exgachadata, matching the existing Java location.
It is an extra player field; the sync route does not currently filter it out.
"""
from __future__ import annotations

import math
import re
import secrets
from copy import deepcopy

from .gacharoutes import validate_pool

SUPPORTED_RULES = {"NORMAL", "CLASSIC", "DOUBLE", "CLASSIC_DOUBLE"}
# 官方选调规则（池内 gachaObjList 文案，DOUBLE_59_0_4/CLASSIC_DOUBLE_59_0_1）：
# 累计150次后下一个六星必为本期UP之一（一次性）；累计300次后下一个六星
# 必为另一名UP（一次性）；累计随本期结束清零（按 poolId 存储天然满足）。
_SELECT_RULES = {"DOUBLE": "标准选调", "CLASSIC_DOUBLE": "中坚选调"}
_SELECT_FIRST, _SELECT_SECOND = 150, 300
_BASE_RATES = {5: .02, 4: .08, 3: .5, 2: .4}


def _count(value, label: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{label}必须是非负整数")
    return value


def rarity_probabilities(misses: int, guarantee_five: bool = False) -> dict[int, float]:
    """50 misses -> next roll 4%; 98 misses -> next roll 100%."""
    _count(misses, "六星保底计数")
    six = min(1., .02 + .02 * max(0, misses - 49))
    if guarantee_five:
        return {5: six, 4: 1. - six, 3: 0., 2: 0.}
    scale = (1. - six) / .98
    return {5: six, 4: .08 * scale, 3: .5 * scale, 2: .4 * scale}


def operator_probabilities(pool: dict, rarity: int) -> dict[str, float]:
    """UP shares are fixed first; remaining candidates use their weights."""
    detail = pool["detailInfo"]
    ids = next(g["charIdList"] for g in detail["availCharInfo"]["perAvailList"]
               if g["rarityRank"] == rarity)
    rates = {}
    for group in (detail.get("upCharInfo") or {}).get("perCharList", []):
        if group["rarityRank"] == rarity:
            rates.update({cid: float(group["percent"]) for cid in group["charIdList"]})
    others = [cid for cid in ids if cid not in rates]
    remaining = max(0., 1. - sum(rates.values()))
    if others:
        weights = {cid: 100. for cid in others}
        seen = set()
        weighted = detail.get('weightUpCharInfoList') or []
        if not isinstance(weighted, list):
            raise ValueError('卡池权重配置异常')
        for entry in weighted:
            if not isinstance(entry, dict):
                raise ValueError('卡池权重配置异常')
            if entry.get('rarityRank') != rarity:
                continue
            cid, weight = entry.get('charId'), entry.get('weight')
            if (cid not in weights or cid in seen or type(weight) not in (int, float)
                    or not math.isfinite(weight) or weight <= 0):
                raise ValueError('卡池加权干员或权重异常')
            seen.add(cid)
            weights[cid] = float(weight)
        total_weight = sum(weights.values())
        rates.update({cid: remaining * weights[cid] / total_weight for cid in others})
    elif not math.isclose(sum(rates.values()), 1., abs_tol=1e-6):
        raise ValueError("UP名单覆盖全部干员但概率未达100%")
    return rates


def _pick(rates: dict, rng):
    # Use a continuous categorical draw; no integer-percent truncation or
    # repeated-list approximation. Input order is stable and never shuffled.
    total = sum(rates.values())
    if total <= 0:
        raise ValueError("可抽取概率为空")
    random_value = rng.random()
    if type(random_value) not in (int, float) or not 0 <= random_value < 1:
        raise ValueError("随机数源返回无效值")
    threshold = random_value * total
    cumulative = 0.
    last = None
    for value, rate in rates.items():
        if rate <= 0:
            continue
        last = value
        cumulative += rate
        if threshold < cumulative:
            return value
    return last  # Floating point rounding at the final interval only.


def payment_plan(rule: str, draw_count: int, use_tkt) -> tuple[str, int]:
    """Actual 2.7.81 GachaType: 0/1/2/5 and classic 6/7/8."""
    if draw_count not in (1, 10) or type(draw_count) is not int:
        raise ValueError("只支持单次或十次寻访")
    if type(use_tkt) is not int:
        raise ValueError("useTkt格式无效")
    classic = rule in {"CLASSIC", "CLASSIC_DOUBLE"}
    if use_tkt == 0:
        return "diamondShard", 600 * draw_count
    if use_tkt == (6 if classic else 1) and draw_count == 1:
        return ("classicGachaTicket" if classic else "gachaTicket"), 1
    if use_tkt == (8 if classic else 5) and draw_count == 10:
        return ("classicGachaTicket" if classic else "gachaTicket"), 10
    if use_tkt == (7 if classic else 2) and draw_count == 10:
        return ("classicTenGachaTicket" if classic else "tenGachaTicket"), 1
    raise ValueError("该凭证类型不适用于所选卡池或抽取次数；未扣费")


def _rule(pool_id: str, pool: dict, metadata: dict, now: int) -> str:
    if not isinstance(metadata, dict) or metadata.get("gachaPoolId") != pool_id:
        raise ValueError("缺少与所选卡池精确匹配的规则元数据")
    rule = metadata.get("gachaRuleType")
    if rule not in SUPPORTED_RULES:
        raise ValueError("该卡池的特殊寻访规则尚未支持，已停止且未扣费")
    guarantee_name = metadata.get("guaranteeName")
    if guarantee_name:
        # 选调规则按官方文案支持（150/300 两段一次性UP保底）；其它额外
        # 规则名仍拒绝。payment/保底计数要求选调池恰好两名六星UP。
        if guarantee_name != _SELECT_RULES.get(rule):
            raise ValueError("该卡池包含额外选调规则，尚未支持，未扣费")
        up6 = [group for group in (pool["detailInfo"].get("upCharInfo") or {})
               .get("perCharList", []) if group.get("rarityRank") == 5]
        if len(up6) != 1 or len(up6[0].get("charIdList") or []) != 2:
            raise ValueError("该选调池的六星UP结构不是已支持的两名形态，未扣费")
    for key in ("linkageRuleId", "linkageParam", "limitParam", "LMTGSID"):
        if metadata.get(key):
            raise ValueError("该卡池包含尚未支持的特殊规则，未扣费")
    start, end = metadata.get("openTime"), metadata.get("endTime")
    if type(start) is not int or type(end) is not int or not start <= now <= end:
        raise ValueError("所选卡池当前未开放，未扣费")
    detail = pool["detailInfo"]
    if detail.get("limitedChar") or detail.get("weightUpCharInfoList"):
        raise ValueError("该卡池包含尚未支持的限定或加权规则，未扣费")
    rates = {g["rarityRank"]: float(g["totalPercent"])
             for g in detail["availCharInfo"]["perAvailList"]}
    if set(rates) != set(_BASE_RATES) or any(
            not math.isclose(rates[r], p, abs_tol=1e-6) for r, p in _BASE_RATES.items()):
        raise ValueError("该卡池星级基础概率不是已支持的普通寻访规则，未扣费")
    texts = "\n".join(str(g.get("param") or "") for g in detail.get("gachaObjList", []))
    text = re.sub(r"<[^>]*>", "", texts)
    if any(marker in text for marker in ("定向选调", "自选")):
        # 官方选调文案本身含"标准选调/中坚选调/必定为本期"，不作为拒绝标记。
        raise ValueError("该卡池包含尚未支持的定向或自选规则，未扣费")
    return rule


def apply(user: dict, body: dict, pool: dict, metadata: dict, characters: dict,
          items: dict, *, draw_count: int, now: int, character_factory,
          building_factory, rng=None) -> tuple[dict, dict]:
    """Compute a complete draw against a copy; caller commits exactly once.

    Factories must only construct new instances, never persist. Legacy GM-owned
    operators lacking dex counts start from the known lower bound of one prior
    acquisition *only when drawn*. This deliberately conservative offline policy
    is recorded in exgachadata._offlineV1.acquisitionLowerBounds.
    """
    if not isinstance(user, dict) or not isinstance(body, dict):
        raise ValueError("寻访请求或账号数据无效")
    pool_id = body.get("poolId")
    if not isinstance(pool_id, str):
        raise ValueError("卡池编号无效")
    validate_pool(pool_id, pool, characters)
    _count(now, "当前时间")
    rule = _rule(pool_id, pool, metadata, now)
    pay_field, cost = payment_plan(rule, draw_count, body.get("useTkt"))
    classic = rule in {"CLASSIC", "CLASSIC_DOUBLE"}
    rng = rng if rng is not None else secrets.SystemRandom()
    # Validate all conditional distributions, including groups not picked by
    # this request, before generating results or touching the copy.
    distributions = {rank: operator_probabilities(pool, rank) for rank in _BASE_RATES}
    status = user.get("status")
    if not isinstance(status, dict) or _count(status.get(pay_field, 0), "寻访资源") < cost:
        raise ValueError("对应寻访资源不足，未扣费")

    updated = deepcopy(user)
    st = updated["status"]
    troop = updated.setdefault("troop", {})
    chars = troop.setdefault("chars", {})
    groups = troop.setdefault("charGroup", {})
    building = updated.setdefault("building", {}).setdefault("chars", {})
    inventory = updated.setdefault("inventory", {})
    dex = updated.setdefault("dexNav", {}).setdefault("character", {})
    if any(not isinstance(x, dict) for x in (troop, chars, groups, building, inventory, dex)):
        raise ValueError("账号干员或库存结构异常，未扣费")
    from .normalrecruitroutes import _next_inst_id
    owned = {}
    for key, operator in chars.items():
        if not isinstance(key, str) or not key.isdigit() or not isinstance(operator, dict):
            raise ValueError("账号干员实例结构异常，未扣费")
        cid = operator.get("charId")
        if operator.get("instId") != int(key) or cid in owned or not isinstance(cid, str):
            raise ValueError("账号干员实例不一致或重复，未扣费")
        owned[cid] = int(key)
    # Reserve against both the roster and base records. Older accounts can
    # contain base-only IDs; overwriting them would damage existing data.
    next_inst = _next_inst_id(troop, chars, building)
    gacha = updated.setdefault("gacha", {})
    normal = gacha.setdefault("normal", {})
    ex = updated.setdefault("exgachadata", {})
    if not isinstance(ex, dict):
        raise ValueError("寻访保底记录结构异常，未扣费")
    private = ex.setdefault("_offlineV1", {})
    pool_states = private.setdefault("pools", {})
    lower_bounds = private.setdefault("acquisitionLowerBounds", {})
    if any(not isinstance(x, dict) for x in (gacha, normal, ex, private, pool_states, lower_bounds)):
        raise ValueError("账号寻访计数结构异常，未扣费")
    guarantee = metadata.get("guarantee5Avail")
    maximum = metadata.get("guarantee5Count")
    if guarantee not in (0, 1) or type(guarantee) is not int:
        raise ValueError("首十次保底规则无效，未扣费")
    if guarantee and (type(maximum) is not int or maximum != 10):
        raise ValueError("尚未支持该首轮保底次数，未扣费")
    entry = normal.setdefault(pool_id, {"cnt": 0,
                                      "maxCnt": 10 if guarantee else 0,
                                      "rarity": 4, "avail": bool(guarantee)})
    if (not isinstance(entry, dict) or type(entry.get("avail")) is not bool
            or entry.get("rarity") != 4 or entry.get("maxCnt") != (10 if guarantee else 0)):
        raise ValueError("账号首轮保底状态异常，未扣费")
    pulls = _count(entry.get("cnt"), "首轮寻访次数")
    if pulls > entry["maxCnt"] or (entry["avail"] and pulls >= entry["maxCnt"]):
        raise ValueError("旧寻访计数与首轮规则不一致，需要先核对历史，未扣费")
    state = pool_states.get(pool_id)
    if state is None:
        state = {"totalDraws": 0}
        pool_states[pool_id] = state
    if not isinstance(state, dict):
        raise ValueError("卡池次数状态异常，未扣费")
    total = _count(state.get("totalDraws"), "本池寻访次数")
    pity_key = "CLASSIC" if classic else "NORM"
    misses = _count(ex.get(pity_key, 0), "六星保底计数")
    # 选调保底（仅 DOUBLE/CLASSIC_DOUBLE）：官方文案为两段一次性六星UP
    # 强制。select150/300 记录是否已消耗；selectPick150 记录第一段给出
    # 的 UP，第二段给出"另一名"。按 poolId 存储，换期自然清零。
    select_pool = rule in _SELECT_RULES
    up6 = []
    if select_pool:
        for group in (pool["detailInfo"].get("upCharInfo") or {}).get("perCharList", []):
            if group.get("rarityRank") == 5:
                up6 = list(group.get("charIdList") or [])
        if len(up6) != 2:
            raise ValueError("选调池六星UP名单异常，未扣费")

    # Validate EVERY possible outcome before asking for any randomness. A
    # candidate-specific failure after sampling would filter successful paid
    # outcomes and silently change the distribution seen by the player.
    new_templates = {}
    token_by_id = {}
    for field in (("classicShard",) if classic else ("hggShard", "lggShard")):
        _count(st.get(field, 0), "寻访凭证奖励库存")
    for rank, distribution in distributions.items():
        for cid, probability in distribution.items():
            if probability <= 0:
                continue
            definition = characters[cid]
            token = definition.get("classicPotentialItemId" if classic else "potentialItemId")
            if not isinstance(token, str) or token not in items:
                raise ValueError(f"干员信物配置缺失：{cid}，整笔寻访未扣费")
            token_definition = items[token]
            if not isinstance(token_definition, dict) or (token_definition.get("type") or
                    token_definition.get("itemType")) != "MATERIAL":
                raise ValueError(f"干员信物类型异常：{cid}，整笔寻访未扣费")
            token_by_id[cid] = token
            _count(inventory.get(token, 0), "干员信物库存")
            old_dex = dex.get(cid)
            if old_dex is not None and (not isinstance(old_dex, dict) or
                    type(old_dex.get("count")) is not int or old_dex["count"] < 1):
                raise ValueError(f"干员获得次数异常：{cid}，整笔寻访未扣费")
            if cid not in owned:
                if old_dex is not None:
                    raise ValueError(f"干员图鉴与拥有状态不一致：{cid}，整笔寻访未扣费")
                operator = character_factory(next_inst, cid, definition, now)
                base_char = building_factory(cid, now)
                if (not isinstance(operator, dict) or operator.get("charId") != cid
                        or operator.get("instId") != next_inst
                        or not isinstance(base_char, dict) or base_char.get("charId") != cid):
                    raise ValueError(f"新干员构造不一致：{cid}，整笔寻访未扣费")
                new_templates[cid] = (operator, base_char)

    results = []
    for _ in range(draw_count):
        forced_five = entry["avail"] and entry["cnt"] == entry["maxCnt"] - 1
        rarity = _pick(rarity_probabilities(misses, forced_five), rng)
        cid = _pick(distributions[rarity], rng)
        drawn_index = total  # 本次寻访的累计序号（官方按累计次数触发选调）
        if select_pool and rarity == 5:
            first_used = bool(state.get("select150"))
            second_used = bool(state.get("select300"))
            first_pick = state.get("selectPick150")
            if (not second_used and first_used and first_pick
                    and drawn_index >= _SELECT_SECOND):
                cid = up6[1] if up6[0] == first_pick else up6[0]
                state["select300"] = True
            elif not first_used and drawn_index >= _SELECT_FIRST:
                cid = up6[0] if rng.random() < .5 else up6[1]
                state["select150"] = True
                state["selectPick150"] = cid
        total += 1
        misses = 0 if rarity == 5 else misses + 1
        entry["cnt"] = min(entry["maxCnt"], entry["cnt"] + 1)
        if entry["avail"]:
            if rarity >= 4:
                entry["avail"] = False
        is_new = cid not in owned
        token = token_by_id[cid]
        gifts = []
        if is_new:
            if next_inst >= 2_147_483_647:
                raise ValueError("没有可用的干员实例编号，整笔寻访未扣费")
            inst_id = next_inst
            next_inst += 1
            operator, base_char = deepcopy(new_templates[cid])
            operator["instId"] = inst_id
            chars[str(inst_id)] = operator
            building[str(inst_id)] = base_char
            groups.setdefault(cid, {"favorPoint": 0})
            inventory.setdefault(token, 0)
            owned[cid] = inst_id
            troop["curCharInstId"] = next_inst
            previous_count = 0
            gift_type, gift_id, gift_field, gift_count = (
                ("CLASSIC_SHD", "classic_normal_ticket", "classicShard", 10) if classic else
                ("HGG_SHD", "4004", "hggShard", 1))
        else:
            inst_id = owned[cid]
            old_dex = dex.get(cid)
            if old_dex is None:
                previous_count = 1
                lower_bounds.setdefault(cid, {"source": "owned_without_dex", "baseline": 1, "since": now})
            elif not isinstance(old_dex, dict) or type(old_dex.get("count")) is not int or old_dex["count"] < 1:
                raise ValueError("已有干员获得次数异常，整笔寻访未扣费")
            else:
                previous_count = old_dex["count"]
            if classic:
                gift_type, gift_id, gift_field = "CLASSIC_SHD", "classic_normal_ticket", "classicShard"
                gift_count = {2: 1, 3: 5, 4: 50, 5: 100}[rarity]
            elif rarity <= 3:
                gift_type, gift_id, gift_field = "LGG_SHD", "4005", "lggShard"
                gift_count = 5 if rarity == 2 else 30
            else:
                gift_type, gift_id, gift_field = "HGG_SHD", "4004", "hggShard"
                gift_count = (5 if previous_count < 6 else 8) if rarity == 4 else (10 if previous_count < 6 else 15)
            inventory[token] = _count(inventory.get(token, 0), "干员信物库存") + 1
            gifts.append({"type": "MATERIAL", "id": token, "count": 1})
        st[gift_field] = _count(st.get(gift_field, 0), "寻访凭证奖励库存") + gift_count
        gifts.insert(0, {"type": gift_type, "id": gift_id, "count": gift_count})
        dex_entry = dex.setdefault(cid, {})
        if not isinstance(dex_entry, dict):
            raise ValueError("干员图鉴结构异常，整笔寻访未扣费")
        dex_entry.update({"charInstId": inst_id, "count": previous_count + 1})
        results.append({"charId": cid, "charInstId": inst_id, "isNew": int(is_new),
                        "rarity": rarity, "itemGet": gifts})
    st[pay_field] -= cost
    ex[pity_key] = misses
    state["totalDraws"] = total
    modified = {key: deepcopy(updated[key]) for key in
                ("status", "troop", "building", "inventory", "gacha", "dexNav")
                if updated.get(key) != user.get(key)}
    response = {"result": 0, "playerDataDelta": {"modified": modified, "deleted": {}}}
    response["charGet" if draw_count == 1 else "gachaResultList"] = results[0] if draw_count == 1 else results
    return updated, response
