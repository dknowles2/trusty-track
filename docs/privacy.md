# Privacy & Anonymous Usage Statistics

Trusty Track runs locally on your computer with no user accounts and no
internet required on race day. To help decide which hardware timers,
installers, and features to prioritize — and to publish a community view of
Pinewood Derby trends — Trusty Track can share a small anonymous summary
report when your computer is online. It never includes personal information.

## What is never collected

Trusty Track **never** collects:

- Organization or pack names
- Race names, locations, or exact dates
- Racer names, den names, car names, car numbers, or photos
- Computer file paths or anything you type into custom text boxes
- IP addresses (never saved)

## What is collected

When enabled, Trusty Track occasionally sends one small anonymous summary
report to `https://stats.trusty-track.com/v1/report` containing only:

- **Your setup:** a random anonymous ID generated on your computer, app
  version, operating system (Mac, Windows, or Linux), how you installed
  Trusty Track (Mac app, Windows app, Raspberry Pi, Docker, or from source),
  and whether secure connections (HTTPS) and `trustytrack.local` are turned
  on.
- **Tracks & timers:** lane counts, track lengths (in feet), how the timer
  connects (USB or browser), which supported timer model is used (such as
  Micro Wizard or Champ), and whether a remote start gate is installed.
- **Races, sizes & timing:** number of real (non-practice) races, racer and
  den counts, completed heats, scoring and tiebreak methods, and only the
  month and day of the week — never exact dates.
- **Features used:** simple yes/no counts of which features you use (PINs,
  audience displays, instant replay, judged awards, championship,
  elimination, or balanced rounds, free races, and themes).
- **Fastest hardware-timed runs:** for hardware timers only (excluding Fake
  Timer, No Timer, practice races, and obvious timer glitches), the track
  length, fastest time, scale speed, and timer model.

You can view the **exact data** your computer sends at any time by clicking
**Preview exact data sent** during Initial Setup or under **System Settings →
Privacy**.

## How to opt out

- **Before anything is sent:** Nothing is sent until you click **Save
  Settings** during Initial Setup. Uncheck **Share anonymous usage
  statistics** there to opt out completely.
- **At any time later:** Open **System Settings → Privacy**, uncheck **Share
  anonymous usage statistics**, and click **Save Settings**. Opting out
  immediately deletes the anonymous ID on your computer and stops any report
  in progress.
- **Offline venues & demo mode:** Reporting runs quietly in the background
  and never slows down the app or shows an error when you have no internet.
  It is always turned off on the public demo.

## Public stats & combined data

Only combined community totals are published (never individual pack data):

- **Public dashboard:** [trusty-track.com/stats/](https://trusty-track.com/stats/)
- **Combined summary data (JSON):** [stats.trusty-track.com/data.json](https://stats.trusty-track.com/data.json)

## Advanced / scripted installs

On Docker, Raspberry Pi, or scripted setups, you can force usage statistics
off with an environment variable: set `TRUSTYTRACK_TELEMETRY=0` (or
`DO_NOT_TRACK=1`).
