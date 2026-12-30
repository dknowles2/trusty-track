# Race and track settings

Every field on the race form and the track card, and what each one does.

**On this page:** [The race](#the-race) ([Event](#event), [Scoring](#scoring),
[Check-in](#check-in), [Words and names](#words-and-names),
[Appearance](#appearance), [Displays](#displays), [Ties](#ties),
[Weight check](#the-weight-check), [QR code display](#qr-code-display),
[Car numbering](#car-numbering), [Locking a race](#locking-a-race)) ·
[Setup wizard & copying a race](#creating-a-race-the-setup-wizard) ·
[The track](#the-track) ([Lane colors](#lane-colors),
[Scale speed](#scale-speed), [No timer](#no-timer)) ·
[The organization](#the-organization) ·
[Names on public screens](#names-on-public-screens) ·
[The words on screen](#the-words-on-screen)

## The race

Set when you create a race (**+ Create New Race** on Home) and editable
afterward from **Edit race** at the top of the Roster page, from a race row's
**⋯** menu on Home, or from **Edit race** on Race Control. All three open the
same form.

**The edit form is in six sections**, listed down its left side: **Event**,
**Scoring**, **Check-in**, **Words and names**, **Appearance**, and
**Displays**. Pick the section holding the setting you want; **Save Changes**
saves every section at once. If a required field in another section is
missing (such as a blank name), the form jumps to that section and shows what
needs fixing.

The **+ Create New Race** form puts the first three sections on one page — it
is the last step of the [setup wizard](#creating-a-race-the-setup-wizard)
below. **Words and names**, **Appearance**, and **Displays** are hidden on
that first screen because you only need them when overriding your default
settings or customizing the optional QR code display later.

![The Edit Race Details dialog, with the section list down the left and the Scoring section up](../assets/screenshots/race-setup/11-edit-race-settings.png)
_The edit form open on **Scoring**. The other five sections are one click
away in the list on the left; **Save Changes** saves them all._

### Event

What the race is called, when and where it runs, and which track it runs on.

| Field | What it does |
| --- | --- |
| **Lock race** | Not offered until the race is created. Guards a finished race against accidental edits — see [locking a race](#locking-a-race) below. Placed first since a finished event is the usual reason to reopen this form |
| **Event Name** | Names the race everywhere. Must be unique |
| **Date & Time / Location** | Shown on the Home page and printed on pit passes |
| **Track / Timer** | Which track this race runs on. The track's lanes, timer, and records live in [System Settings](#the-track), not here — a track is shared by every race run on it |
| **Mix heats across every den** | Off by default; only offered once the race exists. Mixes heats from every den into one running order instead of running one den at a time — see [Running order across groups](running-order.md) |

### Scoring

How the standings are worked out, how ties are settled, and who takes which
trophy.

| Field | What it does |
| --- | --- |
| **Scoring** | **Timed**, **Points**, **Cumulative time**, or **Fastest single run** — see [Scoring](scoring.md). Choose before racing starts. Each option shows a one-line description underneath it. On a track with [no electronic timer](#no-timer), picking a time-based method shows a note reminding you to choose **Points** if you are judging finish order by eye instead of using a stopwatch |
| **Drop worst run(s)** | `0` is off. Drops each racer's worst counted results before scoring — only when everyone who has raced has the same number of runs, with at least one to spare; otherwise nothing is dropped and the standings say so. See [Drop the worst run](scoring.md#drop-the-worst-run) |
| **Ties** | How a tied score gets settled when it decides something — see [Ties](#ties) below |
| **Championship Finalists** | How many cars the wizard puts into the final, and how many speed trophies are automatically created on the [Awards](../awards.md) page once that final exists — 1st, 2nd, 3rd, and so on. Changing this later does not add or remove awards already created; see [The Championship Finalists number](championship-rounds.md#the-championship-trophies-number) |
| **Exclude championship winners from qualifying standings** | Off by default; only offered once the race exists. Once a championship round has a winner, that car stops counting toward the standings it qualified from, so the pack champion does not also keep their own den's trophy — see [Racing without being ranked](scoring.md#the-grand-finals-winner) |
| **At most one trophy per racer** | Off by default; only offered once the race exists. A racer who already holds a higher award is skipped for later ones, so a den trophy rolls down to the next-fastest car once its winner has taken an overall trophy — see [At most one trophy per racer](../awards.md#at-most-one-trophy-per-racer) |

### Check-in

How numbers are handed out, and what the scale checks.

| Field | What it does |
| --- | --- |
| **Car Numbering** | See [car numbering](#car-numbering) below |
| **Check car weights at inspection** | See [the weight check](#the-weight-check) below |

### Words and names

What this race calls things, and how much of a racer's name a public screen
shows. Neither option appears until the race is created, because both
override your default settings in System Settings.

| Field | What it does |
| --- | --- |
| **Use different words for this race** | See [the words on screen](#the-words-on-screen) below |
| **Override names on public screens for this race** | See [names on public screens](#names-on-public-screens) below |

**Auto-advance**, on the race screen itself, is also remembered per race:
when on, the screen moves to the next heat ten seconds after results land.

### Appearance

The look of the wall display and printed documents for this race. Neither
option appears until the race is created, because both override the default
themes set under **System Settings → Look & sound**.

| Field | What it does |
| --- | --- |
| **Display theme** | Overrides System Settings' Display theme for this race's wall screens and projector — see [Themes](themes.md#three-screens-three-choices) |
| **Printables theme** | Overrides System Settings' Printables theme for this race's pit passes, licenses, heat sheets, and certificates — see [Themes](themes.md#three-screens-three-choices) |

Choosing **Use System Settings default** (the default) keeps this race
following whatever you choose in System Settings, including later changes.
Choosing one of the seven themes — including **Field Uniform (default)** —
locks this race to that theme even if you change System Settings later. A
preview underneath each choice shows what this race will look like. The App
theme is not listed here because it is set per device.

### Displays

What the QR code display screen says. Neither field appears until the race is
created, since most races never assign the QR code display view.

| Field | What it does |
| --- | --- |
| **QR code headline (optional)** | See [QR code display](#qr-code-display) below |
| **Venue Wi-Fi guidance (optional)** | See [QR code display](#qr-code-display) below |

### Ties

Set when the race is created, and editable afterward from the **Scoring**
section of the edit form. Five choices appear in the **Ties** section next to
Scoring, each with a one-line description underneath:

| Choice | What it looks at | Who wins |
| --- | --- | --- |
| **Leave it shared** | Nothing — this is the default | Nobody: tied cars share the place, and you decide who advances or wins |
| **Fastest single heat** | Each tied car's single fastest heat | The lowest of those |
| **Lowest total time** | Each tied car's heat times, added up | The lowest total |
| **Countback** | Finishing places, not times: how many 1st-place heats, then 2nds, and so on | The most 1sts, then the most 2nds, and so on |
| **Head-to-head** | Only the heats where the tied cars raced each other | Whoever won more of those |

Each of the last four only works with certain scoring methods. If you pick
one that cannot help *this* race, the **Ties** section warns you right away
and explains why:

- **Fastest single heat** does nothing under **Fastest single run** scoring,
  where that is already what is being compared (even if worst runs are
  dropped).
- **Lowest total time** does nothing under **Cumulative time** scoring, where
  it is the score itself — *unless* worst runs are being dropped, in which
  case the raw total can still break a tie. It *does* work under **Timed
  (average)** if a disrupted round left two tied cars with different heat
  counts.
- **Fastest single heat** and **Lowest total time** cannot help on a
  **Points** race running with [no timer](#no-timer), because no times are
  recorded.

Nothing stops you from picking a method anyway; the warning is just there so
you know before race day. **Head-to-head** shows no warning, because whether
tied cars ever raced each other depends on the heats actually run; if they
never shared a heat, the tie stays shared.

Whichever method is chosen, it only breaks a tie when it actually decides
something — such as the last qualifying spot in a championship round or a
speed award — and only when the recorded results support an answer. See
[When two cars tie](scoring.md#when-two-cars-tie) for the full rules.

### The weight check

On by default at 5.0 oz — the near-universal pack rule. When a weight over
the limit is typed at check-in, the box turns red and says so.

- **It is a warning, never a refusal.** The car can still be checked in.
  The inspector at the table decides; the app makes the rule visible at the
  moment it matters.
- **The tolerance is 0.005 oz (half a hundredth of an ounce).** Desk scales
  disagree in the last decimal place: a car displaying 5.00 always passes a
  5.0 limit, and one displaying 5.01 never does.
- **A weight of zero means "not weighed"**, not "very light" — no checkmark,
  no warning.
- Turn the check off entirely if your pack does not weigh cars.

### QR code display

Two optional text fields in the **Displays** section of the race's edit
form — a headline (e.g., *"Scan to Vote for Best in Show!"*) and a line of
venue Wi-Fi guidance (e.g., *"Connect to the guest Wi-Fi first"*) — shown on
the full-screen **QR code** audience display view. Both are blank by default:
the screen uses a sensible default headline and shows no Wi-Fi line. See
[Audience display views](displays.md#qr-code) for what the screen shows and
which page the code opens.

### Car numbering

| Choice | How numbers are handed out |
| --- | --- |
| **Per Den** | **Auto number** fills from each den's own range — 100–199 for the first den, 200–299 for the next. The ranges are on each den in Manage Dens, and can be changed or cleared |
| **One sequence for all** | Sequentially from one starting number, regardless of den |
| **Manual** | You type every number yourself; **Auto number** leaves the race alone. Duplicates are allowed — which is why the check-in scanner's car number box only matches when exactly one racer holds the number |

**Auto number never hands out a number another racer already holds**, whether
you select everyone or just a few — numbers held by racers outside your
selection are skipped, not overwritten. Selecting a handful of latecomers and
clicking **Auto number** numbers only them, leaving everyone else's numbers
untouched.

Two dens' ranges cannot overlap — setting one up on the Dens step, or editing
it afterward in Manage Dens, is refused with a message naming both dens if
their ranges collide. This does not apply to Manual numbering, where sharing
a number is allowed.

**The setup wizard's Dens step gives each den its own block of numbers** by
default, so a race created there starts on **Per Den** numbering so those
ranges are used right away. If you clear every den's range on that step, or
start from a blank list, the race uses **One sequence for all** numbering instead.

**Typing a number already on the roster is a warning, not a refusal.** Add
Racer and Edit Racer show a note naming who already holds the number under
any numbering strategy, without blocking the save. Under Manual numbering
this is expected; under Per Den or One sequence for all it helps catch a typo before
check-in.

### Locking a race

Once an event has concluded, **Lock race** guards against an accidental
edit — such as a stray click on a shared laptop weeks later — rather than
acting as a security control. The quickest way is the race's **⋯** menu on
the Home page, which toggles it with a confirmation; it is also the first
control in the edit form's **Event** section. It is not offered while
creating a race, only afterward.

While a race is locked:

- Scheduling, results, racer registrations, and awards cannot be changed.
  Every screen that would change one of those shows a **Locked** badge and
  explains why its controls are disabled.
- The race stays fully readable — the roster, standings, stats, and every
  audience display keep working as before.
- **Voting** and the audience displays are unaffected — displays are
  controlled separately, and voting is controlled by its own **Voting is
  open** switch.
- **Deleting the race is still allowed**, but requires typing the race's
  exact name to confirm instead of a simple yes/no prompt.
- **A break already under way can still be paused, resumed, or ended.**
  Starting a fresh break is not offered while locked, but you can always
  clear an active break countdown screen.
- Unlocking is always available from the same checkbox, now labeled **Unlock
  race**, at the top of the edit form's **Event** section or from the race's
  **⋯** menu on Home.

A locked race is marked with a **Locked** badge on Home's race list, in the
race selector at the top of every screen, and on Race Control's header.

## Creating a race: the setup wizard

**+ Create New Race** opens a short wizard rather than a bare form, so a
race starts with its dens already created and its words already chosen.
**Next** and **Back** move between steps; nothing is saved until you click
**Create Race** on the last step.

| Step | What it asks |
| --- | --- |
| **Start** | Only once a race already exists: **Start from scratch**, or **Copy settings from a previous race** (below). |
| **Kind of event** | What is being raced — **Pinewood Derby** (cars), **Space Derby** (rockets), or **Raingutter Regatta** (boats). Who is holding it — **Cub Scouts**, **Awana**, **A school**, or **Something else**. For Cub Scouts, whether it is **one pack's own derby** or **a district or council derby**. The line at the bottom shows which three words the race will use. |
| **Dens** | A ready-made list from those answers, to adjust: the six Cub Scout ranks (Lion through Arrow of Light, each in its rank color, each with a Category to match) for a pack or district; Awana's Cubbies, Sparks, T&T, Trek, and Journey; or a blank list for a school or other group. Rename, recolor, add, or remove groups; each gets the next free block of 100 car numbers, which you can clear. An empty list is fine for a race without groups. |
| **Details** | The race form — everything under [The race](#the-race) above. |

**Only words that differ from your defaults are saved per race.** A pack
Pinewood Derby already matches the default "Pack", "Den", and "Car" words in
System Settings, so it continues following System Settings automatically. A
Space Derby, school race, or district derby saves its own words for that
race (the same as checking **Use different words for this race** under
[The words on screen](#the-words-on-screen)).

| Answer | Organization | Racing group | Vehicle |
| --- | --- | --- | --- |
| Cub Scouts, one pack's own derby | Pack | Den | — |
| Cub Scouts, a district or council derby | District | Rank | — |
| Awana | Club | Group | — |
| A school | School | Grade | — |
| Something else | Organization | Group | — |
| Pinewood Derby | — | — | Car |
| Space Derby | — | — | Rocket (with the rocket picture) |
| Raingutter Regatta | — | — | Boat (with the boat picture) |

These are starting points, not rules: every word can be changed on the edit
form afterward, and every den on the **Dens** step or from **Manage Dens**.

### Copying a previous race

Once any race exists, the wizard's first step offers **Copy settings from a
previous race**. Pick a race from the list to skip the event-type questions
and go straight to its dens, with its settings filled in.

**Copied:** every den (name, color, Category, and car number range); the
scoring method, **Drop worst run(s)**, **Ties**, and **Championship
Finalists**; the car numbering strategy and start number; the weight limit (or
no weight check); the race's custom words, if any; the location; **the round
plan** (how the qualifying round was run and each championship round that
followed it); and every award's name, kind, and rule — with no winners
assigned yet. An award tied to a specific den or round follows that den or
round across, as long as the round plan is copied too.

The **Details** step shows a one-line summary of the round plan — e.g.,
"Rounds: 1 qualifying (General, 2 runs per lane) → Championship (top 3) —
from *last year's race*" — beside a **Copy the rounds too** checkbox (checked
by default). Unchecking it creates the race with no rounds, ready for the
round wizard. The **Dens** step, one screen earlier, lists which awards will
be copied and which will not (such as awards tied to a den you removed or to
a run-off heat).

**Not copied:** the name and date; the roster, check-in, photos, heats,
results, and votes; award winners; the QR code display text; post-creation
settings (interleaving, trophy rules, public name overrides); and the race
lock. A race that followed your default System Settings words continues to
follow them when copied.

![The Start step with Copy settings from a previous race chosen and last year's derby picked, listing the six dens it will copy](../assets/screenshots/getting-started/03-new-race-copy.png)
_Copying last year's derby: its six dens come across, and the form opens on
its scoring and numbering. The roster does not — that is this year's._

## The track

Tracks live in **System Settings** and are shared between races — the track
is hardware in the room, so a venue running two races has the same track in
both.

| Field | What it does |
| --- | --- |
| **Track Name** | Names it in race forms and settings |
| **Lanes** | How many lanes the track has. Schedules are built for this — lowering it mid-event brings existing heats into line; see [turning down a track's lane count](mid-race-changes.md#turning-down-a-tracks-lane-count) |
| **Lanes in service** | Sits directly under Lanes. Uncheck a lane that has stopped working. Unlike the rest of the card, this **saves the moment you click it** — see [a lane stops working](mid-race-changes.md#a-lane-stops-working) |
| **Length (Feet)** | How far a car travels down the track — used to work out [scale speed](#scale-speed), if turned on |
| **Timer Type** | Fake, USB timer plugged into the Trusty Track computer, USB timer plugged into another computer (via browser), or no timer at all — see [Timers](timers.md#the-four-timer-types) and [No timer](#no-timer) below |
| **Serial Port** | Almost always blank. Fill it only to force a specific port (for example, `COM3` on Windows or `/dev/ttyUSB0` on Linux/Mac); it is then used exactly as typed |
| **Timer Model** | Almost always *Detect automatically*. See [the model picker](timers.md#the-timer-model-picker) |
| **This track has a remote start gate** | Enables the on-screen gate release, if the timer supports it — see [the remote start gate](timers.md#the-remote-start-gate) |
| **The timer's cable is wired backwards** | Flips every result so the timer's lane 1 matches the track's highest lane, instead of rewiring the timer or renumbering the track — see [reverse lane numbering](timers.md#reverse-lane-numbering) |
| **Lane colors (optional)** | Match each lane to the color painted or taped on the physical track — see [Lane colors](#lane-colors) below |
| **Track records from past years** | Records from before Trusty Track, entered by hand for the Stats page's record board. Saves as soon as you add one — see [the track record](stats-and-exports.md#the-track-record) |

Note the difference in saving between the two lane rows: **Lanes in service**
applies immediately when clicked (so you can disable a broken lane mid-race),
while **Lane colors** saves along with the rest of the card when you click
**Save Settings**.

### Lane colors

Most physical pinewood derby tracks paint or tape each lane a different
color, so volunteers call cars by color ("put car #12 in the blue lane").

A small color selector sits under **Lane colors** on the track's card, one
per physical lane. **Use standard colors** fills in the usual
red/white/blue/yellow (plus green/orange for six lanes) as a starting point;
you can adjust any lane's color afterward or click **Clear all** to go back
to plain numbers. Lane colors save when you click **Save Settings**.

Leave every lane blank if you do not want colors — this setting is completely
optional.

Once set, a small colored dot appears beside the lane number on the Race
screen, On Deck, audience displays, and the printed heat sheet. The lane
number is always printed beside the dot so black-and-white printouts and
color-blind readers can still read every lane. See
[Audience display views](displays.md#lane-colors) and
[Printed documents](printing.md#the-heat-sheet).

If the timer's cable is wired backwards, lane colors still follow the track's
own numbering, not the timer's — correcting the cable does not move the paint
on the track.

### Scale speed

The question every scout asks after a heat is how fast that was in *real*
miles per hour. A pinewood derby car is a scale model — about 7 inches long
compared to a full-size car's roughly 175 inches — so its heat time and the
track's length let Trusty Track estimate the real-world speed. A typical
3-second run down a 40-foot track is about 200 MPH.

Check **Show scale speed** beside Length (Feet) on the track's card to turn
it on. A **Scale** field appears underneath, prefilled with **25** (the
standard 1:25 ratio for a BSA pinewood derby car). Change that ratio for a
Space Derby rocket or Raingutter Regatta boat, or leave the box unchecked if
you do not want scale speed shown.

Scale speed requires both the checkbox turned on **and** a track length
entered. When both are set, the speed appears beside each heat's time on the
[Projector view and Last heat's times view](displays.md#the-ten-views), and
the fastest heat of the race gets a "Top scale speed" line on the
[Stats page](stats-and-exports.md#top-moments).

On a track with [no electronic timer](#no-timer), the card notes that scale
speed still needs recorded times — a stopwatch-timed race works, while a
Points race judged by eye never records times, so no scale speed appears.

### No timer

Not every pack owns an electronic timer. Choosing **No timer — I'll enter
results by hand** stops the Race screen from trying to connect to a timer and
hides timer status messages. The main button on each heat becomes **Enter
Results**, opening the manual result form — times for a Timed race, or
finishing places for a Points race (see [Scoring](scoring.md#points)).

If you are calling the finish by eye with no stopwatch, choose **Points** as
your scoring method. **Timed**, **Cumulative time**, and **Fastest single
run** expect typed times (such as from a stopwatch) and do not show a
**Place** column; both the setup wizard and the race form remind you of this
if you pick a time-based method on a no-timer track.

This is different from the **Fake Timer**, which invents finishing times for
practice runs. **No timer** never invents anything — every result is exactly
what you type in.

The [Free Race](../free-race.md) screen follows the same rule, except it
always asks for finishing order rather than times (since free races are
exhibition runs and are never scored).

The **Timer Model**, **Serial Port**, **This track has a remote start gate**,
and **The timer's cable is wired backwards** fields are hidden when **No
timer** is selected.

![Timer Type dropdown with No Timer selected](../assets/screenshots/settings/07-no-timer-selected.png)
_The timer section of a track's card, with **No timer — I'll enter results by hand** chosen from the Timer Type dropdown._

## The organization

**Organization Name** in System Settings — your pack's name, shown in the
header and printed on documents. The **Access** panel on the same page holds
the PINs; see [Roles and permissions](roles-and-permissions.md).

## Names on public screens

The audience displays, printables, and standings export can show less of a
racer's name than the roster does — useful when standings are shown on a gym
wall or emailed out and you want to limit showing children's full names.

| Choice | Shows | For |
| --- | --- | --- |
| Full name | Jordan Mitchell | The default |
| First name and last initial | Jordan M. | The common choice for public screens |
| First name only | Jordan | Packs whose policy does not allow last names on public screens |

**This applies to:** the projector, slideshow, and award ceremony; pit
passes, driver's licenses, heat sheets, results sheets, and certificates; and
the standings spreadsheet (CSV) export. It does **not** change the roster,
check-in, Race Control, the activity log, or printed check-in codes —
volunteers running those screens need full names to find the right child in
line.

**It also hides racer portraits on audience displays.** Showing a child's
photo beside "Jordan M." still identifies them, so picking anything other
than Full name hides racer portraits on public screens (showing the car photo
or the racer's initials instead). *Car* photos are never hidden, and
printables keep racer photos since pit passes are handed directly to the
child.

**Set the default** in **System Settings → General** under **Names on public
screens**. **To override it for one race**, check **Override names on public
screens for this race** in the **Words and names** section of the race's edit
form and pick a choice (including Full name if your default abbreviates).
Unchecking the box returns to using your System Settings default.

## The words on screen

Trusty Track is built for Cub Scout Pinewood Derby, so "Den", "Pack", and
"Car" are the built-in words for a racing group, the organization, and the
vehicle. A school, AWANA club, 4-H group, Space Derby, or Raingutter Regatta
can rename all three everywhere in the app — roster, standings, printouts,
and audience displays.

Each word has a singular and plural form:

| Word | Default | Replaces |
| --- | --- | --- |
| Racing group | Den / Dens | "Den", **Manage Dens**, **Per Den** numbering, the Den column on the roster, standings, and printouts |
| Organization | Pack / Packs | "Pack", the qualifying round's **All Pack** format |
| Vehicle | Car / Cars | "Car", car numbers on the roster and check-in, "Fastest Car" on the awards screen, and the vehicle word on printouts |

**Set the default** in **System Settings → General**. Two quick questions
(what is being raced and who is holding it) fill in the six word boxes below
and turn on **Use different words for "Den", "Pack" and "Car"** for you.

![The terminology picker in System Settings with "Space Derby" and "A school" chosen, and the six boxes below it filled in with "Grade"/"Grades", "School"/"Schools" and "Rocket"/"Rockets", with the vehicle picture set to Rocket](../assets/screenshots/settings/09-terminology.png)
_Answering the two questions — here, a Space Derby run by a school — fills in
the six boxes below: a singular and plural for each word, plus the vehicle
picture underneath._

**To customize individual words**, edit any of the six text boxes directly.
If you turn the checkbox on without answering the two questions above, the
six boxes start prefilled with "Den", "Pack", and "Car" so none start blank.
Answering the two questions again later replaces whatever is currently in the
boxes.

**To use different words for one race** — for example, running both a pack
derby and a school derby on the same computer — answer the **Kind of event**
step in the [setup wizard](#creating-a-race-the-setup-wizard), or open the
race's edit form, go to **Words and names**, and check **Use different words
for this race**.

**Unchecking the box returns to your default words** from System Settings (or
the built-in Scouting words). Empty words are not allowed — if any box is
blank, the form highlights it and asks you to fill it in before saving.

**The vehicle picture** (car, rocket, or boat) sits under the vehicle word
boxes as three picture buttons so you can preview each one. It is independent
of the word: renaming "Car" to "Speedster" keeps your chosen picture, and
picking the rocket picture does not change the word. The small picture prints
on pit passes and on the header of heat sheets and results sheets (not on
certificates).

**One label stays fixed for everyone: Category**, the field on a racing
group where a Cub Scout rank or school grade goes (see
[Adding a New Den](../race-setup.md#adding-a-new-den)). Its suggestions still
adapt to your words: Pack/Den (or District/Rank) suggests the six Cub Scout
ranks, Club/Group suggests Awana groups, and any other words let you type
your own freely.
