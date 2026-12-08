import json
from pathlib import Path

from tests.support import Match, operation


def _expect(actual, expected):
    if actual != expected:
        raise AssertionError(f'expected {expected!r}, got {actual!r}')


def _schedule(seat, position):
    if seat == 'A':
        if position == 0:
            return ((0, 2), (5, 6))
        start = position * 10
        return ((start, start + 7),)
    start = 20 + 5 * position
    return ((start, start + (2 if position == 0 else 1)),)


def _play_seat(match, edition, seat):
    round_id = edition['round_id']
    clock = match.clocks[seat]
    site = match.sites[seat]
    results = []
    expected_seconds = []
    for position, rule in enumerate(edition['packs'][seat]['segments']):
        segment_id, limit = rule['segment_id'], rule['seconds']
        schedule = _schedule(seat, position)
        elapsed = 0
        expected_intervals = []
        expected_deadline = None
        for slot, (start, stop) in enumerate(schedule):
            if elapsed == limit:
                break
            clock.set(start)
            opened = match.clock(seat, round_id, segment_id, f'{position}-{slot}-start', 'start')
            _expect((opened['running'], opened['elapsed']), (True, elapsed))
            if seat == 'A' and position == 1 and limit > 2:
                clock.set(start + 2)
                match.finish(seat, round_id, segment_id, f'{position}-finish', 409)
            duration = min(stop - start, limit - elapsed)
            elapsed += duration
            interval = [start, start + duration]
            expected_intervals.append(interval)
            if elapsed == limit:
                expected_deadline = interval[1]
            clock.set(stop)
            request = operation(round_id, segment_id, f'{position}-{slot}-stop', 'stop')
            last_run = slot == len(schedule) - 1 or elapsed == limit
            if seat == 'A' and position == 0 and last_run:
                before = site.post_losing_reply('/clock', request)
                site.reopen()
                stopped = site.post('/clock', request)
                _expect(stopped, before)
            else:
                stopped = site.post('/clock', request)
            _expect((stopped['tick'], stopped['interval'], stopped['elapsed'], stopped['exhausted_at']),
                    (stop, interval, elapsed, expected_deadline))
        result = match.finish(seat, round_id, segment_id, f'{position}-finish')
        completion = result['completion']
        _expect((completion['intervals'], completion['elapsed'], completion['exhausted_at']),
                (expected_intervals, elapsed, expected_deadline))
        results.append(result)
        expected_seconds.append(elapsed)
    report = results[-1]['report']
    _expect([item['completion'] for item in report['segments']],
            [result['completion'] for result in results])
    return report, expected_seconds


def run_sample(match, draft):
    edition = match.open_round(draft)
    round_id = edition['round_id']
    match.desk.stop()
    reports = {}
    expected = {}
    for seat in edition['seat_order']:
        reports[seat], expected[seat] = _play_seat(match, edition, seat)
    match.desk.start()

    first = match.submit(round_id, reports['A'])
    _expect(match.submit(round_id, reports['A']), first)
    pending = match.seal(round_id)
    _expect((pending['status'], pending['volume_id'], pending['missing_seats']), ('pending', None, ['B']))
    second = match.submit(round_id, reports['B'])
    _expect((second['missing_seats'], second['accepted_count']), ([], 2))
    volume = match.seal(round_id)
    _expect(volume['edition'], edition)
    _expect(volume['status'], 'sealed')
    actual = {row['seat']: [segment['seconds'] for segment in row['segments']] for row in volume['seats']}
    _expect(actual, expected)
    expected_totals = {seat: sum(seconds) for seat, seconds in expected.items()}
    _expect({row['seat']: row['total_seconds'] for row in volume['seats']}, expected_totals)
    for seat, report in reports.items():
        for entry in report['segments']:
            segment_id = entry['completion']['segment_id']
            source = volume['sources'][seat][segment_id]
            _expect((source['completion'], source['receipts']), (entry['completion'], entry['receipts']))
    match.desk.reopen()
    read_back = match.desk.get('/volumes/' + volume['volume_id'])
    _expect(read_back, volume)
    return {'volume': volume, 'read_back': read_back, 'pending': pending, 'reports': reports,
            'expected': expected, 'expected_totals': expected_totals}


def main():
    sample = Path(__file__).with_name('sample-round.json')
    draft = json.loads(sample.read_text(encoding='utf-8'))
    with Match() as match:
        run = run_sample(match, draft)
    reports = run['reports']
    archive = run['read_back']
    actual = {seat: [entry['completion']['elapsed'] for entry in report['segments']]
              for seat, report in reports.items()}
    _expect(actual, run['expected'])
    print(json.dumps({'round_id': archive['round_id'], 'missing_before': run['pending']['missing_seats'],
                      'volume_id': archive['volume_id'], 'seats': archive['seats']}, ensure_ascii=False))
    marker = {
        'case_id': 'v8',
        'input': {'draft': draft, 'runs': {
            seat: [_schedule(seat, position) for position in range(len(segments))]
            for seat, segments in draft['seats'].items()
        }},
        'expected': run['expected'],
        'actual': actual,
        'downstream_expected': run['expected_totals'],
        'downstream_actual': {row['seat']: row['total_seconds'] for row in archive['seats']},
        'code_paths': ['clock/controls.py', 'seat/completion.py', 'intake/evidence.py',
                       'record/totals.py', 'record/closing.py', 'record/lookup.py'],
        'oracle': 'Independently truncate each scheduled burst by its remaining segment seconds, sum only burst lengths, then add the segment results per seat.',
    }
    print('POINTWISE_SCENARIO ' + json.dumps(marker, ensure_ascii=False, separators=(',', ':')))


if __name__ == '__main__':
    main()
