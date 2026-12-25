"""Exact pool details and atomic ordinary headhunting routes.

Every request resolves exactly data/gacha/<poolId>.json. Never substitute DEFAULT
or infer a current pool's roster from gacha_table/banner data. Draws never fall
through to the older Java implementation. Unsupported special rules fail before
account writes; ordinary draws are calculated and saved as one backed-up change.
"""
from __future__ import annotations

import json
import math
import re
import time
from copy import deepcopy
from pathlib import Path

from . import mailcore as mc


DETAIL_PATH = "/gacha/getPoolDetail"
DRAW_PATHS = {"/gacha/advancedGacha", "/gacha/tenAdvancedGacha"}
BOOST_NORMAL_PATH = "/gacha/boostNormalGacha"
NORMAL_PATHS = {"/gacha/normalGacha", "/gacha/finishNormalGacha", BOOST_NORMAL_PATH}
PATHS = DRAW_PATHS | {DETAIL_PATH} | NORMAL_PATHS
POOL_DIR = Path(mc.EXCEL_DIR).parent / "gacha"
_POOL_ID = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,127}\Z")
_TOLERANCE = 1e-6


def _rarity(value) -> int:
    if type(value) is int and 0 <= value <= 5:
        return value
    if isinstance(value, str) and re.fullmatch(r"TIER_[1-6]", value):
        return int(value[-1]) - 1
    raise ValueError("干员星级配置异常")


def _probability(value, label: str) -> float:
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError(f"{label}概率配置异常")
    return float(value)


def _char_list(value, rank: int, characters: dict, label: str) -> set[str]:
    if not isinstance(value, list) or not value:
        raise ValueError(f"{label}干员列表缺失")
    result = set()
    for char_id in value:
        if not isinstance(char_id, str) or not char_id.startswith("char_"):
            raise ValueError(f"{label}含无效干员编号")
        definition = characters.get(char_id)
        if (not isinstance(definition, dict) or not definition.get("phases")
                or definition.get("isNotObtainable")):
            raise ValueError(f"{label}含不可发放干员：{char_id}")
        if _rarity(definition.get("rarity")) != rank:
            raise ValueError(f"{label}干员星级不匹配：{char_id}")
        if char_id in result:
            raise ValueError(f"{label}含重复干员：{char_id}")
        result.add(char_id)
    return result


def validate_pool(pool_id: str, pool: dict, characters: dict) -> dict:
    """Validate the exact detail's eligible roster and per-character UP entries.

    Return a compact report without mutating either input. UP percent is per
    character (e.g. two 0.25 entries mean 50% of their rarity), not a group rate.
    This validates declared data; it does not claim Java implements those odds.
    """
    if not isinstance(pool, dict) or not isinstance(characters, dict):
        raise ValueError("卡池或干员配置不是对象")
    for id_key in ("poolId", "gachaPoolId"):
        if id_key in pool and pool[id_key] != pool_id:
            raise ValueError("卡池详情编号与所选卡池不一致")
    detail = pool.get("detailInfo")
    if not isinstance(detail, dict):
        raise ValueError("卡池详情缺失")
    available = detail.get("availCharInfo")
    groups = available.get("perAvailList") if isinstance(available, dict) else None
    if not isinstance(groups, list) or not groups:
        raise ValueError("卡池可抽取名单缺失")
    roster = {}
    total = 0.0
    for group in groups:
        if not isinstance(group, dict):
            raise ValueError("卡池星级分组异常")
        rank = group.get("rarityRank")
        if type(rank) is not int or not 0 <= rank <= 5 or rank in roster:
            raise ValueError("卡池星级分组无效或重复")
        probability = _probability(group.get("totalPercent"), "星级")
        roster[rank] = _char_list(group.get("charIdList"), rank, characters, "可抽取名单")
        total += probability
    if not math.isclose(total, 1.0, abs_tol=_TOLERANCE, rel_tol=0):
        raise ValueError("卡池星级概率总和不为100%")

    up_info = detail.get("upCharInfo")
    if up_info is None:
        up_groups = []
    elif isinstance(up_info, dict) and isinstance(up_info.get("perCharList"), list):
        up_groups = up_info["perCharList"]
    else:
        raise ValueError("卡池UP配置异常")
    up_by_rank = {}
    up_probability = {}
    for group in up_groups:
        if not isinstance(group, dict):
            raise ValueError("卡池UP分组异常")
        rank = group.get("rarityRank")
        if type(rank) is not int or rank not in roster:
            raise ValueError("UP星级不在可抽取名单中")
        ids = _char_list(group.get("charIdList"), rank, characters, "UP名单")
        if not ids <= roster[rank]:
            raise ValueError("UP干员不在所选卡池可抽取名单中")
        prior = up_by_rank.setdefault(rank, set())
        if prior & ids:
            raise ValueError("UP干员分组重复")
        prior.update(ids)
        if "count" in group and (type(group["count"]) is not int or group["count"] != len(ids)):
            raise ValueError("卡池UP人数配置不一致")
        probability = _probability(group.get("percent"), "UP")
        up_probability[rank] = up_probability.get(rank, 0.0) + probability * len(ids)
        if up_probability[rank] > 1 + _TOLERANCE:
            raise ValueError("卡池同星级UP概率超过100%")
    return {"poolId": pool_id,
            "eligibleByRarity": {rank: len(ids) for rank, ids in roster.items()},
            "upByRarity": {rank: sorted(ids) for rank, ids in up_by_rank.items()}}


def load_pool(pool_id, *, pool_dir: Path | str | None = None,
              characters: dict | None = None) -> tuple[dict, dict]:
    """Read only the selected pool file, rejecting missing/corrupt data early."""
    if (not isinstance(pool_id, str) or not _POOL_ID.fullmatch(pool_id)
            or pool_id.upper() == "DEFAULT"):
        raise ValueError("无效的卡池编号；不会使用默认卡池替代")
    directory = Path(pool_dir) if pool_dir is not None else POOL_DIR
    path = directory / f"{pool_id}.json"
    try:
        with path.open(encoding="utf-8-sig") as fh:
            pool = json.load(fh)
    except FileNotFoundError as exc:
        raise ValueError(f"所选卡池 {pool_id} 缺少真实详情，已停止寻访且未扣费；不会替换为默认卡池") from exc
    except (OSError, ValueError) as exc:
        raise ValueError(f"所选卡池 {pool_id} 详情不可读，已停止寻访且未扣费") from exc
    try:
        report = validate_pool(pool_id, pool, characters if characters is not None else mc.load_characters())
    except ValueError as exc:
        raise ValueError(f"所选卡池 {pool_id} 数据不一致，已停止寻访且未扣费：{exc}") from exc
    return pool, report


def handle(path: str, body: dict, uid: int | None = None, *,
           session: str | None = None, seqnum: str | None = None) -> tuple[int, dict] | None:
    """Handle completely; no draw is allowed to fall through to Java."""
    route = path.split("?", 1)[0]
    if route not in PATHS:
        raise ValueError("未知卡池兼容路由")
    if not isinstance(body, dict):
        raise ValueError("卡池请求必须是对象")
    if route in NORMAL_PATHS:
        from . import normalrecruitroutes
        return normalrecruitroutes.handle(route, body, uid, session=session, seqnum=seqnum)
    pool, _ = load_pool(body.get("poolId"))
    if route == DETAIL_PATH:
        return 200, deepcopy(pool)
    if type(uid) is not int or uid <= 0:
        raise ValueError("寻访账号未登录，未扣费")
    from . import gachaengine

    table = mc._load_json("gacha_table.json")
    matches = [entry for entry in table.get("gachaPoolClient", [])
               if entry.get("gachaPoolId") == body["poolId"]]
    if len(matches) != 1:
        raise ValueError("卡池规则元数据缺失或重复，未扣费")
    now = int(time.time())
    # Reject unsupported/time-closed rules before looking up any account.
    gachaengine._rule(body["poolId"], pool, matches[0], now)
    gachaengine.payment_plan(matches[0]["gachaRuleType"],
                             1 if route.endswith("/advancedGacha") else 10,
                             body.get("useTkt"))
    characters = mc.load_characters()
    voice = mc.load_charword().get("charDefaultTypeDict") or {}

    def character_factory(inst_id, char_id, definition, gain_time):
        result = mc._build_char_instance(inst_id, char_id, definition,
                                         voice.get(char_id, "JP"), gain_time)
        # The shared GM constructor predates string PHASE_n table values.
        for skill, source in zip(result["skills"], definition.get("skills") or []):
            skill["unlock"] = int((source.get("unlockCond") or {}).get("phase") in (0, "PHASE_0"))
        return result

    before = mc.get_user_json(uid)
    after, response = gachaengine.apply(
        before, body, pool, matches[0], characters, mc.load_items(),
        draw_count=1 if route.endswith("/advancedGacha") else 10, now=now,
        character_factory=character_factory, building_factory=mc._build_building_char)
    mc._save_module_change(uid, before, after, "advanced_gacha")
    return 200, response
