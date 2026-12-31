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

- A device with a camera. A phone propped on a tripod or a stack of books
  works fine, and so does a laptop's built-in webcam.
- **Chrome, Edge, or Safari (16.4 or later).** Firefox is not supported; see
  [Browser requirements](#browser-requirements) below.
- Nothing to install. The camera page opens right in the browser, like the
  audience display.

---

## The Happy Path

1. On the device that will hold the camera, open **Displays** in the race
   navigation row and scan the **Connect a camera** code (the second code,
   next to the one a wall display uses). It opens the camera page directly
   and already includes the race's track, so there is nothing to choose. If
   the race doesn't have a track set yet, the block says so instead of
   showing a code; pick one on the race's own **Edit race** form first.

   ![The Connect a screen and Connect a camera cards, side by side](assets/screenshots/instant-replay/13-connect-devices.png)
   _Under **Other devices**: a code for a wall display or check-in tablet on
   the left, and the camera's own code on the right._

2. The browser asks for camera permission. Allow it, and a live preview
   appears.
3. The status line under the preview already shows which track this camera
   is listening to, set automatically from the code.
4. Aim the camera at the finish line (see [Aiming the camera](#aiming-the-camera)
   below) and prop it up. Leave the page open.

![The camera page, watching a track and ready to capture](assets/screenshots/instant-replay/01-camera-page.png)
_The camera page: the track it is listening to and a status line saying
what it is doing. A real camera also shows a live preview above the status
line._

5. Race a heat as normal. A few seconds after the result lands, the camera's
   status line says **uploaded**, meaning the clip has been cut and sent.
6. Any screen with **Replays** turned on (every screen, by default) plays
   the clip once its own results overlay has shown, twice at half speed,
   and then goes back to what it was showing before.

![A replay clip playing on the audience display, right after the heat's results](assets/screenshots/instant-replay/04-replay-playback.png)
_The replay on an audience display: muted, full-screen, and gone again after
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

Check **Show the replay here too** on the camera page if you want the
camera's own screen to play back each clip it captures. This is useful for
checking the framing without a second device nearby.

---

## Aiming the Camera

Point the camera across the finish line, close enough that the cars filling
the frame are still readable at the resolution the device captures. A
straight-on view across all the lanes, a few feet back, works better than a
close-up on one lane, because the replay covers every lane's finish.

There is nothing to calibrate, since the clip's timing comes from the track's
own timer rather than image detection. If the camera is aimed slightly off or
catches too little of the track, just move it to fix the framing; it does not
affect *when* the clip starts or stops.

---

## Which Cameras Are Registered

Every open camera appears on the **Displays** panel alongside the audience
screens. Instead of a view dropdown, it shows which track it is listening to
and when its last clip landed.

![The Displays panel, with a camera row showing its track and last clip](assets/screenshots/instant-replay/02-displays-panel-camera.png)
_A camera row on the Displays panel, showing which track it is listening to
and when its last clip uploaded._

Race Control also shows a small badge for each registered camera, above the
lock banner, so the operator can tell a camera is still connected without
leaving the heat they are running.

![Race Control showing a camera badge](assets/screenshots/instant-replay/03-race-control-badge.png)
_"Finish line — connected, last clip 2s ago": one badge per camera on the
operator's own screen._

### Several Cameras

With more than one camera pointed at the same track, each row on the
Displays panel gets a small **↑ / ↓** beside its track line so you can pick
which camera's clip plays first when a heat has more than one. Both the replay
a display shows after a result and the camera menu in the replay pop-up window
(**▶**) (see [Keeping Clips Longer](#keeping-clips-longer) below) follow this
order.
Even if you never reorder them, two cameras still play in a fixed, stable
order. You only need the arrows when you prefer one camera's angle over
another's.

---

## Turning Replays Off, Per Screen

Every ordinary display has its own **Replays** checkbox on the Displays
panel, on by default. Turn it off for a screen that should never show
replays, such as a check-in kiosk at the door or a screen dedicated to the
awards ceremony. It has no effect on a camera row (which has nothing of its
own to play back) or on [highlights during a break](#highlights-during-a-break),
which you choose explicitly when starting a break.

Every screen plays each automatic replay twice, at half speed.

---

## Finish Frames and Slow Motion

Every replay (both automatic after-heat replays and clips opened on purpose
from the ▶ button below) shows a thin strip under the video with a small lane
marker for each car's finish. On a clip opened on purpose, click any marker to
jump to that instant and freeze the video with the lane's time overlaid. Click
again, or press the space bar, to resume playback. (On the automatic overlay,
the strip is view-only.) While frozen, the **,** and **.** keys step one video
frame at a time, for lining a car up against the line exactly. Two cars that
finish close enough together stack their markers onto a second row of the
strip rather than overlapping, so every lane stays its own, separately
clickable marker.

![The replay pop-up window, frozen on a lane's finish with its time overlaid](assets/screenshots/instant-replay/12-finish-frame.png)
_Clicking Lane 3's marker froze the clip and overlaid its time. The same strip
appears under every replay, and is clickable when you open a clip on purpose._

The last second before the first car crosses the line, through a moment
after the last one does, plays at the display's slow-motion rate
automatically, while the rest of the clip plays at normal speed. That slows
down the part of the clip that matters rather than the whole thing.

**These markers are placed from the timer's own times rather than read off the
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
checkbox that changes this. When turned on, clips are kept, and every heat
with a clip gets a small **▶** you can click on the **Schedule** tab or in
Race Control's **Previous Heats** list to play it back any time during the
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

Leaving both blank keeps every clip for the whole event. That is fine for a
short event on a laptop with plenty of storage, though it is worth setting a
limit on a Raspberry Pi's SD card for a long day. If you re-run a heat,
Trusty Track keeps both the original clip and the re-run clip as long as that
heat stays within your limits. Deleting a heat or a round deletes its stored
clips too.

### Replaying an Earlier Heat

Once the setting is on and a heat has at least one clip, a **▶** appears
next to it on the **Schedule** tab:

![A ▶ button on a heat row on the Schedule tab](assets/screenshots/instant-replay/06-schedule-replay-button.png)
_Click it to open that heat's clip, or choose which camera to view if more
than one recorded it._

Clicking it opens the same player a display uses, in a pop-up window: muted,
with a camera menu if more than one camera has a clip for that heat.
Race Control's **Previous Heats** list offers the identical button for a
heat that has just finished, without switching tabs.

### A Note on Privacy

Stored clips work the same way as racer photos: anyone on the local network
can watch them on a display without entering a PIN (see
[Roles and Permissions](reference/roles-and-permissions.md)). Because finish-line
videos may show children, keep that in mind on shared networks. Turning on
**Keep replay clips** keeps those clips available for the rest of the event
instead of discarding them after the next heat. Stored clips are never
included in a backup (see
[Backups](reference/backups.md#what-a-backup-does-not-contain)), so restoring
a backup starts with no stored clips.

---

## Highlights During a Break

Once [stored clips](#keeping-clips-longer) are turned on and the race has at
least one, [taking a break](race-day.md#taking-a-break) offers a second
option beside the duration and the label: **Show replay highlights**. Turn
it on and every screen showing this race (even screens with their own
**Replays** setting turned off) spends the break looping the current
round's clips instead of the usual quiet preview of who races next.

![A break's overlay, playing a highlight clip with its caption and the countdown moved to a corner badge](assets/screenshots/instant-replay/11-intermission-highlights.png)
_"Show replay highlights" is checked by default whenever there is something
for it to play; the note underneath the checkbox says where to turn stored
clips on when there isn't._

The clips play fastest time first, muted, at normal speed, one after
another until the break ends. The round-progress countdown stays in the
corner the whole time so the room still knows when racing picks back up.
Each clip is captioned with the heat number, the winning car, and its time.
A round with more than ten heats plays only the ten most recent rather than
the whole afternoon.

If nothing has been stored for the current round yet (such as a break called
before its first heat's clip has landed), the checkbox is still there, and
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

Aim for consistency rather than precision here. Since the cut is not tied
to an actual gate-open event, the same margin applies to every heat
regardless of how long that heat took to run.

---

## Browser Requirements

| Browser | Supported |
| --- | --- |
| Chrome, Edge (desktop or Android) | Yes |
| Safari 16.4 or later (macOS) | Yes |
| iPhone / iPad on iOS 16.4 or later (Safari, Chrome, or Edge) | Yes (not yet verified on a physical iPhone) |
| Firefox | No |

On iPhone and iPad, every browser app uses Safari underneath, so switching
browser apps will not change whether replays work; what matters is having
iOS 16.4 or later.

The camera page checks this itself and says so plainly rather than failing
partway through a heat. Open it in an unsupported browser and it explains
what to use instead before asking for camera permission. On an older iPhone
or iPad, the message tells you to update iOS rather than switch browsers.

---

## Troubleshooting

**The camera page won't ask for permission / says HTTPS is required.**
Browsers only allow a web page to use the camera over a secure (`https://`)
connection, or on the same computer running Trusty Track (`localhost`).
Trusty Track uses HTTPS by default with a local self-signed certificate, so
this normally works out of the box. If HTTPS was turned off (or you are
running the Docker image, which uses plain HTTP by default), the camera page
tells you directly: either open the page on the computer running Trusty
Track, or turn HTTPS back on (see
[HTTPS, certificates, and plain HTTP](reference/roles-and-permissions.md#https-certificates-and-plain-http)).

**The preview stays black.**
Check that you are using one of the supported browsers above and that you
allowed camera permission when the browser asked.

**A heat finished and nothing uploaded.** Confirm the camera's status line
names the right track, because a camera listening to the wrong track never
sees that track's results. If the status line says **upload failed**, it
retries automatically on the very next result; check the device still has
a network connection to the machine running Trusty Track.

**The clip never plays on a display.** Check that display's own **Replays**
checkbox on the Displays panel is turned on. A display that reconnects after
a reload or dropped wifi connection skips the heat that was current when it
reconnected, and only plays heats finished *after* it is back online.

**The public demo has no cameras.** Uploading a clip writes a file to disk,
which is the same reason the demo turns off photo uploads and **Keep replay
clips** (see [The Public Demo](demo.md)).

---

## What's Next?

- [Observation & Audience Displays Guide](observation-displays.md) — every
  other thing an audience screen can show
- [Hardware Timer Guide](hardware-timer.md) — setting up the timer a
  replay's timing comes from
