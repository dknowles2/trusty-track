# Printed documents

Everything Trusty Track puts on paper. All of it comes off a normal printer
— nothing to install, no PDFs. For the walkthrough, see the
[Printables guide](../printables.md).

## The seven documents

| Document | Where | What it is |
| --- | --- | --- |
| **Pit passes** | Roster → ⋯ → Print… | Lanyard-sized, six per sheet: photo, name, den, car, a small vehicle picture, event details |
| **Driver's licenses** | Roster → ⋯ → Print… | Business-card sized, ten per sheet — the same size as standard office-supply business-card stock. The car number is the biggest thing on it, and there is a line for the scout to sign |
| **Check-in codes** | Roster → ⋯ → Print… | A QR code per racer, twelve per sheet, name and car number underneath |
| **Car labels** | Roster → ⋯ → Print… | Avery 5163 shipping-label sized, ten per sheet: car number, name, racing group, inspected weight, and a scan code — for the underside of the car or the impound box |
| **Heat sheet** | Race Control → Schedule → Heat sheet | The running order: a table per round, a row per heat, a column per lane, and an empty **Result** column to write into. Its header carries the same small vehicle picture as the pit pass |
| **Results sheet** | Standings → Print results | Awards and winners at the top, then the standings — overall, and a table per den. Its header carries the vehicle picture too |
| **Certificates** | Race → Awards → Print certificates | One certificate per award, one per sheet, in the ceremony's running order — with artwork for a ready-made award or a speed award |

**The Printables page** (reached from **Roster → ⋯ → Print…** or
**Home → ⋯ → Print**) lists all seven documents in one place: the first four
print directly from there, and the heat sheet, results sheet, and
certificates link straight to their pages.

## Rules the card documents follow

- Cards print in **car number order**, unnumbered racers last — they are the
  ones still needing a number, easiest to spot at the bottom of the stack.
- Checking racers on the roster before opening Print prints just those; with
  nothing checked, it prints the whole roster.
- The line under the buttons shows how many sheets of paper the job will take
  before you print.
- A racer with no photo gets their initials — passes are usually printed
  before check-in, when photos are still missing.
- The dashed lines on screen are cut guides; they do not print.

## Names on paper

Pit passes, driver's licenses, car labels, the heat sheet, the results sheet,
and certificates all print a racer's full name by default. **Names on public
screens**, in System Settings (with a per-race override on the race's edit
form), can shorten names to "Jordan M." or "Jordan" on all of these — the
same setting that shortens names on audience displays and the standings
export. See
[Race and track settings](race-settings.md#names-on-public-screens) for the
three choices. Check-in codes always print full names, because they are
scanned at the check-in desk to find the right child rather than carried
around the venue. Photos are unaffected on all printed documents.

## The vehicle picture

The pit pass, heat sheet, and results sheet each carry a small picture of a
car, rocket, or boat — whichever the **Vehicle picture** setting in System
Settings has chosen. It is set independently of the vehicle word, so renaming
"Car" does not change the picture on its own. Certificates do not carry it.
See [Race and track settings](race-settings.md#the-words-on-screen) for how
the setting works.

## Check-in codes

A code identifies **that racer at that race**. A pass from last year's derby
will not scan into this year's, deliberately: the racer it points at could be
a different scout now.

What the scanner may say, and what each message means:

| What it says | What happened |
| --- | --- |
| That is not a Trusty Track code | Some other QR code — a product label, a poster |
| That code is for a different race | A pass from another event, most likely last year's |
| That code is for a racer who is no longer on this roster | The racer was deleted after the code was printed |

Camera scanning works in Chrome and Edge. In Safari and Firefox, the scanner
opens without a viewfinder and you can use the **Car number** box instead.
The box works in every browser, but it only matches a number that belongs to
one racer — manual numbering allows duplicates, so it tells you which case it
hit:

| What it says | What happened |
| --- | --- |
| No racer has car number *N* | Nobody on the roster holds that number |
| More than one racer has car number *N* — find them by name | Manual numbering allows duplicates; look the racer up on the roster instead |

## Car labels

Sized for **Avery 5163** shipping labels — 2in × 4in, ten per Letter sheet in
two columns of five. A label goes on the underside of the car or on the
impound box, so a pit volunteer can find car #24 among fifty similar cars
without flipping them over or touching the axles. The car number is the
largest thing on the label, followed by the racing group, name, inspected
weight, and the same check-in QR code used on other printables. Unlike the
pit pass and driver's license, car labels carry no photo.

Impound labels are usually printed twice — once before the scale opens, and
again once every car has a weight on file. Check **Leave the weight blank
(printing before check-in)** for the first run: it prints `____ oz` in place
of the weight so labels printed before inspection never show an unverified
weight. Leave it unchecked to print each car's recorded weight to two decimal
places (unweighed cars still print blank).

## The heat sheet

The document that matters when something goes wrong — the Wi-Fi drops, the
laptop battery dies, and the announcer still has to know which cars are next.

- A championship round whose line-up is not decided yet reads **To be
  decided** in each lane, rather than being blank, so someone can write names
  in.
- A lane nobody is in reads **—**: nobody is coming.
- Every row has a column for every lane on the track, so a heat with fewer
  cars still lines up neatly. If a track was later changed to fewer lanes
  than a finished race used, the sheet still prints the extra lane columns —
  labeled **not on this track** — instead of cutting off those results.
- A lane header prints its [color](race-settings.md#lane-colors) as a
  small dot beside the number when configured — the lane number is always
  printed too, for black-and-white printouts.
- With [Interleave heats across every den](running-order.md) on, a
  **Master running order** table leads the sheet: one single list in the same
  mixed order that the Race tab and wall displays run, so the announcer's
  paper matches the screen. The per-round tables still follow underneath.
- A [run-off heat](scoring.md#settling-a-tie-with-a-race-off) prints as its
  own one-row table titled **Run-off for Nth place**, right after the round
  it settles (or right after the last qualifying round if it settles overall
  standings).

## The results sheet

- The standings on it cover **qualifying rounds only**, and the sheet says
  so. Any championship round that has been raced prints its own table right
  after the overall table; unraced rounds are left off.
- Two racers who tie keep the **same place number** — 1, 1, 3 — matching the
  Standings page.
- Each den's table is numbered starting at 1 for that den, so readers see who
  won the den rather than pack-wide ranks. Ties stay shared there too.
- An award nobody has decided prints as **Not awarded** rather than being
  left out.
- A race with one den gets no per-den tables; racers in no den appear only
  in the overall table.

## Certificates

One certificate per award — not per racer — printed in the ceremony's running
order from the Awards screen so the printed stack matches the order they are
handed out.

- An award nobody has decided yet still gets a certificate with a blank name
  line so you do not have to reprint the stack once judging finishes.
- **The heading matches the award.** The pack champion's certificate reads
  CHAMPION; 2nd and 3rd fastest read RUNNER-UP; a Slowest Race winner, Best
  Paint, and other judged awards read AWARD.
- **Artwork comes from the award.** A ready-made award carries the artwork
  chosen for it on the Awards screen, and a speed award (Fastest Car, Fastest
  Wolf, and so on) gets its artwork automatically. Any other award prints a
  plain certificate with the award name, recipient, and event.
- **Two signature lines at the bottom** are marked Race Director and
  Cubmaster and print blank so they can be signed by hand.
- All artwork, borders, seals, and checkered flag bands are built into the
  app itself — nothing needs to be downloaded when you print, so printing
  works offline.

## Printer settings worth setting once

- Turn on **Background graphics** (Chrome/Edge) or **Print backgrounds**
  (Safari, Firefox) under More settings in the print dialog — without it,
  blue headers, den colors, the checkered band, and the certificate's border
  shading all print white.
- Set margins to **Default**, not None. The sheets are laid out for a
  half-inch margin, and None crops the outer column.
