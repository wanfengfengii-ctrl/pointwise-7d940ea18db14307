from dataclasses import dataclass

from service_support import is_text


class SegmentValidationError(ValueError):
    pass


@dataclass(frozen=True)
class SegmentRule:
    segment_id: str
    seconds: int

    def to_json(self):
        return {'segment_id': self.segment_id, 'seconds': self.seconds}


def normalize_segments(raw):
    if not isinstance(raw, list) or not raw:
        raise SegmentValidationError('each seat needs an ordered nonempty segment list')
    segments = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict) or set(item) != {'segment_id', 'seconds'}:
            raise SegmentValidationError('a segment needs segment_id and seconds')
        segment_id = item['segment_id']
        seconds = item['seconds']
        if not is_text(segment_id) or segment_id in seen:
            raise SegmentValidationError('segment IDs must be nonempty and unique within a seat')
        if type(seconds) is not int or seconds <= 0:
            raise SegmentValidationError('segment seconds must be a positive integer')
        segments.append(SegmentRule(segment_id, seconds))
        seen.add(segment_id)
    return tuple(segments)
