"""Isolated ordinary-recruit handlers for the local GM shim.

The candidate roster and tag/time eligibility come from the pinned
``gacha_table.recruitDetail`` and ``character_table`` through
``normalrecruit.py``. Rarity weights use the existing ``normalGacha.json``
``totalPercent`` values, restricted to eligible ranks and re-normalized. Those
weights are legacy local data, not verified official probabilities; operators
within a rank are selected uniformly because the local file has no per-operator
weights. Unsupported tag intersections fail before a permit or LMD is spent.

All mutating requests require the shim's login session and global ``seqnum``.
The response and account change are stored together in ``_itemReplays`` via
``_save_module_change`` so a lost response replays its original ``charGet``.
"""
from __future__ import annotations

import json
import logging
import math
import secrets
import time
from copy import deepcopy
from pathlib import Path

from . import itemroutes, mailcore as mc, normalrecruit as rules


START_PATH = "/gacha/normalGacha"
FINISH_PATH = "/gacha/finishNormalGacha"
BOOST_PATH = "/gacha/boostNormalGacha"
PATHS = {START_PATH, FINISH_PATH, BOOST_PATH}

NORMAL_GACHA_PATH = Path(mc.EXCEL_DIR).parent / "normalGacha.json"
REPLAY_KEY = "_itemReplays"
REPLAY_VERSION = 2
REPLAY_LIMIT = 32
SAVE_REASON = "normal_gacha"
SPECIAL_TAGS = {11, 14}
DRAW_POLICY = (
    "legacy normalGacha.totalPercent weights, restricted and re-normalized over "
    "eligible ranks; uniform operator selection within each rank; not official odds"
)

_LOGGER = logging.getLogger("gm.normalrecruit")
_CURRENCY_FIELDS = {
    "HGG_SHD": ("4004", "hggShard"),
    "LGG_SHD": ("4005", "lggShard"),
}


def _strict_int(value, label: str, *, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError(f"{label}必须是大于等于{minimum}的整数")
    return value


def _tag_id(value, label="标签") -> int:
    if type(value) is int:
        result = value
    elif isinstance(value, str) and value.isascii() and value.isdigit():
        result = int(value)
    else:
        raise ValueError(f"{label}编号无效")
    if result <= 0:
        raise ValueError(f"{label}编号无效")
    return result


def _request_tags(body: dict) -> tuple[list[int], int]:
    if "tagList" not in body or not isinstance(body.get("tagList"), list):
        raise ValueError("公开招募请求缺少tagList标签列表，未扣资源")
    tag_list = rules.selected_tags_from_request({"tagList": body["tagList"]})
    if len(tag_list) != len(body["tagList"]):
        raise ValueError("公开招募tagList包含重复标签，未扣资源")

    raw_special = body.get("specialTagId", 0)
    if isinstance(raw_special, bool):
        raise ValueError("specialTagId格式无效，未扣资源")
    special = 0
    if raw_special not in (None, 0, "0", ""):
        values = rules.selected_tags_from_request({"tagList": [], "specialTagId": raw_special})
        if len(values) != 1 or values[0] not in SPECIAL_TAGS:
            raise ValueError("specialTagId只支持本地确认的高级资深/资深标签")
        special = values[0]
    tag_specials = set(tag_list) & SPECIAL_TAGS
    if len(tag_specials) > 1:
        raise ValueError("高级资深与资深标签不能同时提交")
    if special and tag_specials and special not in tag_specials:
        raise ValueError("tagList与specialTagId选择了互斥特殊标签")
    if not special and tag_specials:
        special = next(iter(tag_specials))
    ordinary = [tag for tag in tag_list if tag not in SPECIAL_TAGS]
    if len(ordinary) + bool(special) > rules.MAX_SELECTED_TAGS:
        raise ValueError("公开招募最多选择3个标签")
    return ordinary, special


def _request_slot_id(body: dict) -> int:
    return _strict_int(body.get("slotId"), "公开招募槽位编号")


def _slot(user: dict, slot_id: int) -> dict:
    recruit = user.get("recruit")
    normal = recruit.get("normal") if isinstance(recruit, dict) else None
    slots = normal.get("slots") if isinstance(normal, dict) else None
    value = slots.get(str(slot_id)) if isinstance(slots, dict) else None
    if not isinstance(value, dict):
        raise ValueError("公开招募槽位不存在；请刷新后选择有效槽位")
    return value


def _available_tags(slot: dict, gacha_table: dict) -> set[int]:
    raw = slot.get("tags")
    if not isinstance(raw, list):
        raise ValueError("该槽位缺少本轮可选标签，未开始招募")
    values = [_tag_id(value, "槽位标签") for value in raw]
    if len(values) != len(set(values)):
        raise ValueError("该槽位可选标签重复，未开始招募")
    known = {row.get("tagId") for row in (gacha_table.get("gachaTags") or [])
             if isinstance(row, dict) and type(row.get("tagId")) is int}
    if not set(values) <= known:
        raise ValueError("该槽位含固定招募表未定义的标签，未开始招募")
    return set(values)


def _load_sources() -> tuple[dict, dict, dict, dict, dict, dict]:
    try:
        gacha_table = mc._load_json("gacha_table.json")
        characters = mc.load_characters()
        building_table = mc._load_json("building_data.json")
        items = mc.load_items()
        charword = mc.load_charword()
        with NORMAL_GACHA_PATH.open(encoding="utf-8-sig") as stream:
            normal_data = json.load(stream)
    except (OSError, ValueError, TypeError) as exc:
        raise ValueError(f"公开招募固定数据无法读取，未改变账号：{exc}") from exc
    if not all(isinstance(value, dict) for value in
               (gacha_table, characters, building_table, items, charword, normal_data)):
        raise ValueError("公开招募固定数据结构无效，未改变账号")
    voice = charword.get("charDefaultTypeDict") or {}
    if not isinstance(voice, dict):
        raise ValueError("干员语音映射表格式无效")
    return gacha_table, characters, normal_data, building_table, items, voice


def _normal_groups(normal_data: dict, gacha_table: dict, characters: dict) -> dict[int, dict]:
    try:
        groups = normal_data["detailInfo"]["availCharInfo"]["perAvailList"]
    except (KeyError, TypeError) as exc:
        raise ValueError("normalGacha.json缺少公开招募候选组，未抽取") from exc
    if not isinstance(groups, list) or not groups:
        raise ValueError("normalGacha.json公开招募候选组为空，未抽取")
    roster = rules.roster_from_recruit_detail(gacha_table.get("recruitDetail"), characters)
    by_rank: dict[int, dict] = {}
    for row in groups:
        if not isinstance(row, dict):
            raise ValueError("normalGacha.json星级候选组格式无效")
        rank = row.get("rarityRank")
        percent = row.get("totalPercent")
        ids = row.get("charIdList")
        if type(rank) is not int or rank not in range(6) or rank in by_rank:
            raise ValueError("normalGacha.json星级组缺失、重复或无效")
        if (type(percent) not in (int, float) or not math.isfinite(percent)
                or percent <= 0):
            raise ValueError(f"normalGacha.json rank={rank}权重无效")
        if not isinstance(ids, list) or any(not isinstance(cid, str) for cid in ids):
            raise ValueError(f"normalGacha.json rank={rank}候选名单格式无效")
        if len(ids) != len(set(ids)):
            raise ValueError(f"normalGacha.json rank={rank}含重复干员")
        expected = {candidate["charId"] for candidate in roster[rank]}
        if set(ids) != expected:
            raise ValueError(f"normalGacha.json rank={rank}与固定招募名单不一致，未扩大候选池")
        by_rank[rank] = {"ids": ids, "weight": float(percent)}
    if set(by_rank) != set(range(6)):
        raise ValueError("normalGacha.json未覆盖固定招募六档名单")
    return by_rank


def _candidate_pool(gacha_table: dict, characters: dict, normal_data: dict,
                    duration_sec: int, ordinary_tags: list[int], special_tag: int) -> dict:
    filtered = rules.filter_candidates(
        gacha_table, characters, duration_sec=duration_sec,
        selected_tag_ids=ordinary_tags, special_tag_id=special_tag)
    if not filtered["candidateCount"]:
        if filtered.get("requiresTagDropPolicy"):
            raise ValueError("所选标签在固定名单中没有交集；未开始招募，也未扣资源，请调整标签后重试")
        raise ValueError("所选时长与特殊标签没有可发放干员；未开始招募，也未扣资源")

    source_groups = _normal_groups(normal_data, gacha_table, characters)
    eligible_by_rank: dict[int, list[str]] = {}
    rank_weights: dict[int, float] = {}
    for rank, candidate_rows in filtered["eligibleByRarity"].items():
        eligible = {row["charId"] for row in candidate_rows}
        ids = [cid for cid in source_groups[rank]["ids"] if cid in eligible]
        if not ids:
            continue
        eligible_by_rank[rank] = ids
        rank_weights[rank] = source_groups[rank]["weight"]
    if not eligible_by_rank or not math.isfinite(sum(rank_weights.values())) or sum(rank_weights.values()) <= 0:
        raise ValueError("标签与normalGacha权重没有可抽取星级；未开始招募，也未扣资源")
    # Every exact candidate must survive the intersection with the legacy draw
    # roster. A smaller result signals a stale source file, so fail closed.
    expected = {rank: {row["charId"] for row in rows}
                for rank, rows in filtered["eligibleByRarity"].items()}
    actual = {rank: set(ids) for rank, ids in eligible_by_rank.items()}
    if expected != actual:
        raise ValueError("normalGacha.json与固定名单的可抽取交集不一致，未扩大候选池")
    return {
        "durationMinutes": filtered["durationMinutes"],
        "eligibleByRarity": eligible_by_rank,
        "rankWeights": rank_weights,
        "drawPolicy": DRAW_POLICY,
    }


def _hire_economize_rate(user: dict, building_table: dict) -> float:
    hire_data = building_table.get("hireData")
    phases = hire_data.get("phases") if isinstance(hire_data, dict) else None
    if not isinstance(phases, list) or not phases:
        raise ValueError("招募站费用规则缺失，未开始招募")
    building = user.get("building")
    if not isinstance(building, dict):
        raise ValueError("账号基建数据缺失，未开始招募")
    room_slots = building.get("roomSlots")
    if not isinstance(room_slots, dict):
        raise ValueError("账号基建槽位结构异常，未开始招募")
    rooms = [room for room in room_slots.values()
             if isinstance(room, dict) and room.get("roomId") == "HIRE"
             and room.get("state") == 2]
    if len(rooms) > 1:
        raise ValueError("账号存在重复招募站槽位，未开始招募")
    if not rooms:
        return 0.0
    level = rooms[0].get("level")
    if type(level) is not int or not 1 <= level <= len(phases):
        raise ValueError("招募站等级无效，未开始招募")
    rate = phases[level - 1].get("economizeRate") if isinstance(phases[level - 1], dict) else None
    if type(rate) not in (int, float) or not math.isfinite(rate) or not 0 <= rate <= 1:
        raise ValueError("招募站减费配置无效，未开始招募")
    return float(rate)


def _recruit_cost(user: dict, gacha_table: dict, building_table: dict,
                  duration_minutes: int, selected_count: int) -> int:
    recruit_pool = gacha_table.get("recruitPool")
    time_rows = recruit_pool.get("recruitTimeTable") if isinstance(recruit_pool, dict) else None
    constants = recruit_pool.get("recruitConstants") if isinstance(recruit_pool, dict) else None
    tag_prices = constants.get("tagPriceList") if isinstance(constants, dict) else None
    if not isinstance(time_rows, list) or not isinstance(tag_prices, dict):
        raise ValueError("公开招募费用表缺失，未开始招募")
    matches = [row for row in time_rows
               if isinstance(row, dict) and row.get("timeLength") == duration_minutes]
    if len(matches) != 1:
        raise ValueError("公开招募时长费用档位缺失或重复，未开始招募")
    price = _strict_int(matches[0].get("recruitPrice"), "招募龙门币费用")
    tag_price = _strict_int(tag_prices.get(str(selected_count)), "标签龙门币费用")
    total = price + tag_price
    economize = _hire_economize_rate(user, building_table)
    if economize and total:
        raise ValueError("招募站存在非零减费，但扣款取整契约未确认；本次未扣资源")
    status = user.get("status")
    if not isinstance(status, dict):
        raise ValueError("账号状态缺失，未开始招募")
    if total:
        gold = _strict_int(status.get("gold"), "龙门币余额")
        if gold < total:
            raise ValueError("龙门币不足，未扣招募许可")
    return total


def _copy_user(uid: int) -> dict:
    user = mc.get_user_json(uid)
    if not isinstance(user, dict):
        raise ValueError("账号数据格式无效，未改变账号")
    return deepcopy(user)


def _begin_request(uid: int, path: str, body: dict, session: str | None,
                   seqnum: str | None) -> tuple[dict, dict, int, str] | tuple[None, dict, None, None]:
    if type(uid) is not int or uid <= 0:
        raise ValueError("公开招募账号未登录，未扣资源")
    sequence = itemroutes._request_sequence(session, seqnum)
    before = _copy_user(uid)
    fingerprint = itemroutes._request_fingerprint(uid, path, body)
    ledger = before.get(REPLAY_KEY) or {}
    if not isinstance(ledger, dict):
        raise ValueError("公开招募请求回执格式无效，未改变账号")
    if ledger.get("version") != REPLAY_VERSION or ledger.get("session") != session:
        ledger = {"version": REPLAY_VERSION, "session": session,
                  "lastSeq": -1, "requests": {}}
    elif (type(ledger.get("lastSeq")) is not int or ledger["lastSeq"] < -1
          or not isinstance(ledger.get("requests"), dict)):
        raise ValueError("公开招募请求回执格式无效，未改变账号")
    cached = ledger["requests"].get(str(sequence))
    if cached is not None:
        if not isinstance(cached, dict) or cached.get("fingerprint") != fingerprint:
            raise ValueError("请求序号已用于其它操作，本次未扣资源")
        response = cached.get("response")
        if not isinstance(response, dict) or response.get("result") != 0:
            raise ValueError("公开招募成功回执无效，未改变账号")
        response = deepcopy(response)
        modified = response.get("playerDataDelta", {}).get("modified", {})
        if isinstance(modified, dict):
            for key in modified:
                modified[key] = deepcopy(before.get(key, {}))
        return None, response, None, None
    if sequence <= ledger["lastSeq"]:
        raise ValueError("请求序号已过期，请重新同步后重试；本次未扣资源")
    return before, ledger, sequence, fingerprint


def _remember(after: dict, ledger: dict, sequence: int, fingerprint: str,
              response: dict) -> None:
    updated = deepcopy(ledger)
    requests = deepcopy(updated["requests"])
    requests[str(sequence)] = {"fingerprint": fingerprint, "response": deepcopy(response)}
    updated["requests"] = dict(list(requests.items())[-REPLAY_LIMIT:])
    updated["lastSeq"] = sequence
    after[REPLAY_KEY] = updated


def _commit(uid: int, before: dict, after: dict, response: dict,
            ledger: dict, sequence: int, fingerprint: str) -> tuple[int, dict]:
    _remember(after, ledger, sequence, fingerprint, response)
    mc._save_module_change(uid, before, after, SAVE_REASON)
    return 200, response


def _player_delta(user: dict, keys: tuple[str, ...]) -> dict:
    modified = {key: deepcopy(user[key]) for key in keys if key in user}
    return {"modified": modified, "deleted": {}}


def _start(body: dict, uid: int, before: dict, ledger: dict,
           sequence: int, fingerprint: str, now: int) -> tuple[int, dict]:
    slot_id = _request_slot_id(body)
    duration_sec = _strict_int(body.get("duration"), "公开招募时长", minimum=1)
    ordinary, special = _request_tags(body)
    gacha_table, characters, normal_data, building_table, _, _ = _load_sources()
    after = deepcopy(before)
    slot_before = _slot(before, slot_id)
    state = slot_before.get("state")
    if type(state) is not int:
        raise ValueError("公开招募槽位状态无效，未改变账号")
    if state not in (0, 1):
        if state == 2:
            raise ValueError("该槽位正在招募；不会覆盖旧招募，请选择空闲槽位或先领取")
        if state == 3:
            raise ValueError("该槽位已加急完成；请先领取后再开始新招募")
        raise ValueError("该槽位当前不可招募，请刷新账号数据")
    select_tags = slot_before.get("selectTags")
    if not isinstance(select_tags, list) or select_tags:
        raise ValueError("空闲槽位仍有旧标签状态，拒绝覆盖；请同步账号后重试")
    old_special = slot_before.get("specialTagId", 0)
    if isinstance(old_special, bool) or old_special not in (0, "0", None, ""):
        raise ValueError("空闲槽位仍有旧特殊标签，拒绝覆盖；请同步账号后重试")
    available = _available_tags(slot_before, gacha_table)
    chosen = set(ordinary) | ({special} if special else set())
    if not chosen <= available:
        raise ValueError("请求标签不属于该槽位本轮可选项，未扣资源")

    pool = _candidate_pool(gacha_table, characters, normal_data,
                           duration_sec, ordinary, special)
    fee = _recruit_cost(before, gacha_table, building_table,
                        pool["durationMinutes"], len(chosen))
    status_before = before.get("status")
    if not isinstance(status_before, dict):
        raise ValueError("账号状态缺失，未开始招募")
    licenses = _strict_int(status_before.get("recruitLicense"), "招募许可")
    if licenses < 1:
        raise ValueError("招募许可不足，未开始招募")

    slot_after = _slot(after, slot_id)
    slot_after["state"] = 2
    persisted_tags = ordinary + ([special] if special else [])
    slot_after["selectTags"] = [{"pick": 1, "tagId": str(tag)} for tag in persisted_tags]
    slot_after["specialTagId"] = special
    slot_after["startTs"] = now
    slot_after["durationInSec"] = duration_sec
    slot_after["maxFinishTs"] = now + duration_sec
    slot_after["realFinishTs"] = now + duration_sec
    status_after = after["status"]
    status_after["recruitLicense"] = licenses - 1
    if fee:
        status_after["gold"] = _strict_int(status_after.get("gold"), "龙门币余额") - fee

    response = {"result": 0, "playerDataDelta": _player_delta(after, ("recruit", "status"))}
    committed = _commit(uid, before, after, response, ledger, sequence, fingerprint)
    _LOGGER.info("normal recruit started slot=%d minutes=%d tags=%s special=%d goldCost=%d",
                 slot_id, pool["durationMinutes"], ordinary, special, fee)
    return committed


def _slot_tags(slot: dict) -> tuple[list[int], int]:
    selected = rules.selected_tags_from_slot(slot)
    in_list_special = set(selected) & SPECIAL_TAGS
    if len(in_list_special) > 1:
        raise ValueError("槽位同时保存高级资深和资深标签，拒绝抽取")
    ordinary = [tag for tag in selected if tag not in SPECIAL_TAGS]
    raw_special = slot.get("specialTagId", 0)
    if isinstance(raw_special, bool):
        raise ValueError("槽位特殊标签状态无效，拒绝抽取")
    special = 0
    if raw_special not in (None, 0, "0", ""):
        parsed = rules.selected_tags_from_request({"tagList": [], "specialTagId": raw_special})
        if len(parsed) != 1 or parsed[0] not in SPECIAL_TAGS:
            raise ValueError("槽位特殊标签未映射，拒绝抽取")
        special = parsed[0]
    if in_list_special:
        legacy_special = next(iter(in_list_special))
        if special and special != legacy_special:
            raise ValueError("槽位特殊标签字段互相冲突，拒绝抽取")
        special = legacy_special
    if special and special in ordinary:
        raise ValueError("槽位特殊标签重复，拒绝抽取")
    if len(ordinary) + bool(special) > rules.MAX_SELECTED_TAGS:
        raise ValueError("槽位已选标签超过3个，拒绝抽取")
    return ordinary, special


def _instance_maps(user: dict) -> tuple[dict, dict, dict, dict, dict]:
    troop = user.get("troop")
    building = user.get("building")
    status = user.get("status")
    inventory = user.get("inventory")
    if not all(isinstance(value, dict) for value in (troop, building, status, inventory)):
        raise ValueError("账号干员/基建/状态/库存结构缺失，拒绝抽取")
    chars = troop.get("chars")
    building_chars = building.get("chars")
    groups = troop.get("charGroup")
    if not all(isinstance(value, dict) for value in (chars, building_chars, groups)):
        raise ValueError("账号干员实例结构异常，拒绝抽取")
    return troop, chars, building_chars, groups, inventory


def _next_inst_id(troop: dict, chars: dict, building_chars: dict) -> int:
    value = troop.get("curCharInstId", 1)
    if type(value) is not int or value < 1:
        raise ValueError("下一个干员实例编号无效，拒绝抽取")
    next_id = value
    for records in (chars, building_chars):
        for key in records:
            if not isinstance(key, str) or not key.isascii() or not key.isdigit():
                raise ValueError(f"干员实例编号无效：{key}")
            existing = int(key)
            if existing >= 2_147_483_647:
                raise ValueError("干员实例编号超出支持范围")
            next_id = max(next_id, existing + 1)
    if next_id >= 2_147_483_647:
        raise ValueError("没有可用的干员实例编号")
    return next_id


def _owned_by_id(chars: dict) -> dict[str, tuple[str, dict]]:
    owned: dict[str, tuple[str, dict]] = {}
    for key, record in chars.items():
        if not isinstance(key, str) or not key.isascii() or not key.isdigit() or not isinstance(record, dict):
            raise ValueError("账号干员实例格式异常，拒绝抽取")
        char_id = record.get("charId")
        if not isinstance(char_id, str) or char_id in owned:
            raise ValueError("账号干员编号缺失或重复，拒绝抽取")
        if record.get("instId") not in (None, int(key)):
            raise ValueError("账号干员实例编号与键值不一致，拒绝抽取")
        owned[char_id] = (key, record)
    return owned


def _dex_records(user: dict) -> dict:
    dex = user.get("dexNav")
    if dex is None:
        return {}
    if not isinstance(dex, dict):
        raise ValueError("账号干员图鉴结构异常，拒绝抽取")
    records = dex.get("character")
    if records is None:
        return {}
    if not isinstance(records, dict):
        raise ValueError("账号干员图鉴计数结构异常，拒绝抽取")
    return records


def _acquisition_lower_bounds(user: dict) -> dict:
    ex = user.get("exgachadata")
    if ex is None:
        return {}
    if not isinstance(ex, dict):
        raise ValueError("账号寻访离线记录结构异常，拒绝抽取")
    private = ex.get("_offlineV1")
    if private is None:
        return {}
    if not isinstance(private, dict):
        raise ValueError("账号寻访离线计数结构异常，拒绝抽取")
    lower_bounds = private.get("acquisitionLowerBounds")
    if lower_bounds is None:
        return {}
    if not isinstance(lower_bounds, dict):
        raise ValueError("账号干员获得次数下限结构异常，拒绝抽取")
    return lower_bounds


def _previous_acquisition_count(user: dict, char_id: str,
                                owned_inst_id: int | None) -> tuple[int, bool]:
    records = _dex_records(user)
    record = records.get(char_id)
    if record is None:
        if owned_inst_id is None:
            return 0, False
        _acquisition_lower_bounds(user)
        return 1, True
    if not isinstance(record, dict):
        raise ValueError(f"干员获得次数结构异常：{char_id}，未抽取")
    count = record.get("count")
    if type(count) is not int or count < 1:
        raise ValueError(f"干员获得次数无效：{char_id}，未抽取")
    if owned_inst_id is None:
        raise ValueError(f"干员图鉴有记录但账号未持有：{char_id}，未抽取")
    stored_inst_id = record.get("charInstId")
    if stored_inst_id is not None and stored_inst_id != owned_inst_id:
        raise ValueError(f"干员图鉴实例编号不一致：{char_id}，未抽取")
    return count, False


def _record_acquisition(user: dict, char_id: str, inst_id: int,
                        previous_count: int, used_lower_bound: bool, now: int) -> int:
    dex = user.setdefault("dexNav", {})
    if not isinstance(dex, dict):
        raise ValueError("账号干员图鉴结构异常，未发放")
    records = dex.setdefault("character", {})
    if not isinstance(records, dict):
        raise ValueError("账号干员图鉴计数结构异常，未发放")
    entry = records.setdefault(char_id, {})
    if not isinstance(entry, dict):
        raise ValueError(f"干员获得次数结构异常：{char_id}，未发放")
    acquired = previous_count + 1
    entry.update({"charInstId": inst_id, "count": acquired})
    if used_lower_bound:
        ex = user.setdefault("exgachadata", {})
        if not isinstance(ex, dict):
            raise ValueError("账号寻访离线记录结构异常，未发放")
        private = ex.setdefault("_offlineV1", {})
        if not isinstance(private, dict):
            raise ValueError("账号寻访离线计数结构异常，未发放")
        lower_bounds = private.setdefault("acquisitionLowerBounds", {})
        if not isinstance(lower_bounds, dict):
            raise ValueError("账号干员获得次数下限结构异常，未发放")
        lower_bounds.setdefault(char_id, {
            "source": "owned_without_dex", "baseline": 1, "since": now,
        })
    return acquired


def _preflight_candidates(user: dict, pool: dict, characters: dict, items: dict,
                          voice: dict, now: int) -> tuple[dict[str, int], int]:
    troop, chars, building_chars, groups, inventory = _instance_maps(user)
    status = user["status"]
    for field in ("hggShard", "lggShard"):
        _strict_int(status.get(field, 0), field)
    owned = _owned_by_id(chars)
    _dex_records(user)
    _acquisition_lower_bounds(user)
    next_id = _next_inst_id(troop, chars, building_chars)
    all_ids = [cid for rank in sorted(pool["eligibleByRarity"])
               for cid in pool["eligibleByRarity"][rank]]
    for char_id in all_ids:
        definition = characters.get(char_id)
        if not isinstance(definition, dict):
            raise ValueError(f"公开招募干员资料缺失：{char_id}，未抽取")
        potential = definition.get("potentialItemId")
        if not isinstance(potential, str) or not potential:
            raise ValueError(f"干员信物编号缺失：{char_id}，未抽取")
        token = items.get(potential)
        token_type = token.get("type") or token.get("itemType") if isinstance(token, dict) else None
        if not isinstance(token, dict) or token_type != "MATERIAL":
            raise ValueError(f"干员信物配置无效：{char_id}，未抽取")
        _strict_int(inventory.get(potential, 0), "干员信物库存")
        existing = owned.get(char_id)
        if existing:
            _previous_acquisition_count(user, char_id, int(existing[0]))
        else:
            _previous_acquisition_count(user, char_id, None)
            # Validate every possible new operator before sampling so a broken
            # template cannot turn an invalid outcome into a filtered draw.
            instance = mc._build_char_instance(next_id, char_id, definition,
                                               voice.get(char_id, "JP"), now)
            building_instance = mc._build_building_char(char_id, now)
            if (not isinstance(instance, dict) or instance.get("charId") != char_id
                    or instance.get("instId") != next_id
                    or not isinstance(building_instance, dict)
                    or building_instance.get("charId") != char_id):
                raise ValueError(f"新干员模板无效：{char_id}，未抽取")
    return {char_id: int(value[0]) for char_id, value in owned.items()}, next_id


def _currency(status: dict, item_type: str, count: int) -> dict:
    item_id, field = _CURRENCY_FIELDS[item_type]
    status[field] = _strict_int(status.get(field, 0), field) + count
    return {"type": item_type, "id": item_id, "count": count}


def _grant_result(user: dict, char_id: str, rank: int, characters: dict,
                  items: dict, voice: dict, now: int) -> tuple[dict, dict]:
    troop, chars, building_chars, groups, inventory = _instance_maps(user)
    owned = _owned_by_id(chars)
    status = user["status"]
    item_get = []
    if char_id not in owned:
        previous_count, used_lower_bound = _previous_acquisition_count(user, char_id, None)
        inst_id = _next_inst_id(troop, chars, building_chars)
        definition = characters[char_id]
        operator = mc._build_char_instance(inst_id, char_id, definition,
                                           voice.get(char_id, "JP"), now)
        building_operator = mc._build_building_char(char_id, now)
        chars[str(inst_id)] = operator
        building_chars[str(inst_id)] = building_operator
        groups.setdefault(char_id, {"favorPoint": 0})
        troop["curCharInstId"] = inst_id + 1
        currency = _currency(status, "HGG_SHD", 1)
        item_get.append(currency)
        is_new = 1
        count_source = "new_acquisition"
    else:
        key, existing = owned[char_id]
        inst_id = int(key)
        previous_count, used_lower_bound = _previous_acquisition_count(user, char_id, inst_id)
        if rank <= 3:
            shard_count = 30 if rank == 3 else (5 if rank == 2 else 1)
            currency = _currency(status, "LGG_SHD", shard_count)
        else:
            shard_count = ((10 if previous_count < 6 else 15) if rank == 5
                           else (5 if previous_count < 6 else 8))
            currency = _currency(status, "HGG_SHD", shard_count)
        token = characters[char_id]["potentialItemId"]
        inventory[token] = _strict_int(inventory.get(token, 0), "干员信物库存") + 1
        item_get.extend((currency, {"type": "MATERIAL", "id": token, "count": 1}))
        is_new = 0
        count_source = "owned_without_dex_lower_bound" if used_lower_bound else "dexNav.character"
    acquired_count = _record_acquisition(user, char_id, inst_id,
                                         previous_count, used_lower_bound, now)
    return ({"charId": char_id, "charInstId": inst_id,
             "isNew": is_new, "itemGet": item_get},
            {"previousCount": previous_count, "acquiredCount": acquired_count,
             "source": count_source, "usedLowerBound": used_lower_bound})


def _finish(body: dict, uid: int, before: dict, ledger: dict,
            sequence: int, fingerprint: str, now: int, rng) -> tuple[int, dict]:
    slot_id = _request_slot_id(body)
    slot_before = _slot(before, slot_id)
    state = slot_before.get("state")
    if type(state) is not int or state not in (2, 3):
        raise ValueError("该槽位没有待领取的公开招募结果；未抽取或改变账号")
    finish_ts = slot_before.get("realFinishTs")
    if type(finish_ts) is not int or finish_ts <= 0 or finish_ts > now:
        raise ValueError("公开招募尚未完成，未抽取或改变账号")
    duration_sec = _strict_int(slot_before.get("durationInSec"), "槽位招募时长", minimum=1)
    ordinary, special = _slot_tags(slot_before)
    gacha_table, characters, normal_data, _, items, voice = _load_sources()
    pool = _candidate_pool(gacha_table, characters, normal_data,
                           duration_sec, ordinary, special)
    _preflight_candidates(before, pool, characters, items, voice, now)

    ranks = sorted(pool["eligibleByRarity"])
    weights = [pool["rankWeights"][rank] for rank in ranks]
    weight_total = math.fsum(weights)
    normalized_weights = [weight / weight_total for weight in weights]
    rank = rng.choices(ranks, weights=normalized_weights, k=1)[0]
    char_id = rng.choice(pool["eligibleByRarity"][rank])
    after = deepcopy(before)
    result, acquisition = _grant_result(after, char_id, rank, characters, items, voice, now)
    slot_after = _slot(after, slot_id)
    slot_after["state"] = 1
    slot_after["selectTags"] = []
    slot_after["specialTagId"] = 0
    response = {
        "result": 0,
        "playerDataDelta": _player_delta(
            after, ("recruit", "status", "troop", "building", "inventory",
                    "dexNav", "exgachadata")),
        "charGet": result,
    }
    committed = _commit(uid, before, after, response, ledger, sequence, fingerprint)
    _LOGGER.info("normal recruit claimed slot=%d rank=%d charId=%s new=%d acquisitions=%d->%d "
                 "countSource=%s tags=%s special=%d policy=%s",
                 slot_id, rank, char_id, result["isNew"], acquisition["previousCount"],
                 acquisition["acquiredCount"], acquisition["source"], ordinary,
                 special, DRAW_POLICY)
    return committed


def _boost(body: dict, uid: int, before: dict, ledger: dict,
           sequence: int, fingerprint: str, now: int) -> tuple[int, dict]:
    slot_id = _request_slot_id(body)
    buy = body.get("buy")
    after, response = rules.apply_fast_finish_ticket(before, slot_id, buy, now=now)
    committed = _commit(uid, before, after, response, ledger, sequence, fingerprint)
    _LOGGER.info("normal recruit boosted slot=%d buy=%d", slot_id, buy)
    return committed


def handle(path: str, body: dict, uid: int | None = None,
           session: str | None = None, seqnum: str | None = None, *,
           now: int | None = None, rng=None) -> tuple[int, dict]:
    """Handle start, finish, and ticket-backed boost paths completely.

    ``session`` and ``seqnum`` share the shim's item-route idempotency ledger.
    They are required for account-changing requests so a retry is distinguishable
    from a new draw on a reused slot.
    """
    route = path.split("?", 1)[0] if isinstance(path, str) else ""
    if route not in PATHS:
        raise ValueError("未知公开招募路由")
    if not isinstance(body, dict):
        raise ValueError("公开招募请求必须是对象")
    request_now = int(time.time()) if now is None else _strict_int(now, "当前时间", minimum=1)
    began = _begin_request(uid, route, body, session, seqnum)
    before, ledger, sequence, fingerprint = began
    if before is None:
        return 200, ledger
    random_source = rng if rng is not None else secrets.SystemRandom()
    if route == START_PATH:
        return _start(body, uid, before, ledger, sequence, fingerprint, request_now)
    if route == FINISH_PATH:
        return _finish(body, uid, before, ledger, sequence, fingerprint,
                       request_now, random_source)
    return _boost(body, uid, before, ledger, sequence, fingerprint, request_now)
