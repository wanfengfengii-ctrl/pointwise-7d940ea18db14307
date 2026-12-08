def _ordered_results(edition, reports):
    by_seat = {report.seat: report for report in reports}
    for pack in edition.packs:
        report = by_seat[pack.seat]
        by_segment = {segment['segment_id']: segment for segment in report.segments}
        yield pack, report, tuple(by_segment[rule.segment_id] for rule in pack.segments)


def summarize_timing(edition, reports):
    seats = []
    for pack, _, verified in _ordered_results(edition, reports):
        segments = [{'segment_id': segment['segment_id'], 'seconds': segment['seconds']}
                    for segment in verified]
        seats.append({
            'seat': pack.seat,
            'total_seconds': sum(segment['seconds'] for segment in segments),
            'segments': segments,
        })
    return seats


def index_receipt_sources(edition, reports):
    sources = {}
    for pack, report, verified in _ordered_results(edition, reports):
        seat_sources = {}
        for segment in verified:
            segment_id = segment['segment_id']
            source = {
                'round_id': edition.round_id,
                'edition_id': edition.edition_id,
                'seat': pack.seat,
                'segment_id': segment_id,
                'acceptance_id': report.acceptance_id,
                'completion': segment['completion'],
                'receipts': segment['receipts'],
            }
            if 'recovery' in segment['completion']:
                source['recovery'] = segment['completion']['recovery']
            seat_sources[segment_id] = source
        sources[pack.seat] = seat_sources
    return sources
