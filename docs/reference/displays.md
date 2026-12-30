# Audience display views

What a screen on the wall can show, and how telling it what to show works.
For the setup walkthrough, see the
[Audience Displays guide](../observation-displays.md).

## The ten views

Every screen with the Live page open can be switched between these views from
**Displays** or by opening its own web address. The dropdown groups them by
when in the evening each is useful — **During racing** (Standings, Last
heat's times, Cycle between both, Projector, Livestream overlay), **Between
heats** (Racer photos, Standings only, QR code), **Before racing** (Check-in
progress), and **After** (Awards ceremony) — and shows a short description
under the dropdown:

| View | What it shows |
| --- | --- |
| **Standings** | The live leaderboard, plus the Now Racing / On Deck / After That panels |
| **Last heat's times** | The most recently recorded heat: every car in finishing order, with place and time |
| **Cycle between both** | Standings and last heat's times, alternating on a timer you set |
| **Projector** | The full-screen, high-contrast layout: the live heat large on the left, top five standings on the right, and a brief results overlay after each heat — showing both racer and car photos across all three when uploaded |
| **Racer photos** | A slideshow of the check-in photos: headshot, car, name, number, den |
| **Standings only** | The leaderboard alone, filling the whole screen — no Now Racing / On Deck panels. For a pack whose standings are too long to share the screen with anything else |
| **Check-in progress** | Who has checked in and who has not, grouped by den, on a screen at the entrance or the gym wall — see [below](#check-in-progress) |
| **QR code** | A large, scannable code that opens this race on a phone — see [below](#qr-code) |
| **Livestream overlay** | A transparent graphic for streaming this race on OBS Studio — see [below](#broadcast-overlay) |
| **Awards ceremony** | The [ceremony](../awards.md#announcing-them), one award at a time. Unlike every other view, it only moves when a person does — either at the screen, or with the **‹** and **›** buttons on its row in the operator's list |

**Phones get their own scrolling layout.** Wall displays are laid out to fit
a TV or projector without scrolling. On narrow phone screens (under 600
pixels wide) — such as a parent's phone scanning the **QR code** view — the
**Standings** view switches to a scrolling layout: Now Racing shows two cars
wide, On Deck follows underneath, and the standings list scrolls instead of
paging. The check-in view also stacks one den per row, and **Launch Projector
Mode** is hidden.

**The ceremony only appears once you have awards.** Add awards on the
[Awards page](../awards.md) and **Awards ceremony** appears the next time you
open the Displays list.

**Last heat's times and Cycle between both only appear once the race has
recorded a time.** A [Points](scoring.md#points) race with no timer never
records times, so both views stay hidden until a heat has a recorded time
(for example, from a stopwatch or a timed run-off). If a screen was already
assigned one of these views, it keeps it.

**Driving the ceremony.** A screen showing the ceremony gets **‹** and **›**
buttons on its row, so the operator can advance it from across the room. Each
click moves forward or back one award, so arrow keys or a presenter remote at
the screen keep working alongside the operator's buttons. The buttons are
grayed out while the row says *Not connected*.

When a heat [breaks the track record](stats-and-exports.md#the-track-record),
the Projector view's results overlay and the Last heat's times view both show
a banner in the [theme](themes.md)'s accent color naming the new time and the
record it beat. It only appears for a record that stood before today's race.

When a track has [scale speed](race-settings.md#scale-speed) turned on, the
Projector view's results overlay and the Last heat's times view show a rough
real-world MPH beside each recorded time (as long as the track has a length
entered).

### Details on specific views

- **Racer photos** goes in car number order rather than shuffling so families
  watching for their child see everyone once per cycle. Racers with no photo
  are skipped, and a race with no photos yet says so. Set the
  seconds-per-racer on the display's row (about five seconds suits a small
  pack).
- **Projector** hides the app's navigation bar completely.
- **Standings only** handles long leaderboards in one of two ways (chosen on
  the display's row next to the seconds control): **Page cycling** flips to
  the next page after that many seconds, and **Auto-scroll** scrolls smoothly
  from top to bottom, pausing briefly at each end. Both keep running
  indefinitely. If a race's only round is
  [elimination](round-styles.md#elimination), Standings only shows that
  round's results in losses.
- **Check-in progress** groups the roster by den, each with a progress bar
  and the count of cars still to come — see [below](#check-in-progress).
- **QR code** points a phone at this race's Live page by default, or at the
  [voting ballot](../awards.md#letting-people-vote) if you switch its row to
  **Voting ballot** — see [below](#qr-code).
- **Livestream overlay** has a transparent background so it disappears
  everywhere it is not drawing a bar or banner — see
  [below](#broadcast-overlay).

### Lane colors

Set [lane colors](race-settings.md#lane-colors) on the track's card in System
Settings and a small colored dot appears beside every "Lane N" label on these
screens (the Standings view's Now Racing / On Deck / After That cards, and
the Projector view's lineup). The dot always matches the lane number painted
on the track, even if the timer cable is
[reversed](timers.md#reverse-lane-numbering).

The dot sits beside the lane number rather than filling behind it, so the
number stays readable in every [theme](themes.md). All display colors —
including the projector's high-contrast dark background — come from the
Display theme in System Settings.

## Taking a break

A break called from Race Control (see
[Taking a Break](../race-day.md#taking-a-break)) takes over every screen
showing this race, whichever of the ten views it was on (including the awards
ceremony). Each screen shows a countdown, the break's name (or "Intermission"
if left blank), and a faint preview of the next heat's lineup (except on the
ceremony screen).

If [stored clips](../instant-replay.md#keeping-clips-longer) are turned on
and the race already has at least one, **Show replay highlights** appears
next to the break's duration on Race Control — see
[Highlights during a break](../instant-replay.md#highlights-during-a-break).
Every screen showing this race plays the highlight reel, whether or not that
screen's own **Replays** setting is on.

The break screen clears itself automatically when the countdown reaches zero,
or sooner if the operator clicks **End now**. A paused break holds the time
it was paused at.

## When the race is over

Once every scheduled heat has a recorded result and nothing is next, the
**Standings** and **Projector** views replace empty Now Racing / On Deck
panels with a full-screen "Race complete!" panel. It shows the championship
round's placings if the race ran one, the
[elimination round's](round-styles.md#elimination) result in losses if that
was the only round, or the overall standings otherwise.

Like a break, this clears itself the moment a new heat is scheduled (such as
a late arrival or another round). The other views — Racer photos, Standings
only, Check-in progress, QR code, Livestream overlay, and the ceremony — keep
showing their own view.

## Check-in progress

The gym-wall answer to "are there any more Wolves who haven't checked in?" —
one card per den, a progress bar and count for each, and the cars still
waiting listed by number and name underneath. It updates live within a second
or two whenever a car is checked in at the desk.

**List everybody, or pending only.** By default, each den's card lists every
car with a ✓ next to the ones already checked in. A large pack can switch a
screen to **Pending only** on its row in the Displays panel to hide
checked-in cars and keep the list focused on who is still needed at the
scale.

**Before anyone is registered, it says so** rather than showing an empty
grid. Once every registered car is checked in, it shows "All 42 checked in!"
instead of an empty list.

**It stays active once racing starts.** Because latecomers can still check in
after racing begins (see [Mid-race changes](mid-race-changes.md)), the screen
does not vanish automatically. Once the first heat is recorded, it adds a
small note that racing is underway and cars can still check in at the desk.

## Names on public screens

Audience displays sit on a gym wall where anyone in the room can see them. If
you prefer not to show children's full names publicly, set **Names on public
screens** in System Settings (or override it per race in the race's edit
form) to show "Jordan M." or just "Jordan" across every view above. Choosing
anything other than Full name also hides racer portraits on public screens
(car photos on Projector Mode and results overlays stay visible). See
[Race and track settings](race-settings.md#names-on-public-screens) for the
three choices.

## QR code

The easiest way to get fifty parents in a crowded gym onto the right page: a
large, high-contrast code they can scan from their seats, with the web
address printed underneath for anyone whose camera cannot read it.

**Points at this race's Live page by default.** Switch a screen's row to
**Voting ballot** instead and it points at the
[voting page](../awards.md#letting-people-vote) — the same address the Awards
page's **Copy** button and QR code share.

**A phone that scans this code is a spectator, not a managed screen.** Unlike
the address you share from the **Displays** panel to set up a wall TV or
tablet (see [How assignment works](#how-assignment-works)), a phone that
scans the QR code view never appears in your Displays list and cannot be
assigned a view — it simply watches the race.

**Automatic network address.** The computer running Trusty Track usually
shows `localhost` (this computer's private address), which does not work on a
phone over venue Wi-Fi. Trusty Track substitutes this computer's network
address automatically and warns you if it cannot find one (test the printed
address on a phone before relying on it).

**A headline and a Wi-Fi line, both optional**, set in the **Displays**
section of the race's edit form (**Edit race** from Home or the Roster page):

- **QR code headline** — the call-to-action above the code, e.g., *"Scan to
  Vote for Best in Show!"* or *"See Live Results on Your Phone"*. Left blank,
  the screen uses a sensible default.
- **Venue Wi-Fi guidance** — a line under the address, e.g., *"Connect to the
  guest Wi-Fi first"*. Left blank, no Wi-Fi line is shown.

**A shortcut from the Awards page.** The Voting panel's **Project QR code**
button opens a new display window already pointed at the voting ballot.

## Livestream overlay {#broadcast-overlay}

Every other view on this page fills a whole screen. This one sits *on top of*
live camera video in a streaming program like
[OBS Studio](https://obsproject.com/), for packs streaming the event to
family at home. For setup steps, see
[Access and your network](../access-and-network.md#streaming-your-event-with-obs-studio).

**Transparent background.** Instead of painting a solid color behind its
panels, this view leaves the background clear so whatever your streaming
software is showing underneath — the track, the crowd, or a starting gate
camera — shows right through.

**A bottom bar names the current heat and its lineup.** It shows the round
and heat number (or what a run-off is deciding), each lane's car number and
racer name, and a live status badge (*Ready*, *Staged*, *Racing…*). Between
heats, the bar says **Between heats**.

**A compact top-5 standings bar, on by default.** The top five cars appear along
the top of the screen so the gap between heats stays informative. Turn it off
on the display's row in **Displays** (**Heat only**) if you only want the
bottom bar.

**A finish banner reveals the result for ten seconds.** That is longer than
the Projector view's five seconds, giving remote viewers more time to read
it. A broken [track record](stats-and-exports.md#the-track-record) is
highlighted on it just like on the Projector view.

**No racer photographs.** Every panel is text-only so it stays easy to read
over moving video without cluttering the stream. Names still follow
[names on public screens](race-settings.md#names-on-public-screens).

## Names, and telling one screen from another

Every screen gets a default name the moment it connects — an adjective and an
animal, like **Plucky Puffin** or **Brisk Badger** — so the Displays list is
easy to tell apart right away.

- **The name sticks to the screen.** The same physical display gets the same
  default name across a reload, a restart of Trusty Track, or a laptop swap,
  so "put standings on Plucky Puffin" still means the same TV an hour later.
- **No two screens in the same race share an animal** unless every available
  animal is already taken, in which case a number is added.
- **Rename it any time** by clicking the pencil icon. The **🎲** button next
  to the rename field offers another animal.

### Identify

Each row has an **Identify** button. Press it and that screen's name flashes
across it in large type for a few seconds so you can see which physical
screen lit up. It is grayed out while the row says *Not connected*.

This works on the awards ceremony too, even though it is its own page.

A screen also shows its name briefly in a small badge when it first connects,
then fades on its own. On full-screen views it appears in the top corner; on
the standard Live view it sits in the status row so it never covers **Launch
Projector Mode**.

## How assignment works

- **A screen registers itself** as soon as it opens the Live page. Nothing
  needs to be installed; every open screen appears in the Displays list on
  its own — **except a phone that scanned the QR code view** (above), which
  is a spectator only.
- **A camera registers the same way, through its own address.** The Displays
  panel's "Other devices" area shows two codes side by side: **Connect a
  screen** and **Connect a camera** (which opens the finish-line camera page
  already pointed at the track). See the
  [Instant Replay Guide](../instant-replay.md).
- **An operator assignment overrides the screen's web address** so you can
  control screens from across the room. Until assigned, a screen shows
  whatever address it opened.
- **An unassigned screen stays untouched.** Direct address shortcuts — such
  as adding `?view=timing` or `?projector=true` to the end of the address —
  keep working for any screen you do not assign.
- **Names stick** across a reload of that screen.
- **A screen that disconnects stays listed**, marked *Not connected*, so you
  can tell if a projector dropped off Wi-Fi. Remove it with **✕** when you
  no longer need it.
- **Assignments and custom names reset if the Trusty Track computer
  restarts.** Screens fall back to their opening web addresses and can be
  re-assigned from the list. Default animal names come back the same, because
  they are derived from the screen itself.

## Scenes: configuring every screen at once

Moving from check-in to racing, intermission, or the awards ceremony normally
means changing several screens one at a time. A **scene** switches all of
them in one click.

**Four built-in scenes are always available**, next to the Displays list:

- **Check-In** — the main screen shows check-in progress, and any others show
  racer photos.
- **Racing** — the main screen goes full-screen, the next shows standings
  alone, and the rest show the ordinary standings.
- **Intermission** — every screen shows racer photos.
- **Awards** — the main screen shows the ceremony, and the rest show the
  standings.

Clicking a scene applies it right away to whichever screens are currently
connected, starting from the top of your Displays list.

**Until at least one screen is connected, the four scene buttons and Save
current layout as a scene are disabled**, with a short note explaining why.

**Save your own layout as a scene** once your screens are arranged the way
you like: click **Save current layout as a scene** and give it a name (such
as "Check-in setup" or "Finals"). Applying it later restores each screen's view and
settings (seconds per page, QR code target, or check-in filter). You can
rename, edit, or delete saved scenes from the same panel.

**Disconnected screens are skipped.** Applying a scene reports how many
screens it updated (e.g., "5 of 6 updated") without holding up the rest.

**Saved scenes do not survive a restart of the Trusty Track computer**, just
like individual screen assignments. The four built-in scenes are always
available.

## Two screens, one computer

A computer with two monitors — such as an operator laptop connected to a
projector — can drive both as separate screens:

- **Use the Add a second screen on this computer button** on the Displays
  page to open a second window that immediately registers as its own screen.
- **Reloading a display window keeps its identity.** Opening a brand-new tab
  or window the ordinary way also creates a separate screen on the list.
- **Bookmarking a monitor's address:** the address opened by the button
  includes `?displayId=` so that monitor keeps the same screen identity if
  you bookmark it and reopen it later.

## Connection behavior

Displays hold a live connection and update themselves automatically. If Wi-Fi
drops, they reconnect on their own and catch up. For tips on keeping screens
reachable in a school gym, see
[which network to use](../access-and-network.md#which-network-to-use).

A [free race](../free-race.md) heat takes the "Now Racing" spot like any
other — labeled **Exhibition** — without moving the leaderboard beside it.
