# Interface contract (UC01)

Counts: routes=2, schemas=4, principals=2, standin_endpoints=0, event_types=0, ui_hook_pages=0

## Routes

| Operation | Method | Path | Success | Errors | Existing |
|---|---|---|---|---|---|
| `API.001` | `POST` | `/v1/parcels` | 201 | 400, 401, 403, 409 | no |
| `API.002` | `GET` | `/v1/parcels` | 200 | 401, 403 | no |

## Schemas

### `API.001.request`

- strict: `true`
- required: sender_id, address, weight_kg, request_id
- nullable: none

| Field | Type |
|---|---|
| `sender_id` | `string` |
| `address` | `string` |
| `weight_kg` | `number` |
| `label_requested` | `string` |
| `request_id` | `string` |

### `API.001.response.201`

- strict: `unset`
- required: id, address, weight_kg
- nullable: none

| Field | Type |
|---|---|
| `id` | `string` |
| `address` | `string` |
| `weight_kg` | `number` |
| `label_requested` | `string` |

### `API.001.response.200`

- strict: `unset`
- required: id, address, weight_kg
- nullable: none

| Field | Type |
|---|---|
| `id` | `string` |
| `address` | `string` |
| `weight_kg` | `number` |
| `label_requested` | `string` |

### `API.002.response.200`

- strict: `unset`
- required: parcel_id, label_code, address_checked
- nullable: none

| Field | Type |
|---|---|
| `parcel_id` | `string` |
| `label_code` | `string` |
| `address_checked` | `string` |

## Grants and stand-ins

| Principal | Operations | Admission |
|---|---|---|
| `client:sender` | `API.001` | `sender_account` |
| `service:sort` | `API.002` | `depot_service` |

Event types: none

## UI hooks

None.
