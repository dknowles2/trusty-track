"""MicroWizard K1/K2/K3, and the FastTrack timers that share its protocol.

Sold by Micro Wizard as the FastTrack K-series. The protocol notes below come
from the device documentation and from DerbyNet's FastTrack profile, which has
been in front of this hardware at real events for years.

DerbyNet ships one class for the whole family — "FastTrack K- or Q-series" —
and this profile follows that: the K2F, K3F, Q1 and Q2 variants speak the same
commands as a plain K1/K2/K3 (with Q-series identifying as ``Model: Q...`` on
line 2 of the ``RV`` banner) and share this single profile rather than splitting
capabilities per variant. That matters for the two capability flags below
(#553): GPRM's compatibility matrix lists "Indicate Timing Started" and "Count
Down Clock" only for the F/Q variants, not the plain K-series, and this single
profile does not distinguish them — a K1 owner could be seeing an optimistic
claim. DerbyNet's own `setup()` sends the enhanced-format command (`N2`) to the
whole family unconditionally, which is the closest thing to real-world evidence
that treating them alike is survivable; the timer check page's provenance note
is where the caveat lives.
"""

import re

from .base import (
    Ack,
    Event,
    Group,
    HeatPrep,
    Matcher,
    TimerProfile,
    lane_letter,
    lane_number,
    place_number,
    place_symbol,
    seconds,
)

# Every lane on one line, in the "new format" that N1 selects:
#   A=3.001! B=3.002" C=3.003# D=3.004$ E=3.005% F=3.006&
# The trailing symbol is the place. Some firmware marks only the winner, which
# is why the place group is allowed to come back empty.
_MULTI_LANE = re.compile(rb"([A-P])\s*=\s*(\d+(?:\.\d+)?)\s*([!\"#$%&]?)")

# The older single-result line: lane, time, place.
#   1    3.452  1
# A leading '@' or '>' is tolerated. The framer normally splits those off as
# messages in their own right, since they are in `immediate_chars`, but the
# device emits them as prefixes often enough to be worth allowing here.
_SINGLE_LANE = re.compile(rb"^[@>]*\s*(\d+)\s+([\d.!\s]+?)\s+(\d+)\s*$")

# The gate opened and the timer began counting.
_GATE_OPEN = re.compile(rb"^@$")

# The gate closed. While the timer is armed this means the cars are staged
# behind a latched gate, which is the ARMED to READY transition; it says
# nothing about a run already under way.
_GATE_CLOSED = re.compile(rb"^>$")

# Line 1 of the RV response: "Copyright (c) Micro Wizard 2002-2009"
_COPYRIGHT = re.compile(rb"micro\s*wizard", re.IGNORECASE)
# Line 2, in the forms real firmware produces:
#   "K2 Version 2.3A  Serial Number29284"      (no space before the number)
#   "K3 Version 1.05A  Serial Number 15985"    (a space, from a K3 recording)
#   "K2F Version ..." / "K3F Version ..."      (F variants)
#   "Model: Q1 ..." / "Model: Q2 ..."          (Q-series, from DerbyNet's `^K|Model: Q`)
# Requiring whitespace after `K<digit>` (rather than DerbyNet's bare `^K`) keeps
# this from swallowing a lane-11 result like `K=3.001!` (or `K1=3.001!`) in
# `parse_line`, since `_VERSION` is also an `Event.IGNORE` matcher ahead of
# `_MULTI_LANE`.
_VERSION = re.compile(
    rb"^(?:K\d\w*\s+.*|Model:\s*Q.*)$",
    re.IGNORECASE,
)

# 'AC' answers MG; '*' answers RE, N1, N2, LR and the per-lane mask commands.
_AC = re.compile(rb"^AC$")
_STAR = re.compile(rb"^\*$")


MICROWIZARD = TimerProfile(
    name="MicroWizard K1/K2/K3",
    key="microwizard",
    provenance=(
        "Support was written from Micro Wizard's own documentation and "
        "DerbyNet's notes, and checked against a recording of a real K3 — its "
        "start-up message and a full set of results, including two cars that "
        "never finished, all read correctly. No real heat has ever been run "
        "through it, though; a two-minute timer test would tell us it works. "
        "The Indicate Timing Started and Count Down Clock capabilities below "
        "are documented for the K2F/K3F/Q1/Q2 variants specifically, which "
        "share this single profile with the plain K1/K2/K3 — treat them as "
        "a claim about the family, not a confirmation for your unit."
    ),
    baud_rate=9600,
    delimiter=b"\r",
    immediate_chars=(b"@", b">"),
    # N2, in `setup` below, turns on real-time gate feedback, so the device
    # reports both edges and READY is reachable.
    gate_state_is_knowable=True,
    max_lanes=6,
    # The device silently discards results and resets if no finish is detected
    # within 10 seconds of the gate opening. It sends no notification.
    result_timeout_seconds=10.0,
    # RV asks for the two-line banner below. The prober sends it, because the
    # prober only ever runs with nothing connected and no heat in progress.
    #
    # `on_connect` is deliberately left empty: it fires on every reconnect,
    # including one that happens mid-event, and interrogating a timer in the
    # middle of a heat is a good way to confuse it. Sending RV there also used
    # to cause a re-initialization loop on reboot, which is why it was removed.
    # A live connection waits for the device to say something instead — any
    # parseable line, banner or result, takes it out of CONNECTED.
    probe=(b"RV",),
    on_connect=(),
    identification=(_COPYRIGHT, _VERSION),
    # RE resets eliminator mode (so all lanes report, not just 1st place),
    # N1 selects the new result format, N2 real-time gate feedback.
    setup=(b"RE", b"N1", b"N2"),
    # MG clears every lane mask, M<letter> masks one lane out, LR arms.
    heat_prep=HeatPrep(unmask=b"MG", mask=b"M", first_lane=b"A", arm=b"LR"),
    # LR resets, arms or aborts depending on context.
    abort=(b"LR",),
    # RA reports every lane immediately.
    force_results=(b"RA",),
    # LG releases the start gate — but only on a track fitted with Micro
    # Wizard's light tree and automatic gate release, which is an accessory
    # rather than part of the timer. Nothing in the protocol says whether it is
    # there: DerbyNet gates the command behind a command-line flag, and here it
    # is behind the track's `remote_start_installed` setting. Sending LG to a
    # timer without the accessory does nothing; offering the operator a button
    # that does nothing is the failure worth avoiding.
    remote_start=(b"LG",),
    # N2 above is what makes this true: the device pushes `@` the instant the
    # gate opens (matched straight to RACE_STARTED below), rather than us
    # inferring a start from a polled gate reading the way #340 has to for the
    # Champ. That is exactly GPRM's "Indicate Timing Started" column. See the
    # module docstring for why this is claimed for the whole family rather
    # than only the K2F/K3F/Q1/Q2 units GPRM lists it for.
    indicates_timing_started=True,
    # GPRM's "Count Down Clock" column. Nothing to send: the F/Q variants
    # drive their own countdown display from firmware as part of the ordinary
    # LR arm sequence. Same family caveat as above.
    has_countdown_clock=True,
    acks=(
        Ack(re.compile(rb"^MG$", re.IGNORECASE), _AC),
        Ack(re.compile(rb"^(RE|N1|N2|LR|M[A-P])$", re.IGNORECASE), _STAR),
    ),
    matchers=(
        Matcher(_GATE_OPEN, Event.RACE_STARTED),
        Matcher(_GATE_CLOSED, Event.GATE_CLOSED),
        Matcher(_COPYRIGHT, Event.IGNORE),
        Matcher(_VERSION, Event.IGNORE),
        Matcher(_AC, Event.UNEXPECTED),
        Matcher(_STAR, Event.UNEXPECTED),
        Matcher(
            _MULTI_LANE,
            Event.LANE_RESULT,
            lane=Group(1, lane_letter),
            time=Group(2, seconds),
            place=Group(3, place_symbol),
            repeat=True,
        ),
        Matcher(
            _SINGLE_LANE,
            Event.LANE_RESULT,
            lane=Group(1, lane_number),
            time=Group(2, seconds),
            place=Group(3, place_number),
        ),
    ),
)
