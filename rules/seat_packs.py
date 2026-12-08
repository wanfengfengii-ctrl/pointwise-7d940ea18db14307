from dataclasses import dataclass

from rules.segments import SegmentValidationError, normalize_segments
from service_support import is_text


@dataclass(frozen=True)
class SeatPack:
    round_id: str
    edition_id: str
    seat: str
    segments: tuple
    recovery_clock_id: str | None = None


def make_seat_pack(round_id, edition_id, seat, segments, recovery_clock_id=None):
    return SeatPack(round_id, edition_id, seat, tuple(segments), recovery_clock_id)


def encode_seat_pack(pack):
    data = {
        'round_id': pack.round_id,
        'edition_id': pack.edition_id,
        'seat': pack.seat,
        'segments': [rule.to_json() for rule in pack.segments],
    }
    if pack.recovery_clock_id is not None:
        data['recovery_clock_id'] = pack.recovery_clock_id
    return data


def decode_seat_pack(raw):
    base_fields = {'round_id', 'edition_id', 'seat', 'segments'}
    if not isinstance(raw, dict) or not (base_fields <= set(raw)
                                         <= base_fields | {'recovery_clock_id'}):
        raise SegmentValidationError('invalid seat pack shape')
    if not is_text(raw['round_id']) or not is_text(raw['edition_id']):
        raise SegmentValidationError('invalid round or edition in seat pack')
    if raw['seat'] not in ('A', 'B'):
        raise SegmentValidationError('unknown seat in seat pack')
    recovery_clock_id = raw.get('recovery_clock_id')
    if recovery_clock_id is not None and not is_text(recovery_clock_id):
        raise SegmentValidationError('recovery_clock_id in seat pack must be a nonempty string')
    return make_seat_pack(raw['round_id'], raw['edition_id'], raw['seat'],
                          normalize_segments(raw['segments']), recovery_clock_id)
