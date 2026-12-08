from dataclasses import dataclass

from rules.drafts import prepare_draft
from rules.publications import PublicationStore
from rules.seat_packs import SeatPack, decode_seat_pack, encode_seat_pack, make_seat_pack
from service_support import identifier


@dataclass(frozen=True)
class FrozenEdition:
    round_id: str
    edition_id: str
    packs: tuple[SeatPack, ...]
    recovery_clock_id: str | None = None

    @property
    def seat_order(self):
        return tuple(pack.seat for pack in self.packs)

    def pack_for(self, seat):
        return next((pack for pack in self.packs if pack.seat == seat), None)

    def to_json(self):
        result = {
            'round_id': self.round_id,
            'edition_id': self.edition_id,
            'seat_order': list(self.seat_order),
            'packs': {pack.seat: encode_seat_pack(pack) for pack in self.packs},
        }
        if self.recovery_clock_id is not None:
            result['recovery_clock_id'] = self.recovery_clock_id
        return result


def _decode_edition(snapshot):
    return FrozenEdition(snapshot['round_id'], snapshot['edition_id'],
                         tuple(decode_seat_pack(snapshot['packs'][seat])
                               for seat in snapshot['seat_order']),
                         snapshot.get('recovery_clock_id'))


def publish_round(db, payload):
    draft = prepare_draft(payload)
    rules = [(seat, [rule.to_json() for rule in segments]) for seat, segments in draft.seats]
    edition_id = identifier('edition', draft.round_id, rules, draft.recovery_clock_id)
    edition = FrozenEdition(
        draft.round_id, edition_id,
        tuple(make_seat_pack(draft.round_id, edition_id, seat, segments,
                             draft.recovery_clock_id if seat == 'A' else None)
              for seat, segments in draft.seats),
        draft.recovery_clock_id,
    )
    stored = PublicationStore(db).save_once(draft.round_id, edition.to_json())
    return _decode_edition(stored)


def load_edition(db, round_id):
    stored = PublicationStore(db).load(round_id)
    return None if stored is None else _decode_edition(stored)
