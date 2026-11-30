# Slice 2, addendum for CR-1: collect a parcel at a pickup point

Handoff: [architecture-handoff-20260110.json](../design/architecture-handoff-20260110.json). Path from the example folder: `design/architecture-handoff-20260110.json`.

Slice plan: [slice-2.md](../design/slices/slice-2.md).

Owner words for CR-1: "Let a recipient collect the parcel at a pickup point when nobody is home."

## What changes in slice 2

- FR.04 Courier handheld app gains function F.3.3. After one failed delivery attempt the app diverts the parcel to the pickup point the recipient chose.
- The parcel database keeps the chosen pickup point on the parcel record.
- Pickup point network, decision DN.05: partner shops or own lockers. The decision network ranks own lockers first, 0.72 against 0.64 for partner shops, and the choice is still proposed.

## Requirements

- FR-0008: The system shall divert a parcel to the pickup point the recipient chose after one failed delivery attempt.
- NFR-010: The system shall send the pickup point the hold request for a diverted parcel within PICKUP_HOLD_MINUTES of the failed delivery attempt.
- NFR-011: The system shall store each collection record within COLLECTION_STORE_MINUTES of the report from the pickup point.

## Controls

| Failure mode | Test |
|---|---|
| FM.17 The parcel is diverted to the wrong pickup point. | Enter two pickup points for two recipients and check that each diverted parcel goes to the point its recipient chose. |
| FM.18 The hold request tells the pickup point the wrong collect-by date. | Give one pickup point a holding rule and check that the hold request carries the collect-by date that rule gives. |
| FM.19 A parcel is released at the pickup point to someone who is not the recipient. | Collect a parcel with a wrong code and check that it is refused. Collect it with the right code and check that the record names who collected. |

## Done when

- A parcel with one failed attempt is diverted to the recipient's chosen pickup point and no other.
- The courier handheld app shows the chosen pickup point on the parcel.
- The collection record that the pickup point sends is stored within 60 minutes of its report (COLLECTION_STORE_MINUTES).
