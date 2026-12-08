from record.archive import VolumeArchive
from record.readiness import evaluate_readiness
from record.totals import index_receipt_sources, summarize_timing
from rules.editions import load_edition
from service_support import identifier


class UnknownRound(LookupError):
    pass


def seal_round(db, round_id):
    archive = VolumeArchive(db)
    existing = archive.find_for_round(round_id)
    if existing is not None:
        return existing
    edition = load_edition(db, round_id)
    if edition is None:
        raise UnknownRound('round has no frozen edition')
    readiness = evaluate_readiness(db, edition)
    if not readiness.ready:
        return {'status': 'pending', 'round_id': round_id, 'edition_id': edition.edition_id,
                'volume_id': None, 'missing_seats': list(readiness.missing)}
    snapshot = {
        'status': 'sealed',
        'round_id': round_id,
        'edition_id': edition.edition_id,
        'volume_id': identifier('volume', round_id, edition.edition_id),
        'missing_seats': [],
        'edition': edition.to_json(),
        'seats': summarize_timing(edition, readiness.reports),
        'sources': index_receipt_sources(edition, readiness.reports),
    }
    return archive.save_once(snapshot)
