import json
from dataclasses import dataclass, field, replace

from service_support import canonical


@dataclass(frozen=True)
class ClockRun:
    """One settled speaking run on a single clock generation."""
    clock_id: str
    start: int
    end: int

    def to_json(self):
        return {'clock_id': self.clock_id, 'start': self.start, 'end': self.end}

    @classmethod
    def from_json(cls, data):
        return cls(data['clock_id'], data['start'], data['end'])


@dataclass(frozen=True)
class CheckpointRecord:
    checkpoint_id: str
    clock_id: str
    tick: int
    elapsed: int
    sequence: int

    def to_json(self):
        return {
            'checkpoint_id': self.checkpoint_id,
            'clock_id': self.clock_id,
            'tick': self.tick,
            'elapsed': self.elapsed,
            'sequence': self.sequence,
        }

    @classmethod
    def from_json(cls, data):
        return cls(data['checkpoint_id'], data['clock_id'], data['tick'], data['elapsed'],
                   data['sequence'])


@dataclass(frozen=True)
class SwitchRecord:
    switch_id: str
    checkpoint_id: str
    checkpoint: dict
    old_clock_id: str
    new_clock_id: str
    tick: int
    gap_min: int
    gap_max: int
    cutoff_tick: int | None
    running: bool
    sequence: int
    reservation_seconds: int
    old_run: ClockRun | None

    def to_json(self):
        return {
            'switch_id': self.switch_id,
            'checkpoint_id': self.checkpoint_id,
            'checkpoint': self.checkpoint,
            'old_clock_id': self.old_clock_id,
            'new_clock_id': self.new_clock_id,
            'tick': self.tick,
            'gap_min': self.gap_min,
            'gap_max': self.gap_max,
            'cutoff_tick': self.cutoff_tick,
            'running': self.running,
            'sequence': self.sequence,
            'reservation_seconds': self.reservation_seconds,
            'old_run': None if self.old_run is None else self.old_run.to_json(),
        }

    @classmethod
    def from_json(cls, data):
        old_run = data.get('old_run')
        return cls(
            data['switch_id'], data['checkpoint_id'], data['checkpoint'], data['old_clock_id'],
            data['new_clock_id'], data['tick'], data['gap_min'], data['gap_max'],
            data['cutoff_tick'], data['running'], data['sequence'], data['reservation_seconds'],
            None if old_run is None else ClockRun.from_json(old_run),
        )


@dataclass(frozen=True)
class ApplyRecord:
    ruling_id: str
    operation_id: str
    clock_id: str
    tick: int
    running: bool
    cutoff_tick: int | None
    gap_seconds: int
    policy: str
    sequence: int

    def to_json(self):
        return {
            'ruling_id': self.ruling_id,
            'operation_id': self.operation_id,
            'clock_id': self.clock_id,
            'tick': self.tick,
            'running': self.running,
            'cutoff_tick': self.cutoff_tick,
            'gap_seconds': self.gap_seconds,
            'policy': self.policy,
            'sequence': self.sequence,
        }

    @classmethod
    def from_json(cls, data):
        return cls(data['ruling_id'], data['operation_id'], data['clock_id'], data['tick'],
                   data['running'], data['cutoff_tick'], data['gap_seconds'], data['policy'],
                   data['sequence'])


@dataclass(frozen=True)
class RecoveryState:
    """Mutable-by-replacement state for a recovery pilot segment."""
    recovery_clock_id: str
    current_clock_id: str | None = None
    active_clock_id: str | None = None
    active_start: int | None = None
    cutoff_tick: int | None = None
    runs: tuple[ClockRun, ...] = ()
    measured_seconds: int = 0
    reservation_seconds: int = 0
    clock_ticks: dict = field(default_factory=dict)
    checkpoints: tuple[CheckpointRecord, ...] = ()
    switch: SwitchRecord | None = None
    applies: tuple[ApplyRecord, ...] = ()
    next_sequence: int = 1

    def tick_of(self, clock_id):
        return self.clock_ticks.get(clock_id)

    def with_tick(self, clock_id, tick):
        ticks = dict(self.clock_ticks)
        ticks[clock_id] = tick
        return replace(self, clock_ticks=ticks)

    def last_checkpoint(self):
        return self.checkpoints[-1] if self.checkpoints else None

    def latest_apply(self):
        return self.applies[-1] if self.applies else None

    def applied_gap(self):
        latest = self.latest_apply()
        return 0 if latest is None else latest.gap_seconds

    def has_switch(self):
        return self.switch is not None

    def to_json(self):
        return {
            'recovery_clock_id': self.recovery_clock_id,
            'current_clock_id': self.current_clock_id,
            'active_clock_id': self.active_clock_id,
            'active_start': self.active_start,
            'cutoff_tick': self.cutoff_tick,
            'runs': [run.to_json() for run in self.runs],
            'measured_seconds': self.measured_seconds,
            'reservation_seconds': self.reservation_seconds,
            'clock_ticks': dict(self.clock_ticks),
            'checkpoints': [item.to_json() for item in self.checkpoints],
            'switch': None if self.switch is None else self.switch.to_json(),
            'applies': [item.to_json() for item in self.applies],
            'next_sequence': self.next_sequence,
        }

    @classmethod
    def from_json(cls, data):
        switch = data.get('switch')
        return cls(
            data['recovery_clock_id'],
            data['current_clock_id'],
            data['active_clock_id'],
            data['active_start'],
            data.get('cutoff_tick'),
            tuple(ClockRun.from_json(item) for item in data['runs']),
            data['measured_seconds'],
            data['reservation_seconds'],
            dict(data['clock_ticks']),
            tuple(CheckpointRecord.from_json(item) for item in data['checkpoints']),
            None if switch is None else SwitchRecord.from_json(switch),
            tuple(ApplyRecord.from_json(item) for item in data['applies']),
            data['next_sequence'],
        )


class RecoveryLedger:
    def __init__(self, db):
        self.db = db

    @staticmethod
    def initialize(db):
        db.execute('''CREATE TABLE IF NOT EXISTS recovery_state (
            round_id TEXT NOT NULL,
            segment_id TEXT NOT NULL,
            state TEXT NOT NULL,
            PRIMARY KEY (round_id, segment_id)
        )''')

    def load(self, round_id, segment_id, recovery_clock_id):
        row = self.db.execute(
            'SELECT state FROM recovery_state WHERE round_id = ? AND segment_id = ?',
            (round_id, segment_id)).fetchone()
        if row is None:
            return RecoveryState(recovery_clock_id=recovery_clock_id)
        state = RecoveryState.from_json(json.loads(row[0]))
        if state.recovery_clock_id != recovery_clock_id:
            raise ValueError('recovery state was created for a different first clock')
        return state

    def save(self, round_id, segment_id, state):
        self.db.execute('''INSERT INTO recovery_state (round_id, segment_id, state)
            VALUES (?, ?, ?)
            ON CONFLICT(round_id, segment_id) DO UPDATE SET state = excluded.state''',
                        (round_id, segment_id, canonical(state.to_json())))
