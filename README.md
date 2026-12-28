# CommercePilot — Full-stack development baseline

CommercePilot is a multi-tenant e-commerce operations SaaS starter with a working local API, database-backed accounts/products/subscriptions, demo data, and a Next.js dashboard shell.

## Commercial plans (monthly)
- Free: 1 lifetime free product listing
- Starter: $25/month — 3 active listings
- Growth: $75/month — 8 active listings
- Professional: $150/month — 20 active listings
- Business: $200/month — 25 active listings
- Enterprise: $300/month — 40 active listings

The backend enforces active listing limits. Paid plans are **not** activated by a frontend click: a verified payment webhook/on-chain confirmation must be implemented for the chosen provider before production.

## Run locally

### Backend
```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```
API: http://127.0.0.1:8000  
Swagger docs: http://127.0.0.1:8000/docs

Run the backend regression tests from `backend/` with `python -m unittest discover -s tests -v`.

Demo login is created automatically on first run:
- Email: `demo@commercepilot.local`
- Password: `DemoPass123!`

Change these credentials before sharing any environment. Demo workspace data is sample-only.

### Frontend
```bash
cd frontend
npm install
# optionally set NEXT_PUBLIC_API_URL=http://127.0.0.1:8000
npm run dev
```
Open http://localhost:3000

### Docker PostgreSQL (optional)
From the project root:
```bash
docker compose up -d db
```
Then set `DATABASE_URL=postgresql+psycopg://commercepilot:change_me@localhost:5432/commercepilot` in `backend/.env`.
Install `psycopg[binary]` if using PostgreSQL.

## What works in this baseline
- Account registration and login API using password hashing and signed bearer tokens
- Current-user endpoint
- Database-backed product create/list/update/archive
- Server-side listing entitlement enforcement
- Subscription plan catalogue and current subscription endpoint
- Demo dashboard endpoint
- Database tables for stores, products, listings, orders, inventory, suppliers, customers, marketing, automation, support, AI jobs, payments and audit events
- Responsive Next.js dashboard shell and plan display

## Not yet live / requires provider setup
- Amazon SP-API, eBay Sell APIs, Shopify Admin API, WooCommerce and Etsy connections
- Social publishing APIs (Meta, TikTok, X, Pinterest, YouTube)
- Payment gateway and USDT payment verification
- Production email delivery and inbound support mailbox
- AI text/image provider
- Visitor identification and abandoned-cart event tracking
- Background job queue, webhook retries and marketplace sync engine
- Android APK build and device QA

These integrations require developer accounts, credentials, review/approval where applicable, provider-specific permissions, and production testing. The scaffold deliberately does not fake live integrations or payments.

## Security before production
- Replace `SECRET_KEY`, demo credentials and CORS settings.
- Production startup rejects a missing/default or shorter-than-32-character `SECRET_KEY`.
- Use HTTPS and managed secrets.
- Use PostgreSQL, migrations, backups and monitoring.
- Add rate limiting, MFA, email verification and password reset.
- Encrypt marketplace OAuth tokens at rest and request minimum scopes.
- Verify all payment webhooks and transaction confirmations server-side.
- Add tenant-isolation tests and a security review.
- Apply consent, unsubscribe, retention and privacy controls to customer tracking/email.

## Hosted deployment (Render Blueprint)

A low-cost Render Blueprint is included in `render.yaml`. To deploy it:
1. Create or sign in to a Render account.
2. Connect the GitHub repository `shahbaz02197ali-cmd/CommercePilot`.
3. In Render, create a new Blueprint and select this repository.
4. Review the services and database in `render.yaml`, then approve creation.
5. Wait for the API health check and frontend build to complete.
6. Confirm the frontend's `NEXT_PUBLIC_API_URL` points to the deployed API and that the API CORS origin matches the frontend URL.

The Blueprint requests free-tier resources where available. Free database plans may have lifecycle/availability limits and are not recommended for production customer data. Check the provider's current pricing and backup policy before launch.

## Current implementation status
Seller account authentication, product catalogue, listing limits, stores overview, customers, manual orders, stock adjustments, suppliers, campaign drafts, automation definitions and support tickets have database-backed API routes and workspace screens. Automated campaign delivery, automation execution, AI provider calls, payment checkout/webhooks and marketplace OAuth/sync are not enabled until their provider accounts, credentials and production verification are completed. The UI labels these features as pending rather than pretending they are connected.

A GitHub Actions workflow is included at `.github/workflows/ci.yml` for backend syntax checks and a frontend production build. A successful workflow run must be confirmed in the repository's Actions tab before considering the build verified.
