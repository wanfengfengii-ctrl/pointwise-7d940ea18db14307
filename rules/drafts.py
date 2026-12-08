from dataclasses import dataclass

from rules.segments import SegmentRule, SegmentValidationError, normalize_segments
from service_support import is_text

SEAT_ORDER = ('A', 'B')


@dataclass(frozen=True)
class RoundDraft:
    round_id: str
    seats: tuple[tuple[str, tuple[SegmentRule, ...]], ...]
    recovery_clock_id: str | None = None


def prepare_draft(payload):
    if not isinstance(payload, dict) or not ({'round_id', 'seats'} <= set(payload)
                                             <= {'round_id', 'seats', 'recovery_clock_id'}):
        raise SegmentValidationError('round_id and seats are required')
    round_id = payload['round_id']
    raw_seats = payload['seats']
    if not is_text(round_id):
        raise SegmentValidationError('round_id must be a nonempty string')
    if not isinstance(raw_seats, dict) or set(raw_seats) != set(SEAT_ORDER):
        raise SegmentValidationError('the edition must contain seats A and B')
    recovery_clock_id = payload.get('recovery_clock_id')
    if recovery_clock_id is not None and not is_text(recovery_clock_id):
        raise SegmentValidationError('recovery_clock_id must be a nonempty string when provided')
    seats = tuple((seat, normalize_segments(raw_seats[seat])) for seat in SEAT_ORDER)
    if recovery_clock_id is not None and len(seats[0][1]) != 1:
        raise SegmentValidationError('a recovery pilot seat A may schedule exactly one segment')
    return RoundDraft(round_id, seats, recovery_clock_id)
