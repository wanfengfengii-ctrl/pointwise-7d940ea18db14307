from dataclasses import dataclass

from intake.accepted import AcceptedReport, AcceptedReportStore
from intake.missing import missing_seats


@dataclass(frozen=True)
class ClosingReadiness:
    reports: tuple[AcceptedReport, ...]
    missing: tuple[str, ...]

    @property
    def ready(self):
        return not self.missing


def evaluate_readiness(db, edition):
    reports = AcceptedReportStore(db).list_for_round(edition.round_id, edition.edition_id)
    return ClosingReadiness(reports, missing_seats(edition.seat_order, reports))
