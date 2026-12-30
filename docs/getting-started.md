# Getting Started Guide

Welcome to Trusty Track! This guide will walk you through the initial setup and help you create your first race event.

## 1. Welcome to Trusty Track

Trusty Track is designed to make running a Pinewood Derby race smooth and enjoyable for organizers, racers, and spectators alike. This application handles everything from racer check-in and automated scheduling to real-time race execution and audience leaderboards.

This guide is written for a Cub Scout pack, since that is who most people
installing it are — but nothing about the app requires one. A school, a
club, or anyone running the same kind of race day can rename "Den" and
"Pack" to their own words; see [the words on screen](reference/race-settings.md#the-words-on-screen).

## 2. Opening the App

Trusty Track runs in your web browser. Once it is started, open it by typing its address into the browser — ask whoever set it up, or, on the computer running Trusty Track itself, it is usually `https://localhost:8000` (a private address on your computer that needs no internet connection). The [installation guide](user/install.md) for your platform gives the exact address, which differs a little between install methods.

Multiple volunteers can open the app on different devices simultaneously to handle different tasks, such as check-in or race monitoring.

![Trusty Track Home Screen](assets/screenshots/getting-started/01-home-page.png)
_The Home page before any races exist. **Try a practice race** builds a whole rehearsal on a fake timer; see [below](#4-trying-a-practice-race-first)._

## 3. First-Time Setup: System Settings

The first time you launch Trusty Track, or when you need to adjust your organization's details, you'll use the **System Settings** page — headed **Initial Setup** until you have saved it once. You can access this at any time by clicking the **Settings** gear icon in the top right corner of the navigation bar.

The first time, every setting appears on one page from top to bottom. Start with the two details needed before you can run a heat: your organization's name and your track's lane count. After your first save, settings are grouped into tabs down the left (**General**, **Look & sound**, **Access**, **Tracks**, **Advanced**, and **Backup**). Click **Save Settings** to save all your changes.

### Organization Details

- **Organization Name**: The name of your Cub Scout Pack, school, or group (e.g., "Pack 123").

### Setting Up Your Track

Trusty Track needs to know about your physical race track:

- **Track Name**: A descriptive name for the track.
- **Lanes**: How many lanes your track has (e.g., 4).
- **Length (Feet)**: The total length of the track in feet — also what lets Trusty Track work out [scale speed](reference/race-settings.md#scale-speed), a real-world MPH shown beside a heat's recorded time.
- **Timer Type**: Select the device connected to your track. Use **Fake Timer (Simulated — for practice)** for testing or practicing without a physical timer, or **No timer — I'll enter results by hand** if your pack has no electronic timer. If you have an electronic finish line, the [Hardware Timer guide](hardware-timer.md) covers plugging it in and checking it works — worth doing the week before, not on race morning.

If you run more than one track, **+ Add Another Track** adds another to the same form.

### Access

Next comes a security decision, and it's fine to skip it while practicing at home: by default there's no PIN, so anyone who can reach the app on your network can change anything — including deleting the race mid-event. Setting an **Operator PIN** locks that down; an optional **Check-in PIN** limits a registration-desk device to adding and checking in racers. Both can be added later before race day. See [Access and Your Network](access-and-network.md) for what each PIN protects and how to set one.

### Look & sound

Collapsed inside an expandable section labeled **Look & sound — pick a look, or a sound**, closed by default: every option here already defaults to the app's standard look, so it is safe to skip on a first run. Open it now, or come back to it later, if you want the wall display to look different for an evening race, a patriotic-themed derby, a print run that needs to save ink, or a different set of race-day sound effects. See [Themes](reference/themes.md) for the full list.

### Advanced

- **Troubleshooting Mode**: Off by default. Leave it off unless you are troubleshooting a timer problem — it shows extra timer controls and technical messages during races.
- **Replays**: Collapsed inside an expandable section labeled **Replays — keep finish-line clips on this machine**. Most first runs can skip this. Turning on **Keep replay clips** lets you play back finish-line camera clips later on the Schedule tab or in Race Control instead of deleting them when the next heat starts — see the [Instant Replay guide](instant-replay.md).

![System Settings Form](assets/screenshots/getting-started/02-system-settings.png)

Click **Save Settings** to apply your changes.

## 4. Trying a Practice Race First

Before your first real event, **Try a practice race** on the Home page builds a
whole rehearsal in one click: a dozen racers with photographs, sorted into
dens, all checked in, a qualifying round and a final — on a fake timer, so no
hardware is involved. It drops you straight onto Race Control with the first
heat ready to start.

Run a few heats, watch the standings move, let the final fill from the
placings, and put a screen on the [audience display](observation-displays.md).
Nothing here touches your real event.

Clicking the button again reopens the same rehearsal — it reads **Resume
practice race** once one exists — rather than building a second one. Want to
start over instead? Open the arrow beside **Resume practice race** and
choose **Start a new practice race**.

When you are done, open the practice race and delete it like any other race.

> [!TIP]
> The night before is the time for this. It takes a couple of minutes and lets
> you practice with the Race Control screen at home before sixty children are
> waiting in line.

## 5. Creating Your First Race

Once your system settings are configured, you're ready to create a race event.

1. From the Home page, click the **+ Create New Race** button.
2. The **Create New Race** wizard walks you through a few short steps.
   Each one has **Next** and **Back**, so nothing is final until the last. The
   list of steps at the top doubles as navigation: click an earlier one to
   jump straight back to it, rather than clicking Back over and over — the
   current step and any you have not reached yet are not clickable.
   - **Start** — only shown once you already have a race. Choose **Start from
     scratch**, or **Copy settings from a previous race** to reuse last year's
     dens, scoring, numbering, words and awards. What is copied, and what is
     not, is listed in [Copying a previous race](reference/race-settings.md#copying-a-previous-race).
   - **Kind of event** — what is being raced (Pinewood Derby, Space Derby or
     Raingutter Regatta), who is holding it (Cub Scouts, Awana, a school, or
     something else) and, for Cub Scouts, whether it is one pack's own derby
     or a district one. The line at the bottom says which words the race
     will use — "Pack", "Den" and "Car" for a pack's Pinewood Derby. If
     you're setting up a district or council event — several packs racing
     by rank, with a grand final of the rank winners — see the
     [District or Council Derby](district-derby.md) guide instead of this
     one from here on.

   ![The Kind of event step, asking what is being raced and who is holding it](assets/screenshots/getting-started/03-new-race-questions.png)

   - **Dens** — a ready-made list from your answers: the six Cub Scout ranks
     for a pack, each with its rank color and a block of a hundred car
     numbers. Rename, recolor, remove or add to them here, or leave the list
     empty if your race does not group racers. They can all be changed later
     from **Manage Dens** on the Roster page.

   ![The Dens step, listing Lion through Arrow of Light with a color, a category and a number range each](assets/screenshots/getting-started/03-new-race-groups.png)

   - **Details** — the race form itself. It is one page, in three groups —
     the same groups you will find down the side of the edit form later on:
     - Under **Event**:
       - **Event Name**: A name for your race (e.g., "2024 Pinewood Derby").
       - **Date & Time**: When the race will take place.
       - **Location**: Where the race is being held.
       - **Track / Timer**: Select which track you'll be using for this event.
     - Under **Scoring**:
       - **Scoring**: Four methods — **Timed** (average heat time), **Points** (finishing places added up), **Cumulative time** (heat times added up), and **Fastest single run** (each racer's single best time). Every option shows its own one-line description right on the form. See [Scoring & Championships](scoring-and-championships.md) for what each means on race day.
       - **Drop worst run(s)**: `0` is off. Set this to `1` or higher to drop each racer's slowest run(s) before calculating scores (applies once every racer has run the same number of heats, with at least one extra to spare).
       - **Ties**: How to handle tied scores when they decide a trophy or championship spot. **Leave it shared** is the default.
       - **Championship Finalists**: How many cars go into the final (3 by default) — and how many trophies Trusty Track creates on the [Awards](awards.md) page for you once that final exists.
     - Under **Check-in**:
       - **Car Numbering**: Choose how car numbers should be assigned (Manual allows you to enter numbers during check-in).
       - **Check car weights at inspection**: On by default at 5.0 oz, the usual pack rule. Change the limit, or turn the check off entirely if your pack does not weigh cars.

     Every field is explained in
     [Race and track settings](reference/race-settings.md).

   ![New Race Form](assets/screenshots/getting-started/03-new-race-form.png)

3. Click **Create Race**. The race and its dens are created together, and you
   are taken to the **Roster** page.

## 6. Following the Setup Checklist

A new race opens with a **Setting up this race** panel at the top of the Roster page, listing the four things that have to happen before you can run a heat, plus two more — marked **optional** — worth doing before the trophies are handed out:

1. **Set up dens**
2. **Add racers**
3. **Check in cars**
4. **Generate a schedule**
5. **Set up awards** *(optional)*
6. **Print anything you need** *(optional)*

How the checklist works:

- Most items check themselves off automatically as you finish them, with a button pointing to your next step.
- **Check in cars** shows a live count and stays open until every racer on the roster is checked in.
- Once check-in begins, the checklist collapses into a single summary line above the roster (counting the four required steps, with any optional steps listed after). Click it anytime to expand it again.
- **Print anything you need** fades out automatically once check-in starts, and **Set up awards** fades out if you lock the race without adding awards. Once every step is done or no longer needed, the checklist disappears.

If you set the race up with the **Create New Race** wizard, the first step is already done — the dens it created are already there. If your pack does not use dens, skip that step: it counts as done as soon as you have racers.

## 7. Changing Your Dens

Racers are grouped into racing groups, typically called "Dens" in Cub Scouting. The **Create New Race** wizard has already made yours; this is where you change them — or add them, for a race that started with none.

1. On the **Roster** page, click **⋯** at the top right of the roster and choose **Manage Dens**.
2. Click the pencil beside a den to rename or recolor it, or **+ Add New Den** to add one.
3. Each den is offered a car number range to itself — 100–199 for the first den, 200–299 for the next. Change or clear those numbers if you number cars some other way.

![The Manage Dens screen, listing the six dens the wizard made, each with its color and car number range](assets/screenshots/getting-started/04-racing-group-management.png)

With your dens in place, your race is ready for racer registration and check-in!

![Empty Race Details](assets/screenshots/getting-started/05-race-details-empty.png)
_A race with no racers yet. The setup checklist at the top is pointing at the next thing to do; it will remove itself once everything on it is behind you._

## What's Next?

Now that your race is set up, you can proceed to adding racers and managing the event:

- [Race Setup Guide](race-setup.md) — Adding racers and managing dens
- [Race Day Operations Guide](race-day.md) — Check-in and running the race
- [Audience Displays Guide](observation-displays.md) — Setting up TVs, projectors, and audience screens
- [Instant Replay Guide](instant-replay.md) — Turning a phone into a finish-line camera

You don't have to keep this page open while you work: every screen carries its
own **?** icon, near the top of the page beside its title, that opens the
guide for exactly what you're looking at.
