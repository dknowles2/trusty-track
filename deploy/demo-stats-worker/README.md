# Trusty Track Demo Stats Worker (`demo-stats.trusty-track.com`)

Separate Cloudflare Worker + D1 collector and dashboard for anonymous usage
statistics from `demo.trusty-track.com`. Completely isolated from real-install
statistics (`stats.trusty-track.com`).

## Endpoints

| Route | Method | Description |
| --- | --- | --- |
| `/` | `GET` | Self-contained public demo statistics dashboard. |
| `/data.json` | `GET` | Aggregated 90-day daily counts (`Cache-Control: public, max-age=120`, CORS `*`). |
| `/v1/events` | `POST` | Validates an allowlisted daily counter batch (<= 16 KiB) and increments D1 counts. |
| `/health` | `GET` | Returns `{"status": "ok"}`. |

A daily cron (`0 3 * * *`) prunes rows older than 90 days.

## Provisioning & deploy

```bash
cd deploy/demo-stats-worker
npm install
npm run typecheck
npm test

# First-time setup (record the returned database_id in wrangler.jsonc)
npx wrangler d1 create trusty-track-demo-stats
npx wrangler d1 execute trusty-track-demo-stats --remote --yes --file=./schema.sql

# Optional: require a shared bearer token on POST /v1/events
# npx wrangler secret put DEMO_STATS_INGEST_TOKEN

npx wrangler deploy
```

## Abuse protection

- `workers_dev` is disabled so traffic only enters via `demo-stats.trusty-track.com`.
- `GET /data.json` is edge-cached via `caches.default` (120 s, query-string normalized) to prevent D1 read amplification.
- Configure a Cloudflare WAF rate-limiting rule on `POST /v1/events` (and optionally set `DEMO_STATS_INGEST_TOKEN`) to protect D1 write quotas.
