def deadline_tick(started_at, remaining):
    return started_at + remaining


def effective_end(started_at, remaining, tick):
    return min(tick, deadline_tick(started_at, remaining))


def is_exhausted(started_at, remaining, tick):
    return tick >= deadline_tick(started_at, remaining)
