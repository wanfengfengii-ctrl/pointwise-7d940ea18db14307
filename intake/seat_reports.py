from dataclasses import dataclass

from service_support import identifier, is_text


@dataclass(frozen=True)
class SeatReport:
    round_id: str
    edition_id: str
    seat: str
    segments: tuple[dict, ...]


def assemble_seat_report(pack, entries):
    entries = tuple(entries)
    ordered_ids = tuple(entry['completion']['segment_id'] for entry in entries)
    if ordered_ids != tuple(rule.segment_id for rule in pack.segments):
        raise ValueError('cannot assemble a report without every completed segment in pack order')
    return SeatReport(pack.round_id, pack.edition_id, pack.seat, entries)


def encode_seat_report(report):
    return {
        'round_id': report.round_id,
        'edition_id': report.edition_id,
        'seat': report.seat,
        'segments': list(report.segments),
    }


def decode_seat_report(payload):
    fields = {'round_id', 'edition_id', 'seat', 'segments'}
    if not isinstance(payload, dict) or set(payload) != fields:
        raise ValueError('invalid seat report shape')
    if not is_text(payload['round_id']) or not is_text(payload['edition_id']):
        raise ValueError('invalid round or edition in report')
    if payload['seat'] not in ('A', 'B') or not isinstance(payload['segments'], list):
        raise ValueError('invalid report seat or segments')
    return SeatReport(payload['round_id'], payload['edition_id'], payload['seat'],
                      tuple(payload['segments']))


def completion_evidence(pack, segment_id, operation_id, tick, elapsed, intervals, exhausted_at):
    return {
        'completion_id': identifier('finish', pack.round_id, pack.edition_id, pack.seat,
                                    segment_id, operation_id),
        'round_id': pack.round_id,
        'edition_id': pack.edition_id,
        'seat': pack.seat,
        'segment_id': segment_id,
        'operation_id': operation_id,
        'tick': tick,
        'elapsed': elapsed,
        'intervals': [interval.to_json() for interval in intervals],
        'exhausted_at': exhausted_at,
    }
