-- BYOC v0.28.0: worker lease fencing and single active operation per stack.
-- This migration intentionally fails closed if the existing queue already has
-- multiple live operations against one stack. Operators must inspect those
-- jobs rather than silently cancelling or reordering customer infrastructure work.
BEGIN;

ALTER TABLE provisioning_jobs
    ADD COLUMN IF NOT EXISTS lease_generation BIGINT NOT NULL DEFAULT 0;

ALTER TABLE provisioning_jobs
    ADD COLUMN IF NOT EXISTS lease_heartbeat_at TIMESTAMPTZ NULL;

DO $$
DECLARE
    duplicate_stack_id VARCHAR(64);
    running_job_id VARCHAR(64);
BEGIN
    -- Stop the old worker generation before changing the lease contract. A
    -- worker that does not understand generation fencing must never straddle
    -- this migration, even if its current lease appears healthy.
    SELECT id
      INTO running_job_id
      FROM provisioning_jobs
     WHERE status = 'running'
     LIMIT 1;

    IF running_job_id IS NOT NULL THEN
        RAISE EXCEPTION
            'BYOC migration 0009 blocked: running provisioning job % exists. Pause provisioning API/worker mutations, let safe jobs finish, and reconcile uncertain applies before retrying.',
            running_job_id;
    END IF;

    SELECT stack_id
      INTO duplicate_stack_id
      FROM provisioning_jobs
     WHERE stack_id IS NOT NULL
       AND status IN ('queued', 'running')
     GROUP BY stack_id
    HAVING COUNT(*) > 1
     LIMIT 1;

    IF duplicate_stack_id IS NOT NULL THEN
        RAISE EXCEPTION
            'BYOC migration 0009 blocked: more than one queued/running job exists for stack %. Inspect provisioning_jobs and reconcile the stack before retrying.',
            duplicate_stack_id;
    END IF;
END $$;

CREATE UNIQUE INDEX IF NOT EXISTS uq_provisioning_job_active_stack
    ON provisioning_jobs (stack_id)
    WHERE stack_id IS NOT NULL
      AND status IN ('queued', 'running');

COMMIT;
