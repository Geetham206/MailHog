# CollectPro

A small debt-collection app: payments ledger, collections dashboard, dialer with a calling-window
policy, WhatsApp reminders, reports and agent productivity data. Business timezone: IST.

    pip install -r requirements-test.txt
    python -m seed.seed_db          # seed a local SQLite DB (COLLECTPRO_DATABASE_URL)
    uvicorn collectpro.api:app --port 8100
    pytest -q

Endpoints: `/health`, `/dashboard/collections?date=&team=`, `/dialer/can-call?agent_id=&customer_id=&at=`,
`/messaging/messages`, `/messaging/templates`, `/reports`, `/admin/config/{key}` (GET; PUT needs `X-Admin-Token`).
