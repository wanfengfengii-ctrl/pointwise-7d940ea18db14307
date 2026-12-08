import json
from contextlib import closing
from copy import deepcopy
from pathlib import Path

from clock.controls import ClockConflict, apply_clock_action
from intake.reconcile import ReportConflict, submit_seat_report
from record.closing import seal_round
from record.desk_http import open_desk_database
from rules.editions import publish_round
from seat.completion import FinishConflict, finish_segment
from seat.installations import install_seat
from seat.site_http import open_site_database
from service_support import transaction


def load_scenario():
    return json.loads(Path(__file__).with_name("sample-recovery.json").read_text(encoding="utf-8"))


def select_clock_reading(match, seat, first_tick):
    if type(first_tick) is not int or first_tick < 0:
        raise ValueError("a fresh clock must start at a nonnegative integer tick")
    match.clocks[seat].tick = first_tick


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def run_baseline(scenario):
    draft = deepcopy(scenario["draft"])
    draft.pop("recovery_clock_id")
    round_id = draft["round_id"]
    segment_id = draft["seats"]["A"][0]["segment_id"]
    old_start = scenario["old_start_tick"]
    checkpoint = scenario["checkpoint_tick"]
    spare_start = scenario["switch_tick"]
    late_tick = scenario["landing_cases"][-1]["apply_tick"]
    with (closing(open_desk_database(":memory:")) as desk,
          closing(open_site_database(":memory:", "A")) as a,
          closing(open_site_database(":memory:", "B")) as b):
        edition = publish_round(desk, draft).to_json()
        install_seat(a, "A", edition["packs"]["A"])
        install_seat(b, "B", edition["packs"]["B"])

        def act(operation_id, action, tick):
            with transaction(a):
                return apply_clock_action(a, round_id, segment_id, operation_id, action, lambda: tick)

        act("open", "start", old_start)
        prefix = act("prefix", "stop", checkpoint)
        act("reopen", "start", checkpoint)
        try:
            act("rolled-back-clock", "stop", spare_start)
        except ClockConflict as error:
            require("nondecreasing" in str(error), str(error))
        else:
            raise AssertionError("ordinary timing accepted a backwards reading")
        require(act("prefix", "stop", spare_start) == prefix, "original receipt changed")

        translated_tick = checkpoint + late_tick - spare_start
        try:
            with transaction(a):
                finish_segment(a, round_id, segment_id, "finish-a", lambda: translated_tick)
        except FinishConflict as error:
            require("still running" in str(error), str(error))
        else:
            raise AssertionError("ordinary timing stopped before the original full allowance")

        allowance = draft["seats"]["A"][0]["seconds"]
        ordinary_end = checkpoint + allowance - prefix["elapsed"]
        with transaction(a):
            a_report = finish_segment(a, round_id, segment_id, "finish-a", lambda: ordinary_end)["report"]
        with transaction(b):
            b_report = finish_segment(b, round_id, draft["seats"]["B"][0]["segment_id"],
                                      "finish-b", lambda: 0)["report"]

        raw_reset = deepcopy(a_report)
        raw_reset["segments"][0]["completion"]["tick"] = late_tick
        with transaction(desk):
            try:
                submit_seat_report(desk, round_id, raw_reset)
            except ReportConflict as error:
                require("invalid operation tick sequence" in str(error), str(error))
            else:
                raise AssertionError("ordinary intake accepted a backwards finish reading")
            accepted = submit_seat_report(desk, round_id, a_report)
            require(accepted["missing_seats"] == ["B"], "intake did not isolate the missing seat")
            require(seal_round(desk, round_id)["status"] == "pending", "one seat sealed a volume")
            submit_seat_report(desk, round_id, b_report)
            volume = seal_round(desk, round_id)
            totals = [row["total_seconds"] for row in volume["seats"]]
            require(totals == [allowance, 0], "ordinary volume totals changed")
        require(prefix["interval"] == [old_start, checkpoint], "ordinary prefix changed")
        return {"ordinary_prefix": prefix["interval"], "v1_translated_deadline": spare_start + allowance - prefix["elapsed"],
                "v1_backward_clock": "rejected", "v1_backwards_report": "rejected", "ordinary_volume": totals}


if __name__ == "__main__":
    print(json.dumps(run_baseline(load_scenario()), ensure_ascii=False))
