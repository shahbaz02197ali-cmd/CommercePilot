# CommercePilot — feature and database map

## Database entities
- users: identity, role, active state, verification flag
- subscriptions: plan, status, billing cycle, period, provider references
- products: master product catalogue, SKU, description, price, cost, stock
- connected_stores: marketplace/store connection records
- listings: channel-specific listing references and status
- customers: customer profile and marketing consent
- orders: channel order references, status and financial totals
- inventory_movements: stock adjustment ledger
- suppliers: supplier directory
- automations: event trigger, action and workflow config
- email_campaigns: campaign draft and status
- support_tickets: customer support queue
- payment_events: verified provider event records
- audit_logs: security and business activity trail

## Planned automation triggers
- product_viewed (only for consented/identifiable visitors on owned stores)
- add_to_cart
- checkout_started
- checkout_abandoned
- order_paid
- order_fulfilled
- order_delivered
- low_inventory
- customer_inactive
- product_back_in_stock

## Planned AI features
- conversational product planning
- sourced product research and competitor summaries
- listing title, bullet, description and SEO drafts
- image generation/editing through a selected provider
- campaign copy and social post drafts
- chatbot grounded in store policies/catalogue
- human approval before publish, send, refund or purchase actions

## Integration boundaries
Use official APIs and OAuth for marketplace/social integrations. Keep access tokens encrypted and scoped. Respect provider restrictions: marketplace customer data and messaging are limited, and visitor/cart event access varies by platform. Email marketing requires appropriate consent and unsubscribe handling.
