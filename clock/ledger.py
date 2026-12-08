import json
from dataclasses import dataclass

from clock.intervals import TimedInterval, validate_intervals
from service_support import canonical


@dataclass(frozen=True)
class TimingState:
    started_at: int | None = None
    intervals: tuple[TimedInterval, ...] = ()
    elapsed: int = 0
    exhausted_at: int | None = None


class TimingLedger:
    def __init__(self, db):
        self.db = db

    @staticmethod
    def initialize(db):
        db.execute('''CREATE TABLE IF NOT EXISTS timing (
            round_id TEXT NOT NULL,
            segment_id TEXT NOT NULL,
            state TEXT NOT NULL,
            PRIMARY KEY (round_id, segment_id)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS site_tick (
            slot INTEGER PRIMARY KEY CHECK (slot = 1),
            tick TEXT NOT NULL
        )''')

    def load(self, round_id, segment_id):
        row = self.db.execute('SELECT state FROM timing WHERE round_id = ? AND segment_id = ?',
                              (round_id, segment_id)).fetchone()
        if row is None:
            return TimingState()
        data = json.loads(row[0])
        intervals = validate_intervals(TimedInterval.from_json(value) for value in data['intervals'])
        return TimingState(data['started_at'], intervals, data['elapsed'], data['exhausted_at'])

    def save(self, round_id, segment_id, state):
        snapshot = {
            'started_at': state.started_at,
            'intervals': [interval.to_json() for interval in state.intervals],
            'elapsed': state.elapsed,
            'exhausted_at': state.exhausted_at,
        }
        self.db.execute('''INSERT INTO timing (round_id, segment_id, state) VALUES (?, ?, ?)
            ON CONFLICT(round_id, segment_id) DO UPDATE SET state = excluded.state''',
                        (round_id, segment_id, canonical(snapshot)))

    def last_tick(self):
        row = self.db.execute('SELECT tick FROM site_tick WHERE slot = 1').fetchone()
        return None if row is None else int(row[0])

    def record_tick(self, tick):
        self.db.execute('''INSERT INTO site_tick VALUES (1, ?)
            ON CONFLICT(slot) DO UPDATE SET tick = excluded.tick''', (str(tick),))
