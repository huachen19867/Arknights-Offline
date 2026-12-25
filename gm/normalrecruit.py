"""Evidence-bounded ordinary recruitment helpers.

Candidate eligibility is derived from the pinned gacha_table.recruitDetail,
character_table and gacha_table rarity tables. This module deliberately does
not model base rarity odds or probabilistic tag loss: neither is established by
the local tables or the inspected request metadata.

The functions are pure with respect to account persistence. Route owners may
call :func:`filter_candidates` before choosing a result and
:func:`apply_fast_finish_ticket` to prepare an atomic account delta.
"""
from __future__ import annotations

import re
from copy import deepcopy


MAX_SELECTED_TAGS = 3
SECONDS_PER_MINUTE = 60
FAST_FINISH_ITEM_ID = "7002"
FAST_FINISH_STATUS_FIELD = "instantFinishTicket"

_PROFESSION_BY_TAG = {
    1: "PIONEER",
    2: "WARRIOR",
    3: "TANK",
    4: "MEDIC",
    5: "SNIPER",
    6: "CASTER",
    7: "SUPPORT",
    8: "SPECIAL",
}
_POSITION_BY_TAG = {9: "MELEE", 10: "RANGED"}
_SPECIAL_TAGS = {11, 14}
_UNMAPPED_TAGS = {1012, 1013}
_DETAIL_SEPARATOR = "--------------------"


def _tag_id(value, label="标签") -> int:
    if type(value) is int:
        result = value
    elif isinstance(value, str) and re.fullmatch(r"\d+", value):
        result = int(value)
    else:
        raise ValueError(f"{label}编号无效")
    if result <= 0:
        raise ValueError(f"{label}编号无效")
    return result


def _duration_minutes(duration_sec: int, time_rows: list, rarity_table: dict) -> tuple[int, int]:
    if type(duration_sec) is not int or duration_sec <= 0:
        raise ValueError("公开招募时长必须是正整数秒")
    if duration_sec % SECONDS_PER_MINUTE:
        raise ValueError("公开招募时长必须是整分钟")
    minutes = duration_sec // SECONDS_PER_MINUTE
    time_values = sorted({row.get("timeLength") for row in time_rows
                          if isinstance(row, dict) and type(row.get("timeLength")) is int})
    if not time_values:
        raise ValueError("公开招募时长表缺失有效档位")
    max_minutes = time_values[-1]
    if minutes < time_values[0] or minutes > max_minutes:
        raise ValueError(f"公开招募时长须在{time_values[0]}分钟至表内上限{max_minutes}分钟之间")
    if minutes not in time_values:
        raise ValueError("公开招募时长必须使用招募表中的10分钟档位")
    if str(minutes) not in rarity_table:
        raise ValueError(f"固定招募表没有{minutes}分钟的稀有度档位")
    return minutes, max_minutes


def roster_from_recruit_detail(recruit_detail: str, characters: dict) -> dict[int, list[dict]]:
    """Map the displayed fixed-version recruit roster to character records.

    Every name must map to one character of the star rank shown in the detail,
    and every mapped character must expose its own potential item id. The
    detail is the roster authority; ``isNotObtainable`` is not used to exclude
    rows because the detail explicitly includes green-highlighted recruitable
    operators.
    """
    if not isinstance(recruit_detail, str) or not isinstance(characters, dict):
        raise ValueError("公开招募名单或干员表格式无效")
    text = recruit_detail.replace("\\n", "\n").replace("\r", "")
    roster: dict[int, list[dict]] = {}
    seen_ids: set[str] = set()
    for section in text.split(_DETAIL_SEPARATOR):
        heading = re.search(r"(?m)^(★+)$", section)
        if not heading:
            continue
        rank = len(heading.group(1)) - 1
        if rank in roster:
            raise ValueError(f"公开招募名单重复星级分组：{rank}")
        names_text = re.sub(r"<[^>]*>", "", section[heading.end():])
        names = [name.strip() for name in re.split(r"[/／]", names_text) if name.strip()]
        rows = []
        for name in names:
            matches = [
                (char_id, row) for char_id, row in characters.items()
                if isinstance(row, dict)
                and row.get("name") == name
                and row.get("rarity") == f"TIER_{rank + 1}"
            ]
            if len(matches) != 1:
                raise ValueError(
                    f"公开招募干员无法按名称与星级唯一映射：rank={rank}, name={name}"
                )
            char_id, row = matches[0]
            if char_id in seen_ids:
                raise ValueError(f"公开招募名单包含重复干员：{char_id}")
            potential_item_id = row.get("potentialItemId")
            if not isinstance(potential_item_id, str) or not potential_item_id:
                raise ValueError(f"干员缺少潜能物品编号：{char_id}")
            seen_ids.add(char_id)
            rows.append({
                "charId": char_id,
                "rarityRank": rank,
                "potentialItemId": potential_item_id,
            })
        roster[rank] = rows
    if set(roster) != set(range(6)):
        raise ValueError("固定公开招募名单缺少完整的六档星级分组")
    return roster


def selected_tags_from_slot(slot: dict) -> list[int]:
    """Return selected tags whose persisted ``pick`` flag remains true."""
    if not isinstance(slot, dict):
        raise ValueError("公开招募槽位数据缺失")
    entries = slot.get("selectTags")
    if not isinstance(entries, list):
        raise ValueError("公开招募槽位缺少已选标签")
    selected = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("公开招募槽位标签结构异常")
        pick = entry.get("pick", 1)
        if pick not in (0, 1, False, True):
            raise ValueError("公开招募槽位标签状态异常")
        if bool(pick):
            selected.append(_tag_id(entry.get("tagId")))
    if len(selected) != len(set(selected)):
        raise ValueError("公开招募槽位包含重复已选标签")
    return selected


def selected_tags_from_request(body: dict) -> list[int]:
    """Normalize the native start request's ``tagList`` and ``specialTagId``.

    The client declares both fields separately. Callers should persist the
    returned IDs in the slot's ``selectTags`` so the later finish request,
    which carries only ``slotId``, has the same selected-tag contract.
    """
    if not isinstance(body, dict):
        raise ValueError("公开招募请求格式无效")
    raw_tags = body.get("tagList", [])
    if not isinstance(raw_tags, list):
        raise ValueError("公开招募tagList必须是编号列表")
    tags = [_tag_id(value) for value in raw_tags]
    raw_special = body.get("specialTagId", 0)
    if raw_special not in (None, 0, "0", ""):
        tags.append(_tag_id(raw_special, "特殊标签"))
    tags = list(dict.fromkeys(tags))
    if len(tags) > MAX_SELECTED_TAGS:
        raise ValueError("公开招募最多选择3个标签")
    return tags


def filter_candidates(gacha_table: dict, characters: dict, *, duration_sec: int,
                      selected_tag_ids=(), special_tag_id=0) -> dict:
    """Return exact eligible candidates grouped by rarity, without drawing.

    ``duration_sec`` follows the client/server ``durationInSec`` field. The
    fixed table is keyed by minutes in 10-minute steps. Special tags 11 and 14
    are accepted only at the documented 9-hour setting and use
    ``specialTagRarityTable`` as a rank override. Ordinary tags are an AND
    intersection. If the intersection is empty, the result flags that a
    separately evidenced tag-drop policy is required; this function does not
    discard tags or invent a fallback.

    Tags 1012/1013 are explicitly rejected because the fixed character table
    has no supported sex mapping. This keeps them from silently becoming an
    unrestricted draw.
    """
    if not isinstance(gacha_table, dict):
        raise ValueError("招募规则表格式无效")
    rarity_table = gacha_table.get("recruitRarityTable")
    if not isinstance(rarity_table, dict):
        raise ValueError("招募稀有度时长表缺失")
    recruit_pool = gacha_table.get("recruitPool")
    time_rows = recruit_pool.get("recruitTimeTable") if isinstance(recruit_pool, dict) else None
    if not isinstance(time_rows, list):
        raise ValueError("公开招募时长表缺失")
    duration_minutes, max_duration_minutes = _duration_minutes(duration_sec, time_rows, rarity_table)
    constants = recruit_pool.get("recruitConstants") or {}
    declared_max = constants.get("maxRecruitTime") if isinstance(constants, dict) else None
    if type(declared_max) is not int or declared_max != max_duration_minutes:
        raise ValueError("公开招募时长上限与固定档位不一致")

    if selected_tag_ids is None:
        selected_tag_ids = ()
    if not isinstance(selected_tag_ids, (list, tuple, set)):
        raise ValueError("已选标签必须是编号列表")
    tags = [_tag_id(value) for value in selected_tag_ids]
    if isinstance(selected_tag_ids, set):
        tags.sort()
    if special_tag_id not in (None, 0, "0", ""):
        tags.append(_tag_id(special_tag_id, "特殊标签"))
    tags = list(dict.fromkeys(tags))
    if len(tags) > MAX_SELECTED_TAGS:
        raise ValueError("公开招募最多选择3个标签")
    unsupported = sorted(set(tags) & _UNMAPPED_TAGS)
    if unsupported:
        raise ValueError("性别标签尚无本地干员映射，未开始招募")

    known_tags = {row.get("tagId"): row.get("tagName")
                  for row in (gacha_table.get("gachaTags") or [])
                  if isinstance(row, dict) and type(row.get("tagId")) is int
                  and isinstance(row.get("tagName"), str)}
    unknown = sorted(set(tags) - set(known_tags))
    if unknown:
        raise ValueError(f"固定招募表未定义标签：{unknown}")

    special_tags = sorted(set(tags) & _SPECIAL_TAGS)
    if len(special_tags) > 1:
        raise ValueError("高级资深与资深标签不能同时应用固定保底规则")
    guaranteed_ranks = None
    if special_tags:
        if duration_minutes != max_duration_minutes:
            raise ValueError("高级资深/资深标签的固定保底仅在9小时招募中成立")
        special_table = gacha_table.get("specialTagRarityTable")
        values = special_table.get(str(special_tags[0])) if isinstance(special_table, dict) else None
        if not isinstance(values, list) or not values:
            raise ValueError("固定表缺少特殊标签稀有度规则")
        if any(type(value) is not int or not 0 <= value <= 5 for value in values):
            raise ValueError("特殊标签稀有度规则异常")
        guaranteed_ranks = set(values)

    table_row = rarity_table[str(duration_minutes)]
    if not isinstance(table_row, dict):
        raise ValueError("公开招募时长稀有度档位异常")
    start, end = table_row.get("rarityStart"), table_row.get("rarityEnd")
    if (type(start) is not int or type(end) is not int
            or not 0 <= start <= end <= 5):
        raise ValueError("公开招募稀有度边界异常")
    allowed_ranks = set(range(start, end + 1))
    if guaranteed_ranks is not None:
        allowed_ranks = guaranteed_ranks

    roster = roster_from_recruit_detail(gacha_table.get("recruitDetail"), characters)
    candidates_by_rank = {rank: [dict(row) for row in roster[rank]]
                          for rank in sorted(allowed_ranks)}
    profession_tags = {tag: profession for tag, profession in _PROFESSION_BY_TAG.items()}
    position_tags = dict(_POSITION_BY_TAG)
    ordinary_tags = [tag for tag in tags if tag not in _SPECIAL_TAGS]
    for tag_id in ordinary_tags:
        if tag_id in profession_tags:
            candidates_by_rank = {
                rank: [candidate for candidate in rows
                       if characters[candidate["charId"]].get("profession") == profession_tags[tag_id]]
                for rank, rows in candidates_by_rank.items()
            }
        elif tag_id in position_tags:
            candidates_by_rank = {
                rank: [candidate for candidate in rows
                       if characters[candidate["charId"]].get("position") == position_tags[tag_id]]
                for rank, rows in candidates_by_rank.items()
            }
        else:
            tag_name = known_tags[tag_id]
            candidates_by_rank = {
                rank: [candidate for candidate in rows
                       if tag_name in (characters[candidate["charId"]].get("tagList") or [])]
                for rank, rows in candidates_by_rank.items()
            }

    candidates_by_rank = {rank: rows for rank, rows in candidates_by_rank.items() if rows}
    flat = [candidate for rank in sorted(candidates_by_rank)
            for candidate in candidates_by_rank[rank]]
    empty_reason = None
    if not flat:
        empty_reason = (
            "selected_tags_have_no_intersection; tag-drop weighting is unsupported"
            if ordinary_tags else "no_candidates_in_the_allowed_rarity_range"
        )
    return {
        "durationSeconds": duration_sec,
        "durationMinutes": duration_minutes,
        "selectedTagIds": tags,
        "eligibleByRarity": candidates_by_rank,
        "candidateIds": [row["charId"] for row in flat],
        "candidateCount": len(flat),
        "requiresTagDropPolicy": not bool(flat) and bool(ordinary_tags),
        "emptyReason": empty_reason,
        "drawPolicy": "candidate filtering only; base rarity odds and tag-drop weights are not modeled",
    }


def filter_slot_candidates(gacha_table: dict, characters: dict, slot: dict) -> dict:
    """Convenience entry point for finish handlers using a persisted slot."""
    if not isinstance(slot, dict):
        raise ValueError("公开招募槽位数据缺失")
    return filter_candidates(
        gacha_table,
        characters,
        duration_sec=slot.get("durationInSec"),
        selected_tag_ids=selected_tags_from_slot(slot),
    )


def apply_fast_finish_ticket(user_data: dict, slot_id: int, buy: int, *, now: int) -> tuple[dict, dict]:
    """Prepare a ticket-backed fast-finish account change without persistence.

    The client declares ``BoostNormalGachaRequest(slotId, buy)`` and item 7002
    is ``TKT_INST_FIN`` mapped locally to ``status.instantFinishTicket``. Only
    the no-purchase path (``buy == 0``) is implemented. A paid/purchase branch
    is rejected unchanged until the exact ``buy`` semantics and cost have been
    captured; this function never invents a price or spends another currency.
    """
    if not isinstance(user_data, dict):
        raise ValueError("账号数据格式无效，未加急")
    if type(slot_id) is not int or slot_id < 0:
        raise ValueError("公开招募槽位编号无效，未加急")
    if type(buy) is not int or buy not in (0, 1):
        raise ValueError("加急购买标记无效，未加急")
    if buy != 0:
        raise ValueError("付费购买加急许可的协议/费用尚未取证，未改变槽位或消耗道具")
    if type(now) is not int or now <= 0:
        raise ValueError("加急时间无效，未加急")

    staged = deepcopy(user_data)
    recruit = staged.get("recruit")
    normal = recruit.get("normal") if isinstance(recruit, dict) else None
    slots = normal.get("slots") if isinstance(normal, dict) else None
    slot_key = str(slot_id)
    slot = slots.get(slot_key) if isinstance(slots, dict) else None
    if not isinstance(slot, dict):
        raise ValueError("公开招募槽位不存在，未加急")
    if slot.get("state") != 2:
        raise ValueError("只有进行中的公开招募可以加急，未改变账号数据")
    finish_ts = slot.get("realFinishTs")
    if type(finish_ts) is not int or finish_ts <= now:
        raise ValueError("招募已结束或结束时间无效，请直接领取，未加急")
    status = staged.get("status")
    if not isinstance(status, dict):
        raise ValueError("账号缺少加急许可状态，未加急")
    tickets = status.get(FAST_FINISH_STATUS_FIELD)
    if type(tickets) is not int or tickets < 1:
        raise ValueError("加急许可不足，未改变槽位或消耗道具")

    status[FAST_FINISH_STATUS_FIELD] = tickets - 1
    slot["state"] = 3
    slot["realFinishTs"] = now
    response = {
        "result": 0,
        "playerDataDelta": {
            "modified": {
                "recruit": {"normal": {"slots": {
                    slot_key: {"state": 3, "realFinishTs": now}
                }}},
                "status": {FAST_FINISH_STATUS_FIELD: tickets - 1},
            },
            "deleted": {},
        }
    }
    return staged, response
