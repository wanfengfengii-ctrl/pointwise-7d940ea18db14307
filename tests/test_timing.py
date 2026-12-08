import unittest

from tests.support import Match, make_draft, operation


class TimingTest(unittest.TestCase):
    def setUp(self):
        self.match = self.enterContext(Match())
        self.clock = self.match.clocks['A']
        self.site = self.match.sites['A']

    def open(self, a=(('opening', 7),), b=(('opening', 5),)):
        return self.match.open_round(make_draft(a=a, b=b))

    def act(self, op, action, tick, expected=200, segment='opening'):
        self.clock.set(tick)
        return self.match.clock('A', 'Q17', segment, op, action, expected)

    def finish(self, op='finish', expected=200, segment='opening'):
        return self.match.finish('A', 'Q17', segment, op, expected)

    def test_pause_gap(self):
        self.open()
        self.match.desk.stop()
        self.assertTrue(self.act('start-1', 'start', 0)['running'])
        self.assertEqual(self.act('stop-1', 'stop', 2)['elapsed'], 2)
        restarted = self.act('start-2', 'start', 5)
        self.assertEqual(restarted['elapsed'], 2)
        self.assertTrue(restarted['running'])
        last = self.act('stop-2', 'stop', 6)
        self.assertEqual((last['interval'], last['elapsed']), ([5, 6], 3))
        result = self.finish()
        self.assertEqual(result['completion']['intervals'], [[0, 2], [5, 6]])
        self.assertEqual(result['completion']['elapsed'], 3)
        self.match.desk.start()
        self.assertEqual(self.match.submit('Q17', result['report'])['missing_seats'], ['B'])
        b = self.match.finish('B', 'Q17', 'opening', 'finish')
        self.match.submit('Q17', b['report'])
        self.assertEqual(self.match.seal('Q17')['seats'][0]['total_seconds'], 3)

    def test_same_tick(self):
        self.open(a=(('opening', 2),))
        self.act('start-1', 'start', 3)
        stopped = self.act('stop-1', 'stop', 3)
        self.assertEqual((stopped['interval'], stopped['elapsed'], stopped['exhausted_at']),
                         ([3, 3], 0, None))
        self.act('start-2', 'start', 4)
        next_stop = self.act('stop-2', 'stop', 6)
        self.assertEqual((next_stop['elapsed'], next_stop['exhausted_at']), (2, 6))
        result = self.finish()
        self.assertEqual(result['completion']['intervals'], [[3, 3], [4, 6]])
        self.match.submit('Q17', result['report'])

    def test_deadline(self):
        self.open(a=(('opening', 4),))
        self.act('start', 'start', 0)
        stopped = self.act('stop', 'stop', 7)
        self.assertEqual((stopped['tick'], stopped['interval'], stopped['exhausted_at']), (7, [0, 4], 4))
        self.assertEqual(stopped['elapsed'], 4)
        result = self.finish()['completion']
        self.assertEqual((result['elapsed'], result['intervals'], result['exhausted_at']), (4, [[0, 4]], 4))

    def test_exact_deadline(self):
        self.open(a=(('opening', 4),))
        self.act('start', 'start', 0)
        stopped = self.act('stop', 'stop', 4)
        self.assertEqual((stopped['tick'], stopped['exhausted_at'], stopped['running']), (4, 4, False))
        self.assertEqual(stopped['interval'], [0, 4])
        self.act('another-start', 'start', 5, 409)
        result = self.finish()
        self.assertEqual(len(result['report']['segments'][0]['receipts']), 2)

    def test_finish_at_deadline(self):
        self.open(a=(('opening', 4),))
        self.act('start', 'start', 0)
        self.clock.set(4)
        result = self.finish()
        evidence = result['report']['segments'][0]
        self.assertEqual([receipt['action'] for receipt in evidence['receipts']], ['start'])
        self.assertEqual((evidence['completion']['intervals'], evidence['completion']['exhausted_at']),
                         ([[0, 4]], 4))
        self.match.submit('Q17', result['report'])
        self.match.submit('Q17', self.match.finish('B', 'Q17', 'opening', 'b-finish')['report'])
        volume = self.match.seal('Q17')
        self.assertEqual(volume['seats'][0]['total_seconds'], 4)
        self.assertEqual(volume['sources']['A']['opening']['completion'], result['completion'])

    def test_finish_while_running(self):
        edition = self.open(a=(('opening', 7), ('rebuttal', 4)))
        self.act('start', 'start', 0)
        self.clock.set(2)
        failed = self.finish(expected=409)
        self.assertIn('still running', failed['error'])
        self.assertEqual(self.match.install(edition, 'A')['current_segment']['segment_id'], 'opening')
        stopped = self.act('stop', 'stop', 3)
        self.assertEqual(stopped['elapsed'], 3)
        result = self.finish()
        self.assertEqual(result['next_segment'], {'segment_id': 'rebuttal', 'seconds': 4})
        self.assertEqual(result['completion']['elapsed'], 3)
        self.assertIsNone(result['report'])

    def test_ordered_completion(self):
        self.open(a=(('opening', 3), ('rebuttal', 5)))
        self.finish('finish-last', 409, segment='rebuttal')
        self.act('start-first', 'start', 0)
        self.act('stop-first', 'stop', 2)
        first = self.finish('finish-first')
        self.assertEqual(first['next_segment'], {'segment_id': 'rebuttal', 'seconds': 5})
        start = self.act('start-last', 'start', 3, segment='rebuttal')
        self.assertEqual(start['elapsed'], 0)
        self.act('stop-last', 'stop', 7, segment='rebuttal')
        last = self.finish('finish-last', segment='rebuttal')
        self.assertIsNone(last['next_segment'])
        self.assertEqual([(row['completion']['segment_id'], row['completion']['elapsed'])
                          for row in last['report']['segments']], [('opening', 2), ('rebuttal', 4)])
        self.match.submit('Q17', last['report'])

    def test_zero_use(self):
        self.open()
        result = self.finish()
        evidence = result['report']['segments'][0]
        self.assertEqual(evidence['receipts'], [])
        self.assertTrue(evidence['completion']['completion_id'])
        self.assertEqual((evidence['completion']['elapsed'], evidence['completion']['intervals']), (0, []))
        self.act('late-start', 'start', 1, 409)
        self.match.submit('Q17', result['report'])

    def test_reopen_receipt(self):
        self.open()
        self.act('start', 'start', 0)
        self.clock.set(2)
        request = operation('Q17', 'opening', 'stop', 'stop')
        original = self.site.post_losing_reply('/clock', request)
        self.site.reopen()
        self.clock.set(6)
        replayed = self.site.post('/clock', request)
        self.assertEqual(replayed, original)
        self.assertEqual((replayed['tick'], replayed['elapsed'], replayed['sequence']), (2, 2, 2))
        self.assertFalse(replayed['running'])
        result = self.finish()
        receipts = result['report']['segments'][0]['receipts']
        self.assertEqual([receipt['operation_id'] for receipt in receipts], ['start', 'stop'])
        self.assertEqual(receipts[-1], original)

    def test_changed_request(self):
        self.open()
        self.act('start', 'start', 0)
        original = self.act('stop', 'stop', 2)
        self.act('stop', 'start', 3, 409)
        self.act('stop', 'stop', 4, 409, segment='rebuttal')
        self.assertEqual(self.act('stop', 'stop', 5), original)
        evidence = self.finish()['report']['segments'][0]
        self.assertEqual(len(evidence['receipts']), 2)
        self.assertEqual(evidence['completion']['elapsed'], 2)

    def test_replay_after_advance(self):
        edition = self.open(a=(('opening', 7), ('rebuttal', 4)))
        self.act('start', 'start', 0)
        original = self.act('stop', 'stop', 2)
        self.finish()
        self.site.reopen()
        self.assertEqual(self.act('stop', 'stop', 8), original)
        self.assertEqual(self.match.install(edition, 'A')['current_segment']['segment_id'], 'rebuttal')
        last = self.finish('finish-last', segment='rebuttal')
        self.assertEqual([row['completion']['elapsed'] for row in last['report']['segments']], [2, 0])
        self.assertEqual(last['report']['segments'][0]['receipts'][-1], original)

    def test_finish_replay(self):
        self.open()
        self.act('start', 'start', 0)
        self.act('stop', 'stop', 1)
        request = operation('Q17', 'opening', 'last')
        original = self.site.post_losing_reply('/finish', request)
        self.site.reopen()
        self.clock.set(6)
        self.assertEqual(self.site.post('/finish', request), original)
        self.site.post('/finish', operation('Q17', 'rebuttal', 'last'), 409)
        self.site.post('/finish', operation('Q17', 'opening', 'new-finish'), 409)
        self.assertEqual(len(original['report']['segments']), 1)
        self.assertEqual(original['completion']['tick'], 1)
        self.match.submit('Q17', original['report'])

    def test_reopen_during_run(self):
        self.open(a=(('opening', 4),))
        self.act('start', 'start', 1)
        self.site.reopen()
        stopped = self.act('stop', 'stop', 8)
        self.assertEqual((stopped['interval'], stopped['elapsed'], stopped['tick']), ([1, 5], 4, 8))
        self.assertEqual(self.finish()['completion']['exhausted_at'], 5)
