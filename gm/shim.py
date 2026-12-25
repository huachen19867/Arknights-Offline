#!/usr/bin/env python3
"""Arknights_mine GM 后台 · 游戏 API 反向代理（邮件接管层）

为什么需要它
------------
network_config 里 `gs`（游戏业务接口）是纯 HTTP 直连 `http://127.0.0.1:10029`，
**不经过 443 的中间人**，所以 `/mail/*` 拦不到。

做法：把 config.json 里的 `gs` 改成本进程（默认 10030），
本进程只对 `/mail/*` 自己应答（读写 MySQL 的 account.mails），其余一律原样转发给 10029。

它同时承担「当前玩家」的记录：客户端只有 /account/login 会带 token，
服务端其余接口靠 IP 关联，这里把 token→uid 记下来给邮件接口用。

用法:
    python gm/shim.py [--listen 10030] [--upstream http://127.0.0.1:10029]
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import socketserver
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from gm import mailcore as mc  # noqa: E402
from gm import mailroutes  # noqa: E402
from gm import equipmentroutes  # noqa: E402
from gm import skins as skinroutes  # noqa: E402
from gm import voucherroutes  # noqa: E402
from gm import charrotation, offlineprogress  # noqa: E402
from gm import gacharoutes  # noqa: E402
from gm import potentialroutes  # noqa: E402
from gm import battletracking  # noqa: E402
from gm import enemyhandbook  # noqa: E402
from gm import specialoperator  # noqa: E402
from gm import rogueroutes  # noqa: E402
from gm import itemroutes  # noqa: E402
from gm import matrixapi  # noqa: E402

UPSTREAM = "http://127.0.0.1:10029"
LOG_PATH = os.path.join(ROOT, "server", "logs", "shim.log")
STATE_PATH = os.path.join(HERE, "state.json")
_current_uid: int | None = None
_current_secret: str | None = None
_item_session_epoch: str | None = None
# Legacy Java handlers read and later rewrite the whole account JSON. Keep
# forwarded heartbeats and local route commits in the same request order so a
# stale syncStatus snapshot cannot erase a newly started rogue battle.
_GAME_REQUEST_LOCK = threading.RLock()


def log(msg: str) -> None:
    line = f"[{datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    try:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def load_state() -> None:
    global _current_uid, _current_secret, _item_session_epoch
    try:
        # utf-8-sig：兼容被 PowerShell 写出来的带 BOM 的 json
        with open(STATE_PATH, encoding="utf-8-sig") as fh:
            st = json.load(fh)
            if not isinstance(st, dict):
                raise ValueError("session state must be an object")
            _current_uid = st.get("uid")
            _current_secret = st.get("secret")
            epoch = st.get("itemSessionEpoch")
            _item_session_epoch = epoch if (isinstance(epoch, str) and len(epoch) == 32
                and all(c in "0123456789abcdef" for c in epoch)) else None
    except (OSError, ValueError):
        _current_uid = None
        _current_secret = None
        _item_session_epoch = None


def save_state() -> bool:
    temporary = STATE_PATH + "." + uuid.uuid4().hex + ".tmp"
    try:
        with open(temporary, "x", encoding="utf-8") as fh:
            json.dump({"uid": _current_uid, "secret": _current_secret,
                       "itemSessionEpoch": _item_session_epoch}, fh)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(temporary, STATE_PATH)
        return True
    except OSError:
        return False
    finally:
        try:
            if os.path.exists(temporary):
                os.unlink(temporary)
        except OSError:
            pass


def note_login(body: bytes | None) -> None:
    global _current_uid, _current_secret, _item_session_epoch
    # Invalidate consumption until the upstream confirms this login. Never
    # identify a new client session by the account's stable secret alone.
    _item_session_epoch = None
    save_state()
    if not body:
        return
    try:
        data = json.loads(body.decode("utf-8", "replace"))
    except ValueError:
        return
    token = data.get("token")
    if not token:
        return
    try:
        acc = mc.find_by_secret(str(token))
    except Exception as e:  # noqa: BLE001
        log(f"  查询 token 失败: {e}")
        return
    if acc:
        _current_uid = acc["uid"]
        _current_secret = acc.get("secret") or str(token)
        save_state()
        log(f"  当前玩家 = uid {_current_uid} ({acc['phone']})")


def note_login_success(response: bytes) -> None:
    global _item_session_epoch
    try:
        data = json.loads(response).get("data")
        if (not isinstance(data, dict) or type(data.get("result")) is not int
                or data["result"] != 0 or str(data.get("uid")) != str(_current_uid)
                or data.get("secret") != _current_secret):
            return
    except (ValueError, AttributeError):
        return
    _item_session_epoch = uuid.uuid4().hex
    if not save_state():
        _item_session_epoch = None
        log("  兑换会话保存失败，保留道具并等待重新登录")


class ShimHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ArknightsMineShim/1.0"

    def log_message(self, fmt, *args):
        pass

    def _json(self, status: int, obj) -> None:
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json;charset=UTF-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle(self, method: str) -> None:
        if os.getenv("ARK_HOME"):
            host = self.headers.get("Host", "")
            port = self.server.server_port
            if (host not in {f"127.0.0.1:{port}", f"localhost:{port}"}
                    or self.headers.get("Origin") not in (None, "http://" + host)):
                self.close_connection = True
                self.send_error(403)
                return
        started = time.perf_counter()
        n = int(self.headers.get('Content-Length') or 0)
        body = self.rfile.read(n) if n else None
        received = time.perf_counter()
        acquired = received
        try:
            # Receiving a slow client's body has no account side effects and
            # must not block other requests. Keep actual account IO serialized.
            with _GAME_REQUEST_LOCK:
                acquired = time.perf_counter()
                self._handle_serialized(method, body)
        finally:
            finished = time.perf_counter()
            route = self.path.split('?', 1)[0][:120]
            if route.startswith('/rlv2/') or finished - started >= .25:
                log('  请求耗时: ' + json.dumps({'path': route,
                    'bodyMs': round((received - started) * 1000, 1),
                    'lockWaitMs': round((acquired - received) * 1000, 1),
                    'handleSendMs': round((finished - acquired) * 1000, 1),
                    'totalMs': round((finished - started) * 1000, 1)}))

    def _handle_serialized(self, method: str, body: bytes | None = None) -> None:
        path = self.path

        if path.split("?", 1)[0].startswith(("/charBuild/", "/depot/")):
            # Keep unknown coupon/equipment requests visible without logging login tokens.
            log(f"{method} {path} body={(body or b'').decode('utf-8', 'replace')[:2000]}")

        if path.split("?", 1)[0] in mailroutes.PATHS:
            uid = _current_uid
            if uid is None:
                # 代理层可能先于登录启动，这里按需重读一次状态文件
                load_state()
                uid = _current_uid
            if uid is None:
                self._json(401, {"result": 401, "error": "邮件请求缺少登录身份"})
                return
            try:
                parsed = json.loads(body) if body else {}
            except ValueError:
                self._json(400, {"result": 400, "error": "邮件请求格式无效"})
                return
            log(f"{method} {path} -> [本地邮件] uid={uid} body={parsed}")
            try:
                res = mailroutes.handle(path, parsed, uid)
            except (TypeError, ValueError) as e:
                message = str(e)
                log(f"  邮件请求无效: {message}")
                self._json(400, {"result": 400, "error": message, "message": message,
                                 "playerDataDelta": {"deleted": {}, "modified": {}}})
                return
            except RuntimeError as e:
                message = str(e)
                log(f"  邮件状态冲突: {message}")
                self._json(409, {"result": 409, "error": message,
                                 "message": "邮件状态已更新，本次未提交，请重新同步后重试。",
                                 "playerDataDelta": {"deleted": {}, "modified": {}}})
                return
            except Exception as e:  # noqa: BLE001
                log(f"  邮件处理异常: {e}")
                self._json(500, {"playerDataDelta": {"deleted": {}, "modified": {}}})
                return
            if res is not None:
                status, obj = res
                self._json(status, obj)
                return

        if path.startswith("/account/login"):
            note_login(body)

        if rogueroutes.handles(path):
            if _current_uid is None:
                load_state()
            try:
                parsed = json.loads(body.decode('utf-8')) if body else {}
            except (ValueError, UnicodeDecodeError):
                self._json(400, {'result': 400, 'error': '肉鸽请求不是有效 JSON'})
                return
            log('  肉鸽请求: ' + json.dumps(
                rogueroutes.request_summary(path, parsed), ensure_ascii=False))
            try:
                if path.split('?', 1)[0] == '/rlv2/finishEvent':
                    # Empty native close-event bodies need their transport
                    # identity to distinguish retries from a new run's event.
                    itemroutes._request_sequence(_item_session_epoch, self.headers.get('seqnum'))
                status, result = rogueroutes.handle(
                    path, parsed, _current_uid, session=_item_session_epoch,
                    seqnum=self.headers.get('seqnum'))
                self._json(status, result)
            except (ValueError, TypeError, KeyError) as exc:
                log(f'  肉鸽请求无效: {type(exc).__name__}: {exc}')
                self._json(400, {'result': 400, 'error': str(exc)})
            except RuntimeError as exc:
                log(f'  肉鸽存档并发变更: {exc}')
                self._json(409, {'result': 409, 'error': '探索状态已更新，请重新同步后重试'})
            except Exception as exc:
                log(f'  肉鸽处理异常: {type(exc).__name__}: {exc}')
                self._json(500, {'result': 500, 'error': '探索处理失败，本次未返回成功'})
            return

        if method == 'POST' and path.split('?', 1)[0] in gacharoutes.PATHS:
            if _current_uid is None:
                load_state()
            try:
                parsed = json.loads(body.decode('utf-8')) if body else {}
                guarded = gacharoutes.handle(path.split('?', 1)[0], parsed, _current_uid,
                    session=_item_session_epoch, seqnum=self.headers.get('seqnum'))
                if guarded is not None:
                    self._json(*guarded)
                    return
            except (ValueError, TypeError, KeyError) as exc:
                self._json(400, {'result': 400, 'error': str(exc)})
                return
            except RuntimeError as exc:
                # 存档并发冲突与肉鸽/兼容块同语义：提示重试而非 500。
                self._json(409, {'result': 409, 'error': '存档已更新，请重新同步后重试'})
                return
            except Exception as exc:
                # gacharoutes 含数据库读取与表格解析，其余异常也要给客户端
                # 一个明确的 5xx，而不是让连接直接断开。
                log(f"  卡池路由异常 {path}: {type(exc).__name__}: {exc}")
                self._json(500, {'result': 500, 'error': str(exc)})
                return

        if path.split('?', 1)[0] == '/account/syncData':
            if _current_uid is None:
                load_state()
            if _current_uid is not None:
                try:
                    report = offlineprogress.unlock_rogue(_current_uid)
                    if report.get('backup'):
                        log(f'  肉鸽默认解锁 uid={_current_uid}; backup={report["backup"]}')
                except Exception as exc:
                    # Preserve normal login if a future topic schema is unknown.
                    log(f'  肉鸽默认解锁未写入: {exc}')
                try:
                    report = specialoperator.sync_after_login(_current_uid)
                    if report.get('backfilled') or report.get('missions'):
                        log(f'  特勤特化同步 uid={_current_uid}: '
                            + json.dumps(report, ensure_ascii=False))
                except Exception as exc:
                    log(f'  特勤特化同步未写入: {type(exc).__name__}: {exc}')
                try:
                    report = matrixapi.initialize_account(_current_uid)
                    if report.get('backup'):
                        log(f'  矩阵缺失关卡已补齐 uid={_current_uid}; backup={report["backup"]}')
                except Exception as exc:
                    log(f'  矩阵初始化未写入: {type(exc).__name__}: {exc}')

        if method == "POST" and path.split("?", 1)[0] in (
                equipmentroutes.PATHS | voucherroutes.PATHS | skinroutes.PATHS | charrotation.PATHS | potentialroutes.PATHS | itemroutes.PATHS | matrixapi.PATHS | specialoperator.PATHS):
            if _current_uid is None:
                load_state()
            if _current_uid is None:
                self._json(401, {"error": "请先登录游戏账号"})
                return
            try:
                parsed = json.loads(body.decode("utf-8")) if body else {}
                if not isinstance(parsed, dict):
                    raise ValueError("请求必须是对象")
                if path.split('?', 1)[0] in matrixapi.PATHS:
                    status, result = matrixapi.handle(path.split('?', 1)[0], parsed, _current_uid)
                    log(f'  矩阵接口完成 uid={_current_uid}; path={path.split("?", 1)[0]}')
                elif path.split('?', 1)[0] in itemroutes.PATHS:
                    status, result = itemroutes.handle(path.split('?', 1)[0], parsed, _current_uid,
                        session=_item_session_epoch, seqnum=self.headers.get('seqnum'))
                    log(f'  道具接口完成 path={path.split("?", 1)[0]}; status={status}; '
                        f'seqnum={str(self.headers.get("seqnum"))[:24]}')
                elif path.split("?", 1)[0] in voucherroutes.PATHS:
                    status, result = voucherroutes.handle(
                        _current_uid, parsed, path=path.split("?", 1)[0])
                elif path.split("?", 1)[0] in skinroutes.PATHS:
                    result = skinroutes.handle(path.split("?", 1)[0], parsed, _current_uid)
                    status = 200
                elif path.split('?', 1)[0] in charrotation.PATHS:
                    status, result = charrotation.handle(path.split('?', 1)[0], parsed, _current_uid)
                elif path.split('?', 1)[0] in potentialroutes.PATHS:
                    status, result = potentialroutes.handle(_current_uid, parsed)
                elif path.split('?', 1)[0] in specialoperator.PATHS:
                    status, result = specialoperator.handle(path.split('?', 1)[0], parsed, _current_uid)
                    log(f'  特勤特化接口完成 uid={_current_uid}; path={path.split("?", 1)[0]}')
                else:
                    status, result = equipmentroutes.handle(path, parsed, _current_uid)
                self._json(status, result)
            except (ValueError, KeyError) as exc:
                log(f"  兼容请求无效 {path}: {exc}")
                self._json(400, {"error": str(exc)})
            except RuntimeError as exc:
                log(f'  兼容请求存档已更新 {path}: {exc}')
                self._json(409, {'error': '存档已更新，请重新同步后重试'})
            except Exception as exc:
                log(f"  兼容路由异常 {path}: {exc}")
                self._json(500, {"error": str(exc)})
            return

        observed_start = prepared_finish = None
        battle_uid = None
        if method == 'POST' and path.split('?', 1)[0] in ('/quest/battleStart', '/quest/battleFinish'):
            if _current_uid is None:
                load_state()
            if _current_uid is not None:
                battle_uid = _current_uid
                try:
                    parsed_battle = json.loads(body.decode('utf-8')) if body else {}
                    if path.split('?', 1)[0] == '/quest/battleStart':
                        observed_start = (mc.get_user_json(battle_uid), parsed_battle)
                    else:
                        prepared_finish = battletracking.prepare_finish(battle_uid, parsed_battle)
                except Exception as exc:
                    log(f'  模组任务读取未计入: {type(exc).__name__}')

        req = urllib.request.Request(UPSTREAM + path, data=body, method=method)
        for k in ("Content-Type", "Accept", "User-Agent", "Authorization", "GMKey", "secret"):
            v = self.headers.get(k)
            if v:
                req.add_header(k, v)
        # 有些路由用 @RequestHeader("secret") 取值（例如 /charBuild/evolveChar，
        # 精英化就是走它），但客户端根本不发这个头 —— 服务端会抛
        # MissingRequestHeaderException，前端表现为闪退。
        # 这里用登录时记下的当前玩家 secret 自动补上。
        if _current_secret and not self.headers.get("secret"):
            req.add_header("secret", _current_secret)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = resp.read()
                status = resp.status
                ctype = resp.headers.get("Content-Type", "application/json")
        except urllib.error.HTTPError as e:
            data = e.read()
            status = e.code
            ctype = e.headers.get("Content-Type", "application/json") if e.headers else "application/json"
        except Exception as e:  # noqa: BLE001
            data = json.dumps({"error": str(e)}).encode()
            status = 502
            ctype = "application/json"
            log(f"  upstream FAILED {path}: {e}")

        if status == 200 and path.split('?', 1)[0] == '/account/login':
            note_login_success(data)

        if status == 200 and path.split('?', 1)[0] == '/account/syncData':
            try:
                sync_response = json.loads(data)
                user_payload = sync_response.get('user')
                if isinstance(user_payload, dict):
                    # Keep service bookkeeping in MySQL, out of client schemas.
                    removed = any(key in user_payload for key in ('_rogueOffline', '_matrixOffline', 'exgachadata', '_itemReplays'))
                    user_payload.pop('_rogueOffline', None)
                    user_payload.pop('_matrixOffline', None)
                    user_payload.pop('exgachadata', None)
                    user_payload.pop('_itemReplays', None)
                    current = (user_payload.get('rlv2') or {}).get('current')
                    if isinstance(current, dict):
                        from gm.roguewire import project
                        project(current)
                        removed = True
                    if _current_uid is not None:
                        try:
                            has_gifts = mailroutes.has_gifts(mc.get_mails(_current_uid))
                            user_payload.setdefault('pushFlags', {})['hasGifts'] = has_gifts
                            removed = True
                        except Exception as exc:
                            log(f'  邮件红点读取失败，保留上游同步结果: {type(exc).__name__}')
                    if removed:
                        data = json.dumps(sync_response, ensure_ascii=False).encode('utf-8')
            except (ValueError, TypeError, AttributeError):
                pass

        if status == 200 and path.split('?', 1)[0] == '/account/syncStatus':
            try:
                heartbeat = json.loads(data)
                modified = (heartbeat.get('playerDataDelta') or {}).get('modified')
                if isinstance(modified, dict):
                    flags = modified.get('pushFlags')
                    if isinstance(flags, dict) and 'hasGifts' in flags:
                        flags['hasGifts'] = flags['hasGifts'] in (1, '1', True)
                    # Expedition routes send authoritative deltas. A queued
                    # heartbeat must not roll the client back to an older map.
                    modified.pop('rlv2', None)
                    data = json.dumps(heartbeat, ensure_ascii=False).encode('utf-8')
            except (ValueError, TypeError, AttributeError):
                pass

        if status == 200 and battle_uid is not None and (observed_start is not None or prepared_finish is not None):
            try:
                response = json.loads(data)
                if observed_start is not None:
                    battletracking.remember_start(battle_uid, *observed_start, response)
                if prepared_finish is not None:
                    try:
                        intel_report = enemyhandbook.commit_quest_settlement(
                            battle_uid, prepared_finish, response)
                        if intel_report.get('backup'):
                            data = json.dumps(response, ensure_ascii=False).encode('utf-8')
                            log('  敌方情报已累计: ' + json.dumps({
                                'unlocked': intel_report['unlocked'],
                                'backup': intel_report['backup']}, ensure_ascii=False))
                        elif intel_report.get('conflict'):
                            log('  敌方情报未累计: 账号数据并发变化，保留战斗结算')
                    except Exception as exc:  # The accepted battle result remains authoritative.
                        log(f'  敌方情报累计未完成: {type(exc).__name__}')
                    report = battletracking.finish(battle_uid, prepared_finish, response)
                    if report.get('backup') or report.get('replayed'):
                        data = json.dumps(response, ensure_ascii=False).encode('utf-8')
                    if report.get('backup'):
                        log(f'  模组任务已累计 uid={battle_uid}; missions={list(report["changed"])}; backup={report["backup"]}')
                    elif report.get('replayed'):
                        log(f'  模组任务重试已回传已提交进度: {list(report["changed"])}')
                    else:
                        log('  模组任务未累计: ' + json.dumps({
                            'stageId': (report.get('observed') or {}).get('stageId'),
                            'skipped': report.get('skipped', []),
                            'observed': report.get('observed', {}),
                            'sessionConsumed': report.get('sessionConsumed'),
                            'duplicate': report.get('duplicate', False),
                        }, ensure_ascii=False, separators=(',', ':')))
                else:
                    log('  模组任务未累计: 无匹配的开局上下文')
            except Exception as exc:
                # A tracker failure must not discard a genuine battle reward.
                log(f'  模组任务结算未计入: {type(exc).__name__}')

        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def do_PUT(self):
        self._handle("PUT")

    def do_HEAD(self):
        self._handle("HEAD")


class Srv(ThreadingHTTPServer):
    """ThreadingHTTPServer 已经带了 ThreadingMixIn，不要再重复混入（会导致 MRO 冲突）。"""
    daemon_threads = True
    allow_reuse_address = True


def main() -> int:
    global UPSTREAM
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--listen", type=int, default=10030)
    ap.add_argument("--upstream", default="http://127.0.0.1:10029")
    args = ap.parse_args()
    UPSTREAM = args.upstream.rstrip("/")
    load_state()
    # Warm read-only tables before accepting the first gameplay request.
    mc.load_roguelike_topic()
    mc.load_characters()

    httpd = Srv(("127.0.0.1", args.listen), ShimHandler)
    log(f"游戏 API 代理监听 http://127.0.0.1:{args.listen} -> {UPSTREAM}（/mail/* 本地接管）")
    log(f"当前玩家: uid={_current_uid}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        log("停止")
    return 0


if __name__ == "__main__":
    sys.exit(main())
