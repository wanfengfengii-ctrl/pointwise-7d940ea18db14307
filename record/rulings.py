import json

from service_support import canonical, identifier


class RulingConflict(ValueError):
    pass


class GapRulingStore:
    def __init__(self, db):
        self.db = db

    @staticmethod
    def initialize(db):
        db.execute('''CREATE TABLE IF NOT EXISTS gap_rulings (
            operation_id TEXT PRIMARY KEY,
            round_id TEXT NOT NULL,
            ruling TEXT NOT NULL,
            request TEXT NOT NULL
        )''')

    def find(self, operation_id):
        row = self.db.execute('SELECT request, ruling FROM gap_rulings WHERE operation_id = ?',
                              (operation_id,)).fetchone()
        return None if row is None else (json.loads(row[0]), json.loads(row[1]))

    def list_for_switch(self, round_id, switch_id):
        rows = self.db.execute('SELECT ruling FROM gap_rulings WHERE round_id = ?', (round_id,))
        return [json.loads(row[0]) for row in rows
                if json.loads(row[0]).get('switch_id') == switch_id]

    def get(self, ruling_id):
        rows = self.db.execute('SELECT ruling FROM gap_rulings')
        for (stored,) in rows:
            ruling = json.loads(stored)
            if ruling.get('ruling_id') == ruling_id:
                return ruling
        return None


def issue_gap_ruling(db, round_id, operation_id, switch_receipt, gap_seconds):
    if not isinstance(switch_receipt, dict):
        raise RulingConflict('switch_receipt must be the original switch receipt object')
    if type(gap_seconds) is not int or gap_seconds < 0:
        raise RulingConflict('gap_seconds must be a nonnegative integer')
    gap_min = switch_receipt.get('gap_min')
    gap_max = switch_receipt.get('gap_max')
    if type(gap_min) is not int or type(gap_max) is not int or \
            not (gap_min <= gap_seconds <= gap_max):
        raise RulingConflict('gap_seconds must stay within the switch gap bounds')
    switch_id = switch_receipt.get('switch_id')
    if not switch_id:
        raise RulingConflict('switch receipt is missing its switch identity')

    store = GapRulingStore(db)
    request = {'round_id': round_id, 'operation_id': operation_id,
               'switch_receipt': switch_receipt, 'gap_seconds': gap_seconds}
    existing = store.find(operation_id)
    if existing is not None:
        original_request, original_ruling = existing
        if canonical(request) != canonical(original_request):
            raise RulingConflict('ruling operation ID is already bound to another request')
        return original_ruling
    if store.list_for_switch(round_id, switch_id):
        raise RulingConflict('this switch already has a recorded gap ruling')

    ruling_id = identifier('ruling', round_id, switch_id, gap_seconds)
    ruling = {
        'ruling_id': ruling_id,
        'round_id': round_id,
        'operation_id': operation_id,
        'switch_id': switch_id,
        'gap_seconds': gap_seconds,
        'gap_min': gap_min,
        'gap_max': gap_max,
        'switch_receipt': switch_receipt,
    }
    db.execute('INSERT INTO gap_rulings (operation_id, round_id, ruling, request) VALUES (?, ?, ?, ?)',
               (operation_id, round_id, canonical(ruling), canonical(request)))
    return ruling
