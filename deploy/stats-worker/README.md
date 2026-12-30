# Trusty Track Stats Worker (`stats.trusty-track.com`)

Cloudflare Worker + D1 collector and hourly aggregator for Trusty Track's
optional anonymous usage statistics ([#1540](https://github.com/dknowles2/trusty-track/issues/1540)).

## Endpoints

| Route | Method | Description |
| --- | --- | --- |
| `/v1/report` | `POST` | Validates an allowlisted JSON snapshot (<= 16 KiB) and upserts by `install_id`. Client IPs are never read or stored. |
| `/data.json` | `GET` | Serves the cached aggregated statistics JSON (`Cache-Control: public, max-age=300`, CORS `*`). Never exposes per-install rows. |
| `/health` | `GET` | Returns `{"status": "ok"}`. |

An hourly cron trigger (`0 * * * *`) prunes snapshots older than 90 days and
recomputes the cached `data.json` aggregate.

## First-time setup

```bash
cd deploy/stats-worker
npm install
npx wrangler d1 create trusty-track-stats
# Copy the returned database_id into wrangler.jsonc
npx wrangler d1 execute trusty-track-stats --remote --file=./schema.sql
npx wrangler deploy
```

Then attach `stats.trusty-track.com` as a Custom Domain on the Worker in the
Cloudflare dashboard.

## Local checks

```bash
cd deploy/stats-worker
npm run typecheck
npm test
```
