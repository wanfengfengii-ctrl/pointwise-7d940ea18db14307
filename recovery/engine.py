from dataclasses import replace

from recovery.state import ApplyRecord, CheckpointRecord, ClockRun, RecoveryState, SwitchRecord
from recovery.receipts import recovery_receipt_id


class RecoveryConflict(ValueError):
    pass


class RulingPending(LookupError):
    pass


def measured_seconds(state):
    return sum(run.end - run.start for run in state.runs)


def total_accounted(state):
    """Measured clock seconds plus the gap seconds currently budgeted."""
    return measured_seconds(state) + state.reservation_seconds


def available_measured(state, allowance):
    return allowance - total_accounted(state)


def read_clock_tick(state, clock_id, tick):
    if type(tick) is not int or tick < 0:
        raise RecoveryConflict('site clock must provide nonnegative integer ticks')
    last = state.tick_of(clock_id)
    if last is not None and tick < last:
        raise RecoveryConflict('site clock must provide nondecreasing ticks within a clock generation')
    return tick


def current_cutoff(state):
    """The cutoff governing the active run on the current clock."""
    if state.active_start is not None:
        return state.cutoff_tick
    if state.switch is None:
        return None
    latest = state.latest_apply()
    if latest is not None and latest.cutoff_tick is not None:
        return latest.cutoff_tick
    return state.switch.cutoff_tick


def _settle_active(state, tick):
    """Settle the active run when it has reached its cutoff; otherwise leave it open."""
    if state.active_start is None:
        return state, None, False
    cutoff = current_cutoff(state)
    if cutoff is None or tick < cutoff:
        return state, None, False
    run = ClockRun(state.active_clock_id, state.active_start, cutoff)
    runs = (*state.runs, run)
    state = replace(
        state,
        runs=runs,
        measured_seconds=measured_seconds(state) + (cutoff - state.active_start),
        active_clock_id=None,
        active_start=None,
        cutoff_tick=None,
    )
    return state, run, True


def _clock_receipt(pack, segment_id, operation_id, sequence, action, clock_id, tick, state,
                   interval, exhausted_at):
    return {
        'receipt_id': recovery_receipt_id(pack, segment_id, 'clock', operation_id),
        'round_id': pack.round_id,
        'edition_id': pack.edition_id,
        'seat': pack.seat,
        'segment_id': segment_id,
        'operation_id': operation_id,
        'sequence': sequence,
        'kind': 'clock',
        'action': action,
        'clock_id': clock_id,
        'tick': tick,
        'elapsed': measured_seconds(state),
        'running': state.active_start is not None,
        'interval': None if interval is None else [interval.start, interval.end],
        'exhausted_at': exhausted_at,
    }


def _allowance(pack, segment_id):
    for rule in pack.segments:
        if rule.segment_id == segment_id:
            return rule.seconds
    raise RecoveryConflict('segment is absent from the installed seat pack')


def apply_recovery_clock(pack, segment_id, state, operation_id, action, clock_id, tick):
    allowance = _allowance(pack, segment_id)
    tick = read_clock_tick(state, clock_id, tick)
    if state.switch is None:
        if clock_id != state.recovery_clock_id:
            raise RecoveryConflict('only the published first clock may act before a switch')
    elif clock_id != state.switch.new_clock_id:
        raise RecoveryConflict('the original clock can no longer originate operations after a switch')

    state, settled_run, naturally = _settle_active(state, tick)
    sequence = state.next_sequence
    interval = settled_run
    exhausted_at = settled_run.end if naturally else None

    if action == 'start':
        if state.active_start is not None:
            raise RecoveryConflict('segment is already running')
        if state.switch is not None and state.latest_apply() is None \
                and state.switch.running is False:
            raise RecoveryConflict('the switched-in clock has no usable seconds before the ruling')
        remaining = available_measured(state, allowance)
        if remaining <= 0:
            raise RecoveryConflict('the segment allowance is exhausted')
        if state.switch is None:
            # No fixed cutoff before the switch; the segment budget bounds the run.
            cutoff_tick = None
        else:
            cutoff_tick = tick + remaining
        state = replace(state, current_clock_id=clock_id, active_clock_id=clock_id,
                        active_start=tick, cutoff_tick=cutoff_tick)
    elif action == 'stop':
        if state.active_start is None:
            if settled_run is not None:
                # Natural exhaustion already stopped the clock at the cutoff tick.
                pass
            else:
                raise RecoveryConflict('segment has no open run to stop')
        else:
            cutoff = current_cutoff(state)
            if cutoff is None:
                # Before the switch the original clock is bounded by the segment budget.
                budget_end = state.active_start + available_measured(state, allowance)
                end = min(tick, budget_end)
            else:
                end = min(tick, cutoff)
            run = ClockRun(clock_id, state.active_start, end)
            state = replace(
                state,
                runs=(*state.runs, run),
                measured_seconds=measured_seconds(state) + (end - state.active_start),
                active_clock_id=None,
                active_start=None,
                cutoff_tick=None,
            )
            interval = run
            if cutoff is not None and end == cutoff:
                exhausted_at = end
            elif cutoff is None and end < tick:
                exhausted_at = end
            else:
                exhausted_at = None
    else:
        raise RecoveryConflict('unknown clock action')

    state = replace(state, next_sequence=sequence + 1).with_tick(clock_id, tick)
    receipt = _clock_receipt(pack, segment_id, operation_id, sequence, action, clock_id, tick,
                             state, interval, exhausted_at)
    return state, receipt


def create_checkpoint(pack, segment_id, state, operation_id, clock_id, tick):
    allowance = _allowance(pack, segment_id)
    tick = read_clock_tick(state, clock_id, tick)
    if state.switch is not None:
        raise RecoveryConflict('checkpoints are only accepted before the clock switch')
    if clock_id != state.recovery_clock_id:
        raise RecoveryConflict('checkpoint clock must be the published first clock')
    state, _, _ = _settle_active(state, tick)
    if state.active_start is None:
        raise RecoveryConflict('a checkpoint requires the segment to still be running')
    if available_measured(state, allowance) <= 0:
        raise RecoveryConflict('a checkpoint cannot be taken once the allowance is exhausted')
    sequence = state.next_sequence
    record = CheckpointRecord(
        recovery_receipt_id(pack, segment_id, 'checkpoint', operation_id), clock_id, tick,
        measured_seconds(state), sequence,
    )
    state = replace(state, checkpoints=(*state.checkpoints, record),
                    next_sequence=sequence + 1).with_tick(clock_id, tick)
    receipt = {
        'checkpoint_id': record.checkpoint_id,
        'round_id': pack.round_id,
        'edition_id': pack.edition_id,
        'seat': pack.seat,
        'segment_id': segment_id,
        'operation_id': operation_id,
        'sequence': sequence,
        'kind': 'checkpoint',
        'clock_id': clock_id,
        'tick': tick,
        'elapsed': record.elapsed,
    }
    return state, receipt


def switch_clock(pack, segment_id, state, operation_id, checkpoint_id, new_clock_id,
                 gap_min, gap_max, tick):
    allowance = _allowance(pack, segment_id)
    if state.switch is not None:
        raise RecoveryConflict('this segment already switched clocks')
    checkpoint = next((item for item in state.checkpoints
                       if item.checkpoint_id == checkpoint_id), None)
    if checkpoint is None:
        raise RecoveryConflict('the checkpoint original is unknown to this site')
    if state.last_checkpoint() is not checkpoint:
        raise RecoveryConflict('the checkpoint lost its switch eligibility after a later checkpoint')
    # Any accepted clock action or checkpoint recorded after this checkpoint disqualifies it.
    if state.next_sequence != checkpoint.sequence + 1:
        raise RecoveryConflict('the checkpoint lost its switch eligibility after a later operation')
    if type(gap_min) is not int or type(gap_max) is not int or gap_min < 0:
        raise RecoveryConflict('gap bounds must be nonnegative integers')
    if gap_min > gap_max:
        raise RecoveryConflict('gap_min must not exceed gap_max')
    remaining_at_checkpoint = allowance - checkpoint.elapsed
    if gap_max > remaining_at_checkpoint:
        raise RecoveryConflict('gap_max must not exceed the segment allowance left at the checkpoint')
    if not isinstance(new_clock_id, str) or not new_clock_id.strip():
        raise RecoveryConflict('new_clock_id must be a nonempty string')
    if new_clock_id == state.recovery_clock_id:
        raise RecoveryConflict('the replacement clock must use a different clock id')

    tick = read_clock_tick(state, new_clock_id, tick)
    # The continuous speech on the original clock ended at the checkpoint tick; settle any
    # still-open run there before the new clock generation takes over.
    old_run = None
    if state.active_start is not None:
        if state.active_clock_id != state.recovery_clock_id:
            raise RecoveryConflict('the open run does not belong to the original clock')
        end = checkpoint.tick
        run = ClockRun(state.recovery_clock_id, state.active_start, end)
        state = replace(
            state,
            runs=(*state.runs, run),
            measured_seconds=measured_seconds(state) + (end - state.active_start),
            active_clock_id=None,
            active_start=None,
            cutoff_tick=None,
        )
        old_run = run

    sequence = state.next_sequence
    reservation = gap_max
    remaining = allowance - measured_seconds(state) - reservation
    if remaining < 0:
        raise RecoveryConflict('gap bounds exceed the remaining segment allowance')
    if remaining == 0:
        cutoff_tick = tick
        running = False
        new_state = state
    else:
        cutoff_tick = tick + remaining
        running = True
        new_state = replace(state, active_clock_id=new_clock_id, active_start=tick,
                            cutoff_tick=cutoff_tick)

    checkpoint_receipt = {
        'checkpoint_id': checkpoint.checkpoint_id,
        'clock_id': checkpoint.clock_id,
        'tick': checkpoint.tick,
        'elapsed': checkpoint.elapsed,
    }
    record = SwitchRecord(
        recovery_receipt_id(pack, segment_id, 'switch', operation_id),
        checkpoint.checkpoint_id, checkpoint_receipt, state.recovery_clock_id, new_clock_id,
        tick, gap_min, gap_max, cutoff_tick, running, sequence, reservation, old_run,
    )
    state = replace(new_state, current_clock_id=new_clock_id, switch=record,
                    reservation_seconds=reservation,
                    next_sequence=sequence + 1).with_tick(new_clock_id, tick)
    receipt = {
        'switch_id': record.switch_id,
        'round_id': pack.round_id,
        'edition_id': pack.edition_id,
        'seat': pack.seat,
        'segment_id': segment_id,
        'operation_id': operation_id,
        'sequence': sequence,
        'kind': 'switch',
        'checkpoint': checkpoint_receipt,
        'checkpoint_id': checkpoint.checkpoint_id,
        'new_clock_id': new_clock_id,
        'old_clock_id': state.recovery_clock_id,
        'tick': tick,
        'gap_min': gap_min,
        'gap_max': gap_max,
        'cutoff_tick': cutoff_tick,
        'running': running,
    }
    return state, receipt


def apply_gap_ruling(pack, segment_id, state, operation_id, clock_id, ruling, tick, policy):
    if state.switch is None:
        raise RecoveryConflict('no clock switch is waiting for a ruling')
    if state.latest_apply() is not None:
        raise RecoveryConflict('a gap ruling has already been applied to this switch')
    switch = state.switch
    if clock_id != switch.new_clock_id:
        raise RecoveryConflict('the ruling must land on the current clock')
    ruling_id = ruling.get('ruling_id')
    gap_seconds = ruling.get('gap_seconds')
    if type(gap_seconds) is not int or gap_seconds < switch.gap_min or gap_seconds > switch.gap_max:
        raise RecoveryConflict('the ruling seconds fall outside the switch gap bounds')
    tick = read_clock_tick(state, clock_id, tick)
    state, settled_run, _ = _settle_active(state, tick)

    new_cutoff = switch.cutoff_tick
    running = state.active_start is not None
    if running and policy == 'extend' and tick < switch.cutoff_tick:
        new_cutoff = switch.cutoff_tick + (switch.gap_max - gap_seconds)
    if not running:
        new_cutoff = None

    reservation = gap_seconds
    state = replace(state, reservation_seconds=reservation, cutoff_tick=new_cutoff)
    allowance = _allowance(pack, segment_id)
    if running and available_measured(state, allowance) <= 0:
        # Extension kept zero usable seconds: stop at the current cutoff.
        end = current_cutoff(state)
        run = ClockRun(clock_id, state.active_start, end)
        state = replace(
            state,
            runs=(*state.runs, run),
            measured_seconds=measured_seconds(state) + (end - state.active_start),
            active_clock_id=None,
            active_start=None,
            cutoff_tick=None,
        )
        running = False
        new_cutoff = None
        settled_run = run

    sequence = state.next_sequence
    record = ApplyRecord(ruling_id, operation_id, clock_id, tick, running, new_cutoff,
                         gap_seconds, policy, sequence)
    state = replace(state, applies=(*state.applies, record),
                    next_sequence=sequence + 1).with_tick(clock_id, tick)
    receipt = {
        'apply_id': recovery_receipt_id(pack, segment_id, 'apply', operation_id),
        'round_id': pack.round_id,
        'edition_id': pack.edition_id,
        'seat': pack.seat,
        'segment_id': segment_id,
        'operation_id': operation_id,
        'sequence': sequence,
        'kind': 'apply',
        'ruling_id': ruling_id,
        'ruling': ruling,
        'clock_id': clock_id,
        'tick': tick,
        'running': running,
        'cutoff_tick': new_cutoff,
        'gap_seconds': gap_seconds,
        'policy': policy,
    }
    return state, receipt


def finish_recovery_segment(pack, segment_id, state, tick):
    if state.switch is not None and state.latest_apply() is None:
        raise RulingPending('the gap ruling has not been recorded at this site yet')
    clock_id = state.current_clock_id or state.recovery_clock_id
    tick = read_clock_tick(state, clock_id, tick)
    state, _, _ = _settle_active(state, tick)
    if state.active_start is not None:
        raise RecoveryConflict('current segment is still running')
    return state, tick
