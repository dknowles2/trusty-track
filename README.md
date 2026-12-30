<p align="center">
  <img src="docs/assets/logo.png" alt="Trusty Track Logo" width="500">
</p>

# Trusty Track

<p align="center">
  <strong><a href="https://trusty-track.com">trusty-track.com</a></strong> ·
  <a href="https://demo.trusty-track.com">Live demo</a> ·
  <a href="https://trusty-track.com/docs/">Documentation</a> ·
  <a href="https://trusty-track.com/docs/user/install/">Install</a> ·
  <a href="https://trusty-track.com/docs/comparison/">How it compares</a>
</p>

**Trusty Track** is free, open-source race management software for Cub Scout Pinewood Derby events. It also works for district or council derbies, Awana Grand Prix, school derbies, Space Derbies, and Raingutter Regattas — every event term on screen is editable.

It runs on one machine at the venue and opens in a web browser. Other screens join over the local network, with no accounts, no subscriptions, and no internet needed on race day.

Want to try it first? Open the [live demo](https://demo.trusty-track.com). It is one shared race that resets after a quiet spell.

---

## What It Does

### Before Race Day

- **Set up your race** — name, date, location, track, and racing groups (dens, ranks, or custom groups).
- **Build your roster** — add racers one by one, import a CSV, or import a roster from GrandPrix Race Manager or DerbyNet.
- **Assign car numbers** — automatically (global or per-group) or by hand.
- **Print race materials** — pit passes, driver's licenses, scannable check-in codes, impound-pit car labels, and heat sheets on a normal printer.

### On Race Day

- **Check in racers** — record car weights, mark inspections, capture racer and car photos, and scan printed codes to jump straight to a racer.
- **Schedule heats fairly** — every car runs in every lane, with support for taking a broken lane out of service and adding latecomers mid-race.
- **Run with or without a timer** — connect an electronic finish-line timer over USB/serial (directly or through a Chrome tab), or run with no timer and enter finishing places by hand.
- **Show instant replays** — prop up a phone, tablet, or laptop as a finish-line camera to play slow-motion clips of each heat on the audience display.
- **Pick your round format** — qualifying rounds, championship finals, ladderless elimination, balanced racing (matching cars with similar records), a Slowest Race bracket, and practice or exhibition free races that never touch the standings.

### After the Race

- **Awards and ceremony** — track speed trophies and judged awards (such as Best Paint), collect votes, print certificates, and step through winners on the projector.
- **Race statistics** — review lane fairness, per-racer averages and consistency, group comparisons, and CSV exports.
- **One-file backup and restore** — save the entire event (database and photos) to a single zip file and restore it on another machine if needed.

### For the Audience

- **Live observation displays** — open any spare laptop, TV, or projector on the local network to show Now Racing, On Deck, live standings, track records, a car photo slideshow, instant replays, or the awards ceremony. Control what each screen shows from the operator's laptop.

### Make It Yours

- **Seven themes** — pick separate looks for the operator screen, the wall display, and printed pages.
- **Your terminology** — rename "Pack", "Den", and "Car" to fit your event, with matching artwork.
- **Optional PINs and activity log** — separate operator and check-in access, keep wall displays read-only, and review a log of changes.

---

## Installation

| Method | Difficulty | Best for |
| --- | --- | --- |
| [macOS App](https://trusty-track.com/docs/user/install-mac/) | Easy | Mac users |
| [Windows App](https://trusty-track.com/docs/user/install-windows/) | Easy | Windows users |
| [Docker](https://trusty-track.com/docs/user/install-docker/) | Medium | Home servers, NAS devices |
| [Raspberry Pi](https://trusty-track.com/docs/user/install-raspberry-pi/) | Medium | Dedicated race-day appliance |
| [From Source](https://trusty-track.com/docs/user/install-from-source/) | Advanced | Developers |

Not sure which to pick? See [Which method should I use?](https://trusty-track.com/docs/user/install/).

### Quick Start (From Source)

Requires Python 3.11+ and Node.js 22+.

```bash
# Install dependencies and build the frontend
./scripts/install.sh

# Start the server
./scripts/serve.sh
```

Open `https://localhost:8005` in your browser. `serve.sh` runs over HTTPS by default with a self-signed certificate generated on first run, so your browser will show a certificate warning. Accept it to continue.

---

## Documentation

Full documentation lives at **[trusty-track.com/docs](https://trusty-track.com/docs/)**. If you are comparing options, see [How Trusty Track compares](https://trusty-track.com/docs/comparison/).

### User Guides

| Guide | Description |
| --- | --- |
| [Getting Started](https://trusty-track.com/docs/getting-started/) | First-time setup: system settings and your first race |
| [District or Council Derby](https://trusty-track.com/docs/district-derby/) | Running a multi-pack event by rank with a grand final |
| [Race Setup](https://trusty-track.com/docs/race-setup/) | Managing groups, registering racers, and importing a roster |
| [Race Day Operations](https://trusty-track.com/docs/race-day/) | Check-in, scheduling heats, running the race, and standings |
| [Scoring & Championships](https://trusty-track.com/docs/scoring-and-championships/) | Scoring methods and how championship rounds pick their field |
| [Free Race](https://trusty-track.com/docs/free-race/) | Practice and exhibition heats that do not affect standings |
| [Awards](https://trusty-track.com/docs/awards/) | Speed trophies, judged awards, voting, and ceremony display |
| [Race Stats](https://trusty-track.com/docs/race-stats/) | Lane fairness, per-racer numbers, and CSV exports |
| [Hardware Timer](https://trusty-track.com/docs/hardware-timer/) | Connecting an electronic finish line and running diagnostics |
| [Fake Timer](https://trusty-track.com/docs/fake-timer/) | Practicing the whole race without a physical track |
| [Audience Displays](https://trusty-track.com/docs/observation-displays/) | Setting up audience screens and projectors |
| [Instant Replay](https://trusty-track.com/docs/instant-replay/) | Using a phone or laptop as a finish-line replay camera |
| [Printables](https://trusty-track.com/docs/printables/) | Pit passes, driver's licenses, check-in codes, and car labels |
| [Themes](https://trusty-track.com/docs/reference/themes/) | Choosing looks for the app, wall displays, and printouts |
| [Access and Your Network](https://trusty-track.com/docs/access-and-network/) | PINs, local networking, display permissions, and activity log |
| [Backup and Restore](https://trusty-track.com/docs/backup-and-restore/) | Saving an event to one zip file and restoring it |
| [Privacy & Usage Statistics](https://trusty-track.com/docs/privacy/) | How your data stays offline, plus optional anonymous usage stats |
| [Reference](https://trusty-track.com/docs/reference/) | Detailed rules, settings, timer lists, and glossary |

### Developer Documentation

- [Development Guide](https://trusty-track.com/docs/development/) — local setup, testing, and troubleshooting
- [The Public Demo](https://trusty-track.com/docs/demo/) — how the shared demo deployment works
- [Design](https://trusty-track.com/docs/design/) — architecture, data models, and API design
- [Specification](https://trusty-track.com/docs/spec/) — product requirements and user journeys
- [Scheduling Algorithms](https://trusty-track.com/docs/scheduling-algorithms/) — how heats are generated (PPC / Perfect-N)
- [DerbyNet Timer Protocol](https://trusty-track.com/docs/derbynet-timer-protocol/) — timer profiles adapted from DerbyNet

---

## License

Apache 2.0. See [LICENSE](LICENSE).

Not affiliated with, or endorsed by, the Boy Scouts of America. "Pinewood Derby" is their registered trademark.
