-- Limits authenticator guesses. The count is stored per authenticator, so a new sign-in
-- challenge, another API pod, or a restart does not reset it.

ALTER TABLE user_mfa_factors
    ADD COLUMN IF NOT EXISTS failed_attempts SMALLINT NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS locked_until TIMESTAMPTZ NULL;
