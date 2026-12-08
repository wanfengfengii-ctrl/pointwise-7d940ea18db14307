import unittest
from copy import deepcopy
from functools import partial

from recovery_fixture import load_scenario, select_clock_reading
from seat.site_http import build_site_handler
from tests.support import Match


def recovery_draft(round_id='R-CLOCK-10', seconds=10, b_seconds=5,
                   recovery_clock_id='original', segment='opening'):
    return {
        'round_id': round_id,
        'recovery_clock_id': recovery_clock_id,
        'seats': {
            'A': [{'segment_id': segment, 'seconds': seconds}],
            'B': [{'segment_id': segment, 'seconds': b_seconds}],
        },
    }


class _RecoveryHarness:
    def __init__(self, match, policy='fixed', draft=None):
        self.match = match
        self.scenario = load_scenario()
        self.round_id = (draft or self.scenario['draft'])['round_id']
        self.segment_id = 'opening'
        self.first = self.scenario['draft']['recovery_clock_id']
        self.spare = self.scenario['switch_args']['new_clock_id']
        match.sites['A'].stop()
        match.sites['A'] = match._endpoint(partial(
            build_site_handler, match.root / 'A.sqlite3', 'A', match.clocks['A'], policy))
        self.site = match.sites['A']
        self.clock = match.clocks['A']
        edition = match.desk.post('/rounds', deepcopy(draft or self.scenario['draft']))
        match.install(edition, 'A')
        match.install(edition, 'B')

    def clock_post(self, operation_id, action, clock_id, expected=200):
        return self.site.post('/clock', {
            'round_id': self.round_id, 'segment_id': self.segment_id,
            'operation_id': operation_id, 'action': action, 'clock_id': clock_id,
        }, expected)

    def reach_switch(self, gap_min=1, gap_max=4, new_clock=None):
        self.clock.set(self.scenario['old_start_tick'])
        self.clock_post('start-old', 'start', self.first)
        self.clock.set(self.scenario['checkpoint_tick'])
        checkpoint = self.site.post('/clock-checkpoint', {
            'round_id': self.round_id, 'segment_id': self.segment_id,
            'operation_id': 'cp', 'clock_id': self.first})
        select_clock_reading(self.match, 'A', self.scenario['switch_tick'])
        switch = self.site.post('/clock-switch', {
            'round_id': self.round_id, 'segment_id': self.segment_id,
            'operation_id': 'sw', 'checkpoint_id': checkpoint['checkpoint_id'],
            'new_clock_id': new_clock or self.spare,
            'gap_min': gap_min, 'gap_max': gap_max})
        return checkpoint, switch

    def rule(self, switch, apply_tick, gap_seconds=None, operation_id='ruling-op',
             expected=200):
        gap_seconds = self.scenario['gap_seconds'] if gap_seconds is None else gap_seconds
        ruling = self.match.desk.post('/gap-rulings', {
            'round_id': self.round_id, 'operation_id': operation_id,
            'switch_receipt': switch, 'gap_seconds': gap_seconds})
        self.clock.set(apply_tick)
        return self.site.post('/apply-gap', {
            'round_id': self.round_id, 'segment_id': self.segment_id,
            'operation_id': 'apply', 'clock_id': self.spare, 'ruling': ruling,
        }, expected)

    def finish(self, operation_id='finish', expected=200):
        return self.site.post('/finish', {
            'round_id': self.round_id, 'segment_id': self.segment_id,
            'operation_id': operation_id}, expected)


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        self.scenario = load_scenario()

    def harness(self, policy='fixed', draft=None):
        match = self.enterContext(Match())
        return match, _RecoveryHarness(match, policy, draft)

    def test_pilot_without_switch_uses_ordinary_finish_path(self):
        match, harness = self.harness()
        harness.clock.set(10)
        harness.clock_post('start', 'start', harness.first)
        harness.clock.set(12)
        harness.clock_post('stop', 'stop', harness.first)
        result = harness.finish()
        completion = result['completion']
        self.assertEqual(completion['elapsed'], 2)
        self.assertEqual([run['interval'] for run in completion['recovery']['clock_runs']],
                         [[10, 12]])
        self.assertIsNone(completion['recovery']['policy'])
        self.assertIsNone(completion['recovery']['switch_receipt'])
        self.assertIsNone(completion['recovery']['application'])
        # The report verifies at the desk even though no switch ever happened.
        acceptance = match.submit(harness.round_id, result['report'])
        self.assertEqual(acceptance['missing_seats'], ['B'])

    def test_pilot_clock_requires_clock_id_and_ordinary_site_rejects_it(self):
        _, harness = self.harness()
        harness.clock.set(10)
        # The pilot seat rejects the legacy four-field clock request.
        harness.site.post('/clock', {
            'round_id': harness.round_id, 'segment_id': harness.segment_id,
            'operation_id': 'legacy', 'action': 'start'}, 422)
        # Seat B keeps the original form and must not carry a clock_id.
        harness.match.clocks['B'].set(0)
        harness.match.sites['B'].post('/clock', {
            'round_id': harness.round_id, 'segment_id': harness.segment_id,
            'operation_id': 'b-start', 'action': 'start', 'clock_id': 'whatever'}, 422)
        b_start = harness.match.clock('B', harness.round_id, harness.segment_id,
                                      'b-start', 'start')
        self.assertTrue(b_start['running'])

    def test_pilot_pack_freezes_first_clock(self):
        match, harness = self.harness()
        edition = match.desk.post('/rounds', deepcopy(self.scenario['draft']))
        self.assertEqual(edition['recovery_clock_id'], harness.first)
        self.assertEqual(edition['packs']['A']['recovery_clock_id'], harness.first)
        self.assertNotIn('recovery_clock_id', edition['packs']['B'])

    def test_pilot_requires_single_segment(self):
        match, _ = self.harness()
        draft = recovery_draft()
        draft['seats']['A'] = [{'segment_id': 'opening', 'seconds': 10},
                               {'segment_id': 'rebuttal', 'seconds': 4}]
        match.desk.post('/rounds', draft, 422)

    def test_switch_landing_cases(self):
        for policy in ('fixed', 'extend'):
            for case in self.scenario['landing_cases']:
                with self.subTest(policy=policy, apply_tick=case['apply_tick']), Match() as match:
                    harness = _RecoveryHarness(match, policy)
                    _, switch = harness.reach_switch()
                    self.assertEqual(switch['cutoff_tick'],
                                     self.scenario['pending_cutoff_tick'])
                    self.assertEqual(harness.finish('pending-finish', 202)['status'], 'pending')
                    application = harness.rule(switch, case['apply_tick'])
                    expected_stop = case[f'{policy}_stop']
                    if application['running']:
                        harness.clock.set(application['cutoff_tick'])
                        harness.clock_post('stop-new', 'stop', harness.spare)
                    result = harness.finish()
                    runs = result['completion']['recovery']['clock_runs']
                    self.assertEqual([run['interval'] for run in runs],
                                     [[10, 13], [2, expected_stop]])
                    self.assertEqual(result['completion']['elapsed'],
                                     3 + (expected_stop - 2) + 1)

    def test_checkpoint_requires_running_unexhausted_clock(self):
        _, harness = self.harness()
        harness.clock.set(11)
        response = harness.site.post('/clock-checkpoint', {
            'round_id': harness.round_id, 'segment_id': harness.segment_id,
            'operation_id': 'cp', 'clock_id': harness.first}, 409)
        self.assertIn('running', response['error'])
        harness.clock_post('start', 'start', harness.first)
        harness.clock.set(13)
        harness.site.post('/clock-checkpoint', {
            'round_id': harness.round_id, 'segment_id': harness.segment_id,
            'operation_id': 'cp2', 'clock_id': harness.spare}, 409)

    def test_checkpoint_qualification_is_lost_by_later_checkpoint(self):
        _, harness = self.harness()
        harness.clock.set(10)
        harness.clock_post('start', 'start', harness.first)
        harness.clock.set(12)
        first = harness.site.post('/clock-checkpoint', {
            'round_id': harness.round_id, 'segment_id': harness.segment_id,
            'operation_id': 'cp1', 'clock_id': harness.first})
        harness.clock.set(13)
        harness.site.post('/clock-checkpoint', {
            'round_id': harness.round_id, 'segment_id': harness.segment_id,
            'operation_id': 'cp2', 'clock_id': harness.first})
        select_clock_reading(harness.match, 'A', 2)
        response = harness.site.post('/clock-switch', {
            'round_id': harness.round_id, 'segment_id': harness.segment_id,
            'operation_id': 'sw-stale', 'checkpoint_id': first['checkpoint_id'],
            'new_clock_id': harness.spare, 'gap_min': 1, 'gap_max': 4}, 409)
        self.assertIn('eligibility', response['error'])

    def test_checkpoint_qualification_is_lost_by_later_clock_action(self):
        _, harness = self.harness()
        harness.clock.set(10)
        harness.clock_post('start', 'start', harness.first)
        harness.clock.set(12)
        checkpoint = harness.site.post('/clock-checkpoint', {
            'round_id': harness.round_id, 'segment_id': harness.segment_id,
            'operation_id': 'cp', 'clock_id': harness.first})
        harness.clock_post('later-stop', 'stop', harness.first)
        harness.clock.set(13)
        harness.clock_post('later-start', 'start', harness.first)
        select_clock_reading(harness.match, 'A', 2)
        response = harness.site.post('/clock-switch', {
            'round_id': harness.round_id, 'segment_id': harness.segment_id,
            'operation_id': 'sw-stale', 'checkpoint_id': checkpoint['checkpoint_id'],
            'new_clock_id': harness.spare, 'gap_min': 1, 'gap_max': 4}, 409)
        self.assertIn('eligibility', response['error'])
        # A fresh checkpoint followed immediately by the switch is still accepted.
        harness.clock.set(14)
        fresh = harness.site.post('/clock-checkpoint', {
            'round_id': harness.round_id, 'segment_id': harness.segment_id,
            'operation_id': 'cp-fresh', 'clock_id': harness.first})
        select_clock_reading(harness.match, 'A', 3)
        switch = harness.site.post('/clock-switch', {
            'round_id': harness.round_id, 'segment_id': harness.segment_id,
            'operation_id': 'sw-fresh', 'checkpoint_id': fresh['checkpoint_id'],
            'new_clock_id': harness.spare, 'gap_min': 1, 'gap_max': 4})
        self.assertTrue(switch['running'])

    def test_old_clock_cannot_originate_after_switch(self):
        _, harness = self.harness()
        harness.reach_switch()
        # A valid later reading still cannot originate an operation on the retired clock.
        harness.clock.set(14)
        rejected = harness.clock_post('old-start', 'start', harness.first, 409)
        self.assertIn('no longer originate', rejected['error'])

    def test_backwards_reading_rejected_within_generation(self):
        _, harness = self.harness()
        harness.reach_switch()  # spare generation begins at tick 2
        select_clock_reading(harness.match, 'A', 1)
        rejected = harness.clock_post('rolled-back-stop', 'stop', harness.spare, 409)
        self.assertIn('nondecreasing', rejected['error'])

    def test_switch_bounds_validation(self):
        _, harness = self.harness()
        harness.clock.set(10)
        harness.clock_post('start', 'start', harness.first)
        harness.clock.set(13)
        checkpoint = harness.site.post('/clock-checkpoint', {
            'round_id': harness.round_id, 'segment_id': harness.segment_id,
            'operation_id': 'cp', 'clock_id': harness.first})
        select_clock_reading(harness.match, 'A', 2)
        base = {'round_id': harness.round_id, 'segment_id': harness.segment_id,
                'operation_id': 'bad', 'checkpoint_id': checkpoint['checkpoint_id'],
                'new_clock_id': harness.spare}
        harness.site.post('/clock-switch', {**base, 'gap_min': 5, 'gap_max': 4}, 409)
        harness.site.post('/clock-switch', {**base, 'gap_min': 0, 'gap_max': 11}, 409)
        harness.site.post('/clock-switch', {**base, 'gap_min': 1, 'gap_max': 4,
                                            'new_clock_id': harness.first}, 409)

    def test_zero_balance_switch_stops_new_clock(self):
        draft = recovery_draft(seconds=7)
        _, harness = self.harness(draft=draft)
        harness.clock.set(10)
        harness.clock_post('start', 'start', harness.first)
        harness.clock.set(13)  # measured 3, allowance 7 -> four seconds remain
        checkpoint = harness.site.post('/clock-checkpoint', {
            'round_id': harness.round_id, 'segment_id': harness.segment_id,
            'operation_id': 'cp', 'clock_id': harness.first})
        select_clock_reading(harness.match, 'A', 2)
        switch = harness.site.post('/clock-switch', {
            'round_id': harness.round_id, 'segment_id': harness.segment_id,
            'operation_id': 'sw', 'checkpoint_id': checkpoint['checkpoint_id'],
            'new_clock_id': harness.spare, 'gap_min': 4, 'gap_max': 4})
        self.assertEqual((switch['cutoff_tick'], switch['running']), (2, False))
        harness.clock_post('eager-start', 'start', harness.spare, 409)

    def test_replay_returns_originals_after_losing_reply_and_reopen(self):
        _, harness = self.harness()
        _, switch = harness.reach_switch()
        switch_request = {
            'round_id': harness.round_id, 'segment_id': harness.segment_id,
            'operation_id': 'sw', 'checkpoint_id': switch['checkpoint_id'],
            'new_clock_id': harness.spare, 'gap_min': 1, 'gap_max': 4}
        self.assertEqual(harness.site.post('/clock-switch', switch_request), switch)
        ruling = harness.match.desk.post('/gap-rulings', {
            'round_id': harness.round_id, 'operation_id': 'ruling-op',
            'switch_receipt': switch, 'gap_seconds': 1})
        apply_request = {'round_id': harness.round_id, 'segment_id': harness.segment_id,
                         'operation_id': 'apply', 'clock_id': harness.spare, 'ruling': ruling}
        harness.clock.set(3)
        held = harness.site.post_losing_reply('/apply-gap', apply_request)
        harness.site.reopen()
        harness.clock.set(4)
        self.assertEqual(harness.site.post('/apply-gap', apply_request), held)

    def test_changed_parameters_conflict(self):
        _, harness = self.harness()
        _, switch = harness.reach_switch()
        ruling = harness.match.desk.post('/gap-rulings', {
            'round_id': harness.round_id, 'operation_id': 'ruling-op',
            'switch_receipt': switch, 'gap_seconds': 1})
        harness.clock.set(3)
        request = {'round_id': harness.round_id, 'segment_id': harness.segment_id,
                   'operation_id': 'apply', 'clock_id': harness.spare, 'ruling': ruling}
        original = harness.site.post('/apply-gap', request)
        changed = deepcopy(request)
        changed['clock_id'] = harness.first
        harness.site.post('/apply-gap', changed, 409)
        self.assertEqual(harness.site.post('/apply-gap', request), original)

    def test_ruling_outside_bounds_rejected(self):
        _, harness = self.harness()
        _, switch = harness.reach_switch()
        for bad in (0, 5):
            harness.match.desk.post('/gap-rulings', {
                'round_id': harness.round_id, 'operation_id': f'bad-{bad}',
                'switch_receipt': switch, 'gap_seconds': bad}, 409)

    def test_only_one_ruling_per_switch(self):
        _, harness = self.harness()
        _, switch = harness.reach_switch()
        first = harness.match.desk.post('/gap-rulings', {
            'round_id': harness.round_id, 'operation_id': 'r1',
            'switch_receipt': switch, 'gap_seconds': 1})
        harness.match.desk.post('/gap-rulings', {
            'round_id': harness.round_id, 'operation_id': 'r2',
            'switch_receipt': switch, 'gap_seconds': 2}, 409)
        replay = harness.match.desk.post('/gap-rulings', {
            'round_id': harness.round_id, 'operation_id': 'r1',
            'switch_receipt': switch, 'gap_seconds': 1})
        self.assertEqual(replay, first)

    def test_manual_stop_then_start_while_ruling_pending(self):
        _, harness = self.harness()
        _, switch = harness.reach_switch()
        harness.clock.set(4)
        self.assertFalse(harness.clock_post('manual-stop', 'stop', harness.spare)['running'])
        self.assertTrue(harness.clock_post('manual-start', 'start', harness.spare)['running'])
        self.assertEqual(harness.finish('pending', 202)['status'], 'pending')

    def test_stopped_after_deadline_does_not_restart_automatically(self):
        _, harness = self.harness()
        _, switch = harness.reach_switch()
        harness.clock.set(6)
        touched = harness.clock_post('late-stop', 'stop', harness.spare)
        self.assertFalse(touched['running'])
        self.assertEqual(touched['interval'], [2, 5])
        harness.clock_post('eager-start', 'start', harness.spare, 409)
        application = harness.rule(switch, 6)
        self.assertFalse(application['running'])
        self.assertIsNone(application['cutoff_tick'])
        harness.clock.set(7)
        restarted = harness.clock_post('released-start', 'start', harness.spare)
        self.assertTrue(restarted['running'])
        # Released seconds must stop at a recomputed cutoff, never produce a reversed interval.
        harness.clock.set(20)
        late = harness.clock_post('very-late-stop', 'stop', harness.spare)
        self.assertEqual(late['interval'][0], 7)
        self.assertGreaterEqual(late['interval'][1], 7)
        self.assertFalse(late['running'])
        result = harness.finish()
        self.assertLessEqual(result['completion']['elapsed'], 10)

    def test_restart_after_manual_stop_and_ruling_keeps_budget(self):
        _, harness = self.harness()
        _, switch = harness.reach_switch()
        # Manually stop at tick 4 while the ruling is still pending.
        harness.clock.set(4)
        harness.clock_post('manual-stop', 'stop', harness.spare)
        application = harness.rule(switch, 4)
        self.assertFalse(application['running'])
        harness.clock.set(7)
        harness.clock_post('restart', 'start', harness.spare)
        harness.clock.set(20)
        harness.clock_post('final-stop', 'stop', harness.spare)
        result = harness.finish()
        # old clock 3 + spare (4-2) + restart 4 + ruled gap 1 = the full 10-second allowance.
        self.assertEqual(result['completion']['elapsed'], 10)
        self.assertEqual([run['interval'] for run in result['completion']['recovery']['clock_runs']],
                         [[10, 13], [2, 4], [7, 11]])

    def test_extend_policy_keeps_fixed_cutoff_when_already_due(self):
        _, harness = self.harness(policy='extend')
        _, switch = harness.reach_switch()
        application = harness.rule(switch, 5)
        self.assertFalse(application['running'])
        self.assertIsNone(application['cutoff_tick'])

    def test_extend_policy_uses_full_allowance_and_blocks_over_budget_start(self):
        _, harness = self.harness(policy='extend')
        _, switch = harness.reach_switch()
        application = harness.rule(switch, 3)
        self.assertEqual(application['cutoff_tick'], 8)
        harness.clock.set(8)
        stopped = harness.clock_post('at-cutoff', 'stop', harness.spare)
        self.assertEqual((stopped['exhausted_at'], stopped['elapsed']), (8, 9))
        harness.clock.set(9)
        harness.clock_post('over-budget', 'start', harness.spare, 409)
        result = harness.finish()
        self.assertEqual(result['completion']['elapsed'], 10)
        self.assertEqual(result['completion']['exhausted_at'], 8)

    def test_recovery_report_and_sealed_volume(self):
        match, harness = self.harness()
        _, switch = harness.reach_switch()
        application = harness.rule(switch, 3)
        harness.clock.set(application['cutoff_tick'])
        harness.clock_post('stop', 'stop', harness.spare)
        report = harness.finish()['report']
        acceptance = match.submit(harness.round_id, report)
        self.assertEqual(acceptance['missing_seats'], ['B'])
        b_report = match.finish('B', harness.round_id, harness.segment_id, 'b-finish')['report']
        match.submit(harness.round_id, b_report)
        volume = match.seal(harness.round_id)
        self.assertEqual(volume['status'], 'sealed')
        source = volume['sources']['A'][harness.segment_id]
        recovery = source['recovery']
        self.assertEqual(recovery['policy'], 'fixed')
        self.assertEqual(recovery['switch_receipt'], switch)
        self.assertEqual(recovery['application'], application)
        self.assertEqual([run['interval'] for run in recovery['clock_runs']],
                         [[10, 13], [2, 5]])
        for run in recovery['clock_runs']:
            self.assertTrue(run['source_ids'])
        self.assertEqual(match.desk.get('/volumes/' + volume['volume_id']), volume)

    def test_tampered_report_is_rejected(self):
        match, harness = self.harness()
        _, switch = harness.reach_switch()
        application = harness.rule(switch, 3)
        harness.clock.set(application['cutoff_tick'])
        harness.clock_post('stop', 'stop', harness.spare)
        report = harness.finish()['report']
        tampered = deepcopy(report)
        tampered['segments'][0]['completion']['elapsed'] += 1
        match.submit(harness.round_id, tampered, 409)
        unknown = deepcopy(report)
        entry = unknown['segments'][0]
        apply_receipt = next(item for item in entry['receipts'] if item['kind'] == 'apply')
        apply_receipt['ruling']['ruling_id'] = 'ruling-unknown'
        entry['completion']['recovery']['application']['ruling']['ruling_id'] = 'ruling-unknown'
        match.submit(harness.round_id, unknown, 409)
        # The untouched report still verifies and is accepted.
        self.assertEqual(match.submit(harness.round_id, report)['missing_seats'], ['B'])


if __name__ == '__main__':
    unittest.main()
