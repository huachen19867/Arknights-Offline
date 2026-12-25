#!/usr/bin/env python3
"""Arknights_mine GM 后台

功能
----
* 网页上给指定账号发邮件，附件物品可搜索/筛选，支持「一键全物品」
* 每日定时邮件规则：指定时间 + 指定物品 + 指定账号，每天到点自动投递
* 查看/清理目标账号当前邮箱

运行:
    python gm/server.py            # 默认 http://127.0.0.1:8899
浏览器打开 http://127.0.0.1:8899/ 即可。
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from gm import mailcore as mc  # noqa: E402
from gm import skins as skinroutes  # noqa: E402
from gm import voucherroutes  # noqa: E402
from gm import offlineprogress  # noqa: E402
from gm import potentialroutes  # noqa: E402

RULES_PATH = os.path.join(HERE, "rules.json")
WEB_DIR = os.path.join(HERE, "web")

_rules_lock = threading.Lock()
_last_tick = {"at": None, "result": None}


# ---------------------------------------------------------------- 规则存取

def load_rules() -> list[dict]:
    try:
        with open(RULES_PATH, encoding="utf-8") as fh:
            return json.load(fh).get("rules", [])
    except (OSError, ValueError):
        return []


def save_rules(rules: list[dict]) -> None:
    os.makedirs(HERE, exist_ok=True)
    with open(RULES_PATH, "w", encoding="utf-8") as fh:
        json.dump({"rules": rules}, fh, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- 发放动作

def _positive_input(value, label):
    if isinstance(value, str) and value.isascii() and value.isdigit():
        value = int(value)
    return mc.require_positive_count(value, label)


def do_send(uid: int, subject: str, content: str, items: list[dict],
            sender: str = "system", expire_days: int = 30, tag: str | None = None,
            mode: str = "grant") -> dict:
    """直发走账号守卫，邮箱只在领取时写入玩家数据。"""
    uid = _positive_input(uid, 'UID')
    if mode not in ('grant', 'mail'):
        raise ValueError('无效的目标或投递方式')
    normalized_items = mc.normalize_grant_items(items)
    if mode == "mail":
        expire_days = _positive_input(expire_days, '有效期')
        mail = mc.send_mail(uid, subject, content, normalized_items, sender, expire_days, tag=tag)
        return {"ok": True, "mode": "mail", "mailId": mail["mailId"], "itemCount": len(normalized_items)}
    if any(item.get('type') in ('CHAR', 'CHAR_SKIN') for item in normalized_items):
        normalized_items = mc.mail_rewards(normalized_items)
    r = mc.grant_to_player(uid, normalized_items)
    return {"ok": True, "mode": "grant", "changed": r["changed"], "itemCount": r["itemCount"]}


def all_items(only_types: list[str] | None = None) -> list[dict]:
    table = mc.load_items()
    out = []
    for iid, v in sorted(table.items(), key=lambda kv: (kv[1]["type"], kv[1]["sortId"])):
        if only_types and v["type"] not in only_types:
            continue
        out.append({"id": iid, "type": v["type"], "count": 1})
    return out


# ---------------------------------------------------------------- 定时器

def _tick():
    """每分钟检查一次规则，到点就投递。"""
    now = datetime.datetime.now()
    hhmm = now.strftime("%H:%M")
    today = now.strftime("%Y-%m-%d")

    # 保险：游戏在教学关/剧情里会再送一次干员（炎熔、米格鲁等），
    # 账号里已经有就会重复；而客户端 PlayerData 按 charId 建字典，
    # 重复键会让**所有**读玩家数据的界面报「发生未知故障」。
    # 所以每轮都顺手给所有账号去一次重。
    try:
        for acc in mc.list_accounts():
            try:
                mc.dedupe_characters(acc["uid"])
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        pass

    with _rules_lock:
        rules = load_rules()
        changed = False
        fired = []
        for r in rules:
            if not r.get("enabled", True):
                continue
            if r.get("time") != hhmm:
                continue
            if r.get("lastRun") == today:
                continue
            uids = r.get("uids") or []
            items = r.get("items") or []
            if not uids or not items:
                r["lastRun"] = today
                r["lastResult"] = "跳过：没有目标账号或没有物品"
                changed = True
                continue
            summary = []
            for uid in uids:
                try:
                    do_send(int(uid),
                            r.get("subject") or f"每日补给 {today}",
                            r.get("content") or "",
                            items,
                            r.get("sender") or "system",
                            r.get("expireDays", 30),
                            tag=f"daily:{r.get('name') or r.get('id')}",
                            mode=r.get("mode") or "grant")
                    summary.append(f"uid{uid}:ok")
                except Exception as e:  # noqa: BLE001
                    summary.append(f"uid{uid}:{e}")
            r["lastRun"] = today
            r["lastResult"] = "; ".join(summary)
            changed = True
            fired.append(r.get("name") or r.get("id"))
        if changed:
            save_rules(rules)
        _last_tick["at"] = now.strftime("%Y-%m-%d %H:%M:%S")
        _last_tick["result"] = f"到点投递: {fired}" if fired else "无"


def scheduler_loop():
    while True:
        try:
            _tick()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        time.sleep(20)


# ---------------------------------------------------------------- HTTP

def read_player_state() -> dict:
    """代理记录的是最近登录账号，并非实时在线心跳。"""
    try:
        with open(os.path.join(HERE, "state.json"), encoding="utf-8") as fh:
            state = json.load(fh)
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def list_elite_ii_vouchers(uid: int) -> dict:
    """只列出该账号持有的有效券及适配、尚未精二的真实干员。"""
    user = mc.get_user_json(uid)
    items, characters = mc.load_items(), mc.load_characters()
    consumable = user.get("consumable") or {}
    now = int(time.time())
    vouchers = []
    for star in (4, 5, 6):
        item_id = f"voucher_elite_II_{star}"
        item = items.get(item_id)
        slots = consumable.get(item_id)
        slot = slots.get("0") if isinstance(slots, dict) else None
        if not isinstance(item, dict) or not isinstance(slot, dict):
            continue
        count, expires = slot.get("count"), slot.get("ts")
        if type(count) is not int or count <= 0 or type(expires) is not int:
            continue
        if expires < -1 or (expires > 0 and expires <= now):
            continue
        if (item.get("type") or item.get("itemType")) != f"VOUCHER_ELITE_II_{star}":
            continue
        vouchers.append({"id": item_id, "name": item.get("name") or item_id,
                         "star": star, "count": count, "ts": expires})
    voucher_by_star = {voucher["star"]: voucher for voucher in vouchers}
    eligible = []
    chars = (user.get("troop") or {}).get("chars") or {}
    for inst_id, instance in chars.items():
        if not isinstance(instance, dict) or not str(inst_id).isdigit():
            continue
        char_id = instance.get("charId")
        definition = characters.get(char_id) if isinstance(char_id, str) else None
        if not isinstance(definition, dict) or not char_id.startswith("char_") or definition.get("isNotObtainable"):
            continue
        phases = definition.get("phases")
        if not isinstance(phases, list) or len(phases) < 3 or not isinstance(phases[2], dict):
            continue
        if type(phases[2].get("maxLevel")) is not int or phases[2]["maxLevel"] < 1:
            continue
        try:
            star = voucherroutes._star(definition.get("rarity"))
            phase = voucherroutes._phase(instance.get("evolvePhase"), "干员当前阶段")
        except ValueError:
            continue
        if phase >= 2 or star not in voucher_by_star:
            continue
        eligible.append({"charInstId": int(inst_id), "charId": char_id,
                         "name": definition.get("name") or char_id, "star": star,
                         "phase": phase, "itemId": voucher_by_star[star]["id"]})
    eligible.sort(key=lambda char: (-char["star"], char["name"], char["charInstId"]))
    return {"uid": uid, "vouchers": vouchers, "characters": eligible}


class GMHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ArknightsMineGM/1.0"

    def log_message(self, fmt, *args):
        pass

    # ---------- 工具 ----------
    def _player_json(self, uid: int, result: dict, requires_relogin: bool = True):
        try:
            online_uid = int(read_player_state().get("uid"))
        except (TypeError, ValueError):
            online_uid = None
        message = ("修改已写入目标账号；请回到游戏登录界面重新登录以加载最新数据，仅切换界面可能仍显示旧数据。"
                   if requires_relogin else "邮件操作已写入目标账号；请在游戏邮箱重新加载查看。")
        return self._json(200, {
            **result, "targetUid": uid, "onlineUid": online_uid,
            "matchesOnline": uid == online_uid if online_uid is not None else None,
            "requiresRelogin": requires_relogin, "syncMessage": message,
        })

    def _json(self, status: int, obj) -> None:
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json;charset=UTF-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8", "replace"))
        except ValueError:
            return {}

    def _file(self, name: str, ctype: str) -> None:
        path = os.path.join(WEB_DIR, name)
        try:
            with open(path, "rb") as fh:
                data = fh.read()
        except OSError:
            self.send_error(404, "not found")
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # ---------- 路由 ----------
    def _local_request(self):
        port = self.server.server_port
        allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
        host = self.headers.get("Host", "")
        if host not in allowed or self.headers.get("Origin", "http://" + host) != "http://" + host:
            self.send_error(403)
            return False
        return True

    def do_GET(self):
        if not self._local_request():
            return
        u = urlparse(self.path)
        p, q = u.path, parse_qs(u.query)
        try:
            if p in ("/", "/index.html"):
                return self._file("index.html", "text/html; charset=utf-8")

            if p == "/api/accounts":
                return self._json(200, {"accounts": [
                    {k: row[k] for k in ("uid", "phone", "ban", "user_keys")}
                    for row in mc.list_accounts()
                ]})

            if p == "/api/items":
                if q.get('operators') == ['1']:
                    chars = mc.load_characters()
                    operators = [{'id': cid, 'name': chars[cid].get('name') or cid,
                                  'type': 'CHAR', 'rarity': chars[cid].get('rarity')}
                                 for cid in mc.playable_char_ids()]
                    return self._json(200, {'items': operators, 'types': ['CHAR']})
                table = mc.load_items()
                types = sorted({v["type"] for v in table.values()})
                return self._json(200, {"items": list(table.values()), "types": types})

            if p == "/api/skins":
                try:
                    uid = int(q.get("uid", ["0"])[0])
                    if uid <= 0:
                        raise ValueError
                except (TypeError, ValueError):
                    return self._json(400, {"error": "请先选择目标账号"})
                return self._json(200, skinroutes.list_skins(uid))

            if p == "/api/vouchers/elite-ii":
                try:
                    uid = int(q.get("uid", ["0"])[0])
                    if uid <= 0:
                        raise ValueError
                except (TypeError, ValueError):
                    return self._json(400, {"error": "请先选择目标账号"})
                return self._json(200, list_elite_ii_vouchers(uid))

            if p == "/api/mails":
                uid = int(q.get("uid", ["0"])[0])
                mails = mc.get_mails(uid)
                out = []
                for m in mails:
                    out.append({
                        "mailId": m.get("mailId"),
                        "subject": m.get("subject"),
                        "state": m.get("state"),
                        "createAt": m.get("createAt"),
                        "expireAt": m.get("expireAt"),
                        "itemCount": len(m.get("items") or []),
                        "tag": m.get("tag"),
                    })
                return self._json(200, {"mails": out})

            if p == "/api/rules":
                with _rules_lock:
                    rules = load_rules()
                return self._json(200, {"rules": rules, "lastTick": _last_tick})

            if p == "/api/state":
                st = read_player_state()
                return self._json(200, {"player": st, "serverTime": int(time.time()),
                                        "playerStateSource": "lastLogin",
                                        "lastTick": _last_tick,
                                        "chars": len(mc.playable_char_ids())})

            return self._json(404, {"error": "not found", "path": p})
        except (TypeError, ValueError) as exc:
            return self._json(400, {'error': str(exc)})
        except RuntimeError as exc:
            return self._json(409, {'error': str(exc)})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            return self._json(500, {"error": str(e)})

    def do_POST(self):
        if not self._local_request():
            return
        u = urlparse(self.path)
        p = u.path
        body = self._body()
        try:
            if not isinstance(body, dict):
                raise ValueError('请求必须是对象')
            if p in ('/api/send', '/api/send-all', '/api/mails/clear'):
                _positive_input(body.get('uid'), 'UID')
            if p == '/api/chars/potential-materials':
                uid = int(body.get('uid'))
                if uid <= 0:
                    return self._json(400, {'error': '请选择目标账号'})
                return self._player_json(uid, {'ok': True, **potentialroutes.supplement_activity_materials(uid)})

            if p in ('/api/progression/mainline-clear', '/api/progression/rogue-unlock'):
                uid = int(body.get('uid'))
                if uid <= 0:
                    return self._json(400, {'error': '请选择目标账号'})
                operation = offlineprogress.clear_mainline if p.endswith('mainline-clear') else offlineprogress.unlock_rogue
                return self._player_json(uid, {'ok': True, **operation(uid)})

            if p == "/api/vouchers/elite-ii/use":
                try:
                    uid = int(body.get("uid"))
                    if uid <= 0:
                        raise ValueError("请先选择目标账号")
                    if not body.get("itemId") or body.get("charInstId") is None:
                        raise ValueError("请选择已持有的干员及适配精二券")
                    status, result = voucherroutes.handle(uid, body)
                except (TypeError, ValueError) as e:
                    return self._json(400, {"error": str(e)})
                if status != 200:
                    return self._json(status, result)
                return self._player_json(uid, {"ok": True, **result})

            if p == "/api/skins/unlock":
                try:
                    uid = int(body.get("uid"))
                    if uid <= 0:
                        raise ValueError("请先选择目标账号")
                    skin_ids = body.get("skinIds")
                    if not isinstance(skin_ids, list):
                        raise ValueError("时装编号列表无效")
                    result = skinroutes.unlock_skins(uid, skin_ids)
                except (TypeError, ValueError) as e:
                    return self._json(400, {"error": str(e)})
                return self._player_json(uid, {"ok": True, **result})

            if p == "/api/send":
                uid = int(body.get("uid"))
                items = body.get("items", [])
                if not items:
                    return self._json(400, {"error": "没有选择任何物品"})
                try:
                    # 当前 GM 页面发送的每项都包含数量；旧规则/邮件的
                    # 单件兼容只在内部读取处保留，不能替新请求补默认值。
                    items = mc.normalize_grant_items(items, allow_missing_count=False)
                    r = do_send(uid,
                                body.get("subject") or "系统邮件",
                                body.get("content") or "",
                                items,
                                body.get("sender") or "system",
                                body.get("expireDays", 30),
                                mode=body.get("mode") or "grant")
                except (TypeError, ValueError) as e:
                    return self._json(400, {"error": str(e)})
                return self._player_json(uid, r, requires_relogin=r.get("mode") != "mail")

            if p == "/api/send-all":
                uid = int(body.get("uid"))
                try:
                    count = mc.require_positive_count(body["count"] if "count" in body else 1,
                                                      "批量数量")
                except (TypeError, ValueError) as e:
                    return self._json(400, {"error": str(e)})
                types = body.get("types") or None
                items = all_items(types)
                for it in items:
                    it["count"] = count
                if not items:
                    return self._json(400, {"error": "物品表为空"})
                r = do_send(uid,
                            body.get("subject") or "全物资补给",
                            body.get("content") or "来自罗德岛后勤部的全量物资补给。",
                            items,
                            body.get("sender") or "system",
                            body.get("expireDays", 30),
                            tag="send-all",
                            mode=body.get("mode") or "grant")
                r["itemCount"] = len(items)
                return self._player_json(uid, r, requires_relogin=r.get("mode") != "mail")

            if p == "/api/chars/grant-all":
                uid = int(body.get("uid"))
                r = mc.grant_characters(uid)
                return self._player_json(uid, {"ok": True, **r})

            if p == "/api/chars/max":
                uid = int(body.get("uid"))
                r = mc.max_training(uid, with_modules=bool(body.get("withModules")))
                return self._player_json(uid, {"ok": True, **r})

            if p == "/api/chars/repair-modules":
                uid = int(body.get("uid"))
                r = mc.repair_modules(uid)
                return self._player_json(uid, {"ok": True, **r})

            if p == "/api/chars/max-modules":
                uid = int(body.get("uid"))
                r = mc.max_modules(uid)
                return self._player_json(uid, {"ok": True, **r})

            if p == "/api/chars/clear-modules":
                uid = int(body.get("uid"))
                r = mc.clear_modules(uid)
                return self._player_json(uid, {"ok": True, **r})

            if p == "/api/chars/prune-bad":
                uid = int(body.get("uid"))
                r = mc.prune_bad_chars(uid)
                return self._player_json(uid, {"ok": True, **r})

            if p == "/api/mails/clear":
                uid = int(body.get("uid"))
                removed = 0

                def clear(mails):
                    nonlocal removed
                    removed = len(mails)
                    return []

                mc.gm_apply_mails_with_retry(uid, clear, "gm_clear_mails")
                return self._player_json(uid, {"ok": True, "removed": removed}, requires_relogin=False)

            if p == "/api/rules":
                rule = body.get("rule") or {}
                if not isinstance(rule, dict):
                    return self._json(400, {"error": "规则格式无效"})
                rule = dict(rule)
                try:
                    rule["items"] = mc.normalize_grant_items(rule.get("items", []),
                                                              allow_missing_count=False)
                except (TypeError, ValueError) as e:
                    return self._json(400, {"error": str(e)})
                if not rule.get('uids') or not isinstance(rule['uids'], list) or not rule['items']:
                    raise ValueError('规则需要目标账号和附件')
                rule['uids'] = list(dict.fromkeys(_positive_input(uid, 'UID') for uid in rule['uids']))
                if rule.get('mode', 'grant') not in ('grant', 'mail'):
                    raise ValueError('投递方式无效')
                if rule.get('mode') == 'mail':
                    rule['expireDays'] = _positive_input(rule.get('expireDays', 30), '有效期')
                    mc.make_mail('', '', rule['items'], expire_days=rule['expireDays'])
                if datetime.datetime.strptime(rule.get('time', ''), '%H:%M').strftime('%H:%M') != rule['time']:
                    raise ValueError('规则时间应为 HH:MM')
                with _rules_lock:
                    rules = load_rules()
                    if not rule.get("id"):
                        rule["id"] = f"r{int(time.time() * 1000)}"
                    rule.setdefault("enabled", True)
                    rule.setdefault("expireDays", 30)
                    rule.setdefault("sender", "system")
                    for i, r0 in enumerate(rules):
                        if r0.get("id") == rule["id"]:
                            rule = {**r0, **rule}
                            rules[i] = rule
                            break
                    else:
                        rules.append(rule)
                    save_rules(rules)
                return self._json(200, {"ok": True, "rule": rule})

            if p == "/api/rules/delete":
                rid = body.get("id")
                with _rules_lock:
                    rules = [r for r in load_rules() if r.get("id") != rid]
                    save_rules(rules)
                return self._json(200, {"ok": True})

            if p == "/api/rules/run":
                rid = body.get("id")
                with _rules_lock:
                    rules = load_rules()
                    target = next((r for r in rules if r.get("id") == rid), None)
                if not target:
                    return self._json(404, {"error": "规则不存在"})
                try:
                    items = mc.normalize_grant_items(target.get("items", []))
                except (TypeError, ValueError) as e:
                    return self._json(400, {"error": str(e)})
                out = []
                for uid in (target.get("uids") or []):
                    do_send(int(uid),
                            target.get("subject") or "定时邮件",
                            target.get("content") or "",
                            items,
                            target.get("sender") or "system",
                            target.get("expireDays", 30),
                            tag=f"manual:{target.get('name') or rid}",
                            mode=target.get("mode") or "grant")
                    out.append(uid)
                return self._json(200, {"ok": True, "sentTo": out})

            return self._json(404, {"error": "not found", "path": p})
        except (TypeError, ValueError) as exc:
            return self._json(400, {'error': str(exc)})
        except RuntimeError as exc:
            return self._json(409, {'error': str(exc)})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            return self._json(500, {"error": str(e)})


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8899)
    ap.add_argument("--no-scheduler", action="store_true")
    args = ap.parse_args()

    if not args.no_scheduler:
        threading.Thread(target=scheduler_loop, daemon=True).start()

    httpd = ThreadingHTTPServer(("127.0.0.1", args.port), GMHandler)
    print(f"GM 后台已启动: http://127.0.0.1:{args.port}/")
    print(f"物品表: {len(mc.load_items())} 件；定时器: {'关闭' if args.no_scheduler else '开启'}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("停止")
    return 0


if __name__ == "__main__":
    sys.exit(main())
