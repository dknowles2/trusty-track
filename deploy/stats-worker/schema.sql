-- Cloudflare D1 schema for Trusty Track anonymous usage statistics (#1540).
-- Client IP addresses are never stored.

CREATE TABLE IF NOT EXISTS snapshots (
  install_id TEXT PRIMARY KEY,
  updated_at TEXT NOT NULL,
  payload_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_snapshots_updated_at ON snapshots (updated_at);

CREATE TABLE IF NOT EXISTS aggregates (
  key TEXT PRIMARY KEY,
  updated_at TEXT NOT NULL,
  data_json TEXT NOT NULL
);
