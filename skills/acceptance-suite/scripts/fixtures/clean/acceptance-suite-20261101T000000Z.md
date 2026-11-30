# Acceptance suite, Larder

Built from the authored JSON file by `acceptance_suite.py build`. Edit the JSON and build again.

Counts: 5 test rows, 3 dispositions.

## Test rows

| ID | Cites | Level | Pass condition | Values |
|---|---|---|---|---|
| TR-1 | requirements FR-1 | TL-3 | A saved count reads back with the same item, amount and person. |  |
| TR-2 | requirements NFR-1 | TL-3 | A read of the stock of another bakery answers status 403. | status 403 from api-design /errors/0/http_status |
| TR-3 | requirements NFR-3 | TL-4 | The till saves counts for 30 minutes with the network down. | offline_minutes 30 from requirements NFR-3 numeric_target/value |
| TR-4 | requirements NFR-4 | TL-3 | The p95 time of a stock count read is at or under 800 ms. | read_ms 800 from requirements PAR-2 read_ms |
| TR-5 | interface-matrix IF-1 | TL-2 | A parsed price list reaches the stock service with every line. |  |

## Dispositions

| ID | Cites | Reason |
|---|---|---|
| TD-2 | requirements FR-2 | Flow TF-2 of the test strategy proves the refusal end to end. A row would repeat the flow. |
| TD-3 | requirements NFR-2 | Gates TG-1 and TG-2 of the test strategy run the lint rules of the coding guidelines that hold it. |
| TD-4 | interface-matrix EXT-1 | The supplier sends the list from outside the system. Flow TF-2 of the test strategy reads the file it sends. |
