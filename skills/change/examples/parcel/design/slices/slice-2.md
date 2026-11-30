# Slice 2: Sort and deliver

Handoff: [architecture-handoff-20260110.json](../architecture-handoff-20260110.json). Path from the example folder: `design/architecture-handoff-20260110.json`.

## Goal

Each labelled parcel is sorted to its route, delivered and proved. A damaged parcel stays at the depot.

## Forms to build

- FR.03 Sort belt with scanner
- FR.04 Courier handheld app
- FR.06 Parcel database, with the route and proof of delivery tables

## Requirements

- FR-0003: The system shall assign each labelled parcel to a delivery route.
- FR-0004: The system shall hold each parcel that a depot worker marks as damaged.
- FR-0005: The system shall send the recipient a delivery notice with a time window.
- FR-0006: The system shall record the signature, time and place of each delivery.
- NFR-001: The system shall send the delivery notice within NOTICE_LEAD_MINUTES of route assignment.
- NFR-002: The system shall store proof of delivery within PROOF_STORE_SECONDS of the signature.
- NFR-005: The system shall delete each stored signature SIGNATURE_RETENTION_DAYS days after delivery.
- NFR-007: The system shall make each labelled parcel visible to the sort belt within SORT_VISIBLE_SECONDS of its label print.
- NFR-008: The system shall list each routed parcel on its courier's handheld within ROUTE_LIST_MINUTES of route assignment.
- NFR-009: The system shall tell the sender about a returned parcel within RETURN_NOTICE_HOURS hours of the return.

## Controls

| Failure mode | Test |
|---|---|
| FM.03 A parcel is routed to the wrong depot zone. | Plan a day with parcels for two zones and check that each parcel lands on the route the plan gives its address. |
| FM.04 A damaged parcel is released for delivery. | Mark a parcel damaged and check that the belt moves it to the hold shelf and no route lists it. |
| FM.05 The driver marks a parcel delivered at the wrong address. | Mark a parcel delivered more than 100 metres from its address and check that the app asks for a reason. |
| FM.06 Proof of delivery is saved against the wrong parcel. | Take two signatures in a row and check that each proof of delivery carries the parcel it was taken for. |
| FM.08 Sort receives a labelled parcel whose address check has not finished. | Scan a parcel whose address check is open and check that the belt holds it. |
| FM.10 Deliver receives a route for a parcel that is not on the van. | Build a route with a parcel that was not scanned onto the van and check that the app flags it. |
| FM.11 A failed delivery is re-routed to the same closed address. | Record a failed delivery and check that the next route does not repeat the address for the same day. |
| FM.14 The delivery notice goes to a previous recipient's phone number. | Change the phone number of an address and check that the notice goes to the new number. |
| FM.15 A signature is accepted from someone who is not the recipient. | Take a signature and check that the app also records the name of the person who signed. |

## Done when

- Every scanned parcel lands on the route that the daily route plan gives its address.
- The recipient gets the delivery notice within 5 minutes of route assignment (NOTICE_LEAD_MINUTES).
- The signature, time and place are stored within 10 seconds of the signature (PROOF_STORE_SECONDS).
