The SQLAlchemy models in `backend/app/models.py` create the initial relational schema automatically for local development.

Tables included:
- users
- subscriptions
- products
- connected_stores
- listings
- customers
- orders
- inventory_movements
- suppliers
- automations
- email_campaigns
- support_tickets
- payment_events
- audit_logs

For production, add Alembic migrations, stronger constraints, indexes, tenant-isolation tests, retention rules and encrypted secret/token storage. Never store raw passwords, API secrets or marketplace access tokens in plaintext.
