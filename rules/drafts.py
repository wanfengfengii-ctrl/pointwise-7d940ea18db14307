from dataclasses import dataclass

from rules.segments import SegmentRule, SegmentValidationError, normalize_segments
from service_support import is_text


SEAT_ORDER = ('A', 'B')


@dataclass(frozen=True)
class RoundDraft:
    round_id: str
    seats: tuple[tuple[str, tuple[SegmentRule, ...]], ...]


def prepare_draft(payload):
    if not isinstance(payload, dict) or set(payload) != {'round_id', 'seats'}:
        raise SegmentValidationError('round_id and seats are required')
    round_id = payload['round_id']
    raw_seats = payload['seats']
    if not is_text(round_id):
        raise SegmentValidationError('round_id must be a nonempty string')
    if not isinstance(raw_seats, dict) or set(raw_seats) != set(SEAT_ORDER):
        raise SegmentValidationError('the edition must contain seats A and B')
    return RoundDraft(round_id, tuple((seat, normalize_segments(raw_seats[seat]))
                                      for seat in SEAT_ORDER))
