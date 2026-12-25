"""Consensus layer: what the leader proposes, what a validator re-derives.

The model never decides a category. It only reports which operation facts a
flight note states: people proximity, assembly, urban area, height, BVLOS
and payload drop. Tests here mock the model with one answer at a time and
then drive the captured validator directly through vm.run_validator():

    honest reading, reordered JSON, stringified height      -> agreement
    a fact that changes no decision field                   -> agreement
    foreign flight / drone binding, leader gave up          -> refusal
    two readings that disagree on any stored field          -> refusal
    forged facts: extra keys, bad enums, inconsistent       -> refusal
    both readings unusable                                  -> agreement
    any unusable write                                      -> abort, no state
"""

import json

import pytest


DRONE = "dr-1"
FLIGHT = "f-1"

NOTE = (
    "Plan: launch from a farm path and fly over an empty field at 40 m, "
    "keeping the drone in sight the whole time. No material is dropped and "
    "nobody else is nearby."
)

FACTS_OK = {
    "people": "NONE",
    "over_assembly": False,
    "urban": False,
    "height_m": 40,
    "bvlos": False,
    "drops": False,
}

FACTS_NEAR = dict(FACTS_OK, people="NEAR")
FACTS_CEILING = dict(FACTS_OK, height_m=121)


@pytest.fixture()
def sky(direct_deploy):
    return direct_deploy("contracts/sky_rule.py")


def register(sky, drone_id=DRONE, drone_class="C0", weight_g=200, has_camera=False):
    return json.loads(
        sky.register_drone(drone_id, drone_class, weight_g, has_camera)
    )


def mock_flight(direct_vm, facts):
    direct_vm.clear_mocks()
    direct_vm.mock_llm(r"SKYRULE_FLIGHT", json.dumps(facts))


def mock_unusable(direct_vm):
    direct_vm.clear_mocks()
    direct_vm.mock_llm(r"SKYRULE_FLIGHT", "I am sorry, I cannot help with that.")


def check_flight(sky, direct_vm, flight_id=FLIGHT, drone_id=DRONE, facts=None, note=NOTE):
    mock_flight(direct_vm, FACTS_OK if facts is None else facts)
    return json.loads(sky.check_flight(drone_id, flight_id, note))


_MISSING = object()


def forged(flight=FLIGHT, drone=DRONE, facts=_MISSING):
    """A synthetic leader payload the test hands straight to the validator."""
    if facts is _MISSING:
        facts = FACTS_OK
    return json.dumps(
        {"flight": flight, "drone": drone, "facts": facts},
        sort_keys=True,
    )


# ---------------------------------------------------------------------------
# agreement
# ---------------------------------------------------------------------------


def test_a_valid_note_stores_the_full_decision_record(sky, direct_vm):
    register(sky)
    record = check_flight(sky, direct_vm)
    assert record["flight_id"] == FLIGHT
    assert record["flight_seq"] == "1"
    assert record["drone_id"] == DRONE
    assert record["drone_class"] == "C0"
    assert record["weight_g"] == 200
    assert record["has_camera"] is False
    assert record["people"] == "NONE"
    assert record["over_assembly"] is False
    assert record["urban"] is False
    assert record["height_m"] == 40
    assert record["bvlos"] is False
    assert record["drops"] is False
    assert record["category"] == "OPEN"
    assert record["subcategory"] == "A1"
    assert record["class_subs"] == ["A1", "A3"]
    assert record["eligible"] == ["A1", "A3"]
    assert record["reasons"] == []
    assert record["requirements"] == []
    assert record["registration"] is False
    assert record["remote_id"] is False
    assert record["min_pilot_age"] == 16
    assert record["checked_by"]
    assert record["note_chars"] == len(NOTE)
    assert "not legal advice" in record["limitation"]


def test_the_stored_record_matches_the_deterministic_dry_run(sky, direct_vm):
    register(sky)
    record = check_flight(sky, direct_vm)
    dry = json.loads(
        sky.simulate_flight("C0", 200, False, "NONE", False, False, 40, False, False)
    )
    for field in (
        "category",
        "subcategory",
        "class_subs",
        "eligible",
        "reasons",
        "requirements",
        "registration",
        "remote_id",
        "min_pilot_age",
    ):
        assert record[field] == dry["outcome"][field]


def test_the_captured_validator_agrees_on_the_honest_reading(sky, direct_vm):
    register(sky)
    check_flight(sky, direct_vm)
    mock_flight(direct_vm, FACTS_OK)
    assert direct_vm.run_validator() is True


def test_the_validator_agrees_on_a_reordered_leader_payload(sky, direct_vm):
    register(sky)
    check_flight(sky, direct_vm)
    payload = {
        "drone": DRONE,
        "facts": {
            "drops": False,
            "height_m": 40,
            "bvlos": False,
            "people": "NONE",
            "urban": False,
            "over_assembly": False,
        },
        "flight": FLIGHT,
    }
    mock_flight(direct_vm, FACTS_OK)
    assert direct_vm.run_validator(leader_result=json.dumps(payload)) is True


def test_the_validator_agrees_on_a_stringified_height(sky, direct_vm):
    register(sky)
    mock_flight(direct_vm, dict(FACTS_OK, height_m="40"))
    record = json.loads(sky.check_flight(DRONE, FLIGHT, NOTE))
    assert record["height_m"] == 40
    mock_flight(direct_vm, dict(FACTS_OK, height_m="40"))
    assert direct_vm.run_validator() is True


def test_the_validator_agrees_on_a_flight_over_uninvolved_people(sky, direct_vm):
    register(sky)
    facts = dict(FACTS_OK, people="OVER")
    record = check_flight(sky, direct_vm, facts=facts)
    assert record["subcategory"] == "A1"
    mock_flight(direct_vm, facts)
    assert direct_vm.run_validator() is True


def test_a_fact_that_changes_no_decision_field_still_agrees(sky, direct_vm):
    # Agreement is on the derived outcome, not on the parse: a height of 39
    # instead of 40 crosses no boundary, so both sides derive the identical
    # decision record and the flight stores the leader's reading.
    register(sky)
    check_flight(sky, direct_vm, facts=FACTS_OK)
    mock_flight(direct_vm, dict(FACTS_OK, height_m=39))
    assert direct_vm.run_validator() is True


def test_two_flights_get_sequential_ids(sky, direct_vm):
    register(sky)
    first = check_flight(sky, direct_vm, flight_id="f-1")
    second = check_flight(sky, direct_vm, flight_id="f-2")
    assert first["flight_seq"] == "1"
    assert second["flight_seq"] == "2"
    assert json.loads(sky.get_counts()) == {"drones": 1, "flights": 2}


def test_two_drones_classify_independently(sky, direct_vm):
    register(sky)
    register(sky, drone_id="dr-3", drone_class="C3", weight_g=6000)
    light = check_flight(sky, direct_vm, flight_id="f-1", drone_id=DRONE)
    heavy = check_flight(sky, direct_vm, flight_id="f-2", drone_id="dr-3")
    assert light["subcategory"] == "A1"
    assert heavy["subcategory"] == "A3"


def test_the_validator_tolerates_unknown_top_level_keys(sky, direct_vm):
    register(sky)
    check_flight(sky, direct_vm)
    payload = json.loads(forged())
    payload["session"] = "ignored"
    mock_flight(direct_vm, FACTS_OK)
    assert direct_vm.run_validator(leader_result=json.dumps(payload)) is True


# ---------------------------------------------------------------------------
# refusal
# ---------------------------------------------------------------------------


def test_the_validator_refuses_a_foreign_flight_binding(sky, direct_vm):
    register(sky)
    check_flight(sky, direct_vm)
    mock_flight(direct_vm, FACTS_OK)
    assert direct_vm.run_validator(leader_result=forged(flight="f-9")) is False


def test_the_validator_refuses_a_foreign_drone_binding(sky, direct_vm):
    register(sky)
    check_flight(sky, direct_vm)
    mock_flight(direct_vm, FACTS_OK)
    assert direct_vm.run_validator(leader_result=forged(drone="dr-9")) is False


def test_the_validator_refuses_a_non_return_leader(sky, direct_vm):
    register(sky)
    check_flight(sky, direct_vm)
    mock_flight(direct_vm, FACTS_OK)
    assert direct_vm.run_validator(leader_error="model exploded") is False


def test_the_validator_refuses_a_leader_that_gave_up(sky, direct_vm):
    register(sky)
    check_flight(sky, direct_vm)
    mock_flight(direct_vm, FACTS_OK)
    assert direct_vm.run_validator(leader_result=forged(facts=None)) is False


def test_the_validator_refuses_a_reading_that_changes_the_outcome(sky, direct_vm):
    register(sky)
    register(sky, drone_id="dr-3", drone_class="C3", weight_g=6000)
    check_flight(sky, direct_vm, flight_id="f-1", drone_id="dr-3", facts=FACTS_OK)
    mock_flight(direct_vm, FACTS_NEAR)
    assert direct_vm.run_validator() is False


def test_the_validator_refuses_a_height_that_flips_the_category(sky, direct_vm):
    register(sky)
    check_flight(sky, direct_vm, facts=FACTS_OK)
    mock_flight(direct_vm, FACTS_CEILING)
    assert direct_vm.run_validator() is False


def test_the_validator_refuses_facts_with_an_extra_key(sky, direct_vm):
    register(sky)
    check_flight(sky, direct_vm)
    forged_facts = dict(FACTS_OK, wind="calm")
    mock_flight(direct_vm, FACTS_OK)
    assert direct_vm.run_validator(leader_result=forged(facts=forged_facts)) is False


def test_the_validator_refuses_a_people_value_outside_the_list(sky, direct_vm):
    register(sky)
    check_flight(sky, direct_vm)
    mock_flight(direct_vm, FACTS_OK)
    assert (
        direct_vm.run_validator(leader_result=forged(facts=dict(FACTS_OK, people="ALL")))
        is False
    )


def test_the_validator_refuses_a_height_out_of_range(sky, direct_vm):
    register(sky)
    check_flight(sky, direct_vm)
    mock_flight(direct_vm, FACTS_OK)
    assert (
        direct_vm.run_validator(leader_result=forged(facts=dict(FACTS_OK, height_m=10001)))
        is False
    )


def test_the_validator_refuses_an_inconsistent_assembly_reading(sky, direct_vm):
    register(sky)
    check_flight(sky, direct_vm)
    mock_flight(direct_vm, FACTS_OK)
    inconsistent = dict(FACTS_OK, over_assembly=True)
    assert direct_vm.run_validator(leader_result=forged(facts=inconsistent)) is False


def test_the_validator_refuses_a_non_boolean_flag(sky, direct_vm):
    register(sky)
    check_flight(sky, direct_vm)
    mock_flight(direct_vm, FACTS_OK)
    assert (
        direct_vm.run_validator(leader_result=forged(facts=dict(FACTS_OK, bvlos="yes")))
        is False
    )


# ---------------------------------------------------------------------------
# abort semantics: nothing unreadable is stored
# ---------------------------------------------------------------------------


def test_an_unusable_note_aborts_without_storing(sky, direct_vm):
    register(sky)
    mock_unusable(direct_vm)
    with direct_vm.expect_revert("note resolved to no usable flight"):
        sky.check_flight(DRONE, FLIGHT, NOTE)
    assert json.loads(sky.get_counts()) == {"drones": 1, "flights": 0}
    with direct_vm.expect_revert("flight not found"):
        sky.get_flight(FLIGHT)


def test_an_aborted_flight_leaves_the_sequence_untouched(sky, direct_vm):
    register(sky)
    mock_unusable(direct_vm)
    with direct_vm.expect_revert("note resolved to no usable flight"):
        sky.check_flight(DRONE, FLIGHT, NOTE)
    record = check_flight(sky, direct_vm)
    assert record["flight_seq"] == "1"


def test_a_null_height_aborts(sky, direct_vm):
    register(sky)
    facts = dict(FACTS_OK, height_m=None)
    mock_flight(direct_vm, facts)
    with direct_vm.expect_revert("note resolved to no usable flight"):
        sky.check_flight(DRONE, FLIGHT, NOTE)


def test_check_flight_refuses_an_unknown_drone(sky, direct_vm):
    register(sky)
    mock_flight(direct_vm, FACTS_OK)
    with direct_vm.expect_revert("drone_id not registered"):
        sky.check_flight("nope", FLIGHT, NOTE)


def test_check_flight_rejects_a_bad_flight_id(sky, direct_vm):
    register(sky)
    mock_flight(direct_vm, FACTS_OK)
    with direct_vm.expect_revert("flight_id must match"):
        sky.check_flight(DRONE, "F-1", NOTE)


def test_check_flight_rejects_a_duplicate_flight_id(sky, direct_vm):
    register(sky)
    check_flight(sky, direct_vm)
    mock_flight(direct_vm, FACTS_OK)
    with direct_vm.expect_revert("flight_id already used"):
        sky.check_flight(DRONE, FLIGHT, NOTE)


def test_check_flight_rejects_a_note_that_is_too_short(sky, direct_vm):
    register(sky)
    mock_flight(direct_vm, FACTS_OK)
    with direct_vm.expect_revert("note must be 8-600 characters"):
        sky.check_flight(DRONE, FLIGHT, "fly now")


def test_check_flight_rejects_a_note_that_is_too_long(sky, direct_vm):
    register(sky)
    mock_flight(direct_vm, FACTS_OK)
    with direct_vm.expect_revert("note must be 8-600 characters"):
        sky.check_flight(DRONE, FLIGHT, "x" * 601)


def test_check_flight_rejects_a_note_with_too_many_words(sky, direct_vm):
    register(sky)
    mock_flight(direct_vm, FACTS_OK)
    with direct_vm.expect_revert("note has too many words"):
        sky.check_flight(DRONE, FLIGHT, " ".join(["fly"] * 81))


def test_check_flight_rejects_non_string_arguments(sky, direct_vm):
    register(sky)
    with direct_vm.expect_revert("must be strings"):
        sky.check_flight(DRONE, FLIGHT, 42)


# ---------------------------------------------------------------------------
# what lands in state for the non-open outcomes
# ---------------------------------------------------------------------------


def test_a_specific_flight_is_stored_with_sorted_reasons(sky, direct_vm):
    register(sky, drone_id="dr-3", drone_class="C3", weight_g=6000)
    record = check_flight(
        sky, direct_vm, flight_id="f-1", drone_id="dr-3", facts=FACTS_NEAR
    )
    assert record["category"] == "SPECIFIC"
    assert record["subcategory"] is None
    assert record["reasons"] == ["UNINVOLVED_PEOPLE_NEARBY"]
    assert record["requirements"] == [
        "OPERATIONAL_AUTHORISATION_OR_STS",
        "REMOTE_ID_EQUIPMENT",
    ]
    assert record["registration"] is True
    assert record["remote_id"] is True


def test_a_bvlos_flight_stores_the_specific_requirements(sky, direct_vm):
    register(sky)
    facts = dict(FACTS_OK, bvlos=True)
    record = check_flight(sky, direct_vm, facts=facts)
    assert record["category"] == "SPECIFIC"
    assert record["reasons"] == ["BVLOS"]
    assert record["bvlos"] is True


def test_a_certified_flight_is_stored(sky, direct_vm):
    register(sky, drone_id="dr-big", drone_class="PRIVATE", weight_g=25001)
    record = check_flight(sky, direct_vm, flight_id="f-1", drone_id="dr-big")
    assert record["category"] == "CERTIFIED"
    assert record["subcategory"] is None
    assert record["reasons"] == ["MTOM_ABOVE_25KG", "NO_OPEN_SUBCATEGORY"]
    assert record["requirements"] == ["CERTIFIED_CATEGORY_COMPLIANCE"]
    assert record["min_pilot_age"] == 16


def test_height_at_the_ceiling_stays_open(sky, direct_vm):
    register(sky)
    record = check_flight(sky, direct_vm, facts=dict(FACTS_OK, height_m=120))
    assert record["category"] == "OPEN"


def test_height_above_the_ceiling_stores_specific(sky, direct_vm):
    register(sky)
    record = check_flight(sky, direct_vm, facts=FACTS_CEILING)
    assert record["category"] == "SPECIFIC"
    assert record["reasons"] == ["HEIGHT_ABOVE_120M"]


def test_mocks_do_not_leak_between_flights(sky, direct_vm):
    register(sky)
    register(sky, drone_id="dr-3", drone_class="C3", weight_g=6000)
    check_flight(sky, direct_vm, flight_id="f-1", drone_id=DRONE, facts=FACTS_OK)
    other = check_flight(
        sky, direct_vm, flight_id="f-2", drone_id="dr-3", facts=FACTS_OK
    )
    assert other["subcategory"] == "A3"
    first = json.loads(sky.get_flight("f-1"))
    assert first["subcategory"] == "A1"
