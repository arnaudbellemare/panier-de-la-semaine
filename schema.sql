-- D1 schema for /api/telemetry.  Apply once:
--   npx wrangler d1 create panier && npx wrangler d1 execute panier --remote --file schema.sql
CREATE TABLE IF NOT EXISTS plans (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,          -- ISO timestamp
  week TEXT,                 -- flyer week start (YYYY-MM-DD)
  source TEXT,               -- site | artifact | skill
  kind TEXT,                 -- basket (no-AI planner) | ai (Claude menu) | cart (added to cart)
  budget REAL, people INTEGER, stores TEXT, lang TEXT, total REAL,
  items TEXT,                -- JSON [{id, qty}]
  ip_hash TEXT, ua TEXT
);
CREATE INDEX IF NOT EXISTS plans_ts ON plans (ts);
CREATE INDEX IF NOT EXISTS plans_week ON plans (week);
CREATE TABLE IF NOT EXISTS plan_items (
  plan_id INTEGER NOT NULL REFERENCES plans (id),
  deal_id INTEGER, qty REAL, desc TEXT, store TEXT, cat TEXT
);
CREATE INDEX IF NOT EXISTS plan_items_plan ON plan_items (plan_id);
CREATE INDEX IF NOT EXISTS plan_items_deal ON plan_items (deal_id);
