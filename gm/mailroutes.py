#!/usr/bin/env python3
"""Arknights_mine GM 后台 · 邮件路由

客户端会请求这些路径（取自 api_paths_raw.txt）：
    /mail/listMailBox
    /mail/receiveMail
    /mail/receiveAllMail
    /mail/removeAllReceivedMail
    /mail/getMetaInfoList
    /mailCollection/getList

服务端（hypergryph-1.9.3.jar）没有实现它们，会被全局 404 兜底吞掉，邮箱永远是空的。
这里由中间人直接接管这几个路径，数据落在 MySQL 的 account.mails 上。

客户端声明：Torappu.GetMetaInfoListResponse / ListMailBoxResponse / MailGet。
"""
from __future__ import annotations

import time
from copy import deepcopy

from . import mailcore as mc

RECEIVED = 1
PATHS = {"/mail/listMailBox", "/mail/receiveMail", "/mail/receiveAllMail",
         "/mail/removeAllReceivedMail", "/mail/getMetaInfoList", "/mailCollection/getList"}


def _envelope(**extra):
    d = {"pushMessage": [], "playerDataDelta": {"deleted": {}, "modified": {}}}
    d.update(extra)
    return d


def _visible(mails):
    now = int(time.time())
    return [mail for mail in mails if not int(mail.get('remove') or 0)
            and int(mail.get('expireAt') or 253402300799) >= now]


def _details(mail, uid):
    style = mail.get('style') or {}
    return {'mailId': mc.mail_number(mail['mailId']), 'type': 1, 'uid': str(uid),
            'items': mc.mail_rewards(mail.get('items', []), legacy=True),
            'from': str(mail.get('from') or mail.get('senderId') or 'system'),
            'subject': str(mail.get('subject') or '系统邮件'), 'content': str(mail.get('content') or ''),
            'createAt': int(mail.get('createAt') or 0), 'expireAt': int(mail.get('expireAt') or 253402300799),
            'receiveAt': int(mail.get('receiveAt') or 0), 'state': int(mail.get('state') or 0),
            'style': {'route': 1 if style.get('route') in (1, 'TO_MONTHLYSUB') else 0,
                      'banner': str(style.get('banner') or '')},
            'collectionId': str(mail.get('collectionId') or '')}


def _meta(mail):
    return {'mailId': mc.mail_number(mail['mailId']), 'surveyMailId': '',
            'state': int(mail.get('state') or 0), 'createTime': int(mail.get('createAt') or 0),
            'hasItem': bool(mail.get('items')), 'type': 1}


def has_gifts(mails):
    return any(not int(mail.get('state') or 0) for mail in _visible(mails))


def _pick_ids(body):
    ids = []
    for key in ('mailIdList', 'sysMailIdList', 'mailIds', 'ids'):
        values = body.get(key)
        if values is not None:
            if not isinstance(values, list):
                raise ValueError('邮件编号列表无效')
            ids.extend(values)
    return {mc.mail_number(value) for value in ids}


def _receive(uid, ids, single):
    mails_before = mc.get_mails(uid)
    mails = deepcopy(mails_before)
    selected = [mail for mail in _visible(mails) if mc.mail_number(mail['mailId']) in ids
                and not int(mail.get('state') or 0)]
    if len({mc.mail_number(mail['mailId']) for mail in selected}) != len(selected):
        return 409, {'result': 409, 'error': '重复邮件编号'}
    response = _envelope(items=[])
    if single:
        response['result'] = 0
    if not selected:
        return 200, response
    rewards = [item for mail in selected for item in mc.mail_rewards(mail.get('items', []), legacy=True)]
    user_before = mc.get_user_json(uid)
    user = deepcopy(user_before)
    changed = mc.grant_items(user, rewards, results=response['items'])
    for mail in selected:
        mail.update(state=RECEIVED, receiveAt=int(time.time()))
    user.setdefault('pushFlags', {})['hasGifts'] = has_gifts(mails)
    try:
        mc._save_module_change(uid, user_before, user, 'receive_mail',
                               mails_before=mails_before, mails_after=mails)
    except RuntimeError as exc:
        return 409, {'result': 409, 'error': str(exc)}
    modified = response['playerDataDelta']['modified']
    modified.update({name: user[name] for name in changed if user.get(name) != user_before.get(name)})
    modified['pushFlags'] = {'hasGifts': user['pushFlags']['hasGifts']}
    return 200, response


def _remove_all_received(uid: int, only_ids: set[int] | None) -> tuple[int, dict]:
    mails = mc.get_mails(uid)
    if only_ids is not None:
        keep = [m for m in mails if int(m.get("state") or 0) != RECEIVED
                or mc.mail_number(m["mailId"]) not in only_ids]
    else:
        # 官方请求带编号列表；空编号按路由名语义兜底删除全部已领取，
        # 而不是 200 静默 no-op 让「删除已读」按钮永远无效。
        keep = [m for m in mails if int(m.get("state") or 0) != RECEIVED]
    if len(keep) != len(mails):
        try:
            mc.set_mails_guarded(uid, mails, keep, "mail_remove_received")
        except RuntimeError as exc:
            return 409, {"result": 409, "error": str(exc)}
    return 200, _envelope()


# ---------------------------------------------------------------- 入口

def handle(path: str, body: dict, uid: int) -> tuple[int, dict] | None:
    """处理 /mail/* 请求；不认识的路径返回 None 交给上游服务端。"""
    path = path.split("?", 1)[0]
    if path not in PATHS:
        return None
    if not isinstance(body, dict):
        return 400, {"result": 400, "error": "邮件请求必须是对象"}
    try:
        if path == '/mailCollection/getList':
            return 200, {'unlockIdList': [], 'extraData': []}
        if path == '/mail/getMetaInfoList':
            cursor = body.get('from', 0)
            if type(cursor) is not int or not -(2**63) <= cursor < 2**63:
                raise ValueError('无效的邮件游标')
            return 200, {'result': [_meta(mail) for mail in reversed(_visible(mc.get_mails(uid)))]}
        if path == '/mail/receiveMail':
            kind = body.get('type', 1)
            if kind != 'FROM_SYSTEM' and (type(kind) is not int or kind != 1):
                raise ValueError('不是系统邮件')
            return _receive(uid, {mc.mail_number(body.get('mailId', body.get('sysMailId')))}, True)
        ids = _pick_ids(body)
        if path == '/mail/listMailBox':
            mails = _visible(mc.get_mails(uid))
            details = [_details(mail, uid) for mail in mails
                       if not body or mc.mail_number(mail['mailId']) in ids]
            return 200, _envelope(mailList=details, surveyMailList=[])
        if path == '/mail/receiveAllMail':
            return _receive(uid, ids, False)
        return _remove_all_received(uid, ids if body else None)
    except (TypeError, ValueError) as exc:
        return 400, {'result': 400, 'error': str(exc)}
