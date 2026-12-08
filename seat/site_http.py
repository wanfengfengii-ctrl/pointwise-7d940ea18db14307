import argparse
import time
from contextlib import closing
from http.server import ThreadingHTTPServer

from clock.controls import ClockConflict, apply_clock_action
from clock.ledger import TimingLedger
from clock.receipts import initialize_clock_receipts
from recovery.engine import RecoveryConflict, RulingPending
from recovery.receipts import initialize_recovery_receipts
from recovery.service import (apply_ruling, finish_recovery, make_checkpoint, make_switch,
                              recovery_clock_action)
from recovery.state import RecoveryLedger
from seat.completion import FinishConflict, finish_segment, initialize_completions
from seat.installations import InstallConflict, bind_site, get_installation, initialize_installations, install_seat
from seat.progression import initialize_progress
from service_support import (AcceptedWithBody, ApiError, build_json_handler, initialize_database,
                             require_fields, require_text)


def open_site_database(path, seat):
    return initialize_database(path, initialize_installations, initialize_progress,
                               TimingLedger.initialize, initialize_clock_receipts,
                               initialize_completions, RecoveryLedger.initialize,
                               initialize_recovery_receipts, lambda db: bind_site(db, seat))


def _monotonic_seconds():
    return time.monotonic_ns() // 1_000_000_000


def _is_pilot(db, round_id):
    pack = get_installation(db, round_id)
    return pack is not None and pack.recovery_clock_id is not None


def _require_int(data, *fields):
    for field in fields:
        if type(data[field]) is not int:
            raise ApiError(422, f'{field} must be an integer')


def build_site_handler(path, seat, tick_source=_monotonic_seconds, policy='fixed'):
    if policy not in ('fixed', 'extend'):
        raise ValueError('recovery policy must be fixed or extend')
    with closing(open_site_database(path, seat)):
        pass

    def post(db, route, data):
        try:
            if route == '/install':
                require_fields(data, 'seat', 'pack')
                if data['seat'] != seat:
                    raise InstallConflict('request seat does not match this site')
                return install_seat(db, seat, data['pack'])

            if route == '/clock':
                if _is_pilot(db, data.get('round_id')):
                    require_fields(data, 'round_id', 'segment_id', 'operation_id', 'action',
                                   'clock_id')
                    require_text(data, 'round_id', 'segment_id', 'operation_id', 'action',
                                 'clock_id')
                    return recovery_clock_action(
                        db, data['round_id'], data['segment_id'], data['operation_id'],
                        data['clock_id'], data['action'], tick_source)
                require_fields(data, 'round_id', 'segment_id', 'operation_id', 'action')
                require_text(data, 'round_id', 'segment_id', 'operation_id', 'action')
                if 'clock_id' in data:
                    raise ApiError(422, 'clock_id is only valid for a recovery pilot')
                return apply_clock_action(
                    db, data['round_id'], data['segment_id'], data['operation_id'],
                    data['action'], tick_source)

            if route == '/finish':
                require_fields(data, 'round_id', 'segment_id', 'operation_id')
                require_text(data, 'round_id', 'segment_id', 'operation_id')
                if _is_pilot(db, data['round_id']):
                    try:
                        return finish_recovery(
                            db, data['round_id'], data['segment_id'], data['operation_id'],
                            tick_source, policy)
                    except RulingPending as pending:
                        raise AcceptedWithBody(
                            {'status': 'pending', 'reason': str(pending)}) from pending
                return finish_segment(db, data['round_id'], data['segment_id'],
                                      data['operation_id'], tick_source)

            if route == '/clock-checkpoint':
                require_fields(data, 'round_id', 'segment_id', 'operation_id', 'clock_id')
                require_text(data, 'round_id', 'segment_id', 'operation_id', 'clock_id')
                return make_checkpoint(db, data['round_id'], data['segment_id'],
                                       data['operation_id'], data['clock_id'], tick_source)

            if route == '/clock-switch':
                fields = ('round_id', 'segment_id', 'operation_id', 'checkpoint_id',
                          'new_clock_id', 'gap_min', 'gap_max')
                require_fields(data, *fields)
                require_text(data, 'round_id', 'segment_id', 'operation_id', 'checkpoint_id',
                             'new_clock_id')
                _require_int(data, 'gap_min', 'gap_max')
                return make_switch(db, data['round_id'], data['segment_id'], data['operation_id'],
                                   data['checkpoint_id'], data['new_clock_id'],
                                   data['gap_min'], data['gap_max'], tick_source)

            if route == '/apply-gap':
                require_fields(data, 'round_id', 'segment_id', 'operation_id', 'clock_id',
                               'ruling')
                require_text(data, 'round_id', 'segment_id', 'operation_id', 'clock_id')
                if not isinstance(data['ruling'], dict):
                    raise ApiError(422, 'ruling must be the original ruling object')
                return apply_ruling(db, data['round_id'], data['segment_id'], data['operation_id'],
                                    data['clock_id'], data['ruling'], tick_source, policy)
        except (InstallConflict, ClockConflict, FinishConflict, RecoveryConflict) as error:
            raise ApiError(409, str(error)) from error
        raise ApiError(404, 'unknown site route')

    return build_json_handler(path, post)


def serve_site(path, seat, port, tick_source=_monotonic_seconds, policy='fixed'):
    handler = build_site_handler(path, seat, tick_source, policy)
    with ThreadingHTTPServer(('127.0.0.1', port), handler) as server:
        print(f'Seat {seat} listening on 127.0.0.1:{server.server_port}', flush=True)
        server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description='Debate timing seat')
    parser.add_argument('--db', required=True)
    parser.add_argument('--seat', choices=('A', 'B'), required=True)
    parser.add_argument('--port', type=int, required=True)
    parser.add_argument('--recovery-policy', choices=('fixed', 'extend'), default='fixed')
    args = parser.parse_args()
    serve_site(args.db, args.seat, args.port, policy=args.recovery_policy)


if __name__ == '__main__':
    main()
