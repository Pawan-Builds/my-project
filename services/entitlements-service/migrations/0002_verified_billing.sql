-- BYOC v0.21.0: Stripe billing state and idempotent signed webhook receipts.
-- Payment details are references only; card data remains with Stripe.
CREATE TABLE IF NOT EXISTS billing_subscriptions (
    org_id VARCHAR(128) PRIMARY KEY,
    stripe_customer_id VARCHAR(128),
    stripe_subscription_id VARCHAR(128) UNIQUE,
    plan_name VARCHAR(32) NOT NULL DEFAULT 'Free',
    status VARCHAR(32) NOT NULL DEFAULT 'free',
    current_period_end TIMESTAMPTZ,
    cancel_at_period_end BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_billing_subscriptions_stripe_customer_id
    ON billing_subscriptions (stripe_customer_id);
CREATE INDEX IF NOT EXISTS ix_billing_subscriptions_stripe_subscription_id
    ON billing_subscriptions (stripe_subscription_id);
CREATE TABLE IF NOT EXISTS billing_webhook_events (
    event_id VARCHAR(128) PRIMARY KEY,
    event_type VARCHAR(128) NOT NULL,
    payload_sha256 VARCHAR(64) NOT NULL,
    received_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    processed_at TIMESTAMPTZ
);
