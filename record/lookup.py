from record.archive import VolumeArchive


class VolumeNotFound(LookupError):
    pass


def read_volume(db, volume_id):
    snapshot = VolumeArchive(db).get_by_id(volume_id)
    if snapshot is None:
        raise VolumeNotFound('unknown volume number')
    return snapshot
