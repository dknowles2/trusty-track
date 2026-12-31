# Scoring

The full rules for how a score is worked out and what makes the standings.
For help *choosing* among the four methods, see
[Scoring & Championships](../scoring-and-championships.md).

| Method | How each car is scored | Needs a timer? | Uneven heat counts? |
| --- | --- | --- | --- |
| **[Timed](#timed)** | Average of all recorded heat times (lowest wins) | Yes (or stopwatch) | Still counts |
| **[Points](#points)** | Finishing places added up — 1st = 1, 2nd = 2 (lowest wins) | No | Round set aside |
| **[Cumulative time](#cumulative-time)** | All recorded heat times added together (lowest wins) | Yes (or stopwatch) | Round set aside |
| **[Fastest single run](#fastest-single-run)** | Single fastest recorded time (lowest wins) | Yes (or stopwatch) | Still counts |

## Timed

Each car's score is the **average of its recorded heat times**, and the
fastest average wins.

- Averages make heat counts irrelevant: a car with four heats and a car with
  five are compared on the same footing.
- A car that leaves the gate but never reaches the finish — a wheel comes
  off, or it jumps the lane — is given **9.999 seconds** for that heat (a
  Did Not Finish, or **DNF**). One bad run hurts the average, but it does not
  erase a morning of good ones. The standings
  [mark it separately](#marking-a-dnf-on-the-standings), so it is never
  confused with a car that genuinely finished that slowly.
- A heat that was skipped is simply not part of anyone's average.

## Points

Each car's score is its **finishing places added up** — 1st is 1 point, 2nd
is 2 — and the lowest total wins. Points exist for racing without a timer:
somebody at the finish line calls the order and types it straight into
Enter Results/Edit on the Race screen. See
[Race and Track Settings](race-settings.md#no-timer) for setting a track up
with no timer at all, which makes entering results by hand the main button on
each heat.

If you have no timing device and are calling the finish by eye, choose
**Points**. The other three methods (**Timed**, **Cumulative time**, and
**Fastest single run**) score from recorded times and leave no **Place**
column to type a finishing order into — they only make sense on a no-timer
track if a volunteer is timing heats with a stopwatch. The race form warns
you about this if you pick a time-based method on a no-timer track.

Because points are a total, a car with fewer counted heats gets a *better*
score. Every rule below exists to stop a missing heat from becoming a
reward:

- A car that breaks down mid-heat is scored as **last in that heat** — last
  among the cars actually in it, not the number of lanes.
- The cars in a **skipped heat** are also scored as last in it. A car that
  does not race finishes last in that heat.
- A round where some cars ended up racing **fewer times than others** — a
  lane died mid-round, or a racer arrived late — is
  [set aside](#rounds-that-are-set-aside) from the standings entirely.
- A lane left blank in Enter Results has **no place** and is not counted — it is
  treated as an unfinished entry, not a result.
- A typed-in place must make sense: **1 or higher**, no higher than the
  number of cars in the heat, and not reused for two cars unless their recorded
  times genuinely match. Trusty Track refuses the save and says why, rather
  than storing a number that would score wrong — a `0` or a negative place
  would otherwise *subtract* from a car's total.

## Cumulative time

Each car's score is its **recorded heat times added together**, rather than
averaged, and the lowest total wins. While every car races the same number
of heats, this orders racers identically to Timed. It behaves differently
when heat counts are uneven — for example, after a lane outage, a late
arrival, or lowering the track's lane count.

Because it is a total rather than an average, a car with one fewer heat has
one fewer time to add up — which would give it an unfair advantage. Cumulative
time follows the same protections as Points:

- A car that never reaches the finish (DNF) is given **9.999 seconds** for
  that heat, the same penalty Timed uses, and is
  [marked separately](#marking-a-dnf-on-the-standings) on the standings.
- A round where some cars ended up racing fewer times than others is
  [set aside](#rounds-that-are-set-aside) from the standings entirely, the
  same as under Points.

## Fastest single run

Each car's score is its **single best recorded time** — the traditional
pinewood answer, and what most packs mean by "fastest run wins." A car that
is quick once and unlucky twice places on its best run.

- A car that never reaches the finish (DNF) is **ignored outright**, not
  penalized. A bad run never drags a car's best time down, so there is no
  DNF note beside the score here.
- A car whose *every* run is a DNF has no valid time, so it sorts **below
  every car that finished at least one heat**.
- Like Timed, it does not care how many heats each car ran: a round
  disrupted by a lane outage or a late arrival still counts toward the
  standings.

## Marking a DNF on the standings

Under Timed and Cumulative time, a **Did Not Finish (DNF)** counts as 9.999
seconds so it can be included in the math. Because that number alone cannot
tell a reader whether a car genuinely finished at 9.999 seconds (for example,
on a long track or in a Raingutter Regatta) or never finished at all, the
standings say so directly: a car with one or more DNFs among its counted
heats shows **(1 DNF)** or **(2 DNFs)** beside its score on the operator's
Standings page, the audience Standings tab, and the projector view.

Points does not show this note. A DNF there is already scored as last place
in its heat, the same as a skipped heat, so the score already carries the
full penalty.

## What a saved result can't be

Two checks apply to every hand-entered result, whatever the scoring method,
and Trusty Track refuses the save rather than storing either:

- **A recorded time can never be negative.** Entering `0` records a Did Not
  Finish (DNF), as described above, but a negative number would place first on
  the heat card and *subtract* from a car's score.
- **The same racer can never be entered in two lanes of the same heat.**

Both are checked when you click **Save Results**, not while you are typing —
unlike the place checks under [Points](#points) above, which warn you
immediately as you type and keep the Save button disabled until fixed.

## Drop the worst run

An optional setting next to Scoring on the race form, off by default (`0`).
It works with whichever of the four scoring methods you picked: each racer's
worst counted results are set aside before scoring, using the same number of
dropped runs for every racer.

- **It only applies when everyone who has raced has the same number of
  counted results**, and that number is at least one more than what is
  being dropped. Dropping one run from a racer with three heats and one
  from a racer with four would still leave them uneven (two against three).
  When the field is uneven, nothing is dropped at all, and the standings say
  so.
- **It removes DNF penalties cleanly.** Under Timed and Cumulative time, a
  DNF is still recorded as 9.999 seconds; under Points, it is still last
  place. Because that penalty is usually a racer's worst result, dropping
  their worst run removes it. A racer whose only bad heat was a DNF is
  scored solely on the heats they actually finished, and the dropped DNF no
  longer appears in the **(1 DNF)** note beside their score.
- A racer with more than one DNF still has the extras count. Dropping the
  worst run removes only as many results as the setting says.
- Under Fastest single run, dropping the worst run changes nothing: that
  method already keeps only a racer's single lowest time, so removing their
  slowest runs never changes the score.

## When two cars tie

Tied cars **share the rank** — 1st, 1st, 3rd — and every page that shows
standings shows it that way. What happens beyond that is up to the race's
**Tiebreaker** setting, next to Scoring on the race form — see
[Ties](race-settings.md#ties) in Race and Track Settings — because how a tie
should be settled is the pack's call.

By default, **Leave it shared** keeps tied cars in the same place (two 1sts,
then 3rd). You can settle the tie yourself with a
[**Run-off**](#settling-a-tie-with-a-race-off) from the standings, or by
correcting a mistyped time. Choose one of the other four options and Trusty
Track settles the tie for you wherever it decides something — such as the
last qualifying slot in a final, or who gets a speed trophy. Each option only
works with certain scoring methods:

| Choice | What it looks at | Who wins | When it can't help |
| --- | --- | --- | --- |
| **Fastest single heat** | Each tied car's single fastest heat | The lowest of those | Under Fastest single run scoring, where that is already what is being compared |
| **Lowest total time** | Each tied car's heat times, added up | The lowest total | Under Timed (average), only when every tied car ran the same number of heats — a disrupted round can leave them uneven, and then the totals differ even though the average doesn't. Under Cumulative time, it is the score itself, unless worst runs are being dropped |
| **Countback** | Finishing places, not times: how many 1st-place heats, then 2nds, and so on | The most 1sts, then the most 2nds, and so on | Nothing about the race's settings stops it — works with no timer at all |
| **Head-to-head** | Only the heats where the tied cars raced each other | Whoever won more of those | If the tied cars never shared a heat — the tie then stays shared |

None of the four invents an answer the data does not support. If you pick a
method that cannot help with your race's scoring and timer settings, the
**Ties** section on the race form warns you before you save. Even with a
matching method, identical times or two cars that never raced each other
still leave a tie **unresolved**, just like **Leave it shared**.

When the chosen method settles a tie, the standings row says so — for
example, "2nd, on fastest single heat" — so the tie stays visible. When a tie
affects who advances or wins a trophy and cannot be settled automatically,
the schedule shows a **Tie unresolved** badge and the Awards page marks the
recipient as provisional. You can still run the round and assign the trophy
either way; the badge is simply asking you to make the final call.

Cars that have not raced yet do not tie with each other; they are listed
below every car that has, in consistent order.

## Settling a tie with a race-off

A **Start run-off** button appears next to a shared rank on the Standings
page and beside a **Tie unresolved** badge on the schedule. Click it to build
a run-off (race-off) heat holding just the tied cars, then run and record it
on the Race screen like any other heat. Whoever wins the run-off takes the
tie — no need to change the Tiebreaker setting or hand-edit anyone's time.

Once recorded, the standings row notes it — "1st, on a run-off" — and shows
each racer's run-off time. A **Re-run** button is there too if a time was
mistyped: it re-opens the entry boxes with the current numbers filled in, and
saving replaces the result.

If more cars are tied than the track has usable lanes for — a five-way tie
on a four-lane track, say, or one lane out of service leaving even fewer —
**Start run-off** is disabled and says why, naming both counts. In that case,
settle the tie another way, such as with a corrected time or the race's
Tiebreaker setting.

A run-off's time never joins anyone's average, total, or track speed records.
It settles only the shared rank it was created for, leaving everything else
unchanged.

If a time is corrected afterward and the tie no longer exists — the cars are
no longer tied, or a different pair is tied instead — the run-off simply
stops applying. Nothing is deleted, and you can start a fresh run-off for the
current standings.

Recording a run-off updates any [championship round](championship-rounds.md)
whose lineup was drawn from those standings, the same as a corrected time:
an unraced final fills in with the run-off's winner, and one that already
filled in with the other car updates to the winner. See
[When a time is corrected](championship-rounds.md#when-a-time-is-corrected).

## What the overall standings cover

The overall standings — "Overall (qualifying rounds)" in the selector — are
built from the **qualifying rounds only**: the rounds the whole roster
races. Left out, each for its own reason:

| Left out | Why |
| --- | --- |
| **Championship rounds** | Their cars were *picked from* the standings, so feeding their times back in would be circular — a final's result could change who was supposed to be in the final. Each has its own page in the selector. |
| **Elimination rounds** | A car knocked out early races fewer heats, so there is no fair average or total. The round's own page shows its result in losses. |
| **Rounds set aside under Points or Cumulative time** | See below. |
| **Free race heats** | They count for nothing, by design. |

## Rounds that are set aside

Under **Points** or **Cumulative time**, a round where some cars raced fewer
heats than others is left out of the overall standings — both are totals, so
a missing heat would give an unfair advantage. The round still runs — its
heats show on the schedule and are recorded as normal — but it does not get a
page of its own in the round selector. Instead, the Standings page shows a
banner naming the round and explaining why it isn't counted.

Three things cause it:

- a [lane went out of service](mid-race-changes.md#a-lane-stops-working)
  part-way through the round;
- a [racer arrived late](mid-race-changes.md#a-late-arrival) and heats were
  added for them;
- a latecomer joined a [Balanced round](round-styles.md#balanced) part-way
  through.

**Timed** and **Fastest single run** keep these rounds: an average and a
single best time don't care how many heats each car ran.

A withdrawal does *not* set a round aside — an absent car empties a lane, it
does not give anyone extra heats.

## Each round's own page

The selector above the standings table lists every championship and
elimination round beside the overall standings.

- A **championship round's** page shows that round's results, scored the
  same way as the race.
- An **elimination round's** page shows losses instead of times: cars still
  racing first, then the eliminated, in order of how long they lasted.
- A **Slowest Race** page lists the slowest car first, because in that round
  the last one down the track wins. Only the display is reversed — nothing
  else reads the standings differently.

## Racing without being ranked

Some cars need to go down the track without competing for a trophy — a
sibling or parent's car, the den leader's demonstration run, or a fun car
that does not follow pack weight or size rules. Turning on a racer's
**Racing, not ranked** option on the
[Roster page](../race-setup.md#acting-on-several-racers-at-once) does exactly
that:

- The car still races. It is scheduled into heats, shown on the audience
  displays, and its times are still recorded — nothing about check-in or
  scheduling changes.
- It is left out of the standings entirely, on every page — the overall
  standings, a championship round's own page, and an elimination round's
  order of finish. It cannot advance into a championship round, and it cannot
  win a speed award.
- The Standings page shows how many cars are racing without being ranked, so
  you can see at a glance why the list is shorter than the roster.
- It still sets [track records](stats-and-exports.md#the-track-record). A
  record is a fact about the track, not about who was competing for a
  trophy that day.

### The Grand Finals winner

A related, separate setting on the race form, **Exclude Grand Finals
winners from qualifying standings**: once a championship round has a
winner, that car stops counting toward the standings it qualified from — so
the pack champion does not also keep their own den's trophy. It only takes
effect once the round is decided, and a corrected time can move who is
excluded, just like every other standings rule on this page. Off by default.

A third setting reaches the same "one child, one trophy" goal a different
way: **At most one trophy per racer** changes which *award* a racer wins,
not who counts toward a standings list — a den trophy rolls down to the
next-fastest car once its own winner has already taken a higher award,
rather than the champion being dropped out of the den's own standings. See
[At most one trophy per racer](../awards.md#at-most-one-trophy-per-racer).
