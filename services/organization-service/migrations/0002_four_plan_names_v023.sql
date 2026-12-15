-- BYOC v0.23.0: align persisted organization labels with the four public plans.
-- This migration changes labels only; it does not activate, extend, or grant paid access.
UPDATE organizations SET plan_name = 'Base' WHERE plan_name = 'Launch';
UPDATE organizations SET plan_name = 'Professional' WHERE plan_name = 'Growth';
UPDATE organizations SET plan_name = 'Enterprise' WHERE plan_name = 'Business';
ALTER TABLE organizations ALTER COLUMN plan_name SET DEFAULT 'Free';
