from dataclasses import dataclass

from rules.segments import SegmentRule, SegmentValidationError, normalize_segments
from service_support import is_text


@dataclass(frozen=True)
class SeatPack:
    round_id: str
    edition_id: str
    seat: str
    segments: tuple[SegmentRule, ...]


def make_seat_pack(round_id, edition_id, seat, segments):
    return SeatPack(round_id, edition_id, seat, tuple(segments))


def encode_seat_pack(pack):
    return {
        'round_id': pack.round_id,
        'edition_id': pack.edition_id,
        'seat': pack.seat,
        'segments': [rule.to_json() for rule in pack.segments],
    }


def decode_seat_pack(raw):
    fields = {'round_id', 'edition_id', 'seat', 'segments'}
    if not isinstance(raw, dict) or set(raw) != fields:
        raise SegmentValidationError('invalid seat pack shape')
    if not is_text(raw['round_id']) or not is_text(raw['edition_id']):
        raise SegmentValidationError('invalid round or edition in seat pack')
    if raw['seat'] not in ('A', 'B'):
        raise SegmentValidationError('unknown seat in seat pack')
    return make_seat_pack(raw['round_id'], raw['edition_id'], raw['seat'],
                          normalize_segments(raw['segments']))
