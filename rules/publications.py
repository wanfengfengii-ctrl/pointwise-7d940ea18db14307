import json

from service_support import canonical


class PublicationStore:
    def __init__(self, db):
        self.db = db

    @staticmethod
    def initialize(db):
        db.execute('''CREATE TABLE IF NOT EXISTS publications (
            round_id TEXT PRIMARY KEY,
            snapshot TEXT NOT NULL
        )''')

    def save_once(self, round_id, snapshot):
        self.db.execute('''INSERT INTO publications (round_id, snapshot) VALUES (?, ?)
            ON CONFLICT(round_id) DO NOTHING''', (round_id, canonical(snapshot)))
        return self.load(round_id)

    def load(self, round_id):
        row = self.db.execute('SELECT snapshot FROM publications WHERE round_id = ?',
                              (round_id,)).fetchone()
        return None if row is None else json.loads(row[0])
