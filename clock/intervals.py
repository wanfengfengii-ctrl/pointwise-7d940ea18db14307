from dataclasses import dataclass


@dataclass(frozen=True)
class TimedInterval:
    start: int
    end: int

    def __post_init__(self):
        if type(self.start) is not int or type(self.end) is not int:
            raise ValueError('interval endpoints must be integer ticks')
        if self.start < 0 or self.end < self.start:
            raise ValueError('invalid interval boundaries')

    def to_json(self):
        return [self.start, self.end]

    @classmethod
    def from_json(cls, value):
        if not isinstance(value, list) or len(value) != 2:
            raise ValueError('interval must contain exactly two ticks')
        return cls(*value)


def append_interval(intervals, interval):
    if intervals and interval.start < intervals[-1].end:
        raise ValueError('timing intervals overlap or are out of order')
    return (*intervals, interval)


def validate_intervals(intervals):
    checked = tuple(intervals)
    for previous, current in zip(checked, checked[1:]):
        if current.start < previous.end:
            raise ValueError('timing intervals overlap or are out of order')
    return checked


def sum_elapsed(intervals):
    return sum(interval.end - interval.start for interval in intervals)
