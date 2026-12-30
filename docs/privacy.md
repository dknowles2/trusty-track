# Privacy & Anonymous Usage Statistics

Trusty Track runs locally on your machine with no user accounts and no internet required on race day. To help prioritize hardware timers, installers, and features—and to publish a useful community view of Pinewood Derby trends—Trusty Track can share an anonymous, strictly non-PII usage snapshot when your machine is online.

## What is never collected

Trusty Track **never** collects:

- Organization or pack names
- Race names, locations, or exact calendar dates (`YYYY-MM-DD`)
- Racer names, racing-group (den) names, car names, car numbers, or photos
- Serial port paths or free-text fields
- IP addresses (discarded at the edge and never stored)

## What is collected

When enabled, Trusty Track periodically sends one small JSON snapshot to `https://stats.trusty-track.com/v1/report` containing only:

- **Install:** a random local UUID (`install_id`), app version, OS/architecture, install method (`mac_app`, `win_app`, `pi_image`, `docker`, `source`), plain-HTTP vs HTTPS, and whether mDNS is active.
- **Tracks & timers:** lane counts, track lengths (feet), timer transport types, allowlisted timer profile keys (for example `microwizard` or `champ`), and whether remote start is installed.
- **Races, sizes & timing:** count of non-practice races, racer and group counts, completed official heats, scoring and tiebreak methods, and coarse calendar buckets (`YYYY-MM` month and day of week—never exact dates).
- **Feature usage:** booleans for operator/check-in PINs, audience displays, instant replay, judged awards, championship/elimination/balanced rounds, free races, and custom themes.
- **Fastest hardware-timed runs:** for hardware timers only (excluding Fake Timer, No Timer, practice races, and out-of-bounds sensor glitches), numeric `(track_length_ft, best_time_sec, scale_speed_mph, timer_profile)`.

You can inspect the **exact JSON payload** your install sends at any time by clicking **Preview exact data sent** during Initial Setup or under **Settings → Privacy**.

## How to opt out

- **Before anything is sent:** Nothing is sent until you click **Save Settings** on Initial Setup. Uncheck **Share anonymous usage statistics** there to opt out completely.
- **At any time later:** Open **Settings → Privacy**, uncheck **Share anonymous usage statistics**, and click **Save Settings**. Opting out immediately clears the local `install_id` and cancels any in-flight send.
- **Environment variables:** Set `TRUSTYTRACK_TELEMETRY=0` (or `DO_NOT_TRACK=1`) to force usage statistics off on Docker, Raspberry Pi, or scripted installs.
- **Offline venues & demo mode:** Reporting runs asynchronously with a short timeout and fails silently when offline. It is always disabled on the public demo.

## Public stats & aggregated data

Aggregated community statistics are published openly (never individual per-install rows):

- **Public dashboard:** [trusty-track.com/stats/](https://trusty-track.com/stats/)
- **Aggregated JSON dataset:** [stats.trusty-track.com/data.json](https://stats.trusty-track.com/data.json)
