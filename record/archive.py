import json

from service_support import canonical


class VolumeArchive:
    def __init__(self, db):
        self.db = db

    @staticmethod
    def initialize(db):
        db.execute('''CREATE TABLE IF NOT EXISTS volumes (
            round_id TEXT PRIMARY KEY,
            volume_id TEXT NOT NULL UNIQUE,
            snapshot TEXT NOT NULL
        )''')

    def find_for_round(self, round_id):
        row = self.db.execute('SELECT snapshot FROM volumes WHERE round_id = ?',
                              (round_id,)).fetchone()
        return None if row is None else json.loads(row[0])

    def get_by_id(self, volume_id):
        row = self.db.execute('SELECT snapshot FROM volumes WHERE volume_id = ?',
                              (volume_id,)).fetchone()
        return None if row is None else json.loads(row[0])

    def save_once(self, snapshot):
        self.db.execute('''INSERT INTO volumes (round_id, volume_id, snapshot) VALUES (?, ?, ?)
            ON CONFLICT(round_id) DO NOTHING''',
                        (snapshot['round_id'], snapshot['volume_id'], canonical(snapshot)))
        return self.find_for_round(snapshot['round_id'])
