from __future__ import annotations

import sqlite3
from datetime import date

from .db import immediate_transaction, connect


class DomainError(Exception):
    pass


class AdjustmentConflictError(DomainError):
    """An adjustment conflicts with the order's quantity or reconciliation rules."""

    pass


def _one(connection, query, params=()):
    row = connection.execute(query, params).fetchone()
    if row is None:
        raise DomainError('resource not found')
    return row


def totals(connection, order_id: int) -> dict:
    dispatched = connection.execute('SELECT COALESCE(SUM(quantity), 0) AS value FROM dispatch_entries WHERE order_id=?', (order_id,)).fetchone()['value']
    row = connection.execute('''SELECT COALESCE(SUM(accepted_quantity),0) accepted,
        COALESCE(SUM(rejected_quantity),0) rejected, COALESCE(SUM(rework_quantity),0) rework,
        COALESCE(SUM(scrap_quantity),0) scrap FROM return_entries WHERE order_id=?''', (order_id,)).fetchone()
    returned = row['accepted'] + row['rejected'] + row['rework'] + row['scrap']
    return {'total_dispatched': dispatched, 'accepted': row['accepted'], 'rejected': row['rejected'],
            'rework': row['rework'], 'scrap': row['scrap'], 'total_returned': returned,
            'pending': dispatched - returned}


def status(order, reconciliation):
    dispatched, returned, pending = reconciliation['total_dispatched'], reconciliation['total_returned'], reconciliation['pending']
    if dispatched == 0:
        return 'Open'
    if pending == 0:
        return 'Closed'
    if returned > 0:
        return 'Partially Returned'
    if dispatched < order['total_quantity']:
        return 'Partially Dispatched'
    return 'In Process'


def order_view(connection, order):
    reconciliation = totals(connection, order['id'])
    result = dict(order)
    result['status'] = status(order, reconciliation)
    result['overdue'] = result['status'] != 'Closed' and date.fromisoformat(result['due_date']) < date.today()
    result['reconciliation'] = reconciliation
    return result


def create_order(payload, db_path=None):
    try:
        with immediate_transaction(db_path) as c:
            cursor = c.execute('INSERT INTO orders(order_number,description,subcontractor,total_quantity,due_date) VALUES (?,?,?,?,?)',
                               (payload.order_number, payload.description, payload.subcontractor, payload.total_quantity, payload.due_date.isoformat()))
            return order_view(c, _one(c, 'SELECT * FROM orders WHERE id=?', (cursor.lastrowid,)))
    except sqlite3.IntegrityError as exc:
        raise DomainError('order number already exists') from exc


def list_orders(db_path=None, subcontractor=None, overdue=None, status_filter=None):
    with connect(db_path) as c:
        query, params = 'SELECT * FROM orders', []
        filters = []
        if subcontractor:
            filters.append('subcontractor=?'); params.append(subcontractor)
        if filters: query += ' WHERE ' + ' AND '.join(filters)
        rows = [order_view(c, row) for row in c.execute(query, params).fetchall()]
        if status_filter: rows = [row for row in rows if row['status'] == status_filter]
        if overdue is not None: rows = [row for row in rows if row['overdue'] == overdue]
        return rows


def get_order(order_id, db_path=None):
    with connect(db_path) as c:
        return order_view(c, _one(c, 'SELECT * FROM orders WHERE id=?', (order_id,)))


def add_dispatch(order_id, payload, db_path=None):
    with immediate_transaction(db_path) as c:
        order = _one(c, 'SELECT * FROM orders WHERE id=?', (order_id,))
        current = totals(c, order_id)['total_dispatched']
        if current + payload.quantity > order['total_quantity']:
            raise DomainError('dispatch exceeds order quantity')
        try:
            cur = c.execute('INSERT INTO dispatch_entries(order_id,challan_number,quantity,entry_type,notes) VALUES (?,?,?,?,?)', (order_id, payload.challan_number, payload.quantity, 'dispatch', payload.notes))
        except sqlite3.IntegrityError as exc:
            raise DomainError('delivery challan number already exists') from exc
        return dict(_one(c, 'SELECT * FROM dispatch_entries WHERE id=?', (cur.lastrowid,)))


def add_return(order_id, payload, db_path=None):
    with immediate_transaction(db_path) as c:
        _one(c, 'SELECT * FROM orders WHERE id=?', (order_id,))
        reconciliation = totals(c, order_id)
        quantity = payload.accepted_quantity + payload.rejected_quantity + payload.rework_quantity + payload.scrap_quantity
        if quantity > reconciliation['pending']:
            raise DomainError('return exceeds pending dispatched quantity')
        cur = c.execute('''INSERT INTO return_entries(order_id,accepted_quantity,rejected_quantity,rework_quantity,scrap_quantity,entry_type,notes)
                           VALUES (?,?,?,?,?,?,?)''', (order_id, payload.accepted_quantity, payload.rejected_quantity, payload.rework_quantity, payload.scrap_quantity, 'return', payload.notes))
        return dict(_one(c, 'SELECT * FROM return_entries WHERE id=?', (cur.lastrowid,)))


def reverse_dispatch(order_id, entry_id, notes=None, db_path=None):
    with immediate_transaction(db_path) as c:
        original = _one(c, 'SELECT * FROM dispatch_entries WHERE id=? AND order_id=?', (entry_id, order_id))
        if original['entry_type'] == 'reversal': raise DomainError('entry is already a reversal')
        if c.execute('SELECT 1 FROM dispatch_entries WHERE original_entry_id=? AND entry_type="reversal"', (entry_id,)).fetchone(): raise DomainError('entry is already reversed')
        if original['quantity'] <= 0: raise DomainError('only positive dispatches can be reversed')
        if totals(c, order_id)['total_dispatched'] - original['quantity'] < 0: raise DomainError('reversal would make dispatched quantity negative')
        cur = c.execute('INSERT INTO dispatch_entries(order_id,challan_number,quantity,entry_type,original_entry_id,notes) VALUES (?,?,?,?,?,?)', (order_id, f"REV-{original['challan_number']}-{entry_id}", -original['quantity'], 'reversal', entry_id, notes))
        return dict(_one(c, 'SELECT * FROM dispatch_entries WHERE id=?', (cur.lastrowid,)))


def reverse_return(order_id, entry_id, notes=None, db_path=None):
    with immediate_transaction(db_path) as c:
        original = _one(c, 'SELECT * FROM return_entries WHERE id=? AND order_id=?', (entry_id, order_id))
        if original['entry_type'] == 'reversal': raise DomainError('entry is already a reversal')
        if c.execute('SELECT 1 FROM return_entries WHERE original_entry_id=? AND entry_type="reversal"', (entry_id,)).fetchone(): raise DomainError('entry is already reversed')
        values = [-original[key] for key in ('accepted_quantity','rejected_quantity','rework_quantity','scrap_quantity')]
        cur = c.execute('''INSERT INTO return_entries(order_id,accepted_quantity,rejected_quantity,rework_quantity,scrap_quantity,entry_type,original_entry_id,notes)
                           VALUES (?,?,?,?,?,?,?,?)''', (order_id, *values, 'reversal', entry_id, notes))
        return dict(_one(c, 'SELECT * FROM return_entries WHERE id=?', (cur.lastrowid,)))


def adjust_dispatch(order_id, payload, notes=None, db_path=None):
    with immediate_transaction(db_path) as c:
        order = _one(c, 'SELECT * FROM orders WHERE id=?', (order_id,))
        _one(c, 'SELECT * FROM dispatch_entries WHERE id=? AND order_id=?', (payload.original_entry_id, order_id))
        delta = payload.quantity or 0
        if delta == 0:
            raise DomainError('dispatch adjustment requires quantity')
        current = totals(c, order_id)['total_dispatched']
        if current + delta < 0:
            raise AdjustmentConflictError('dispatch adjustment makes net dispatched quantity negative')
        if current + delta > order['total_quantity']:
            raise AdjustmentConflictError('dispatch adjustment exceeds order quantity')
        cur = c.execute('INSERT INTO dispatch_entries(order_id,challan_number,quantity,entry_type,original_entry_id,notes) VALUES (?,?,?,?,?,?)', (order_id, f"ADJ-D-{payload.original_entry_id}-{abs(delta)}-{current}", delta, 'adjustment', payload.original_entry_id, notes or payload.notes))
        return dict(_one(c, 'SELECT * FROM dispatch_entries WHERE id=?', (cur.lastrowid,)))


def adjust_return(order_id, payload, notes=None, db_path=None):
    with immediate_transaction(db_path) as c:
        _one(c, 'SELECT * FROM orders WHERE id=?', (order_id,))
        _one(c, 'SELECT * FROM return_entries WHERE id=? AND order_id=?', (payload.original_entry_id, order_id))
        values = (payload.accepted_quantity, payload.rejected_quantity, payload.rework_quantity, payload.scrap_quantity)
        reconciliation = totals(c, order_id)
        delta = sum(values)
        if reconciliation['total_returned'] + delta > reconciliation['total_dispatched']:
            raise AdjustmentConflictError('return adjustment makes total returned quantity exceed dispatched quantity')
        cur = c.execute('''INSERT INTO return_entries(order_id,accepted_quantity,rejected_quantity,rework_quantity,scrap_quantity,entry_type,original_entry_id,notes)
                           VALUES (?,?,?,?,?,?,?,?)''', (order_id, *values, 'adjustment', payload.original_entry_id, notes or payload.notes))
        return dict(_one(c, 'SELECT * FROM return_entries WHERE id=?', (cur.lastrowid,)))


def history(order_id, db_path=None):
    with connect(db_path) as c:
        _one(c, 'SELECT id FROM orders WHERE id=?', (order_id,))
        dispatches = [dict(r) for r in c.execute('SELECT * FROM dispatch_entries WHERE order_id=? ORDER BY id', (order_id,))]
        returns = [dict(r) for r in c.execute('SELECT * FROM return_entries WHERE order_id=? ORDER BY id', (order_id,))]
        return {'order': get_order(order_id, db_path), 'dispatches': dispatches, 'returns': returns}


def subcontractor_summary(db_path=None):
    rows = {}
    for order in list_orders(db_path):
        item = rows.setdefault(order['subcontractor'], {'subcontractor': order['subcontractor'], 'orders': 0, 'total_quantity': 0, 'total_dispatched': 0, 'total_returned': 0, 'pending': 0})
        item['orders'] += 1; item['total_quantity'] += order['total_quantity']; item['total_dispatched'] += order['reconciliation']['total_dispatched']; item['total_returned'] += order['reconciliation']['total_returned']; item['pending'] += order['reconciliation']['pending']
    return list(rows.values())
