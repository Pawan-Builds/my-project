-- BYOC v0.23.0: replace Stripe checkout with Razorpay + direct NEFT/RTGS billing.
-- Existing subscription history is preserved. Only legacy plan labels are renamed.
-- Event ids are prefixed with "razorpay:"; reserve sufficient space for the provider id.
ALTER TABLE billing_webhook_events ALTER COLUMN event_id TYPE VARCHAR(160);
ALTER TABLE billing_subscriptions ADD COLUMN IF NOT EXISTS current_period_start TIMESTAMPTZ;
ALTER TABLE billing_subscriptions ADD COLUMN IF NOT EXISTS billing_period VARCHAR(16);
ALTER TABLE billing_subscriptions ADD COLUMN IF NOT EXISTS payment_provider VARCHAR(24) NOT NULL DEFAULT 'legacy';
ALTER TABLE billing_subscriptions ADD COLUMN IF NOT EXISTS payment_method VARCHAR(24);
ALTER TABLE billing_subscriptions ADD COLUMN IF NOT EXISTS last_order_id VARCHAR(36);

UPDATE organization_entitlements SET plan_name = 'Base' WHERE plan_name = 'Launch';
UPDATE organization_entitlements SET plan_name = 'Professional' WHERE plan_name = 'Growth';
UPDATE organization_entitlements SET plan_name = 'Enterprise' WHERE plan_name = 'Business';
UPDATE billing_subscriptions SET plan_name = 'Base' WHERE plan_name = 'Launch';
UPDATE billing_subscriptions SET plan_name = 'Professional' WHERE plan_name = 'Growth';
UPDATE billing_subscriptions SET plan_name = 'Enterprise' WHERE plan_name = 'Business';

CREATE TABLE IF NOT EXISTS billing_orders (
    id VARCHAR(36) PRIMARY KEY,
    org_id VARCHAR(128) NOT NULL,
    plan_name VARCHAR(32) NOT NULL CHECK (plan_name IN ('Base', 'Professional', 'Enterprise')),
    billing_period VARCHAR(16) NOT NULL CHECK (billing_period IN ('yearly', 'monthly')),
    period_months INTEGER NOT NULL CHECK (period_months IN (1, 12)),
    payment_method VARCHAR(24) NOT NULL CHECK (payment_method IN ('razorpay', 'bank_transfer')),
    provider VARCHAR(24) NOT NULL,
    currency VARCHAR(3) NOT NULL DEFAULT 'INR',
    taxable_amount_paise INTEGER NOT NULL CHECK (taxable_amount_paise > 0),
    gst_rate_percent INTEGER NOT NULL DEFAULT 18 CHECK (gst_rate_percent = 18),
    cgst_paise INTEGER NOT NULL DEFAULT 0,
    sgst_paise INTEGER NOT NULL DEFAULT 0,
    igst_paise INTEGER NOT NULL DEFAULT 0,
    gst_amount_paise INTEGER NOT NULL,
    total_amount_paise INTEGER NOT NULL,
    status VARCHAR(32) NOT NULL,
    idempotency_key VARCHAR(255) NOT NULL,
    razorpay_order_id VARCHAR(128) UNIQUE,
    razorpay_payment_id VARCHAR(128) UNIQUE,
    bank_transfer_reference VARCHAR(64) UNIQUE,
    bank_transfer_utr VARCHAR(64) UNIQUE,
    bank_transfer_at TIMESTAMPTZ,
    billing_address JSONB NOT NULL DEFAULT '{}'::jsonb,
    seller_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
    period_start TIMESTAMPTZ,
    period_end TIMESTAMPTZ,
    paid_at TIMESTAMPTZ,
    invoice_number VARCHAR(32) UNIQUE,
    failure_reason VARCHAR(255),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_billing_orders_org_idempotency UNIQUE (org_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS ix_billing_orders_org_created ON billing_orders (org_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_billing_orders_status_created ON billing_orders (status, created_at);
CREATE INDEX IF NOT EXISTS ix_billing_orders_razorpay_order ON billing_orders (razorpay_order_id);
-- Enforce at most one unresolved checkout per organization even across concurrent requests.
CREATE UNIQUE INDEX IF NOT EXISTS uq_billing_orders_one_open_per_org
    ON billing_orders (org_id)
    WHERE status IN ('creating','provider_unknown','created','payment_failed','awaiting_transfer','pending_verification');

CREATE TABLE IF NOT EXISTS billing_invoice_sequences (
    financial_year VARCHAR(7) PRIMARY KEY,
    next_number INTEGER NOT NULL CHECK (next_number > 0)
);

CREATE TABLE IF NOT EXISTS billing_invoices (
    id VARCHAR(36) PRIMARY KEY,
    invoice_number VARCHAR(32) NOT NULL UNIQUE,
    org_id VARCHAR(128) NOT NULL,
    billing_order_id VARCHAR(36) NOT NULL UNIQUE REFERENCES billing_orders(id),
    issued_at TIMESTAMPTZ NOT NULL,
    invoice_data JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_billing_invoices_org_issued ON billing_invoices (org_id, issued_at DESC);

CREATE TABLE IF NOT EXISTS billing_payment_audit (
    id VARCHAR(36) PRIMARY KEY,
    billing_order_id VARCHAR(36) NOT NULL REFERENCES billing_orders(id),
    actor VARCHAR(128) NOT NULL,
    action VARCHAR(64) NOT NULL,
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_billing_payment_audit_order ON billing_payment_audit (billing_order_id, created_at);

COMMENT ON TABLE billing_orders IS 'Server-priced BYOC checkout orders. Amounts are stored in paise; no client-supplied amount is trusted.';
COMMENT ON TABLE billing_invoices IS 'Immutable payment/advance-receipt snapshots generated only after captured Razorpay payment or operator-reconciled bank credit.';
COMMENT ON TABLE billing_payment_audit IS 'Audit trail for manual bank-transfer reconciliation and payment activation.';
