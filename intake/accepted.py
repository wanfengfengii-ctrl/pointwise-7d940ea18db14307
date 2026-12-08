import json
from dataclasses import dataclass

from service_support import canonical, identifier


@dataclass(frozen=True)
class AcceptedReport:
    acceptance_id: str
    seat: str
    original: dict
    segments: tuple[dict, ...]


class AcceptedReportStore:
    def __init__(self, db):
        self.db = db

    @staticmethod
    def initialize(db):
        db.execute('''CREATE TABLE IF NOT EXISTS accepted_reports (
            round_id TEXT NOT NULL,
            edition_id TEXT NOT NULL,
            seat TEXT NOT NULL,
            acceptance_id TEXT NOT NULL UNIQUE,
            original TEXT NOT NULL,
            segments TEXT NOT NULL,
            PRIMARY KEY (round_id, edition_id, seat)
        )''')

    @staticmethod
    def _decode(row):
        seat, acceptance_id, original, segments = row
        return AcceptedReport(acceptance_id, seat, json.loads(original), tuple(json.loads(segments)))

    def load(self, round_id, edition_id, seat):
        row = self.db.execute('''SELECT seat, acceptance_id, original, segments FROM accepted_reports
            WHERE round_id = ? AND edition_id = ? AND seat = ?''',
                              (round_id, edition_id, seat)).fetchone()
        return None if row is None else self._decode(row)

    def register_once(self, round_id, edition_id, seat, original, segments):
        acceptance_id = identifier('acceptance', round_id, edition_id, seat)
        self.db.execute('''INSERT INTO accepted_reports
            (round_id, edition_id, seat, acceptance_id, original, segments) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(round_id, edition_id, seat) DO NOTHING''',
                        (round_id, edition_id, seat, acceptance_id, canonical(original),
                         canonical(segments)))
        return self.load(round_id, edition_id, seat)

    def list_for_round(self, round_id, edition_id):
        rows = self.db.execute('''SELECT seat, acceptance_id, original, segments FROM accepted_reports
            WHERE round_id = ? AND edition_id = ? ORDER BY seat''', (round_id, edition_id))
        return tuple(self._decode(row) for row in rows)
