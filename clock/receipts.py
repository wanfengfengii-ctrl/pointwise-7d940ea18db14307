import json
from dataclasses import asdict, dataclass

from clock.intervals import TimedInterval
from service_support import canonical, identifier


@dataclass(frozen=True)
class ClockReceipt:
    receipt_id: str
    round_id: str
    edition_id: str
    seat: str
    segment_id: str
    operation_id: str
    sequence: int
    action: str
    tick: int
    elapsed: int
    running: bool
    interval: TimedInterval | None
    exhausted_at: int | None

    def to_json(self):
        data = asdict(self)
        data['interval'] = None if self.interval is None else self.interval.to_json()
        return data


def clock_receipt_id(pack, segment_id, operation_id):
    return identifier('clock', pack.round_id, pack.edition_id, pack.seat, segment_id, operation_id)


def initialize_clock_receipts(db):
    db.execute('''CREATE TABLE IF NOT EXISTS clock_receipts (
        operation_id TEXT PRIMARY KEY,
        round_id TEXT NOT NULL,
        segment_id TEXT NOT NULL,
        sequence INTEGER NOT NULL,
        request TEXT NOT NULL,
        receipt TEXT NOT NULL,
        UNIQUE (round_id, segment_id, sequence)
    )''')


def find_clock_receipt(db, operation_id):
    row = db.execute('SELECT request, receipt FROM clock_receipts WHERE operation_id = ?',
                     (operation_id,)).fetchone()
    return None if row is None else (json.loads(row[0]), json.loads(row[1]))


def next_receipt_sequence(db, round_id, segment_id):
    return db.execute('''SELECT COALESCE(MAX(sequence), 0) + 1 FROM clock_receipts
        WHERE round_id = ? AND segment_id = ?''', (round_id, segment_id)).fetchone()[0]


def store_clock_receipt(db, request, receipt):
    response = receipt.to_json()
    db.execute('''INSERT INTO clock_receipts
        (operation_id, round_id, segment_id, sequence, request, receipt) VALUES (?, ?, ?, ?, ?, ?)''',
               (receipt.operation_id, receipt.round_id, receipt.segment_id, receipt.sequence,
                canonical(request), canonical(response)))
    return response


def list_segment_receipts(db, round_id, segment_id):
    rows = db.execute('''SELECT receipt FROM clock_receipts
        WHERE round_id = ? AND segment_id = ? ORDER BY sequence''', (round_id, segment_id))
    return [json.loads(row[0]) for row in rows]
