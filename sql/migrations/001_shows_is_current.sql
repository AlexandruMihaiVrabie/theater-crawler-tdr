-- Stage 2: current repertoire vs archive flag (approved 2026-12-05).
-- Only for databases created before this change; sql/schema.sql already includes it.
ALTER TABLE shows
  ADD COLUMN is_current BOOLEAN NOT NULL DEFAULT FALSE AFTER premiere_date,
  ADD INDEX idx_shows_is_current (is_current);
