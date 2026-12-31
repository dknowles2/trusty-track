# Access and your network

Trusty Track runs on one machine at your venue and serves everything else over
the local network. That is what makes it work without internet — and it means
anyone who can reach that network can reach the app.

By default, so can anyone who wants to change it.

## What the risk actually is

Not hackers. A pack meeting is a room full of children with phones, and the
address is on the projector. Without a PIN, anything the operator can do,
anyone in the building can do — including deleting the race in the middle of
it.

Setting a PIN takes about ten seconds and removes essentially all of that.

## The three kinds of screen

Trusty Track decides what a screen may do from the PIN it holds, not from who
is using it. There are three:

| | Holds | Can |
| --- | --- | --- |
| **Displays** | nothing | watch the race — standings, the live heat, timing |
| **Check-in desk** | the check-in PIN | add and edit racers, check them in, take photos |
| **Operator** | the operator PIN | everything |

A display needs no setup at all. Point a browser at
[the address](#finding-this-machines-address) and it works, which is the
behavior you want on a screen taped to a wall. Exactly what each role can and
cannot do is in [Roles and permissions](reference/roles-and-permissions.md).

## Setting the PINs

Open **System Settings → Access**.

- **Operator PIN** — required for the rest to mean anything. Setting it is what
  turns access control on.
- **Check-in PIN** — optional. Worth setting if the registration desk runs on a
  device of its own: that device can add racers and check them in, and nothing
  else, so a tablet left on the table cannot delete a round. The Access panel
  says as much beside the box.

> [!TIP]
> Pick something you will not have to think about at 8am. It is protecting the
> race from a bored ten-year-old, not from an attacker.

Leaving both blank keeps the old behavior: no PIN, no restrictions. That is
deliberate, so upgrading between events never locks you out of your own race.

## Entering a PIN on a device

A padlock appears in the header once a PIN is set. Click it, type the PIN, and
click **Unlock**. Trusty Track checks it with the server first — a wrong PIN
keeps the dialog open with **That PIN is not right** and remembers nothing.
Only once the server has confirmed the PIN does the device store it.

Each device is separate — your laptop holds the operator PIN, the check-in
tablet holds the check-in one, and the displays hold nothing. Click the open
padlock to make a device forget its PIN again.

> [!NOTE]
> The page reloads once a PIN is accepted. That is expected: the live
> connection has to reconnect with your new permissions.

### Changing or removing a PIN

![The Access panel with an operator PIN set](assets/screenshots/settings/03-access-pins.png)

Open **System Settings → Access**. Type a new PIN over the old one to change
it — you do not need the old one, and leaving the box blank keeps whatever is
set rather than clearing it.

To turn a PIN off, click **Remove** beside it and then **Save Settings**. The
box grays out and says what will happen; **Keep** puts it back if you change
your mind before saving.

### If you forget the operator PIN

There is no "forgot PIN" button, and nobody can remove it from inside the
app without the PIN they are trying to recover — not from another device,
and not by sitting down at the machine itself. Write the PIN somewhere
durable before race day; that is cheaper than the alternative.

If it does happen, there is a way back in, but it is technical — editing the
database file directly, not clicking anything in Trusty Track. See
[If you forget the operator PIN](reference/roles-and-permissions.md#if-you-forget-the-operator-pin)
for the exact steps.

## Finding this machine's address

A display, a check-in tablet, or a phone voting on an award all need the same
thing: an address that opens Trusty Track from *another* device, not just the
one it is running on. The address in your own browser's bar is often
`https://localhost:8000`, which only works on that same computer.

**The easiest way:** let Trusty Track show you the address.

- **Inside the app:** open **Displays** in any race (under **Other devices**)
  or the voting page's sharing screen (see
  [Letting people vote](awards.md#letting-people-vote)). Both show the ready-to-use
  address with a **Copy** button and a scannable QR code.
- **Mac or Windows desktop app:** click the Trusty Track icon in your menu
  bar or system tray to see the network address once the app has started.

**Typing the short name yourself: `trustytrack.local`.** Trusty Track
advertises itself under that name on your local network, using the same
`https://` (or `http://`) and `:port` shown in your browser's address bar —
for example `https://trustytrack.local:8000`. It works out of the box on
Windows 10 and later, macOS, iOS, and Android 12 and later.

> [!NOTE]
> Two things can stop `trustytrack.local` from working: some school or guest
> Wi-Fi networks block devices from finding each other (see below), and
> Android 11 or older does not support `.local` names. In those cases, use
> the numeric IP address instead.

**Fallback: finding the numeric IP address by hand.** If you need the plain
number address:

- **Mac:** open **System Settings → Wi-Fi → Details**.
- **Windows:** open Command Prompt, type `ipconfig`, and look for **IPv4
  Address**.
- **Raspberry Pi:** type `hostname -I` in a terminal.

It looks like `192.168.___.___` or `10.___.___.___`. Type that into the other
device's browser with the same `https://` (or `http://`) and `:port` shown on
your own computer — for example `https://192.168.1.42:8000`.

## Which network to use

In rough order of preference.

**A travel router.** A cheap travel router, not connected to anything else,
with your computer or Raspberry Pi plugged into it. Nothing else is on the
network, so the PIN is the second line of defense rather than the only one.
This is also the most reliable option — see the note on wifi below.

**Wired, where the screens allow it.** Ethernet to the displays removes the
single largest source of trouble on race day.

**The venue's wifi.** Works, and is what most packs will use. Set a PIN.

> [!WARNING]
> A school or church guest network often blocks devices on the Wi-Fi from
> talking to each other, so the displays cannot reach your computer at all.
> Test this before the event, not on the morning.

### About wifi and the displays

The audience displays hold a live connection to the machine running Trusty Track. If wifi drops, they
reconnect on their own and catch up — that is handled, and they will keep
retrying for as long as it takes rather than giving up.

What they cannot do is show a race they cannot reach. If the displays matter to
your event, a travel router is worth the around $25.

## What is not protected

Being straight about the limits:

- **Reading is open to everyone**, by design. Anyone on the network can see the
  standings, the roster and the live heat. That is what a display is.
- **Connections are encrypted by default, using a local self-signed
  certificate.** Trusty Track serves `https://` by default so camera features
  work on phones and tablets, which is why browsers show a one-time security
  warning. Traffic is only unencrypted if plain HTTP is turned on, or on
  Docker's default plain HTTP.
- **There are no user accounts** — one shared PIN per role, which is the right
  size for a pack derby. The full detail is in
  [Roles and permissions](reference/roles-and-permissions.md#what-is-not-protected).

## The activity log

Open **System Settings → Activity log**.

Every operation anyone performs is recorded: what it was, when, which role did
it, and — kept out of the way until you ask for it — which device. It is the
answer to "who deleted that round", which until now had none.

![The activity log](assets/screenshots/settings/04-activity-log.png)
_The timeline, newest first. Each line carries the time, what was done, and which role did it; the details beneath name what it was done to._

**Six filter buttons narrow the timeline to one subject** — Results, Schedule,
Roster & check-in, Awards & voting, Displays & room, Setup & system — all
selected by default, so nothing is hidden until you turn one off. A
**Important changes only** checkbox beside them shows only major changes and
blocked actions, making it faster to scan for what went wrong. Filters search
the entire log, so **Load older entries** keeps loading matching rows.

Four things worth knowing:

- **Heat results say how they arrived** — *recorded by the timer*, or
  *entered by hand*. That is the distinction a disputed time turns on.
- **Refusals are recorded too**, in red, and say why — a role limit reads
  differently from the same attempt refused by the public demo or by a
  locked race, though nothing was deleted any of the three ways.
- **No PIN is ever written down.**
- **Load older entries** at the bottom of the page reaches further back than
  what is shown at first, respecting whichever filter buttons and checkboxes
  are currently on.

**Live** keeps the page current on its own, for watching a race in progress
on a second screen. It is off by default and remembered on this device — flip
it on and new entries appear as a **N new entries** button rather than the
page jumping while you are reading; click it to bring them in. The count only
includes entries matching your current filters. Filtered to one race, Live
watches that race; with no race filter, it watches every race. When Live is
off, click **Refresh** for anything that happened since you opened the page.

The log is operator-only. The rest of the rules — how long it keeps, what
survives a race deletion — are in
[Roles and permissions](reference/roles-and-permissions.md#the-activity-log).

## Streaming your event with OBS Studio

If you want to stream the event for family who cannot be there, Trusty Track
has a display view built for it: **Livestream overlay**, a transparent graphic
that your streaming software overlays on top of your camera feed — a banner
along the bottom naming the current heat and its lineup, a compact top-5 standings
bar, and a banner that reveals each heat's result. What it shows is
covered in full at
[Audience display views](reference/displays.md#broadcast-overlay); this is
how to put it on your stream.

**[OBS Studio](https://obsproject.com/) is free and is what these steps
assume**, but any streaming program with a "Browser Source" — one that can
show a web page with a transparent background inside your scene — will do the
same job.

1. Find [this machine's address](#finding-this-machines-address) the same
   way you would for a display or a check-in tablet.
2. In OBS, add a **Browser Source** to the scene with your camera feed in
   it.
3. For the URL, take the address from step 1 and add
   `/race/<your race's number>/observation?view=overlay` to the end of it —
   for example `https://192.168.1.42:8000/race/3/observation?view=overlay`.
   Your race's number is in the address bar when you have that race open in
   Trusty Track.
4. Set the source's width and height to match your canvas (1920×1080 for a
   standard stream), and leave **Shutdown source when not visible** and
   **Refresh browser when scene becomes active** both unchecked — the
   overlay holds a live connection the same way a display does, and either
   box would needlessly drop and reopen it every time you switch scenes.
5. Position the source wherever you like in the scene. Nothing about the
   overlay's own layout depends on where OBS puts it.

**No PIN needed, and none of your streaming details ever reach Trusty
Track.** A Browser Source is a display, the same as a screen taped to a
wall — it can be watched, not driven — so it needs no PIN, and
Trusty Track has no idea it is being streamed anywhere at all.

**Turning the top-5 standings bar off, or choosing which page it opens,
without touching OBS again.** Once the source is added, the overlay shows
up in **Displays** the same as any other screen — find it in
the list (it will have picked its own name, like every display does) and
use its row to switch the standings bar on or off. You never need to re-enter the
URL in OBS for this; the running Browser Source picks up the change live.
