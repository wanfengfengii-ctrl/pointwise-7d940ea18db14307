def missing_seats(seat_order, accepted):
    present = {report.seat for report in accepted}
    return tuple(seat for seat in seat_order if seat not in present)
