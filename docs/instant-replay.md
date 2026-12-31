# Instant Replay: the Finish-line Camera

Turn a phone, tablet or laptop into a finish-line camera. When a heat
finishes, everyone watching an audience display sees a slow-motion clip of
it a few seconds later, cut to the timer's own start and finish so it always
shows the actual race.

> [!NOTE]
> **Prerequisite:** A track needs a timer set up (or at least a race running
> on it) before there is anything for a camera to time itself against. See
> the [Hardware Timer Guide](hardware-timer.md) or the
> [Fake Timer Guide](fake-timer.md).

---

## What You Need

- A device with a camera — a phone propped on a tripod or a stack of books
  works fine, and so does a laptop's built-in webcam.
- **Chrome, Edge, or Safari (16.4 or later)** — Firefox is not supported. See
  [Browser requirements](#browser-requirements) below.
- Nothing to install — the camera page opens right in the browser, like the
  audience display.

---

## The Happy Path

1. On the device that will hold the camera, open **Displays** in the race
   navigation row and scan the **Connect a camera** code — a second code,
   next to the one a wall display uses, that opens the camera page
   directly. A race runs on exactly one track, so the code already carries
   it — there is nothing to choose. If the race doesn't have a track set
   yet, the block says so instead of showing a code; pick one on the race's
   own **Edit race** form first.

   ![The Connect a screen and Connect a camera cards, side by side](assets/screenshots/instant-replay/13-connect-devices.png)
   _Under **Other devices**: a code for a wall display or check-in tablet on
   the left, and the camera's own code on the right — the same pair, the
   same height, so the two read as one thing to scan rather than two
   unrelated boxes._

2. The browser asks for camera permission. Allow it, and a live preview
   appears.
3. The status line under the preview already says which track this camera
   is listening to — the one the code carried, set automatically.
4. Aim the camera at the finish line (see [Aiming the camera](#aiming-the-camera)
   below) and prop it up. There is nothing else to do — leave the page open.

![The camera page, watching a track and ready to capture](assets/screenshots/instant-replay/01-camera-page.png)
_The camera page: the track it is listening to and a status line saying
what it is doing. A real camera also shows a live preview above the status
line._

5. Race a heat as normal. A few seconds after the result lands, the camera's
   status line says **uploaded** — the clip has already been cut and sent.
6. Any screen with **Replays** turned on (every screen, by default) plays
   the clip once its own results overlay has shown, twice at half speed,
   and then goes back to what it was showing before.

![A replay clip playing on the audience display, right after the heat's results](assets/screenshots/instant-replay/04-replay-playback.png)
_The replay on an audience display — muted, full-screen, gone again after
two showings._

Nothing needs to be told which heat just ran, or when: the camera watches
the timer and the results on its own, and the clip finds its way to every
screen watching this race.

---

## The Camera Page

The status line under the preview says everything the camera is currently
doing:

> Listening to Main Track's timer · recording last 10s · last clip 2s ago

- **Listening to *(track)*'s timer** — which track's results this camera is
  watching. Since a race runs on exactly one track, this is set
  automatically, with nothing to choose.
- **recording last *N*s** — how much recent video it is currently holding, so it
  always has the last few seconds ready when a heat finishes. This climbs to
  about ten seconds and stays there.
- **last clip *time* ago** — when this camera's most recent clip was
  uploaded, so you can tell at a glance that it is still working.
- **uploading… / uploaded / upload failed** — appears briefly around each
  heat. A failed upload is retried automatically on the next result; nothing
  needs re-doing by hand.

If more than one camera is plugged into the same device (a laptop with a
built-in webcam and a USB one attached, say), a second dropdown lets you
choose which one to use.

**Show the replay here too** is a checkbox on the camera page itself — check
it and the camera's own screen also plays back the clip it just captured,
useful for checking the framing without needing a second device nearby.

---

## Aiming the Camera

Point the camera across the finish line, close enough that the cars filling
the frame are still readable at the resolution the device captures. A
straight-on view across all the lanes, a few feet back, works better than a
close-up on one lane — the replay is cut to cover every lane's own finish,
not just the winner's.

There is nothing to calibrate: the clip's timing comes from the track's own
timer, not from anything the camera detects in the picture. A camera aimed
slightly off, or catching a little too much or too little of the track, is
a framing problem to fix by moving it — it does not affect *when* the clip
starts or stops.

---

## Which Cameras Are Registered

Every camera that has opened its page shows up on the **Displays** panel,
alongside the audience screens — with a line saying which track it is
listening to in place of the view dropdown an ordinary screen gets, and a
note saying when its last clip landed.

![The Displays panel, with a camera row showing its track and last clip](assets/screenshots/instant-replay/02-displays-panel-camera.png)
_A camera row on the Displays panel — shows which track it is listening to,
and see at a glance that it is still uploading._

Race Control also shows a small badge for each registered camera, above the
lock banner, so the operator can tell a camera is still connected without
leaving the heat they are running.

![Race Control showing a camera badge](assets/screenshots/instant-replay/03-race-control-badge.png)
_"Finish line — connected, last clip 2s ago" — one badge per camera, on the
operator's own screen._

### Several Cameras

With more than one camera pointed at the same track, each row on the
Displays panel gets a small **↑ / ↓** beside its track line — pick which
camera's clip plays first when a heat has more than one. Both the replay a
display shows after a result and the camera menu in the replay pop-up window
(**▶**) (see [Keeping Clips Longer](#keeping-clips-longer) below) follow this
order.
Two cameras nobody has ever reordered still play in a fixed, stable order of
their own (there is always *some* order, never an arbitrary one) — the
arrows only matter once there is a reason to prefer one camera's angle over
another's.

---

## Turning Replays Off, Per Screen

Every ordinary display has its own **Replays** checkbox on the Displays
panel, on by default. Turn it off for a screen that should never show the
replay — a check-in kiosk at the door, say, or a screen dedicated to the
awards ceremony. It has no effect on a camera row, which has nothing of its
own to play back, and it has no effect on [highlights during a
break](#highlights-during-a-break) either — that is the operator's own
explicit choice for the break, not the ordinary after-heat replay this
checkbox controls.

Every screen plays each automatic replay twice, at half speed.

---

## Finish Frames and Slow Motion

Every replay — the one that plays automatically after a result, and one
opened on purpose from the ▶ (below) — shows a thin strip under the video
with a small lane marker for each car's finish. Click one (on a clip opened
on purpose; the automatic overlay's own strip is for looking at, not
clicking) and the video jumps to that instant and freezes, with the lane's
time overlaid — click again, or press the space bar, to keep playing from
there. While frozen, the **,** and **.** keys step one video frame at a
time, for lining a car up against the line exactly. Two cars that finish
close enough together stack their markers onto a second row of the strip
rather than overlapping, so every lane stays its own, separately clickable
marker.

![The replay pop-up window, frozen on a lane's finish with its time overlaid](assets/screenshots/instant-replay/12-finish-frame.png)
_Clicking Lane 3's marker froze the clip there and printed its time — the
same strip appears under every replay, clickable only on a clip somebody
opened to look at._

The last second before the first car crosses the line, through a moment
after the last one does, plays at the display's own slow-motion rate
automatically — the rest of the clip, including the lead-in, plays at
normal speed. That is the "slow it down" the automatic replay already
promised, aimed at the part of the clip actually worth slowing down rather
than the whole thing.

**These markers are placed from the timer's own times, not read off the
picture.** The camera syncs its clock with the timer over the network, and
video runs at about 30 frames per second, so expect each marker to land
within a frame or two of where a car actually crosses, not to the exact
pixel. A car whose finish falls outside what a particular camera's clip
captured (a second camera with a shorter buffer, say) simply gets no marker
on that camera's clip rather than one in the wrong place.

---

## Keeping Clips Longer

By default a clip only exists long enough to play once, right after its
heat: the moment the next heat starts, the old clip is gone. That is fine
for watching the room, but it means nobody can go back and replay heat 12
after the fact.

**System Settings → Advanced → Replays** has a **Keep replay clips**
checkbox that changes this. Turned on, a clip is kept — and every heat with
one gets a small **▶** you can click on the **Schedule** tab or in Race
Control's **Previous Heats** list to play it back, any time during the
event.

![The Replays setting in System Settings, with the two retention limits](assets/screenshots/settings/10-replays-retention.png)
_Keep replay clips, and the two ways to bound how many stick around._

Two optional limits go with it, and either, both, or neither can be set:

- **Keep the last _N_ heats' clips** — once more than N heats have a clip,
  the oldest one's clip (and any camera's clip for it) is deleted to make
  room. Leave blank for no limit on heat count.
- **Keep clips under _N_ MB total** — once the stored clips for a race pass
  this size, the oldest ones are deleted until the total is back under it.
  Leave blank for no size limit.

Leaving both blank keeps every clip for the whole event — fine for a short
event on a laptop with plenty of storage, though worth limiting on a
Raspberry Pi's SD card for a long day. If you re-run a heat, Trusty Track
keeps both the original clip and the re-run clip as long as that heat stays
within your limits. Deleting a heat or a round deletes its stored clips too.

### Replaying an Earlier Heat

Once the setting is on and a heat has at least one clip, a **▶** appears
next to it on the **Schedule** tab:

![A ▶ button on a heat row on the Schedule tab](assets/screenshots/instant-replay/06-schedule-replay-button.png)
_Click it to open that heat's clip — or, with more than one camera,
choose which one first._

Clicking it opens the same player a display uses, in a pop-up window: muted,
with a camera menu if more than one camera has a clip for that heat.
Race Control's **Previous Heats** list offers the identical button for a
heat that has just finished, without switching tabs.

### A Note on Privacy

Stored clips work the same way as racer photos: anyone on the local network
can watch them on a display without entering a PIN (see
[Roles and Permissions](reference/roles-and-permissions.md)). Because finish-line
videos may show children, keep that in mind on shared networks — turning on
**Keep replay clips** simply keeps those clips available for the rest of the
event instead of discarding them after the next heat. Stored clips are never
included in a backup (see
[Backups](reference/backups.md#what-a-backup-does-not-contain)), so restoring
a backup starts with no stored clips.

---

## Highlights During a Break

Once [stored clips](#keeping-clips-longer) are turned on and the race has at
least one, [taking a break](race-day.md#taking-a-break) offers a second
option beside the duration and the label: **Show replay highlights**. Turn
it on and every screen showing this race — not only the ones with their own
**Replays** setting turned on — spends the break looping the current
round's clips instead of the usual quiet preview of who races next.

![A break's overlay, playing a highlight clip with its caption and the countdown moved to a corner badge](assets/screenshots/instant-replay/11-intermission-highlights.png)
_"Show replay highlights" is checked by default whenever there is something
for it to play; the note underneath the checkbox says where to turn stored
clips on when there isn't._

The clips play fastest time first, muted, at normal speed, one after
another until the break ends — the same round-progress countdown stays in
the corner the whole time, so the room still knows when racing picks back
up. Each clip is captioned with the heat number, the winning car, and its
time. A round with more than ten heats plays only the ten most recent
rather than the whole afternoon.

If nothing has been stored for the current round yet — a break called
before its first heat's clip has landed — the checkbox is still there, but
the screen falls back to the ordinary next-up preview until a clip exists.

Race Control names what is playing on the break's own card ("Highlights: 8
clips from Round 2"), so the operator can tell at a glance whether the
reel is worth the wait.

---

## No Electronic Timer

A track running with **No Timer** (results typed in by hand) has no
"the gate just opened" moment for a clip to anchor to. On a track like that,
the camera instead cuts a fixed clip: about four seconds before the result
is recorded, through a short follow-through after. The camera's own status
line says so:
"no electronic timer — cutting a fixed clip around each result."

Aim for consistency rather than precision here — since the cut is not tied
to an actual gate-open event, the same margin applies to every heat
regardless of how long that particular heat actually took to run.

---

## Browser Requirements

| Browser | Supported |
| --- | --- |
| Chrome, Edge (desktop or Android) | Yes |
| Safari 16.4 or later (macOS) | Yes |
| iPhone / iPad on iOS 16.4 or later (Safari, Chrome, or Edge) | Yes (not yet verified on a physical iPhone) |
| Firefox | No |

On iPhone and iPad, every browser app uses Safari underneath, so switching
browser apps will not change whether replays work — what matters is having
iOS 16.4 or later.

The camera page checks this itself and says so plainly rather than failing
partway through a heat — open it in an unsupported browser and it explains
what to use instead before ever asking for camera permission. On an older
iPhone or iPad, the message tells you to update iOS rather than switch
browsers.

---

## Troubleshooting

**The camera page won't ask for permission / says HTTPS is required.**
Browsers only allow a web page to use the camera over a secure (`https://`)
connection, or on the same computer running Trusty Track (`localhost`).
Trusty Track uses HTTPS by default with a local self-signed certificate, so
this normally works out of the box. If HTTPS was turned off (or you are
running the Docker image, which uses plain HTTP by default), the camera page
tells you directly — either open the page on the computer running Trusty
Track, or turn HTTPS back on (see
[HTTPS, certificates, and plain HTTP](reference/roles-and-permissions.md#https-certificates-and-plain-http)).

**The preview stays black.**
Check that you are using one of the supported browsers above and that you
allowed camera permission when the browser asked.

**A heat finished and nothing uploaded.** Confirm the camera's status line
names the right track — a camera listening to the wrong track never sees
that track's results. If the status line says **upload failed**, it
retries automatically on the very next result; check the device still has
a network connection to the machine running Trusty Track.

**The clip never plays on a display.** Check that display's own **Replays**
checkbox on the Displays panel is turned on. A display reconnecting (a
reload, a dropped wifi connection) deliberately does not replay whatever
heat was current when it reconnects — only a heat finished *after* it is
back online.

**The public demo has no cameras.** Uploading a clip writes a file to disk,
the same reason the demo turns off photo uploads and **Keep replay clips** —
see [The Public Demo](demo.md).

---

## What's Next?

- [Observation & Audience Displays Guide](observation-displays.md) — every
  other thing an audience screen can show
- [Hardware Timer Guide](hardware-timer.md) — setting up the timer a
  replay's timing comes from
