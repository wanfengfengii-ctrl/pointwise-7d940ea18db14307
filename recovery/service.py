from recovery.engine import (RecoveryConflict, RulingPending, apply_gap_ruling,
                             apply_recovery_clock, create_checkpoint, finish_recovery_segment,
                             measured_seconds, switch_clock)
from recovery.receipts import (find_operation, list_all_recovery_receipts, store_operation)
from recovery.state import RecoveryLedger
from seat.installations import InstallConflict, require_current_segment
from seat.progression import advance_segment
from service_support import canonical, identifier


def _load_pack_and_state(db, round_id, segment_id):
    try:
        pack, progress = require_current_segment(db, round_id, segment_id)
    except InstallConflict as error:
        raise RecoveryConflict(str(error)) from error
    if pack.recovery_clock_id is None:
        raise RecoveryConflict('this seat pack is not part of a clock recovery pilot')
    ledger = RecoveryLedger(db)
    state = ledger.load(round_id, segment_id, pack.recovery_clock_id)
    return pack, progress, ledger, state


def _replay_or_run(db, kind, request, operation_id, producer):
    existing = find_operation(db, kind, operation_id)
    if existing is not None:
        original_request, original_receipt = existing
        if canonical(request) != canonical(original_request):
            raise RecoveryConflict('operation ID is already bound to another request')
        return original_receipt
    receipt = producer()
    return store_operation(db, kind, operation_id, request['round_id'],
                           request['segment_id'], request, receipt)


def recovery_clock_action(db, round_id, segment_id, operation_id, clock_id, action, tick_source):
    request = {'round_id': round_id, 'segment_id': segment_id, 'operation_id': operation_id,
               'clock_id': clock_id, 'action': action}

    def produce():
        pack, _, ledger, state = _load_pack_and_state(db, round_id, segment_id)
        state, receipt = apply_recovery_clock(
            pack, segment_id, state, operation_id, action, clock_id, tick_source())
        ledger.save(round_id, segment_id, state)
        return receipt

    return _replay_or_run(db, 'clock', request, operation_id, produce)


def make_checkpoint(db, round_id, segment_id, operation_id, clock_id, tick_source):
    request = {'round_id': round_id, 'segment_id': segment_id, 'operation_id': operation_id,
               'clock_id': clock_id}

    def produce():
        pack, _, ledger, state = _load_pack_and_state(db, round_id, segment_id)
        state, receipt = create_checkpoint(pack, segment_id, state, operation_id, clock_id,
                                           tick_source())
        ledger.save(round_id, segment_id, state)
        return receipt

    return _replay_or_run(db, 'checkpoint', request, operation_id, produce)


def make_switch(db, round_id, segment_id, operation_id, checkpoint_id, new_clock_id,
                gap_min, gap_max, tick_source):
    request = {
        'round_id': round_id, 'segment_id': segment_id, 'operation_id': operation_id,
        'checkpoint_id': checkpoint_id, 'new_clock_id': new_clock_id,
        'gap_min': gap_min, 'gap_max': gap_max,
    }

    def produce():
        pack, _, ledger, state = _load_pack_and_state(db, round_id, segment_id)
        state, receipt = switch_clock(pack, segment_id, state, operation_id, checkpoint_id,
                                      new_clock_id, gap_min, gap_max, tick_source())
        ledger.save(round_id, segment_id, state)
        return receipt

    return _replay_or_run(db, 'switch', request, operation_id, produce)


def apply_ruling(db, round_id, segment_id, operation_id, clock_id, ruling, tick_source, policy):
    request = {'round_id': round_id, 'segment_id': segment_id, 'operation_id': operation_id,
               'clock_id': clock_id, 'ruling': ruling}

    def produce():
        pack, _, ledger, state = _load_pack_and_state(db, round_id, segment_id)
        state, receipt = apply_gap_ruling(pack, segment_id, state, operation_id, clock_id,
                                          ruling, tick_source(), policy)
        ledger.save(round_id, segment_id, state)
        return receipt

    return _replay_or_run(db, 'apply', request, operation_id, produce)


def _source_ids_for_run(state, run, receipts):
    sources = []
    switch = state.switch
    apply_record = state.latest_apply()

    def add(receipt_id):
        if receipt_id and receipt_id not in sources:
            sources.append(receipt_id)

    for receipt in receipts:
        if receipt.get('kind') == 'clock':
            if receipt.get('action') == 'start' and receipt.get('clock_id') == run.clock_id \
                    and receipt.get('tick') == run.start:
                add(receipt['receipt_id'])
            if receipt.get('interval') == [run.start, run.end] \
                    and receipt.get('clock_id') == run.clock_id:
                add(receipt['receipt_id'])
    if switch is not None:
        if run.clock_id == switch.new_clock_id and run.start == switch.tick:
            add(switch.switch_id)
        if switch.old_run is not None and switch.old_run.start == run.start \
                and switch.old_run.end == run.end and run.clock_id == switch.old_clock_id:
            add(switch.switch_id)
    if apply_record is not None and run.clock_id == apply_record.clock_id \
            and apply_record.cutoff_tick == run.end:
        add(_apply_source_id(state, run, receipts))
    # Fallback so a run closed only by natural exhaustion/finish is still locatable.
    if not sources and switch is not None:
        add(switch.switch_id)
    return sources


def _apply_source_id(state, run, receipts):
    for receipt in receipts:
        if receipt.get('kind') == 'apply' and receipt.get('clock_id') == run.clock_id:
            return receipt['apply_id']
    return None


def build_clock_runs(state, receipts):
    runs = []
    for run in state.runs:
        runs.append({
            'clock_id': run.clock_id,
            'interval': [run.start, run.end],
            'source_ids': _source_ids_for_run(state, run, receipts),
        })
    return runs


def build_recovery_completion(pack, segment_id, operation_id, tick, state, receipts):
    elapsed = measured_seconds(state) + state.applied_gap()
    allowance = next(rule.seconds for rule in pack.segments if rule.segment_id == segment_id)
    fully_used = elapsed >= allowance and bool(state.runs)
    completion = {
        'completion_id': identifier('recovery-finish', pack.round_id, pack.edition_id,
                                    pack.seat, segment_id, operation_id),
        'round_id': pack.round_id,
        'edition_id': pack.edition_id,
        'seat': pack.seat,
        'segment_id': segment_id,
        'operation_id': operation_id,
        'tick': tick,
        'elapsed': elapsed,
        'intervals': [[run.start, run.end] for run in state.runs],
        'exhausted_at': state.runs[-1].end if fully_used else None,
    }
    latest_apply = state.latest_apply()
    switch_receipt = next((receipt for receipt in receipts if receipt.get('kind') == 'switch'),
                          None)
    apply_receipt = next((receipt for receipt in receipts if receipt.get('kind') == 'apply'),
                         None)
    completion['recovery'] = {
        'policy': None if latest_apply is None else latest_apply.policy,
        'switch_receipt': switch_receipt,
        'application': apply_receipt,
        'clock_runs': build_clock_runs(state, receipts),
    }
    return completion


def finish_recovery(db, round_id, segment_id, operation_id, tick_source, policy):
    existing = find_operation(db, 'finish', operation_id)
    if existing is not None:
        original_request, original_receipt = existing
        request = {'round_id': round_id, 'segment_id': segment_id, 'operation_id': operation_id}
        if canonical(request) != canonical(original_request):
            raise RecoveryConflict('finish operation ID is already bound to another request')
        return original_receipt

    pack, progress, ledger, state = _load_pack_and_state(db, round_id, segment_id)
    if state.switch is not None and state.latest_apply() is None:
        raise RulingPending('the gap ruling has not been recorded at this site yet')
    tick = tick_source()
    state, tick = finish_recovery_segment(pack, segment_id, state, tick)
    ledger.save(round_id, segment_id, state)
    receipts = list_all_recovery_receipts(db, round_id, segment_id)
    completion = build_recovery_completion(pack, segment_id, operation_id, tick, state, receipts)
    entry = {'completion': completion, 'receipts': receipts}

    advanced = advance_segment(db, pack, progress)
    next_rule = advanced.current_rule(pack)
    report = None
    if next_rule is None:
        from intake.seat_reports import assemble_seat_report, encode_seat_report
        report = encode_seat_report(assemble_seat_report(pack, [entry]))
    result = {
        'completion': completion,
        'next_segment': next_rule.to_json() if next_rule else None,
        'report': report,
    }
    finish_request = {'round_id': round_id, 'segment_id': segment_id,
                      'operation_id': operation_id}
    store_operation(db, 'finish', operation_id, round_id, segment_id, finish_request, result)
    return result
