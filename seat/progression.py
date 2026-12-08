from dataclasses import dataclass


@dataclass(frozen=True)
class SeatProgress:
    round_id: str
    position: int

    def current_rule(self, pack):
        if self.position >= len(pack.segments):
            return None
        return pack.segments[self.position]


def initialize_progress(db):
    db.execute('''CREATE TABLE IF NOT EXISTS seat_progress (
        round_id TEXT PRIMARY KEY,
        position INTEGER NOT NULL CHECK (position >= 0)
    )''')


def start_progress(db, pack):
    db.execute('INSERT INTO seat_progress (round_id, position) VALUES (?, 0)',
               (pack.round_id,))
    return SeatProgress(pack.round_id, 0)


def get_progress(db, round_id):
    row = db.execute('SELECT position FROM seat_progress WHERE round_id = ?',
                     (round_id,)).fetchone()
    return None if row is None else SeatProgress(round_id, row[0])


def advance_segment(db, pack, progress):
    if progress.round_id != pack.round_id or progress.current_rule(pack) is None:
        raise ValueError('no current segment to advance')
    new_position = progress.position + 1
    result = db.execute('UPDATE seat_progress SET position = ? WHERE round_id = ? AND position = ?',
                        (new_position, pack.round_id, progress.position))
    if result.rowcount != 1:
        raise RuntimeError('seat progress changed before advancement')
    return SeatProgress(pack.round_id, new_position)
