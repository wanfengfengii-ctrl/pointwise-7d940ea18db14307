import argparse
from contextlib import closing
from http.server import ThreadingHTTPServer

from intake.accepted import AcceptedReportStore
from intake.reconcile import ReportConflict, submit_seat_report
from record.archive import VolumeArchive
from record.closing import UnknownRound, seal_round
from record.lookup import VolumeNotFound, read_volume
from record.rulings import GapRulingStore, RulingConflict, issue_gap_ruling
from rules.editions import publish_round
from rules.publications import PublicationStore
from rules.segments import SegmentValidationError
from service_support import ApiError, build_json_handler, initialize_database, require_fields, require_text


def open_desk_database(path):
    return initialize_database(path, PublicationStore.initialize, AcceptedReportStore.initialize,
                               VolumeArchive.initialize, GapRulingStore.initialize)


def build_desk_handler(path):
    with closing(open_desk_database(path)):
        pass

    def post(db, route, data):
        try:
            if route == '/rounds':
                return publish_round(db, data).to_json()
            if route == '/seat-reports':
                require_fields(data, 'round_id', 'report')
                require_text(data, 'round_id')
                return submit_seat_report(db, data['round_id'], data['report'])
            if route == '/gap-rulings':
                require_fields(data, 'round_id', 'operation_id', 'switch_receipt', 'gap_seconds')
                require_text(data, 'round_id', 'operation_id')
                if type(data['gap_seconds']) is not int:
                    raise ApiError(422, 'gap_seconds must be an integer')
                return issue_gap_ruling(db, data['round_id'], data['operation_id'],
                                        data['switch_receipt'], data['gap_seconds'])
            if route == '/volumes':
                require_fields(data, 'round_id')
                require_text(data, 'round_id')
                return seal_round(db, data['round_id'])
        except SegmentValidationError as error:
            raise ApiError(422, str(error)) from error
        except (ReportConflict, RulingConflict) as error:
            raise ApiError(409, str(error)) from error
        except UnknownRound as error:
            raise ApiError(404, str(error)) from error
        raise ApiError(404, 'unknown desk route')

    def get(db, route):
        parts = route.split('/')
        if len(parts) != 3 or parts[1] != 'volumes' or not parts[2]:
            raise ApiError(404, 'unknown desk route')
        try:
            return read_volume(db, parts[2])
        except VolumeNotFound as error:
            raise ApiError(404, str(error)) from error

    return build_json_handler(path, post, get)


def serve_desk(path, port):
    with ThreadingHTTPServer(('127.0.0.1', port), build_desk_handler(path)) as server:
        print(f'Desk listening on 127.0.0.1:{server.server_port}', flush=True)
        server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description='Debate publication and judging desk')
    parser.add_argument('--db', required=True)
    parser.add_argument('--port', type=int, required=True)
    args = parser.parse_args()
    serve_desk(args.db, args.port)


if __name__ == '__main__':
    main()
