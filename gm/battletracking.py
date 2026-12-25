"""Observe genuine quest settlements and commit module progress once.

The Java battle/reward path remains authoritative. No finish requests are
generated here. Missing start/assist/statistical evidence means no credit.
"""
import json
from copy import deepcopy
import threading
import time
import uuid
from . import mailcore as mc
from . import equipmissions

_schema_ready = False
_schema_lock = threading.Lock()


def ensure_schema():
    global _schema_ready
    with _schema_lock:
        if _schema_ready:
            return
        with mc.connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute('''CREATE TABLE IF NOT EXISTS gm_equipment_sessions (
                    uid BIGINT PRIMARY KEY, context_json LONGTEXT NOT NULL,
                    updated_at BIGINT NOT NULL) ENGINE=InnoDB''')
                cursor.execute('''CREATE TABLE IF NOT EXISTS gm_equipment_settlements (
                    uid BIGINT NOT NULL, fingerprint CHAR(64) NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY(uid,fingerprint)) ENGINE=InnoDB''')
        _schema_ready = True


def start_context(uid, user, body):
    if not isinstance(body, dict) or not isinstance(body.get('stageId'), str):
        return None
    practice = body.get('usePracticeTicket')
    squad = body.get('squad')
    if type(practice) is not int or practice not in (0, 1) or not isinstance(squad, dict):
        return None
    assist_ids = []
    assist = body.get('assistFriend')
    if assist not in (None, '', {}):
        if not isinstance(assist, dict):
            return None
        # The retained upstream reference represents assistFriend as
        # {assistChar: {charId: ...}}. Accept that shape (or its direct
        # charId variant) and keep unknown shapes conservative.
        assist_char = assist.get('assistChar')
        if isinstance(assist_char, dict) and isinstance(assist_char.get('charId'), str):
            assist_ids.append(assist_char['charId'])
        elif isinstance(assist.get('charId'), str):
            assist_ids.append(assist['charId'])
        else:
            return None
    slots = squad.get('slots')
    if not isinstance(slots, list) or not slots:
        return None
    roster = user.get('troop', {}).get('chars', {})
    owned = []
    for slot in slots:
        if slot is None:
            continue
        if not isinstance(slot, dict) or type(slot.get('charInstId')) is not int:
            return None
        operator = roster.get(str(slot['charInstId']))
        if isinstance(operator, dict) and isinstance(operator.get('charId'), str):
            owned.append(operator['charId'])
        elif not assist_ids:
            return None
        # A non-owned instance is accepted only when the request supplied a
        # recognized assist identity; it is never included in owned_char_ids.
    if not owned:
        return None
    return {'uid': uid, 'stage_id': body['stageId'], 'practice': practice == 1,
            'roster_verified': True, 'owned_char_ids': sorted(set(owned)),
            'assist_char_ids': sorted(set(assist_ids)),
            'captured_at': int(time.time()), 'session_id': uuid.uuid4().hex}


def remember_start(uid, user, body, response):
    if response.get('result') != 0:
        return
    ensure_schema()
    context = start_context(uid, user, body)
    # Remove stale context even when this new start uses an unsupported shape.
    with mc.connect() as conn:
        with conn.cursor() as cursor:
            if context is None:
                cursor.execute('DELETE FROM gm_equipment_sessions WHERE uid=%s', (uid,))
            else:
                payload = json.dumps(context, separators=(',', ':'))
                now = int(time.time())
                cursor.execute('''INSERT INTO gm_equipment_sessions (uid,context_json,updated_at)
                                  VALUES (%s,%s,%s)
                                  ON DUPLICATE KEY UPDATE context_json=VALUES(context_json),
                                  updated_at=VALUES(updated_at)''', (uid, payload, now))


def prepare_finish(uid, body):
    if not isinstance(body, dict) or not isinstance(body.get('data'), str):
        return None
    ensure_schema()
    rows = mc._rows('SELECT context_json FROM gm_equipment_sessions WHERE uid=%s', (uid,))
    raw_context = None
    context = None
    if rows:
        raw_context = rows[0]['context_json']
        if isinstance(raw_context, (bytes, bytearray)):
            raw_context = raw_context.decode('utf-8')
        context = json.loads(raw_context)
    user = mc.get_user_json(uid)
    decoded = equipmissions.decrypt_data(body['data'], user.get('pushFlags', {}).get('status'))
    return context, decoded, raw_context


def consume_start_context(uid, raw_context):
    """Delete only the start session that produced this settlement."""
    with mc.connect() as conn:
        with conn.cursor() as cursor:
            cursor.execute('DELETE FROM gm_equipment_sessions WHERE uid=%s AND context_json=%s',
                           (uid, raw_context))
            return cursor.rowcount == 1


def replay_committed(uid, decoded, response, *, equip_table=None, known_char_ids=None):
    """Replay saved progress without touching any current battle session."""
    key = equipmissions.settlement_key(uid, decoded)
    rows = mc._rows('SELECT fingerprint FROM gm_equipment_settlements WHERE uid=%s AND fingerprint=%s',
                    (uid, key))
    if rows:
        # If a committed battle response was lost, return only mission values
        # supported by the current evidence-backed tracker, never the full
        # account mission dictionary.
        user = mc.get_user_json(uid)
        missions = ((user.get('equipment') or {}).get('missions') or {})
        if equip_table is None:
            equip_table = mc.load_uniequip()
        if known_char_ids is None:
            known_char_ids = mc.load_characters().keys()
        replayable = equipmissions.replayable_mission_ids(equip_table, known_char_ids)
        saved = {mission_id: deepcopy(missions[mission_id])
                 for mission_id in replayable
                 if isinstance(missions.get(mission_id), dict)}
        if saved:
            modified = response.setdefault('playerDataDelta', {}).setdefault('modified', {})
            equipment_delta = modified.setdefault('equipment', {})
            equipment_delta.setdefault('missions', {}).update(saved)
            return {'replayed': True, 'changed': saved}
        return {'skipped': ['settlement_receipt_without_saved_missions']}
    return None


def finish(uid, prepared, response):
    if prepared is None or response.get('result') != 0:
        return {}
    context, decoded, raw_context = prepared
    # An old response can be retried after a new battle has already started.
    # Its receipt takes precedence over that unrelated current start context.
    replay = replay_committed(uid, decoded, response)
    if replay is not None:
        return replay
    if context is None:
        return {'skipped': ['no_matching_start_context']}
    if context.get('uid') != uid:
        raise ValueError('battle account mismatch')
    equip_table = mc.load_uniequip()
    known_char_ids = set(mc.load_characters())
    context = {**context, 'settlement_success': True}
    for attempt in range(2):
        before = mc.get_user_json(uid)
        after, report = equipmissions.update_progress(
            before, decoded, equip_table, context, known_char_ids=known_char_ids)
        if not report['changed']:
            # A delayed finish without a saved receipt may be older than the
            # currently stored context. Consume only after the stage and
            # battle timestamps prove this response belongs to that context.
            if report.get('settlementKey'):
                report['sessionConsumed'] = consume_start_context(uid, raw_context)
                if not report['sessionConsumed']:
                    report['skipped'].append('battle_start_context_replaced_or_consumed')
            else:
                report['sessionConsumed'] = False
                report['skipped'].append('battle_start_context_does_not_match_settlement')
            return report
        # Validate and merge before committing: keep upstream equipment fields
        # and other missions instead of replacing the entire equipment delta.
        delta = response.get('playerDataDelta', {})
        if not isinstance(delta, dict) or not isinstance(delta.get('modified', {}), dict):
            raise ValueError('invalid battle playerDataDelta')
        equipment_delta = deepcopy(delta.get('modified', {}).get('equipment', {}))
        if not isinstance(equipment_delta, dict) or not isinstance(equipment_delta.get('missions', {}), dict):
            raise ValueError('invalid battle equipment delta')
        mission_delta = equipment_delta.setdefault('missions', {})
        for mission_id, change in report['changed'].items():
            previous = mission_delta.get(mission_id, {})
            if not isinstance(previous, dict) or not isinstance(change, dict):
                raise ValueError('invalid battle mission delta')
            mission_delta[mission_id] = {**previous, **change}
        try:
            backup = mc._save_module_change(uid, before, after, 'equipment_missions',
                                            receipt=report['settlementKey'],
                                            session_context_json=raw_context)
        except RuntimeError:
            if attempt == 0:
                continue
            raise
        if backup:
            response.setdefault('playerDataDelta', {}).setdefault('modified', {})['equipment'] = equipment_delta
            report['backup'] = backup
        else:
            # A concurrent commit may have inserted the receipt since the
            # initial read. Never send the uncommitted, incremented `after`.
            replay = replay_committed(uid, decoded, response)
            report = replay if replay is not None else report
            report['duplicate'] = True
        return report

    return {}
