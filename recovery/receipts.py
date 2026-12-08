import json

from service_support import canonical, identifier


def recovery_receipt_id(pack, segment_id, kind, operation_id):
    return identifier('recovery', kind, pack.round_id, pack.edition_id, pack.seat,
                      segment_id, operation_id)


def _store_table(db, table):
    db.execute(f'''CREATE TABLE IF NOT EXISTS {table} (
        operation_id TEXT PRIMARY KEY,
        round_id TEXT NOT NULL,
        segment_id TEXT NOT NULL,
        request TEXT NOT NULL,
        receipt TEXT NOT NULL
    )''')


def initialize_recovery_receipts(db):
    for table in ('recovery_clock_ops', 'recovery_checkpoints', 'recovery_switches',
                  'recovery_applies', 'recovery_finishes'):
        _store_table(db, table)


_TABLES = {
    'clock': 'recovery_clock_ops',
    'checkpoint': 'recovery_checkpoints',
    'switch': 'recovery_switches',
    'apply': 'recovery_applies',
    'finish': 'recovery_finishes',
}


def store_operation(db, kind, operation_id, round_id, segment_id, request, receipt):
    table = _TABLES[kind]
    db.execute(
        f'INSERT INTO {table} (operation_id, round_id, segment_id, request, receipt)'
        ' VALUES (?, ?, ?, ?, ?)',
        (operation_id, round_id, segment_id,
         canonical(request), canonical(receipt)))
    return receipt


def find_operation(db, kind, operation_id):
    table = _TABLES[kind]
    row = db.execute(f'SELECT request, receipt FROM {table} WHERE operation_id = ?',
                     (operation_id,)).fetchone()
    return None if row is None else (json.loads(row[0]), json.loads(row[1]))


def list_kind(db, kind, round_id, segment_id):
    table = _TABLES[kind]
    rows = db.execute(
        f'SELECT receipt FROM {table} WHERE round_id = ? AND segment_id = ?',
        (round_id, segment_id))
    return [json.loads(row[0]) for row in rows]


def list_all_recovery_receipts(db, round_id, segment_id):
    receipts = []
    for kind in ('clock', 'checkpoint', 'switch', 'apply'):
        receipts.extend(list_kind(db, kind, round_id, segment_id))
    return sorted(receipts, key=lambda item: item['sequence'])
