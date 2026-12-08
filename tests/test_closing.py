import unittest
from copy import deepcopy

from demo import run_sample
from tests.support import Match, make_draft, operation


class ClosingTest(unittest.TestCase):
    def setUp(self):
        self.match = self.enterContext(Match())

    def open_single(self, round_id='Q17', segment='rebuttal', seconds=7):
        rules = ((segment, seconds),)
        return self.match.open_round(make_draft(round_id, a=rules, b=rules))

    def measure(self, seat, round_id, segment, prefix, start, stop):
        clock = self.match.clocks[seat]
        clock.set(start)
        self.match.clock(seat, round_id, segment, prefix + '-start', 'start')
        clock.set(stop)
        self.match.clock(seat, round_id, segment, prefix + '-stop', 'stop')
        return self.match.finish(seat, round_id, segment, prefix + '-finish')['report']

    def test_pending_then_seal(self):
        self.open_single()
        a = self.measure('A', 'Q17', 'rebuttal', 'a', 0, 2)
        b = self.measure('B', 'Q17', 'rebuttal', 'b', 20, 21)
        request = {'round_id': 'Q17', 'report': a}
        deferred = self.match.desk.defer('/seat-reports', {'round_id': 'Q17', 'report': b})
        initial = self.match.desk.post_losing_reply('/seat-reports', request)
        self.match.desk.reopen()
        self.assertEqual(self.match.submit('Q17', a), initial)
        self.assertEqual((initial['accepted_count'], initial['missing_seats']), (1, ['B']))
        pending = self.match.seal('Q17')
        self.assertEqual((pending['status'], pending['volume_id'], pending['missing_seats']),
                         ('pending', None, ['B']))
        accepted_b = deferred.deliver()
        self.assertEqual((accepted_b['accepted_count'], accepted_b['missing_seats']), (2, []))
        again = self.match.submit('Q17', a)
        self.assertEqual((again['acceptance_id'], again['accepted_count'], again['missing_seats']),
                         (initial['acceptance_id'], 2, []))
        volume = self.match.seal('Q17')
        self.assertEqual(volume['status'], 'sealed')
        self.assertEqual([row['total_seconds'] for row in volume['seats']], [2, 1])
        self.assertEqual(self.match.seal('Q17'), volume)

    def test_foreign_receipt(self):
        self.open_single()
        original = self.measure('A', 'Q17', 'rebuttal', 'local', 1, 3)
        self.open_single('Q18')
        other = self.measure('A', 'Q18', 'rebuttal', 'foreign', 4, 6)
        for field in ('receipts', 'completion'):
            with self.subTest(field=field):
                mixed = deepcopy(original)
                mixed['segments'][0][field] = other['segments'][0][field]
                self.match.submit('Q17', mixed, 409)
                self.assertEqual(self.match.seal('Q17')['missing_seats'], ['A', 'B'])
        accepted = self.match.submit('Q17', original)
        self.assertEqual((accepted['accepted_count'], accepted['missing_seats']), (1, ['B']))

    def test_incomplete_report(self):
        self.open_single()
        real = self.measure('A', 'Q17', 'rebuttal', 'a', 3, 5)
        missing_finish = deepcopy(real)
        del missing_finish['segments'][0]['completion']
        wrong_elapsed = deepcopy(real)
        wrong_elapsed['segments'][0]['completion']['elapsed'] = 1
        missing_stop = deepcopy(real)
        missing_stop['segments'][0]['receipts'].pop()
        wrong_order = deepcopy(real)
        wrong_order['segments'][0]['receipts'].reverse()
        wrong_type = deepcopy(real)
        wrong_type['segments'][0]['receipts'][0]['sequence'] = True
        for invalid in (missing_finish, wrong_elapsed, missing_stop, wrong_order, wrong_type):
            self.match.submit('Q17', invalid, 409)
            self.assertEqual(self.match.seal('Q17')['missing_seats'], ['A', 'B'])
        accepted = self.match.submit('Q17', real)
        self.assertEqual(accepted['accepted_count'], 1)
        self.match.submit('Q17', wrong_elapsed, 409)
        self.assertEqual(self.match.submit('Q17', real), accepted)

    def test_unknown_round(self):
        self.match.seal('never-published', 404)
        self.open_single()
        result = self.match.seal('Q17')
        self.assertEqual((result['volume_id'], result['missing_seats']), (None, ['A', 'B']))

    def test_frozen_read(self):
        run = run_sample(self.match, make_draft())
        volume = run['read_back']
        self.assertEqual(volume, run['volume'])
        self.assertEqual(volume['edition']['seat_order'], ['A', 'B'])
        self.assertEqual(volume['seats'], [
            {'seat': 'A', 'total_seconds': 7, 'segments': [
                {'segment_id': 'opening', 'seconds': 3}, {'segment_id': 'rebuttal', 'seconds': 4},
            ]},
            {'seat': 'B', 'total_seconds': 3, 'segments': [
                {'segment_id': 'opening', 'seconds': 2}, {'segment_id': 'rebuttal', 'seconds': 1},
            ]},
        ])
        self.assertEqual(volume['sources']['A']['opening']['completion']['intervals'], [[0, 2], [5, 6]])
        rebuttal = volume['sources']['A']['rebuttal']
        self.assertEqual((rebuttal['completion']['exhausted_at'], rebuttal['receipts'][-1]['tick']), (14, 17))
        self.assertEqual(rebuttal['completion'], run['reports']['A']['segments'][1]['completion'])
        self.assertEqual(self.match.seal('Q17'), volume)

    def test_same_segment_id(self):
        edition = self.open_single()
        a = self.measure('A', 'Q17', 'rebuttal', 'same', 0, 3)
        b = self.measure('B', 'Q17', 'rebuttal', 'same', 20, 22)
        accepted = {'B': self.match.submit('Q17', b), 'A': self.match.submit('Q17', a)}
        volume = self.match.seal('Q17')
        self.assertEqual([row['total_seconds'] for row in volume['seats']], [3, 2])
        for seat, report in (('A', a), ('B', b)):
            source = volume['sources'][seat]['rebuttal']
            self.assertEqual((source['round_id'], source['edition_id'], source['seat'], source['segment_id']),
                             ('Q17', edition['edition_id'], seat, 'rebuttal'))
            self.assertEqual(source['acceptance_id'], accepted[seat]['acceptance_id'])
            self.assertEqual(source['completion'], report['segments'][0]['completion'])
            self.assertEqual(source['receipts'], report['segments'][0]['receipts'])
        left, right = (volume['sources'][seat]['rebuttal'] for seat in ('A', 'B'))
        self.assertNotEqual(left['receipts'][0]['receipt_id'], right['receipts'][0]['receipt_id'])

    def test_reinitialize(self):
        custom = make_draft('caller-round', a=(('reply', 9),), b=(('reply', 8),))
        edition = self.match.open_round(custom)
        a = self.measure('A', 'caller-round', 'reply', 'custom-a', 1, 6)
        b = self.measure('B', 'caller-round', 'reply', 'custom-b', 20, 24)
        self.match.submit('caller-round', a)
        self.match.submit('caller-round', b)
        volume = self.match.seal('caller-round')
        self.assertEqual([row['total_seconds'] for row in volume['seats']], [5, 4])
        for _ in range(2):
            self.match.desk.reopen()
            for site in self.match.sites.values():
                site.reopen()
        edited = make_draft('caller-round', a=(('reply', 99),), b=(('reply', 88),))
        self.assertEqual(self.match.desk.post('/rounds', edited), edition)
        self.assertEqual(self.match.desk.get('/volumes/' + volume['volume_id']), volume)
        self.assertEqual(self.match.seal('caller-round'), volume)
        for seat, prefix, report in (('A', 'custom-a', a), ('B', 'custom-b', b)):
            site = self.match.sites[seat]
            self.assertIsNone(self.match.install(edition, seat)['current_segment'])
            clock_request = operation('caller-round', 'reply', prefix + '-stop', 'stop')
            self.assertEqual(site.post('/clock', clock_request), report['segments'][0]['receipts'][-1])
            finish_request = operation('caller-round', 'reply', prefix + '-finish')
            self.assertEqual(site.post('/finish', finish_request)['report'], report)

    def test_unknown_number(self):
        self.open_single()
        for seat in ('A', 'B'):
            self.match.submit('Q17', self.match.finish(seat, 'Q17', 'rebuttal', 'done')['report'])
        volume = self.match.seal('Q17')
        self.match.desk.reopen()
        self.match.desk.get('/volumes/unknown-number', 404)
        self.assertEqual(self.match.desk.get('/volumes/' + volume['volume_id']), volume)
