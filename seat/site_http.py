import argparse
import time
from contextlib import closing
from http.server import ThreadingHTTPServer

from clock.controls import ClockConflict, apply_clock_action
from clock.ledger import TimingLedger
from clock.receipts import initialize_clock_receipts
from seat.completion import FinishConflict, finish_segment, initialize_completions
from seat.installations import InstallConflict, bind_site, initialize_installations, install_seat
from seat.progression import initialize_progress
from service_support import ApiError, build_json_handler, initialize_database, require_fields, require_text


def open_site_database(path, seat):
    return initialize_database(path, initialize_installations, initialize_progress,
                               TimingLedger.initialize, initialize_clock_receipts,
                               initialize_completions, lambda db: bind_site(db, seat))


def _monotonic_seconds():
    return time.monotonic_ns() // 1_000_000_000


def build_site_handler(path, seat, tick_source=_monotonic_seconds):
    with closing(open_site_database(path, seat)):
        pass

    def post(db, route, data):
        try:
            if route == '/install':
                require_fields(data, 'seat', 'pack')
                if data['seat'] != seat:
                    raise InstallConflict('request seat does not match this site')
                return install_seat(db, seat, data['pack'])
            if route in ('/clock', '/finish'):
                fields = ('round_id', 'segment_id', 'operation_id')
                require_fields(data, *fields, *(['action'] if route == '/clock' else []))
                require_text(data, *fields)
                arguments = (db, data['round_id'], data['segment_id'], data['operation_id'])
                if route == '/clock':
                    return apply_clock_action(*arguments, data['action'], tick_source)
                return finish_segment(*arguments, tick_source)
        except (InstallConflict, ClockConflict, FinishConflict) as error:
            raise ApiError(409, str(error)) from error
        raise ApiError(404, 'unknown site route')

    return build_json_handler(path, post)


def serve_site(path, seat, port, tick_source=_monotonic_seconds):
    handler = build_site_handler(path, seat, tick_source)
    with ThreadingHTTPServer(('127.0.0.1', port), handler) as server:
        print(f'Seat {seat} listening on 127.0.0.1:{server.server_port}', flush=True)
        server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description='Debate timing seat')
    parser.add_argument('--db', required=True)
    parser.add_argument('--seat', choices=('A', 'B'), required=True)
    parser.add_argument('--port', type=int, required=True)
    args = parser.parse_args()
    serve_site(args.db, args.seat, args.port)


if __name__ == '__main__':
    main()
