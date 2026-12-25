#!/usr/bin/env python3
"""Arknights_mine GM 后台 · 邮件核心

职责：
  * MySQL 连接与账号/邮件读写
  * 道具发放（严格对齐服务端 Admin.java 的 GM_GiveItem 映射）
  * 邮件对象的构造（字段名来自对客户端 global-metadata.dat 的提取）

被两个进程共用：
  * gm/shim.py   —— 拦截客户端发来的 /mail/* 请求
  * gm/server.py          —— GM 网页后台与每日定时投递
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from functools import lru_cache
from copy import deepcopy
from datetime import datetime
from pathlib import Path

import pymysql

try:
    from . import modules
except ImportError:  # server.py may also be launched directly from gm/.
    import modules

# ---------------------------------------------------------------- 配置

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

DB = dict(
    host="127.0.0.1",
    port=int(os.getenv("ARK_DB_PORT", "3306")),
    user=os.getenv("ARK_DB_USER", ""),
    password=os.getenv("ARK_DB_PASSWORD", ""),
    database=os.getenv("ARK_DB_DATABASE", "arknights"),
    charset="utf8mb4",
    autocommit=True,
)

EXCEL_DIR = os.path.join(
    ROOT, "server", "LocalArknights", "LocalArknights_rootlocation", "data", "excel"
)

EXCEL_DIR = os.environ.get("ARK_EXCEL_DIR", EXCEL_DIR)

# 系统邮件默认有效期（天）
DEFAULT_EXPIRE_DAYS = 30

# 快照用：itemId -> {name, type, rarity}
_items_cache: dict | None = None


# ---------------------------------------------------------------- 连接

def connect():
    if not DB["user"] or not DB["password"]:
        raise RuntimeError("Define ARK_DB_USER and ARK_DB_PASSWORD before accessing the database")
    return pymysql.connect(**DB)


def _rows(sql: str, args=None):
    with connect() as conn:
        with conn.cursor(pymysql.cursors.DictCursor) as cur:
            cur.execute(sql, args)
            return cur.fetchall()


def _exec(sql: str, args=None):
    with connect() as conn:
        with conn.cursor() as cur:
            return cur.execute(sql, args)


# ---------------------------------------------------------------- 账号

def list_accounts():
    return _rows("SELECT uid, phone, secret, ban, "
                 "JSON_LENGTH(user) AS user_keys FROM account ORDER BY uid")


def find_by_phone(phone: str):
    r = _rows("SELECT * FROM account WHERE phone=%s", (phone,))
    return r[0] if r else None


def find_by_secret(secret: str):
    if not secret:
        return None
    r = _rows("SELECT * FROM account WHERE secret=%s", (secret,))
    return r[0] if r else None


def get_user_json(uid: int) -> dict:
    r = _rows("SELECT user FROM account WHERE uid=%s", (uid,))
    if not r:
        raise KeyError(f"uid {uid} 不存在")
    raw = r[0]["user"]
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8")
    return json.loads(raw) if raw else {}


def set_user_json(uid: int, data: dict):
    _exec("UPDATE account SET user=%s WHERE uid=%s", (json.dumps(data, ensure_ascii=False), uid))


def gm_apply_with_retry(uid: int, mutate, reason: str, *, attempts: int = 5):
    """GM 侧可安全重放的操作（加法/幂等）在并发冲突时重读快照重试。

    游戏客户端在线时 rlv2 等保存频繁，单次守卫写可能撞上"账号已被更新"；
    GM 发放/练度/清理都是加法或幂等操作，重读后重放结果一致，直接重试
    而不是把冲突抛给面板。mutate(user) 原地修改并返回是否可能有变化。
    """
    last_error: RuntimeError | None = None
    for _ in range(max(1, attempts)):
        user = get_user_json(uid)
        before = deepcopy(user)
        changed = mutate(user)
        if changed is False or (changed is not None and not changed and user == before):
            return None
        try:
            return set_user_json_guarded(uid, before, user, reason)
        except RuntimeError as exc:
            last_error = exc
            continue
    raise RuntimeError("账号数据并发更新频繁，多次重试后仍失败，请稍后再试或关闭游戏后操作")


def gm_apply_mails_with_retry(uid: int, mutate, reason: str, *, attempts: int = 5):
    """邮件列的同款重试版：mutate(mails) 返回新列表。"""
    last_error: RuntimeError | None = None
    for _ in range(max(1, attempts)):
        mails = get_mails(uid)
        after = mutate(list(mails))
        if after == mails:
            return None
        try:
            return set_mails_guarded(uid, mails, after, reason)
        except RuntimeError as exc:
            last_error = exc
            continue
    raise RuntimeError("邮件状态并发更新频繁，多次重试后仍失败，请稍后再试")


def set_user_json_guarded(uid: int, before: dict, after: dict, reason: str = "gm_grant"):
    """GM 直发通道的行锁快照核对写。

    与 _save_module_change 同一并发语义：锁行、与快照比对，期间账号被
    游戏（肉鸽保存等）或其它 GM 操作更新过就拒绝覆盖并抛 RuntimeError，
    调用方提示重试。写前备份同目录。GM 后台只应通过本函数写整档 user。
    """
    if before == after:
        return None
    after_json = json.dumps(after, ensure_ascii=False, separators=(',', ':'))
    with connect() as conn:
        conn.begin()
        try:
            with conn.cursor(pymysql.cursors.DictCursor) as cur:
                cur.execute("SELECT user FROM account WHERE uid=%s FOR UPDATE", (uid,))
                row = cur.fetchone()
                if not row:
                    raise KeyError(f"uid {uid} 不存在")
                raw = row["user"]
                if isinstance(raw, (bytes, bytearray)):
                    raw = raw.decode("utf-8")
                current = json.loads(raw) if raw else {}
                if current != before:
                    raise RuntimeError("账号数据已被游戏或其他操作更新，本次未写入，请重试。")
                backup_dir = Path(HERE) / "backups"
                backup_dir.mkdir(parents=True, exist_ok=True)
                stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
                backup = backup_dir / f"{stamp}-uid{int(uid)}-{reason}.json"
                with backup.open("x", encoding="utf-8") as fh:
                    fh.write(raw if raw else "{}")
                    fh.write("\n")
                    fh.flush()
                    os.fsync(fh.fileno())
                cur.execute("UPDATE account SET user=%s WHERE uid=%s", (after_json, uid))
            conn.commit()
            return str(backup)
        except Exception:
            conn.rollback()
            raise


def set_mails_guarded(uid: int, before: list, after: list, reason: str = "gm_mail"):
    """邮件列的同款行锁快照核对写。"""
    if before == after:
        return None
    after_json = json.dumps(after, ensure_ascii=False, separators=(',', ':'))
    with connect() as conn:
        conn.begin()
        try:
            with conn.cursor(pymysql.cursors.DictCursor) as cur:
                cur.execute("SELECT mails FROM account WHERE uid=%s FOR UPDATE", (uid,))
                row = cur.fetchone()
                if not row:
                    raise KeyError(f"uid {uid} 不存在")
                raw = row["mails"]
                if isinstance(raw, (bytes, bytearray)):
                    raw = raw.decode("utf-8")
                current = json.loads(raw) if raw else []
                if current != before:
                    raise RuntimeError("邮件状态已变化，本次未写入，请刷新后重试。")
                cur.execute("UPDATE account SET mails=%s WHERE uid=%s", (after_json, uid))
            conn.commit()
            return True
        except Exception:
            conn.rollback()
            raise


def _rogue_update_parts(before: dict, after: dict):
    """Build JSON subtree updates only when home data is unchanged.

    This reduces SQL escaping/transmission and whole-document parsing. The
    caller still locks, compares and backs up the entire actual account row.
    """
    allowed = {'rlv2', '_rogueOffline', 'dexNav'}
    if {k: v for k, v in before.items() if k not in allowed} != {
            k: v for k, v in after.items() if k not in allowed}:
        return None
    if not isinstance(before.get('rlv2'), dict) or not isinstance(after.get('rlv2'), dict):
        return None
    sets, removes = [], []

    def changed(left, right, path):
        for key in left.keys() | right.keys():
            child = path + '.' + json.dumps(key, ensure_ascii=True)
            if key not in right:
                removes.append(child)
            elif key not in left or left[key] != right[key]:
                if (path == '$."rlv2"' and key == 'outer'
                        and isinstance(left.get(key), dict) and isinstance(right[key], dict)):
                    changed(left[key], right[key], child)
                    continue
                sets.append((child, json.dumps(right[key], ensure_ascii=False, separators=(',', ':'))))

    changed(before['rlv2'], after['rlv2'], '$."rlv2"')
    # The private run is a single isolated subtree, including real removals.
    left = {k: before[k] for k in ('_rogueOffline', 'dexNav') if k in before}
    right = {k: after[k] for k in ('_rogueOffline', 'dexNav') if k in after}
    changed(left, right, '$')
    expression, args = 'user', []
    if removes:
        expression = 'JSON_REMOVE(' + expression + ',' + ','.join('%s' for _ in removes) + ')'
        args.extend(removes)
    if sets:
        expression = 'JSON_SET(' + expression + ',' + ','.join('%s,CAST(%s AS JSON)' for _ in sets) + ')'
        for path, value in sets:
            args.extend((path, value))
    return expression, args


def _save_module_change(uid: int, before: dict, after: dict, reason: str, *, receipt: str | None = None,
                        timings: dict | None = None,
                        session_context_json: str | None = None,
                        mails_before: list | None = None,
                        mails_after: list | None = None) -> str | None:
    """Back up before writing; reject edits computed from a stale account snapshot.

    Locking the row works for both JSON and text columns without relying on
    MySQL's JSON/string equality rules. Character build changes that alter a
    full player snapshot use the same guarded backup path.
    """
    mail_change = reason == 'receive_mail'
    if mail_change != (mails_before is not None and mails_after is not None):
        raise ValueError('邮件事务必须同时提供写前/写后邮件快照')
    if before == after and (not mail_change or mails_before == mails_after):
        return None
    if reason not in {"repair_modules", "clear_modules", "max_modules", "max_training_modules",
                      "set_equipment", "unlock_equipment", "upgrade_equipment", "coupon_use",
                      "unlock_skins", "change_skin", "set_default_skill", "char_rotation", "offline_defaults",
                      "mainline_clear", "potential_materials", "boost_potential", "equipment_missions",
                      "advanced_gacha", "normal_gacha", "enemy_handbook", "rogue_run", "matrix_battle", "dedupe_characters",
                      "receive_mail", "max_favor", "pin_special_operator",
                      "special_operator_unlock", "special_operator_sync", "release_grant"}:
        raise ValueError("未知账号备份原因")
    if mail_change and (not isinstance(mails_before, list) or not isinstance(mails_after, list)):
        raise ValueError('邮件快照格式无效')
    if receipt is not None and (reason != 'equipment_missions' or len(receipt) != 64
                                or any(c not in '0123456789abcdef' for c in receipt)):
        raise ValueError('无效的战斗结算指纹')
    # Encode the proposed snapshot before acquiring the database row lock.
    # Compact JSON preserves all data; indentation is not part of the save
    # protocol. Encoding errors must occur before a backup or transaction.
    stamp_time = time.perf_counter()
    def mark(name):
        nonlocal stamp_time
        now = time.perf_counter()
        if timings is not None:
            timings[name] = round((now - stamp_time) * 1000, 1)
        stamp_time = now

    partial = _rogue_update_parts(before, after) if reason == 'rogue_run' else None
    after_json = None if partial else json.dumps(after, ensure_ascii=False, separators=(',', ':'))
    after_mails_json = (json.dumps(mails_after, ensure_ascii=False, separators=(',', ':'))
                        if mail_change else None)
    if timings is not None:
        timings['updatePayloadBytes'] = (sum(len(v.encode('utf-8')) for v in partial[1])
                                          if partial else len(after_json.encode('utf-8')))
        if mail_change:
            timings['updatePayloadBytes'] += len(after_mails_json.encode('utf-8'))
    mark('encodeMs')
    with connect() as conn:
        mark('connectMs')
        conn.begin()
        try:
            with conn.cursor(pymysql.cursors.DictCursor) as cur:
                select_fields = 'user,mails' if mail_change else 'user'
                cur.execute(f"SELECT {select_fields} FROM account WHERE uid=%s FOR UPDATE", (uid,))
                row = cur.fetchone()
                if not row:
                    raise KeyError(f"uid {uid} 不存在")
                raw = row["user"]
                mark('selectLockMs')
                if isinstance(raw, (bytes, bytearray)):
                    raw = raw.decode("utf-8")
                current = json.loads(raw) if raw else {}
                if current != before:
                    raise RuntimeError("账号数据已被游戏或其他操作更新，本次未写入，请重试。")
                raw_mails = None
                if mail_change:
                    raw_mails = row['mails']
                    if isinstance(raw_mails, (bytes, bytearray)):
                        raw_mails = raw_mails.decode('utf-8')
                    current_mails = json.loads(raw_mails) if raw_mails else []
                    if current_mails != mails_before:
                        raise RuntimeError('邮件状态已变化，本次未发放附件，请刷新后重试。')
                mark('compareMs')
                if receipt is not None:
                    cur.execute('SELECT fingerprint FROM gm_equipment_settlements WHERE uid=%s AND fingerprint=%s', (uid, receipt))
                    if cur.fetchone():
                        if session_context_json is not None:
                            cur.execute('DELETE FROM gm_equipment_sessions WHERE uid=%s AND context_json=%s',
                                        (uid, session_context_json))
                        conn.commit()
                        return None
                if session_context_json is not None:
                    cur.execute('DELETE FROM gm_equipment_sessions WHERE uid=%s AND context_json=%s',
                                (uid, session_context_json))
                    if cur.rowcount != 1:
                        raise RuntimeError('战斗开局上下文已被替换，本次任务进度未提交。')
                backup = None
                if before != after or mail_change:
                    backup_dir = Path(HERE) / "backups"
                    backup_dir.mkdir(parents=True, exist_ok=True)
                    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
                    if mail_change:
                        stamp += '-' + uuid.uuid4().hex[:12]
                    backup = backup_dir / f"{stamp}-uid{int(uid)}-{reason}.json"
                    # x prevents replacing an existing backup, including a timestamp collision.
                    with backup.open("x", encoding="utf-8") as fh:
                        if mail_change:
                            # Mail claims update a second account column. Keep
                            # both locked pre-write values in the recovery file.
                            fh.write(json.dumps({'user': current, 'mails': current_mails},
                                                ensure_ascii=False, separators=(',', ':')))
                        else:
                            # raw is the exact locked database value, already parsed
                            # and compared above. Retain its original spacing.
                            fh.write(raw if raw else '{}')
                        fh.write("\n")
                        fh.flush()
                        os.fsync(fh.fileno())
                    mark('backupMs')
                if mail_change and before == after:
                    changed = cur.execute("UPDATE account SET mails=%s WHERE uid=%s",
                                          (after_mails_json, uid))
                elif mail_change:
                    changed = cur.execute("UPDATE account SET user=%s,mails=%s WHERE uid=%s",
                                          (after_json, after_mails_json, uid))
                elif partial:
                    expression, values = partial
                    changed = cur.execute('UPDATE account SET user=' + expression + ' WHERE uid=%s',
                                          (*values, uid))
                else:
                    changed = cur.execute("UPDATE account SET user=%s WHERE uid=%s",
                                          (after_json, uid))
                mark('updateMs')
                if changed != 1:
                    raise RuntimeError("账号保存未更新预期的一行，已回滚。")
                if receipt is not None:
                    cur.execute('INSERT INTO gm_equipment_settlements (uid,fingerprint) VALUES (%s,%s)', (uid, receipt))
            conn.commit()
            mark('commitMs')
            return str(backup) if backup else None
        except Exception:
            conn.rollback()
            raise


def get_mails(uid: int) -> list:
    r = _rows("SELECT mails FROM account WHERE uid=%s", (uid,))
    if not r:
        raise KeyError(f"uid {uid} 不存在")
    raw = r[0]["mails"]
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8")
    return json.loads(raw) if raw else []


def set_mails(uid: int, mails: list):
    _exec("UPDATE account SET mails=%s WHERE uid=%s",
          (json.dumps(mails, ensure_ascii=False), uid))


# ---------------------------------------------------------------- 物品表

def load_items() -> dict:
    """返回 {itemId: {id,name,type,rarity,icon}}，并按 itemId 排序。"""
    global _items_cache
    if _items_cache is not None:
        return _items_cache
    path = os.path.join(EXCEL_DIR, "item_table.json")
    with open(path, encoding="utf-8") as fh:
        raw = json.load(fh)
    out = {}
    for iid, v in raw.get("items", {}).items():
        out[iid] = {
            "id": iid,
            "name": v.get("name", ""),
            "type": v.get("itemType", ""),
            "rarity": v.get("rarity", ""),
            "icon": v.get("iconId", ""),
            "sortId": v.get("sortId", 0),
        }
    _items_cache = out
    return out


# ---------------------------------------------------------------- 道具发放

# 直接累加到 user["inventory"][id] 的 itemType
_INVENTORY_TYPES = {
    "MATERIAL", "CARD_EXP", "TKT_GACHA_PRSV", "RENAMING_CARD",
    "RETRO_COIN", "AP_SUPPLY",
}

# itemType -> user["status"] 下的字段名（数值累加）
_STATUS_FIELD = {
    "GOLD": "gold",
    "DIAMOND_SHD": "diamondShard",
    "SOCIAL_PT": "socialPoint",
    "AP_GAMEPLAY": "ap",
    "TKT_TRY": "practiceTicket",
    "TKT_RECRUIT": "recruitLicense",
    "TKT_INST_FIN": "instantFinishTicket",
    "TKT_GACHA": "gachaTicket",
    "TKT_GACHA_10": "tenGachaTicket",
    "CLASSIC_TKT_GACHA": "classicGachaTicket",
    "CLASSIC_TKT_GACHA_10": "classicTenGachaTicket",
    "CLASSIC_SHD": "classicShard",
    # 抽卡、公招和客户端凭证使用独立字段；旧 Admin.java 误写演习券。
    "HGG_SHD": "hggShard",
    "LGG_SHD": "lggShard",
}


def require_positive_count(value, label: str = "数量") -> int:
    """只接受 JSON 整数的正值；bool 和浮点整数也不是合法数量。"""
    if type(value) is not int or value <= 0:
        raise ValueError(f"{label}必须是正整数")
    return value


def normalize_grant_items(items: list[dict], *, allow_missing_count: bool = True) -> list[dict]:
    """先验证整张发放单，再返回带规范数量的副本。

    GM 页面和 send-all 请求都发送明确数量。历史规则或旧邮件若完全缺少
    count，内部兼容时沿用原先的单件默认；新 GM API 可设为不允许缺项。
    显式 null、bool、零、负数和小数一律拒绝。
    """
    if not isinstance(items, list):
        raise ValueError("物品列表无效")
    normalized = []
    for index, item in enumerate(items, 1):
        if not isinstance(item, dict):
            raise ValueError(f"第 {index} 项物品无效")
        if "count" in item:
            count = require_positive_count(item["count"], f"第 {index} 项数量")
        elif allow_missing_count:
            count = 1
        else:
            raise ValueError(f"第 {index} 项缺少数量")
        normalized_item = dict(item)
        normalized_item["count"] = count
        normalized.append(normalized_item)
    return normalized


def grant_item(user: dict, item_id: str, item_type: str, count: int) -> list[str]:
    """把一件道具发进玩家数据，返回被改动的顶层区块名（用于构造 delta）。"""
    count = require_positive_count(count)
    touched: list[str] = []

    if item_type in _INVENTORY_TYPES:
        inv = user.setdefault("inventory", {})
        inv[item_id] = int(inv.get(item_id) or 0) + count
        touched.append("inventory")

    elif item_type == "DIAMOND":
        st = user.setdefault("status", {})
        for k in ("androidDiamond", "iosDiamond"):
            st[k] = int(st.get(k) or 0) + count
        touched.append("status")

    elif item_type == "AP_ITEM":
        st = user.setdefault("status", {})
        add = 60 if "60" in item_id else (200 if "200" in item_id else 100)
        st["ap"] = int(st.get("ap") or 0) + add * count
        touched.append("status")

    elif item_type in _STATUS_FIELD:
        st = user.setdefault("status", {})
        f = _STATUS_FIELD[item_type]
        st[f] = int(st.get(f) or 0) + count
        touched.append("status")

    elif "VOUCHER" in item_type or item_type in ("LINKAGE_TKT_GACHA",
                                                 "EXCLUSIVE_TKT_GACHA", "EMOTICON_SET",
                                                 "VOUCHER_SKIN", "ACTIVITY_COIN",
                                                 "ACTIVITY_ITEM", "RL_COIN", "LMTGS_COIN"):
        cons = user.setdefault("consumable", {})
        slot = cons.setdefault(item_id, {})
        e = slot.setdefault("0", {"ts": -1, "count": 0})
        e["count"] = int(e.get("count") or 0) + count
        touched.append("consumable")

    elif item_type == "CHAR_SKIN":
        sk = user.setdefault("skin", {})
        owned = sk.setdefault("characterSkins", {})
        timestamps = sk.setdefault("skinTs", {})
        if item_id not in owned:
            owned[item_id] = 1
            timestamps[item_id] = int(time.time())
        touched.append("skin")

    else:
        # 未识别的类型：退回 inventory，至少不丢东西
        inv = user.setdefault("inventory", {})
        inv[item_id] = int(inv.get(item_id) or 0) + count
        touched.append("inventory")

    return touched


def grant_items(user: dict, items: list[dict], *, results: list | None = None) -> list[str]:
    # 校验所有行后才开始累加，避免坏的后续数量留下半单结果。
    normalized = normalize_grant_items(items)
    touched: set[str] = set()
    operators = [item['id'] for item in normalized if item.get('type') == 'CHAR']
    if operators:
        if not set(operators) <= set(playable_char_ids()):
            raise ValueError('干员不存在或不可发放')
        added, chars = _add_operators(user, operators)
        instances = {entry['charId']: int(key) for key, entry in chars.items()}
        new_ids = set(added)
        touched.update(('troop', 'building', 'inventory'))
    for it in normalized:
        if it.get('type') == 'CHAR':
            cid = it['id']
            if results is not None:
                results.append({**it, 'charGet': {'charId': cid, 'charInstId': instances[cid],
                                                 'isNew': cid in new_ids, 'itemGet': []}})
                new_ids.discard(cid)
            continue
        if results is not None:
            results.append(it)
        touched.update(grant_item(user, str(it.get("id")), str(it.get("type", "MATERIAL")),
                                  it["count"]))
    return sorted(touched)


# ---------------------------------------------------------------- 邮件

def mail_number(value) -> int:
    """Keep native Int64 IDs; map legacy sys… keys into a stable JS-safe range."""
    raw = str(value)
    if raw.isascii() and raw.isdigit():
        if 0 < int(raw) < 2**63:
            return int(raw)
        raise ValueError('邮件编号越界')
    if not isinstance(value, str) or not value.strip():
        raise ValueError('邮件编号无效')
    return (1 << 52) | (int.from_bytes(hashlib.sha256(raw.encode()).digest()[:7], 'big') & ((1 << 52) - 1))


def mail_rewards(items, *, legacy=False):
    from . import skins
    table = load_items()
    allowed = {}
    rewards = []
    for item in normalize_grant_items(items, allow_missing_count=legacy):
        raw = item.get('id')
        if type(raw) not in (str, int) or not str(raw).strip():
            raise ValueError('缺少附件编号')
        iid = str(raw)
        kind = item.get('type') or table.get(iid, {}).get('type')
        if kind in ('CHAR', 'CHAR_SKIN'):
            if kind not in allowed:
                allowed[kind] = set(playable_char_ids() if kind == 'CHAR' else skins.load_catalog())
            if iid not in allowed[kind] or item['count'] != 1:
                raise ValueError(f'干员或时装无效，单项数量须为 1：{iid}')
        elif iid not in table or kind != table[iid]['type']:
            raise ValueError(f'附件不存在或类型错误：{iid}')
        if item['count'] > 2147483647:
            raise ValueError('附件数量超出 Int32')
        rewards.append({'id': iid, 'type': kind, 'count': item['count']})
    return rewards


def make_mail(subject: str, content: str, items: list[dict] | None = None,
              sender_id: str = 'system', expire_days: int = DEFAULT_EXPIRE_DAYS,
              mail_id: str | int | None = None, tag: str | None = None) -> dict:
    now = int(time.time())
    expiry = now + require_positive_count(expire_days, '有效期') * 86400
    if expiry > 253402300799:
        raise ValueError('邮件到期时间越界')
    return {
        'mailId': mail_number(mail_id) if mail_id is not None else time.time_ns() // 1000,
        'subject': str(subject or '系统邮件'), 'content': str(content or ''),
        'createAt': now, 'expireAt': expiry, 'receiveAt': 0,
        'style': {'route': 0, 'banner': ''}, 'collectionId': '',
        'from': str(sender_id or 'system'), 'type': 1, 'state': 0,
        'remove': 0, 'items': mail_rewards([] if items is None else items), 'tag': tag,
    }


def send_mail(uid: int, subject: str, content: str, items: list[dict] | None = None,
              sender_id: str = "system", expire_days: int = DEFAULT_EXPIRE_DAYS,
              tag: str | None = None) -> dict:
    mail = make_mail(subject, content, items, sender_id, expire_days, tag=tag)

    def mutate(mails):
        used = {mail_number(entry['mailId']) for entry in mails}
        while mail['mailId'] in used:
            mail['mailId'] += 1
        mail['uid'] = str(uid)
        mails.append(mail)
        return mails

    gm_apply_mails_with_retry(uid, mutate, "gm_send_mail")
    return mail


def prune_mails(uid: int) -> int:
    """清掉已领取并标记删除、或已过期的邮件。返回剩余条数。"""
    now = int(time.time())

    def mutate(mails):
        return [m for m in mails
                if not (int(m.get("remove") or 0) == 1 or
                        (int(m.get("expireAt") or 0) and int(m["expireAt"]) < now))]

    kept: dict = {}

    def retry_mutate(mails):
        after = mutate(mails)
        kept["n"] = len(after)
        return after

    gm_apply_mails_with_retry(uid, retry_mutate, "gm_prune_mails")
    return kept.get("n", len(get_mails(uid)))


# ---------------------------------------------------------------- 直接发放
#
# 背景：客户端的邮箱界面（HomeMailState / HomeMailGroupView）对我们的邮件结构会空引用报
# 「发生严重故障」。邮件协议还没完全还原，所以 GM 后台提供更稳妥的「直接发放」通道：
# 不发邮件，直接把道具写进玩家数据（和服务端 Admin.GM_GiveItem 同一套映射）。
# 游戏下次同步（syncData/syncStatus）就能看到。

def grant_to_player(uid: int, items: list[dict]) -> dict:
    """把 items 直接写进玩家的 user 数据，返回被改动的区块与摘要。"""
    normalized_items = normalize_grant_items(items)
    holder: dict = {}
    def mutate(user):
        holder["touched"] = grant_items(user, normalized_items)
        return bool(holder["touched"])
    gm_apply_with_retry(uid, mutate, "gm_grant_items")
    return {"uid": uid, "changed": holder.get("touched") or [], "itemCount": len(normalized_items)}


# ---------------------------------------------------------------- 干员
#
# 逻辑对齐服务端 Admin.GM_GiveItem 的 CHAR 分支：
#   troop.chars[instId] / troop.curCharInstId / troop.charGroup[charId]
#   building.chars[instId] / inventory["p_"+charId]
# 「满练」= 满精英化 + 满级 + 技能 7 级 + 专三 + 满潜 + 满信赖。

_character_cache: dict | None = None
_charword_cache: dict | None = None
_uniequip_cache: dict | None = None
_battle_equip_cache: dict | None = None

SKILL_LEVEL_MAX = 7
SPECIALIZE_MAX = 3
MODULE_LEVEL_MAX = 3


def _load_json(name: str) -> dict:
    with open(os.path.join(EXCEL_DIR, name), encoding="utf-8") as fh:
        return json.load(fh)


@lru_cache(maxsize=1)
def _cached_roguelike_topic(path: str, mtime_ns: int, size: int) -> dict:
    # The table is shared read-only. Account state is always copied separately.
    with open(path, encoding='utf-8') as fh:
        return json.load(fh)


def load_roguelike_topic() -> dict:
    """Reuse the 18MB static topic table; refresh after an on-disk update."""
    path = os.path.join(EXCEL_DIR, 'roguelike_topic_table.json')
    stat = os.stat(path)
    return _cached_roguelike_topic(path, stat.st_mtime_ns, stat.st_size)


def load_characters() -> dict:
    global _character_cache
    if _character_cache is None:
        _character_cache = _load_json("character_table.json")
    return _character_cache


def load_charword() -> dict:
    global _charword_cache
    if _charword_cache is None:
        _charword_cache = _load_json("charword_table.json")
    return _charword_cache


def load_uniequip() -> dict:
    global _uniequip_cache
    if _uniequip_cache is None:
        _uniequip_cache = _load_json("uniequip_table.json")
    return _uniequip_cache


def load_battle_equip() -> dict:
    global _battle_equip_cache
    if _battle_equip_cache is None:
        _battle_equip_cache = _load_json("battle_equip_table.json")
    return _battle_equip_cache


def playable_char_ids(include_unobtainable: bool = False) -> list[str]:
    """可发放的干员 = character_table 里 char_ 开头且带 phases 的条目。

    character_table 里还有 74 个 token_、847 个 trap_，都不是干员，要排除。
    isNotObtainable 的（29 个）默认也排除：它们缺界面资源，硬发会让干员详情页空引用。
    """
    out = []
    for cid, c in load_characters().items():
        if not cid.startswith("char_") or not (c.get("phases") or []):
            continue
        if not include_unobtainable and c.get("isNotObtainable"):
            continue
        out.append(cid)
    return sorted(out)


def _max_level(char: dict) -> int:
    ph = char.get("phases") or []
    return int(ph[-1].get("maxLevel") or 1) if ph else 1


def _max_phase(char: dict) -> int:
    ph = char.get("phases") or []
    return max(0, len(ph) - 1)


_module_index_cache: dict | None = None


def _module_index() -> dict:
    """{charId: [模组id, ...]}。

    通过 charEquip 的形态索引取模组，避免阿米娅不同模板混入主装备。
    """
    global _module_index_cache
    if _module_index_cache is None:
        table = load_uniequip()
        _module_index_cache = {
            cid: modules.module_ids(cid, cid, table)
            for cid in table.get("charEquip", {})
        }
    return _module_index_cache


def _module_ids(char_id: str) -> list[str]:
    """该干员的全部模组 id。"""
    return _module_index().get(char_id, [])


def _build_char_instance(inst_id: int, char_id: str, char: dict, voice_lang: str, now: int,
                         *, module_table: dict | None = None, battle_table: dict | None = None) -> dict:
    skills = []
    for s in char.get("skills") or []:
        phase = ((s.get("unlockCond") or {}).get("phase")) or 0
        skills.append({
            "skillId": s.get("skillId"),
            "state": 0,
            "specializeLevel": 0,
            "completeUpgradeTime": -1,
            "unlock": 1 if phase in (0, "PHASE_0") else 0,
        })
    data = {
        "instId": inst_id,
        "charId": char_id,
        "favorPoint": 0,
        "potentialRank": 0,
        "mainSkillLvl": 1,
        "skin": f"{char_id}#1",
        "level": 1,
        "exp": 0,
        "evolvePhase": 0,
        "gainTime": now,
        "skills": skills,
        "voiceLan": voice_lang,
        "defaultSkillIndex": 0 if skills else -1,
        "currentEquip": None,
    }
    # equip 必须存在（哪怕是空对象）：
    # 主页的模组自动弹窗会走 CharacterUtil.CheckAvailCharHaveUniEquipToLvlup，
    # 它遍历玩家干员读 char.equip；字段缺失会让它空引用崩掉整个主页。
    # 新发角色直接按表初始化：证章一级解锁，高级模组一级锁定。
    # 不再要求发放后另点一次修复；不授予尚未拥有的形态或高级模组。
    data["equip"] = {}
    data["currentEquip"] = None
    modules.normalize_operator(data, module_table if module_table is not None else load_uniequip(),
                               battle_table if battle_table is not None else load_battle_equip())
    return data


def _build_building_char(char_id: str, now: int) -> dict:
    return {
        "charId": char_id,
        "lastApAddTime": now,
        "ap": 8640000,
        "roomSlotId": "",
        "index": -1,
        "changeScale": 0,
        "bubble": {"normal": {"add": -1, "ts": 0}, "assist": {"add": -1, "ts": -1}},
        "workTime": 0,
    }


def _prune_building_chars(user: dict) -> int:
    """清掉 building.chars 里 instId 在 troop.chars 中不存在的僵尸条目。

    客户端会用 building.chars 的 instId 去找对应干员，找不到就刷
    「Character not found with inst id [xxxx]」。清掉可减少这类报错。
    """
    troop_chars = (user.get("troop") or {}).get("chars") or {}
    building = user.get("building") or {}
    bchars = building.get("chars")
    if not isinstance(bchars, dict):
        return 0
    stale = [k for k in bchars if k not in troop_chars]
    for k in stale:
        del bchars[k]
    return len(stale)


def _sync_building_chars(user: dict) -> int:
    """给缺少基建数据的干员补上 building.chars 条目（反过来的一致性）。"""
    troop_chars = (user.get("troop") or {}).get("chars") or {}
    building = user.setdefault("building", {})
    bchars = building.setdefault("chars", {})
    now = int(time.time())
    added = 0
    for inst_id, inst in troop_chars.items():
        if inst_id in bchars or not isinstance(inst, dict):
            continue
        bchars[inst_id] = _build_building_char(inst.get("charId") or "", now)
        added += 1
    return added


def _add_operators(user, targets):
    from .normalrecruitroutes import _next_inst_id

    troop = user.setdefault("troop", {})
    chars = troop.setdefault("chars", {})
    char_group = troop.setdefault("charGroup", {})
    building_chars = user.setdefault("building", {}).setdefault("chars", {})
    inventory = user.setdefault("inventory", {})

    owned = {c.get("charId") for c in chars.values() if isinstance(c, dict)}
    table = load_characters()
    voice = (load_charword().get("charDefaultTypeDict") or {})

    now = int(time.time())
    next_inst = _next_inst_id(troop, chars, building_chars)
    added = []
    for cid in targets:
        if cid in owned:
            continue
        char = table.get(cid)
        if not char:
            continue
        if next_inst >= 2_147_483_647:
            raise ValueError("没有可用的干员实例编号")
        chars[str(next_inst)] = _build_char_instance(
            next_inst, cid, char, voice.get(cid, "JP"), now)
        building_chars[str(next_inst)] = _build_building_char(cid, now)
        char_group.setdefault(cid, {"favorPoint": 0})
        inventory.setdefault("p_" + cid, 0)
        added.append(cid)
        owned.add(cid)
        next_inst += 1

    troop["curCharInstId"] = next_inst
    return added, chars


def grant_characters(uid: int, char_ids: list[str] | None = None) -> dict:
    """发放干员（默认全部可发放干员）。已拥有的跳过。"""
    if char_ids is not None and (not isinstance(char_ids, list) or not char_ids
                                 or any(not isinstance(cid, str) or not cid for cid in char_ids)):
        raise ValueError("指定干员名单无效或为空")
    eligible = playable_char_ids()
    eligible_set = set(eligible)
    if char_ids is not None and any(cid not in eligible_set for cid in char_ids):
        raise ValueError("名单包含当前版本不可发放或不存在的干员")
    holder: dict = {}

    def mutate(user):
        added, chars = _add_operators(user, eligible if char_ids is None else char_ids)
        holder.update(added=added, pruned=0, added_building=0,
                      total=len(chars))
        return True

    gm_apply_with_retry(uid, mutate, "gm_grant_chars")
    added = holder.get("added") or []
    return {"uid": uid, "added": len(added), "total": holder.get("total", 0),
            "prunedBuilding": holder.get("pruned", 0),
            "addedBuilding": holder.get("added_building", 0),
            "chars": added[:20]}


def max_training(uid: int, char_ids: list[str] | None = None,
                 with_modules: bool = False) -> dict:
    """把已拥有的干员练满：满精英化 + 满级 + 技能 7 级 + 专三 + 满潜 + 满信赖。

    with_modules 默认 False；显式开启时按实际配置练满模组，仅处理已拥有形态。
    """
    if char_ids is not None and (not isinstance(char_ids, list) or not char_ids
                                 or any(not isinstance(cid, str) or not cid for cid in char_ids)):
        raise ValueError("指定干员名单无效或为空")
    if with_modules:
        # 模组归一走 _save_module_change 的既有 CAS 事务（带 receipt 语义）
        user = get_user_json(uid)
        before = deepcopy(user)
        troop = user.get("troop") or {}
        chars = troop.get("chars") or {}
        table = load_characters()
        _validate_training_targets(chars, table, char_ids)
        done = _apply_max_training(user, chars, table, char_ids, with_modules=True)
        pruned = _prune_building_chars(user) if char_ids is None else 0
        added_building = _sync_building_chars(user) if char_ids is None else 0
        backup = _save_module_change(uid, before, user, "max_training_modules")
        return {"uid": uid, "trained": done, "total": len(chars),
                "prunedBuilding": pruned, "addedBuilding": added_building,
                "backup": backup}

    holder: dict = {}

    def mutate(user):
        troop = user.setdefault("troop", {})
        chars = troop.get("chars") or {}
        table = load_characters()
        _validate_training_targets(chars, table, char_ids)
        holder["done"] = _apply_max_training(user, chars, table, char_ids)
        holder["pruned"] = _prune_building_chars(user) if char_ids is None else 0
        holder["added_building"] = _sync_building_chars(user) if char_ids is None else 0
        holder["total"] = len(chars)
        return True

    gm_apply_with_retry(uid, mutate, "gm_max_training")
    return {"uid": uid, "trained": holder.get("done", 0),
            "total": holder.get("total", 0),
            "prunedBuilding": holder.get("pruned", 0),
            "addedBuilding": holder.get("added_building", 0)}


def _validate_training_targets(chars: dict, table: dict, char_ids: list[str] | None) -> None:
    if char_ids is None:
        return
    owned = {inst.get("charId") for inst in chars.values() if isinstance(inst, dict)}
    if any(cid not in owned or cid not in table for cid in char_ids):
        raise ValueError("指定干员未拥有或当前版本缺少定义，未进行满练")


def _apply_max_training(user, chars, table, char_ids, *, with_modules=False,
                        favor_max=None, module_table=None, battle_table=None) -> int:
    """练满 chars 里的干员（原地）；返回处理数量。"""
    troop = user.setdefault("troop", {})
    char_group = troop.setdefault("charGroup", {})
    # favorPoint stores raw points, not the displayed percentage (200%).
    favor_max = int(_load_json("favor_table.json")["maxFavor"] if favor_max is None else favor_max)
    targets = set(char_ids) if char_ids is not None else None
    done = 0
    for inst in chars.values():
        if not isinstance(inst, dict):
            continue
        cid = inst.get("charId")
        if targets is not None and cid not in targets:
            continue
        char = table.get(cid)
        if not char:
            continue

        phase = _max_phase(char)
        inst["evolvePhase"] = phase
        inst["level"] = _max_level(char)
        inst["exp"] = 0
        inst["mainSkillLvl"] = SKILL_LEVEL_MAX
        # 潜能等级必须钳在角色自身 potentialRanks 的范围内：
        # 有 32 个角色 maxPotentialLevel 是 0（没有潜能数据），
        # 硬写 5 会让干员详情页读潜能面板时越界/空引用。
        pot_ranks = char.get("potentialRanks") or []
        hard_max = min(int(char.get("maxPotentialLevel") or 0), len(pot_ranks))
        inst["potentialRank"] = max(0, hard_max) if pot_ranks else 0
        inst["favorPoint"] = favor_max

        for s in inst.get("skills") or []:
            s["unlock"] = 1
            s["specializeLevel"] = SPECIALIZE_MAX
            s["state"] = 0
        if not inst.get("skills"):
            inst["defaultSkillIndex"] = -1

        if with_modules:
            modules.normalize_operator(inst, module_table if module_table is not None else load_uniequip(),
                                       battle_table if battle_table is not None else load_battle_equip(),
                                       maximize=True)

        char_group.setdefault(cid, {})["favorPoint"] = favor_max
        done += 1
    return done


def _apply_max_favor(user: dict, favor_max: int) -> tuple[int, int]:
    """Update only owned operator instance/group favor points in a snapshot."""
    troop = user.get("troop")
    if not isinstance(troop, dict):
        raise ValueError("账号干员数据异常")
    chars = troop.get("chars")
    groups = troop.get("charGroup")
    if not isinstance(chars, dict) or not isinstance(groups, dict):
        raise ValueError("账号干员/信赖分组数据异常")

    instance_updates = group_updates = 0
    seen: set[str] = set()
    for inst in chars.values():
        if not isinstance(inst, dict) or not isinstance(inst.get("charId"), str):
            raise ValueError("账号干员条目异常，未写入")
        char_id = inst["charId"]
        if char_id in seen:
            raise ValueError(f"账号存在重复干员实例：{char_id}，未写入")
        seen.add(char_id)
        group = groups.get(char_id)
        if not isinstance(group, dict):
            raise ValueError(f"干员信赖分组缺失或异常：{char_id}，未写入")
        if inst.get("favorPoint") != favor_max:
            instance_updates += 1
        if group.get("favorPoint") != favor_max:
            group_updates += 1
        inst["favorPoint"] = favor_max
        group["favorPoint"] = favor_max
    return len(seen), instance_updates + group_updates


def max_favor(uid: int) -> dict:
    """Max trust for every owned operator, preserving all other account data."""
    user = get_user_json(uid)
    before = deepcopy(user)
    favor_max = int(_load_json("favor_table.json")["maxFavor"])
    if favor_max <= 0:
        raise ValueError("信赖上限配置异常")
    operators, changed_fields = _apply_max_favor(user, favor_max)
    backup = _save_module_change(uid, before, user, "max_favor")
    saved = get_user_json(uid)
    chars = (saved.get("troop") or {}).get("chars") or {}
    groups = (saved.get("troop") or {}).get("charGroup") or {}
    if any(inst.get("favorPoint") != favor_max for inst in chars.values()
           if isinstance(inst, dict)):
        raise RuntimeError("干员信赖回读校验失败")
    if any((groups.get(inst.get("charId")) or {}).get("favorPoint") != favor_max
           for inst in chars.values() if isinstance(inst, dict)):
        raise RuntimeError("干员分组信赖回读校验失败")
    return {"uid": uid, "operators": operators, "favorPoint": favor_max,
            "changedFields": changed_fields, "backup": backup}


def prune_bad_chars(uid: int) -> dict:
    """剔除「不该持有」的干员：isNotObtainable、character_table 里没有的、或没有 phases 的。

    实测教训：把 character_table 里 isNotObtainable 的占位干员（例如 char_613_acmedc）
    发进账号后，客户端会刷「Character not found in building db, char id [...]」，
    并在主页自动弹窗时于 CharacterUtil.CheckAvailCharHaveUniEquipToLvlup 空引用崩掉。
    """
    holder: dict = {}

    def mutate(user):
        table = load_characters()
        troop = user.get("troop") or {}
        chars = troop.get("chars") or {}
        char_group = troop.get("charGroup") or {}
        building_chars = (user.get("building") or {}).get("chars") or {}

        bad_ids = []
        for inst_id, inst in list(chars.items()):
            if not isinstance(inst, dict):
                bad_ids.append((inst_id, None)); continue
            cid = inst.get("charId")
            c = table.get(cid)
            if (not c) or c.get("isNotObtainable") or not (c.get("phases") or []):
                bad_ids.append((inst_id, cid))

        removed = []
        for inst_id, cid in bad_ids:
            chars.pop(inst_id, None)
            building_chars.pop(inst_id, None)
            if cid:
                char_group.pop(cid, None)
                removed.append(cid)

        troop["chars"] = chars
        troop["charGroup"] = char_group
        user.setdefault("building", {})["chars"] = building_chars
        holder.update(removed=len(bad_ids), sample=removed[:15], total=len(chars))
        return bool(bad_ids)

    gm_apply_with_retry(uid, mutate, "gm_prune_bad_chars")
    return {"uid": uid, "removed": holder.get("removed", 0),
            "sample": holder.get("sample") or [],
            "total": holder.get("total", 0)}


def dedupe_characters(uid: int) -> dict:
    """去掉 troop.chars 里 charId 重复的干员实例，只保留 instId 最小的那个。

    为什么必须去重：客户端 PlayerData.Init / OnPlayerDataChanged 会按 charId 建字典，
    同一个 charId 出现两次会抛
        System.ArgumentException: An item with the same key has already been added.
    导致玩家数据模型整个建不起来，随后**所有读玩家数据的界面**都报「发生未知故障」
    （邮箱、物品详情等都会中招，很容易误判成那些功能自己的问题）。

    同时清理 building.chars 里已不存在的 instId。
    """
    user = get_user_json(uid)
    before = deepcopy(user)
    troop = user.get("troop") or {}
    chars = troop.get("chars") or {}
    building = user.setdefault("building", {})
    bchars = building.setdefault("chars", {})
    char_group = troop.setdefault("charGroup", {})

    seen: dict = {}
    dup = []
    for inst_id in sorted(chars.keys(), key=lambda x: int(x) if str(x).isdigit() else 0):
        inst = chars.get(inst_id)
        if not isinstance(inst, dict):
            continue
        cid = inst.get("charId")
        if cid in seen:
            dup.append((inst_id, cid))
        else:
            seen[cid] = inst_id

    for inst_id, cid in dup:
        chars.pop(inst_id, None)
        bchars.pop(inst_id, None)

    # 再清一遍 building 里指向不存在实例的条目
    stale_b = [k for k in bchars if k not in chars]
    for k in stale_b:
        del bchars[k]

    # charGroup 里没有对应实例的也清掉
    alive = {c.get("charId") for c in chars.values() if isinstance(c, dict)}
    stale_g = [k for k in list(char_group.keys()) if k not in alive]
    for k in stale_g:
        char_group.pop(k, None)

    troop["chars"] = chars
    troop["charGroup"] = char_group
    # The GM scheduler calls this every 20 seconds in a separate process.
    # An unconditional full-snapshot write used to erase simultaneous game
    # updates even when there was nothing to deduplicate. Never write a no-op;
    # real cleanup must reject a snapshot that became stale while calculating.
    backup = _save_module_change(uid, before, user, 'dedupe_characters')
    return {"uid": uid, "removedDuplicates": len(dup), "duplicates": dup[:20],
            "removedBuilding": len(stale_b), "remaining": len(chars), "backup": backup}


def repair_modules(uid: int) -> dict:
    """修复模组归属与等级；保留合法解锁/选择，不解锁缺失的干员形态。"""
    user = get_user_json(uid)
    before = deepcopy(user)
    chars = (user.get("troop") or {}).get("chars") or {}
    repaired = 0
    table, battle = load_uniequip(), load_battle_equip()
    for inst in chars.values():
        if isinstance(inst, dict):
            repaired += int(modules.normalize_operator(inst, table, battle))
    backup = _save_module_change(uid, before, user, "repair_modules")
    return {"uid": uid, "repaired": repaired, "total": len(chars), "backup": backup}


def max_modules(uid: int, char_ids: list[str] | None = None) -> dict:
    """仅练满模组，不改变等级、技能、信赖或尚未拥有的形态。"""
    user = get_user_json(uid)
    before = deepcopy(user)
    chars = (user.get("troop") or {}).get("chars") or {}
    targets = set(char_ids) if char_ids else None
    table, battle = load_uniequip(), load_battle_equip()
    maxed = 0
    for inst in chars.values():
        if not isinstance(inst, dict) or (targets and inst.get("charId") not in targets):
            continue
        maxed += int(modules.normalize_operator(inst, table, battle, maximize=True))
    backup = _save_module_change(uid, before, user, "max_modules")
    return {"uid": uid, "maxed": maxed, "total": len(chars), "backup": backup}


def clear_modules(uid: int) -> dict:
    """显式救急退空；与保留有效装备的 repair_modules 分开。"""
    user = get_user_json(uid)
    before = deepcopy(user)
    chars = (user.get("troop") or {}).get("chars") or {}
    cleared = 0
    for inst in chars.values():
        if not isinstance(inst, dict):
            continue
        cleared += int(modules.clear_operator(inst))
    backup = _save_module_change(uid, before, user, "clear_modules")
    return {"uid": uid, "cleared": cleared, "total": len(chars), "backup": backup}
