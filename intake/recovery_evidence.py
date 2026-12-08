from recovery.engine import (apply_gap_ruling, apply_recovery_clock, create_checkpoint,
                             measured_seconds, switch_clock)
from recovery.service import build_clock_runs, build_recovery_completion
from service_support import canonical


class RecoveryEvidenceMismatch(ValueError):
    pass


def _require(condition, message):
    if not condition:
        raise RecoveryEvidenceMismatch(message)


def verify_recovery_segment(pack, rule, entry, ruling_provider):
    _require(isinstance(entry, dict) and set(entry) == {'completion', 'receipts'},
             'a recovery segment needs completion and receipt evidence')
    receipts = entry['receipts']
    _require(isinstance(receipts, list), 'recovery receipts must be ordered in a list')
    state = None
    sequence = 1
    applied_ruling = None
    switch_receipt = None

    for original in receipts:
        _require(isinstance(original, dict), 'malformed recovery receipt')
        _require(original.get('round_id') == pack.round_id
                 and original.get('edition_id') == pack.edition_id
                 and original.get('seat') == pack.seat
                 and original.get('segment_id') == rule.segment_id,
                 'recovery receipt does not belong to the published round, edition or seat')
        _require(original.get('sequence') == sequence, 'recovery receipt sequence is out of order')
        operation_id = original.get('operation_id')
        _require(isinstance(operation_id, str) and operation_id,
                 'recovery receipt is missing its operation identity')
        kind = original.get('kind')

        if state is None:
            from recovery.state import RecoveryState
            state = RecoveryState(recovery_clock_id=pack.recovery_clock_id)

        if kind == 'clock':
            expected_state, expected = apply_recovery_clock(
                pack, rule.segment_id, state, operation_id, original['action'],
                original['clock_id'], original['tick'])
        elif kind == 'checkpoint':
            expected_state, expected = create_checkpoint(
                pack, rule.segment_id, state, operation_id, original['clock_id'], original['tick'])
        elif kind == 'switch':
            expected_state, expected = switch_clock(
                pack, rule.segment_id, state, operation_id, original['checkpoint_id'],
                original['new_clock_id'], original['gap_min'], original['gap_max'], original['tick'])
            switch_receipt = expected
        elif kind == 'apply':
            ruling = original['ruling']
            stored = ruling_provider(ruling['ruling_id'])
            _require(stored is not None, 'the referenced gap ruling original is not on the desk')
            _require(canonical(stored) == canonical(ruling),
                     'gap ruling evidence does not match the desk original')
            expected_state, expected = apply_gap_ruling(
                pack, rule.segment_id, state, operation_id, original['clock_id'], ruling,
                original['tick'], original['policy'])
            applied_ruling = ruling
        else:
            raise RecoveryEvidenceMismatch('unknown recovery receipt kind')

        _require(canonical(expected) == canonical(original),
                 f'recovery receipt origin or measured state does not match: {kind}')
        state = expected_state
        sequence += 1

    if state is None:
        from recovery.state import RecoveryState
        state = RecoveryState(recovery_clock_id=pack.recovery_clock_id)

    _require(state.active_start is None, 'recovery segment cannot finish while a run is open')
    if state.switch is not None:
        _require(state.latest_apply() is not None,
                 'a switched recovery segment needs the applied gap ruling before finishing')

    completion = entry['completion']
    finish_tick = completion.get('tick')
    _require(type(finish_tick) is int and finish_tick >= 0, 'invalid recovery finish tick')
    if state.runs:
        last_clock = state.runs[-1].clock_id
        last_tick = state.tick_of(last_clock)
        _require(finish_tick >= last_tick, 'invalid operation tick sequence at recovery finish')

    expected_completion = build_recovery_completion(
        pack, rule.segment_id, completion.get('operation_id'), finish_tick, state, receipts)
    _require(canonical(expected_completion) == canonical(completion),
             'recovery completion origin, intervals or reported seconds do not match')
    _require(completion['elapsed'] <= rule.seconds,
             'recovery elapsed time exceeds the segment allowance')

    recovery = completion['recovery']
    _require(recovery['clock_runs'] == build_clock_runs(state, receipts),
             'recovery clock_runs or their sources do not match the receipts')
    for clock_run in recovery['clock_runs']:
        _require(clock_run['source_ids'], 'every recovery clock run must be traceable to a receipt')
    if switch_receipt is not None:
        _require(canonical(recovery['switch_receipt']) == canonical(switch_receipt),
                 'recovery switch receipt does not match the recorded switch')
        _require(recovery['policy'] == state.latest_apply().policy,
                 'recovery policy does not match the applied ruling')
        _require(canonical(recovery['application'])
                 == canonical(next(item for item in receipts if item.get('kind') == 'apply')),
                 'recovery application receipt does not match the recorded application')
    else:
        _require(recovery['policy'] is None and recovery['switch_receipt'] is None
                 and recovery['application'] is None,
                 'a recovery object without a switch must not carry switch evidence')

    measured = measured_seconds(state) + state.applied_gap()
    _require(measured == completion['elapsed'],
             'recovery total must be the two clocks plus the ruled gap seconds')
    return {
        'segment_id': rule.segment_id,
        'seconds': completion['elapsed'],
        'completion': completion,
        'receipts': tuple(receipts),
    }
