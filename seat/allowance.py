def fixed_allowance(pack, segment_id):
    for rule in pack.segments:
        if rule.segment_id == segment_id:
            return rule.seconds
    raise ValueError('segment is absent from the installed seat pack')


def remaining_seconds(pack, segment_id, elapsed):
    remaining = fixed_allowance(pack, segment_id) - elapsed
    if elapsed < 0 or remaining < 0:
        raise ValueError('elapsed time is outside the fixed allowance')
    return remaining
