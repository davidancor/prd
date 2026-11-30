# Slice 3: Bill

Handoff: [architecture-handoff-20260110.json](../architecture-handoff-20260110.json). Path from the example folder: `design/architecture-handoff-20260110.json`.

## Goal

Each delivered parcel is invoiced to its sender once.

## Forms to build

- FR.05 Billing service
- FR.06 Parcel database, with the invoice line table

## Requirements

- FR-0007: The system shall invoice the sender for each delivered parcel.
- NFR-006: The system shall keep the invoice lines in error below INVOICE_ERROR_PERCENT percent of all invoice lines.

## Controls

| Failure mode | Test |
|---|---|
| FM.07 The sender is invoiced twice for one parcel. | Run the invoice job twice and check that each delivered parcel appears on one invoice line. |
| FM.12 Billing receives proof of delivery for a parcel that was returned. | Return a parcel and check that no invoice line is built for it. |
| FM.16 The invoice is sent before the parcel is delivered. | Run the invoice job with an undelivered parcel and check that it is left out. |

## Done when

- Each delivered parcel appears on one invoice line.
- A returned or undelivered parcel never appears on an invoice.
