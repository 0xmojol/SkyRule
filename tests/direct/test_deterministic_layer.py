"""Deterministic layer: the frozen rule table and the decision matrix.

Every model answer here is mocked or bypassed, so what is under test is the
logic the contract owns: which drone profiles are accepted, which open
subcategories a class may use at a weight, how operation facts filter that
set, and how _decide produces OPEN / SPECIFIC / CERTIFIED with sorted
machine-readable reasons and requirements -- all through the public surface
(register_drone, simulate_flight, rule_card) exactly as deployed.
"""

import json

import pytest


@pytest.fixture()
def sky(direct_deploy):
    return direct_deploy("contracts/sky_rule.py")


def register(sky, drone_id="dr-1", drone_class="C0", weight_g=200, has_camera=False):
    return json.loads(
        sky.register_drone(drone_id, drone_class, weight_g, has_camera)
    )


def simulate(
    sky,
    drone_class="C0",
    weight_g=200,
    has_camera=False,
    people="NONE",
    over_assembly=False,
    urban=False,
    height_m=40,
    bvlos=False,
    drops=False,
):
    return json.loads(
        sky.simulate_flight(
            drone_class,
            weight_g,
            has_camera,
            people,
            over_assembly,
            urban,
            height_m,
            bvlos,
            drops,
        )
    )


CLASSES = ["C0", "C1", "C2", "C3", "C4", "TOY", "PRIVATE", "UNLABELED_LEGACY", "UNLABELED"]


# ---------------------------------------------------------------------------
# the frozen rule table, readable without any note
# ---------------------------------------------------------------------------


def test_every_class_has_a_rule_card(sky):
    seen = []
    for drone_class in CLASSES:
        card = json.loads(sky.rule_card(drone_class))
        assert card["drone_class"] == drone_class
        seen.append(card["drone_class"])
    assert sorted(seen) == sorted(CLASSES)


def test_labeled_cards_carry_fixed_subs_and_caps(sky):
    assert json.loads(sky.rule_card("C0"))["fixed_subs"] == ["A1", "A3"]
    assert json.loads(sky.rule_card("C0"))["max_g"] == 249
    assert json.loads(sky.rule_card("C2"))["fixed_subs"] == ["A2", "A3"]
    assert json.loads(sky.rule_card("C2"))["max_g"] == 4000
    assert json.loads(sky.rule_card("C3"))["fixed_subs"] == ["A3"]
    assert json.loads(sky.rule_card("C4"))["max_g"] == 25000
    assert json.loads(sky.rule_card("TOY"))["fixed_subs"] == ["A1"]
    assert json.loads(sky.rule_card("TOY"))["max_g"] == 250


def test_labeled_cards_pin_the_remote_id_duty(sky):
    for drone_class in ("C1", "C2", "C3", "C4"):
        assert json.loads(sky.rule_card(drone_class))["remote_id"] is True
    for drone_class in ("C0", "TOY", "PRIVATE", "UNLABELED_LEGACY", "UNLABELED"):
        assert json.loads(sky.rule_card(drone_class))["remote_id"] is False


def test_dynamic_cards_have_no_label_cap(sky):
    for drone_class in ("PRIVATE", "UNLABELED_LEGACY", "UNLABELED"):
        card = json.loads(sky.rule_card(drone_class))
        assert card["max_g"] is None
        assert card["dynamic"] is True
    assert json.loads(sky.rule_card("C0"))["dynamic"] is False


def test_an_unknown_class_has_no_rule_card(sky, direct_vm):
    with direct_vm.expect_revert("drone_class must be one of"):
        sky.rule_card("C9")


# ---------------------------------------------------------------------------
# registration: schema guards on the frozen profile
# ---------------------------------------------------------------------------


def test_a_profile_round_trips_through_registration_and_get_drone(sky):
    register(sky)
    stored = json.loads(sky.get_drone("dr-1"))
    assert stored["drone_id"] == "dr-1"
    assert stored["drone_class"] == "C0"
    assert stored["weight_g"] == 200
    assert stored["has_camera"] is False
    assert stored["drone_seq"] == "1"
    assert stored["registered_by"]


def test_registration_increments_the_drone_sequence(sky):
    register(sky, drone_id="dr-a")
    register(sky, drone_id="dr-b", drone_class="C3", weight_g=4000)
    stored = json.loads(sky.get_drone("dr-b"))
    assert stored["drone_seq"] == "2"
    assert json.loads(sky.get_counts()) == {"drones": 2, "flights": 0}


def test_registering_the_same_drone_id_twice_is_rejected(sky, direct_vm):
    register(sky)
    with direct_vm.expect_revert("drone_id already used"):
        register(sky)


def test_a_bad_drone_id_is_rejected(sky, direct_vm):
    for bad in ("", "DR-1", "dr 1", "dr_1", "a" * 41, "över"):
        with direct_vm.expect_revert("drone_id must match"):
            sky.register_drone(bad, "C0", 200, False)


def test_a_40_char_drone_id_is_accepted(sky):
    register(sky, drone_id="a" * 40)
    assert json.loads(sky.get_drone("a" * 40))["drone_class"] == "C0"


def test_an_unknown_class_is_rejected_at_registration(sky, direct_vm):
    with direct_vm.expect_revert("drone_class must be one of"):
        sky.register_drone("dr-1", "C9", 200, False)


def test_weight_bounds_are_enforced(sky, direct_vm):
    for bad in (0, -1, 50001):
        with direct_vm.expect_revert("weight_g must be between"):
            sky.register_drone("dr-1", "C0", bad, False)


def test_weight_must_be_an_integer_not_a_bool_or_string(sky, direct_vm):
    with direct_vm.expect_revert("weight_g must be an integer"):
        sky.register_drone("dr-1", "C0", True, False)
    with direct_vm.expect_revert("weight_g must be an integer"):
        sky.register_drone("dr-1", "C0", "200", False)


def test_camera_flag_must_be_a_real_boolean(sky, direct_vm):
    with direct_vm.expect_revert("has_camera must be a boolean"):
        sky.register_drone("dr-1", "C0", 200, 1)
    with direct_vm.expect_revert("has_camera must be a boolean"):
        sky.register_drone("dr-1", "C0", 200, "no")


def test_class_caps_are_enforced_at_registration(sky, direct_vm):
    cases = [("C0", 250), ("C1", 901), ("C2", 4001), ("C3", 25001), ("C4", 25001), ("TOY", 251)]
    for drone_class, weight in cases:
        with direct_vm.expect_revert("exceeds the class cap"):
            sky.register_drone("dr-1", drone_class, weight, False)


def test_the_class_cap_boundary_is_inclusive(sky):
    register(sky, drone_id="dr-c0", drone_class="C0", weight_g=249)
    register(sky, drone_id="dr-c1", drone_class="C1", weight_g=900)
    register(sky, drone_id="dr-c2", drone_class="C2", weight_g=4000)
    register(sky, drone_id="dr-toy", drone_class="TOY", weight_g=250)
    register(sky, drone_id="dr-c3", drone_class="C3", weight_g=25000)
    assert json.loads(sky.get_counts())["drones"] == 5


def test_dynamic_classes_accept_the_full_weight_range(sky):
    register(sky, drone_id="dr-p", drone_class="PRIVATE", weight_g=50000)
    register(sky, drone_id="dr-l", drone_class="UNLABELED_LEGACY", weight_g=25000)
    register(sky, drone_id="dr-u", drone_class="UNLABELED", weight_g=1)
    assert json.loads(sky.get_counts())["drones"] == 3


def test_a_missing_drone_is_not_readable(sky, direct_vm):
    with direct_vm.expect_revert("drone not found"):
        sky.get_drone("nope")


# ---------------------------------------------------------------------------
# the decision matrix through simulate_flight
# ---------------------------------------------------------------------------


def test_a_light_class_c_drone_in_an_empty_field_is_open_a1(sky):
    outcome = simulate(sky)["outcome"]
    assert outcome["category"] == "OPEN"
    assert outcome["subcategory"] == "A1"
    assert outcome["class_subs"] == ["A1", "A3"]
    assert outcome["eligible"] == ["A1", "A3"]
    assert outcome["reasons"] == []
    assert outcome["requirements"] == []
    assert outcome["registration"] is False
    assert outcome["remote_id"] is False
    assert outcome["min_pilot_age"] == 16


def test_a_camera_swallows_the_registration_exemption(sky):
    outcome = simulate(sky, has_camera=True)["outcome"]
    assert outcome["registration"] is True
    assert "OPERATOR_REGISTRATION" in outcome["requirements"]
    assert outcome["subcategory"] == "A1"


def test_the_250_gram_line_splits_registration(sky):
    under = simulate(sky, weight_g=249, has_camera=False)["outcome"]
    assert under["registration"] is False
    at = simulate(sky, weight_g=250, has_camera=False)["outcome"]
    assert at["registration"] is True


def test_a_c1_drone_always_needs_the_a1_a3_certificate(sky):
    outcome = simulate(sky, drone_class="C1", weight_g=900)["outcome"]
    assert outcome["category"] == "OPEN"
    assert outcome["subcategory"] == "A1"
    assert outcome["requirements"] == [
        "A1_A3_CERTIFICATE",
        "DIRECT_REMOTE_ID",
        "OPERATOR_REGISTRATION",
    ]


def test_a_c1_drone_may_still_fly_over_uninvolved_people(sky):
    outcome = simulate(sky, drone_class="C1", weight_g=900, people="OVER")["outcome"]
    assert outcome["category"] == "OPEN"
    assert outcome["subcategory"] == "A1"
    assert outcome["eligible"] == ["A1"]


def test_the_requirements_tiebreak_prefers_the_easy_subcategory(sky):
    # A2 costs an extra certificate, A3 does not: a C2 flight with nobody
    # around is reported as A3 even though A2 is technically eligible.
    outcome = simulate(sky, drone_class="C2", weight_g=4000)["outcome"]
    assert outcome["eligible"] == ["A2", "A3"]
    assert outcome["subcategory"] == "A3"
    assert outcome["requirements"] == [
        "A1_A3_CERTIFICATE",
        "DIRECT_REMOTE_ID",
        "OPERATOR_REGISTRATION",
    ]


def test_people_nearby_force_c2_into_a2(sky):
    outcome = simulate(sky, drone_class="C2", weight_g=4000, people="NEAR")["outcome"]
    assert outcome["category"] == "OPEN"
    assert outcome["subcategory"] == "A2"
    assert outcome["eligible"] == ["A2"]
    assert outcome["requirements"] == [
        "A1_A3_CERTIFICATE",
        "A2_CERTIFICATE",
        "DIRECT_REMOTE_ID",
        "LATERAL_30M_RULE",
        "OPERATOR_REGISTRATION",
    ]


def test_flying_over_uninvolved_people_leaves_c2_no_open_subcategory(sky):
    outcome = simulate(sky, drone_class="C2", weight_g=4000, people="OVER")["outcome"]
    assert outcome["category"] == "SPECIFIC"
    assert outcome["subcategory"] is None
    assert outcome["eligible"] == []
    assert outcome["reasons"] == ["FLIGHT_OVER_UNINVOLVED_PEOPLE"]


def test_a_c3_drone_far_from_everything_is_open_a3(sky):
    outcome = simulate(sky, drone_class="C3", weight_g=6000)["outcome"]
    assert outcome["category"] == "OPEN"
    assert outcome["subcategory"] == "A3"
    assert outcome["class_subs"] == ["A3"]


def test_people_nearby_kill_the_a3_only_class(sky):
    outcome = simulate(sky, drone_class="C3", weight_g=6000, people="NEAR")["outcome"]
    assert outcome["category"] == "SPECIFIC"
    assert outcome["reasons"] == ["UNINVOLVED_PEOPLE_NEARBY"]


def test_an_urban_operation_kills_the_a3_only_class(sky):
    outcome = simulate(sky, drone_class="C3", weight_g=6000, urban=True)["outcome"]
    assert outcome["category"] == "SPECIFIC"
    assert outcome["reasons"] == ["URBAN_AREA"]


def test_urban_and_nearby_causes_are_both_reported_sorted(sky):
    outcome = simulate(sky, drone_class="C3", weight_g=6000, people="NEAR", urban=True)["outcome"]
    assert outcome["reasons"] == ["UNINVOLVED_PEOPLE_NEARBY", "URBAN_AREA"]


def test_a1_survives_where_a3_dies(sky):
    outcome = simulate(sky, people="NEAR", urban=True)["outcome"]
    assert outcome["category"] == "OPEN"
    assert outcome["subcategory"] == "A1"
    assert outcome["eligible"] == ["A1"]
    assert outcome["class_subs"] == ["A1", "A3"]


def test_a_toy_needs_no_certificate_no_registration_and_no_age(sky):
    outcome = simulate(sky, drone_class="TOY", weight_g=250, has_camera=True)["outcome"]
    assert outcome["category"] == "OPEN"
    assert outcome["subcategory"] == "A1"
    assert outcome["requirements"] == []
    assert outcome["registration"] is False
    assert outcome["min_pilot_age"] == 0


def test_a_private_drone_up_to_250g_flies_like_c0(sky):
    outcome = simulate(sky, drone_class="PRIVATE", weight_g=150)["outcome"]
    assert outcome["category"] == "OPEN"
    assert outcome["subcategory"] == "A1"
    assert outcome["class_subs"] == ["A1", "A3"]
    assert outcome["requirements"] == []


def test_a_private_drone_above_250g_falls_to_a3(sky):
    outcome = simulate(sky, drone_class="PRIVATE", weight_g=500)["outcome"]
    assert outcome["category"] == "OPEN"
    assert outcome["subcategory"] == "A3"
    assert outcome["requirements"] == [
        "A1_A3_CERTIFICATE",
        "OPERATOR_REGISTRATION",
    ]


def test_a_private_drone_at_the_certified_line_is_still_a3(sky):
    outcome = simulate(sky, drone_class="PRIVATE", weight_g=25000)["outcome"]
    assert outcome["category"] == "OPEN"
    assert outcome["subcategory"] == "A3"


def test_a_private_drone_above_25kg_is_certified(sky):
    outcome = simulate(sky, drone_class="PRIVATE", weight_g=25001)["outcome"]
    assert outcome["category"] == "CERTIFIED"
    assert outcome["subcategory"] is None
    assert outcome["class_subs"] == []
    assert outcome["reasons"] == ["MTOM_ABOVE_25KG", "NO_OPEN_SUBCATEGORY"]
    assert outcome["requirements"] == ["CERTIFIED_CATEGORY_COMPLIANCE"]


def test_a_legacy_unlabeled_drone_gets_the_grandfathered_a3(sky):
    outcome = simulate(sky, drone_class="UNLABELED_LEGACY", weight_g=10000)["outcome"]
    assert outcome["category"] == "OPEN"
    assert outcome["subcategory"] == "A3"
    assert outcome["requirements"] == [
        "A1_A3_CERTIFICATE",
        "OPERATOR_REGISTRATION",
    ]


def test_an_unlabeled_new_drone_has_no_open_subcategory(sky):
    outcome = simulate(sky, drone_class="UNLABELED", weight_g=500)["outcome"]
    assert outcome["category"] == "SPECIFIC"
    assert outcome["class_subs"] == []
    assert outcome["reasons"] == ["NO_OPEN_SUBCATEGORY"]


def test_the_height_ceiling_is_120_meters(sky):
    inside = simulate(sky, height_m=120)["outcome"]
    assert inside["category"] == "OPEN"
    above = simulate(sky, height_m=121)["outcome"]
    assert above["category"] == "SPECIFIC"
    assert above["reasons"] == ["HEIGHT_ABOVE_120M"]
    assert above["remote_id"] is True
    assert above["registration"] is True


def test_bvlos_moves_the_flight_to_the_specific_category(sky):
    outcome = simulate(sky, bvlos=True)["outcome"]
    assert outcome["category"] == "SPECIFIC"
    assert outcome["reasons"] == ["BVLOS"]
    assert outcome["requirements"] == [
        "OPERATIONAL_AUTHORISATION_OR_STS",
        "REMOTE_ID_EQUIPMENT",
    ]


def test_dropping_material_moves_the_flight_to_the_specific_category(sky):
    outcome = simulate(sky, drops=True)["outcome"]
    assert outcome["category"] == "SPECIFIC"
    assert outcome["reasons"] == ["DROPS_PAYLOAD"]


def test_an_assembly_crowd_moves_the_flight_to_the_specific_category(sky):
    outcome = simulate(sky, people="OVER", over_assembly=True)["outcome"]
    assert outcome["category"] == "SPECIFIC"
    assert outcome["reasons"] == ["FLIGHT_OVER_ASSEMBLY"]


def test_specific_triggers_are_reported_sorted_together(sky):
    outcome = simulate(sky, bvlos=True, drops=True, height_m=200)["outcome"]
    assert outcome["category"] == "SPECIFIC"
    assert outcome["reasons"] == ["BVLOS", "DROPS_PAYLOAD", "HEIGHT_ABOVE_120M"]


def test_a_hard_trigger_plus_an_empty_class_reports_both_causes(sky):
    outcome = simulate(sky, drone_class="UNLABELED", weight_g=500, bvlos=True)["outcome"]
    assert outcome["category"] == "SPECIFIC"
    assert outcome["reasons"] == ["BVLOS", "NO_OPEN_SUBCATEGORY"]


def test_height_zero_is_a_valid_stated_height(sky):
    outcome = simulate(sky, height_m=0)["outcome"]
    assert outcome["category"] == "OPEN"


# ---------------------------------------------------------------------------
# simulate_flight input guards
# ---------------------------------------------------------------------------


def test_simulate_rejects_an_unknown_class(sky, direct_vm):
    with direct_vm.expect_revert("drone_class must be one of"):
        sky.simulate_flight("C9", 200, False, "NONE", False, False, 40, False, False)


def test_simulate_rejects_a_people_value_outside_the_closed_list(sky, direct_vm):
    with direct_vm.expect_revert("people must be NONE, NEAR or OVER"):
        sky.simulate_flight("C0", 200, False, "ALL", False, False, 40, False, False)


def test_simulate_accepts_the_people_value_in_any_case(sky):
    outcome = simulate(sky, people="none")["outcome"]
    assert outcome["subcategory"] == "A1"


def test_simulate_rejects_a_non_string_people(sky, direct_vm):
    with direct_vm.expect_revert("people must be a string"):
        sky.simulate_flight("C0", 200, False, 3, False, False, 40, False, False)


def test_simulate_rejects_height_out_of_bounds(sky, direct_vm):
    for bad in (-1, 10001):
        with direct_vm.expect_revert("height_m must be between"):
            sky.simulate_flight("C0", 200, False, "NONE", False, False, bad, False, False)


def test_simulate_rejects_a_boolean_height(sky, direct_vm):
    with direct_vm.expect_revert("height_m must be an integer"):
        sky.simulate_flight("C0", 200, False, "NONE", False, False, True, False, False)


def test_simulate_rejects_weight_out_of_bounds(sky, direct_vm):
    with direct_vm.expect_revert("weight_g must be between"):
        sky.simulate_flight("C0", 0, False, "NONE", False, False, 40, False, False)


def test_simulate_rejects_non_boolean_flags(sky, direct_vm):
    with direct_vm.expect_revert("over_assembly must be a boolean"):
        sky.simulate_flight("C0", 200, False, "OVER", 1, False, 40, False, False)
    with direct_vm.expect_revert("urban must be a boolean"):
        sky.simulate_flight("C0", 200, False, "NONE", False, "yes", 40, False, False)
    with direct_vm.expect_revert("bvlos must be a boolean"):
        sky.simulate_flight("C0", 200, False, "NONE", False, False, 40, 0, False)
    with direct_vm.expect_revert("drops must be a boolean"):
        sky.simulate_flight("C0", 200, False, "NONE", False, False, 40, False, None)


def test_simulate_rejects_an_assembly_without_people_underneath(sky, direct_vm):
    with direct_vm.expect_revert("over_assembly is only possible when people is OVER"):
        sky.simulate_flight("C0", 200, False, "NONE", True, False, 40, False, False)
    with direct_vm.expect_revert("over_assembly is only possible when people is OVER"):
        sky.simulate_flight("C0", 200, False, "NEAR", True, False, 40, False, False)


def test_simulate_accepts_an_assembly_over_people(sky):
    outcome = simulate(sky, people="OVER", over_assembly=True)["outcome"]
    assert outcome["reasons"] == ["FLIGHT_OVER_ASSEMBLY"]


# ---------------------------------------------------------------------------
# views
# ---------------------------------------------------------------------------


def test_a_missing_flight_is_not_readable(sky, direct_vm):
    with direct_vm.expect_revert("flight not found"):
        sky.get_flight("f-1")


def test_counts_start_empty_and_track_both_maps(sky):
    assert json.loads(sky.get_counts()) == {"drones": 0, "flights": 0}
    register(sky)
    register(sky, drone_id="dr-2", drone_class="C1", weight_g=800)
    assert json.loads(sky.get_counts()) == {"drones": 2, "flights": 0}
