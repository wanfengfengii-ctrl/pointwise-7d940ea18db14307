from dataclasses import dataclass

from clock.deadlines import effective_end, is_exhausted
from clock.intervals import TimedInterval, append_interval, sum_elapsed, validate_intervals
from clock.receipts import ClockReceipt, clock_receipt_id
from intake.seat_reports import completion_evidence
from service_support import canonical, is_text


class EvidenceMismatch(ValueError):
    pass


@dataclass(frozen=True)
class VerifiedSegment:
    segment_id: str
    seconds: int
    completion: dict
    receipts: tuple[dict, ...]

    def to_json(self):
        return {
            'segment_id': self.segment_id,
            'seconds': self.seconds,
            'completion': self.completion,
            'receipts': list(self.receipts),
        }


def _read_operation(evidence, last_tick, seen):
    if not isinstance(evidence, dict):
        raise EvidenceMismatch('missing or malformed operation evidence')
    operation_id = evidence.get('operation_id')
    tick = evidence.get('tick')
    if not is_text(operation_id) or operation_id in seen:
        raise EvidenceMismatch('missing or repeated operation identity')
    if type(tick) is not int or tick < last_tick:
        raise EvidenceMismatch('invalid operation tick sequence')
    seen.add(operation_id)
    return operation_id, tick


def _verify_segment(pack, rule, entry, last_tick, seen_clock, seen_finish):
    if not isinstance(entry, dict) or set(entry) != {'completion', 'receipts'}:
        raise EvidenceMismatch('a segment needs completion and clock evidence')
    receipts = entry['receipts']
    if not isinstance(receipts, list):
        raise EvidenceMismatch('clock receipts must be ordered in a list')

    active_start = None
    intervals = ()
    elapsed = 0
    exhausted_at = None
    segment_id = rule.segment_id
    for sequence, original in enumerate(receipts, start=1):
        operation_id, last_tick = _read_operation(original, last_tick, seen_clock)
        action = original.get('action')
        interval = None
        remaining = rule.seconds - elapsed
        if action == 'start' and active_start is None and remaining > 0:
            active_start = last_tick
        elif action == 'stop' and active_start is not None:
            end = effective_end(active_start, remaining, last_tick)
            interval = TimedInterval(active_start, end)
            intervals = append_interval(intervals, interval)
            if is_exhausted(active_start, remaining, last_tick):
                exhausted_at = end
            elapsed += end - active_start
            active_start = None
        else:
            raise EvidenceMismatch('clock receipt is impossible in the segment sequence')
        expected = ClockReceipt(
            clock_receipt_id(pack, segment_id, operation_id), pack.round_id, pack.edition_id,
            pack.seat, segment_id, operation_id, sequence, action, last_tick, elapsed,
            active_start is not None, interval, exhausted_at,
        ).to_json()
        if canonical(original) != canonical(expected):
            raise EvidenceMismatch('clock receipt origin or measured state does not match')

    original_completion = entry['completion']
    operation_id, last_tick = _read_operation(original_completion, last_tick, seen_finish)
    if active_start is not None:
        remaining = rule.seconds - elapsed
        if not is_exhausted(active_start, remaining, last_tick):
            raise EvidenceMismatch('completion cannot end a segment still running')
        exhausted_at = effective_end(active_start, remaining, last_tick)
        intervals = append_interval(intervals, TimedInterval(active_start, exhausted_at))
    elapsed = sum_elapsed(validate_intervals(intervals))
    expected_completion = completion_evidence(pack, segment_id, operation_id, last_tick, elapsed,
                                              intervals, exhausted_at)
    if canonical(original_completion) != canonical(expected_completion):
        raise EvidenceMismatch('completion origin, intervals or reported seconds do not match')
    verified = VerifiedSegment(segment_id, elapsed, expected_completion, tuple(receipts))
    return verified, last_tick


def verify_seat_evidence(pack, report):
    if (report.round_id, report.edition_id, report.seat) != (pack.round_id, pack.edition_id, pack.seat):
        raise EvidenceMismatch('report is outside the published round, edition or seat')
    if len(report.segments) != len(pack.segments):
        raise EvidenceMismatch('report must cover every published segment exactly once')
    verified = []
    last_tick = 0
    seen_clock = set()
    seen_finish = set()
    for rule, entry in zip(pack.segments, report.segments):
        segment, last_tick = _verify_segment(pack, rule, entry, last_tick, seen_clock, seen_finish)
        verified.append(segment)
    return tuple(verified)
