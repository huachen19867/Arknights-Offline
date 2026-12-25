"""Shared, table-backed recruit/upgrade voucher recognition; no persistence."""


def ticket_definition(detail, ticket_id):
    if not isinstance(ticket_id, str):
        return None
    return ((detail.get('recruitTickets') or {}).get(ticket_id)
            or (detail.get('upgradeTickets') or {}).get(ticket_id))


def grant_ticket(current, detail, ticket_id, now, source='event'):
    """Retain the true voucher ID; an upgrade voucher never becomes recruitment."""
    if not ticket_definition(detail, ticket_id):
        raise ValueError('当前主题没有该招募或物资配给券定义')
    item_type = (detail.get('items') or {}).get(ticket_id, {}).get('type')
    if item_type not in ('RECRUIT_TICKET', 'UPGRADE_TICKET'):
        raise ValueError('招募或物资配给券的真实道具类型无效')
    if type(now) is not int:
        raise ValueError('配给券取得时间无效')
    from .rogueengine import add_ticket
    return add_ticket(current, ticket_id, now, source=source)
