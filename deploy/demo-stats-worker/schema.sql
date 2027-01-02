-- Cloudflare D1 schema for Trusty Track public demo usage statistics.
-- Completely separate from real-install stats (`trusty-track-stats`).
-- Client IP addresses, user IDs, and session IDs are never stored.

CREATE TABLE IF NOT EXISTS daily_counts (
  day TEXT NOT NULL,
  category TEXT NOT NULL,
  metric TEXT NOT NULL,
  count INTEGER NOT NULL,
  PRIMARY KEY (day, category, metric)
);
