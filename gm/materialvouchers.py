"""Verified fixed-output VOUCHER_MGACHA items; no account IO or random pools."""
from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
import json
from pathlib import Path

DETAIL_PATH = "/depot/getMaterialVoucherDetail"
USE_PATH = "/depot/useMaterialVoucher"
PATHS = {DETAIL_PATH, USE_PATH}


@lru_cache(maxsize=1)
def _fixed_data() -> dict:
    with (Path(__file__).parent / "data" / "fixed_material_vouchers.json").open(encoding="utf-8-sig") as stream:
        return json.load(stream)


def _reward(item_id, tables: dict) -> dict:
    items = tables.get("item_table", {}).get("items", {})
    definition = items.get(item_id) if isinstance(item_id, str) else None
    rewards = _fixed_data().get(item_id) if isinstance(item_id, str) else None
    if (not isinstance(definition, dict) or definition.get("itemType") != "VOUCHER_MGACHA"
            or not isinstance(rewards, list) or len(rewards) != 1):
        raise ValueError("该兑换券尚无已核实的奖励配置，本次未消耗")
    reward = rewards[0]
    if (not isinstance(reward, dict) or reward.get("id") != "4001"
            or reward.get("type") != "GOLD" or type(reward.get("count")) is not int
            or reward["count"] <= 0 or items.get("4001", {}).get("itemType") != "GOLD"):
        raise ValueError("固定兑换奖励配置异常，本次未消耗")
    return reward


def apply(user: dict, path: str, body: dict, tables: dict, *, now: int) -> tuple[dict, dict]:
    # Reuse exact-slot, expiry and strict integer rules from existing voucher routes.
    from . import itemroutes as ir

    item_id = body.get("itemId")
    reward = _reward(item_id, tables)
    if path == DETAIL_PATH:
        # Native detail request has no instId. Availability is checked at use.
        return deepcopy(user), {"info": {
            "voucherId": item_id, "pickNum": 1, "picId": "",
            "startTime": 0, "endTime": -1,
            "pool": [{"itemId": reward["id"], "itemType": reward["type"],
                      "itemNum": reward["count"], "weight": 1,
                      "groupId": "0", "sortId": 0}],
        }}
    if path != USE_PATH:
        raise ValueError("未知固定兑换券路由")
    count = ir._integer(body.get("count"), "使用数量", minimum=1)
    if count > 99:
        raise ValueError("单次最多使用99个，请分批兑换")
    slot = ir._slot(body.get("instId"))
    source, owned = ir._stock(user, item_id, slot, now)
    if count > owned:
        raise ValueError("兑换券数量不足，本次未消耗")
    status = user.get("status")
    if not isinstance(status, dict):
        raise ValueError("账号货币数据异常，本次未消耗")
    gold = ir._integer(status.get("gold"), "龙门币余额")
    total = count * reward["count"]
    after = deepcopy(user)
    ir._consume(after, item_id, slot, source, count)
    after["status"]["gold"] = gold + total
    # Send the authoritative changed slot (including count 0), and currency.
    modified = {key: deepcopy(after[key]) for key in (source, "status")}
    response = {"itemGet": [{"id": reward["id"], "type": reward["type"],
                              "count": total, "charGet": None}],
                "playerDataDelta": {"modified": modified, "deleted": {}}}
    return after, response
