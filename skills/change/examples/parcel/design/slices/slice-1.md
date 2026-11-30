# Slice 1: Accept and label

Handoff: [architecture-handoff-20260110.json](../architecture-handoff-20260110.json). Path from the example folder: `design/architecture-handoff-20260110.json`.

## Goal

The depot worker takes a parcel in. The address is checked against the city register and the station prints the label.

## Forms to build

- FR.01 Label printer station
- FR.02 Address checking service
- FR.06 Parcel database, with the parcel, sender and address tables

## Requirements

- FR-0001: The system shall print a label for each accepted parcel.
- FR-0002: The system shall check each delivery address against the city address register.
- NFR-003: The system shall be available AVAILABILITY_TARGET_PERCENT percent of depot hours.
- NFR-004: The system shall handle PARCELS_PER_DAY parcels each day from BUSINESS_SENDERS business senders, with DEPOT_COUNT depot in service.

NFR-003 and NFR-004 apply to every slice. They are built here first.

## Controls

| Failure mode | Test |
|---|---|
| FM.01 The label is printed with another parcel's tracking code. | Print two labels in a row and check that each carries the tracking code of its own parcel. |
| FM.02 The address check accepts an address with no street number. | Submit an address with no street number and check that the service rejects it. |
| FM.09 A rejected address never returns to intake. | Reject an address and check that the parcel shows on the intake list with the reason. |
| FM.13 The sender's address is stored against another sender's account. | Create two senders with the same street and check that each parcel keeps its own sender account. |

## Done when

- A parcel entered at the station gets a label with its own tracking code.
- An address with no street number is rejected and the parcel returns to intake with the reason.
- The station accepts parcels at the pilot load of 300 a day (PARCELS_PER_DAY).
