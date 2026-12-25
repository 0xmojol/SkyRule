# SkyRule

A reusable GenLayer Intelligent Contract that classifies a planned drone
flight against the EU open-category rules: the drone's regulatory identity
is registered as data under a strict schema, the model only reports which
operation facts the flight note states, and every category decision is
integer and table logic a validator can reproduce exactly.

The primitive answers one question builders keep re-implementing badly:
*"given this drone and this flight description, which EU open-category
subcategory applies (A1 / A2 / A3), and if none does, why not?"* SkyRule
returns a machine-readable decision — `OPEN` with the easiest-to-fly
eligible subcategory, `SPECIFIC` with sorted reasons, or `CERTIFIED` above
the 25 kg MTOM line — plus the exact requirement set (operator
registration, certificates, remote ID) that follows from it.

## What the model does and what the code does

| Step | Owner | Detail |
| --- | --- | --- |
| Drone identity | caller + schema | `register_drone` freezes a closed class label (`C0`–`C4`, `TOY`, `PRIVATE`, `UNLABELED_LEGACY`, `UNLABELED`), a whole-gram weight and a camera flag. The C-label is printed on the airframe; nothing here needs a model. |
| Operation facts | model only | From a flight note the model reports a closed 6-fact form: `people` (`NONE`/`NEAR`/`OVER`), `over_assembly`, `urban`, `height_m`, `bvlos`, `drops`. |
| Subcategory eligibility | code | `_subs_for` maps class + weight to the eligible open subcategories. The model cannot move a boundary. |
| The decision | code only | `_decide` filters the eligible set by the facts (people proximity, urban area) and the hard triggers (BVLOS, payload drop, height above 120 m, assembly), then reports category, subcategory, sorted reasons and the requirement list. |
| Weight above 25 kg | code | Any operation above `CERTIFIED_WEIGHT_G` lands in `CERTIFIED` — the open category is out of scope by law, not by judgment. |

The model never chooses a category, never invents a class, and never sees
the rule table; it cannot drift a boundary because it never computes one.

## Frozen rule table (educational snapshot)

| Class | Open subcategories | Weight cap (g) | Direct remote ID |
| --- | --- | --- | --- |
| C0 | A1, A3 | 249 | no |
| C1 | A1, A3 | 900 | yes |
| C2 | A2, A3 | 4000 | yes |
| C3 | A3 | 25000 | yes |
| C4 | A3 | 25000 | yes |
| TOY | A1 | 250 | no |
| PRIVATE | ≤250 g: A1, A3 · ≤25000 g: A3 | — | no |
| UNLABELED_LEGACY | ≤25000 g: A3 | — | no |
| UNLABELED | none | — | no |

Frozen from Regulations (EU) 2019/945 and 2019/947 plus EASA's published
guidance, as an integer-only teaching table ("less than 250 g" becomes the
inclusive cap 249). Labeled classes enforce the cap at registration;
unlabeled rows compute eligibility from the weight.

## The decision record

`check_flight` stores (and `simulate_flight` dry-runs) one canonical JSON
record. Two validators must derive it identically:

| Field | Meaning |
| --- | --- |
| `category` | `OPEN`, `SPECIFIC` or `CERTIFIED` |
| `subcategory` | `A1`, `A2`, `A3`, or `null` outside the open category |
| `class_subs` | what the class could use at its weight, sorted |
| `eligible` | what survives the operation facts, sorted |
| `reasons` | sorted machine-readable causes for `SPECIFIC`/`CERTIFIED` (`BVLOS`, `DROPS_PAYLOAD`, `HEIGHT_ABOVE_120M`, `FLIGHT_OVER_ASSEMBLY`, `FLIGHT_OVER_UNINVOLVED_PEOPLE`, `UNINVOLVED_PEOPLE_NEARBY`, `URBAN_AREA`, `NO_OPEN_SUBCATEGORY`, `MTOM_ABOVE_25KG`) |
| `requirements` | sorted duty list (`A1_A3_CERTIFICATE`, `A2_CERTIFICATE`, `LATERAL_30M_RULE`, `OPERATOR_REGISTRATION`, `DIRECT_REMOTE_ID`, `OPERATIONAL_AUTHORISATION_OR_STS`, `REMOTE_ID_EQUIPMENT`, `CERTIFIED_CATEGORY_COMPLIANCE`) |
| `registration`, `remote_id`, `min_pilot_age` | derived duties, integer and boolean |

Tie-break: among eligible subcategories the contract reports the one with
the smallest requirement set; ties resolve toward the greater people-
proximity privilege (A1 before A2 before A3). A C2 in an empty field is
therefore reported as A3 — A2 costs an extra certificate and buys nothing
when nobody is around.

## Consensus design

`check_flight` runs one `run_nondet_unsafe` round with a custom leader and
validator:

1. Deterministic guards run first and raise before any nondeterministic
   work: id shapes, known drone, note bounds, flight-id uniqueness.
2. Storage is snapshotted into locals before the nondet block; every raise
   precedes the single storage write, so an abort leaves no half-record and
   does not move `flight_seq`.
3. The leader reads the note and proposes `{"flight", "drone", "facts"}` as
   canonical JSON; `facts` is `null` when the note yields no usable form.
4. The validator checks the flight and drone bindings, re-reads the leader
   facts through the same strict schema, then reads the note **itself** and
   compares the full `_decide` record it derives with the leader's — field
   by field, not a shape check. A fact difference that crosses a boundary
   changes the record and is refused; a difference that crosses nothing
   does not stall agreement.
5. `people = "ALL"`, a stringified boolean, a height outside 0–10000, an
   extra key, or the inconsistent pair *over an assembly but over no
   people* are all schema refusals — a leader proposing them cannot be
   accepted by an honest validator.
6. Only the accepted result is written. A note the model cannot read
   aborts the transaction: nothing stored, no sequence bump.

`register_drone` is deliberately model-free: the class label is a physical
fact printed on the airframe, so registration is plain validated data
entry with schema guards (id shape, class enum, integer weight, real
booleans, class caps).

## Tests

- `tests/direct/test_deterministic_layer.py` — the frozen rule table, the
  class caps (including the 249/250 and 25000/25001 boundaries), the full
  decision matrix through `simulate_flight`, and every input guard.
- `tests/direct/test_consensus_layer.py` — agreement on honest, reordered
  and stringified readings; refusal of foreign bindings, forged facts and
  outcome-flipping readings; abort semantics (no state, no sequence bump).
- `tests/integration/test_deploy.py` — deploy-only check on a 5-validator
  GLSim (`FINALIZED`, execution `SUCCESS`, 5/5 agree).

## Verification

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
genvm-lint check contracts/sky_rule.py
python -m pytest tests/direct -q
# integration (optional):
glsim --host 0.0.0.0 --port 4000 --validators 5 &
gltest tests/integration -v -s
```

Current status on this machine (2026-12-25): `genvm-lint` → lint +
validation passed, 7 methods (5 view, 2 write); `pytest tests/direct` →
**94 passed** (57 deterministic, 37 consensus); deploy on a local
5-validator network (GLSim) → `FINALIZED`, execution `SUCCESS`, 5/5
validators `agree`. The GLSim address is local-only and is not evidence;
the Studionet deployment below is.

If the direct tests cannot download the GenVM bundle (the release asset
was renamed upstream), seed the cache once:

```bash
mkdir -p ~/.cache/gltest-direct
curl -L -o ~/.cache/gltest-direct/genvm-universal-v0.3.0-rc7.tar.xz \
  https://github.com/genlayerlabs/genvm/releases/download/v0.3.0-rc7/genvm-runners-all.tar.xz
```

GLSim 0.29.2 caches the calldata proxy class, so a second deploy of the
same code within one simulator session fails on a class-cache quirk of its
own (it caches the proxy instead of the contract class). Restart `glsim`
between integration runs.

## Methods

| Method | Kind | What it does |
| --- | --- | --- |
| `register_drone(drone_id, drone_class, weight_g, has_camera)` | write | Freeze a drone profile under the strict schema. |
| `check_flight(drone_id, flight_id, note)` | write | Consensus round: read the note, derive and store the decision record. |
| `simulate_flight(drone_class, weight_g, has_camera, people, over_assembly, urban, height_m, bvlos, drops)` | view | Dry run of `_decide` with caller-supplied facts. No model, no write. |
| `get_drone(drone_id)` / `get_flight(flight_id)` | view | Read back one stored record. |
| `rule_card(drone_class)` | view | The frozen rule row for one class. |
| `get_counts()` | view | Drones and flights stored. |

## Deployed evidence (Studionet)

Deployed from GenLayer Studio on 25 Dec 2026. Contract address:
`0x8de9E2Ab2044Ae30C932912C4205112e12EA2a98` (explorer:
https://explorer-studio.genlayer.com/address/0x8de9E2Ab2044Ae30C932912C4205112e12EA2a98).
The deployed code was read back from the chain (`gen_getContractCode`) and
matches `contracts/sky_rule.py` after normalizing only line endings and the
final newline (Studio stores CRLF and drops the trailing newline).

Every write finalized with consensus `Accepted` on 5 validators; both
consensus rounds show the leader's extracted fact form under **Equivalence
Principle Outputs** in the explorer.

| Step | Method | Transaction | Result |
| --- | --- | --- | --- |
| Deploy | constructor | [`0x453202f3…d9fb0a`](https://explorer-studio.genlayer.com/tx/0x453202f382002f5c5e8ea32c5a17a4f0c6c90f3ef67fd664a62c2a89fbd9fb0a) | FINALIZED · Accepted · 5 |
| Register C0 (dr-1, 200 g) | `register_drone` | [`0xf4f75268…72b1cc`](https://explorer-studio.genlayer.com/tx/0xf4f75268efa0d1bab8f5e448b705f4482392f32ae6f5576da880e48bea72b1cc) | `drone_seq: 1` |
| Empty-field flight | `check_flight` | [`0x76bdbad4…65fae`](https://explorer-studio.genlayer.com/tx/0x76bdbad4d553854559e4afbd1712601245d1baf06edcb04afd3d661797165fae) | OPEN · A1 · requirements `[]` · no registration |
| Register C3 (dr-2, 6000 g) | `register_drone` | [`0x4d7103fd…46671`](https://explorer-studio.genlayer.com/tx/0x4d7103fd75645e7ed1a220d7c28033f20d145c5fa3be7413c47954ce71746671) | `drone_seq: 2` |
| Flight near hikers | `check_flight` | [`0x5e09a499…b59e1`](https://explorer-studio.genlayer.com/tx/0x5e09a499456b5361165328fab14d5d74289b2790b5a0a467fb86fbc73e7b59e1) | SPECIFIC · reasons `["UNINVOLVED_PEOPLE_NEARBY"]` · auth + remote ID |

The two flights exercise both branches of the decision matrix on the live
network: a C0 over an empty field stays in the open category (A1, no
requirements beyond the manual), while a C3 with uninvolved people nearby
leaves the open category with machine-readable reasons and the specific-
category duty list.

## Limitation

The rule table is an educational snapshot of Regulations (EU) 2019/945 and
2019/947 plus EASA guidance, frozen on 2026-12-21; it is not legal advice,
not an operational approval, and not a national geo-zone map. Height is
the only dimensional fact (whole meters, AGL); there is no notion of
time, weather, NAA-specific zones, or certificate validity. In the
`SPECIFIC` and `CERTIFIED` categories the contract stops at pointing to
the authorisation path — the substance of an operational approval is
outside an on-chain primitive by design.
