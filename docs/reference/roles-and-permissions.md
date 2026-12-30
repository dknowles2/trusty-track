# Roles and permissions

What each kind of screen may do, how PINs work, and what the activity log
records. For the setup walkthrough, see
[Access and Your Network](../access-and-network.md).

## The three roles

Trusty Track decides what a screen may do from the PIN entered on that
device, not from who is using it:

| | Holds | Can | Cannot |
| --- | --- | --- | --- |
| **Display** | nothing | watch everything — standings, the live heat, timing, the roster; vote, while [voting is open](../awards.md#letting-people-vote) | change anything else at all |
| **Check-in desk** | the check-in PIN | add and edit racers, check them in, take and assign photos | touch the schedule, results, settings, or awards |
| **Operator** | the operator PIN | everything | — |

- With **no operator PIN set, there are no restrictions** — every screen is
  an operator. Setting the operator PIN is what turns access control on.
- Reading is open to everyone on the network by design; that is what a
  display is.
- Backups, restores, and the activity log are operator-only.
- **Casting a vote is the one thing a display may do.** It needs no PIN —
  the operator turns voting on for the whole race, and any phone on the
  network may vote for a judged award while it is open. See
  [Letting people vote](../awards.md#letting-people-vote).

### What a screen shows for its own role

Every screen that can make changes grays out the buttons your device's
current role cannot use: **Roster**, **Race Control**'s schedule, **Awards**,
**System Settings** (including track lanes, track records, and Backup), the
**Timer check** page, and Race Control's **Displays** tab (including Scenes).
Hovering over a grayed-out button explains which PIN unlocks it.

**Stats** and **Standings** are view-only, so nothing on them needs to be
locked. **Voting** and the audience displays (**Live** and the awards
ceremony) are designed to work without a PIN, so voting stays open to any
display while voting is turned on.

Trusty Track also enforces every permission on the main computer itself, not
just by graying out buttons. If someone tries an action their PIN does not
allow, Trusty Track blocks it and shows a plain message — *"That needs the
operator PIN. Enter it with the lock icon in the top bar."* (or *check-in*
for the check-in PIN).

## How PINs behave

- A PIN is remembered **per device**: the laptop holds the operator PIN,
  the desk's tablet holds the check-in PIN, and a wall display holds
  nothing. Click the open padlock in the top bar to make a device forget its
  PIN.
- **A wrong PIN is never saved.** When you type a PIN in the lock pop-up,
  Trusty Track checks it immediately; a wrong guess shows *"That PIN is not
  right"* and leaves the pop-up open without saving anything.
- Entering a valid PIN reloads the page so the screen reconnects with your
  new permissions.
- Changing a PIN does not require typing the old one — enter the new PIN in
  **Settings → Access**. Leaving the box **blank keeps the current PIN**;
  to turn a PIN off, click **Remove** beside it, then Save.
- **Forgetting the operator PIN locks everyone out, including whoever is
  sitting at the main computer.** There is no reset button inside the app —
  see [If you forget the operator PIN](#if-you-forget-the-operator-pin)
  below.

### If you forget the operator PIN

Trusty Track checks a screen's role entirely from its PIN — sitting at the
main computer gives no special access. Write the PIN down somewhere safe
before race day.

> [!NOTE]
> **Advanced command-line recovery:** Because there is no reset button in
> the app, recovering from a forgotten operator PIN requires editing the
> database file directly (or restoring an earlier [backup](backups.md) taken
> before the PIN was set).

1. Quit Trusty Track.
2. Find `trusty-track.db` in the data folder (`~/.trustytrack` by default,
   or the folder set in `TRUSTYTRACK_DATA_DIR`).
3. Open it with a SQLite command-line tool (for example,
   `sqlite3 ~/.trustytrack/trusty-track.db`) and run:

   ```sql
   UPDATE groups SET operator_pin_hash = NULL;
   ```

   That clears the operator PIN only — leave `checkin_pin_hash` alone if you
   want the check-in PIN to keep working.
4. Restart Trusty Track. With no operator PIN set, every screen is an
   operator again, and you can set a new PIN under **Settings → Access**.

## HTTPS, certificates, and plain HTTP

This section explains **security warnings and camera access (HTTPS)**.

The macOS app, the Windows app, the Raspberry Pi installer, and a
from-source install all use **https://** by default, with a private security
certificate Trusty Track creates on your computer. That is what lets the
check-in scanner, check-in camera, and
[instant replay](../instant-replay.md) camera turn on from phones and
tablets. Modern browsers refuse to open a camera unless the page uses
`https://` (or `localhost` on the main computer itself) — a plain
`http://192.168.1.42:8000` address on a second device cannot open its camera.

Because Trusty Track creates this certificate locally rather than buying one
from a public internet authority, browsers show a one-time warning ("Your
connection is not private" or similar) the first time a device connects.
That is normal; the install guides for
[Mac](../user/install-mac.md#step-4-use-trusty-track),
[Windows](../user/install-windows.md#step-4-use-trusty-track), and
[Raspberry Pi](../user/install-raspberry-pi.md#accepting-the-security-certificate-warning)
show which buttons to click to continue. Docker is the exception: it uses
plain `http://` by default, so cameras only work on the machine running
Docker itself — see
[Accessing from other devices](../user/install-docker.md#accessing-from-other-devices-on-your-network).

### Turning HTTPS off

If the browser warning is a bigger hassle than losing camera access on other
devices — for example, on shared school iPads — you can switch to plain HTTP
instead. Everything except camera features on other devices (photo capture,
check-in QR scanning, and remote instant-replay cameras) keeps working the
same way.

- **macOS and Windows app:** click the Trusty Track menu-bar or tray icon,
  choose **Use Plain HTTP (no certificate warnings)**, then quit and reopen
  Trusty Track. Click it again and restart whenever you want HTTPS back.

**Advanced installs (Raspberry Pi, Docker, from source):**

- **Raspberry Pi:** run the installer with `TRUSTYTRACK_HTTP_ONLY=1`
  (`sudo TRUSTYTRACK_HTTP_ONLY=1 ./scripts/install-pi.sh`), or add
  `TRUSTYTRACK_HTTP_ONLY=1` to `/etc/trustytrack/env` and run
  `sudo systemctl restart trustytrack`.
- **From source:** set `TRUSTYTRACK_HTTP_ONLY=1` before starting
  (`TRUSTYTRACK_HTTP_ONLY=1 ./scripts/serve.sh`).
- **Docker:** already uses plain HTTP by default.

## What is not protected

- **Traffic is encrypted by default, but not verified by an outside
  authority.** Trusty Track's local certificate still encrypts traffic on
  your Wi-Fi so someone passively watching the network cannot read your PIN.
  If you turn HTTPS off (or use Docker's default plain HTTP), traffic is not
  encrypted at all, so someone on the same network with network-sniffing
  tools could read a PIN. For a typical Pinewood Derby (stopping casual
  mischief in the room), that rarely matters, but it is worth knowing.
- **There are no user accounts.** Everyone sharing a role uses the same PIN.
  The activity log records which *role* and *device* made a change, not
  which person.

## The activity log

Found under **Settings → Activity log** (operator-only).

- **Every change is recorded**: what happened, when, which role made it, and
  (if you expand the row) which device it came from.
- **Heat results say how they arrived**: *recorded by the timer* or
  *entered by hand* — helpful if a time is ever questioned.
- **Blocked actions are recorded too**, in red, showing why they were
  stopped: a missing PIN, the public demo, or a locked race.
- **No PIN is ever written down.** Setting or changing a PIN is logged, but
  the PIN itself is never stored in the log.
- **Filter buttons and an Important changes only checkbox** let you narrow the list
  by category — clicking **Load older entries** continues showing matching
  items as you go further back.
- The log keeps up to 50,000 recent entries (many events' worth), travels
  inside every [backup](backups.md), and keeps a race's history even if the
  race is deleted. The page loads the most recent 200 entries first, with
  **Load older entries** at the bottom to see more.
