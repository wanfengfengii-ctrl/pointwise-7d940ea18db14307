import json

from clock.controls import ClockConflict, read_site_tick, timing_for_completion
from clock.ledger import TimingLedger
from clock.receipts import list_segment_receipts
from intake.seat_reports import assemble_seat_report, completion_evidence, encode_seat_report
from seat.installations import InstallConflict, require_current_segment
from seat.progression import advance_segment
from service_support import canonical


class FinishConflict(ValueError):
    pass


def initialize_completions(db):
    db.execute('''CREATE TABLE IF NOT EXISTS completions (
        operation_id TEXT PRIMARY KEY,
        round_id TEXT NOT NULL,
        segment_id TEXT NOT NULL,
        position INTEGER NOT NULL,
        entry TEXT NOT NULL,
        result TEXT NOT NULL,
        UNIQUE (round_id, segment_id),
        UNIQUE (round_id, position)
    )''')


def find_completion(db, operation_id):
    row = db.execute('SELECT result FROM completions WHERE operation_id = ?',
                     (operation_id,)).fetchone()
    return None if row is None else json.loads(row[0])


def list_completed_segments(db, round_id):
    rows = db.execute('SELECT entry FROM completions WHERE round_id = ? ORDER BY position',
                      (round_id,))
    return [json.loads(row[0]) for row in rows]


def finish_segment(db, round_id, segment_id, operation_id, tick_source):
    prior = find_completion(db, operation_id)
    if prior is not None:
        original = prior['completion']
        if (original['round_id'], original['segment_id']) != (round_id, segment_id):
            raise FinishConflict('finish operation ID is already bound to another request')
        return prior

    ledger = TimingLedger(db)
    try:
        pack, progress = require_current_segment(db, round_id, segment_id)
        tick = read_site_tick(ledger, tick_source)
        state = timing_for_completion(db, pack, segment_id, tick)
    except (ClockConflict, InstallConflict) as error:
        raise FinishConflict(str(error)) from error

    completion = completion_evidence(pack, segment_id, operation_id, tick, state.elapsed,
                                     state.intervals, state.exhausted_at)
    entry = {'completion': completion, 'receipts': list_segment_receipts(db, round_id, segment_id)}
    advanced = advance_segment(db, pack, progress)
    next_rule = advanced.current_rule(pack)
    report = None
    if next_rule is None:
        entries = list_completed_segments(db, round_id)
        entries.append(entry)
        report = encode_seat_report(assemble_seat_report(pack, entries))
    result = {
        'completion': completion,
        'next_segment': next_rule.to_json() if next_rule else None,
        'report': report,
    }
    ledger.save(round_id, segment_id, state)
    ledger.record_tick(tick)
    db.execute('''INSERT INTO completions
        (operation_id, round_id, segment_id, position, entry, result) VALUES (?, ?, ?, ?, ?, ?)''',
               (operation_id, round_id, segment_id, progress.position, canonical(entry),
                canonical(result)))
    return result
