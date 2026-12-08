import unittest

from tests.support import Match, make_draft


class EditionTest(unittest.TestCase):
    def setUp(self):
        self.match = self.enterContext(Match())

    def test_frozen_pack(self):
        draft = make_draft()
        edition = self.match.desk.post('/rounds', draft)
        self.assertEqual(edition['seat_order'], ['A', 'B'])
        self.assertEqual(edition['round_id'], 'Q17')
        self.assertTrue(edition['edition_id'])
        for seat, first, second in (('A', 7, 4), ('B', 5, 6)):
            with self.subTest(seat=seat):
                pack = edition['packs'][seat]
                self.assertEqual(pack['seat'], seat)
                self.assertEqual(pack['edition_id'], edition['edition_id'])
                self.assertEqual(pack['segments'], [
                    {'segment_id': 'opening', 'seconds': first},
                    {'segment_id': 'rebuttal', 'seconds': second},
                ])
                installed = self.match.install(edition, seat)
                self.assertEqual(installed['edition_id'], edition['edition_id'])
                self.assertEqual(installed['current_segment'], {'segment_id': 'opening', 'seconds': first})

    def test_draft_isolation(self):
        original = self.match.desk.post('/rounds', make_draft())
        edited = make_draft(a=(('opening', 9), ('rebuttal', 4)))
        self.assertEqual(self.match.desk.post('/rounds', edited), original)
        self.match.desk.reopen()
        replayed = self.match.desk.post('/rounds', edited)
        self.assertEqual(replayed, original)
        self.assertEqual(self.match.install(replayed, 'A')['current_segment']['seconds'], 7)
        self.assertEqual(self.match.install(replayed, 'B')['current_segment']['seconds'], 5)

    def test_invalid_segments(self):
        invalid_lists = [
            [],
            [{'seconds': 3}],
            [{'segment_id': 'opening'}],
            [{'segment_id': '', 'seconds': 2}],
            [{'segment_id': 'opening', 'seconds': 3}, {'segment_id': 'opening', 'seconds': 4}],
        ]
        invalid_lists.extend([{'segment_id': 'opening', 'seconds': value}]
                             for value in (None, True, False, 0, -1, 1.5, '3'))
        for segments in invalid_lists:
            with self.subTest(segments=segments):
                draft = make_draft()
                draft['seats']['A'] = segments
                self.match.desk.post('/rounds', draft, 422)
        original = self.match.desk.post('/rounds', make_draft())
        draft = make_draft()
        draft['seats']['A'][0]['seconds'] = False
        self.match.desk.post('/rounds', draft, 422)
        self.assertEqual(self.match.desk.post('/rounds', make_draft()), original)
        self.assertEqual(original['packs']['A']['segments'][0]['seconds'], 7)

    def test_wrong_seat(self):
        edition = self.match.desk.post('/rounds', make_draft())
        rejected = self.match.sites['B'].post('/install', {'seat': 'B', 'pack': edition['packs']['A']}, 409)
        self.assertIn('different seat', rejected['error'])
        self.match.sites['B'].reopen()
        absent = self.match.clock('B', 'Q17', 'opening', 'start-b', 'start', 409)
        self.assertIn('not installed', absent['error'])
        installed = self.match.install(edition, 'B')
        self.assertEqual(installed['current_segment'], {'segment_id': 'opening', 'seconds': 5})
        self.assertTrue(self.match.clock('B', 'Q17', 'opening', 'start-b', 'start')['running'])

    def test_other_edition(self):
        original = self.match.open_round(make_draft())
        other = self.match.second_desk().post('/rounds', make_draft(a=(('opening', 9),)))
        self.assertNotEqual(other['edition_id'], original['edition_id'])
        self.match.finish('A', 'Q17', 'opening', 'finish-opening')
        self.match.sites['A'].post('/install', {'seat': 'A', 'pack': other['packs']['A']}, 409)
        self.match.sites['A'].reopen()
        restored = self.match.install(original, 'A')
        self.assertEqual(restored['edition_id'], original['edition_id'])
        self.assertEqual(restored['current_segment'], {'segment_id': 'rebuttal', 'seconds': 4})
