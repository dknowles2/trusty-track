# Timers

The reference for electronic finish lines: which models work, how detection
works, what each state means, and the remote start gate. For the setup
walkthrough, see [Connecting a Hardware Timer](../hardware-timer.md).

## Which timers work

| Timer | Found automatically? | How well tested |
| --- | --- | --- |
| **Micro Wizard K1 / K2 / K3 / Q1 / Q2** (FastTrack) | Yes | Checked against recordings of a real device |
| Derby Timer | Yes | Checked against recordings of a real device |
| PDT | Yes | Checked against recordings of a real device |
| Bert Drake | Yes | Built from the manual only (not yet tested on a real timer) |
| The Judge | Yes | Built from the manual only (not yet tested on a real timer) |
| "The Champ" (SmartLine / BestTrack) | Yes | Built from the manual only (not yet tested on a real timer) |
| "The Champ" (SRM) | Yes | Built from the manual only (not yet tested on a real timer) |
| JIT Racemaster | Yes | Built from the manual only (not yet tested on a real timer) |
| NewBold DT / TURBO / DerbyStick | **No — pick it by hand** | Built from the manual only (not yet tested on a real timer) |
| Bill V's Derby Timer | Yes | Built from the manual only (not yet tested on a real timer) |
| Derby Magic (19200 baud) | Yes | Built from the manual only (not yet tested on a real timer) |
| Derby Magic (9600 baud) | Yes | Built from the manual only (not yet tested on a real timer) |
| FastTrack P-series | **No — pick it by hand** | Built from the manual only (not yet tested on a real timer) |

Derby Magic timers come in two communication speeds (19200 and 9600 baud);
Trusty Track checks both automatically, so you do not need to know which
version you have.

**None of these has run a real heat on real hardware yet** — including the
Micro Wizard. Recordings are stronger evidence than a manual, but they are
still not a live run.
[Running the two-minute test](../hardware-timer.md#testing-your-timer-and-telling-us)
and sending the report is the most useful contribution a timer owner can
make. The timer check page shows each model's testing status in a yellow
note.

Other models are not supported yet. If yours is missing,
[open a request on GitHub](https://github.com/dknowles2/trusty-track/issues)
with the model name (and its manual, if you have it).

## The four timer types

Chosen per track in **Settings → Tracks**, on the track's card under **The
timer**:

| Setting | What it means |
| --- | --- |
| **Fake Timer (Simulated — for practice)** | No hardware. Trusty Track makes up times. See the [Fake Timer guide](../fake-timer.md) |
| **USB timer plugged into the Trusty Track computer** | The timer's USB cable goes into the machine running Trusty Track. Prefer this when you have the choice — nothing depends on which laptop is open |
| **USB timer plugged into another computer (via browser)** | The timer plugs into the computer you operate from, and the browser passes what it says along. Needs Chrome or Edge |
| **No timer — I'll enter results by hand** | There is no electronic timer at all. See [Race and Track Settings](race-settings.md#no-timer) |

## How detection works

- With **Serial Port** left blank, Trusty Track checks each USB socket in
  turn, asks whatever is plugged in to identify itself, and connects to the
  one that answers.
- A port entered by hand is used exactly as typed — no searching. Only USB
  ports are searched automatically, so a timer on a built-in serial port
  needs its path entered (for example, `COM1` on Windows or `/dev/ttyS0` on
  Linux).
- On the browser connection, the browser asks you to pick the port the
  first time; identification then works the same way. If nothing Trusty
  Track recognizes answers within about ten seconds, a Micro Wizard is
  assumed.

### The Timer Model picker

**Detect automatically** works for eleven of the thirteen models. Pick one
yourself when:

- **Yours is the NewBold family.** It never announces itself and talks at a
  different speed from every other supported timer; picking it tells Trusty
  Track to use that speed.
- **Yours is a FastTrack P-series.** It does not report its name, so
  automatic detection cannot recognize it.
- **You would rather it did not search.** Detection sends a short question
  to everything plugged in. Harmless as far as anyone knows, but picking a
  model skips the asking.

Picking a model does not say where the timer is plugged in. With the port
blank, Trusty Track still searches USB ports — for that timer only.

## One connection at a time

On a browser-connected timer, only one browser tab can control the timer at
a time. If you connect from a second tab or reload the page before the old
connection closes, the newer tab takes over and the older tab shows a
message that another connection took over. If a tab unexpectedly shows the
timer as disconnected, check whether another tab or computer is connected to
it.

## What each state means

| State | What it means |
| --- | --- |
| **Ready** | The timer answered and is waiting for a heat. This is what you want. |
| **Not connected** | Trusty Track cannot see a timer. Check the cable, then search again — or, for a browser-connected timer, press **Connect Hardware Timer**. |
| **Connected, waiting for timer to respond** | Something is plugged in but has not said what it is. Trusty Track keeps asking. If this never clears, whatever is plugged in is probably not the timer. |
| **Armed** | Lanes are set and the timer is waiting for the start gate. |
| **Staged** | The start gate is closed with cars behind it. |
| **Racing** | The gate opened and the timer is counting. |
| **Results overdue** | The race started but no finish was reported — usually a car that never reached the finish line. **Finish Heat Now** makes the timer report what it has. |
| **Connection problem** | The connection failed, or a heat's results could not be saved. The reason is shown on the page. If a heat just finished, its times are still shown — read them off the screen and enter them with **Enter Results**. |

## The serial log

Beneath each timer on the check page, and on the race screen, is the
conversation between Trusty Track and the device. You never need to read it
— it exists so a problem can be *sent* rather than described. Lines marked
`→` are Trusty Track talking; `←` is the timer answering. Arrows going out
with nothing coming back means the cable or the port is wrong. For developers
or curious readers, annotated examples of a healthy conversation are in the
[technical design notes](../design.md#54-reading-the-serial-log).

## Test runs

**Start a test run** on the timer check page readies every lane without
affecting any race: it sends the same commands as a real heat, and **records
nothing anywhere** — no heat, no results, no log entry. It is disabled while
a real heat is waiting on the timer, so a test run cannot interrupt race day.

**Download the report** packages the timer's model, settings, and the full
serial conversation into a file. It contains nothing about your pack or
your racers, and it is exactly what a fix is built from.

## The remote start gate

Some tracks have an electric start-gate release (solenoid) wired to the
timer. A **Release Start Gate** button appears on the race screen when
**both** of these hold:

1. **The track has the hardware** — **This track has a remote start gate**
   is checked on the track's card. The timer cannot report whether the
   release is fitted; on a Micro Wizard it is a separately-sold accessory,
   and without it the command is accepted and quietly ignored.
2. **The timer model supports it.** The Micro Wizard, PDT, and both Derby
   Magic models do; the other nine do not.

The button only appears while a heat is ready on the timer. Releasing the
gate with no heat ready would send cars down a track nothing is timing, and
those runs cannot be recovered.

**This has not been tested against hardware.** It is the only feature here
that moves something physical — try it with an empty track first.

## Reverse lane numbering

A finish-line timer is wired to its lanes in whatever order the installer
happened to plug it in. If that order runs opposite to the way the track
itself is numbered on the wall, every result lands on the wrong car — lane
1's time is reported for the car in lane 4, and so on.

Check **The timer's cable is wired backwards** on the track's card under
**Timer** instead of rewiring the timer or renumbering the track. From that
point on, every future heat recorded by the timer is flipped so lane 1 on
the wall matches lane 1 in the results (heats already recorded are not
changed). Off by default; existing tracks are unaffected until you turn it
on.

This is done inside Trusty Track rather than on the timer hardware, so it
works the same way for every supported model.

## Other capabilities

The timer check page shows an informational-only **Supported features (per manufacturer)** list
describing extra hardware features mentioned in some timer manuals:

| Model | Indicates timing started | Countdown clock | Photo-finish trigger |
| --- | --- | --- | --- |
| Micro Wizard K1 / K2 / K3 / Q1 / Q2 (FastTrack) | Yes | Yes | No |
| "The Champ" (SmartLine / BestTrack) | No | No | Yes (double-sided units only) |
| Derby Timer, PDT, Bert Drake, The Judge, JIT Racemaster, NewBold, Bill V's Derby Timer, Derby Magic (either baud rate), FastTrack P-series, "The Champ" (SRM) | No | No | No |

- **Indicates timing started:** the timer reports the instant a run begins
  (moving the heat from *Staged* to *Racing*) instead of Trusty Track
  checking the gate repeatedly.
- **Countdown clock:** the timer runs its own countdown display before gate
  release. Trusty Track does not control it.
- **Photo-finish trigger:** the timer can trigger an external camera using a
  separate wire outside the USB/serial cable. Trusty Track does not read or
  use that signal.

Like the testing column above, these are claims from manufacturer manuals
and most have not been verified on a real device. The Micro Wizard's two
features are documented for the K2F, K3F, Q1, and Q2 variants, and appear
for the whole Micro Wizard family.
