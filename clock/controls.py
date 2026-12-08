from dataclasses import replace

from clock.deadlines import effective_end, is_exhausted
from clock.intervals import TimedInterval, append_interval, sum_elapsed
from clock.ledger import TimingLedger, TimingState
from clock.receipts import (ClockReceipt, clock_receipt_id, find_clock_receipt,
                            next_receipt_sequence, store_clock_receipt)
from seat.allowance import remaining_seconds
from seat.installations import InstallConflict, require_current_segment


class ClockConflict(ValueError):
    pass


def read_site_tick(ledger, tick_source):
    tick = tick_source()
    last = ledger.last_tick()
    if type(tick) is not int or tick < 0 or (last is not None and tick < last):
        raise ClockConflict('site clock must provide nondecreasing nonnegative integer ticks')
    return tick


def _settle_run(state, remaining, tick):
    start = state.started_at
    end = effective_end(start, remaining, tick)
    interval = TimedInterval(start, end)
    intervals = append_interval(state.intervals, interval)
    exhausted_at = end if is_exhausted(start, remaining, tick) else None
    return TimingState(None, intervals, sum_elapsed(intervals), exhausted_at), interval


def apply_clock_action(db, round_id, segment_id, operation_id, action, tick_source):
    request = {'round_id': round_id, 'segment_id': segment_id, 'action': action}
    existing = find_clock_receipt(db, operation_id)
    if existing is not None:
        original_request, original_receipt = existing
        if request != original_request:
            raise ClockConflict('clock operation ID is already bound to another request')
        return original_receipt

    try:
        pack, _ = require_current_segment(db, round_id, segment_id)
    except InstallConflict as error:
        raise ClockConflict(str(error)) from error
    ledger = TimingLedger(db)
    tick = read_site_tick(ledger, tick_source)
    state = ledger.load(round_id, segment_id)
    remaining = remaining_seconds(pack, segment_id, state.elapsed)
    interval = None
    if action == 'start':
        if state.started_at is not None or remaining == 0:
            raise ClockConflict('segment is already running or its allowance is exhausted')
        updated = replace(state, started_at=tick)
    elif action == 'stop':
        if state.started_at is None:
            raise ClockConflict('segment has no open run to stop')
        updated, interval = _settle_run(state, remaining, tick)
    else:
        raise ClockConflict('unknown clock action')

    sequence = next_receipt_sequence(db, round_id, segment_id)
    receipt = ClockReceipt(
        clock_receipt_id(pack, segment_id, operation_id), round_id, pack.edition_id,
        pack.seat, segment_id, operation_id, sequence, action, tick, updated.elapsed,
        updated.started_at is not None, interval, updated.exhausted_at,
    )
    ledger.save(round_id, segment_id, updated)
    ledger.record_tick(tick)
    return store_clock_receipt(db, request, receipt)


def timing_for_completion(db, pack, segment_id, tick):
    state = TimingLedger(db).load(pack.round_id, segment_id)
    if state.started_at is None:
        return state
    remaining = remaining_seconds(pack, segment_id, state.elapsed)
    if not is_exhausted(state.started_at, remaining, tick):
        raise ClockConflict('current segment is still running')
    settled, _ = _settle_run(state, remaining, tick)
    return settled
