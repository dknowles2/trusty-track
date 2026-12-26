"""Timer descriptions adapted from DerbyNet.

`DerbyNet <https://github.com/jeffpiazza/derbynet>`_ (MIT, © Jeff Piazza)
carries profiles for thirteen timer models, refined over years of real events.
The protocols below are transcribed from those definitions, with the reasoning
in their comments carried across where it explains a choice.

**None of these has been run against the hardware it describes.** The data is
well-tested; this transcription of it is not, and the group readers that turn a
captured string into a lane or a time are new code per device. Every profile
here says so in its ``provenance``, which the timer check page shows, and
nobody should be told their timer works until one of them has actually run.

One model from DerbyNet is deliberately absent:

* **SuperTimer II** reports a result in two separate messages, takes its lane
  mask as one binary-encoded command, and scales times by 10000. Three
  mechanisms for one device.

The **FastTrack P-series** (issue #634) *is* here now, and shares NewBold's
unprobeable shape. DerbyNet's own ``FastTrackPSeries.java`` never calls
``.prober(...)`` at all — by the ``Profile`` class's own comment, "No prober
=> not detectable" — so this device has no identification banner and no probe
command, on any baud rate. ``FASTTRACK_P_SERIES`` below carries no
``probe``/``identification`` for that reason: there simply is nothing to send
it that draws out an identifying reply. Chosen by hand, the same shape as
``NEWBOLD``.

Derby Magic (issue #633) carries two baud-rate variants: DerbyNet's
``DerbyMagic`` (19200 baud) and ``DerbyMagic9600`` (9600 baud) are, on the
wire, the same device — ``DerbyMagic9600``'s own definition is
``DerbyMagic``'s with only the port speed changed: same ``V`` prober command,
same ``Derby Magic`` identification banner, same setup, remote start, and
matchers. Real hardware sorts the two apart for free, because a device wired
for one speed answers garbled at the other, and ``probe.detect`` groups and
opens candidates by serial framing — so both variants carry ``probe`` and
``identification``, matching DerbyNet, while
``test_no_two_profiles_answer_the_same_probe_the_same_way`` enforces banner
uniqueness per serial framing. ``DERBY_MAGIC`` (19200 baud) is also the first
profile here at a framing other than the common 9600 8-N-1 besides NewBold's
own 1200/7/2.

ChampSRM (issue #635) was the last DerbyNet model left out, held back for the
reason above: it is a newer Champ firmware ("Rev H Copyright SRM
Enterprises") whose banner differs from the original's, and until now nobody
had brought a second identification pattern to test that difference against.
It turns out to need neither of the two judgment calls above. Unlike the
Derby Magic pair, its own ``.prober(...)`` call sends the *same* command as
``CHAMP`` (lowercase ``v``) but answers with a genuinely different banner —
``SRM.*Enterprises`` against ``CHAMP``'s ``eTekGadget SmartLine Timer`` — so
``test_no_two_profiles_answer_the_same_probe_the_same_way`` sees two distinct
first patterns and a prober tells the two apart exactly as it tells any other
pair of models apart. And unlike the FastTrack P-series, DerbyNet's own
``ChampSRM.java`` does call ``.prober(...)``, so there is a banner to search
for in the first place. ``CHAMP_SRM`` below is therefore an ordinary
probeable profile, ``detectable`` like most of the others.

The new firmware is also simpler than the original in two ways worth noting
at the top rather than only in the profile's own comment: it reports lanes
with plain digits instead of letters, and it sends an explicit ``S`` when a
race starts rather than relying on a polled gate opening the way ``CHAMP``
does — so ``CHAMP_SRM`` needs neither a lane-letter reader nor
``gate_open_starts_race``. DerbyNet's own definition calls no
``.setup(...)`` and no ``.heat_prep(...)`` for it either, the same absence
as ``FASTTRACK_P_SERIES``'s.
"""

import re

from .base import (
    Ack,
    Event,
    GateWatcher,
    Group,
    HeatPrep,
    Matcher,
    ScopedQuery,
    TimerProfile,
    lane_letter,
    lane_number,
    seconds,
)

# Shown to the operator on the timer check page and in the model picker, so
# these are written for a volunteer, not for us: what the support is based on,
# how far it has been checked, and what would move it forward. The MIT-licensed
# origin is credited in plain words here and in full at the top of this file.
_UNTESTED = (
    "Support for the {} comes from DerbyNet's notes, with thanks to Jeff "
    "Piazza. It has never been tried with the real device — treat it as a "
    "starting point, and a two-minute timer test would tell us how it really "
    "behaves."
)

_REPLAYED = (
    "Support for the {} comes from DerbyNet's notes, with thanks to Jeff "
    "Piazza, and has been checked against a recording of a real one — {}. "
    "No real heat has ever been run through it, though; a two-minute timer "
    "test would confirm it."
)


# ---------------------------------------------------------------------------
# NewBold DT / TURBO / DerbyStick
# ---------------------------------------------------------------------------
#
# The reason the port parameters became a profile field at all: this family is
# 1200 baud, 7 data bits, 2 stop bits, and opening it at the usual 8-N-1 gives
# silent garbage rather than an error.
#
# No prober, so it can never be auto-detected — DerbyNet has none either. It
# has to be chosen.

NEWBOLD = TimerProfile(
    name="NewBold DT, TURBO or DerbyStick",
    key="newbold",
    provenance=_UNTESTED.format("NewBold"),
    baud_rate=1200,
    data_bits=7,
    stop_bits=2,
    parity="N",
    gate_state_is_knowable=False,
    setup=(b" ",),
    heat_prep=HeatPrep(arm=b" "),
    matchers=(
        Matcher(
            re.compile(rb"(?<!\S)(\d)\s+(\d\.\d+)(?=\s|$)"),
            Event.LANE_RESULT,
            lane=Group(1, lane_number),
            time=Group(2, seconds),
            repeat=True,
        ),
    ),
)


# ---------------------------------------------------------------------------
# JIT Racemaster
# ---------------------------------------------------------------------------

JIT_RACEMASTER = TimerProfile(
    name="JIT Racemaster",
    key="jit-racemaster",
    provenance=_UNTESTED.format("JIT Racemaster"),
    gate_state_is_knowable=False,
    probe=(b"V",),
    identification=(
        re.compile(rb"JIT, Inc.*Racemaster Software"),
        re.compile(rb"^Software Version"),
    ),
    setup=(b"L",),
    heat_prep=HeatPrep(arm=b"R"),
    matchers=(
        Matcher(
            re.compile(
                rb"Place Single Lane Number:\s*(\d+)\s+"
                rb"Time in Seconds:\s*(\d+\.\d{4,})"
            ),
            Event.LANE_RESULT,
            lane=Group(1, lane_number),
            time=Group(2, seconds),
        ),
    ),
)


# ---------------------------------------------------------------------------
# DerbyTimer.com
# ---------------------------------------------------------------------------

DERBY_TIMER = TimerProfile(
    name="Derby Timer (derbytimer.com)",
    key="derbytimer",
    provenance=_REPLAYED.format(
        "Derby Timer",
        "its start-up message, gate answers, start signal and results all "
        "read correctly",
    ),
    probe=(b"R",),
    identification=(re.compile(rb"^RESET$"), re.compile(rb"^READY\s*\d+\s+LANES")),
    heat_prep=HeatPrep(unmask=b"C", mask=b"M", first_lane=b"1"),
    # RACE below is its own matcher, independent of the gate — so polling can
    # safely run while armed and stop the moment the race starts, without the
    # Champ's "gate-open is the only start signal" trap (issue #340).
    gate_state_is_knowable=True,
    gate_watcher=GateWatcher(
        command=b"G",
        matchers=(
            Matcher(re.compile(rb"^U$"), Event.GATE_CLOSED),
            Matcher(re.compile(rb"^D$"), Event.GATE_OPEN),
        ),
    ),
    # No documented device-side timeout for this one, unlike the MicroWizard's
    # measured 10s — this is purely so our own watchdog can reach
    # RESULTS_OVERDUE at all (issue #339). Matches the only number we have.
    result_timeout_seconds=10.0,
    # F forces the end of a race and reports whatever the timer has. Also
    # wired as force_results below, so the manual Force Results button sends
    # the same command rather than nothing (issue #339).
    force_results=(b"F",),
    on_event={Event.RESULTS_OVERDUE: (b"F",)},
    # The recording answers `C` (unmask) with `OK` and each `M<n>` (mask) with
    # `MASKING LANE <n>` (`#on C` / `#on M1..M3` in derbytimer.playback).
    # Declaring them lets TimerManager consume them against `_pending_acks`
    # and yield gate polling until the mask sequence settles, matching PDT's
    # `R` -> `K` ack handling.
    acks=(
        Ack(re.compile(rb"^C$"), re.compile(rb"^OK$")),
        Ack(re.compile(rb"^M\d+$"), re.compile(rb"^MASKING LANE \d+$")),
    ),
    matchers=(
        Matcher(re.compile(rb"^RACE$"), Event.RACE_STARTED),
        Matcher(
            re.compile(rb"^READY\s*(\d+)\s+LANES"),
            Event.LANE_COUNT,
            lane=Group(1, lane_number),
        ),
        Matcher(
            re.compile(rb"^\s*(\d)\s+(\d\.\d+)(\s.*|)"),
            Event.LANE_RESULT,
            lane=Group(1, lane_number),
            time=Group(2, seconds),
        ),
        # DerbyTimer emits `FINISH` after the lane results (see
        # derbytimer.playback and the commented-out `^FINISH$` line in
        # DerbyTimer.java). Results themselves complete the heat, so recognise
        # `FINISH` as benign informational traffic rather than an unrecognized
        # line.
        Matcher(re.compile(rb"^FINISH$"), Event.IGNORE),
    ),
)


# ---------------------------------------------------------------------------
# Bert Drake
# ---------------------------------------------------------------------------
#
# Reports gate-open unprompted *and* answers a gate query, and — unlike every
# other profile carrying both — this one genuinely needs both (issue #636).
# drakedev.com's protocol page documents `B` as "sent when race starts (gate
# opened - Begin)" and nothing else: the device has no push of its own for the
# gate *closing*, only the on-demand `C` query, answered `Gc`/`Go`. So
# gate_state_is_knowable is True here, not for its own sake, but because it is
# the only way ARMED→READY is reachable at all for this device — without it
# `polls_the_gate()` is false, nothing ever asks `C`, and READY (and so the
# pushed `B` below, which only means anything from READY) is a dead end. That
# was this profile's shape before #636: gate_state_is_knowable stayed False
# specifically to keep polling off, on the reasoning that nothing would ever
# tell the poll loop a race had started — true at the time, because a pushed
# `B` from READY only fell back to ARMED. It is no longer true: `B` now routes
# through gate_open_starts_race (below) into the same `_start_race()` a
# matched RaceStarted would use, which cancels the poll task as its first act
# — see `TimerManager._handle_event`'s `GateOpen` branch. So the Champ's
# #340/Pack936 trap (asking `C` straight through a live run) cannot recur: the
# pushed edge is exactly the "something" that used to be missing.

BERT_DRAKE = TimerProfile(
    name="Bert Drake timer",
    key="bert-drake",
    provenance=_UNTESTED.format("Bert Drake"),
    pre_probe=(b"R",),
    probe=(b"V",),
    identification=(re.compile(rb"Bert Drake"),),
    heat_prep=HeatPrep(arm=b"R"),
    gate_state_is_knowable=True,
    gate_open_starts_race=True,
    gate_watcher=GateWatcher(
        command=b"C",
        matchers=(
            Matcher(re.compile(rb"^Gc$"), Event.GATE_CLOSED),
            Matcher(re.compile(rb"^Go$"), Event.GATE_OPEN),
        ),
    ),
    # See DERBY_TIMER's comment: no documented device timeout, just enough to
    # let the watchdog reach RESULTS_OVERDUE (issue #339).
    result_timeout_seconds=10.0,
    force_results=(b"F",),
    on_event={Event.RESULTS_OVERDUE: (b"F",)},
    matchers=(
        Matcher(re.compile(rb"^B$"), Event.GATE_OPEN),
        Matcher(
            re.compile(rb"^\s*(\d)\s+(\d\.\d+)(\s.*|)"),
            Event.LANE_RESULT,
            lane=Group(1, lane_number),
            time=Group(2, seconds),
        ),
    ),
)


# ---------------------------------------------------------------------------
# PDT (dfgtec)
# ---------------------------------------------------------------------------
#
# The gate-closed answer is a bare `.`, which matches any character. It is the
# clearest reason gate answers are read only inside a poll's response window
# and never as general matchers.
#
# DerbyNet gives this timer an unconditional remote start (`S`), where the
# FastTrack's depends on an accessory being fitted. We still make the operator
# say the track has a gate release before offering it, because "the protocol
# has a command" and "this track has a solenoid on the gate" are different
# claims and only the operator knows the second.

PDT = TimerProfile(
    name="PDT timer (dfgtec.com/pdt)",
    key="pdt",
    provenance=_REPLAYED.format(
        "PDT",
        "its gate answers and results read correctly, and the recording is "
        "where the RACING start signal came from",
    ),
    # An empty pre-probe: DerbyNet sends nothing and waits, which settles a
    # timer that is mid-sentence when the port opens.
    pre_probe=(b"",),
    probe=(b"V",),
    identification=(re.compile(rb"vert="),),
    setup=(b"R", b"N"),
    remote_start=(b"S",),
    heat_prep=HeatPrep(unmask=b"U", mask=b"M", first_lane=b"1", arm=b"R"),
    # RACING/B below is its own matcher, independent of the gate poll, so the
    # gate can safely be polled while armed — see DERBY_TIMER's comment. This
    # is also what makes the documented Event.GATE_CLOSED -> "R" reset below
    # reachable: without a knowable gate state, READY (and so GATE_CLOSED) is
    # never entered.
    gate_state_is_knowable=True,
    gate_watcher=GateWatcher(
        command=b"G",
        matchers=(
            Matcher(re.compile(rb"^O$"), Event.GATE_OPEN),
            Matcher(re.compile(rb"^\.$"), Event.GATE_CLOSED),
        ),
    ),
    # See DERBY_TIMER's comment: no documented device timeout, just enough to
    # let the watchdog reach RESULTS_OVERDUE (issue #339).
    result_timeout_seconds=10.0,
    force_results=(b"F",),
    on_event={
        # "The Reset command needs to be sent after the gate is closed."
        Event.GATE_CLOSED: (b"R",),
        Event.RESULTS_OVERDUE: (b"F",),
    },
    # The recording answers every `R` with `K` (dfgtec's Ready Response) —
    # `#on R` / `K` in pdt.playback. Without this, `K` reached `parse_line`
    # unmatched and was silently dropped rather than consumed as the ack for
    # the reset sent from `setup`, `heat_prep.arm` and the GATE_CLOSED->R
    # above.
    acks=(Ack(re.compile(rb"^R$"), re.compile(rb"^K$")),),
    matchers=(
        # DerbyNet's profile matches `B`; the device in their recording says
        # `RACING`. Both are accepted rather than choosing between a profile
        # and a recording that disagree — a timer nobody here can test is not
        # the place to be clever about which one is right.
        Matcher(re.compile(rb"^(B|RACING)$"), Event.RACE_STARTED),
        Matcher(
            re.compile(rb"numl=(\d)"), Event.LANE_COUNT, lane=Group(1, lane_number)
        ),
        Matcher(
            re.compile(rb"(\d) - (\d+\.\d+)"),
            Event.LANE_RESULT,
            lane=Group(1, lane_number),
            time=Group(2, seconds),
        ),
        # Post-race informational lines emitted after lane results (see
        # pdt.playback). Results themselves complete the heat, so recognise
        # these as benign traffic (`Event.IGNORE`) rather than unrecognized
        # lines — otherwise a trailing status line arriving while the next
        # heat's `R` -> `K` ack is pending would pop `_pending_acks` as a
        # mismatch.
        Matcher(re.compile(rb"^FINISH$"), Event.IGNORE),
        Matcher(re.compile(rb"^LIGHTING UP LANE \d+\b"), Event.IGNORE),
        Matcher(re.compile(rb"^READY$"), Event.IGNORE),
    ),
)


# ---------------------------------------------------------------------------
# The Judge (New Directions)
# ---------------------------------------------------------------------------
#
# Lane masking uses the `om0` unmask / `om<n>` mask family (lanes numbered from
# '1', no separate arm command), terminated with `\r`.
#
# DerbyNet gives this a gate query and then notes that it never runs, because
# the profile also declares the gate unknowable — and that it is not even clear
# the timer supports the command. Left out rather than carried as decoration.
#
# DNFs arrive as ordinary lane results with a real time, just before the race
# is declared over, so there is nothing special to do with them.

THE_JUDGE = TimerProfile(
    name="The Judge (New Directions)",
    key="the-judge",
    provenance=_UNTESTED.format("The Judge"),
    command_eol=b"\r",
    gate_state_is_knowable=False,
    probe=(b"*",),
    identification=(re.compile(rb"Checking Valid Lanes"),),
    heat_prep=HeatPrep(unmask=b"om0", mask=b"om", first_lane=b"1"),
    # See DERBY_TIMER's comment: no documented device timeout, just enough to
    # let the watchdog reach RESULTS_OVERDUE (issue #339).
    result_timeout_seconds=10.0,
    force_results=(b"*",),
    on_event={Event.RESULTS_OVERDUE: (b"*",)},
    matchers=(
        Matcher(re.compile(rb"^G[oO]!?$"), Event.RACE_STARTED),
        Matcher(
            re.compile(rb"Number of Lanes:?\s+(\d)"),
            Event.LANE_COUNT,
            lane=Group(1, lane_number),
        ),
        Matcher(
            re.compile(rb"^Lane\s+(\d)\s+0*(\d+\.\d+)(\s.*)?$"),
            Event.LANE_RESULT,
            lane=Group(1, lane_number),
            time=Group(2, seconds),
        ),
        # DerbyNet maps `Race Over.*` to `RACE_FINISHED` (noting it is
        # redundant because DNFs arrive as lane results before `Race Over`).
        # Results themselves complete the heat here, so recognise `Race Over.*`
        # as benign informational traffic rather than an unrecognized line.
        Matcher(re.compile(rb"Race Over.*"), Event.IGNORE),
    ),
)


# ---------------------------------------------------------------------------
# "The Champ" (SmartLine / BestTrack)
# ---------------------------------------------------------------------------
#
# Note the gate answers are the *opposite* way round from the FastTrack's: here
# 0 is closed and 1 is open. Transcribing one from the other would have been
# wrong in the most quietly damaging way available.
#
# DerbyNet additionally interrogates this timer for its lane count with an `on`
# query whose answer is a bare digit — too broad for an ordinary matcher, the
# same reason the gate answers above are read through `gate_watcher` rather
# than `matchers`. `lane_count_query` (issue #637) is that safe place: a
# `ScopedQuery` asked once, right after setup completes on connect, and read
# only inside the short window that follows — never a general matcher, so a
# bare "4" arriving any other time is ordinary unclaimed traffic.
#
# GPRM's compatibility matrix lists a "Photo Finish Trigger" for this model,
# on double-sided units only (#553). The trigger is a discrete hardware signal
# — a contact closure or a flash-sync line firing a camera at the line — not a
# serial message, so there is nothing to match here and no way for us to tell
# a single-sided unit from a double-sided one over the wire. The flag below is
# a plain datasheet claim for that reason, same as every other capability on
# this profile: nobody here has run one.

CHAMP = TimerProfile(
    name='"The Champ" (SmartLine / BestTrack)',
    key="champ",
    provenance=_UNTESTED.format("Champ")
    + (
        " Its Photo Finish Trigger is documented for double-sided units only, "
        "which this profile cannot distinguish from a single-sided one."
    ),
    command_eol=b"\r",
    max_lanes=6,
    has_photo_finish_trigger=True,
    pre_probe=(b"",),
    probe=(b"v",),
    identification=(re.compile(rb"eTekGadget SmartLine Timer"),),
    # r resets; the or/ol/od/op/rs group interrogates settings; ol0 makes lane 1
    # report as "A" and op3 sets the place character. DerbyNet leaves out the
    # documented `ox0` because it makes the timer stop answering for a second
    # or two, swallowing everything sent after it.
    setup=(b"r", b"or", b"ol", b"od", b"op", b"rs", b"ol0", b"op3"),
    heat_prep=HeatPrep(unmask=b"om0", mask=b"om", first_lane=b"1", arm=b"rg"),
    # This device has no matcher of its own for a race starting — the gate
    # opening *is* the only start signal, so gate_open_starts_race routes a
    # polled gate-open observed from READY through the same handling as a
    # matched RaceStarted (stop polling, RUNNING, send the on-start commands)
    # rather than back to ARMED. gate_state_is_knowable has to be True for
    # that: it is what makes polling — and therefore READY — reachable at
    # all. Polling itself stops the instant the race starts, which is what
    # keeps `rs` from being sent during a live run, the documented Pack936
    # failure below.
    gate_state_is_knowable=True,
    gate_open_starts_race=True,
    gate_watcher=GateWatcher(
        command=b"rs",
        matchers=(
            Matcher(re.compile(rb"^0$"), Event.GATE_CLOSED),
            Matcher(re.compile(rb"^1$"), Event.GATE_OPEN),
        ),
    ),
    # `on` draws the lane count out as a bare digit — see the module comment
    # above this profile for why that has to be a `ScopedQuery` rather than an
    # ordinary matcher.
    lane_count_query=ScopedQuery(
        command=b"on",
        matchers=(
            Matcher(
                re.compile(rb"^(\d)$"), Event.LANE_COUNT, lane=Group(1, lane_number)
            ),
        ),
    ),
    # See DERBY_TIMER's comment: no documented device timeout, just enough to
    # let the watchdog reach RESULTS_OVERDUE (issue #339).
    result_timeout_seconds=10.0,
    # ra also force-ends the race, so Force Results sends it too rather than
    # nothing (issue #339).
    force_results=(b"ra",),
    on_event={
        # rg = "return results when the race ends". DerbyNet's note: a gate
        # query sent after this cancels it, and Pack936 found that sending it
        # too soon after gate-open made the timer resend the previous heat's
        # results. Our gate polling stops when a race starts for that reason.
        Event.RACE_STARTED: (b"rg",),
        # ra = force the end of the race, return results, then reset.
        Event.RESULTS_OVERDUE: (b"ra",),
    },
    matchers=(
        Matcher(
            re.compile(rb" *([A-Z])=(\d\.\d+)([^ ]?)"),
            Event.LANE_RESULT,
            lane=Group(1, lane_letter),
            time=Group(2, seconds),
            repeat=True,
        ),
    ),
)


# ---------------------------------------------------------------------------
# ChampSRM
# ---------------------------------------------------------------------------
#
# https://github.com/jeffpiazza/derbynet/blob/master/timer/src/org/jeffpiazza/derby/profiles/ChampSRM.java
# (issue #635) — the last DerbyNet model this project had left out. It shares
# a name and a probe command with CHAMP above, but is a distinct, newer
# firmware ("Rev H Copyright SRM Enterprises" — "not even a valid copyright",
# DerbyNet's own comment says) that answers differently and is simpler in two
# ways: it numbers its lanes instead of lettering them, and it sends an
# explicit `S` the instant a race starts rather than leaving the polled gate
# opening as the only signal, so this profile needs neither `lane_letter` nor
# `gate_open_starts_race`. DerbyNet's own definition is nine lines and calls
# no `.setup(...)` and no `.heat_prep(...)` at all — the same absence as
# FASTTRACK_P_SERIES's, so lane masking and arming are left to HeatPrep()'s
# defaults (nothing sent). The device's own comment lists a
# handful of single-letter commands this firmware answers rather than "?" to
# — A, C, D, F, R, v — but DerbyNet's profile never sends any of them beyond
# the probe's `v`, so neither does this one; a command with no documented
# reply is not something to invent.
#
# The lane-result pattern is the Champ's own shape with digits instead of
# letters — ` *(\d)=(\d\.\d+)([^ ]?)`, taken verbatim from ChampSRM.java — so
# `repeat=True` for the same reason: a line reporting more than one lane at
# once. The optional third group is an optional place character, left
# uncaptured for the same reason as the Champ's and the FastTrack P-series':
# DerbyNet's own `.match(...)` call passes only the lane and time groups
# through, not this one.

CHAMP_SRM = TimerProfile(
    name='"The Champ" (SRM)',
    key="champ-srm",
    provenance=_UNTESTED.format("ChampSRM")
    + (
        ' A newer "Champ" firmware, identified by a different banner than the '
        "plain Champ profile above — nothing here treats the two as the same "
        "device."
    ),
    command_eol=b"\r",
    max_lanes=6,
    gate_state_is_knowable=False,
    # Pre-probe lets the timer settle, same as CHAMP's own.
    pre_probe=(b"",),
    probe=(b"v",),
    identification=(re.compile(rb"SRM.*Enterprises"),),
    matchers=(
        # Deliberately anchored (DerbyNet's ChampSRM.java uses unanchored "S"):
        # TimerManager runs parse_line on incoming lines including the banner
        # "Rev H Copyright SRM Enterprises", so an unanchored "S" would match
        # "SRM" and falsely emit RaceStarted.
        Matcher(re.compile(rb"^S$"), Event.RACE_STARTED),
        Matcher(
            re.compile(rb" *(\d)=(\d\.\d+)([^ ]?)"),
            Event.LANE_RESULT,
            lane=Group(1, lane_number),
            time=Group(2, seconds),
            repeat=True,
        ),
    ),
)


# ---------------------------------------------------------------------------
# Derby Magic
# ---------------------------------------------------------------------------
#
# http://www.derbymagic.com/files/Timer.pdf, http://www.derbymagic.com/files/GPRM.pdf
# (issue #633). Two variants, at two baud rates, and otherwise byte-for-byte
# the same device — both carry `probe=(b"V",)` and the `Derby Magic` banner,
# matching DerbyNet's `DerbyMagic.java` and `DerbyMagic9600.java`.
#
# Unlike the Champ / ChampSRM / FastTrack P-series, DerbyNet's
# `DerbyMagic.java` passes group 3 to `Event.LANE_RESULT`, where
# `TimerDeviceWithProfile.java` decodes it as `char - '!' + 1` (`!` = 1st
# through `(` = 8th for this 8-lane timer).


def _derby_magic_place(raw: bytes) -> int:
    """Decode Derby Magic's ASCII place symbol (``!`` = 1st .. ``(`` = 8th).

    Matches DerbyNet's ``TimerDeviceWithProfile`` (``char - '!' + 1``) for
    places 1..8 (``max_lanes=8``); any other punctuation matched by
    ``[!-/:-@]`` returns 0 (unreported).
    """
    if len(raw) == 1:
        place = raw[0] - ord("!") + 1
        if 1 <= place <= 8:
            return place
    return 0


DERBY_MAGIC = TimerProfile(
    name="Derby Magic timer",
    key="derby-magic",
    provenance=_UNTESTED.format("Derby Magic"),
    baud_rate=19200,
    max_lanes=8,
    gate_state_is_knowable=False,
    probe=(b"V",),
    identification=(re.compile(rb"Derby Magic"),),
    setup=(b"R",),
    remote_start=(b"S",),
    matchers=(
        Matcher(re.compile(rb"^B$"), Event.RACE_STARTED),
        Matcher(
            re.compile(rb"([1-8])=(\d\.\d+)([!-/:-@])? *"),
            Event.LANE_RESULT,
            lane=Group(1, lane_number),
            time=Group(2, seconds),
            place=Group(3, _derby_magic_place),
            repeat=True,
        ),
    ),
)


DERBY_MAGIC_9600 = TimerProfile(
    name="Derby Magic timer (9600 baud)",
    key="derby-magic-9600",
    provenance=_UNTESTED.format("Derby Magic (9600 baud)"),
    # baud_rate defaults to 9600, matching DerbyNet's DerbyMagic9600.java
    # (which inherits DerbyMagic.profile() and overrides only the port speed).
    max_lanes=8,
    gate_state_is_knowable=False,
    probe=(b"V",),
    identification=(re.compile(rb"Derby Magic"),),
    setup=(b"R",),
    remote_start=(b"S",),
    matchers=(
        Matcher(re.compile(rb"^B$"), Event.RACE_STARTED),
        Matcher(
            re.compile(rb"([1-8])=(\d\.\d+)([!-/:-@])? *"),
            Event.LANE_RESULT,
            lane=Group(1, lane_number),
            time=Group(2, seconds),
            place=Group(3, _derby_magic_place),
            repeat=True,
        ),
    ),
)


# ---------------------------------------------------------------------------
# FastTrack P-series
# ---------------------------------------------------------------------------
#
# https://github.com/jeffpiazza/derbynet/blob/master/timer/src/org/jeffpiazza/derby/profiles/FastTrackPSeries.java
# (issue #634). Not the MicroWizard's own FastTrack K/Q family in
# `microwizard.py` — a different lineage that happens to share a brand name.
#
# DerbyNet's definition is nine lines: baud/framing, six lanes, an unknowable
# gate, a single setup command `RF`, and one matcher. No `.prober(...)` call
# at all, which by the Profile class's own comment ("No prober => not
# detectable") is DerbyNet's own way of saying this device cannot be found.
# No heat_prep either: DerbyNet declares none,
# the same absence as CHAMP_SRM's, so lane masking and arming are left to
# HeatPrep()'s defaults (nothing sent).
#
# The lane-result pattern is character-for-character the Champ's own —
# ` *([A-Z])=(\d\.\d+)([^ ]?)` — lettered lanes, an optional trailing place
# character. Left uncaptured for the same reason as the Champ's: DerbyNet's
# own `.match(...)` passes only groups 1 and 2, not group 3. `repeat=True` for
# the same reason too — a device answering in this shape reports every lane on
# one line.

FASTTRACK_P_SERIES = TimerProfile(
    name="FastTrack P-series",
    key="fasttrack-p-series",
    provenance=_UNTESTED.format("FastTrack P-series")
    + (
        " DerbyNet carries it with no prober at all — its own definition "
        "calls neither a probe command nor an identification pattern, so "
        "there is nothing to send it that draws out a reply distinguishing "
        "it from anything else. It has to be chosen by hand, the same as "
        "NewBold."
    ),
    max_lanes=6,
    gate_state_is_knowable=False,
    # No probe/identification: see the module docstring and the comment
    # above. Chosen by hand, exactly like NEWBOLD.
    setup=(b"RF",),
    heat_prep=HeatPrep(),
    matchers=(
        Matcher(
            re.compile(rb" *([A-Z])=(\d\.\d+)([^ ]?)"),
            Event.LANE_RESULT,
            lane=Group(1, lane_letter),
            time=Group(2, seconds),
            repeat=True,
        ),
    ),
)


#: Everything adapted here, in the order a prober should try them. Profiles
#: without an identification banner are included for selection but the prober
#: skips them on its own.
ADAPTED_FROM_DERBYNET: tuple[TimerProfile, ...] = (
    DERBY_TIMER,
    BERT_DRAKE,
    PDT,
    THE_JUDGE,
    CHAMP,
    CHAMP_SRM,
    JIT_RACEMASTER,
    NEWBOLD,
    DERBY_MAGIC,
    DERBY_MAGIC_9600,
    FASTTRACK_P_SERIES,
)
