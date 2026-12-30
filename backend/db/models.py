import enum
from typing import Optional

from sqlalchemy import (
    JSON,
    Boolean,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
    true,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy import text as sa_text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.domain.displays import DisplayView, QRTarget, ScrollBehavior
from backend.domain.scale_speed import DEFAULT_SCALE

from .database import Base


class TimerType(str, enum.Enum):
    FAKE = "FAKE"
    AUTO_DETECT_BACKEND = "AUTO_DETECT_BACKEND"
    AUTO_DETECT_PROXY = "AUTO_DETECT_PROXY"
    #: No timer exists for this track. Arming is refused (#490) and hand
    #: entry through the Override/Edit modal is how every result gets
    #: recorded — see `services/timer/devices/no_timer.py`.
    NONE = "NONE"


class CarNumberingStrategy(str, enum.Enum):
    PER_GROUP = "PER_GROUP"
    GLOBAL = "GLOBAL"
    MANUAL = "MANUAL"


class HeatKind(str, enum.Enum):
    """Whether a heat counts toward standings.

    ``FREE`` is an exhibition run: the timer records it and the audience display
    shows it, but scoring, scheduling and advancement ignore it.

    ``RUN_OFF`` (#550) is neither a schedule slot nor an exhibition — it is the
    operator putting two or more *tied* cars back on the track to settle the
    tie their own heats produced. It shares `FREE`'s shape (``round_id`` is
    null; it belongs to no generated round) but not `FREE`'s meaning: a free
    heat decides nothing, and a run-off decides a placement — see
    ``Heat.settles_round_id`` and ``domain.tiebreak.RUN_OFF``. Like `FREE` it
    is excluded by :func:`official_heats`, and for the same reason: it must
    never feed the aggregate score its own result exists to disentangle from.

    Historically this distinguished two *tables* with overlapping autoincrement
    sequences, so a bare heat id was ambiguous and had to be carried around with
    its kind (issue #4). Issue #6 makes it a column on the one table, which is
    what makes an id unambiguous again.
    """

    OFFICIAL = "OFFICIAL"
    FREE = "FREE"
    #: Settles a tie without joining the score that produced it (#550). See
    #: the class docstring and ``Heat.settles_round_id``.
    RUN_OFF = "RUN_OFF"


class RacingGroup(Base):
    __tablename__ = "racing_groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String, index=True)
    color: Mapped[str] = mapped_column(String, default="#000000")
    # Free text (#496 stage 2), where it was a seven-value `Rank` enum. Nothing
    # server-side reads this value to decide anything — `services/scoring.py`
    # passes it straight through onto the leaderboard for branding (#298) — so
    # there is no backend-owned vocabulary to constrain it against, the same
    # reasoning `Track.timer_profile` and `Race.appearance_theme` already
    # follow. The frontend's racing-group form offers the traditional Cub
    # Scout ranks as picker suggestions (`categoryPresets.ts`) rather than a
    # constraint, so a school typing "3rd Grade" is exactly as valid as a pack
    # picking "Wolf". The migration that dropped the enum carried every stored
    # value to the display string `rankLabel()` used to compute (`LION` to
    # "Lion"), so a value already on a racer's record needs no further lookup
    # here — the stored text is the label.
    division: Mapped[str | None] = mapped_column(String, nullable=True)
    race_id: Mapped[int] = mapped_column(Integer, ForeignKey("races.id"))
    car_number_range_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    car_number_range_end: Mapped[int | None] = mapped_column(Integer, nullable=True)

    race: Mapped["Race"] = relationship("Race", back_populates="racing_groups")
    racers: Mapped[list["Racer"]] = relationship("Racer", back_populates="racing_group")


class AwardKind(str, enum.Enum):
    """Where an award's recipient comes from — see :class:`Award`."""

    #: Computed from the standings: a source and a place.
    SPEED = "SPEED"
    #: Chosen by a person: Best Paint, Most Original, Judges' Choice.
    SPECIAL = "SPECIAL"


class SchedulingStrategy(str, enum.Enum):
    """A round's *format* — how it is raced.

    `GENERAL` is the ordinary qualifying round: everyone races the same
    number of heats. It says nothing about the *algorithm* that builds its
    schedule — today that is always the Partial Perfect Chart in
    `domain/scheduling.py` — because #1090 splits that seam into its own
    `SchedulingAlgorithm` enum. Renamed from `PPC` there so a round's format
    and its scheduling algorithm are not the same word for two things.
    """

    GENERAL = "GENERAL"
    #: Ladderless elimination: lose `Round.elimination_losses` heats and you
    #: are out; the schedule grows a wave at a time as results land, and the
    #: last car standing wins. See `domain/elimination.py`.
    ELIMINATION = "ELIMINATION"
    #: Balanced racing (GPRM calls it "Dynamic"): the first phase is random,
    #: and each later phase matches cars with similar records against each
    #: other, so more children get to win a heat. Everyone races once per
    #: phase, nobody is eliminated, and the round ends after
    #: `Round.balanced_phases` phases. See `domain/balanced.py`.
    BALANCED = "BALANCED"


class SchedulingAlgorithm(str, enum.Enum):
    """How a `GENERAL` round's schedule is *built* — #1090's seam.

    `SchedulingStrategy.GENERAL` is the format (everyone races the same
    number of heats); this is the algorithm that produces it. The registry
    is `domain/schedulers/__init__.py`, keyed on these values' own strings
    (CLAUDE.md's "Enum-ish values cross the boundary as plain strings" —
    `domain/` imports no SQLAlchemy, so it never sees this enum itself).

    `PPC` (`domain/scheduling.py`) is the long-standing default and the
    only algorithm every round built before this enum existed used, which
    is why `Round.algorithm` is nullable and a null value means `PPC`
    rather than meaning nothing — see that column's own docstring.
    """

    #: Partial Perfect Chart: every car runs every lane once; heats are as
    #: full as the field allows; opponent variety is a best-effort
    #: heuristic. See `domain/scheduling.py`.
    PPC = "PPC"
    #: Lane rotation ("chaotic rotation"): a car's next heat is its
    #: previous lane plus one; every car still runs every usable lane once.
    #: See `domain/schedulers/rotation.py`.
    ROTATION = "ROTATION"
    #: Perfect-N chart: every car runs every lane once *and* every pair of
    #: cars meets the same number of times — a true balanced design, not
    #: PPC's best-effort opponent variety. Only exists for the field sizes a
    #: published chart covers; `available_for` names the rest. See
    #: `domain/schedulers/perfect_n.py`.
    PERFECT_N = "PERFECT_N"


class ScoringStrategy(str, enum.Enum):
    """See `backend/domain/scoring.py` for what each member means and how it
    aggregates. ``CUMULATIVE_TIME`` and ``FASTEST_TIME`` (#547 stage 1) are
    GPRM's remaining two scoring methods; the module docstring there is the
    one place their rules are written out."""

    TIMED = "TIMED"
    POINTS = "POINTS"
    CUMULATIVE_TIME = "CUMULATIVE_TIME"
    FASTEST_TIME = "FASTEST_TIME"


class TiebreakMethod(str, enum.Enum):
    """How a shared score is broken at a cut — advancement, an award's place,
    the standings themselves (#540). Values equal names, same as
    `ScoringStrategy`, so they cross into `backend.domain.tiebreak` as plain
    strings unchanged; that module holds the same five constants and the
    rules for each.

    `SHARED` is the default and is not a no-op *feature* so much as a no-op
    *outcome*: it leaves a tie exactly as unresolved as it is today, which is
    what an install upgrading into this needs — the same reasoning
    `weight_limit_oz` (#205) and `display_theme`'s `"MATCH_APP"` (#498) both
    follow for their own off states.
    """

    SHARED = "SHARED"
    BEST_TIME = "BEST_TIME"
    TOTAL_TIME = "TOTAL_TIME"
    COUNTBACK = "COUNTBACK"
    HEAD_TO_HEAD = "HEAD_TO_HEAD"


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String, unique=True, index=True)
    # server_default keeps the model in step with migration 0002, which needs
    # one to add this NOT NULL column to tables that already have rows.
    debug_mode: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )

    # Operator and check-in PINs, as `salt$hash` (#15). Null means unset, and an
    # unset *operator* PIN means no enforcement at all — see `api/auth.py`.
    # There is one Organization per install, so this is where install-wide settings
    # live; it is not a per-race setting.
    operator_pin_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    checkin_pin_hash: Mapped[str | None] = mapped_column(String, nullable=True)

    # Which theme the Display and Printables surfaces render (#498). A
    # `ThemeKey` (`frontend/src/theming/themes.ts` — the frontend holds the
    # one canonical copy of what a theme actually is, the same way the
    # backend holds the one copy of a timer profile) or the sentinel
    # `"MATCH_APP"`, never validated here: this column is a passthrough, not
    # a rule the backend branches on.
    #
    # Plain `String`, not `SAEnum` — unlike `TimerType`/`ScoringStrategy`,
    # nothing server-side reads this value to decide anything, so there is no
    # backend-owned vocabulary to constrain it against (the same reasoning
    # `Track.timer_profile` already follows).
    #
    # `MATCH_APP` is itself the "off"/default state, so unlike
    # `weight_limit_oz` or the PINs there is no bare-null "leave alone versus
    # clear" ambiguity needing a separate clear flag: absent on the input
    # means leave alone, and any explicit string — including `"MATCH_APP"` —
    # is a real value to set. See `InitialConfigInput` in `api/schema.py`.
    #
    # Per *install*, not per device — the opposite of the App theme, which
    # lives only in each device's `localStorage` (#498's "Where a theme is
    # picked"): walking to every wall display and check-in tablet to set the
    # same Display/Printables theme on each defeats the point of the existing
    # Displays system, which already pushes view state from the operator's
    # own list.
    display_theme: Mapped[str] = mapped_column(
        String, default="MATCH_APP", server_default=sa_text("'MATCH_APP'")
    )
    printables_theme: Mapped[str] = mapped_column(
        String, default="MATCH_APP", server_default=sa_text("'MATCH_APP'")
    )

    # The install-wide default words for a racing group and for the
    # organization itself (#496 stage 3) — what every screen and printout
    # called "Den" and "Pack" before this existed. Each stored as a singular
    # and a plural, because English plurals are irregular and deriving
    # "Classes" from "Class" is a rule nobody should own.
    #
    # Null means "use the built-in Scouting word" — there is deliberately no
    # non-null sentinel the way `display_theme` has `"MATCH_APP"`, because an
    # organization's own name for this concept could legitimately *be* any
    # string a `"DEFAULT"` sentinel might otherwise claim. That makes this
    # column shaped like `weight_limit_oz` and the PIN, not like the themes
    # above: absent on the input means leave alone, and there has to be a
    # separate `clearTerminology` flag to get back to null (see
    # `InitialConfigInput` in `api/schema.py`).
    #
    # `domain/terminology.py` is the one place that resolves these into what
    # a screen should actually show — never read directly for display.
    racing_group_singular: Mapped[str | None] = mapped_column(String, nullable=True)
    racing_group_plural: Mapped[str | None] = mapped_column(String, nullable=True)
    organization_singular: Mapped[str | None] = mapped_column(String, nullable=True)
    organization_plural: Mapped[str | None] = mapped_column(String, nullable=True)
    # The install-wide default word for a racer's vehicle (#551) — "Car" by
    # default, wrong for a Space Derby (rockets) or a Raingutter Regatta
    # (boats). Same null-means-inherit shape as the four columns above, and
    # the same reason there is no non-null sentinel: an organization's own
    # word for this could legitimately be any string. Deliberately not a
    # rename of `car_number`/`car_name`/`CarNumberingStrategy` and the rest —
    # those are storage and API, not display copy; only the word a screen
    # shows is configurable.
    vehicle_singular: Mapped[str | None] = mapped_column(String, nullable=True)
    vehicle_plural: Mapped[str | None] = mapped_column(String, nullable=True)
    # Which line-art glyph the vehicle word draws with (#551, stage 4) — one
    # of `domain.terminology.VEHICLE_ARTWORK_KEYS` ("car", "rocket", "boat").
    # A plain string, not `SAEnum`, matching `Award.artwork_key`: the
    # frontend's `PrintDecor.tsx` holds the one canonical vocabulary, and
    # nothing server-side branches on which key this is. Null means inherit,
    # same shape and same reason as the six columns above — an organization's
    # own artwork choice is a real value a `"DEFAULT"` sentinel might collide
    # with, so there is no non-null "off" state and `clearTerminology`
    # reaches this column too.
    vehicle_artwork_key: Mapped[str | None] = mapped_column(String, nullable=True)

    # How much of a racer's name a public screen may show, install-wide
    # (#552) — one of `domain.name_display.NAME_DISPLAY_VALUES`
    # (`"FULL"`, `"LAST_INITIAL"`, `"FIRST_ONLY"`). Plain `String`, not
    # `SAEnum`, the same reasoning as `vehicle_artwork_key`: nothing
    # server-side branches on this value, since every surface that renders a
    # name does so client-side.
    #
    # Null means `"FULL"` — and, unlike the terminology columns above,
    # that is the *whole* story here: `"FULL"` is itself a real, reachable
    # value (this is a closed three-value choice, not free text an
    # organization might legitimately want to store as `"FULL"` for some
    # other reason), so there is no separate `clearNameDisplay` flag at this
    # layer. Absent on `updateInitialConfig` leaves the column alone, and an
    # explicit `"FULL"` is already how an operator resets it — the same
    # shape `display_theme`'s `"MATCH_APP"` sentinel uses.
    #
    # `domain/name_display.py` is the one place this resolves into what a
    # screen should actually do — never read directly for display.
    name_display: Mapped[str | None] = mapped_column(String, nullable=True)

    # Whether a stored replay clip (#177 stage 2) survives longer than
    # delete-after-next-heat. Off by default: an install upgrading into this
    # keeps stage 1's exact behaviour (`services/replays.py`'s own
    # docstring) until an operator opts in, the same "off means unchanged"
    # shape `keep_replays`'s neighbours (`debug_mode`, `weight_limit_oz`)
    # already follow.
    keep_replays: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    # Two independent, optional bounds applied once a clip is uploaded while
    # `keep_replays` is on (`services/replays.py`'s `enforce_retention`):
    # the last N *heats* with a clip (reruns of the same heat count once —
    # see that module's docstring for why), and a total-size cap in
    # megabytes across every clip this race — any race — currently holds.
    # Null means unbounded at that one dimension; both null (the default
    # once `keep_replays` is turned on) means genuinely unbounded, which is
    # an operator's own choice to make and document, not a default this
    # column pretends is safe on an SD card. Plain `Integer`, not a fixed
    # enum of choices, the same reasoning `championship_trophies` already
    # uses for an operator-typed count.
    replay_retention_heats: Mapped[int | None] = mapped_column(Integer, nullable=True)
    replay_retention_mb: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Anonymous usage statistics (#1540). Enabled by default once first-run
    # setup completes, with an explicit opt-out in Initial Setup and System
    # Settings. `telemetry_install_id` is a random local UUIDv4 cleared on
    # opt-out; `telemetry_last_sent_at` is an ISO 8601 UTC timestamp string.
    telemetry_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=true()
    )
    telemetry_install_id: Mapped[str | None] = mapped_column(String, nullable=True)
    telemetry_last_sent_at: Mapped[str | None] = mapped_column(String, nullable=True)

    races: Mapped[list["Race"]] = relationship("Race", back_populates="organization")


class Track(Base):
    __tablename__ = "tracks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String, index=True, default="Main Track")
    lane_count: Mapped[int] = mapped_column(Integer, default=4)
    length_feet: Mapped[int | None] = mapped_column(Integer, nullable=True)
    timer_type: Mapped[TimerType] = mapped_column(
        SAEnum(TimerType), default=TimerType.FAKE
    )
    serial_port: Mapped[str | None] = mapped_column(String, nullable=True)
    #: Which timer model this track has, by ``TimerProfile.key``, or null to
    #: work it out.
    #:
    #: ``timer_type`` says how the timer is *reached* — not at all, over a
    #: serial port the backend holds, or over one the browser holds. This says
    #: *what it is*. They are separate questions: the same MicroWizard can be
    #: on either transport, and knowing the model does not tell you which.
    #:
    #: Null means probe for it, which is what every track did before #143.
    #: Naming a model matters for two reasons. Detection only works for a
    #: profile that answers an identifying question, and the NewBold family
    #: does not — so it was unreachable, shipped and impossible to select. And
    #: a probe *writes* to every port it tries, which an operator who already
    #: knows their hardware has no reason to allow.
    timer_profile: Mapped[str | None] = mapped_column(String, nullable=True)
    #: This track has a solenoid on the start gate, so software can release it.
    #:
    #: A setting rather than something detected, because nothing in any timer
    #: protocol says whether the accessory is fitted. It is off by default: the
    #: cost of a wrong `False` is a button that is not offered, and the cost of
    #: a wrong `True` is a gate that opens with nobody expecting it.
    remote_start_installed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    #: The timer's own lane 1 is wired to this track's *highest* lane.
    #:
    #: A finish-line unit is wired to lanes 1..N in whatever order the
    #: installer plugged it in, and nothing in any protocol says which. A
    #: setting on ``Track`` rather than on ``TimerProfile``, for the same
    #: reason as ``remote_start_installed`` (#111): it is a fact about this
    #: venue's cable, not about the device model — the same MicroWizard can
    #: be wired either way at two different tables. See #553.
    reverse_lanes: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    #: The vehicle-to-real-life ratio scale speed is computed against (#610).
    #: A ~7-inch BSA Pinewood Derby car against a ~175-inch real car is 1:25 —
    #: ``domain.scale_speed.DEFAULT_SCALE``, imported rather than repeated
    #: here so there is one place that says why 25. A float, not an int: a
    #: Space Derby rocket or a Raingutter Regatta boat is not built to a
    #: round ratio, and ``domain.scale_speed.scale_mph`` already takes a
    #: float.
    scale_ratio: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        default=DEFAULT_SCALE,
        server_default=sa_text(str(DEFAULT_SCALE)),
    )
    #: Whether scale speed is offered on this track's surfaces at all.
    #:
    #: A plain flag, not "length_feet > 0 and this" folded together — a
    #: track's length can be filled in later, and flipping this off is how an
    #: operator running a Space Derby (where the ratio does not apply, or the
    #: whole idea is unwanted) says so once rather than the length forever
    #: standing in for the choice. Every reader that decides whether to show
    #: scale speed (stage 4) ANDs this with ``length_feet`` being positive —
    #: this column alone does not guarantee a length exists to compute from.
    show_scale_speed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    #: The colour painted on each physical lane, if any (#611). One hex
    #: string per lane, index 0 meaning lane 1 — see
    #: `domain.lane_colors.color_for_lane`, which is the only rule that
    #: reads this column; the module docstring there explains why no
    #: `reverse_lanes` translation belongs at this lookup. A JSON array
    #: rather than a comma-separated string in a `String` column — the
    #: shape issue #5 spent a release removing — so SQLAlchemy's `JSON`
    #: type round-trips a plain `list[str]` with no hand-rolled
    #: (de)serialization. The default empty list means no lane has a
    #: configured colour, matching every track before this column existed;
    #: a blank entry at a given index means the same for that one lane.
    lane_colors: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list, server_default="[]"
    )

    races: Mapped[list["Race"]] = relationship("Race", back_populates="track")
    lane_outages: Mapped[list["LaneOutage"]] = relationship(
        "LaneOutage", back_populates="track", cascade="all, delete-orphan"
    )
    historical_records: Mapped[list["HistoricalTrackRecord"]] = relationship(
        "HistoricalTrackRecord", back_populates="track", cascade="all, delete-orphan"
    )


class HistoricalTrackRecord(Base):
    """A track record from before Trusty Track was keeping them.

    The computed records (`services/records.py`) never store anything — a
    corrected time must move them. A record set at the 2019 derby has no
    heats in this database to compute from, so it is the opposite case:
    primary data, entered by the operator, standing exactly as written. The
    same distinction the audit log draws — a claim about a moment that has
    passed.

    ``racer_name`` is free text, not a ``Racer`` foreign key: the child who
    set it is not on any roster this install has. ``race_name`` and
    ``race_date`` are labels for the sentence on the record board ("Derby
    2019, Mar 14 2019"), not references.

    Scoped to the **track** for the same reason a lane outage is — the
    record belongs to the hardware in the room — and deleted with it: a
    record of a track that no longer exists has nowhere to be shown.
    """

    __tablename__ = "track_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    track_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tracks.id", ondelete="CASCADE"), index=True
    )
    time_seconds: Mapped[float] = mapped_column(Float, nullable=False)
    racer_name: Mapped[str] = mapped_column(String, nullable=False)
    car_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    race_name: Mapped[str | None] = mapped_column(String, nullable=True)
    race_date: Mapped[str | None] = mapped_column(String, nullable=True)

    track: Mapped["Track"] = relationship("Track", back_populates="historical_records")


class LaneOutage(Base):
    """A lane of a track that is not currently usable (#171).

    A row per broken lane rather than a list on `Track`: a schedule asks "which
    lanes may I use", which is a set, and a set of small integers in a string
    column is the shape #5 spent a release removing. One row per outage also
    leaves somewhere to put a reason or a timestamp if this ever needs one.

    Presence is the whole meaning — a lane with no row is usable. There is no
    ``is_out_of_service`` flag, because a row saying a lane works is a row that
    can disagree with its own absence.

    Scoped to the **track**, not the race. The sensor is a property of the
    hardware in the room, and a venue running two races on one afternoon has
    the same dead lane in both.
    """

    __tablename__ = "lane_outages"
    __table_args__ = (UniqueConstraint("track_id", "lane", name="uq_lane_outage"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    track_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tracks.id", ondelete="CASCADE"), index=True
    )
    lane: Mapped[int] = mapped_column(Integer, nullable=False)

    track: Mapped["Track"] = relationship("Track", back_populates="lane_outages")


class Race(Base):
    __tablename__ = "races"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    organization_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("organizations.id")
    )
    track_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tracks.id"), nullable=True
    )
    name: Mapped[str] = mapped_column(String, unique=True, index=True, nullable=False)
    date_time: Mapped[str | None] = mapped_column(String, nullable=True)
    location: Mapped[str | None] = mapped_column(String, nullable=True)
    car_numbering_strategy: Mapped[CarNumberingStrategy] = mapped_column(
        SAEnum(CarNumberingStrategy), default=CarNumberingStrategy.MANUAL
    )
    global_start_number: Mapped[int] = mapped_column(Integer, default=1)
    championship_trophies: Mapped[int] = mapped_column(Integer, default=3)

    scoring_strategy: Mapped[ScoringStrategy] = mapped_column(
        SAEnum(ScoringStrategy), default=ScoringStrategy.TIMED
    )
    # How a shared score is broken at a cut — advancement, an award's place
    # (#540). `SHARED` (not resolved, today's silent behaviour made visible)
    # is the default, and needs a `server_default` — unlike `scoring_strategy`
    # above — because it is landing on a table that already has rows; every
    # existing race gets `SHARED` and reads no differently than it did before
    # this column existed. See `domain.tiebreak` for what each value does.
    tiebreaker: Mapped[TiebreakMethod] = mapped_column(
        SAEnum(TiebreakMethod),
        default=TiebreakMethod.SHARED,
        server_default=sa_text("'SHARED'"),
    )
    rules_configuration: Mapped[str | None] = mapped_column(String, nullable=True)
    # The pack's weight limit, in ounces (#205).
    #
    # A column of its own rather than a key in ``rules_configuration``, which is
    # a free-text string nothing reads and nothing writes: a number in a string
    # column is the shape #5 spent a release removing, and the first thing to
    # need it should not put it back.
    #
    # Null means no check, which is what every race created before this had.
    # It is deliberately *not* given a server default — applying a limit to a
    # race already part-way through inspection would suddenly flag cars a
    # person had already passed. New races are offered 5.0 by the form instead.
    weight_limit_oz: Mapped[float | None] = mapped_column(Float, nullable=True)
    auto_advance_heat: Mapped[bool] = mapped_column(Boolean, default=False)
    #: Whether a phone holding no PIN may vote for a `SPECIAL` award right now
    #: (#305). The one exception to `Role.VIEWER: frozenset()` in `api/auth.py`
    #: rides on this being true — see `crud.cast_vote`. An operator toggle, not
    #: coupled to racing progress: closing it before the ceremony is judgment,
    #: not something this column enforces. Off by default, like every other
    #: install-wide switch here (the PIN, the chime) — an upgraded install does
    #: not suddenly start accepting ballots.
    voting_open: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # A per-race override of the organization's terminology (#496 stage 3) —
    # the venue running the pack derby in March and the school science fair
    # in May under one install and one organization. Null means "inherit the
    # organization's word", the same layering as `Organization`'s own
    # columns above, and needs the same `clearTerminology` flag to get back
    # to null once set — see `RaceUpdateInput` in `api/schema.py`.
    racing_group_singular: Mapped[str | None] = mapped_column(String, nullable=True)
    racing_group_plural: Mapped[str | None] = mapped_column(String, nullable=True)
    organization_singular: Mapped[str | None] = mapped_column(String, nullable=True)
    organization_plural: Mapped[str | None] = mapped_column(String, nullable=True)
    # A per-race override of the organization's vehicle word (#551), the
    # same shape and the same `clearTerminology` flag as the four columns
    # above.
    vehicle_singular: Mapped[str | None] = mapped_column(String, nullable=True)
    vehicle_plural: Mapped[str | None] = mapped_column(String, nullable=True)
    # A per-race override of the organization's vehicle artwork (#551, stage
    # 4), the same shape and the same `clearTerminology` flag as the six
    # columns above. See `Organization.vehicle_artwork_key`.
    vehicle_artwork_key: Mapped[str | None] = mapped_column(String, nullable=True)
    # A per-race override of the organization's name-display default (#552)
    # — the venue that wants full names at the March pack derby and last
    # initials at the May science fair. Null means "inherit the
    # organization's setting", *unlike* `Organization.name_display` above:
    # here null and `"FULL"` are different answers (inherit vs. an explicit
    # override to show full names regardless of what the organization has
    # chosen), so this column needs the same `clearNameDisplay` escape hatch
    # as the terminology columns' `clearTerminology` — see
    # `RaceUpdateInput` in `api/schema.py`.
    name_display: Mapped[str | None] = mapped_column(String, nullable=True)
    # A per-race override of the organization's Display/Printables themes
    # (#1081) — the venue running a regular derby in Field Uniform and a
    # space-themed "Rocket Derby" the same season, without re-theming the
    # install before and after each one. Null means "inherit the install's
    # setting", the same layering `domain/theme.py` gives terminology and
    # name-display; *unlike* the terminology columns, `"MATCH_APP"` here is
    # an ordinary value (Field Uniform, pinned to this race regardless of
    # what the install picks later) rather than the inherit state — the
    # same distinction `name_display`'s explicit `"FULL"` makes against its
    # own null — so getting back to null needs the same `clearDisplayTheme`/
    # `clearPrintablesTheme` escape hatch `clearNameDisplay` uses. The App
    # theme has no race-level column at all: it lives only in each device's
    # own `localStorage` and never reaches the server (#498's "Where a theme
    # is picked").
    display_theme: Mapped[str | None] = mapped_column(String, nullable=True)
    printables_theme: Mapped[str | None] = mapped_column(String, nullable=True)
    #: One interleaved running order across the race's racing groups, rather
    #: than a block per group (#549 stage 2). Off by default — running one
    #: den at a time is how many packs deliberately structure an event, and
    #: this changes only the *sequence* heats run in, never what a round
    #: schedules or how it scores (`domain/running_order.py`). Applied by
    #: `applyMasterRunningOrder`, which writes `Heat.heat_number` through the
    #: same door `reorderHeats` uses; nothing here reorders heats by itself.
    master_running_order: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    #: How many of each racer's worst counted results to drop before scoring
    #: (#547 stage 2) — a modifier over whichever `scoring_strategy` is
    #: chosen, not a fifth strategy of its own. `0` is the off state, so
    #: there is no clear flag: absent on `updateRace` leaves it alone, and an
    #: explicit `0` is exactly how an operator turns it back off. See
    #: `domain.scoring.score_heats` for the rule — the same number is dropped
    #: from everybody, and only when everybody has enough runs to drop it.
    drop_worst_runs: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=sa_text("0")
    )
    #: A decided championship round's winner(s) stop counting toward the
    #: standings of the round they qualified from (#548) — the Grand Finals
    #: pack champion no longer also holding their own den's trophy. Off by
    #: default, so an upgraded install reads exactly as it did before this
    #: column existed. Read only in `services/scoring.get_leaderboard`,
    #: which recomputes the exclusion on every call rather than storing who
    #: is affected — the same reasoning as everything else in that module
    #: (#17): a corrected final-round time has to move who is excluded, not
    #: leave a stale answer behind.
    exclude_round_winners_from_qualifying_standings: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    #: The near-universal pack rule: a racer who already holds a trophy is
    #: skipped when resolving a later one, so a den speed trophy "rolls
    #: down" to the next fastest car once its own winner has already taken
    #: the pack championship (#615). See `domain/roll_down.py` for the whole
    #: rule and why it is computed fresh on every read rather than stored —
    #: the same reasoning as every other award and standing in this file.
    #: Off by default, so an upgraded install keeps resolving every award in
    #: isolation exactly as it always has.
    one_trophy_per_racer: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    #: Custom call-to-action text for the full-screen `QRCODE` audience
    #: display view (#614), e.g. "Scan to Vote for Best in Show!". Null or
    #: empty means no override — the screen falls back to a default derived
    #: from what the code points at (`qrCode.ts`'s `resolveQrHeadline`).
    #: No server default: a race created before this column existed has
    #: nothing to fall back from but the derived default, which is exactly
    #: what it should show.
    qr_headline: Mapped[str | None] = mapped_column(String, nullable=True)
    #: Optional venue Wi-Fi guidance shown under the QR code (#614), e.g.
    #: "Connect to Pack 123 Guest Wi-Fi" — a plain free-text line, not a
    #: separate SSID/password pair, since the operator is typing a sentence
    #: for a phone screen to read, not configuring a router. Null shows
    #: nothing, which is most venues: open wifi, or none worth mentioning.
    qr_wifi_note: Mapped[str | None] = mapped_column(String, nullable=True)
    #: A race-scoped break, on the fly or from the round-summary modal's
    #: "Take a break" row (#592). Stored, not in-memory like a `Display`
    #: `Assignment` — an intermission describes the *race*, and every screen
    #: watching it (including the operator's own laptop) has to agree after a
    #: refresh. See `domain/intermission.py` for the whole rule; these three
    #: columns are exactly its `State`.
    #:
    #: `ends_at` is set while the countdown is running, ISO 8601 UTC like
    #: `Heat.recorded_at` — a plain string rather than a DateTime column, for
    #: the same reason: it matches every other timestamp already stored this
    #: way, and a client computes its own live countdown from it rather than
    #: polling. Null means either "no intermission" or "paused" — which one
    #: is `paused_remaining_seconds` below.
    intermission_ends_at: Mapped[str | None] = mapped_column(String, nullable=True)
    #: What the break is called ("Snack break", "Track maintenance"),
    #: optional either way. Cleared whenever the intermission ends, so a
    #: stale label cannot resurface on the next one.
    intermission_label: Mapped[str | None] = mapped_column(String, nullable=True)
    #: Set instead of `intermission_ends_at` while paused: there is nothing
    #: counting down for a client to compute against, so the remaining time
    #: is stored directly. Exactly one of the two is ever non-null while an
    #: intermission is in progress; both are null when there is none. See
    #: `domain.intermission` for why this is a second representation rather
    #: than a boolean flag beside `ends_at`.
    intermission_paused_remaining_seconds: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    #: Whether the current break is showing the current round's stored
    #: replay clips instead of the ordinary next-up preview (#177 stage 3).
    #: Cleared whenever the intermission ends, the same as `intermission_label`
    #: — a fresh `start` decides again rather than a stale "on" carrying into
    #: an unrelated later break. Written only by `startIntermission`, which
    #: refuses `True` unless `Organization.keep_replays` is on and the race
    #: already has at least one stored clip (`crud.start_intermission`) — see
    #: `.claude/rules/displays.md`'s "Intermission highlights".
    intermission_highlights: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    #: Once an event has concluded, the operator can lock its race to guard
    #: against an accidental edit — a stray tap on a shared tablet weeks
    #: later, not a person with something to hide (#585). Enforced by
    #: `api.race_lock.RaceLockExtension`, a third schema extension beside the
    #: role policy and the demo policy: reads and the handful of mutations
    #: that are about screens rather than the record (`castVote`, the display
    #: mutations) stay open, and `updateRace` itself is allowed only when the
    #: payload does nothing but flip this flag back off — see that module for
    #: the full allowed-while-locked list and why. Off by default, so every
    #: race that existed before this column did reads exactly as it did
    #: before.
    is_locked: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )

    organization: Mapped["Organization"] = relationship(
        "Organization", back_populates="races"
    )
    track: Mapped[Optional["Track"]] = relationship("Track", back_populates="races")
    racers: Mapped[list["Racer"]] = relationship("Racer", back_populates="race")
    racing_groups: Mapped[list["RacingGroup"]] = relationship(
        "RacingGroup", back_populates="race", cascade="all, delete-orphan"
    )
    rounds: Mapped[list["Round"]] = relationship(
        "Round", back_populates="race", cascade="all, delete-orphan"
    )
    # Both kinds; `Heat.kind` distinguishes them (#6).
    heats: Mapped[list["Heat"]] = relationship("Heat", back_populates="race")
    awards: Mapped[list["Award"]] = relationship(
        "Award", back_populates="race", cascade="all, delete-orphan"
    )
    #: Named display scenes (#613) — see `Scene` for why these are stored
    #: while a `Display`'s own live assignment is not.
    scenes: Mapped[list["Scene"]] = relationship(
        "Scene", back_populates="race", cascade="all, delete-orphan"
    )


class Racer(Base):
    __tablename__ = "racers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    race_id: Mapped[int] = mapped_column(Integer, ForeignKey("races.id"))
    first_name: Mapped[str] = mapped_column(String)
    last_name: Mapped[str] = mapped_column(String)
    car_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    car_name: Mapped[str | None] = mapped_column(String, nullable=True)
    car_passed_inspection: Mapped[bool] = mapped_column(Boolean, default=False)
    car_weight: Mapped[float | None] = mapped_column(Float, nullable=True)
    racer_image_url: Mapped[str | None] = mapped_column(String, nullable=True)
    car_image_url: Mapped[str | None] = mapped_column(String, nullable=True)
    #: The photo `racer_image_url` was cropped from, if any (#1241). Null
    #: for every racer until the first Rotate / Recrop, camera capture, or
    #: bulk photo assignment on that side — cropping used to be destructive,
    #: throwing away everything outside the crop box, so recrop could only
    #: ever tighten a crop and never recover from one that was too tight.
    #: A racer with no original behaves exactly as before: recrop opens on
    #: the current (only) image and starts from a fresh centred crop.
    racer_image_original_url: Mapped[str | None] = mapped_column(String, nullable=True)
    car_image_original_url: Mapped[str | None] = mapped_column(String, nullable=True)
    #: JSON the server never interprets — `{"rotation": 0|90|180|270,
    #: "crop": {"x", "y", "width", "height"}}`, the crop expressed in the
    #: *rotated* image's own pixel space, i.e. exactly the state
    #: `ImageCropModal` already holds (`frontend/src/components/ui/
    #: imageEdit.ts`'s `ImageEdit`) — so reseeding the modal from a stored
    #: edit is "set rotation, then set crop," with no coordinate conversion
    #: on either end. Null alongside a null `*_original_url` means no edit
    #: is on file; the two are always cleared together.
    racer_image_edit: Mapped[str | None] = mapped_column(Text, nullable=True)
    car_image_edit: Mapped[str | None] = mapped_column(Text, nullable=True)
    racing_group_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("racing_groups.id"), nullable=True
    )
    #: A car that races and is not ranked (#548) — a sibling or parent's car,
    #: a demonstration entry, an outlaw-class car sharing the track between
    #: dens. Check-in is unchanged and still decides who is *in* a heat;
    #: this is read in exactly one place, `services/scoring.get_leaderboard`,
    #: which drops a flagged racer before ranking so advancement, awards and
    #: the CSV/results-sheet exports all inherit the exclusion for free
    #: rather than growing their own copy of the rule (#48). Deliberately
    #: **not** read by `services/records.py` — the fastest car a track has
    #: ever seen is a fact about the track, not about who was eligible for a
    #: trophy, and an exhibition car's time still belongs on that board.
    excluded_from_standings: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    #: A racer's own unit — "Pack 12" — distinct from `racing_group_id` (the
    #: rank they race within, which at a district event is shared with
    #: racers from a dozen different units). Free text, nullable, so an
    #: ordinary single-pack race is untouched: no unit is ever assigned to
    #: any of its racers and every surface that renders one stays exactly as
    #: it read before (#1076, stage 1).
    home_unit: Mapped[str | None] = mapped_column(String, nullable=True)

    race: Mapped["Race"] = relationship("Race", back_populates="racers")
    racing_group: Mapped[Optional["RacingGroup"]] = relationship(
        "RacingGroup", back_populates="racers"
    )


class Round(Base):
    __tablename__ = "rounds"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    race_id: Mapped[int] = mapped_column(Integer, ForeignKey("races.id"))
    round_number: Mapped[int] = mapped_column(Integer)
    name: Mapped[str | None] = mapped_column(String, nullable=True)
    scheduling_strategy: Mapped[SchedulingStrategy] = mapped_column(
        SAEnum(SchedulingStrategy), default=SchedulingStrategy.GENERAL
    )
    advancement_source: Mapped[str | None] = mapped_column(String, nullable=True)
    advancement_num_racers: Mapped[int | None] = mapped_column(Integer, nullable=True)
    racing_group_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("racing_groups.id"), nullable=True
    )
    #: A lane went out of service part-way through this round (#171).
    #:
    #: Set when an outage vacates lanes in heats that had not been run, which
    #: only happens to a round already under way — one that has not started is
    #: rebuilt for the lanes that remain, and one that has finished is left
    #: alone. The racers in those vacated lanes end up having raced fewer times
    #: than everybody else.
    #:
    #: What that costs depends entirely on the scoring strategy, which is why
    #: this is a flag rather than a correction: `TIMED` averages heat times, so
    #: an unequal count changes nothing, while `POINTS` **sums** placements, so
    #: a racer with one heat fewer scores *better*. `services/scoring` drops
    #: disrupted rounds from `POINTS` standings and keeps them for `TIMED`.
    disrupted: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    #: The field is drawn from the *bottom* of the standings — a "Slowest
    #: Race" bracket, the just-for-fun mirror of a championship round. The
    #: source vocabulary is unchanged (`ALL`, `EACH_GROUP`, `ROUND:<id>`); this flag
    #: only flips which end of those standings the slots are filled from.
    #: Cars that have not recorded a result are never picked — a car that
    #: never ran is not the slowest car, it is an absent one.
    advancement_from_bottom: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    #: The field was chosen by hand, and the cascade must leave it alone
    #: (#711). Championship fields are otherwise recomputed on *every*
    #: recorded or cleared result — `invalidate_future_rounds` resets an
    #: unraced round to placeholders and `populate_round_if_decided` fills it
    #: from the standings again — so a hand-picked line-up written into the
    #: lanes alone would not survive the next preliminary heat. A pin rather
    #: than a fourth `advancement_source`: the source and count stay what they
    #: were, describing the *suggestion* the picker starts from, and clearing
    #: the pin is the way back to it. The lanes themselves are the record of
    #: who was picked; nothing is stored twice.
    field_pinned: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    #: Ladderless elimination only: how many heats a car may lose before it
    #: is out. Null for every other scheduling strategy — the column has no
    #: meaning without one, and a value nothing reads would be free to rot.
    elimination_losses: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: Balanced racing only: how many phases the round runs — everyone races
    #: once per phase. Null for every other strategy, same reasoning as
    #: `elimination_losses`. GPRM recommends at least one phase per lane.
    balanced_phases: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: How many heats a car races per lane, the round wizard's own
    #: "runs per lane" answer (#1088). Not derivable from the heat count
    #: after the fact without also knowing the field size, so it is stored
    #: rather than recomputed — the one column `domain.round_plan.
    #: plan_from_rounds` needed that the wizard's answer did not already
    #: leave somewhere on the row. Nullable: every round created before this
    #: column existed reads back `None`, and a copied plan treats that the
    #: same as `1` (the wizard's own default) rather than refusing to copy.
    runs_per_lane: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: How this round's `GENERAL`-format schedule is built (#1090). Null
    #: means `PPC` — every round created before this column existed, and
    #: the default for a new one that does not ask for anything else —
    #: rather than a server default, so the meaning lives in one place
    #: (`domain/schedulers`'s registry lookup) instead of being duplicated
    #: into the schema. Meaningless for `ELIMINATION`/`BALANCED` rounds,
    #: which have their own fixed algorithms and never read this column;
    #: left set (or null) rather than forced null for those, the same
    #: choice `elimination_losses`/`balanced_phases` make in reverse.
    algorithm: Mapped[SchedulingAlgorithm | None] = mapped_column(
        "scheduling_algorithm", SAEnum(SchedulingAlgorithm), nullable=True
    )

    race: Mapped["Race"] = relationship("Race", back_populates="rounds")
    heats: Mapped[list["Heat"]] = relationship(
        "Heat",
        back_populates="round",
        cascade="all, delete-orphan",
        # `Heat` now has two foreign keys into `rounds` (#550's
        # `settles_round_id`, alongside `round_id`), so SQLAlchemy can no
        # longer infer which one this relationship — a round's own
        # generated heats — is about.
        foreign_keys="Heat.round_id",
    )
    racing_group: Mapped[Optional["RacingGroup"]] = relationship("RacingGroup")

    @property
    def total_participants(self) -> int:
        """How many racers this round is sized for.

        For a championship round that is :func:`advancement.field_size`, not a
        sixth copy of it (#52). This property held the rule correctly while two
        of its four siblings had it wrong, which is exactly how that goes.
        """
        from backend.domain import advancement

        if not self.advancement_source:
            # A general round's field is whoever is actually in its heats.
            # Straight off `heat_lanes`, which is where a heat's racers live
            # (#72) — the relationship gives the rows without a query per heat.
            from sqlalchemy.orm import object_session

            session = object_session(self)
            if session is None or not self.heats:
                return 0
            # One query, not one per heat. Deliberately not an ORM
            # relationship on `Heat`: `lane_sync` writes these rows with core
            # inserts and deletes, and a collection SQLAlchemy thinks it owns
            # would be arguing with it.
            racer_ids = {
                racer_id
                for (racer_id,) in session.query(HeatLane.racer_id)
                .filter(
                    HeatLane.heat_id.in_([h.id for h in self.heats]),
                    HeatLane.racer_id.isnot(None),
                )
                .distinct()
            }
            return len(racer_ids)

        rule = advancement.AdvancementRule(
            source=self.advancement_source, num_racers=self.advancement_num_racers
        )
        racing_group_count = len(self.race.racing_groups) if self.race else 0
        return advancement.field_size(rule, racing_group_count)


class Heat(Base):
    """A heat, official, free, or a run-off (issues #6, #550).

    ``kind`` is the difference. A free race heat is a heat that does not count
    toward standings — a flag, not a second table. Anything that reads heats for
    scoring, scheduling, advancement or statistics must say so; see
    :func:`official_heats`, which exists so the filter is hard to forget.
    """

    __tablename__ = "heats"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    race_id: Mapped[int] = mapped_column(Integer, ForeignKey("races.id"))
    # Null for free race heats and run-off heats, neither of which belongs to
    # a generated round.
    round_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("rounds.id"), nullable=True
    )
    kind: Mapped[HeatKind] = mapped_column(
        SAEnum(HeatKind),
        default=HeatKind.OFFICIAL,
        server_default="OFFICIAL",
        index=True,
    )
    heat_number: Mapped[int] = mapped_column(Integer)
    # Free race heats are listed newest first; official heats order by round and
    # heat number and leave this null.
    created_at: Mapped[str | None] = mapped_column(String, nullable=True)
    # When a result was last recorded, ISO 8601 UTC. Null means no result — the
    # two are kept in step by `crud.stamp_recorded`.
    #
    # This is the only ordering that compares an official heat against a free
    # one. `created_at` cannot: for a free heat it is when the heat was made,
    # which is near enough when it ran, but for an official heat it is when the
    # round was generated, long before. Schedule order cannot either — it says
    # nothing about when a heat was re-recorded. See #59.
    #
    # A string rather than a DateTime to match `created_at` in the same table.
    # ISO 8601 UTC sorts lexicographically the same as chronologically.
    recorded_at: Mapped[str | None] = mapped_column(String, nullable=True)
    # `kind = RUN_OFF` only: which round's standings this heat settles a tie
    # for (#550). Null means the race's own overall (prelim-scoped) standings
    # rather than any one round — the same `round_id=None` meaning
    # `services.scoring.get_leaderboard`'s own `round_id` parameter already
    # carries. Deliberately not the same column as `round_id` above: a
    # run-off's racers are not a slot in that round's *schedule* — folding it
    # in would pull it into every piece of code that rebuilds, renumbers or
    # counts a round's heats (`_reset_heats_in_place`, `invalidate_future_
    # rounds`, `is_round_complete`, the runs-per-lane divisor in #230/#311),
    # all of which assume a round's heats are exactly the ones it generated.
    # `ON DELETE CASCADE`: a run-off with nothing left to settle is not worth
    # keeping, the same "deletion is the schema's job" rule `heat_lanes`
    # follows (#125) — and it is reachable only when the round it names has
    # no results (`delete_round` refuses otherwise), which a round a run-off
    # was created against always does.
    settles_round_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("rounds.id", ondelete="CASCADE"), nullable=True
    )

    race: Mapped["Race"] = relationship("Race", back_populates="heats")
    round: Mapped[Optional["Round"]] = relationship(
        "Round", back_populates="heats", foreign_keys=[round_id]
    )
    settles_round: Mapped[Optional["Round"]] = relationship(
        "Round", foreign_keys=[settles_round_id]
    )


def official_heats(query):
    """Restrict a ``Heat`` query to the heats that count.

    Free race heats and run-off heats live in the same table (#6, #550), so
    every query that feeds standings, scheduling, advancement or statistics
    has to exclude them. Naming the filter makes its absence visible at the
    call site, which a bare ``.filter(Heat.kind == ...)`` scattered 25 times
    does not.

    A run-off heat is not excluded for the same reason a free heat is,
    though: it is a real, decisive run, not an exhibition one. It is excluded
    because what it decides is scoped to one cut (#550's rule 2) — folding it
    into a schedule, a stats page, or a track record's population would let
    its result leak into places it was never asked to settle. The audience
    subscriptions (`crud.heats_in_running_order`) and `timingStats` are the
    two deliberate exceptions that include it anyway — see their own
    docstrings.
    """
    return query.filter(Heat.kind == HeatKind.OFFICIAL)


def scheduled_or_run_off_heats(query):
    """Restrict a ``Heat`` query to the heats that belong on an execution
    surface: generated heats, and run-off heats (#550) — everything but a
    free race's exhibition runs.

    The one deliberate exception to :func:`official_heats`, named for the
    same reason: ``crud.heats_in_running_order`` is what backs the
    `onDeck`/`currentlyRacing` subscriptions, and the audience is meant to
    see a run-off while it races, unlike a free heat. Spelled as "not
    `FREE`" rather than "`OFFICIAL` or `RUN_OFF`" so a fourth kind, should
    one ever exist, has to be placed deliberately rather than silently
    falling on whichever side this filter's own wording happened to omit.
    """
    return query.filter(Heat.kind != HeatKind.FREE)


class HeatReplay(Base):
    """One camera's clip for one heat, persisted (#177 stage 2 —
    Organization.keep_replays).

    Stage 1a's `ReplayStore` (`services/replays.py`) is an in-memory index
    only; this table is what lets a clip survive the delete-after-next-heat
    rule and a restart. A row exists **only when `keep_replays` was on at
    the moment the clip was uploaded** — the upload handler never writes one
    otherwise — so `Heat.replays` being empty and the setting being off are
    the same fact told two ways, and a Schedule-tab ▶ needs no extra check
    of the setting itself.

    ``heat_id`` cascades (`ON DELETE CASCADE`), the same "deletion is the
    schema's job" rule `heat_lanes` follows (#125): a heat gone from the
    schedule leaves no clip worth keeping. The **file** on disk is not
    cleaned up by the database constraint, since SQLite cannot touch the
    filesystem — every one of `crud.delete_heat`, `delete_round`,
    `delete_free_race_heat`, `delete_run_off_heat`,
    `generate_heats_for_round`'s `clear_existing` branch, and (indirectly,
    via `services.replays.discard_clips_for_race`) `delete_race` calls
    `services.replays.discard_rows_for_deleted_heats` with the heat id(s)
    about to be removed *before* the row itself goes, so the file and the
    live `ReplayStore` index are cleaned up too. Missing any one of those
    call sites is exactly how a clip becomes an orphan `GET /replay/<name>`
    would serve forever — see that function's own docstring for the reset
    case this also has to cover: a "Re-Run" clears `Heat.recorded_at` to
    `None` without touching this table, which makes the heat look never-run
    and so deletable, even though a clip still names it.

    ``recorded_at`` is the same `ReplayKey.recorded_at` string stage 1a
    already keys a clip by — kept here too (rather than only `heat_id`) so a
    heat re-run while the setting is on can be told apart from the run it
    replaced: both rows survive retention's own heat-level bound (see that
    module's docstring), because a corrected result's own clip is still
    worth keeping alongside the one it corrected, not in place of it. **A
    plain reset (`stamp_recorded` clearing `recorded_at` to `None` with no
    new result recorded) leaves an existing row alone too, for the same
    reason** — the clip is not re-keyed or purged at reset time, only ever
    at delete time, via the call sites above.

    ``size_bytes`` is the exact byte count read off the upload — needed
    because the MB retention bound sums real sizes, not an estimate, and
    because rebuilding `ReplayStore`'s own index from this table at startup
    (`ReplayStore.rebuild_from_db`) needs it to enforce that bound without
    re-`stat`-ing every file on disk before the app can start.
    """

    __tablename__ = "heat_replays"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    heat_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("heats.id", ondelete="CASCADE"), index=True
    )
    camera_id: Mapped[str] = mapped_column(String)
    # The exact string `Heat.recorded_at` held when the clip was captured —
    # see the class docstring. Indexed alongside `heat_id` since retention
    # and `Heat.replays` both filter/group by it.
    recorded_at: Mapped[str] = mapped_column(String, index=True)
    # Filename under `DATA_DIR/replays/` — a UUID, the same non-enumerable
    # shape `ReplayClip.path` already uses; the access control is the name
    # itself (`GET /replay/<name>`), not this row.
    path: Mapped[str] = mapped_column(String)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    t0_offset_ms: Mapped[int] = mapped_column(Integer, default=0)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    # ISO 8601 UTC, matching `Heat.recorded_at`'s own reasoning for being a
    # string rather than a `DateTime` — sorts lexicographically the same as
    # chronologically, with no timezone-aware/naive comparison trap.
    created_at: Mapped[str] = mapped_column(String)


class HeatLane(Base):
    """One lane of one heat: an assignment, and possibly a result.

    Replaces the ``lane_results`` JSON blob, which encoded the schedule, the
    results, the placeholders for unadvanced championship slots, and the heat's
    status all in one string with no foreign key to a racer (issue #5).

    Identity
    --------
    ``heat_id`` is a real foreign key. It could not be one until #6 folded
    ``free_race_heats`` into ``heats``, because it would have had to reference
    two tables with overlapping autoincrement sequences at once.

    Placeholders
    ------------
    An unadvanced championship slot has ``racer_id`` null and
    ``placeholder_slot`` set to 1, 2, 3… The blob encoded these as *negative*
    racer ids, which a real foreign key cannot express. The slot is scheduling
    data in its own right — PPC decides which slot races in which lane when the
    round is created, long before anyone has qualified — so it has to be
    stored, not derived.

    A row with neither is an empty lane in a short heat.

    Deletion
    --------
    Both foreign keys carry an ``ON DELETE`` action, which became load-bearing
    the moment enforcement was turned on (#125): four delete paths in
    ``crud.py`` remove a parent while lane rows still point at it, and each was
    relying on nothing checking.

    ``heat_id`` cascades — a lane has no meaning without its heat, and
    ``lane_sync`` was already doing this in Python from an ``after_flush``
    listener, which is *after* the ``DELETE FROM heats`` the database would now
    refuse.

    ``racer_id`` sets null, which is the clause #72 step 4 wants and the thing
    ``crud._remove_racer_from_regular_heats`` and ``_remove_racer_from_free_heats``
    hand-roll today. Those two still run, because they also rewrite the
    ``lane_results`` blob that the table is projected alongside; what they no
    longer have to be is *first*.
    """

    __tablename__ = "heat_lanes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    heat_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("heats.id", ondelete="CASCADE"), index=True
    )
    lane: Mapped[int] = mapped_column(Integer)

    racer_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("racers.id", ondelete="SET NULL"), nullable=True
    )
    placeholder_slot: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Kept as a float rather than the blob's mixed float/string. A recorded 0.0
    # means the timer saw a start but never a finish; scoring turns that into a
    # DNF penalty.
    time_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    place: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Set by the operator UI when a heat is passed over rather than run.
    skipped: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )


class Award(Base):
    """One trophy, and where its recipient comes from (#170).

    Two kinds, and the difference is only that:

    ``SPEED``
        Names a **source** rather than a winner — ``source`` plus ``place``,
        optionally narrowed to one racing group. The recipient is computed from the
        standings every time it is asked for, so it stays correct when a time
        is corrected after the award was defined. Storing the racer id here
        would make this the first thing in the app able to disagree with the
        leaderboard, which is the loop #17 closed.

    ``SPECIAL``
        Carries ``racer_id``, chosen by a person, and no source. Best Paint,
        Most Original, Judges' Choice — the awards every pack actually gives
        and the app had nowhere to record.

    ``racer_id`` sets null rather than cascading: deleting a racer should
    un-assign the award, not delete the trophy. An award with no recipient is
    an ordinary state — most of them have none until the end of the event.

    The rules are in :mod:`backend.domain.awards`; this is where they are
    stored, and ``services/awards.py`` is what loads standings for them.

    ``championship_trophies`` on `Race` seeds a set of these (#1082):
    `crud.seed_championship_awards` writes one `SPEED` award per place
    ``1..championship_trophies`` the moment a final round exists, sourced
    from it. It is also that seeding's floor — a final with fewer seats than
    `championship_trophies` cannot fill every place — which is the sense it
    always carried as the wizard's minimum pick count for the final's own
    field; it now means both at once rather than only the scheduling half.
    """

    __tablename__ = "awards"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    race_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("races.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String, nullable=False)
    kind: Mapped[AwardKind] = mapped_column(
        SAEnum(AwardKind), nullable=False, default=AwardKind.SPECIAL
    )
    #: Presentation order. Awards are announced in sequence at the end of an
    #: event, and the order is the operator's choice — usually the speed awards
    #: last, because that is the one everybody is waiting for.
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )

    #: SPEED only. ``"ALL"`` or ``"ROUND:<id>"``, the same vocabulary
    #: `Round.advancement_source` uses — but never ``"EACH_GROUP"``; see
    #: `domain/awards.py` for why a racing-group-scoped award sets
    #: `racing_group_id` instead.
    source: Mapped[str | None] = mapped_column(String, nullable=True)
    #: SPEED only, 1-based: 1 is the winner.
    place: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: SPEED only. Which end of the standings ``place`` counts from — false is
    #: the fastest car, true the slowest. The same flip
    #: `Round.advancement_from_bottom` makes for a Slowest Race bracket, and
    #: for the same reason: a pack that gives a trophy to the slowest car is
    #: reading the standings it already has from the other end.
    from_bottom: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    #: SPEED only. Narrows the standings to one racing group, so "fastest Wolf" is the
    #: ordinary standings filtered rather than a third kind of source.
    #:
    #: No `ondelete` action, deliberately (#755) — same as `Round.racing_group_id`,
    #: and for the same reason. This used to cascade, so deleting a den silently
    #: destroyed every award scoped to it (and any `AwardVote` rows under it via
    #: their own cascade off `Award`). Nulling it would be just as wrong as
    #: nulling a round's: "Fastest Wolf" would silently become "Fastest overall",
    #: a different trophy that may go to a different child. `crud.delete_racing_group`
    #: refuses instead, naming the awards, mirroring the round-scoped check
    #: immediately above it — the schema now backs that refusal rather than
    #: contradicting it, per #125 ("deletion is the schema's job, not Python's").
    racing_group_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("racing_groups.id"), nullable=True
    )

    #: SPECIAL only. Null until somebody decides.
    racer_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("racers.id", ondelete="SET NULL"), nullable=True
    )

    #: Which clipart to draw on the ceremony slide and the certificate (#306).
    #: Null means a plain certificate — the ordinary state for an award nobody
    #: has picked artwork for. `SPEED` awards get this defaulted from their
    #: rule (`crud._set_speed_artwork_key`) rather than offered as a picker;
    #: `SPECIAL` awards get it from the ready-made superlative picker, or
    #: whatever the operator typed over it, and nothing here validates the
    #: value against a known set — an artwork key an old frontend build does
    #: not recognise should print blank, not fail to save.
    artwork_key: Mapped[str | None] = mapped_column(String, nullable=True)

    #: SPECIAL only. Whether this award takes ballots while `Race.voting_open`
    #: is true (#305) — a pack deciding an award privately switches it off.
    #: Always false for `SPEED`; `crud._clear_fields_of_other_kind` forces it,
    #: the same way it forces `racer_id` null for the other kind. Off by
    #: default at the database, so an award that existed before this shipped
    #: does not suddenly start collecting ballots; `AwardInput` defaults new
    #: judged awards to on, the same "form offers a sensible default, the
    #: column stays conservative" shape as the weight limit (#205).
    votable: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )

    race: Mapped["Race"] = relationship("Race", back_populates="awards")
    votes: Mapped[list["AwardVote"]] = relationship(
        "AwardVote", back_populates="award", cascade="all, delete-orphan"
    )


class AwardVote(Base):
    """One ballot for a `SPECIAL` award (#305).

    A vote has nothing to recompute it from — unlike a recipient, which
    `services/awards.py` works out fresh from the standings on every read
    (#170), a ballot *is* the record, so it is a row rather than a computed
    answer. See `services/awards.vote_tallies_for` for the count and
    `crud.cast_vote` for the write, which is the only place one of these is
    created.

    ``ballot_key`` is a client-generated token, unique per award
    (``uq_award_ballot``). It exists only to make one *submission* idempotent
    against a doubled click or a retried request — never to limit how many
    times a device may vote. A shared iPad at the event casts many ballots on
    purpose, and stuffing that box is accepted as a possibility rather than
    guarded against: whether it is a problem is a decision about what the
    trophy is worth, and it is the pack's to make, not the app's to enforce.

    Both foreign keys cascade. Deleting the award deletes its ballots — a vote
    for a trophy that no longer exists names nothing worth keeping; deleting
    the racer does the same, because an anonymous vote for a car that is gone
    from the roster has nothing left for the tally to attribute it to.
    """

    __tablename__ = "award_votes"
    __table_args__ = (
        UniqueConstraint("award_id", "ballot_key", name="uq_award_ballot"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    award_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("awards.id", ondelete="CASCADE"), index=True
    )
    racer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("racers.id", ondelete="CASCADE"), index=True
    )
    ballot_key: Mapped[str] = mapped_column(String, nullable=False)
    # ISO 8601 UTC, the same shape and reason as `Heat.recorded_at`: a string
    # sorts lexicographically the same as chronologically, so there is no
    # SQLite-specific datetime type to round-trip.
    cast_at: Mapped[str] = mapped_column(String, nullable=False)

    award: Mapped["Award"] = relationship("Award", back_populates="votes")


class Scene(Base):
    """A named recipe for what every audience display should show at once
    (#613) — "Check-In", "Racing", "Awards" and whatever custom layouts an
    operator composes for their own venue.

    Deliberately **stored**, unlike a `Display`'s own live `Assignment`
    (`services/displays.py`), which is presence-shaped and lives only in
    memory. A scene is not presence: it is something the operator spent real
    time composing — which screen shows what, down to the QR target or the
    scroll behaviour — and losing it to a server restart mid-event would
    undo that work at exactly the moment it is most wanted back. See
    `backend/domain/scenes.py` for the full reasoning, including why the
    four *built-in* presets need no table at all: they are code, applied
    live against whichever displays happen to be connected, not something an
    operator created.

    Race-scoped and cascade-deleted with the race, the same shape as
    `RacingGroup` and `Award` — a scene naming displays for a race that no
    longer exists names nothing.
    """

    __tablename__ = "scenes"
    __table_args__ = (UniqueConstraint("race_id", "name", name="uq_scene_race_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    race_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("races.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String, nullable=False)

    race: Mapped["Race"] = relationship("Race", back_populates="scenes")
    assignments: Mapped[list["SceneAssignment"]] = relationship(
        "SceneAssignment",
        back_populates="scene",
        cascade="all, delete-orphan",
        order_by="SceneAssignment.id",
    )


class SceneAssignment(Base):
    """One display's entry within a `Scene` — a whole `Assignment` (#613),
    not just a view. See `backend/domain/scenes.py` for why a scene has to
    carry the riders too, not only which view a screen switches to.

    ``display_id`` is not a foreign key: a `Display` is presence, held only
    in `services/displays.py`'s in-memory registry, and there is no row in
    this database it could reference. It is the same opaque, browser-chosen
    identity `identifyDisplay`/`renameDisplay` already key on, and it is
    intentionally allowed to name a display that is not currently connected
    — applying the scene simply skips it (`crud.apply_scene`), the same
    "degrade rather than fail" shape a lane outage or a withdrawn racer
    already follow elsewhere in this app.

    ``display_name`` is a snapshot of what the display was called when this
    row was written, kept so the scene editor and the "N of M applied"
    report can still say something meaningful about a display the in-memory
    registry has since forgotten (a restart, or a screen that has simply
    never reconnected since) rather than showing a bare id.
    """

    __tablename__ = "scene_assignments"
    __table_args__ = (
        UniqueConstraint("scene_id", "display_id", name="uq_scene_assignment_display"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    scene_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("scenes.id", ondelete="CASCADE"), index=True
    )
    display_id: Mapped[str] = mapped_column(String, nullable=False)
    display_name: Mapped[str] = mapped_column(String, nullable=False)
    view: Mapped[DisplayView] = mapped_column(SAEnum(DisplayView), nullable=False)
    cycle_seconds: Mapped[int] = mapped_column(
        Integer, nullable=False, default=10, server_default=sa_text("10")
    )
    scroll_behavior: Mapped[ScrollBehavior] = mapped_column(
        SAEnum(ScrollBehavior),
        nullable=False,
        default=ScrollBehavior.PAGING,
        server_default=sa_text("'PAGING'"),
    )
    show_checked_in: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    qr_target: Mapped[QRTarget] = mapped_column(
        SAEnum(QRTarget),
        nullable=False,
        default=QRTarget.STANDINGS,
        server_default=sa_text("'STANDINGS'"),
    )
    show_standings_ticker: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )

    scene: Mapped["Scene"] = relationship("Scene", back_populates="assignments")


class HeatLaneBlobArchive(Base):
    """Blobs that could not be rebuilt from ``heat_lanes`` (#72, migration 0013).

    Expected to be empty, on every install. ``lane_results`` was the only copy
    of anything the table does not model — a time that was not a number, or a
    key no version ever wrote — so the migration that dropped the column
    verified each blob against a rebuild first and parked the ones that did not
    match rather than losing them.

    An empty table is the evidence that this install's drop was clean. Nothing
    reads it; it is a record, and `0013`'s downgrade restores from it.
    """

    __tablename__ = "heat_lane_blob_archive"

    heat_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lane_results: Mapped[str | None] = mapped_column(String, nullable=True)


class AuditEntry(Base):
    """One thing somebody did, and when (#219).

    The database holds the current state of a race and no record of how it got
    there, so "who deleted that round" had no answer but whoever happened to be
    watching. This is that record.

    **`race_id` is a plain integer, not a foreign key**, and that is the one
    place this table departs from the rule that deletion is the schema's job
    (#125). Every other child of a race cascades away with it; these must not.
    Deleting a race is itself the most consequential line the log can hold, and
    a cascade would erase the context of the deletion at the moment it happened
    — the log would be able to say a race was deleted and nothing about what
    was done to it beforehand. An entry outlives what it describes on purpose.

    Nothing here is ever updated. Rows are appended and, once the table reaches
    its cap, the oldest are dropped; see `crud.prune_audit_log`.
    """

    __tablename__ = "audit_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    #: ISO 8601 UTC, stored as text like every other timestamp in this schema.
    at: Mapped[str] = mapped_column(String, nullable=False, index=True)
    #: The mutation's field name, or one of the names in `domain.audit` for the
    #: seams that are not mutations.
    action: Mapped[str] = mapped_column(String, nullable=False, index=True)
    #: `domain.audit.ActorRole`. A role rather than a person: this app has no
    #: user accounts, and a log that implied otherwise would be lying.
    role: Mapped[str] = mapped_column(String, nullable=False)
    #: `domain.audit.Outcome` — whether it happened, was refused, or raised.
    outcome: Mapped[str] = mapped_column(String, nullable=False)
    #: Where the request came from. Null for the timer and for anything else
    #: the app does without a request behind it.
    source_ip: Mapped[str | None] = mapped_column(String, nullable=True)
    #: Which race it concerned, when that is knowable. See the class note.
    race_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    #: A small JSON object of scalars, already filtered by `domain.audit.redact`.
    details: Mapped[str | None] = mapped_column(String, nullable=True)
