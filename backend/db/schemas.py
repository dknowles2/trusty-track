"""Validated inputs for `crud`.

**Inputs only.** These were once both halves of a REST API — request bodies and
response bodies — and the response half outlived it: Strawberry types describe
what goes out, so `schemas.Race`, `schemas.Heat` and the rest were built by
nothing and read by nobody for as long as the GraphQL migration has been done.
Twenty-one such classes were deleted, along with the `HeatReorder*`, `Wizard*`
and `BulkRacer*` request models whose endpoints became mutations.

What is left is what `crud` takes: a `*Create` or `*Update` per entity, and the
`*Base` classes they share. If a new class here is not named for an input,
check that something actually constructs it.
"""

from pydantic import BaseModel, Field, ValidationInfo, field_validator

from backend.domain.lane_colors import is_valid_lane_color
from backend.domain.photos import is_valid_photo_url
from backend.domain.scale_speed import DEFAULT_SCALE
from backend.domain.terminology import TERMINOLOGY_WORD_FIELDS, reject_blank_word

from .models import (
    AwardKind,
    CarNumberingStrategy,
    ScoringStrategy,
    TiebreakMethod,
    TimerType,
)


class TrackBase(BaseModel):
    name: str = "Main Track"
    lane_count: int = 4
    length_feet: int | None = None
    timer_type: TimerType = TimerType.FAKE
    serial_port: str | None = None
    #: `TimerProfile.key`, or None to detect the model. See `models.Track`.
    timer_profile: str | None = None
    remote_start_installed: bool = False
    #: The timer's own lane 1 is wired to this track's highest lane. See
    #: `models.Track.reverse_lanes`.
    reverse_lanes: bool = False
    #: The vehicle-to-real-life ratio scale speed is computed against
    #: (#610). See `models.Track.scale_ratio`.
    scale_ratio: float = DEFAULT_SCALE
    #: Whether scale speed is offered on this track's surfaces at all. See
    #: `models.Track.show_scale_speed`.
    show_scale_speed: bool = True
    #: The colour painted on each physical lane, if any (#611). See
    #: `models.Track.lane_colors` and `domain.lane_colors`.
    lane_colors: list[str] = []

    @field_validator("serial_port", "timer_profile", mode="before")
    @classmethod
    def normalize_blank_optional_strings(cls, value: object) -> object:
        """Treat empty/whitespace optional string settings as unset (`None`)."""
        if isinstance(value, str):
            stripped = value.strip()
            return stripped or None
        return value

    @field_validator("lane_count")
    @classmethod
    def lane_count_is_plausible(cls, value: int) -> int:
        """Refuse a lane count nothing downstream can act on.

        Zero silently schedules nothing (`generate_ppc` refuses an empty
        lane set). Negative is worse: `prepare_heat` and `startTimerTest`
        both compute `(1 << lane_count) - 1` as a lane mask, and a negative
        shift count raises rather than returning a heat sheet — an
        unhandled 500 far from the mistake that caused it. The upper bound
        matches the settings form's own `max="8"`.

        Worded "lane count" rather than "lane_count" ([#1023](https://github.com/dknowles2/trusty-track/issues/1023))
        — `api.schema._validation_sentence` capitalises this message for the
        operator, and a leading underscore survives that unchanged
        ("Lane_count…"), where a snake_case identifier is API vocabulary,
        not a sentence a volunteer should ever read.
        """
        if not 1 <= value <= 8:
            raise ValueError("lane count must be between 1 and 8")
        return value

    @field_validator("scale_ratio")
    @classmethod
    def scale_ratio_is_positive(cls, value: float) -> float:
        """Refuse a ratio `scale_mph` could never use.

        A zero or negative ratio is not a smaller scale, it is nonsense —
        `domain.scale_speed.scale_mph` already treats a non-positive scale
        as "cannot compute" and returns `None`, so a track saved with one
        would silently never show a speed. Catching it here gives the
        operator a sentence instead of a quiet no-op.
        """
        if value <= 0:
            raise ValueError("the scale ratio must be greater than zero")
        return value

    @field_validator("lane_colors")
    @classmethod
    def lane_colors_are_valid_or_blank(cls, value: list[str]) -> list[str]:
        """Refuse anything `color_for_lane` could not read back sensibly.

        A blank entry is not validated here — it already means "no colour
        configured for this lane" to `domain.lane_colors.color_for_lane`,
        the same "blank means not configured" rule `is_valid_lane_color`
        itself declines to call valid. Everything else has to be a hex
        token the same shape the presets themselves store, or a client
        that sent something a colour-badge renderer cannot use would only
        find out on the display it broke.
        """
        for index, entry in enumerate(value):
            if entry and not is_valid_lane_color(entry):
                raise ValueError(
                    f"lane {index + 1}'s color must be a hex value like #E53935, "
                    f"got {entry!r}"
                )
        return value


class HistoricalTrackRecordBase(BaseModel):
    """A record from before Trusty Track was keeping them, as typed in."""

    time_seconds: float
    racer_name: str
    car_number: int | None = None
    race_name: str | None = None
    race_date: str | None = None

    @field_validator("time_seconds")
    @classmethod
    def time_is_a_result(cls, value: float) -> float:
        """Refuse a time of zero or less where the number arrives.

        The computed records treat a stored 0.0 as a DNF marker, and a
        hand-entered zero would be the fastest time the track has ever
        seen.
        """
        if value <= 0:
            raise ValueError("a record time must be more than zero seconds")
        return value

    @field_validator("racer_name")
    @classmethod
    def racer_has_a_name(cls, value: str) -> str:
        """A record with no holder is not a record; refuse the blank."""
        if not value.strip():
            raise ValueError("a record names the racer who set it")
        return value.strip()


class HistoricalTrackRecordCreate(HistoricalTrackRecordBase):
    pass


class RacingGroupBase(BaseModel):
    name: str
    color: str = "#000000"
    division: str | None = None
    car_number_range_start: int | None = None
    car_number_range_end: int | None = None


class RacingGroupCreate(RacingGroupBase):
    #: Set only by the race setup wizard's copy step (#722) — the id of the
    #: *previous* race's racing group this one was copied from. Not a column;
    #: `crud.create_race` pops it before building the row and uses it to build
    #: an old-id-to-new-id map, which is how a copied `SPEED` award's
    #: `racing_group_id` (also naming the old race's group) follows to the
    #: right group here rather than a stale cross-race reference.
    copied_from_id: int | None = None


class RacingGroupUpdate(BaseModel):
    name: str | None = None
    color: str | None = None
    division: str | None = None
    car_number_range_start: int | None = None
    car_number_range_end: int | None = None


class TrackCreate(TrackBase):
    pass


class InitialConfigCreate(BaseModel):
    organization_name: str
    debug_mode: bool = False
    tracks: list[TrackCreate]
    # Accepted and ignored here: the PINs are hashed in `schema._apply_pins`
    # rather than carried through `crud`, so a plaintext PIN never reaches a
    # persistence helper. Declared so `strawberry.asdict(config)` can be handed
    # over whole without the extra keys raising.
    operator_pin: str | None = None
    checkin_pin: str | None = None
    # Display/Printables theme, or None to take the column's own default
    # (`"MATCH_APP"`) — see `models.Organization.display_theme`. Unlike the PINs,
    # these are ordinary column values `crud.create_initial_config` sets
    # directly; there is nothing to hash.
    display_theme: str | None = None
    printables_theme: str | None = None
    # Accepted and ignored here, like the PINs above: the install-wide
    # terminology default is applied in `schema._apply_terminology` straight
    # onto the ORM row, not through this pydantic schema. Declared so
    # `strawberry.asdict(config)` can be handed over whole without the extra
    # keys raising.
    racing_group_singular: str | None = None
    racing_group_plural: str | None = None
    organization_singular: str | None = None
    organization_plural: str | None = None
    vehicle_singular: str | None = None
    vehicle_plural: str | None = None
    vehicle_artwork_key: str | None = None
    clear_terminology: bool = False
    # The install-wide default for how much of a racer's name a public
    # screen may show (#552) — one of `domain.name_display.NAME_DISPLAY_VALUES`,
    # or None to take the column's own default (`"FULL"`). Like
    # `display_theme` above, an ordinary column value `crud.create_initial_config`
    # sets directly, and `"FULL"` is itself the reachable "off" state, so
    # there is no clear flag to carry.
    name_display: str | None = None
    # Accepted and ignored here, like the PINs above: the stored-replay
    # setting (#177 stage 2) is applied in `schema._apply_replay_retention`
    # straight onto the ORM row — only from `updateInitialConfig`, never
    # from this create-time path — not through this pydantic schema.
    # Declared so `strawberry.asdict(config)` can be handed over whole
    # without the extra keys raising.
    keep_replays: bool | None = None
    replay_retention_heats: int | None = None
    replay_retention_mb: int | None = None
    clear_replay_retention_heats: bool = False
    clear_replay_retention_mb: bool = False
    # Opt-out toggle for anonymous usage statistics (#1540), persisted
    # atomically in `crud.create_initial_config` before the first commit so a
    # partial failure can never leave an opted-out install enabled.
    telemetry_enabled: bool | None = None

    @field_validator(*TERMINOLOGY_WORD_FIELDS)
    @classmethod
    def terminology_word_is_not_blank(
        cls, value: str | None, info: ValidationInfo
    ) -> str | None:
        """Refuse `""` while leaving `None` (inherit) untouched (#704).

        These six fields are otherwise unused here — `crud.create_initial_config`
        never reads them; the organization-wide default is applied straight
        onto the ORM row by `api.schema._apply_terminology`, which shares
        this same check. Validating them here too is defense in depth for
        the one caller that *does* construct this model,
        `create_initial_config`, so a blank word is refused at the earliest
        possible point rather than only downstream.
        """
        if value is not None:
            assert info.field_name is not None
            reject_blank_word(info.field_name, value)
        return value


def _reject_url_uploadimage_did_not_produce(
    value: str | None, info: ValidationInfo
) -> str | None:
    """Validator body for `RacerBase.racer_image_url`/`car_image_url` (#746).

    `RacerCreate` (which extends `RacerBase`) has no "current" row to compare
    a new value against — every value it carries is being written for the
    first time — so it is safe to refuse anything that is not `uploadImage`'s
    own `/static/<name>.<ext>` shape unconditionally, right here.

    `RacerUpdate` deliberately does **not** use this validator (#879). A
    Pydantic `field_validator` only ever sees the value a caller just sent,
    with no way to ask what the racer's own row already holds — and
    `RaceDetails.tsx`'s edit form seeds itself from the stored URL and
    resends it on every save. Attaching this same check to `RacerUpdate`
    therefore refused *any* edit to a racer whose stored URL predates this
    validator — the very rows `bulkAssignPhotos` accepted before #746 shipped,
    or a legacy value from an install once reached by a LAN IP rather than
    `localhost` — blocking a rename, a car number, or a check-in for a reason
    that has nothing to do with the field being changed.

    `crud.update_racer` carries the equivalent check instead, where the
    racer's current stored value is available to exempt: a value that is not
    changing is not a new value to validate. Only a value that is both new
    *and* not `uploadImage`'s own shape is refused there — which still closes
    #746's hole (a client cannot introduce a URL this app did not produce),
    it just no longer punishes an old row for existing.

    Worded as "the racer's photo"/"the car's photo" rather than the raw
    `racer_image_url`/`car_image_url` field name ([#1023](https://github.com/dknowles2/trusty-track/issues/1023))
    — `api.schema._validation_sentence` capitalises only the first character
    of this message now, so `uploadImage`/`URL` survive, but a snake_case
    field name leading the sentence ("Racer_image_url must be…") would still
    read as API vocabulary rather than a sentence a volunteer should see,
    the same reasoning `lane_count` and `reject_blank_word` were rewritten
    for.
    """
    if value is not None and not is_valid_photo_url(value):
        assert info.field_name is not None
        if info.field_name == "racer_image_url":
            subject = "the racer's photo"
        else:
            subject = "the car's photo"
        raise ValueError(
            f"{subject} must be uploaded through Trusty Track, not linked from "
            "an external website."
        )
    return value


class RacerBase(BaseModel):
    first_name: str
    last_name: str
    car_number: int | None = None
    racing_group_id: int | None = None
    car_name: str | None = None
    car_passed_inspection: bool = False
    car_weight: float | None = None
    racer_image_url: str | None = None
    car_image_url: str | None = None
    #: The photo `racer_image_url`/`car_image_url` was cropped from, if any
    #: (#1241) — same shape and same validator as the derived pair above,
    #: since this is also a path `uploadImage` produced. Null for a racer
    #: created with no crop history — the ordinary case, since a first
    #: upload has nothing to be an "original" of yet.
    racer_image_original_url: str | None = None
    car_image_original_url: str | None = None
    #: JSON the server never interprets (#1241) — see
    #: `models.Racer.racer_image_edit`'s own docstring for the shape.
    racer_image_edit: str | None = None
    car_image_edit: str | None = None
    #: Races, but is not ranked (#548). Off by default, same as
    #: `car_passed_inspection` above.
    excluded_from_standings: bool = False
    #: A racer's own unit — "Pack 12" (#1076, stage 1). Free text, distinct
    #: from `racing_group_id` (the rank).
    home_unit: str | None = None

    @field_validator(
        "racer_image_url",
        "car_image_url",
        "racer_image_original_url",
        "car_image_original_url",
    )
    @classmethod
    def photo_url_is_one_uploadimage_produced(
        cls, value: str | None, info: ValidationInfo
    ) -> str | None:
        return _reject_url_uploadimage_did_not_produce(value, info)


class RacerCreate(RacerBase):
    race_id: int | None = None


class RacerUpdate(BaseModel):
    first_name: str | None = None
    last_name: str | None = None
    car_number: int | None = None
    racing_group_id: int | None = None
    car_name: str | None = None
    car_passed_inspection: bool | None = None
    car_weight: float | None = None
    #: No field-level validator here, unlike `RacerBase` above — see
    #: `_reject_url_uploadimage_did_not_produce`'s docstring (#879).
    #: `crud.update_racer` validates these against the racer's *current*
    #: stored value instead, which this model has no way to see.
    racer_image_url: str | None = None
    car_image_url: str | None = None
    #: Same shape and same reason as the derived pair above (#1241) —
    #: validated against the racer's current stored value in
    #: `crud.update_racer`, not here.
    racer_image_original_url: str | None = None
    car_image_original_url: str | None = None
    #: JSON the server never interprets (#1241); see
    #: `models.Racer.racer_image_edit`.
    racer_image_edit: str | None = None
    car_image_edit: str | None = None
    excluded_from_standings: bool | None = None
    #: A racer's own unit — "Pack 12" (#1076, stage 1). Absent leaves it
    #: alone; `api.schema`'s `RacerInput.clear_home_unit` is the explicit
    #: way back to null, same shape as `car_name`'s own `clear_car_name`.
    home_unit: str | None = None


class AwardCopyCreate(BaseModel):
    """One award definition carried along by the race setup wizard's copy
    step (#722) — deliberately **not** `AwardCreate`: that class carries
    `racer_id`, and this one has no field for it at all, so a `SPECIAL`
    award's chosen recipient cannot be smuggled through this path even by
    mistake. #170's rule is that a `SPEED` award's recipient is computed, so
    it is never stored here either; what is copied is the definition only.

    `source` and `racing_group_id` still name the *previous* race's round and
    group. `crud.create_race` remaps `racing_group_id` from the old race's
    group id to the new one using the `copied_from_id` on the racing groups
    created alongside it, dropping the award if that group was not carried
    over either.

    A `source` naming a specific round is handled the same way, one field
    over (#1088): `copied_from_round_id` names the *previous* race's round
    (not the resolved `source` string, which already reads `ROUND:<old
    id>` and is useless once that round no longer exists) and `create_race`
    remaps it through the `round_map` a copied `round_plan` produces — see
    `WizardConfigurationCreate`. An award naming a round the plan does not
    reproduce (a general round, a run-off, one dropped along with a group
    that was not carried over, or simply no `round_plan` at all) is
    dropped, the same way an award naming a group not carried over already
    is — there is no round for it to survive the trip pointing at.

    The frontend performs the identical filtering before submitting
    (`raceSetup.copyableAwards`), so what the operator is shown in the
    wizard's preview is exactly what survives; this is a second,
    independent gate against a stale or hand-built request.
    """

    name: str
    kind: AwardKind = AwardKind.SPECIAL
    source: str | None = None
    place: int | None = None
    from_bottom: bool = False
    racing_group_id: int | None = None
    artwork_key: str | None = None
    sort_order: int | None = None
    votable: bool = False
    #: The previous race's round id this award's `source` named, before it
    #: was excluded from the plain `source` string above (#1088). Null for
    #: an award that never named a round (`SPECIAL`, `BEST_IN_SHOW`, an
    #: award naming `"ALL"`/`"EACH_GROUP"`) — see the class docstring.
    copied_from_round_id: int | None = None

    @field_validator("place")
    @classmethod
    def place_is_one_based(cls, value: int | None) -> int | None:
        if value is not None and value < 1:
            raise ValueError("Place must be 1 or higher (1 is first place).")
        return value


class WizardGeneralRoundCreate(BaseModel):
    """Mirrors `api.schema.WizardGeneralRoundInput` — see
    `crud.create_rounds_from_plan`, which both `createRoundWizard` and
    `createRace`'s copy step (#1088) build rounds through."""

    type: str = "ALL"
    runs_per_lane: int = 1
    scheduling_strategy: str | None = None
    elimination_losses: int | None = None
    balanced_phases: int | None = None
    #: How the round's schedule is built (#1090). `None` means `PPC`,
    #: resolved by `crud.round_algorithm` rather than here — see
    #: `models.Round.algorithm`. Meaningless once `scheduling_strategy`
    #: names `ELIMINATION`/`BALANCED`, which build their own schedules.
    algorithm: str | None = None


class WizardChampionshipRoundCreate(BaseModel):
    """Mirrors `api.schema.WizardChampionshipRoundInput`, plus
    `source_round_id` — see `domain.round_plan.ChampionshipRoundPlan` for
    what that field is for and who reads it."""

    name: str = "Championship Round"
    source: str = "ALL"
    num_top_racers: int = 3
    runs_per_lane: int = 1
    advancement_from_bottom: bool = False
    source_round_id: int | None = None
    #: "Also give one overall trophy" (#1076 stage 3) — see
    #: `api.schema.WizardChampionshipRoundInput`'s own field.
    also_seed_overall_award: bool = False


class WizardConfigurationCreate(BaseModel):
    """Mirrors `api.schema.WizardConfigurationInput` — the round wizard's
    full answer, and what `RaceCreate.round_plan` carries (#1088)."""

    general_round: WizardGeneralRoundCreate
    championship_rounds: list[WizardChampionshipRoundCreate] = Field(
        default_factory=list
    )


class RaceBase(BaseModel):
    name: str
    date_time: str | None = None
    location: str | None = None
    car_numbering_strategy: CarNumberingStrategy = CarNumberingStrategy.MANUAL
    global_start_number: int = 1
    championship_trophies: int = 3
    scoring_strategy: ScoringStrategy = ScoringStrategy.TIMED
    #: How a shared score is broken at a cut (#540). `SHARED` — not resolved —
    #: is the default; see `domain.tiebreak` for what each value does.
    tiebreaker: TiebreakMethod = TiebreakMethod.SHARED
    rules_configuration: str | None = None
    weight_limit_oz: float | None = None
    #: How many of each racer's worst counted results to drop before scoring
    #: (#547 stage 2) — a modifier over `scoring_strategy`, not a strategy of
    #: its own. `0` is the off state, matching the column's own default, so
    #: a race created with no opinion behaves exactly as one created before
    #: this field existed.
    drop_worst_runs: int = 0
    #: Custom call-to-action text for the `QRCODE` display view (#614). Null
    #: or empty means no override.
    qr_headline: str | None = None
    #: Optional venue Wi-Fi guidance for the `QRCODE` view (#614).
    qr_wifi_note: str | None = None

    @field_validator("name")
    @classmethod
    def name_must_not_be_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Race name cannot be empty or only whitespace")
        return v.strip()

    @field_validator("drop_worst_runs")
    @classmethod
    def drop_worst_runs_is_not_negative(cls, value: int) -> int:
        if value < 0:
            raise ValueError("the number of runs to drop cannot be negative")
        return value


class RaceCreate(RaceBase):
    organization_id: int
    track_id: int
    name: str
    date_time: str | None = None
    location: str | None = None
    #: Racing groups created in the same transaction as the race (#662) —
    #: `crud.create_race` pops this off before building the `Race` row.
    racing_groups: list[RacingGroupCreate] = Field(default_factory=list)
    #: Award definitions carried over from a previous race by the setup
    #: wizard's copy step (#722), created in the same transaction once the
    #: racing groups above have their new ids. Never a recipient — see
    #: `AwardCopyCreate`.
    awards: list[AwardCopyCreate] = Field(default_factory=list)
    #: The round wizard's answer, created in the same transaction once the
    #: race and its racing groups exist (#1088) — the setup wizard's copy
    #: step, carrying a previous race's round structure over. Null (the
    #: default) creates no rounds, exactly what every caller before this
    #: field existed got. `crud.create_race` builds the rounds through
    #: `crud.create_rounds_from_plan`, the same helper `createRoundWizard`
    #: uses, and then remaps any copied `ROUND:<id>` award in `awards`
    #: above to point at its own new round — see `AwardCopyCreate`.
    round_plan: WizardConfigurationCreate | None = None
    #: A per-race terminology override set at creation (#662), null meaning
    #: inherit — the same seven columns `RaceUpdate` below accepts.
    racing_group_singular: str | None = None
    racing_group_plural: str | None = None
    organization_singular: str | None = None
    organization_plural: str | None = None
    vehicle_singular: str | None = None
    vehicle_plural: str | None = None
    vehicle_artwork_key: str | None = None

    @field_validator(*TERMINOLOGY_WORD_FIELDS)
    @classmethod
    def terminology_word_is_not_blank(
        cls, value: str | None, info: ValidationInfo
    ) -> str | None:
        """The create path is a write path too (#704, via #662).

        Same rule as `RaceUpdate` below, through the same shared helper: a
        blank word is refused, `None` (inherit) is not. Without this a race
        could be *created* with an empty word for its racing groups on day
        one, and #704's hole would be back through a door that did not exist
        when it was closed.
        """
        if value is not None:
            assert info.field_name is not None
            reject_blank_word(info.field_name, value)
        return value


class RaceUpdate(BaseModel):
    name: str | None = None
    track_id: int | None = None
    date_time: str | None = None
    location: str | None = None
    scoring_strategy: ScoringStrategy | None = None
    #: Absent means leave alone, same as everything else on this update —
    #: `SHARED` is the non-null "off" state, the same shape `display_theme`'s
    #: `"MATCH_APP"` uses, so there is no separate clear flag to carry.
    tiebreaker: TiebreakMethod | None = None
    car_numbering_strategy: CarNumberingStrategy | None = None
    global_start_number: int | None = None
    championship_trophies: int | None = None
    auto_advance_heat: bool | None = None
    weight_limit_oz: float | None = None
    #: One interleaved running order across racing groups, rather than a
    #: block per group (#549 stage 2). Absent means leave alone, same as
    #: every other field here; `false` is an ordinary value, not a sentinel
    #: needing its own clear flag, since it is already what every race had
    #: before this column existed.
    master_running_order: bool | None = None
    #: Whether a phone with no PIN may vote right now (#305). An ordinary
    #: field on this update, not a separate mutation: `update_race` already
    #: drops absent fields, so a screen can send just this without touching
    #: anything else about the race.
    voting_open: bool | None = None
    #: A per-race override of the organization's terminology (#496 stage 3).
    #: Absent means leave alone; `schema.update_race` pops `clearTerminology`
    #: off the input before constructing this and, when set, fills these back
    #: in as explicit `None` — the same shape as `weight_limit_oz` above.
    racing_group_singular: str | None = None
    racing_group_plural: str | None = None
    organization_singular: str | None = None
    organization_plural: str | None = None
    #: A per-race override of the vehicle word (#551), same shape as the
    #: four fields above.
    vehicle_singular: str | None = None
    vehicle_plural: str | None = None
    #: A per-race override of the vehicle artwork (#551, stage 4), same
    #: shape as the six fields above.
    vehicle_artwork_key: str | None = None
    #: How many of each racer's worst counted results to drop before scoring
    #: (#547 stage 2). Absent means leave alone; `0` is the off state, so
    #: there is no separate clear flag — sending `0` back on is exactly how
    #: an operator turns it off, the same shape `master_running_order`'s
    #: `false` already uses.
    drop_worst_runs: int | None = None
    #: A decided championship round's winner(s) stop counting toward the
    #: standings of the round they qualified from (#548). Absent means leave
    #: alone; `false` is an ordinary value, not a sentinel — the same shape
    #: `master_running_order` and `voting_open` already use.
    exclude_round_winners_from_qualifying_standings: bool | None = None
    #: A per-race override of the organization's name-display default
    #: (#552). Absent means leave alone; `schema.update_race` pops
    #: `clearNameDisplay` off the input before constructing this and, when
    #: set, fills this back in as explicit `None` — unlike `weight_limit_oz`,
    #: because `"FULL"` here is a real value distinct from "inherit", the
    #: same reason `clearTerminology` exists.
    name_display: str | None = None
    #: A per-race override of the organization's Display/Printables themes
    #: (#1081). Absent means leave alone; `schema.update_race` pops
    #: `clearDisplayTheme`/`clearPrintablesTheme` off the input before
    #: constructing this and, when set, fills these back in as explicit
    #: `None` — unlike `weight_limit_oz`, because `"MATCH_APP"` here is a
    #: real value distinct from "inherit", the same reason `name_display`
    #: above needs its own clear flag rather than reusing `"FULL"`/its own
    #: non-null default as the off state.
    display_theme: str | None = None
    printables_theme: str | None = None
    #: Whether the race is locked against further edits (#585). Absent means
    #: leave alone, same as everything else on this update; `false` is an
    #: ordinary value (the unlock), not a sentinel needing its own clear
    #: flag — the same shape `master_running_order` and `voting_open` use.
    #: `api.race_lock.RaceLockExtension` is what actually enforces the lock;
    #: this column is read-write like any other field here.
    is_locked: bool | None = None
    #: At most one trophy per racer (#615) — a later award skips a racer who
    #: already holds an earlier one, so a den speed trophy rolls down to the
    #: next fastest car. Absent means leave alone, same as everything else on
    #: this update; `false` is an ordinary value, not a sentinel needing its
    #: own clear flag — the same shape `master_running_order` and
    #: `voting_open` already use.
    one_trophy_per_racer: bool | None = None
    #: Custom call-to-action text for the `QRCODE` display view (#614).
    #: Absent means leave alone; an empty string clears a custom headline
    #: back to the derived default — no separate clear flag, since an empty
    #: string could never be a legitimate override.
    qr_headline: str | None = None
    #: Optional venue Wi-Fi guidance for the `QRCODE` view (#614). Same
    #: absent-means-leave-alone, empty-clears shape as `qr_headline` above.
    qr_wifi_note: str | None = None

    @field_validator("drop_worst_runs")
    @classmethod
    def drop_worst_runs_is_not_negative(cls, value: int | None) -> int | None:
        if value is not None and value < 0:
            raise ValueError("the number of runs to drop cannot be negative")
        return value

    @field_validator(*TERMINOLOGY_WORD_FIELDS)
    @classmethod
    def terminology_word_is_not_blank(
        cls, value: str | None, info: ValidationInfo
    ) -> str | None:
        """Refuse `""` while leaving `None` (inherit) untouched (#704).

        Null is how a race falls back to the organization's own word, or to
        the built-in Scouting words beneath that (`resolve_terminology`), and
        `clearTerminology` is the deliberate route back to it (#496) — so
        this must not reject `None`. An empty or whitespace-only string is a
        different thing: it renders as nothing everywhere the word appears,
        which is never legitimate, hence the refusal.
        """
        if value is not None:
            assert info.field_name is not None
            reject_blank_word(info.field_name, value)
        return value


class OrganizationBase(BaseModel):
    name: str
    debug_mode: bool = False


class OrganizationCreate(OrganizationBase):
    pass


class HeatBase(BaseModel):
    heat_number: int
    lane_results: str | None = (
        None  # JSON string: [{"lane": 1, "racer_id": 10, "time": 3.45}, ...]
    )


class HeatCreate(HeatBase):
    race_id: int
    round_id: int


class AwardBase(BaseModel):
    """The stored shape of an award (#170).

    Half the fields belong to `SPEED` and half to `SPECIAL`; `crud` clears
    whichever half the kind does not use rather than trusting the caller to
    send a consistent row.
    """

    name: str
    kind: AwardKind = AwardKind.SPECIAL
    #: SPEED: `"ALL"` or `"ROUND:<id>"`, and 1-based `place`. Never
    #: `"EACH_GROUP"` — a racing-group-scoped award sets `racing_group_id`
    #: instead; see `domain/awards.py`.
    source: str | None = None
    place: int | None = None
    #: SPEED: which end `place` counts from. False is the fastest car, true the
    #: slowest — the same flip `Round.advancement_from_bottom` makes.
    from_bottom: bool = False
    racing_group_id: int | None = None
    #: SPECIAL: whoever a person decided, or nobody yet.
    racer_id: int | None = None
    #: Which clipart to show on the ceremony slide and the certificate (#306).
    #: Null prints a plain certificate. `crud` overwrites this for a `SPEED`
    #: award from its rule rather than trusting whatever a client sends — see
    #: `crud._set_speed_artwork_key` — so a value sent here only ever sticks
    #: for `SPECIAL`.
    artwork_key: str | None = None
    #: SPECIAL: whether this award takes ballots while the race's voting is
    #: open (#305). `crud._clear_fields_of_other_kind` forces this false for
    #: `SPEED`, the same way it forces `racer_id` null.
    votable: bool = False

    @field_validator("place")
    @classmethod
    def place_is_one_based(cls, value: int | None) -> int | None:
        """Refuse a place below 1 at the edge rather than at resolution time.

        `standings[place - 1]` with a place of 0 indexes from the end and hands
        the trophy to the slowest car, so this is worth catching where the
        number arrives.
        """
        if value is not None and value < 1:
            raise ValueError("Place must be 1 or higher (1 is first place).")
        return value


class AwardCreate(AwardBase):
    #: Omitted means "at the end of the running order".
    sort_order: int | None = None


class AwardUpdate(BaseModel):
    name: str | None = None
    kind: AwardKind | None = None
    source: str | None = None
    place: int | None = None
    from_bottom: bool | None = None
    racing_group_id: int | None = None
    racer_id: int | None = None
    artwork_key: str | None = None
    sort_order: int | None = None
    votable: bool | None = None

    @field_validator("place")
    @classmethod
    def place_is_one_based(cls, value: int | None) -> int | None:
        if value is not None and value < 1:
            raise ValueError("Place must be 1 or higher (1 is first place).")
        return value
