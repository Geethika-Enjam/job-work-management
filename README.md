# Job Work Management Backend API

A complete FastAPI + SQLite backend for subcontracted job-work orders. Records are append-only: dispatches and returns are never edited or deleted; corrections are represented by reversal entries linked to their original entry.

## Setup and execution

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
python seed.py
uvicorn app.main:app --reload
```

Open `/docs` for interactive OpenAPI documentation. Run tests with `pytest -q`.

## API

- `POST /orders` and `GET /orders` — create/list orders; list supports `status`, `subcontractor`, and `overdue` filters.
- `GET /orders/{id}` — current status, overdue flag, and reconciliation.
- `POST /orders/{id}/dispatches` — dispatch material with globally unique delivery challan.
- `POST /orders/{id}/returns` — record accepted, rejected, rework, and scrap quantities.
- `POST /orders/{id}/dispatches/{entry_id}/reversal` — reverse a dispatch.
- `POST /orders/{id}/returns/{entry_id}/reversal` — reverse a return.
- `POST /orders/{id}/dispatches/{entry_id}/adjustment` and `POST /orders/{id}/returns/{entry_id}/adjustment` — append signed adjustment entries linked to the original entry.
- `GET /orders/{id}/history` — complete append-only history and current reconciliation.
- `GET /subcontractors/summary` — aggregate order and quantity summary by subcontractor.

## Business rules and assumptions

Normal dispatch quantities are positive whole units. Dispatch adjustments are signed ledger entries and may be positive or negative, while the resulting net dispatched quantity must remain between zero and the ordered quantity. Total returned cannot exceed net dispatched. Reconciliation is `accepted + rejected + rework + scrap + pending = total dispatched`. A return transaction uses SQLite `BEGIN IMMEDIATE`, so concurrent requests serialize safely. An order is overdue when its due date is before today and it is not Closed. Statuses are derived from net ledger quantities: Open, Partially Dispatched, In Process, Partially Returned, or Closed.

## Role-based access control plan

Authentication and authorization are not implemented in this assignment. The planned roles are:

- **Admin** — manage orders and users.
- **Store/Dispatch staff** — record dispatches.
- **Quality staff** — record returns and quality quantities.
- **Manager** — approve reversals and adjustments, and view reports.

## Future improvements

Authentication/authorization, multi-item orders, batch/idempotency keys, pagination, audit-user identity, database migrations, and a production PostgreSQL deployment could be added.
