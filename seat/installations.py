import json

from rules.seat_packs import decode_seat_pack, encode_seat_pack
from rules.segments import SegmentValidationError
from seat.progression import get_progress, start_progress
from service_support import canonical


class InstallConflict(ValueError):
    pass


def initialize_installations(db):
    db.execute('''CREATE TABLE IF NOT EXISTS installations (
        round_id TEXT PRIMARY KEY,
        pack TEXT NOT NULL
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS site_identity (
        slot INTEGER PRIMARY KEY CHECK (slot = 1),
        seat TEXT NOT NULL CHECK (seat IN ('A', 'B'))
    )''')


def bind_site(db, seat):
    if seat not in ('A', 'B'):
        raise ValueError('site must be configured as A or B')
    db.execute('INSERT INTO site_identity VALUES (1, ?) ON CONFLICT(slot) DO NOTHING', (seat,))
    stored = db.execute('SELECT seat FROM site_identity WHERE slot = 1').fetchone()[0]
    if stored != seat:
        raise InstallConflict('the site database belongs to a different seat')


def get_installation(db, round_id):
    row = db.execute('SELECT pack FROM installations WHERE round_id = ?', (round_id,)).fetchone()
    return None if row is None else decode_seat_pack(json.loads(row[0]))


def install_seat(db, seat, raw_pack):
    try:
        pack = decode_seat_pack(raw_pack)
    except SegmentValidationError as error:
        raise InstallConflict(str(error)) from error
    if pack.seat != seat:
        raise InstallConflict('seat pack is addressed to a different seat')
    existing = get_installation(db, pack.round_id)
    if existing is None:
        db.execute('INSERT INTO installations VALUES (?, ?)',
                   (pack.round_id, canonical(encode_seat_pack(pack))))
        progress = start_progress(db, pack)
    else:
        if existing != pack:
            raise InstallConflict('the round already has a different installation')
        progress = get_progress(db, pack.round_id)
    rule = progress.current_rule(pack)
    return {
        'round_id': pack.round_id,
        'edition_id': pack.edition_id,
        'seat': pack.seat,
        'current_segment': rule.to_json() if rule else None,
    }


def require_current_segment(db, round_id, segment_id):
    pack = get_installation(db, round_id)
    if pack is None:
        raise InstallConflict('round is not installed at this seat')
    progress = get_progress(db, round_id)
    rule = progress.current_rule(pack)
    if rule is None or rule.segment_id != segment_id:
        raise InstallConflict('segment is not current at this seat')
    return pack, progress
