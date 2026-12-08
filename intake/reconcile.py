from intake.accepted import AcceptedReportStore
from intake.evidence import verify_seat_evidence
from intake.missing import missing_seats
from intake.seat_reports import decode_seat_report, encode_seat_report
from rules.editions import load_edition
from service_support import canonical


class ReportConflict(ValueError):
    pass


def submit_seat_report(db, round_id, payload):
    edition = load_edition(db, round_id)
    if edition is None:
        raise ReportConflict('report is not for a published round')
    try:
        report = decode_seat_report(payload)
    except ValueError as error:
        raise ReportConflict(str(error)) from error
    pack = edition.pack_for(report.seat)
    if pack is None or (report.round_id, report.edition_id) != (round_id, edition.edition_id):
        raise ReportConflict('report does not belong to the requested round and edition')

    original = encode_seat_report(report)
    store = AcceptedReportStore(db)
    accepted = store.load(round_id, edition.edition_id, report.seat)
    if accepted is None:
        try:
            verified = verify_seat_evidence(pack, report)
        except ValueError as error:
            raise ReportConflict(str(error)) from error
        accepted = store.register_once(round_id, edition.edition_id, report.seat, original,
                                       [segment.to_json() for segment in verified])
    if canonical(accepted.original) != canonical(original):
        raise ReportConflict('a different report has already been accepted for this seat')
    received = store.list_for_round(round_id, edition.edition_id)
    return {
        'acceptance_id': accepted.acceptance_id,
        'missing_seats': list(missing_seats(edition.seat_order, received)),
        'accepted_count': len(received),
    }
