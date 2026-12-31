# Championship rounds

The full rules for rounds whose racers are picked from results rather than
from the roster. For how to set one up, see
[Scoring & Championships](../scoring-and-championships.md#championship-options).

## Where the racers come from

A championship round names a source and a count:

### The fastest overall

The top cars in the whole pack's standings. The most common setup: one
final, three or four cars.

### The fastest from each den

The top cars from *every* den. The count is **per den** — "top 2" from six
dens is a twelve-car round. Good when dens race separately and the champions
have never met.

### The top finishers of another round

The top cars from one earlier championship or elimination round. This is how
rounds chain together: for example, the top ten race a semifinal, and the
best three of *them* race the final. In the Round Wizard, every championship
round after the first automatically draws from the round before it.

The last cars standing from an [elimination round](round-styles.md#elimination)
can feed a final the same way. Because elimination heats never count toward
overall or per-den standings, "The fastest overall" and "The fastest from
each den" are hidden when the race's only qualifying round is Elimination.
Whether you use the Round Wizard or **Add Round** on the Schedule tab, the
list offers "Elimination Round (survivors)" instead. Any later championship
round — such as a Grand Finals after a Semifinal — then draws from the
previous championship round rather than going back to the elimination round.

### The slowest cars

The same as the fastest overall, from the other end — the Slowest Race.

- A car that never recorded a time is left out. Not racing is not the same
  as being slow.
- The round's page on Standings lists the slowest car first, because the
  last one down the track is the winner. Nothing else about the standings
  changes.
- The number of cars can be smaller than the
  [trophy minimum](#the-championship-trophies-number) — a two-car turtle race
  is fine.

## How the lineup fills in {#how-the-line-up-fills-in}

- Before the qualifying heats finish, undecided lanes show different labels
  depending on where you look:
  - **Race Control → Schedule** shows **1st qualifier**, **2nd qualifier**,
    and so on (matching the finishing position that will fill the lane).
  - **Race Control → Race** shows **Top 1**, **Top 2** (or **Slowest 1**,
    **Slowest 2** for [the Slowest Race](#the-slowest-cars)).
  - The printed [heat sheet](printing.md#the-heat-sheet) reads **To be
    decided** so you have room to write names in by hand.
- The lineup fills itself in the moment the qualifying racing finishes.
  There is no button to press.
- A championship round created *after* its qualifying racing already finished
  fills in immediately.
- If fewer cars qualify than the round asked for — "top four" from a den of
  three — the round is rebuilt for the cars that exist, rather than holding
  empty places forever.
- A round set up for more than one run per lane keeps that when its lineup
  refills: a two-run final stays a two-run final.
- **Regenerate** rebuilds a championship round's heats the same as any other
  round's, and fills the lineup back in right away — the round never gets
  stuck on blank slots waiting for another heat to finish.

## Picking a lineup by hand {#picking-a-line-up-by-hand}

Most of the time the standings should decide who advances. Sometimes they
shouldn't — a judged award, a house rule the app has no setting for, or a
car that had a mechanical problem the timer can't see. For those, an
operator can choose a championship round's cars directly instead of letting
the standings pick them.

**Two ways to reach it, same result either way:**

- **When adding the round.** On the Championship Round tab of **Add Round**
  (or the Round Wizard), check **I'll choose who races myself**. The round
  is still created and scheduled the usual way — this skips filling it from
  the standings and opens the racer list right away so you can choose who
  races.
- **Any time before the round has been raced.** Its card on the Schedule tab
  gets a **Pick by hand** button next to Regenerate.

The racer list starts with the standings' current suggestion already
selected, so you can see who you are changing — add or remove racers, or use
**Add another** for a lineup bigger than the round asked for. There is no
maximum, and no requirement to match the count the round was set up with; the
only rule is at least two cars.

**Only a checked-in car can be picked.** The same rule that keeps a
championship slot from going to a car that has left the building — see
[a withdrawal](mid-race-changes.md#a-withdrawal) — applies to a hand pick
too: if the car you want isn't in the list, check it in first.

**It sticks.** A hand-picked lineup is marked with a **Hand-picked** badge,
and — unlike an automatic lineup — it does not get rebuilt or refilled as
later results come in. Correcting an earlier time, a car withdrawing, or
another round finishing will not touch a round you picked by hand.

**Undoing it** is the **Use standings** button next to the badge. What
happens next depends on whether the round has been raced:

- **Not yet raced:** the round is rebuilt immediately from the current
  standings, as if it had never been hand-picked.
- **Already raced:** the **Hand-picked** lock comes off, while the results
  you already recorded stay intact. If the racers who ran no longer match the
  current standings, the round shows the ordinary **Lineup out of date**
  badge, just like any other raced round whose qualifying standings changed.

Once a round has recorded results, **Pick by hand** (shown as **Edit picks**
after you make a pick) disappears, just like **Regenerate**, so you cannot
accidentally change who is in a finished round. Clear the round's results
first if you really want to change its lineup.

## When a time is corrected

Correcting (or clearing) any earlier result re-decides who advances. So does
recording a [run-off](scoring.md#settling-a-tie-with-a-race-off): settling a
tie for a qualifying spot changes the standings the same way a corrected time
does, and any championship round drawn from them updates accordingly.

- A championship round that has **not been raced** re-picks its cars
  automatically — unless it's [been picked by hand](#picking-a-line-up-by-hand),
  in which case nothing about it changes.
- One that **has been raced** is never quietly rewritten — its results are
  real. Instead the schedule shows a **Lineup out of date** badge: its cars
  were picked from standings that have since changed. Whether to re-run it
  or let the result stand is the operator's call.

## When a qualifier leaves

Uncheck the racer at the check-in screen. If the championship round has not
been raced yet, the **next car in the standings steps up** and takes their
place. Their earlier results stay on the board — leaving does not rewrite
history. See
[Changes in the middle of a race](mid-race-changes.md#a-withdrawal).

## What championship results never do

A championship round's times **never feed back into the overall standings**.
Its cars were chosen from those standings, so feeding results back would be
circular — a final's time could change who was supposed to be in the final.
Each championship round has its own page in the Standings selector instead.

## The Championship Finalists number {#the-championship-trophies-number}

**Championship Finalists** on the race settings does two things: it sets how
many cars the wizard puts into the final, and it sets how many speed trophies
Trusty Track automatically creates on the [Awards](../awards.md) page (1st
through however many trophies you asked for) as soon as a final round exists.

If your pack races by den as well, each den gets its own set of trophies.
When you choose "The fastest from each den" in the Round Wizard, an optional
**Also give one overall trophy** checkbox lets you add an extra overall set
on top of the per-den trophies. It is off by default because a by-den final
usually compares each den separately.

Changing **Championship Finalists** later does not add or remove awards that
already exist — it only applies to new finals you add afterward. It also sets
the minimum number of cars a final can hold, since you cannot hand out more
championship trophies than there are cars racing for them. If those automatic
awards are deleted, or if you skipped the wizard, an **Add the N championship
trophies** button appears when the Awards page is empty so you can add them
back with one click.
