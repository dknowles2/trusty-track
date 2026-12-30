# Race Setup Guide

This guide covers the essential steps to prepare your Pinewood Derby race roster, including managing dens, adding racers, and assigning car numbers.

## The Roster page

Once you have created or selected a race from the Home page, you will be taken to the **Roster** page — the first tab in the race navigation. This is your central hub for roster management.

On a phone, that same row of tabs — Roster, Control, Standings, Awards, Stats, Displays — sits in a bar along the bottom of the screen instead of across the top, and the race's own name replaces the app logo in the header so you can always tell which race you are in.

### Sorting the roster

Click any column header — **Car #**, **First Name**, **Last Name**, **Den**, or **Status / Edit** — to sort by it, and click it again to reverse. The roster starts in car number order, with racers who have no number yet at the end, where they are easy to find.

Sorting by **Status / Edit** is the one worth remembering on race morning: it brings the racers who are *not* yet checked in to the top, so you can quickly see who is still waiting to check in.

![Race Details Overview](assets/screenshots/race-setup/01-race-details-overview.png)
_The Roster page provides a summary of race settings and the current racer roster. On a race that is not yet set up, the checklist described in the [getting started guide](getting-started.md) sits above them._

---

## Managing Dens

Dens are the sub-groups within your race (e.g., Lions, Tigers, Wolves). Trusty Track uses them to divide the roster up — for a round raced by one den, for a championship that takes the top few from each den, and for car number ranges.

A race created with the setup wizard already has its dens — the six Cub Scout ranks, or whatever you adjusted that list to, or last year's copied over. This is where you change them afterwards, or add them for a race that started with none.

### Opening Den Manager

Click the **⋯** button at the top right of the roster and choose **Manage Dens**.

The **⋯** menu holds the things you do once before an event — managing dens, uploading photos, and printing. **Add Racer** and **Scan**, which you reach for repeatedly, stay on the toolbar itself.

![Den Manager UI](assets/screenshots/race-setup/02-racing-group-manager-ui.png)

### Adding a New Den

1. Click **+ Add New Den**.
2. Enter the **Name** (e.g., "Lions").
3. Check the **Start Number** and **End Number**. They arrive filled in with a block of a hundred that no other den is using, and **Auto number** hands out numbers from that block when the race is set to Per Den numbering. Clear them if you number cars some other way.
4. Select a **Color** to identify the den. It is the color of the den's tag in the roster, on printed pit passes and licenses, and in the den comparison on the Stats page.
5. (Optional) Set the den's **Category** — for Cub Scouts, a dropdown offers the standard ranks (Lion, Tiger, Wolf, Bear, Webelos, Arrow of Light), or you can type your own (see [The words on screen](reference/race-settings.md#the-words-on-screen)). The category appears beneath a racer's name on audience displays and beside the den name on Standings (skipped if it matches the den name, so "Bear" does not print as "Bear (Bear)").
6. Click **Add Den**.

![Add Den Form](assets/screenshots/race-setup/03-add-racing-group-form.png)

---

## Adding Racers

You can add racers one by one for small events or late registrations, or bulk-import a full roster from a spreadsheet (CSV) file, a GrandPrix Race Manager database, or a DerbyNet database.

### Manual Addition

1. Click the **Add Racer** button. (The arrow beside it is for the other ways in — **Import from CSV**, **Import from other racing software**, and **Populate Test Data**.)
2. Enter the racer's **First Name** and **Last Name**.
3. Enter a **Car Number** (if not using **Auto number** later).
4. Select the appropriate **Den**. **Home Pack** (if your race spans more than one pack), **Car Name**, **Car Weight** and a photo can all be filled in now or left until check-in. A photo taken or uploaded here can be straightened and cropped the same way as at check-in — see [Straightening a Photo](race-day.md#straightening-a-photo).
5. Click **Save Racer** — or **Save and add another**, which saves this racer and hands you the form back for the next one.

**Save and add another** is for typing a roster in at a sitting. It keeps the den you were working through, since rosters usually arrive grouped that way, and clears everything else. The car number is left blank on purpose: under manual numbering, the next car does not always use the next number in sequence, and a blank box is safer than an accidental wrong number.

![Add Racer Form](assets/screenshots/race-setup/04-add-racer-form.png)

The racer will now appear in your roster.

![The roster after adding a racer by hand](assets/screenshots/race-setup/05-racer-list-manual.png)

---

### Batch Import from CSV

If you have a large roster (e.g., exported from Scoutbook, Excel, or Google Sheets as a CSV spreadsheet file), you can import it in seconds.

Your file does not have to be in any particular format — you match its columns to the fields Trusty Track needs, so a roster exported from Scoutbook or a spreadsheet someone has been keeping by hand will both work as they are.

1. Click the arrow beside **Add Racer** and choose **Import from CSV**.
2. Click **Select CSV File** and choose your file. If you are starting from scratch, use **download a template** for a file with the right columns already in it.
3. Check the **Match your columns** section. Trusty Track guesses from your headers — `Scout First Name`, `Car #` and `first_name` are all recognized — but you can change any of them, or set one to **Not included**.

    First Name and Last Name are required; Car Number, Car Name, Den, Home Pack and Passed Inspection are optional. Home Pack recognizes `home_unit`, `pack`, `unit`, `home_pack` or `troop` as a header, alongside the usual guessing — worth setting if your roster spans more than one pack.

4. Look over the **Preview**, which shows the first few rows exactly as they will be imported.
5. Read any warnings. Trusty Track points out rows missing a name, car numbers that are not numbers, and car numbers used twice, before anything is saved. A row naming a racer already on your roster — by first and last name — stops the whole import rather than warning: that is what catches a file being imported a second time.
6. Click **Import Racers**.

![CSV Import Dialog](assets/screenshots/race-setup/06-csv-import-dialog.png)

Any dens named in the file are created automatically and the racers assigned to them.

If something goes wrong partway through — a dropped connection, a row the
preview's warnings missed — nothing from that file is added. The import
either fully succeeds or fully fails, so a failed attempt never leaves a
half-imported roster behind for you to clean up before trying again.

![Roster after Import](assets/screenshots/race-setup/08-racer-list-after-import.png)

---

### Importing from GrandPrix Race Manager

If your pack has run past events in GrandPrix Race Manager (GPRM), you do not have to retype years of rosters, car numbers and den assignments.

1. From the arrow beside **Add Racer**, choose **Import from other racing software**, pick **GrandPrix Race Manager**, and click **Continue**.
2. Click **Select GPRM Database** and choose the file. GPRM (version 18 or later) saves its roster as a single database file, usually under **Documents > Lisano Enterprises > GrandPrix Race Manager > Data**. (Older `.mdb` files must first be opened and re-saved in a current version of GPRM.)
3. Trusty Track reads the file and shows you a preview — every den and racer it found, and any car numbers already used twice, either within the file or by someone already on your roster — before anything is saved. A racer already on your roster, matched by first and last name, blocks the import outright so importing the same file twice will not duplicate your roster.
4. Click **Import _N_ Racers**.

Always check the preview before importing to confirm every den and racer looks right. Dens named in the file are created automatically, matched to an existing den of the same name where one already exists.

GPRM keeps racer and car photographs as separate files rather than inside the database, so they do not come across with the import — you will need to add photos again through **Add Racer**, editing a racer, or the roster's photo upload tool, the same as with a CSV import.

---

### Importing from DerbyNet

If your pack has run past events in DerbyNet, its database can be read the same way — DerbyNet and GrandPrix Race Manager store roster data in a similar format, so dens, car numbers, and passed-inspection status all come across in one step.

1. From the arrow beside **Add Racer**, choose **Import from other racing software**, pick **DerbyNet**, and click **Continue**.
2. Click **Select DerbyNet Database** and choose the backup database file from DerbyNet's Administer Race page (or its data folder).
3. Trusty Track reads the file and shows you a preview — every den and racer it found, and any car numbers already used twice, either within the file or by someone already on your roster — before anything is saved. A racer already on your roster, matched by first and last name, blocks the import outright so importing the same file twice will not duplicate your roster.
4. Click **Import _N_ Racers**.

Always check the preview before importing to confirm every den and racer looks right. Dens named in the file are created automatically, matched to an existing den of the same name where one already exists.

DerbyNet keeps racer and car photographs as separate files rather than inside the database, so they do not come across with the import — you will need to add photos again through **Add Racer**, editing a racer, or the roster's photo upload tool, the same as with a CSV import.

---

## Acting on several racers at once

Check the boxes on the left of any rows you want to change. A bar appears
above the table showing how many you have selected and what you can do with
them.

![The selection bar](assets/screenshots/race-setup/09-selection-bar.png)

- **Check In**: Mark the selected racers as passed inspection and checked in.
- **Racing, not ranked**: Mark the selected racers as racing but not
  competing for a trophy — a sibling or parent's car, a demonstration run,
  or a fun car that does not follow pack weight or size rules. They still get heats, still show on the audience
  displays, and their times are still recorded; they are only left out of
  the standings. See [Racing without being ranked](reference/scoring.md#racing-without-being-ranked).
- **Auto number**: Assign car numbers to the selected racers, following the race's **Car Numbering** setting — sequentially from the global start number, or from each den's own range. A race set to Manual numbering is left alone. If any of the selected racers are already checked in, you're asked first — renumbering one means its printed pit pass no longer matches, so the default is to number only the others, with "Renumber all" as an explicit second choice if you really do want to change a checked-in racer's number too.
- **Clear numbers**: Remove car numbers from selected racers.
- **Move to den**: Move all selected racers to a different den, or move them to Unassigned.
- **Delete**: Remove selected racers from the race.

Your checkmarks stay selected after **Check In**, **Racing, not ranked**,
**Auto number**, and **Move to den**, so you can run several actions in a
row (such as auto-numbering and then checking everyone in) without
re-checking the boxes. **Clear numbers** and **Delete** clear your selection
afterward.

The **✕** on the right clears the selection and puts the bar away.

If you search while racers are selected, the bar and every action above only
count and act on the ones still visible — a racer the search has hidden is
left untouched, and reappears selected once you clear the search.

### Final Roster Review

Before moving to the **Control** tab, review your roster to ensure every racer is assigned to the correct den and has a unique car number.

![Final Roster Review](assets/screenshots/race-setup/10-final-roster-review.png)

> [!TIP]
> Turn on **Group by Den** above the roster to check each den in turn, and use the search box to find a racer by name, car number, or den.

---

## Printing for Race Day

With the roster settled, print the paperwork before doors open — pit passes,
driver's licenses, and the check-in codes an operator can scan. See the
[Printables guide](printables.md).

## What's Next?

Once your roster is ready, move on to [Race Day Operations](race-day.md) for check-in, building the heat schedule, and running the race.
