from __future__ import annotations

import json
import random
import uuid
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import case, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend import demo_seed
from backend.domain import (
    advancement,
    audit,
    awards,
    balanced,
    car_numbering,
    elimination,
    intermission,
    lanes,
    latecomers,
    practice,
    roster_import,
    running_order,
    scheduling,
    terminology,
)
from backend.domain.displays import Assignment
from backend.domain.photos import is_valid_photo_url
from backend.domain.schedulers import SCHEDULERS

from . import lane_sync, models, schemas


def stamp_recorded(heat: models.Heat, heat_lanes: Sequence[lanes.Lane]) -> None:
    """Keep ``recorded_at`` in step with whether the heat holds a result.

    Called from the two functions that record results, so a heat that is
    re-recorded moves to the front of the running order and one whose result is
    cleared (a re-run) leaves it. Nothing else touches the column: editing a
    schedule is not running a heat, and #59 wants the order things happened in.

    Kept next to the write rather than hooked onto the session like
    ``lane_sync``: the projection there has to mirror every write, and this one
    deliberately does not.
    """
    if lanes.has_results(heat_lanes):
        heat.recorded_at = datetime.now(UTC).isoformat()
    else:
        heat.recorded_at = None


def get_organization(db: Session, organization_id: int) -> models.Organization | None:
    return (
        db.query(models.Organization)
        .filter(models.Organization.id == organization_id)
        .first()
    )


def get_organization_by_name(db: Session, name: str) -> models.Organization | None:
    return (
        db.query(models.Organization).filter(models.Organization.name == name).first()
    )


def create_organization(
    db: Session, organization: schemas.OrganizationCreate
) -> models.Organization:
    db_organization = models.Organization(name=organization.name)
    db.add(db_organization)
    db.commit()
    db.refresh(db_organization)
    return db_organization


def get_racing_groups(
    db: Session, race_id: int, skip: int = 0, limit: int = 100
) -> list[models.RacingGroup]:
    # Ordered: an unordered query with offset/limit pages arbitrarily, and
    # `populate` deals seeded racing group assignments from this list (`demo_seed`).
    return (
        db.query(models.RacingGroup)
        .filter(models.RacingGroup.race_id == race_id)
        .order_by(models.RacingGroup.id)
        .offset(skip)
        .limit(limit)
        .all()
    )


def get_racing_group(db: Session, racing_group_id: int) -> models.RacingGroup | None:
    return (
        db.query(models.RacingGroup)
        .filter(models.RacingGroup.id == racing_group_id)
        .first()
    )


def get_racing_group_by_name(
    db: Session, name: str, race_id: int
) -> models.RacingGroup | None:
    # Example: Case insensitive search could be done here if DB supports it easily,
    # or just do exact match for simplicity first
    return (
        db.query(models.RacingGroup)
        .filter(models.RacingGroup.name == name, models.RacingGroup.race_id == race_id)
        .first()
    )


def _refuse_bad_racing_group_range(
    db: Session,
    race_id: int,
    name: str,
    start: int | None,
    end: int | None,
    exclude_id: int | None = None,
) -> None:
    """Refuse a racing group's own range if it is malformed or clashes with
    a sibling's (#741).

    A group with no *start* configured does not participate in PER_GROUP
    numbering at all (`next_free_car_number` returns `None` for it) and is
    exempt from both checks — there is no range to validate or to overlap.
    Unlike a racer's own duplicate car number under MANUAL numbering
    (`.claude/rules/roster.md` — deliberately allowed), an overlapping
    racing-group range has no legitimate use: it is always a wizard/Manage
    Dens mistake, so this refuses rather than warns.
    """
    if start is None:
        return
    if not car_numbering.range_is_valid(start, end):
        raise ValueError(
            f"{name}: the end number must not be lower than the start number."
        )

    query = db.query(models.RacingGroup).filter(
        models.RacingGroup.race_id == race_id,
        models.RacingGroup.car_number_range_start.isnot(None),
    )
    if exclude_id is not None:
        query = query.filter(models.RacingGroup.id != exclude_id)

    for other in query.all():
        other_start = other.car_number_range_start
        assert other_start is not None  # filtered by the query above
        if car_numbering.ranges_overlap(
            start, end, other_start, other.car_number_range_end
        ):
            if other.car_number_range_end is None:
                other_range = f"{other.car_number_range_start}+"
            else:
                other_range = (
                    f"{other.car_number_range_start}–{other.car_number_range_end}"
                )
            raise ValueError(
                f"{name}'s car number range overlaps {other.name}'s ({other_range})."
            )


def _refuse_bad_racing_group_ranges(racing_groups: list[dict[str, Any]]) -> None:
    """The bulk-create counterpart of `_refuse_bad_racing_group_range` (#741).

    The setup wizard sends every den in one `createRace` call
    (`RaceInput.racing_groups`) rather than one `createRacingGroup` per den,
    so there is no sibling row in the database yet to query — the whole
    check is pairwise over the batch itself, run before any of it is
    written.
    """
    configured = [
        g for g in racing_groups if g.get("car_number_range_start") is not None
    ]
    for group in configured:
        start = group["car_number_range_start"]
        end = group.get("car_number_range_end")
        if not car_numbering.range_is_valid(start, end):
            raise ValueError(
                f"{group.get('name') or 'A racing group'}: the end number "
                "must not be lower than the start number."
            )
    for i, a in enumerate(configured):
        for b in configured[i + 1 :]:
            if car_numbering.ranges_overlap(
                a["car_number_range_start"],
                a.get("car_number_range_end"),
                b["car_number_range_start"],
                b.get("car_number_range_end"),
            ):
                raise ValueError(
                    f"{a.get('name') or 'A racing group'}'s car number "
                    f"range overlaps {b.get('name') or 'another racing group'}'s."
                )


def create_racing_group(
    db: Session,
    racing_group: schemas.RacingGroupCreate,
    race_id: int,
    commit: bool = True,
) -> models.RacingGroup:
    """Add one racing group to an existing race — `Manage Dens`' own mutation.

    ``copied_from_id`` is not a column; it only means anything to
    `create_race`'s own bulk path (#722), which uses it to remap a copied
    award's `racing_group_id` in the same transaction. Every group added
    here is brand new, with nothing yet to remap, so it is dropped rather
    than passed to the model.
    """
    data = racing_group.model_dump()
    data.pop("copied_from_id", None)
    _refuse_bad_racing_group_range(
        db,
        race_id,
        data.get("name") or "",
        data.get("car_number_range_start"),
        data.get("car_number_range_end"),
    )
    db_racing_group = models.RacingGroup(**data, race_id=race_id)
    db.add(db_racing_group)
    if commit:
        db.commit()
        db.refresh(db_racing_group)
    else:
        db.flush()
    return db_racing_group


def _racing_group_word(db: Session, race_id: int) -> str:
    """The lowercase word a volunteer uses for a racing group in this race —
    "den" by default (#867).

    Resolved the same way `default_general_round_name` resolves "Pack": race
    override over organization default over the built-in Scouting words.
    Only called on a refusal path, never on the happy path of an ordinary
    write — the two extra queries (the race, then its organization) are the
    cost of a sentence a volunteer can read rather than the column name
    `racing_group`, and nothing pays it unless something is about to fail.
    """
    race = get_race(db, race_id)
    organization = get_organization(db, race.organization_id) if race else None
    resolved = terminology.resolve_terminology(
        organization=terminology.overrides_from_row(organization)
        if organization is not None
        else None,
        race=terminology.overrides_from_row(race) if race is not None else None,
    )
    return resolved.racing_group_singular.lower()


def delete_racing_group(db: Session, racing_group_id: int) -> models.RacingGroup | None:
    db_racing_group = (
        db.query(models.RacingGroup)
        .filter(models.RacingGroup.id == racing_group_id)
        .first()
    )
    if db_racing_group:
        # A per-racing group general round (`Round.racing_group_id`, from the
        # wizard's "EACH_GROUP" option) would otherwise fail that column's
        # foreign key (#125) with an unhandled IntegrityError. Unlike a
        # racer's racing_group_id, nulling it
        # would silently change what the round means — which racers it draws
        # from — rather than merely losing an assignment, so this refuses
        # instead, the same shape `delete_track` uses when races exist.
        round_scoped = (
            db.query(models.Round)
            .filter(models.Round.racing_group_id == racing_group_id)
            .first()
        )
        if round_scoped:
            # Named the same way the award case below already names its
            # blocker (#823) — a round created with no name of its own
            # (the common case) falls back to "Round <n>" rather than
            # leaving the operator to guess which one it is. The word for
            # the thing being deleted is the resolved terminology, not the
            # `racing_group` column name (#867) — a volunteer reads "den"
            # everywhere else this screen talks about one.
            round_label = round_scoped.name or f"Round {round_scoped.round_number}"
            word = _racing_group_word(db, db_racing_group.race_id)
            raise ValueError(
                f'This {word} cannot be deleted: the round "{round_label}" '
                "is for it. Change or delete the round first."
            )

        # A `SPEED` award narrowed to this racing group (#755) — "Fastest
        # Wolf" — has the identical shape as the round check above: nulling
        # `racing_group_id` would silently turn it into "Fastest overall",
        # a different trophy that may go to a different child, and the
        # column used to carry `ondelete="CASCADE"` instead, which destroyed
        # the award (and any `AwardVote` rows under it) outright. Refuse and
        # name the awards, the same as the round case, rather than lose a
        # trophy on race morning with one confirm click.
        awards_scoped = (
            db.query(models.Award)
            .filter(models.Award.racing_group_id == racing_group_id)
            .all()
        )
        if awards_scoped:
            word = _racing_group_word(db, db_racing_group.race_id)
            award_names = [award.name for award in awards_scoped]
            if len(award_names) == 1:
                raise ValueError(
                    f"This {word} cannot be deleted: the award "
                    f'"{award_names[0]}" is for it. Change or delete the '
                    "award first."
                )
            quoted = ", ".join(f'"{name}"' for name in award_names)
            raise ValueError(
                f"This {word} cannot be deleted: the awards {quoted} are "
                "for it. Change or delete them first."
            )

        racers = (
            db.query(models.Racer)
            .filter(models.Racer.racing_group_id == racing_group_id)
            .all()
        )
        for racer in racers:
            racer.racing_group_id = None

        db.delete(db_racing_group)
        db.commit()
    return db_racing_group


def update_racing_group(
    db: Session, racing_group_id: int, racing_group_update: schemas.RacingGroupUpdate
) -> models.RacingGroup | None:
    db_racing_group = (
        db.query(models.RacingGroup)
        .filter(models.RacingGroup.id == racing_group_id)
        .first()
    )
    if not db_racing_group:
        return None

    update_data = racing_group_update.model_dump(exclude_unset=True)
    new_start = update_data.get(
        "car_number_range_start", db_racing_group.car_number_range_start
    )
    new_end = update_data.get(
        "car_number_range_end", db_racing_group.car_number_range_end
    )
    _refuse_bad_racing_group_range(
        db,
        db_racing_group.race_id,
        update_data.get("name", db_racing_group.name),
        new_start,
        new_end,
        exclude_id=db_racing_group.id,
    )

    for key, value in update_data.items():
        setattr(db_racing_group, key, value)

    db.commit()
    db.refresh(db_racing_group)
    return db_racing_group


#: No install-visible list of races should ever be paged in practice — see
#: `get_races`'s docstring (#1129) — so `limit` only needs to be large enough
#: that a real pack, in a real season, never reaches it. 1000 races is a
#: derby every week for two decades on one install.
NO_PRACTICAL_LIMIT = 1000


def get_races(
    db: Session, skip: int = 0, limit: int = NO_PRACTICAL_LIMIT
) -> list[models.Race]:
    """Get all races, newest first (#1129).

    Ordered by `date_time` descending, then `id` descending as the
    tiebreak — the same order Home renders in without re-sorting
    client-side, so a limit, when it ever bites, drops the *oldest* races
    rather than an arbitrary insertion-order tail. `date_time` is a nullable
    free-text column (an ISO `datetime-local` string, never validated as a
    real date) rather than a `DateTime`, so a race with no date needs to
    land at the end on purpose rather than by trusting the backend's own
    default null-ordering — SQLite's own is actually already "last" on a
    plain `DESC` (nulls sort as less than every other value, so reversing
    ascending order puts them at the end), which is easy to assume holds
    everywhere and easy to get backwards from memory. The `case` sorts on an
    explicit 0/1 "has a date" flag ahead of the date itself instead of
    leaning on that default, which also sidesteps `nullslast()` — that
    compiles to literal `NULLS LAST` SQL, support for which SQLite only
    gained in 3.30 (2019), an assumption not worth making about whatever
    SQLite ships baked into a Pi image's Python.

    `limit`'s default is raised well past anything a real install reaches
    (`NO_PRACTICAL_LIMIT`) rather than adding paging furniture to Home,
    which has none today and reads this query with no `skip`/`limit` at
    all — see "The Home page race list" in `.claude/rules/roster.md`.
    Ordering is what actually fixes #1129; the limit is only ever a safety
    valve past that.

    Registered/checked-in counts are not computed here (#749) — `Race` has
    no such mapped columns, so setting them on these rows was dead work the
    GraphQL `registered_count`/`checked_in_count` field resolvers always
    re-queried past. See `api.loaders.RequestLoaders.prime_racer_counts`.
    """
    return (
        db.query(models.Race)
        .order_by(
            case((models.Race.date_time.is_(None), 1), else_=0),
            models.Race.date_time.desc(),
            models.Race.id.desc(),
        )
        .offset(skip)
        .limit(limit)
        .all()
    )


def _raise_race_name_conflict(name: str, exc: IntegrityError) -> None:
    """Turn `races.name`'s `UNIQUE` constraint into a readable sentence
    (#748), the same shape `crud.create_scene`/`rename_scene` already use
    for a scene name — a raw `IntegrityError` used to reach the operator as
    the literal SQL statement and its bound parameters.

    Only a violation of *this* constraint is translated: a different
    `IntegrityError` (a foreign key the caller got wrong, say) is real
    evidence of something else, and re-raising it unchanged is what keeps
    this from misreporting it as a duplicate name.
    """
    if "races.name" not in str(getattr(exc, "orig", exc)):
        raise exc
    raise ValueError(f'A race named "{name}" already exists.') from exc


def create_race(db: Session, race: schemas.RaceCreate) -> models.Race:
    """Create a race, and any racing groups and awards sent along with it
    (#662, #722).

    The groups go in the same commit as the race, in the order they were
    given — the setup wizard scaffolds a pack's dens in rank order, and
    `get_racing_groups` orders by id, so creation order is display order.
    One transaction rather than a race followed by N group inserts is #201's
    reasoning: a setup that fails half way must not leave a half-built race.

    Awards land in the same transaction too, once the groups above have real
    ids — a copied `SPEED` award's `racing_group_id` still names a group in
    the *previous* race, and `copied_from_id` on each incoming racing group
    is what maps that old id to the new one. An award that cannot survive
    the trip is dropped rather than written half-broken: one scoped to a
    racing group that was not carried over, or one whose `source` names a
    specific round the `round_plan` below did not reproduce (or there is no
    `round_plan` at all — the new race has no rounds). `schemas.
    AwardCopyCreate` carries no `racer_id` at all, so a `SPECIAL` award's
    chosen winner cannot reach this path even by mistake — see #170.

    The round plan itself, if one was sent, is built in the same
    transaction too — after the racing groups (an `EACH_GROUP` general
    round is built per the *new* race's own groups) and before the awards
    (a copied `ROUND:<id>` award needs the plan's own old-round-id-to-new-
    round-id map to be re-pointed at its own round rather than dropped).
    `crud.create_rounds_from_plan` is the same all-or-nothing helper
    `createRoundWizard` uses; a plan that fails validation raises before
    this function's own `db.commit()`, so nothing this call has flushed —
    race, groups, or (had they been written first) awards — survives past
    the request. Championship trophies are seeded *after* the copied
    awards, not as part of `create_rounds_from_plan` itself, so a copy
    bringing its own `ROUND:` awards is seen by `seed_championship_
    awards`'s presence guard before it ever runs — see that function's
    docstring for why a second, default set alongside a copied one would be
    wrong.

    A duplicate `name` is refused with a readable sentence rather than a raw
    `IntegrityError` (#748) — caught at this first `flush()`, before any
    racing group or award row is built from the same payload, so nothing
    downstream of the name is ever begun on a race that was going to be
    refused anyway.

    `track_id` must name a track that exists ([#1023](https://github.com/dknowles2/trusty-track/issues/1023))
    — the same rule `create_racer` follows for `race_id` (#819), one level
    up. The setup wizard's own form will not submit without a track, so
    this is reachable only through a stale id (a track deleted from another
    tab while the wizard was open) or a hand-built call; left unchecked, the
    `INSERT`'s own foreign key constraint refused it instead, and the
    operator saw the raw `sqlite3.IntegrityError` — the SQL text and bound
    parameters — as the GraphQL error message. Checked before the first
    `flush()`, so a refused race creates no racing groups or awards either,
    the same all-or-nothing shape the duplicate-name refusal above already
    has.
    """
    if db.query(models.Track).filter(models.Track.id == race.track_id).first() is None:
        raise ValueError(f"Cannot create a race: track {race.track_id} does not exist.")

    round_plan = race.round_plan
    race_data = race.model_dump()
    racing_groups = race_data.pop("racing_groups", [])
    award_copies = race_data.pop("awards", [])
    race_data.pop("round_plan", None)
    _refuse_bad_racing_group_ranges(racing_groups)
    db_race = models.Race(**race_data)
    db.add(db_race)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        _raise_race_name_conflict(race_data["name"], exc)
    group_id_map: dict[int, int] = {}
    new_groups: list[tuple[int | None, models.RacingGroup]] = []
    for racing_group in racing_groups:
        racing_group = dict(racing_group)
        copied_from_id = racing_group.pop("copied_from_id", None)
        db_group = models.RacingGroup(**racing_group, race_id=db_race.id)
        db.add(db_group)
        new_groups.append((copied_from_id, db_group))
    if new_groups:
        db.flush()
        for copied_from_id, db_group in new_groups:
            if copied_from_id is not None:
                group_id_map[copied_from_id] = db_group.id

    round_map: dict[int, int] = {}
    if round_plan is not None:
        try:
            _, round_map = create_rounds_from_plan(
                db, db_race, round_plan, tolerate_empty_roster=True
            )
        except ValueError:
            # `create_rounds_from_plan` rolls back whatever rounds *it*
            # created on its own failure, but the race and racing groups
            # flushed above are still pending in this same session — and
            # `api.auth`'s audit wrapper commits an audit entry the moment
            # this exception reaches it, which would otherwise commit them
            # too. Rolled back here, the same "refuse before anything
            # downstream is begun" shape the duplicate-name conflict above
            # already follows.
            db.rollback()
            raise

    for award_copy in award_copies:
        _create_copied_award(db, db_race.id, dict(award_copy), group_id_map, round_map)

    # Championship trophies (#1082): seeded from the plan's own last
    # championship round, after the copied awards above so the presence
    # guard sees a copied `ROUND:` award if the copy brought one. Mirrors
    # `createRoundWizard`'s own seeding call, one door later. The session
    # is `autoflush=False` (`database.SessionLocal`), so the guard's own
    # query would not see an award only `db.add`ed above without this —
    # `seed_championship_awards` reads presence through an ordinary query,
    # not the pending session state.
    if round_plan is not None and round_plan.championship_rounds:
        if award_copies:
            db.flush()
        seed_championship_awards_for_race(db, db_race.id)

    db.commit()
    db.refresh(db_race)
    return db_race


def _create_copied_award(
    db: Session,
    race_id: int,
    award_data: dict[str, Any],
    group_id_map: dict[int, int],
    round_map: dict[int, int],
) -> None:
    """One award of `create_race`'s copy step — see its docstring.

    Defence in depth, not the primary gate: the wizard (`raceSetup.
    copyableAwards`) filters the identical cases before ever sending the
    request, so what reaches here should already be copyable. This still
    checks, for a hand-built request or a future caller of `create_race`
    that skips the wizard.

    A round-scoped award (`source` is `ROUND:<old id>`) is re-pointed at
    its own new round when `copied_from_round_id` — the same old id,
    carried separately since `source` itself is useless once the old round
    is gone — is a key in `round_map` (#1088), and dropped otherwise: the
    plan did not reproduce that round (a general round, a run-off, a round
    scoped to a group that was not carried over) or there was no
    `round_plan` at all, so `round_map` is empty and every round-scoped
    award is dropped, the original (#722) behaviour.
    """
    source = award_data.get("source")
    copied_from_round_id = award_data.pop("copied_from_round_id", None)
    if source and advancement.is_round_scoped(source):
        new_round_id = (
            round_map.get(copied_from_round_id)
            if copied_from_round_id is not None
            else None
        )
        if new_round_id is None:
            return
        award_data["source"] = f"{advancement.ROUND_PREFIX}{new_round_id}"
    racing_group_id = award_data.get("racing_group_id")
    if racing_group_id is not None:
        new_group_id = group_id_map.get(racing_group_id)
        if new_group_id is None:
            return
        award_data["racing_group_id"] = new_group_id
    sort_order = award_data.pop("sort_order", None)
    db_award = models.Award(
        race_id=race_id,
        sort_order=(
            _next_award_sort_order(db, race_id) if sort_order is None else sort_order
        ),
        **award_data,
    )
    _clear_fields_of_other_kind(db_award)
    _set_speed_artwork_key(db_award)
    db.add(db_award)


def update_race(
    db: Session, race_id: int, race_update: schemas.RaceUpdate
) -> models.Race | None:
    """Update an existing race.

    A rename to a name already in use is refused with a readable sentence
    (#748), the same as `create_race` above — see `_raise_race_name_conflict`.

    A changed `track_id` naming no track has the same hole `create_race`
    closed ([#1023](https://github.com/dknowles2/trusty-track/issues/1023)):
    left to the `UPDATE`'s own foreign key constraint, the failure surfaced
    as a raw `sqlite3.IntegrityError` rather than a sentence. `track_id` is
    absent from most updates (absent means leave alone, same as every other
    field here), so this only checks when the caller actually sent one.
    """
    db_race = db.query(models.Race).filter(models.Race.id == race_id).first()
    if not db_race:
        return None

    update_data = race_update.model_dump(exclude_unset=True)
    if update_data.get("track_id") is not None:
        track_id = update_data["track_id"]
        if db.query(models.Track).filter(models.Track.id == track_id).first() is None:
            raise ValueError(f"Cannot update race: track {track_id} does not exist.")
    for key, value in update_data.items():
        setattr(db_race, key, value)
    # Captured before the commit attempt: a failed commit expires every
    # object on the session by default, so reading `db_race.name` back
    # afterwards would re-query the *stored* (unchanged) name rather than
    # the one just refused.
    attempted_name = db_race.name

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        _raise_race_name_conflict(attempted_name, exc)
    db.refresh(db_race)
    return db_race


def get_race(db: Session, race_id: int) -> models.Race | None:
    """Get a specific race by ID.

    See `get_races` (#749) for why this no longer computes racer counts
    itself.
    """
    return db.query(models.Race).filter(models.Race.id == race_id).first()


def delete_race(db: Session, race_id: int) -> bool:
    """Remove a race and everything that hangs off it.

    Two of the three children need doing by hand. ``Race.racing_groups`` and
    ``Race.rounds`` carry ``cascade="all, delete-orphan"``, so deleting the race
    takes them; ``Race.racers`` and ``Race.heats`` do not, and a heat belongs to
    the race directly as well as to a round — a free race heat has no round at
    all (#6), so leaving heats to the round cascade would strand every one of
    them.

    Heats go before racers, so the lane rows are cascade-deleted while their
    racers are still there. The other order also works — ``heat_lanes.racer_id``
    is ``ON DELETE SET NULL`` (#125) — but it means every lane in the race gets
    nulled on the way to being deleted a statement later, and it leaves the
    function quietly depending on a clause it does not mention.
    """
    race = db.query(models.Race).filter(models.Race.id == race_id).first()
    if not race:
        return False

    # Deliberately not `official_heats`: this takes both kinds.
    db.query(models.Heat).filter(models.Heat.race_id == race_id).delete()
    db.query(models.Racer).filter(models.Racer.race_id == race_id).delete()

    db.delete(race)
    db.commit()
    return True


# --------------------------------------------------------------------------- #
# Intermission (#592)                                                         #
# --------------------------------------------------------------------------- #
#
# Five thin wrappers around `domain/intermission.py`'s pure functions: read
# the race's three columns into an `intermission.State`, call the rule, write
# the result back. All the actual decisions — what counts as active, what a
# pause freezes, what "extend" adds to — live in the domain module and are
# tested there with no database; this is only the I/O half of that split.


def _intermission_state(race: models.Race) -> intermission.State:
    return intermission.State(
        ends_at=race.intermission_ends_at,
        paused_remaining_seconds=race.intermission_paused_remaining_seconds,
        label=race.intermission_label,
        highlights=race.intermission_highlights,
    )


def _write_intermission_state(race: models.Race, state: intermission.State) -> None:
    race.intermission_ends_at = state.ends_at
    race.intermission_paused_remaining_seconds = state.paused_remaining_seconds
    race.intermission_label = state.label
    race.intermission_highlights = state.highlights


def race_has_stored_replays(db: Session, race_id: int) -> bool:
    """Whether any heat in this race holds a stored replay clip (#177
    stage 3) — what `start_intermission` checks before it will let a break
    turn `highlights` on, so the checkbox in `IntermissionControl.tsx` and
    the mutation's own refusal can never disagree. A plain `EXISTS`-shaped
    query rather than reading every row: this only needs one answer, not
    the rows `RequestLoaders.replays_for_heat` batches for actually
    rendering a Schedule-tab ▶.
    """
    return (
        db.query(models.HeatReplay.id)
        .join(models.Heat, models.Heat.id == models.HeatReplay.heat_id)
        .filter(models.Heat.race_id == race_id)
        .first()
        is not None
    )


def start_intermission(
    db: Session,
    race_id: int,
    duration_seconds: int,
    label: str | None,
    highlights: bool = False,
) -> models.Race:
    """Begin (or restart) a break. See `domain.intermission.start`.

    Refuses `highlights=True` outright rather than silently downgrading it
    to `False` — see this issue's own docstring in `api/schema.py` for why
    a refusal is the right shape here, unlike most of this module's
    "absent means leave alone" fields: a checkbox the frontend already
    hides whenever it is not eligible reaching the server anyway means the
    two sides have drifted, and downgrading quietly would hide exactly that.
    """
    race = db.query(models.Race).filter(models.Race.id == race_id).first()
    if race is None:
        raise ValueError("Race not found")
    if highlights:
        organization = (
            db.query(models.Organization)
            .filter(models.Organization.id == race.organization_id)
            .first()
        )
        if organization is None or not organization.keep_replays:
            raise ValueError(
                "Highlights need stored clips: turn on Keep Replay Clips in "
                "Settings first."
            )
        if not race_has_stored_replays(db, race_id):
            raise ValueError("Highlights need at least one stored clip from this race.")
    _write_intermission_state(
        race,
        intermission.start(duration_seconds, label, datetime.now(UTC), highlights),
    )
    db.commit()
    db.refresh(race)
    return race


def extend_intermission(db: Session, race_id: int, seconds: int) -> models.Race:
    """Add time to the break under way. See `domain.intermission.extend`."""
    race = db.query(models.Race).filter(models.Race.id == race_id).first()
    if race is None:
        raise ValueError("Race not found")
    _write_intermission_state(
        race,
        intermission.extend(_intermission_state(race), seconds, datetime.now(UTC)),
    )
    db.commit()
    db.refresh(race)
    return race


def pause_intermission(db: Session, race_id: int) -> models.Race:
    """Freeze the countdown. See `domain.intermission.pause`."""
    race = db.query(models.Race).filter(models.Race.id == race_id).first()
    if race is None:
        raise ValueError("Race not found")
    _write_intermission_state(
        race, intermission.pause(_intermission_state(race), datetime.now(UTC))
    )
    db.commit()
    db.refresh(race)
    return race


def resume_intermission(db: Session, race_id: int) -> models.Race:
    """Start the countdown again. See `domain.intermission.resume`."""
    race = db.query(models.Race).filter(models.Race.id == race_id).first()
    if race is None:
        raise ValueError("Race not found")
    _write_intermission_state(
        race,
        intermission.resume(_intermission_state(race), datetime.now(UTC)),
    )
    db.commit()
    db.refresh(race)
    return race


def end_intermission(db: Session, race_id: int) -> models.Race:
    """Clear the break, idempotently. See `domain.intermission.end`."""
    race = db.query(models.Race).filter(models.Race.id == race_id).first()
    if race is None:
        raise ValueError("Race not found")
    _write_intermission_state(race, intermission.end())
    db.commit()
    db.refresh(race)
    return race


def get_tracks(db: Session) -> list[models.Track]:
    return db.query(models.Track).all()


def get_track(db: Session, track_id: int) -> models.Track | None:
    return db.query(models.Track).filter(models.Track.id == track_id).first()


def create_track(db: Session, track: schemas.TrackCreate) -> models.Track:
    db_track = models.Track(**track.model_dump())
    db.add(db_track)
    db.commit()
    db.refresh(db_track)
    return db_track


def create_initial_config(
    db: Session, config: schemas.InitialConfigCreate
) -> tuple[models.Organization, list[models.Track]]:
    # Create Organization
    organization = models.Organization(
        name=config.organization_name, debug_mode=config.debug_mode
    )
    # Only set when given, so a caller that omits them gets the column's own
    # default (`"MATCH_APP"`) rather than an explicit `None` fighting the
    # `NOT NULL` constraint — the same "absent means unset" the ORM already
    # gives every other Python-side `default=`.
    if config.display_theme is not None:
        organization.display_theme = config.display_theme
    if config.printables_theme is not None:
        organization.printables_theme = config.printables_theme
    # Same shape as the themes above: `"FULL"` is itself the reachable "off"
    # state (#552), so there is no clear flag to carry here.
    if config.name_display is not None:
        organization.name_display = config.name_display
    # Anonymous usage statistics (#1540): persisted atomically before the
    # first commit so an explicit opt-out is never committed as True.
    telemetry_on = (
        True if config.telemetry_enabled is None else config.telemetry_enabled
    )
    organization.telemetry_enabled = telemetry_on
    organization.telemetry_install_id = str(uuid.uuid4()) if telemetry_on else None
    db.add(organization)

    # Create Tracks
    created_tracks = []
    for track_data in config.tracks:
        track = models.Track(**track_data.model_dump())
        db.add(track)
        created_tracks.append(track)

    db.commit()
    db.refresh(organization)
    for t in created_tracks:
        db.refresh(t)
    return organization, created_tracks


def update_organization(
    db: Session, organization: models.Organization, name: str
) -> models.Organization:
    """Rename the organization.

    `debug_mode` used to be a second parameter here, written alongside the
    name by `updateInitialConfig` — it now has its own mutation and its own
    writer, `set_debug_mode` in `api/schema.py` (#1079), so this function
    touches nothing but the name.
    """
    organization.name = name
    db.commit()
    db.refresh(organization)
    return organization


def update_track(
    db: Session, track: models.Track, track_update: schemas.TrackBase
) -> models.Track:
    update_data = track_update.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(track, key, value)
    db.commit()
    db.refresh(track)
    return track


def delete_track(db: Session, track_id: int) -> bool:
    track = db.query(models.Track).filter(models.Track.id == track_id).first()
    if track:
        # Check if any races are associated
        if track.races:
            raise ValueError(
                "Cannot delete track: it is associated with one or more races."
            )
        db.delete(track)
        db.commit()
        return True
    return False


def get_racers(
    db: Session, skip: int = 0, limit: int = 100, race_id: int | None = None
) -> list[models.Racer]:
    # Ordered: an unordered query with offset/limit pages arbitrarily.
    query = db.query(models.Racer)
    if race_id:
        query = query.filter(models.Racer.race_id == race_id)
    return query.order_by(models.Racer.id).offset(skip).limit(limit).all()


def _taken_car_numbers(db: Session, race_id: int) -> set[int]:
    """Return the set of car numbers currently assigned to racers in a race."""
    taken: set[int] = {
        r[0]
        for r in db.query(models.Racer.car_number)
        .filter(
            models.Racer.race_id == race_id,
            models.Racer.car_number.isnot(None),
        )
        .all()
        if r[0] is not None
    }
    for obj in db.new:
        if (
            isinstance(obj, models.Racer)
            and obj.race_id == race_id
            and obj.car_number is not None
        ):
            taken.add(obj.car_number)
    return taken


def next_free_car_number(
    db: Session,
    race: models.Race,
    racing_group_id: int | None = None,
) -> int | None:
    """Pick the next available car number according to the race's numbering strategy.

    When the race's ``car_numbering_strategy`` is:
    - ``GLOBAL``: the lowest number >= ``race.global_start_number`` (or 1)
      not already taken by another racer in the race (#789).
    - ``PER_GROUP``: the lowest number in the racer's group range
      (``car_number_range_start`` to ``car_number_range_end``) not already
      taken (#789). Returns ``None`` if the racer has no group, the group has
      no range start configured, or all numbers in the range are taken.
    - ``MANUAL`` (or unset): returns ``None``.
    """
    if race.car_numbering_strategy == models.CarNumberingStrategy.GLOBAL:
        taken = _taken_car_numbers(db, race.id)
        current = race.global_start_number or 1
        while current in taken:
            current += 1
        return current

    if race.car_numbering_strategy == models.CarNumberingStrategy.PER_GROUP:
        if racing_group_id is None:
            return None
        racing_group = (
            db.query(models.RacingGroup)
            .filter(
                models.RacingGroup.id == racing_group_id,
                models.RacingGroup.race_id == race.id,
            )
            .first()
        )
        if racing_group is None or racing_group.car_number_range_start is None:
            return None

        taken = _taken_car_numbers(db, race.id)
        current = racing_group.car_number_range_start
        limit = racing_group.car_number_range_end
        while current in taken:
            current += 1
        if limit is not None and current > limit:
            return None
        return current

    return None


def create_racer(
    db: Session, racer: schemas.RacerCreate, commit: bool = True
) -> models.Racer:
    """Create a new racer in the database.

    If ``racer.car_number`` is not provided, automatically assigns the next
    free car number when the race uses ``GLOBAL`` or ``PER_GROUP`` numbering
    strategies (#789). When the caller explicitly supplies a car number, that
    number is preserved.

    ``race_id`` must name an existing race (#819). This used to fall back to
    the first race in the database when it named none, and invent a race
    called "Main Event" when there were none at all — so a stale or deleted
    race id produced a *success*, with the racer landed on somebody else's
    roster and nothing anywhere saying so. The same family as
    `_validate_racing_group_membership` (#743/#746/#759/#804): refuse rather
    than guess. Every internal caller — `populate.generate_fake_racers`,
    `write_imported_roster`, the CSV importer — already supplies its own
    explicit, just-created `race_id`, so nothing here depended on the
    fallback; only the `createRacer` mutation's own client-supplied id could
    ever have been stale.
    """
    if racer.race_id is None:
        raise ValueError("Cannot create a racer: no race was specified.")
    race = db.query(models.Race).filter(models.Race.id == racer.race_id).first()
    if race is None:
        raise ValueError(f"Cannot create a racer: race {racer.race_id} does not exist.")

    racer_data = racer.model_dump()
    if "race_id" in racer_data:
        del racer_data["race_id"]

    # A den from a different race must not be accepted just because its id
    # exists somewhere (#804) — see `_validate_racing_group_membership`.
    _validate_racing_group_membership(db, race.id, racer_data.get("racing_group_id"))

    if racer_data.get("car_number") in (None, ""):
        racer_data["car_number"] = next_free_car_number(
            db, race, racer_data.get("racing_group_id")
        )

    db_racer = models.Racer(**racer_data, race_id=race.id)
    db.add(db_racer)
    if commit:
        db.commit()
        db.refresh(db_racer)
    else:
        db.flush()
    return db_racer


def existing_car_number_holders(db: Session, race_id: int) -> dict[int, str]:
    """`{car_number: "First Last"}` for every racer already in this race who
    has one. The I/O half of `domain.roster_import.existing_number_problems`
    (#618) — that rule needs no database, and this is the query that feeds it.

    Ordered by `Racer.id` and kept on first sight (#1021) — `MANUAL`
    numbering allows two racers to share a number, and a plain dict
    comprehension over an unordered query named whichever holder happened
    to be inserted *last*, which could disagree with the in-file rule's own
    "first holder" convention about the very same number and name two
    different racers for one collision. Keeping the first (lowest id) makes
    the two rules agree.
    """
    holders = (
        db.query(models.Racer)
        .filter(models.Racer.race_id == race_id, models.Racer.car_number.isnot(None))
        .order_by(models.Racer.id)
        .all()
    )
    result: dict[int, str] = {}
    for holder in holders:
        if holder.car_number is None:
            continue
        result.setdefault(
            holder.car_number, f"{holder.first_name} {holder.last_name}".strip()
        )
    return result


def existing_racer_names(db: Session, race_id: int) -> dict[str, str]:
    """`{normalized_name: "First Last"}` for every racer already in this
    race (#1021). The I/O half of
    `domain.roster_import.existing_racer_problems` — the name-based sibling
    of `existing_car_number_holders` above, needed because an *unnumbered*
    racer has nothing for that function's own rule to ever compare.

    Ordered by `Racer.id` and kept on first sight, the same reason
    `existing_car_number_holders` is — two racers who happen to share a
    name should still resolve to one, deterministic display name.
    """
    existing = (
        db.query(models.Racer)
        .filter(models.Racer.race_id == race_id)
        .order_by(models.Racer.id)
        .all()
    )
    result: dict[str, str] = {}
    for holder in existing:
        key = roster_import.normalized_name(holder.first_name, holder.last_name)
        if not key:
            continue
        result.setdefault(key, f"{holder.first_name} {holder.last_name}".strip())
    return result


def write_imported_roster(
    db: Session, race_id: int, roster: roster_import.ParsedRoster
) -> int:
    """Write a `ParsedRoster` (#618) into this race's roster.

    The one door every future importer's confirm step writes through —
    `roster_from_tables` (GPRM today, DerbyNet at #661) and anything upstream
    of it stays program-specific; this only knows the shared vocabulary. A
    group already on the roster by name is reused rather than duplicated,
    the same match `import_racers`'s CSV loop already makes; a new one is
    created grey (`#808080`), same as that loop's own auto-created groups,
    since neither import has a colour to offer. Returns the number of racers
    created — late-racer admission and publishing race state are the
    caller's job, once for the whole batch (#343), not once per racer here.
    """
    group_ids: dict[str, int] = {}
    for group in roster.groups:
        existing_group = (
            db.query(models.RacingGroup)
            .filter(
                models.RacingGroup.race_id == race_id,
                models.RacingGroup.name == group.name,
            )
            .first()
        )
        if existing_group is not None:
            group_ids[group.name] = existing_group.id
            continue
        created_group = create_racing_group(
            db,
            schemas.RacingGroupCreate(
                name=group.name, color="#808080", division=group.division
            ),
            race_id,
        )
        group_ids[group.name] = created_group.id

    count = 0
    for imported in roster.racers:
        create_racer(
            db,
            schemas.RacerCreate(
                first_name=imported.first_name,
                last_name=imported.last_name,
                car_number=imported.car_number,
                car_name=imported.car_name,
                car_weight=imported.car_weight,
                car_passed_inspection=imported.passed_inspection,
                racing_group_id=(
                    group_ids.get(imported.group) if imported.group else None
                ),
                excluded_from_standings=imported.excluded_from_standings,
                home_unit=imported.home_unit,
                race_id=race_id,
            ),
        )
        count += 1
    return count


#: The photo fields `update_racer` validates against the racer's own
#: current value rather than unconditionally (#879) — see
#: `_validate_photo_url_change` below. The original pair (#1241) gets the
#: identical treatment for the identical reason: an old racer's stored
#: original predates this validator too, and re-sending it unchanged on
#: every save must not refuse the save.
_PHOTO_URL_FIELDS = (
    "racer_image_url",
    "car_image_url",
    "racer_image_original_url",
    "car_image_original_url",
)


def _validate_photo_url_change(
    db_racer: models.Racer, field: str, new_value: str | None
) -> None:
    """Refuse a *new* photo URL that is not `uploadImage`'s own shape (#746)
    — unless it is exactly the value already on `db_racer` (#879).

    `RacerUpdate` no longer carries a Pydantic validator for
    `racer_image_url`/`car_image_url`, because a field validator only ever
    sees the incoming value and cannot ask what the row already holds.
    `RaceDetails.tsx` seeds its edit form from the stored URL and resends it
    on every save, so a racer whose stored URL predates #746's validator —
    `bulkAssignPhotos` accepted anything before that fix, and a hand-edited
    or LAN-IP-qualified URL is another way one gets there — could not be
    renamed, numbered, or checked in at all: every save re-sent the same old
    URL and was refused for a field nobody was trying to change.

    A value that is not changing is not a new value to validate — checking
    it here, against `db_racer`'s current column, is what a Pydantic
    validator could never do. #746's actual protection is unchanged: a
    client still cannot introduce a URL this app did not produce, because
    that is a value that *is* changing.
    """
    if new_value is None or new_value == getattr(db_racer, field):
        return
    if not is_valid_photo_url(new_value):
        raise ValueError(
            f"{field} must be a path returned by uploadImage, not an external URL"
        )


def update_racer(
    db: Session, racer_id: int, racer_update: schemas.RacerUpdate
) -> models.Racer | None:
    db_racer = db.query(models.Racer).filter(models.Racer.id == racer_id).first()
    if not db_racer:
        return None

    update_data = racer_update.model_dump(exclude_unset=True)
    # A racer's own race never changes here, so it is the scope the new
    # `racing_group_id` (if any) is checked against (#804).
    _validate_racing_group_membership(
        db, db_racer.race_id, update_data.get("racing_group_id")
    )
    for field in _PHOTO_URL_FIELDS:
        if field in update_data:
            _validate_photo_url_change(db_racer, field, update_data[field])
    for key, value in update_data.items():
        setattr(db_racer, key, value)

    db.commit()
    db.refresh(db_racer)
    return db_racer


def bulk_assign_racer_photos(
    db: Session,
    assignments: list[dict],
) -> int:
    """Apply photo URLs to racers in bulk. Returns count of updated racers.

    A `url` that is not the shape `uploadImage` produces is skipped exactly
    like every other malformed entry here (#746) — a nonexistent racer id or
    a missing url already do not count, and a caller-supplied external URL
    is refused for the same reason `RacerUpdate`'s own validator refuses one
    on `updateRacer`: it is rendered on public, unauthenticated audience
    surfaces, and only a path this app's own upload endpoint produced
    belongs there.

    An assigned photo was never cropped through this app — it is a file the
    operator picked off disk for this racer, the same shape as an ordinary
    file-picker upload — so the derived URL is the only thing set; the
    matching original and edit are explicitly nulled (#1241), in case this
    assignment is replacing a photo that *had* crop history. Leaving a stale
    original in place would let a later Rotate / Recrop reopen on a photo
    that has nothing to do with the one just assigned.
    """
    count = 0
    for a in assignments:
        racer_id = a.get("racer_id")
        url = a.get("url")
        photo_type = a.get("photo_type", "racer")
        if not racer_id or not url or not is_valid_photo_url(url):
            continue
        if photo_type == "racer":
            update = schemas.RacerUpdate(
                racer_image_url=url,
                racer_image_original_url=None,
                racer_image_edit=None,
            )
        elif photo_type == "car":
            update = schemas.RacerUpdate(
                car_image_url=url,
                car_image_original_url=None,
                car_image_edit=None,
            )
        else:
            continue
        if update_racer(db, racer_id, update):
            count += 1
    return count


def _vacate_lanes(db: Session, racer_ids: set[int], race_id: int) -> None:
    """Empty every lane in a race that holds one of these racers.

    Called *before* the racers are deleted, which is what lets it read the
    lanes off ``heat_lanes`` (#72 step 4). ``ON DELETE SET NULL`` has already
    nulled ``racer_id`` by the time a post-delete pass runs, so a helper
    reading the table afterwards has nothing left to match on — the two
    predecessors of this function got away with it only by parsing the blob,
    which still named the racer.

    The clause covers the column; this covers the rest. A lane vacated by a
    deletion also loses its time and place — a recorded result belongs to a car
    that is no longer in the race — and the ``lane_results`` blob has to be
    rewritten, since it is still written alongside as a derived column.

    One function rather than the two it replaces: they differed only in which
    heats they selected, and both kinds are in one table since #6.
    """
    heats = db.query(models.Heat).filter(models.Heat.race_id == race_id).all()
    for heat, heat_lanes in zip(heats, lanes_for_heats(db, heats), strict=True):
        modified = False
        for lane in heat_lanes:
            if lane.racer_id in racer_ids:
                lane.racer_id = None
                lane.time = None
                lane.place = None
                modified = True
        if modified:
            set_heat_lanes(heat, heat_lanes)


def delete_racer(db: Session, racer_id: int) -> models.Racer | None:
    db_racer = db.query(models.Racer).filter(models.Racer.id == racer_id).first()
    if db_racer:
        bulk_delete_racers(db, db_racer.race_id, [racer_id])
    return db_racer


def get_heats(
    db: Session, race_id: int, round_id: int | None = None
) -> list[models.Heat]:
    """Get all heats for a specific race, ordered by round and heat number.

    Official heats only — free race heats share the table (#6) and belong to no
    round, so they have no place in a schedule.
    """
    query = models.official_heats(
        db.query(models.Heat).filter(models.Heat.race_id == race_id)
    )
    if round_id:
        return (
            query.filter(models.Heat.round_id == round_id)
            .order_by(models.Heat.heat_number)
            .all()
        )
    return (
        # Explicit `onclause`: `heats` now has two foreign keys into
        # `rounds` (#550's `settles_round_id`, alongside `round_id`), so a
        # bare `.join(models.Round)` can no longer infer which one this
        # join is about.
        query.join(models.Round, models.Heat.round_id == models.Round.id)
        .order_by(models.Round.round_number, models.Heat.heat_number)
        .all()
    )


#: A run-off heat has no `round_id`, so it has no natural position in
#: `(round_number, heat_number)` order. Sorting it after every real heat
#: everywhere it could plausibly land — the round it settles, or the whole
#: race when it settles the overall standings — is what lets it slot into
#: `execution_sort_key`'s scheme without that function knowing run-offs
#: exist: nothing generated ever reaches a heat_number this large.
_RUN_OFF_HEAT_NUMBER = 10_000_000


def heats_in_running_order(db: Session, race_id: int) -> list[models.Heat]:
    """A race's official heats, plus any run-off heats, in the order they are
    meant to be *run*.

    The one door for "which heat is next" (#549): the `currentlyRacing` and
    `onDeck` subscriptions both read through it, so the wall displays cannot
    disagree with each other about where the race is up to. The rule itself
    is `domain.running_order.execution_sort_key` — `(round_number,
    heat_number)` for every race with `master_running_order` off, and the
    interleaved `heat_number` sequence (championship rounds after every
    general round) once it is on.

    Not a change to :func:`get_heats`, deliberately: `applyMasterRunningOrder`
    (`apply_master_running_order`, which calls `get_heats` directly) and
    `services/stats.py` (via the same `official_heats` filter `get_heats`
    wraps) still read heats in round-then-heat order, the shape a *schedule*
    has. The heat sheet also reads through `get_heats`, but is no longer one
    of these schedule-only readers (#890, #907): it prepends its own flat
    section, sorted client-side with `runningOrder.ts`'s mirror of
    `execution_sort_key`, so what is printed matches what
    `currentlyRacing`/`onDeck` show without this function growing a third
    caller.

    A run-off heat (#550) is included here — not through
    `models.official_heats`, which excludes it along with every other
    non-`OFFICIAL` kind, but by name — because the audience is meant to see
    it: `onDeck`/`currentlyRacing` are what tell the wall displays a run-off
    is what is happening right now. It sorts immediately after every heat of
    the round it settles, via the sentinel above; `heat.round` is `None` for
    it, so it cannot use `heat.round.round_number` the way an official heat's
    key does below.

    A run-off settling the race's *overall* standings (`settles_round_id is
    None`) is sorted right after the last general round instead — never
    after every round (#1018). It decides who is *in* a championship field
    drawn from those standings, so it has to run before that field does; a
    run-off is one lane assignment away from being unrunnable if it lands
    after the very round whose field it is meant to settle.
    """
    race = db.query(models.Race).filter(models.Race.id == race_id).first()
    master = bool(race is not None and race.master_running_order)
    heats = models.scheduled_or_run_off_heats(
        db.query(models.Heat).filter(models.Heat.race_id == race_id)
    ).all()
    last_general_round_number: int | None = None

    def _last_general_round_number() -> int:
        nonlocal last_general_round_number
        if last_general_round_number is None:
            last_general_round_number = (
                db.query(func.max(models.Round.round_number))
                .filter(
                    models.Round.race_id == race_id,
                    models.Round.advancement_source.is_(None),
                )
                .scalar()
                or 0
            )
        return last_general_round_number

    def _key(heat: models.Heat) -> tuple[int, int, int]:
        if heat.kind == models.HeatKind.RUN_OFF:
            settles = heat.settles_round
            return running_order.execution_sort_key(
                round_number=settles.round_number
                if settles
                else _last_general_round_number(),
                heat_number=_RUN_OFF_HEAT_NUMBER + heat.id,
                is_championship=(settles.advancement_source is not None)
                if settles
                else False,
                master_order=master,
            )
        round_obj = heat.round
        assert round_obj is not None  # official heats always belong to a round (#6)
        return running_order.execution_sort_key(
            round_number=round_obj.round_number,
            heat_number=heat.heat_number,
            is_championship=round_obj.advancement_source is not None,
            master_order=master,
        )

    return sorted(heats, key=_key)


def get_rounds(db: Session, race_id: int) -> list[models.Round]:
    """Get all rounds for a specific race, ordered by round number."""
    return (
        db.query(models.Round)
        .filter(models.Round.race_id == race_id)
        .order_by(models.Round.round_number)
        .all()
    )


def default_general_round_name(db: Session, race: models.Race) -> str:
    """The default title for a general round — not elimination, not balanced
    (#533).

    Derived from the resolved terminology at *creation* time: "All " plus the
    organization's own singular word, layered race-over-organization-over-the
    built-in Scouting words exactly as `Race.terminology` resolves it for
    display elsewhere. A default install's organization word is "Pack", so
    this reads exactly "All Pack" — unchanged from the literal it replaces,
    and what every existing row, the functional suite and the doc screenshots
    already assume.

    `Round.name` stays a plain stored column: an operator's rename must
    survive, so this only supplies what goes in it when nobody typed one.
    Renaming the vocabulary afterwards does not retitle a round already
    created — weaker than the standings/awards/track-records "computed on
    every read" rule, and deliberately so: a round's name is something a
    person types over, not a number that has to keep agreeing with a
    correction made after the fact.
    """
    organization = get_organization(db, race.organization_id)
    resolved = terminology.resolve_terminology(
        organization=terminology.overrides_from_row(organization)
        if organization is not None
        else None,
        race=terminology.overrides_from_row(race),
    )
    return f"All {resolved.organization_singular}"


def validate_advancement_source(
    db: Session,
    race_id: int,
    advancement_source: str | None,
) -> None:
    """Validate that an advancement source is permitted for the given race.

    Allowed values:
    - ``None`` (for general rounds)
    - ``"ALL"``
    - ``"EACH_GROUP"``
    - ``"ROUND:<id>"`` where ``<id>`` is an integer ID of a round that exists
      in this race (``race_id``).

    Raises ``ValueError`` if the source is invalid or references a round
    outside of this race.
    """
    if advancement_source is None:
        return
    if advancement_source in (advancement.ALL, advancement.EACH_GROUP):
        return
    if advancement.is_round_scoped(advancement_source):
        round_id = advancement.round_id_in(advancement_source)
        if round_id is not None and round_id > 0:
            round_obj = (
                db.query(models.Round.id)
                .filter(
                    models.Round.id == round_id,
                    models.Round.race_id == race_id,
                )
                .first()
            )
            if round_obj is not None:
                return
            raise ValueError(
                f"Invalid advancement source: round {round_id} "
                "does not exist in this race."
            )
    raise ValueError(
        f"Invalid advancement source: {advancement_source!r}. "
        "Allowed sources are 'ALL', 'EACH_GROUP', or 'ROUND:<id>' "
        "for a round in this race."
    )


def resolve_championship_source_for_race(
    db: Session,
    race_id: int,
    requested_source: str,
) -> str:
    """`createRound`'s own door onto
    :func:`backend.domain.advancement.resolve_championship_source`
    (#1054) — the other one is `createRoundWizard`'s per-round loop in
    `api/schema.py`, which already has `elimination_round_id` and
    `previous_champ_round_id` sitting in local variables from the rounds it
    just created in this same call, and so calls the domain function
    directly rather than through this wrapper.

    `createRound` creates one round at a time, potentially long after the
    race's general round (or an earlier championship round) was created in
    a call of its own, so this is the I/O half: read the race's *existing*
    rounds and work out the same two ids the wizard already has to hand.

    "The" elimination round is only named when it is the race's *only*
    general round — a second, non-elimination general round (a `GENERAL`
    round added alongside one built for an elimination format, say) already feeds
    the aggregate standings, so `"ALL"`/`"EACH_GROUP"` has real candidates
    and nothing here should rewrite it.
    """
    rounds = get_rounds(db, race_id)
    general_rounds = [r for r in rounds if r.advancement_source is None]
    elimination_round_id = (
        general_rounds[0].id
        if len(general_rounds) == 1
        and general_rounds[0].scheduling_strategy
        == models.SchedulingStrategy.ELIMINATION
        else None
    )
    championship_rounds = [r for r in rounds if r.advancement_source is not None]
    previous_championship_round_id = (
        max(championship_rounds, key=lambda r: r.round_number).id
        if championship_rounds
        else None
    )
    return advancement.resolve_championship_source(
        requested_source,
        elimination_round_id=elimination_round_id,
        previous_championship_round_id=previous_championship_round_id,
    )


def create_round(
    db: Session,
    race_id: int,
    round_number: int,
    scheduling_strategy: models.SchedulingStrategy = models.SchedulingStrategy.GENERAL,
    name: str | None = None,
    advancement_source: str | None = None,
    advancement_num_racers: int | None = None,
    racing_group_id: int | None = None,
    advancement_from_bottom: bool = False,
    elimination_losses: int | None = None,
    balanced_phases: int | None = None,
    runs_per_lane: int | None = 1,
    algorithm: models.SchedulingAlgorithm | str | None = None,
) -> models.Round:
    """Create a new round for a race.

    ``runs_per_lane`` is stored on the row (#1088) so a round plan copied
    from this race later can answer "how many runs" without also knowing
    the field size the heat count was generated against. It has no effect
    on heat generation itself — the caller still passes its own ``runs`` to
    `generate_heats_for_round` — this is a record of the answer, not a
    second source of truth for it.

    ``algorithm`` (#1090) is stored the same way and for the same reason:
    it decides nothing here, `generate_heats_for_round` reads it off the
    row it is about to schedule for. ``None`` is stored as ``None`` rather
    than resolved to `PPC` up front — see `Round.algorithm`'s own
    docstring for why a null column, not a `PPC` default value, is what
    means "every round from before this existed."
    """
    validate_advancement_source(db, race_id, advancement_source)
    round_obj = models.Round(
        race_id=race_id,
        round_number=round_number,
        scheduling_strategy=scheduling_strategy,
        name=name,
        advancement_source=advancement_source,
        advancement_num_racers=advancement_num_racers,
        racing_group_id=racing_group_id,
        advancement_from_bottom=advancement_from_bottom,
        elimination_losses=elimination_losses,
        balanced_phases=balanced_phases,
        runs_per_lane=runs_per_lane,
        algorithm=models.SchedulingAlgorithm(algorithm) if algorithm else None,
    )
    db.add(round_obj)
    db.commit()
    db.refresh(round_obj)
    return round_obj


def create_general_round(
    db: Session,
    race: models.Race,
    round_number: int,
    scheduling_strategy: models.SchedulingStrategy,
    general_type: str,
    name: str | None = None,
    runs_per_lane: int = 1,
    elimination_losses: int | None = None,
    balanced_phases: int | None = None,
    algorithm: models.SchedulingAlgorithm | str | None = None,
) -> list[models.Round]:
    """Create a race's qualifying (general) round(s) and generate their heats.

    ``algorithm`` (#1090) is passed straight through to `create_round` for
    every round this builds — one for ``"ALL"``, one per non-empty racing
    group for ``"EACH_GROUP"`` — so an "each den races its own rotation"
    choice applies uniformly across the split the same way `runs_per_lane`
    already does. ``None`` means `PPC`, resolved by `round_algorithm` at
    schedule time rather than here.

    ``general_type`` is ``"ALL"`` (one round, the whole field) or
    ``"EACH_GROUP"`` (one round per racing group that has a checked-in racer
    in it — the empty ones are skipped so the numbering stays gapless) — the
    same "By {group}" **Format** `RoundConfigModal` and the Round Wizard's
    step 1 both offer (#943, #947).

    This is the one copy of "one round per group" ([#1013](https://github.com/dknowles2/trusty-track/issues/1013),
    [#1025](https://github.com/dknowles2/trusty-track/issues/1025)):
    `create_round_wizard` had this loop from the start and `createRound` (the
    Add Round dialog's mutation) never did, so choosing "By {group}" from
    that dialog silently built one mixed "All {org}" round instead of one per
    group — the #48 shape, a rule reaching only one of its two call sites.
    Both now call this rather than each keeping its own copy free to
    disagree.

    Every round created here is committed the moment `create_round` makes
    it, before its heats exist — so a failure generating heats for the
    *second* den's round, say, would otherwise leave the first den's round
    (heats and all) orphaned with nothing above this function ever seeing
    its id to roll back. Rather than lean on every caller to unwind that —
    the #48 shape again — **this function rolls itself back**: on any
    failure it deletes every round it created in this call, in reverse
    order (#249), and re-raises, so a caller either gets the whole batch or
    none of it. A caller folding this into a *larger* batch of its own (the
    wizard's general round plus championship rounds, say) still needs to
    roll the rest of that batch back on a failure elsewhere, but never has
    to clean up after this function specifically.

    ``name`` only applies to the ``"ALL"`` case (falling back to
    `default_general_round_name` when absent, exactly as before this was
    extracted); an ``"EACH_GROUP"`` round is always named after its own
    racing group, matching the wizard, which has never offered a name field
    for the general round in step 1.
    """
    rounds: list[models.Round] = []
    try:
        if general_type == "EACH_GROUP":
            next_round_number = round_number
            for racing_group in get_racing_groups(db, race.id):
                # Checked-in only, matching `_participant_ids_for_round`'s
                # own filter for an "ALL" round (`Racer.car_passed_inspection`)
                # — check-in is the eligibility gate everywhere else a
                # schedule is built (CLAUDE.md's "A racer who arrives after
                # the racing has started"), and a den with racers on the
                # roster but none yet inspected is exactly the "empty" case
                # this skips, not a den ready to race. Ordered because the
                # PPC shuffle downstream may be seeded (`demo_seed`), the
                # same reason `_participant_ids_for_round`'s own query is.
                racers = (
                    db.query(models.Racer)
                    .filter(
                        models.Racer.racing_group_id == racing_group.id,
                        models.Racer.car_passed_inspection,
                    )
                    .order_by(models.Racer.id)
                    .all()
                )
                if not racers:
                    continue
                round_obj = create_round(
                    db,
                    race.id,
                    next_round_number,
                    scheduling_strategy,
                    racing_group.name,
                    racing_group_id=racing_group.id,
                    elimination_losses=elimination_losses,
                    balanced_phases=balanced_phases,
                    runs_per_lane=runs_per_lane,
                    algorithm=algorithm,
                )
                rounds.append(round_obj)
                generate_heats_for_round(
                    db,
                    round_obj.id,
                    racer_ids=[r.id for r in racers],
                    clear_existing=True,
                    runs=runs_per_lane,
                )
                next_round_number += 1
            return rounds

        round_obj = create_round(
            db,
            race.id,
            round_number,
            scheduling_strategy,
            name or default_general_round_name(db, race),
            elimination_losses=elimination_losses,
            balanced_phases=balanced_phases,
            runs_per_lane=runs_per_lane,
            algorithm=algorithm,
        )
        rounds.append(round_obj)
        generate_heats_for_round(
            db,
            round_obj.id,
            clear_existing=True,
            runs=runs_per_lane,
        )
        return rounds
    except ValueError:
        for r in reversed(rounds):
            delete_round(db, r.id)
        raise


def create_rounds_from_plan(
    db: Session,
    race: models.Race,
    plan: schemas.WizardConfigurationCreate,
    *,
    tolerate_empty_roster: bool = False,
) -> tuple[list[models.Round], dict[int, int]]:
    """Build a race's rounds from a round wizard's answer (#1088).

    This is `createRoundWizard`'s own body, factored out so `create_race`'s
    copy step (`RaceCreate.round_plan`) can build a copied plan's rounds in
    the same transaction as the race and its racing groups, rather than
    this rule reaching only the mutation it was first written for
    (CLAUDE.md's #48). `create_round_wizard` is now a thin wrapper: fetch
    the race, refuse if rounds already exist, call this (with
    `tolerate_empty_roster` left at its default `False`), then seed
    championship awards for its own last round — its behaviour is
    unchanged, and its own tests (`test_wizard_errors.py`'s among them,
    which pins the exact "Not enough racers" refusal for a general round
    with too few checked-in racers) are the proof.

    `tolerate_empty_roster` is `create_race`'s own opt-in: a plan copied at
    race-creation time has no roster yet at all, and *should not* be
    refused for that — see the general-round branch below for what changes
    when it is set.

    Validated up front, before anything is created — the same reasoning
    `createRoundWizard` always gave this: a bad value partway through would
    need the same rollback as a scheduling failure, for a check that costs
    nothing to do first (#321). Past that, this rolls itself back on its
    own failure, the same shape `create_general_round` documents on
    itself: on any `ValueError` it deletes every round *it* created, in
    reverse order (#249), and re-raises, so a caller either gets the whole
    batch or none of it.

    Deliberately does not seed championship awards and does not commit
    anything beyond what `create_round`/`create_general_round` already do
    internally — a caller building a race in the same transaction decides
    when its own awards and seeding happen. `create_race` seeds only
    *after* its own copied awards are written, so `seed_championship_
    awards`'s presence guard sees them first and skips — see that
    function's docstring for why a copy bringing its own `ROUND:` awards
    must never end up with a second, default set alongside them.

    Returns the created rounds, and a ``{old round id: new round id}`` map
    built from whichever championship rounds in ``plan`` carry a
    ``source_round_id`` — `create_race`'s way of re-pointing a copied
    ``ROUND:<id>`` award at its own round (see `domain.round_plan.
    ChampionshipRoundPlan`). Empty for a plan with no such ids, which is
    every plan `create_round_wizard` itself ever builds — the wizard has no
    previous race to remap awards from.
    """
    race_id = race.id
    general_cfg = plan.general_round
    champ_cfgs = plan.championship_rounds

    if general_cfg.runs_per_lane < 1:
        raise ValueError("A round needs at least one run per lane.")
    for champ_cfg in champ_cfgs:
        if champ_cfg.runs_per_lane < 1:
            raise ValueError("A round needs at least one run per lane.")
        if champ_cfg.num_top_racers < 1:
            raise ValueError("At least 1 racer must advance to a championship round.")
        if champ_cfg.source != "PREVIOUS":
            validate_advancement_source(db, race_id, champ_cfg.source)

    gen_strategy = general_cfg.scheduling_strategy
    is_gen_elimination = gen_strategy in (
        models.SchedulingStrategy.ELIMINATION,
        "ELIMINATION",
    )
    is_gen_balanced = gen_strategy in (models.SchedulingStrategy.BALANCED, "BALANCED")
    if (is_gen_elimination or is_gen_balanced) and len(
        usable_lanes_for_race(db, race_id)
    ) < 2:
        raise ValueError(
            "An elimination or balanced round requires at least two usable lanes."
        )
    if (
        is_gen_elimination
        and general_cfg.elimination_losses is not None
        and general_cfg.elimination_losses < 1
    ):
        raise ValueError("A car must be allowed at least one loss.")
    if (
        is_gen_balanced
        and general_cfg.balanced_phases is not None
        and general_cfg.balanced_phases < 1
    ):
        raise ValueError("A round needs at least one phase.")

    created_rounds: list[models.Round] = []
    round_map: dict[int, int] = {}
    current_round_number = 1

    try:
        gen_strat = (
            models.SchedulingStrategy(general_cfg.scheduling_strategy)
            if general_cfg.scheduling_strategy
            else models.SchedulingStrategy.GENERAL
        )
        gen_losses = general_cfg.elimination_losses or 3 if is_gen_elimination else None
        gen_phases = (
            general_cfg.balanced_phases or lane_count_for_race(db, race_id)
            if is_gen_balanced
            else None
        )
        general_round_name = (
            "Elimination Round"
            if is_gen_elimination
            else "Balanced Round"
            if is_gen_balanced
            else default_general_round_name(db, race)
        )
        is_general = gen_strat == models.SchedulingStrategy.GENERAL
        general_round_type = general_cfg.type if is_general else "ALL"

        # A plan copied at race-creation time (#1088, `tolerate_empty_
        # roster`) has no roster yet — `create_general_round`'s "ALL" path
        # calls `generate_heats_for_round` with neither placeholders nor an
        # explicit racer list, so it reads the checked-in roster directly
        # and refuses below two, the same "at least two" rule `createRound`
        # enforces for an ordinary race with nobody registered.
        # `createRoundWizard` keeps that refusal exactly — it is run by
        # hand once there is a roster to schedule, and `test_wizard_errors.
        # py` pins the message — but it is wrong for a copy, where the
        # round's own settings (style, runs per lane, losses/phases) are
        # the entire point. There, the round is created anyway, with no
        # heats yet; the operator's ordinary "Regenerate" action
        # (`regenerateRound`) builds them the moment the roster does exist
        # — the same button that already recovers a round from a lane
        # outage or an edited field, so nothing new is asked of the
        # operator, only that this one round starts empty rather than
        # never existing. (`"EACH_GROUP"` needs no equivalent either way:
        # `create_general_round`'s own loop already skips a group with no
        # checked-in racer, silently building whichever groups do have
        # one.)
        build_general_round_without_heats = (
            tolerate_empty_roster
            and general_round_type == "ALL"
            and (
                db.query(models.Racer)
                .filter(
                    models.Racer.race_id == race_id,
                    models.Racer.car_passed_inspection,
                )
                .count()
                < 2
            )
        )
        if build_general_round_without_heats:
            general_rounds = [
                create_round(
                    db,
                    race_id,
                    current_round_number,
                    gen_strat,
                    general_round_name,
                    elimination_losses=gen_losses,
                    balanced_phases=gen_phases,
                    runs_per_lane=general_cfg.runs_per_lane,
                    algorithm=general_cfg.algorithm,
                )
            ]
        else:
            general_rounds = create_general_round(
                db,
                race,
                current_round_number,
                gen_strat,
                general_round_type,
                name=general_round_name,
                runs_per_lane=general_cfg.runs_per_lane,
                elimination_losses=gen_losses,
                balanced_phases=gen_phases,
                algorithm=general_cfg.algorithm,
            )
        created_rounds.extend(general_rounds)
        current_round_number += len(general_rounds)

        # Elimination heats never feed the aggregate standings
        # (CLAUDE.md's "Ladderless elimination"), so a championship round
        # whose source is "ALL" or "EACH_GROUP" would draw from an empty
        # field forever when the qualifier was elimination (#1012).
        # `general_round_type` is forced to "ALL" for any non-`GENERAL` style
        # above, so this is exactly one round when it applies.
        elimination_round_id = (
            general_rounds[0].id if is_gen_elimination and general_rounds else None
        )

        previous_champ_round_id = None
        for champ_cfg in champ_cfgs:
            adv_source = champ_cfg.source
            if adv_source == "PREVIOUS":
                if previous_champ_round_id:
                    adv_source = f"ROUND:{previous_champ_round_id}"
                elif elimination_round_id is not None:
                    adv_source = f"ROUND:{elimination_round_id}"
                else:
                    # Fallback to ALL if no previous championship round exists.
                    adv_source = "ALL"
            else:
                # A championship round chains to the elimination round's own
                # survival ranking, or to an earlier championship round
                # already chained to it, rather than to a standings view
                # elimination heats never feed (#1012, #1054) — the same
                # rule `createRound`'s own championship branch shares
                # through `resolve_championship_source_for_race` rather
                # than a second, unwired copy of it (CLAUDE.md's #48).
                adv_source = advancement.resolve_championship_source(
                    adv_source,
                    elimination_round_id=elimination_round_id,
                    previous_championship_round_id=previous_champ_round_id,
                )

            round_obj = create_round(
                db,
                race_id,
                current_round_number,
                models.SchedulingStrategy.GENERAL,
                champ_cfg.name,
                advancement_source=adv_source,
                advancement_num_racers=champ_cfg.num_top_racers,
                advancement_from_bottom=champ_cfg.advancement_from_bottom,
                runs_per_lane=champ_cfg.runs_per_lane,
            )
            db.flush()  # Ensure the round ID is generated.
            if champ_cfg.source_round_id is not None:
                round_map[champ_cfg.source_round_id] = round_obj.id
            previous_champ_round_id = round_obj.id
            created_rounds.append(round_obj)

            # As many runs as asked for, exactly as the general round above
            # does (#143). One call: `runs` is a parameter now, and the
            # rebuild paths preserve it from the heats (#230).
            generate_heats_for_round(
                db,
                round_obj.id,
                num_placeholders=round_field_size(db, round_obj),
                clear_existing=True,
                runs=champ_cfg.runs_per_lane,
            )
            current_round_number += 1
    except ValueError:
        # Reverse creation order: the general round cannot be deleted while
        # championship rounds still exist, so a forward rollback raised out
        # of the rollback and left the half-made rounds committed — and
        # every later wizard run refused (#249).
        for r in reversed(created_rounds):
            delete_round(db, r.id)
        raise

    return created_rounds, round_map


def delete_round(db: Session, round_id: int) -> bool:
    """Delete a round and all its heats. Only if no heats have results."""
    round_obj = db.query(models.Round).filter(models.Round.id == round_id).first()
    if round_obj:
        for heat_lanes in lanes_for_heats(db, round_obj.heats):
            if lanes.has_results(heat_lanes):
                raise ValueError("Cannot delete round: it has heats with results.")

        # Rule 2: Cannot delete general round if championship rounds are scheduled
        if not round_obj.advancement_source:
            champ_rounds = (
                db.query(models.Round)
                .filter(
                    models.Round.race_id == round_obj.race_id,
                    models.Round.advancement_source.is_not(None),
                    models.Round.advancement_source != "",
                )
                .first()
            )
            if champ_rounds:
                raise ValueError("Cannot delete round: championship rounds scheduled.")

        # Before the heats go: a stored clip's file (#177 stage 2) has to be
        # collected while its `HeatReplay` row can still be queried — `ON
        # DELETE CASCADE` (via `Round.heats`' ORM cascade, then the schema's
        # own FK) removes those rows at the same moment the heats do, and
        # SQLite cannot also delete a file for us. See
        # `services.replays.discard_rows_for_deleted_heats`.
        from backend.services import replays as replays_service

        replays_service.discard_rows_for_deleted_heats(
            db, [h.id for h in round_obj.heats]
        )

        db.delete(round_obj)
        db.commit()
        return True
    return False


def delete_heat(db: Session, heat_id: int) -> bool:
    """Delete a heat. Only if it hasn't been run (#750).

    A heat that has been recorded, has results, or is finished (e.g. all lanes
    skipped) cannot be deleted.

    When master running order is enabled on the race, remaining heat numbers are
    left untouched so the interleaved schedule across rounds is preserved.
    Otherwise, remaining pending heats **in the same round** are renumbered
    sequentially via :func:`_write_heat_numbers`, leaving recorded heat
    numbers unchanged.

    A heat with no round — ``FREE`` or ``RUN_OFF`` — is never renumbered here,
    for two reasons. First, ``round_id`` is ``None`` for both, and comparing a
    column to ``None`` compiles to ``IS NULL``: a query meant to mean "this
    heat's round" would instead match every round-less heat of every race the
    install has ever run (#878). Second, and independent of that: a
    round-less heat's number is only a label — :func:`_next_free_heat_number`
    and :func:`_next_run_off_heat_number` hand out ``max + 1`` and never
    compact it — so there is no round for the renumbering to keep 1..N over,
    the same reasoning :func:`delete_free_race_heat` and
    :func:`delete_run_off_heat` already follow. This function reaches such a
    heat only via the generic ``deleteHeat`` mutation, whose resolver takes no
    ``kind``; the dedicated ``deleteFreeRaceHeat``/``deleteRunOffHeat``
    mutations go through those two functions directly.
    """
    heat = db.query(models.Heat).filter(models.Heat.id == heat_id).first()
    if heat:
        hl = heat_lanes_of(db, heat)
        if (
            heat.recorded_at is not None
            or lanes.has_results(hl)
            or lanes.is_finished(hl)
        ):
            raise ValueError("Cannot delete heat: it has results.")

        round_obj = heat.round
        master_running_order = bool(
            round_obj and round_obj.race and round_obj.race.master_running_order
        )
        round_id = heat.round_id

        # Before the heat goes: see `delete_round`'s identical call, just
        # above, for why this has to happen here rather than being left to
        # `ON DELETE CASCADE` alone.
        from backend.services import replays as replays_service

        replays_service.discard_rows_for_deleted_heats(db, [heat.id])

        db.delete(heat)
        db.flush()

        if round_id is None or master_running_order:
            db.commit()
            return True

        # Renumber only pending heats in the same round, leaving recorded heats alone
        remaining_heats = (
            db.query(models.Heat)
            .filter(models.Heat.round_id == round_id)
            .order_by(models.Heat.heat_number)
            .all()
        )
        update_map: dict[int, int] = {}
        used_numbers = {
            h.heat_number for h in remaining_heats if h.recorded_at is not None
        }
        next_num = 1
        for h in remaining_heats:
            if h.recorded_at is None:
                while next_num in used_numbers:
                    next_num += 1
                if h.heat_number != next_num:
                    update_map[h.id] = next_num
                used_numbers.add(next_num)
                next_num += 1

        if update_map:
            _write_heat_numbers(db, update_map)
        else:
            db.commit()

        return True
    return False


def delete_free_race_heat(db: Session, heat_id: int) -> bool:
    """Delete a free race heat. Only if it hasn't been run."""
    heat = get_free_race_heat(db, heat_id)
    if heat:
        if lanes.has_results(heat_lanes_of(db, heat)):
            raise ValueError("Cannot delete free race heat: it has results.")

        # See `delete_round`'s identical call for why.
        from backend.services import replays as replays_service

        replays_service.discard_rows_for_deleted_heats(db, [heat.id])

        db.delete(heat)
        db.commit()
        return True
    return False


def _schedule_rng(
    db: Session, race_id: int, round_id: int, run: int = 0
) -> random.Random | None:
    """Where the shuffle comes from — ordinarily nowhere, so PPC makes its own.

    `domain.scheduling` takes an injectable generator and stays pure; reading
    the environment is I/O and belongs here. The key is the race's *name* and
    the round's number rather than their ids, which depend on how much was
    created before them. See `backend.demo_seed`.

    ``run`` distinguishes the runs of a multi-run round; without it a seeded
    two-run final would schedule the identical heats twice. Zero adds nothing
    to the key, so single-run rounds — every documentation screenshot — keep
    the schedules they already have.
    """
    race = db.query(models.Race).filter(models.Race.id == race_id).first()
    round_obj = db.query(models.Round).filter(models.Round.id == round_id).first()
    name = race.name if race else race_id
    number = round_obj.round_number if round_obj else round_id
    suffix = f":{run}" if run else ""
    return demo_seed.rng(f"schedule:{name}:{number}{suffix}")


def round_algorithm(round_obj: models.Round) -> str:
    """The scheduling algorithm a `GENERAL`-format round schedules with.

    `Round.algorithm` is nullable and null means `PPC` (#1090) — every round
    created before the column existed, and the default for a new one that
    does not ask for anything else. The one place that resolves the default,
    so a caller never compares `round_obj.algorithm` to `None` itself; enums
    cross the domain boundary as plain strings (CLAUDE.md), which is the
    shape `domain.schedulers.SCHEDULERS` is keyed on.
    """
    return (round_obj.algorithm or models.SchedulingAlgorithm.PPC).value


def _generate_scheduled_heats(
    db: Session,
    race_id: int,
    round_id: int,
    algorithm: str,
    p_ids: list[int],
    usable_lanes: Sequence[int],
    start_heat_num: int = 1,
    run: int = 0,
) -> list[models.Heat]:
    """Persist a schedule for the given racers, built by ``algorithm``.

    The algorithm itself lives in :mod:`backend.domain.schedulers` (a
    registry keyed on `models.SchedulingAlgorithm`'s string values,
    :func:`round_algorithm` above resolves a round's own choice into); this
    is only the part that turns heat plans into rows, unchanged from when it
    only ever called PPC.

    ``usable_lanes`` is which lanes, not how many (#171). ``run`` is which run
    of a multi-run round this is — it only varies the seeded shuffle.
    """
    scheduler = SCHEDULERS[algorithm]
    plans = scheduler.generate(
        p_ids,
        usable_lanes,
        start_heat_number=start_heat_num,
        rng=_schedule_rng(db, race_id, round_id, run=run),
    )

    generated_heats: list[models.Heat] = []
    for plan in plans:
        # `plan.assignments`, never `enumerate(plan.lanes)`: the position of a
        # racer in the schedule is not their lane number once a lane is out of
        # service, and pairing them by index writes lane 4's racer into lane 3.
        lane_assignment = [
            lanes.from_participant(lane_number, participant_id)
            for lane_number, participant_id in plan.assignments
        ]
        heat = models.Heat(
            race_id=race_id,
            round_id=round_id,
            heat_number=plan.heat_number,
        )
        set_heat_lanes(heat, lane_assignment)
        db.add(heat)
        generated_heats.append(heat)
    return generated_heats


def _generate_ppc(
    db: Session,
    race_id: int,
    round_id: int,
    p_ids: list[int],
    usable_lanes: Sequence[int],
    start_heat_num: int = 1,
    run: int = 0,
) -> list[models.Heat]:
    """Persist a PPC schedule for the given racers.

    Kept as a thin, always-PPC wrapper around
    :func:`_generate_scheduled_heats` — `test_schedules.py` calls this
    directly to test PPC generation without a round whose own `algorithm`
    has to be set up first. `generate_heats_for_round` itself no longer
    calls this; it calls `_generate_scheduled_heats` with whichever
    algorithm the round names, PPC included.
    """
    return _generate_scheduled_heats(
        db,
        race_id,
        round_id,
        models.SchedulingAlgorithm.PPC.value,
        p_ids,
        usable_lanes,
        start_heat_num=start_heat_num,
        run=run,
    )


def _write_elimination_wave(
    db: Session,
    round_obj: models.Round,
    wave: list[list[int]],
    usable_lanes: Sequence[int],
    start_heat_num: int,
) -> list[models.Heat]:
    """Persist one wave of an elimination round as heat rows."""
    heats: list[models.Heat] = []
    for offset, group in enumerate(wave):
        heat = models.Heat(
            race_id=round_obj.race_id,
            round_id=round_obj.id,
            heat_number=start_heat_num + offset,
        )
        set_heat_lanes(
            heat,
            [
                lanes.Lane(
                    lane=usable_lanes[position % len(usable_lanes)],
                    racer_id=racer_id,
                )
                for position, racer_id in enumerate(group)
            ],
        )
        db.add(heat)
        heats.append(heat)
    return heats


def extend_elimination_round(db: Session, round_id: int) -> list[models.Heat]:
    """Grow an elimination round by one wave, if its schedule has run out.

    Called from the recorded-result cascade, the same as advancement — and
    like advancement since #248, it asks about the state of the round *now*:
    losses are recomputed from every finished heat, so a corrected earlier
    result simply changes who the next wave holds. Nothing happens while any
    scheduled heat is still to be run, so an armed heat is never disturbed
    (#50) — waves are append-only.

    A racer who is no longer checked in is left out of the next wave, the
    same rule as advancement (#228): their recorded losses stand, but a lane
    in a heat yet to run never goes to a car that has left the building.
    """
    round_obj = db.query(models.Round).filter(models.Round.id == round_id).first()
    if (
        not round_obj
        or round_obj.scheduling_strategy != models.SchedulingStrategy.ELIMINATION
    ):
        return []

    heats = (
        db.query(models.Heat)
        .filter(models.Heat.round_id == round_id)
        .order_by(models.Heat.heat_number)
        .all()
    )
    if not heats:
        return []
    heat_lanes = lanes_for_heats(db, heats)
    if not all(
        lanes.is_finished(hl)
        for hl in heat_lanes
        if any(lane.racer_id is not None for lane in hl)
    ):
        return []

    losses = elimination.losses_by_racer(heat_lanes)
    threshold = round_obj.elimination_losses or 1
    eligible = set(eligible_racer_ids(db, round_obj.race_id, round_obj.racing_group_id))
    losses = {r: c for r, c in losses.items() if r in eligible}
    if not elimination.is_decided(losses, threshold):
        # A latecomer joins the next wave at zero losses (#172's rule, in
        # this format's own terms) — but never a race that is already won:
        # checking in after the final heat must not restart it.
        for racer_id in eligible:
            losses.setdefault(racer_id, 0)

    usable = usable_lanes_for_race(db, round_obj.race_id)
    if len(usable) < 2:
        return []
    # `run` keys the seeded shuffle to the wave, so regenerating wave three
    # alone draws the same heats wave three drew beside the others.
    wave = elimination.next_wave(
        losses,
        threshold,
        len(usable),
        rng=_schedule_rng(db, round_obj.race_id, round_id, run=len(heats)),
    )
    if not wave:
        return []

    start = max(heat.heat_number for heat in heats) + 1
    new_heats = _write_elimination_wave(db, round_obj, wave, usable, start)
    db.commit()
    return new_heats


def _write_assignments(
    db: Session,
    round_obj: models.Round,
    phase: list[list[tuple[int, int]]],
    start_heat_num: int,
) -> list[models.Heat]:
    """Persist one phase of explicit ``(lane, racer)`` assignments."""
    heats: list[models.Heat] = []
    for offset, assignment in enumerate(phase):
        heat = models.Heat(
            race_id=round_obj.race_id,
            round_id=round_obj.id,
            heat_number=start_heat_num + offset,
        )
        set_heat_lanes(
            heat,
            [
                lanes.Lane(lane=lane_number, racer_id=racer_id)
                for lane_number, racer_id in assignment
            ],
        )
        db.add(heat)
        heats.append(heat)
    return heats


def extend_balanced_round(db: Session, round_id: int) -> list[models.Heat]:
    """Grow a balanced round by one phase, if its schedule has run out.

    The same cascade seam as `extend_elimination_round`, and the same
    state-not-event reasoning (#248): the next phase's matchmaking is drawn
    from the records as they stand, so a corrected result changes who races
    whom next rather than stranding anything. Phases are append-only (#50).

    A latecomer is fielded in the next phase — at the bottom of the order,
    since an unknown record is not a leading one — and their arrival marks
    the round ``disrupted`` (#172): they have raced fewer heats than
    everyone else, which a POINTS sum mistakes for a better score. The round
    stops growing once anyone has raced ``Round.balanced_phases`` phases.
    """
    round_obj = db.query(models.Round).filter(models.Round.id == round_id).first()
    if (
        not round_obj
        or round_obj.scheduling_strategy != models.SchedulingStrategy.BALANCED
    ):
        return []

    heats = (
        db.query(models.Heat)
        .filter(models.Heat.round_id == round_id)
        .order_by(models.Heat.heat_number)
        .all()
    )
    if not heats:
        return []
    heat_lanes = lanes_for_heats(db, heats)
    if not all(
        lanes.is_finished(hl)
        for hl in heat_lanes
        if any(lane.racer_id is not None for lane in hl)
    ):
        return []

    usable = usable_lanes_for_race(db, round_obj.race_id)
    if len(usable) < 2:
        return []
    target = round_obj.balanced_phases or len(usable) or 1
    apps = balanced.appearances(heat_lanes)
    if apps and max(apps.values()) >= target:
        return []

    eligible = set(eligible_racer_ids(db, round_obj.race_id, round_obj.racing_group_id))
    if len(eligible) < 2:
        return []
    recs = balanced.records(heat_lanes)
    ordered = balanced.performance_order(
        recs.get(racer_id, balanced.Record(racer_id=racer_id)) for racer_id in eligible
    )

    rng = (
        _schedule_rng(db, round_obj.race_id, round_id, run=len(heats))
        or random.Random()
    )
    phase = balanced.next_phase(
        ordered, balanced.lane_uses_of(heat_lanes), usable, rng=rng
    )
    if not phase:
        return []

    # Somebody in this phase missed earlier ones — a latecomer. Their heat
    # count will stay short of everyone else's, which is #172's unevenness.
    most = max(apps.values()) if apps else 0
    if most and any(apps.get(racer_id, 0) < most for racer_id in ordered):
        round_obj.disrupted = True

    start = max(heat.heat_number for heat in heats) + 1
    new_heats = _write_assignments(db, round_obj, phase, start)
    db.commit()
    return new_heats


def _participant_ids_for_round(
    db: Session,
    round_obj: models.Round,
    num_placeholders: int,
    racer_ids: list[int] | None,
) -> list[int]:
    """Decide who is in the field for a round about to be scheduled.

    Four cases, in priority order: explicit placeholders, an explicit racer
    list, a championship round falling back to its already-advanced racers or
    fresh placeholders, and otherwise the checked-in roster (the whole race,
    or one racing group). Reads nothing but its own arguments, so it says nothing about
    *when* it runs relative to clearing existing heats — that ordering is
    ``generate_heats_for_round``'s to keep.
    """
    if num_placeholders > 0:
        return scheduling.placeholder_ids(num_placeholders)
    if racer_ids is not None:
        return racer_ids
    if round_obj.advancement_source:
        # Championship round without explicit racer_ids/placeholders:
        # Use existing racers if advanced, otherwise use placeholders.
        current_racers = set()
        for h_lanes in lanes_for_heats(db, round_obj.heats):
            current_racers.update(lanes.real_racer_ids(h_lanes))
        if current_racers:
            # Sorted because set iteration order is not a promise, and the
            # PPC shuffle downstream may be seeded (`demo_seed`).
            return sorted(current_racers)
        return scheduling.placeholder_ids(round_obj.total_participants)

    query = db.query(models.Racer).filter(
        models.Racer.race_id == round_obj.race_id, models.Racer.car_passed_inspection
    )
    if round_obj.racing_group_id:
        query = query.filter(models.Racer.racing_group_id == round_obj.racing_group_id)
    # Ordered because the PPC shuffle downstream may be seeded (`demo_seed`),
    # and it is only as repeatable as its input order.
    racers = query.order_by(models.Racer.id).all()
    if not racers or len(racers) < 2:
        raise ValueError(
            "Not enough racers to generate a schedule (minimum 2 required)"
        )
    return [r.id for r in racers]


def generate_heats_for_round(
    db: Session,
    round_id: int,
    num_placeholders: int = 0,
    racer_ids: list[int] | None = None,
    clear_existing: bool = True,
    runs: int | None = None,
) -> list[models.Heat]:
    """
    Generate heats for a specific round based on its scheduling strategy.
    Supports regeneration if no heats in the round have started.

    If num_placeholders is > 0, it generates heats for that many "placeholder"
    racers (using negative IDs -1, -2, etc.).

    If racer_ids is provided, it uses those specific racers instead of all
    racers in the race.

    If clear_existing is True, it will delete existing heats in the round.

    ``runs`` is how many runs per lane to schedule. ``None`` — the default and
    what every rebuild path passes — means **preserve what the round had**,
    derived from the heats about to be cleared: every registered algorithm
    (#1090) makes one heat per participant per run, so the run count is the
    heat count over the field size (#230). The derivation lives here rather
    than in callers because it
    used to live in exactly one of them (``regenerateRound``, from #143) while
    ``invalidate_future_rounds`` and ``populate_round_field`` had nothing —
    so a two-run final quietly became a one-run final the moment any prelim
    result was recorded. A round with no heats to derive from — a fresh
    round, or one copied at race-creation time with no roster yet
    (``create_rounds_from_plan``'s ``tolerate_empty_roster``, #1088) —
    falls back to ``Round.runs_per_lane``, the wizard's own stored answer,
    rather than hardcoding 1: that column exists precisely so this
    derivation has something to read once there is nothing scheduled yet.
    Only a legacy round created before that column existed (null) actually
    lands on the bare `1` default.
    """
    round_obj = db.query(models.Round).filter(models.Round.id == round_id).first()
    if not round_obj:
        raise ValueError(f"Round {round_id} not found")

    race_id = round_obj.race_id
    usable_lanes = usable_lanes_for_race(db, race_id)

    if (
        round_obj.scheduling_strategy
        in (
            models.SchedulingStrategy.ELIMINATION,
            models.SchedulingStrategy.BALANCED,
        )
        and len(usable_lanes) < 2
    ):
        raise ValueError(
            "An elimination or balanced round requires at least two usable lanes."
        )

    # Check for existing heats
    existing_heats = (
        db.query(models.Heat).filter(models.Heat.round_id == round_id).all()
    )
    if runs is None:
        # Derived before anything is deleted, and from the heats themselves
        # rather than `Round.total_participants` — that property is the
        # round's *requested* field size, and for a championship round whose
        # field came up short of the request (#48) the two disagree: the
        # heats were generated for the actual field, not the request, and
        # dividing by the request is how a short-field multi-run final
        # collapsed to one run on the next prelim correction (#311). Floor
        # division, so a round that was never a clean multiple (a lane
        # outage mid-round, say) errs toward fewer runs rather than inventing
        # heats nobody scheduled.
        participants = advancement.scheduled_participant_count(
            lanes_for_heats(db, existing_heats)
        )
        if clear_existing and existing_heats and participants > 0:
            runs = max(1, len(existing_heats) // participants)
        else:
            runs = round_obj.runs_per_lane or 1
    cleared = False
    if existing_heats and clear_existing:
        if not advancement.may_rebuild(lanes_for_heats(db, existing_heats)):
            raise ValueError(
                "Cannot regenerate round: some heats already have results."
            )

        # Safe to delete. Before any of it goes: see `delete_round`'s
        # identical call — a stale `HeatReplay` row (a heat reset to
        # unrecorded, then regenerated away by this branch rather than an
        # explicit delete mutation) is exactly as orphanable here as
        # through any of the dedicated delete paths.
        from backend.services import replays as replays_service

        replays_service.discard_rows_for_deleted_heats(
            db, [h.id for h in existing_heats]
        )

        for h in existing_heats:
            db.delete(h)
        db.flush()  # Ensure deletions are reflected before new generation
        cleared = True

    p_ids = _participant_ids_for_round(db, round_obj, num_placeholders, racer_ids)

    # Continue numbering after heats that are still there ("stacking"), but
    # start again at 1 for heats we just deleted. `existing_heats` is the list
    # from *before* the delete, so testing it alone renumbered a regenerated
    # round to 5..8 instead of 1..4 — and left a gap in the race's numbering.
    start_heat_num = len(existing_heats) + 1 if existing_heats and not cleared else 1

    # A fresh (re)build of a *championship* round while master running
    # order is on must not restart at 1 — `apply_master_running_order`
    # excludes championship rounds from its own weave precisely because
    # they renumber themselves on every rebuild, which is only safe when a
    # race never holds more than one of them to collide with. #1076 stage
    # 2's district cell (a knockout chained into a grand final) broke that:
    # both restarted at 1 and shared heat numbers with each other for as
    # long as neither had been raced. See `_next_master_order_heat_number`.
    if start_heat_num == 1 and round_obj.advancement_source is not None:
        race = db.query(models.Race).filter(models.Race.id == race_id).first()
        if race is not None and race.master_running_order:
            start_heat_num = _next_master_order_heat_number(db, race_id)

    if round_obj.scheduling_strategy == models.SchedulingStrategy.ELIMINATION:
        # Only the first wave is scheduled here — everyone on zero losses.
        # The rest of the schedule does not exist yet by design: each later
        # wave is drawn from the losses as they stand, by
        # `extend_elimination_round` on the recorded-result cascade.
        wave = elimination.next_wave(
            dict.fromkeys(p_ids, 0),
            round_obj.elimination_losses or 1,
            len(usable_lanes),
            rng=_schedule_rng(db, race_id, round_id),
        )
        wave_heats = _write_elimination_wave(
            db, round_obj, wave, usable_lanes, start_heat_num
        )
        db.commit()
        return wave_heats

    if round_obj.scheduling_strategy == models.SchedulingStrategy.BALANCED:
        # Only the first phase, and the first phase is random — there are no
        # records yet to match on. Later phases come from
        # `extend_balanced_round` on the recorded-result cascade.
        rng = _schedule_rng(db, race_id, round_id) or random.Random()
        shuffled = list(p_ids)
        rng.shuffle(shuffled)
        phase = balanced.next_phase(shuffled, {}, usable_lanes, rng=rng)
        phase_heats = _write_assignments(db, round_obj, phase, start_heat_num)
        db.commit()
        return phase_heats

    # Generate heats using the round's own scheduling algorithm (#1090),
    # once per run. Each run gets its own schedule — `run` varies the
    # shuffle — and the numbering continues.
    algorithm = round_algorithm(round_obj)
    new_heats: list[models.Heat] = []
    for run in range(runs):
        new_heats += _generate_scheduled_heats(
            db,
            race_id,
            round_id,
            algorithm,
            p_ids,
            usable_lanes,
            start_heat_num=start_heat_num + len(new_heats),
            run=run,
        )

    db.commit()
    return new_heats


def resolve_round_placeholders(db: Session, round_id: int, racer_ids: list[int]):
    """Fill a championship round's placeholder slots with the racers who advanced.

    Slot ``-1`` becomes ``racer_ids[0]``, ``-2`` becomes ``racer_ids[1]``, and
    so on; see :func:`backend.domain.lanes.resolve_placeholders`.
    """
    heats = db.query(models.Heat).filter(models.Heat.round_id == round_id).all()

    for heat, heat_lanes in zip(heats, lanes_for_heats(db, heats), strict=True):
        if lanes.resolve_placeholders(heat_lanes, racer_ids):
            set_heat_lanes(heat, heat_lanes)

    db.commit()


def populate_round_field(db: Session, round_id: int, racer_ids: list[int]) -> None:
    """Put the racers who qualified into a championship round.

    Usually that means filling the placeholder slots in place. But
    ``advancement_num_racers`` is a *request* — "top four" — and a racing group of three
    cannot supply it, so a round can hold more slots than the race can ever
    fill. Those surplus slots are not untidy, they are fatal: ``phase`` reports
    ``NOT_READY`` while any placeholder remains and the operator screen has no
    controls in that state (#48). So when the field is short, the round is
    rebuilt for the racers that actually qualified.

    A round that has **already been raced** is filled in place regardless. A
    stale field the operator can see and fix beats silently wiping heats people
    ran — the same rule ``invalidate_future_rounds`` follows.
    """
    if not racer_ids:
        return

    round_lanes = _round_heat_lanes(db, round_id)
    short = advancement.field_is_short(round_lanes, len(racer_ids))
    if short and advancement.may_rebuild(round_lanes):
        generate_heats_for_round(db, round_id, racer_ids=racer_ids, clear_existing=True)
    else:
        resolve_round_placeholders(db, round_id, racer_ids)


def pin_round_field(db: Session, round_id: int, racer_ids: list[int]) -> models.Round:
    """Give a championship round exactly this line-up, and keep it (#711).

    The one door for a hand-picked field. The round is reset to as many
    placeholder slots as there are picks — in place where the count matches,
    so an armed heat keeps its id (#50) — and filled through
    :func:`populate_round_field` like any other advancement; then the pin is
    set, which is what keeps the recorded-result cascade from re-fielding it
    (:func:`backend.domain.advancement.rounds_to_invalidate`) and
    :func:`populate_round_if_decided` from filling it from the standings.

    Refused, as a ``ValueError`` carrying the sentence for the operator:

    - for a general round — its field is the roster, not a pick;
    - once the round has been raced — a hand-pick would wipe results people
      ran, the same line invalidation will not cross; clear the results
      first if that is really the intent;
    - and for the picks :func:`backend.domain.advancement.hand_pick_problem`
      rejects: fewer than two, a duplicate, or a racer who is not checked in
      to this race (#228 — the pick does not override check-in; the
      operator checks the car in first).

    ``advancement_num_racers`` is a suggestion here, not a constraint: the
    field is exactly as large as the pick, and the round is rebuilt to that
    size rather than held to the request — the same answer
    :func:`backend.domain.advancement.field_is_short` gives a computed field
    that came up short, from the other direction too.
    """
    round_obj = db.query(models.Round).filter(models.Round.id == round_id).first()
    if round_obj is None:
        raise ValueError("Round not found.")
    if not round_obj.advancement_source:
        raise ValueError("Only a championship round's lineup can be picked by hand.")
    round_lanes = _round_heat_lanes(db, round_id)
    if not advancement.may_rebuild(round_lanes):
        raise ValueError(
            "This round has already been raced. Clear its results before "
            "choosing a different lineup."
        )
    eligible = {
        r.id
        for r in db.query(models.Racer)
        .filter(
            models.Racer.race_id == round_obj.race_id,
            models.Racer.car_passed_inspection,
        )
        .all()
    }
    problem = advancement.hand_pick_problem(racer_ids, eligible)
    if problem is not None:
        raise ValueError(problem)

    usable = usable_lanes_for_race(db, round_obj.race_id)
    _reset_round_to_placeholders(db, round_obj, len(racer_ids), usable)
    populate_round_field(db, round_id, racer_ids)
    round_obj.field_pinned = True
    db.commit()
    db.refresh(round_obj)
    return round_obj


def unpin_round_field(db: Session, round_id: int) -> models.Round:
    """Hand a round's line-up back to the standings (#711).

    The pin comes off and, if nothing has been raced, the round is reset to
    the slots its own rule asks for and filled from the standings as they
    stand *now* — through :func:`populate_round_if_decided`, the one asker
    (#248), so a round whose source is not yet decided goes back to
    placeholders and fills on the next cascade like any other. A round that
    has been raced only loses the pin: the results stand, and the **Line-up
    out of date** badge (#229) says so if the hand-picked field differs from
    who would advance today.
    """
    round_obj = db.query(models.Round).filter(models.Round.id == round_id).first()
    if round_obj is None:
        raise ValueError("Round not found.")
    if not round_obj.field_pinned:
        return round_obj
    round_obj.field_pinned = False
    db.commit()
    if advancement.may_rebuild(_round_heat_lanes(db, round_id)):
        usable = usable_lanes_for_race(db, round_obj.race_id)
        _reset_round_to_placeholders(
            db, round_obj, round_field_size(db, round_obj), usable
        )
        populate_round_if_decided(db, round_obj)
    db.refresh(round_obj)
    return round_obj


def _round_heat_lanes(db: Session, round_id: int) -> list[list[lanes.Lane]]:
    """Lanes for every heat in a round, read from ``heat_lanes`` (#72).

    The choke point for three domain rules — ``is_round_complete``,
    ``field_is_short`` and ``may_rebuild`` — so moving it moves all three.

    Two queries rather than one join, deliberately. A join from ``heat_lanes``
    would drop any heat with no lane rows; parsing gave it ``[]`` and kept it
    in the list. ``is_round_complete`` reaches the same answer either way, but
    the other two reason about the *number* of heats, so a heat quietly
    dropping out changes what they decide.
    """
    heats = db.query(models.Heat).filter(models.Heat.round_id == round_id).all()
    return lanes_for_heats(db, heats)


def lanes_for_heats(
    db: Session, heats: Sequence[models.Heat]
) -> list[list[lanes.Lane]]:
    """Lanes for each of ``heats``, in the order given, from ``heat_lanes``.

    One query for all of them, so a caller that already has the heats does not
    pay per heat — which is what `test_query_counts.py` is there to hold.

    A heat with no lane rows comes back as ``[]`` rather than disappearing. See
    :func:`_round_heat_lanes` for why that matters.
    """
    if not heats:
        return []

    rows = (
        db.query(models.HeatLane)
        .filter(models.HeatLane.heat_id.in_([h.id for h in heats]))
        .order_by(models.HeatLane.heat_id, models.HeatLane.lane)
        .all()
    )

    by_heat: dict[int, list[lanes.Lane]] = {h.id: [] for h in heats}
    for row in rows:
        by_heat[row.heat_id].append(lane_from_row(row))
    return [by_heat[h.id] for h in heats]


def heat_lanes_of(db: Session, heat: models.Heat) -> list[lanes.Lane]:
    """One heat's lanes. For callers that hold exactly one and cannot N+1."""
    return lanes_for_heats(db, [heat])[0]


def lane_from_row(row: models.HeatLane) -> lanes.Lane:
    return lanes.from_parts(
        lane=row.lane,
        racer_id=row.racer_id,
        placeholder_slot=row.placeholder_slot,
        time_seconds=row.time_seconds,
        place=row.place,
        skipped=row.skipped,
    )


def round_field_size(db: Session, round_obj: models.Round) -> int:
    """How many placeholder slots this championship round needs (#52).

    The rule is :func:`backend.domain.advancement.field_size`; this is the I/O
    around it — a ``EACH_GROUP`` round needs its racer count multiplied by the number
    of racing groups, so somebody has to count the racing groups.

    A round with no ``advancement_source`` is a preliminary round: its field is
    the roster rather than a number of slots, so it needs none. Every caller
    passes a championship round, and the answer was already 0 for a prelim by
    way of ``num_racers`` being null — this says so rather than arriving there.
    """
    source = round_obj.advancement_source
    if source is None:
        return 0

    rule = advancement.AdvancementRule(
        source=source,
        num_racers=round_obj.advancement_num_racers,
    )
    racing_group_count = 0
    if source == advancement.EACH_GROUP:
        racing_group_count = (
            db.query(models.RacingGroup)
            .filter(models.RacingGroup.race_id == round_obj.race_id)
            .count()
        )
    return advancement.field_size(rule, racing_group_count)


def lane_count_for_race(db: Session, race_id: int) -> int:
    """Lanes on the race's track, or four if it has none."""
    race = db.query(models.Race).filter(models.Race.id == race_id).first()
    return race.track.lane_count if race and race.track else 4


def lane_outages_for_track(db: Session, track_id: int) -> list[int]:
    """Lanes of this track that are out of service, in order (#171)."""
    rows = (
        db.query(models.LaneOutage)
        .filter(models.LaneOutage.track_id == track_id)
        .order_by(models.LaneOutage.lane)
        .all()
    )
    return [row.lane for row in rows]


def set_lane_outages(db: Session, track_id: int, lanes: Sequence[int]) -> list[int]:
    """Record exactly which of a track's lanes are out of service.

    Takes the whole set rather than one lane at a time, because that is what the
    operator screen has: a row of checkboxes, submitted together. A lane that
    has come back is simply absent from the list.

    Lanes outside ``1..lane_count`` are dropped rather than stored. A stale
    outage on lane 6 of a track that has been reconfigured to four lanes would
    never be visible to un-set, and would silently shrink nothing.

    Refuses — before writing any ``LaneOutage`` row — a set that would leave
    an unraced elimination or balanced round with fewer than two usable
    lanes; see :func:`guard_against_stranding_a_round` (#877).
    """
    track = db.query(models.Track).filter(models.Track.id == track_id).first()
    if track is None:
        return []

    wanted = {lane for lane in lanes if 1 <= lane <= track.lane_count}
    guard_against_stranding_a_round(
        db, track_id, lane_count=track.lane_count, out_of_service=wanted
    )

    existing = (
        db.query(models.LaneOutage).filter(models.LaneOutage.track_id == track_id).all()
    )
    for row in existing:
        if row.lane not in wanted:
            db.delete(row)
    already = {row.lane for row in existing}
    for lane in sorted(wanted - already):
        db.add(models.LaneOutage(track_id=track_id, lane=lane))

    db.commit()
    return sorted(wanted)


def historical_track_records(
    db: Session, track_id: int
) -> list[models.HistoricalTrackRecord]:
    """A track's hand-entered records, best first — the management view."""
    return (
        db.query(models.HistoricalTrackRecord)
        .filter(models.HistoricalTrackRecord.track_id == track_id)
        .order_by(
            models.HistoricalTrackRecord.time_seconds,
            models.HistoricalTrackRecord.id,
        )
        .all()
    )


def create_historical_track_record(
    db: Session, track_id: int, record: schemas.HistoricalTrackRecordCreate
) -> models.HistoricalTrackRecord | None:
    """Store a record from before Trusty Track was keeping them.

    Returns None for a track that does not exist — the enforced foreign key
    would refuse the row anyway (#125), but a None the resolver can turn
    into a sentence beats an IntegrityError.
    """
    track = db.query(models.Track).filter(models.Track.id == track_id).first()
    if track is None:
        return None
    row = models.HistoricalTrackRecord(track_id=track_id, **record.model_dump())
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def update_historical_track_record(
    db: Session, record_id: int, record: schemas.HistoricalTrackRecordCreate
) -> models.HistoricalTrackRecord | None:
    """Correct a hand-entered record — a typo in a time or a name."""
    row = (
        db.query(models.HistoricalTrackRecord)
        .filter(models.HistoricalTrackRecord.id == record_id)
        .first()
    )
    if row is None:
        return None
    for field, value in record.model_dump().items():
        setattr(row, field, value)
    db.commit()
    db.refresh(row)
    return row


def delete_historical_track_record(db: Session, record_id: int) -> bool:
    """Remove a hand-entered record."""
    row = (
        db.query(models.HistoricalTrackRecord)
        .filter(models.HistoricalTrackRecord.id == record_id)
        .first()
    )
    if row is None:
        return False
    db.delete(row)
    db.commit()
    return True


def usable_lane_count_if(*, lane_count: int, out_of_service: Iterable[int]) -> int:
    """What `usable_lanes_for_race` would report under a hypothetical
    ``lane_count`` and set of out-of-service lanes, without writing either.

    Pure — it takes both hypothetical inputs directly rather than reading
    anything off a track or its `LaneOutage` rows. `usable_lanes_for_race`
    can only read what those already say, and `setLaneOutages` and
    `updateTrack`'s lane-count shrink both need to know the answer *before*
    either writes anything — see :func:`guard_against_stranding_a_round`
    (#877).
    """
    excluded = set(out_of_service)
    return len([lane for lane in range(1, lane_count + 1) if lane not in excluded])


def unraced_elimination_or_balanced_rounds(
    db: Session, track_id: int
) -> list[models.Round]:
    """Every unraced elimination or balanced round scheduled on this track.

    "Unraced" here means every one of the round's heats is still pending —
    the one case :func:`apply_outages_to_scheduled_heats` tries to
    *regenerate* outright rather than vacate lanes from. Regeneration goes
    through :func:`generate_heats_for_round`, which refuses an elimination or
    balanced round fewer than two usable lanes can serve (#791): the format
    needs an opponent. A part-raced round is vacated instead (its dead lanes
    dropped from the pending heats, `Round.disrupted` set) and a finished one
    is left alone — neither of those calls `generate_heats_for_round`, so
    neither can hit that refusal.

    Callers use this to decide, *before* committing a lane-count change that
    would leave fewer than two lanes usable, whether the change is one they
    can safely make (#877) — rather than committing it and finding out from
    an unhandled exception three calls deep.
    """
    races = db.query(models.Race).filter(models.Race.track_id == track_id).all()
    rounds: list[models.Round] = []
    for race in races:
        candidates = (
            db.query(models.Round)
            .filter(
                models.Round.race_id == race.id,
                models.Round.scheduling_strategy.in_(
                    (
                        models.SchedulingStrategy.ELIMINATION,
                        models.SchedulingStrategy.BALANCED,
                    )
                ),
            )
            .all()
        )
        for round_obj in candidates:
            heats = models.official_heats(
                db.query(models.Heat).filter(models.Heat.round_id == round_obj.id)
            ).all()
            if not heats:
                continue
            pending = [h for h in heats if not lanes.has_results(heat_lanes_of(db, h))]
            if pending and len(pending) == len(heats):
                rounds.append(round_obj)
    return rounds


def guard_against_stranding_a_round(
    db: Session, track_id: int, *, lane_count: int, out_of_service: Iterable[int]
) -> None:
    """Refuse a lane change that would maroon an unraced elimination or
    balanced round below two usable lanes (#877).

    The one seam both `setLaneOutages` and a shrinking `Track.lane_count`
    (#325) call, before either writes anything: `generate_heats_for_round`
    already refuses to build such a round for fewer than two lanes (#791),
    but by the time `apply_outages_to_scheduled_heats` reaches that refusal
    the caller has usually already committed the very change that caused it
    — `set_lane_outages` writes its `LaneOutage` rows unconditionally, and
    `update_track` writes a shrunk `lane_count` the same way — leaving an
    opaque exception, half-applied outages, and a schedule still naming dead
    lanes. Checking first, against the hypothetical result rather than what
    is already stored, is what lets the caller commit normally when this
    returns and refuse cleanly — naming the round, not a stack trace — when
    it does not.

    Only a round nothing has been raced in yet is ever refused this way: a
    part-raced round is vacated instead of regenerated, and a finished one is
    left alone, so neither can reach `generate_heats_for_round` in the first
    place. A round already blocked by too few lanes stays blocked until the
    operator does one of the three things the message names.
    """
    usable = usable_lane_count_if(lane_count=lane_count, out_of_service=out_of_service)
    if usable >= 2:
        return
    blocked = unraced_elimination_or_balanced_rounds(db, track_id)
    if not blocked:
        return
    names = ", ".join(f"'{r.name}'" for r in blocked)
    plural = "s" if len(blocked) > 1 else ""
    raise ValueError(
        f"Cannot leave fewer than two usable lanes on this track: round{plural} "
        f"{names} use elimination or balanced racing, have not been raced yet, "
        "and need at least two lanes to schedule. Delete the round, wait until "
        "enough lanes are back in service, or switch it to a different "
        "scheduling style before making this change."
    )


def apply_outages_to_scheduled_heats(db: Session, track_id: int) -> list[int]:
    """Bring existing heats into line with a track's usable lanes shrinking.

    Two callers, one rule: a lane marked out of service (#171) and a track's
    `lane_count` being turned down (#325) both leave `usable_lanes_for_race`
    reporting fewer lanes than an existing schedule was built for. Reading
    *that* rather than the `LaneOutage` rows directly is what lets one
    function cover both — a shrunk `lane_count` adds no outage row for this
    to notice otherwise.

    Returns the ids of rounds that were disrupted — those already under way.

    Three cases, and the difference between them is what has already been run:

    **A round nobody has raced** is regenerated for the lanes that remain. It is
    the clean outcome: everybody gets an equal, valid schedule, and no result is
    at risk because there is none.

    **A round part-way through** keeps its recorded heats exactly as they are —
    those cars ran, on lanes that worked — and has the dead lane vacated from
    the heats still to come. The racers in those lanes lose an appearance,
    which is what `Round.disrupted` records and what stops it counting toward
    `POINTS` standings.

    **A round already finished** is untouched. Nothing in it is going to be run
    again, so nothing needs changing.

    Free race heats are skipped: an exhibition run is not scheduled, not scored,
    and the operator picks its lanes when they start it.
    """
    disrupted_round_ids: list[int] = []
    races = db.query(models.Race).filter(models.Race.track_id == track_id).all()
    # Heats a full regeneration or a wave/phase appended below creates, by
    # race and then by round — repaired into each race's master running
    # order (#549, stage 3; #1019) once every race on this track has been
    # brought into line. The vacate branch's own lane-vacating never lands
    # here on its own: it keeps every existing heat's id and heat_number.
    # But it can also trigger `extend_elimination_round`/`extend_balanced_round`
    # to append a new wave once vacating a lane finishes off the schedule
    # that was there, and that new wave *does* need a fresh number under the
    # master order — the same seam #1019 closed in `record_heat_result`.
    new_heats_by_race: dict[int, dict[int, list[models.Heat]]] = {}

    for race in races:
        usable = set(usable_lanes_for_race(db, race.id))
        rounds = db.query(models.Round).filter(models.Round.race_id == race.id).all()

        for round_obj in rounds:
            heats = models.official_heats(
                db.query(models.Heat).filter(models.Heat.round_id == round_obj.id)
            ).all()
            if not heats:
                continue

            pending = [h for h in heats if not lanes.has_results(heat_lanes_of(db, h))]
            if not pending:
                # Every heat has been run; there is nothing left to re-lane.
                continue

            if len(pending) == len(heats):
                # Nothing raced yet, so rebuild it properly. `may_rebuild` is
                # satisfied by definition here — no heat holds a result.
                if usable:
                    rebuilt = generate_heats_for_round(
                        db, round_obj.id, clear_existing=True
                    )
                    new_heats_by_race.setdefault(race.id, {})[round_obj.id] = rebuilt
                continue

            vacated = False
            for heat in pending:
                current = heat_lanes_of(db, heat)
                if all(lane.lane in usable for lane in current):
                    continue
                remaining = [lane for lane in current if lane.lane in usable]
                remaining_racers = lanes.real_racer_ids(remaining)
                # Same "nobody races alone" rule as `withdraw_absent_racers`
                # (#1022) — a lane going out of service can leave an
                # ELIMINATION/BALANCED heat with exactly one real racer just
                # as easily as a withdrawal can, and a solo heat is exactly
                # as unrunnable either way. PPC is left alone: a one-car
                # heat there is still an ordinary timed run.
                too_few_to_race = (
                    round_obj.scheduling_strategy
                    in (
                        models.SchedulingStrategy.ELIMINATION,
                        models.SchedulingStrategy.BALANCED,
                    )
                    and len(remaining_racers) < 2
                )
                if not remaining_racers or too_few_to_race:
                    if not remaining:
                        fallback_lane = min(usable) if usable else 1
                        remaining = [lanes.Lane(lane=fallback_lane, skipped=True)]
                    else:
                        for lane in remaining:
                            lane.skipped = True
                set_heat_lanes(heat, remaining)
                vacated = True

            if vacated:
                if not round_obj.disrupted:
                    round_obj.disrupted = True
                    disrupted_round_ids.append(round_obj.id)
                grown = extend_elimination_round(db, round_obj.id)
                grown += extend_balanced_round(db, round_obj.id)
                if grown:
                    new_heats_by_race.setdefault(race.id, {})[round_obj.id] = grown

    db.commit()
    for race_id, new_heats_by_round in new_heats_by_race.items():
        repair_master_running_order(db, race_id, new_heats_by_round)
    return disrupted_round_ids


def admit_late_racers(db: Session, race_id: int) -> list[int]:
    """Put checked-in racers who are in no heat into the rounds already built (#172).

    Returns the ids of rounds that were disrupted admitting them.

    A child who arrives after the schedule was generated used to sit in the
    roster and in no heat, with nothing on screen saying why: ``may_rebuild``
    refuses to regenerate a round holding a result, and there was no other path.

    The three cases are the ones a lane going out of service already has, for
    the same reason — something changed about a round that is under way, and the
    recorded heats have to survive it:

    **A round nobody has raced** is regenerated with the newcomer in it, which
    is the outcome to prefer whenever it is available: everybody ends up with an
    equal schedule and nothing is at risk.

    **A round part-way through** keeps every recorded heat and gets heats
    appended, planned by :mod:`backend.domain.latecomers`. Whoever fills the
    other lanes of those heats runs more often than their peers, so the round is
    marked ``disrupted`` and drops out of ``POINTS`` standings exactly as a
    re-laned one does. That appendix assumes PPC's lane-balance shape
    (#1090 decision 3): a round whose algorithm's ``absorbs_latecomer`` is
    ``False`` — a fixed rotation, whose every car's lane sequence is pinned
    to its own position in the field — refuses instead, raising
    ``ValueError`` with a sentence naming the round, rather than appending a
    heat that would corrupt the guarantee the algorithm exists for.

    **A round already finished** is left alone. Appending to it would be asking
    people to come back to a round they have finished; the newcomer joins from
    the next one.

    Only general rounds are considered. A championship field is drawn from the
    standings, so there is no sense in which a latecomer belongs in one — they
    become eligible for it by racing the preliminaries like everybody else.
    """
    rounds = (
        db.query(models.Round)
        .filter(
            models.Round.race_id == race_id,
            models.Round.advancement_source.is_(None),
        )
        .all()
    )
    if not rounds:
        return []

    usable = usable_lanes_for_race(db, race_id)
    disrupted_round_ids: list[int] = []
    # Heats this call creates, by round — repaired into the master running
    # order (#549, stage 3) after the loop, if the race wants one. Empty for
    # a call that admits nobody or only extends elimination/balanced rounds.
    new_heats_by_round: dict[int, list[models.Heat]] = {}

    for round_obj in rounds:
        heats = models.official_heats(
            db.query(models.Heat).filter(models.Heat.round_id == round_obj.id)
        ).all()
        if not heats:
            # Not generated yet; whenever it is, it will field whoever has
            # checked in by then.
            continue

        eligible = eligible_racer_ids(db, race_id, round_obj.racing_group_id)
        heat_lanes = lanes_for_heats(db, heats)
        already = {
            racer_id for heat in heat_lanes for racer_id in lanes.real_racer_ids(heat)
        }
        missing = [racer_id for racer_id in eligible if racer_id not in already]
        if not missing or not usable:
            continue

        if advancement.may_rebuild(heat_lanes):
            new_heats_by_round[round_obj.id] = generate_heats_for_round(
                db, round_obj.id, clear_existing=True
            )
            continue

        if advancement.is_round_complete(heat_lanes):
            continue

        if round_obj.scheduling_strategy in (
            models.SchedulingStrategy.ELIMINATION,
            models.SchedulingStrategy.BALANCED,
        ):
            # No lane-balance appendix here: these schedules grow on their
            # own, and the extenders field every checked-in racer they have
            # not seen — so the latecomer simply joins the next wave or
            # phase (which, for a balanced round, marks it disrupted).
            continue

        # A round already part-way through can only be *appended* to, and
        # `latecomers.plan_late_entry` is a PPC-shaped appendix — it assumes
        # nothing about who else is racing, which is exactly what a fixed
        # rotation is not (#1090 decision 3). An algorithm that cannot
        # absorb a latecomer this way refuses rather than silently corrupt
        # its own guarantee; the round above (nothing raced yet) already
        # took the regenerate path, which every algorithm supports.
        scheduler = SCHEDULERS[round_algorithm(round_obj)]
        if not scheduler.absorbs_latecomer:
            label = round_obj.name or f"Round {round_obj.round_number}"
            raise ValueError(
                f"{label} can't add a late arrival now — its "
                f"{scheduler.label} schedule has no way to insert one "
                "without rebuilding the whole round, and heats have "
                "already been run. Clear its results to regenerate it, or "
                "let them join starting with the next round."
            )

        appended = latecomers.plan_late_entry(
            missing, sorted(already), usable, met=_met_counts(heat_lanes, missing)
        )
        if not appended:
            continue

        next_number = max(h.heat_number for h in heats) + 1
        new_heats: list[models.Heat] = []
        for offset, plan in enumerate(appended):
            heat = models.Heat(
                race_id=race_id,
                round_id=round_obj.id,
                heat_number=next_number + offset,
            )
            set_heat_lanes(
                heat,
                [
                    lanes.Lane(lane=lane, racer_id=racer_id)
                    for lane, racer_id in plan.assignments
                ],
            )
            db.add(heat)
            new_heats.append(heat)
        new_heats_by_round[round_obj.id] = new_heats

        if not round_obj.disrupted:
            round_obj.disrupted = True
            disrupted_round_ids.append(round_obj.id)

    db.commit()
    repair_master_running_order(db, race_id, new_heats_by_round)
    return disrupted_round_ids


def withdraw_absent_racers(db: Session, race_id: int) -> list[int]:
    """Take racers who are no longer checked in out of the racing to come (#228).

    The mirror of :func:`admit_late_racers`, with the same three cases and the
    same reason for them — a round already under way has to change, and the
    heats people ran must survive it:

    **A round nobody has raced** is regenerated without them, which is the
    outcome to prefer whenever it is available. The generator fields from
    checked-in racers, so the regeneration needs telling nothing.

    **A round part-way through** keeps every finished heat; the withdrawn
    racer's lanes in the *pending* ones are vacated, exactly as a dead lane's
    are (#171). Nobody else's schedule changes — an absent car empties a lane,
    it does not add runs — so unlike admission this sets no ``disrupted`` flag.

    **A round already finished** is untouched. Their recorded results stand;
    a withdrawal does not rewrite history.

    Championship rounds get one more case: an *unraced* one whose field names
    a withdrawn racer is reset to placeholders and re-advanced, so the next
    qualifier steps up rather than a lane racing empty in the final. A raced
    one is left alone, following the invalidation rule.

    Idempotent, like admission — it asks who is scheduled and should not be,
    so a mistaken un-check heals itself: re-checking the racer hands them
    straight back to ``admit_late_racers``.

    Returns the ids of rounds that were changed.
    """
    checked_in = {
        r.id
        for r in db.query(models.Racer)
        .filter(models.Racer.race_id == race_id, models.Racer.car_passed_inspection)
        .all()
    }
    usable = usable_lanes_for_race(db, race_id)
    changed_round_ids: list[int] = []
    # Heats this call creates, by round — repaired into the master running
    # order (#549, stage 3; #1019) after the loop, the same shape
    # `admit_late_racers` already uses. A round shrinking (the vacate branch)
    # never lands here, since it keeps every existing heat's id and number;
    # only the two cases below that create heats with fresh numbers do.
    new_heats_by_round: dict[int, list[models.Heat]] = {}

    rounds = db.query(models.Round).filter(models.Round.race_id == race_id).all()
    for round_obj in rounds:
        heats = models.official_heats(
            db.query(models.Heat).filter(models.Heat.round_id == round_obj.id)
        ).all()
        if not heats:
            continue
        heat_lanes = lanes_for_heats(db, heats)
        scheduled = {
            racer_id
            for lanes_ in heat_lanes
            for racer_id in lanes.real_racer_ids(lanes_)
        }
        withdrawn = scheduled - checked_in
        if not withdrawn:
            continue

        if round_obj.advancement_source is not None and not round_obj.field_pinned:
            # A championship field with a withdrawn racer in it: re-advance if
            # nothing has been raced, so the next qualifier steps up. The
            # local import matches `trigger_auto_advancements`; `services`
            # imports this module.
            if not advancement.may_rebuild(heat_lanes):
                continue
            from backend.services import scoring

            size = round_field_size(db, round_obj)
            if size <= 0:
                continue
            _reset_round_to_placeholders(db, round_obj, size, usable)
            winner_ids = scoring.get_advancing_racers(
                db,
                race_id,
                round_obj.advancement_source,
                round_obj.advancement_num_racers,
                from_bottom=round_obj.advancement_from_bottom,
            )
            if winner_ids:
                populate_round_field(db, round_obj.id, winner_ids)
            changed_round_ids.append(round_obj.id)
            continue

        # A hand-picked championship field (#711) has no "next qualifier" to
        # step up — the operator's list is the list — so it is neither
        # re-advanced from the standings nor regenerated from the roster the
        # way a general round is. It falls through to the vacate loop below:
        # the withdrawn car's lane empties, everybody else's stays, the pin
        # stays, and the heat ids stay (#50). The schedule shows the lane as
        # open, and filling it is a re-pick.
        if round_obj.advancement_source is None and advancement.may_rebuild(heat_lanes):
            eligible = eligible_racer_ids(db, race_id, round_obj.racing_group_id)
            if len(eligible) >= 2:
                new_heats_by_round[round_obj.id] = generate_heats_for_round(
                    db, round_obj.id, clear_existing=True
                )
                changed_round_ids.append(round_obj.id)
                continue
            # Too few checked-in racers left for a schedule; fall through and
            # vacate instead — an empty lane beats a ValueError at the desk.

        if advancement.is_round_complete(heat_lanes):
            continue

        vacated = False
        for heat, lanes_ in zip(heats, heat_lanes, strict=True):
            if lanes.is_finished(lanes_):
                continue  # they raced it, or it was skipped: history stands
            modified = False
            for lane in lanes_:
                if lane.racer_id in withdrawn:
                    lane.racer_id = None
                    lane.time = None
                    lane.place = None
                    modified = True
            if modified:
                remaining_racers = lanes.real_racer_ids(lanes_)
                # Nobody races alone (#1022): an ELIMINATION/BALANCED heat
                # left with exactly one real racer is as unrunnable as one
                # left with none — `chunk_heats` already refuses to build a
                # solo heat in the first place, and a withdrawal must not
                # produce one either. Skipping records neither a win nor a
                # loss (`elimination.losses_by_racer` needs two finished
                # lanes to count one), so the extenders below re-field the
                # survivor in the next wave/phase with a clean slate. A PPC
                # heat with one car left is still an ordinary timed run and
                # is deliberately left alone.
                too_few_to_race = (
                    round_obj.scheduling_strategy
                    in (
                        models.SchedulingStrategy.ELIMINATION,
                        models.SchedulingStrategy.BALANCED,
                    )
                    and len(remaining_racers) < 2
                )
                if not remaining_racers or too_few_to_race:
                    for lane in lanes_:
                        lane.skipped = True
                set_heat_lanes(heat, lanes_)
                vacated = True
        if vacated:
            changed_round_ids.append(round_obj.id)
            grown = extend_elimination_round(db, round_obj.id)
            grown += extend_balanced_round(db, round_obj.id)
            if grown:
                new_heats_by_round[round_obj.id] = grown

    db.commit()
    repair_master_running_order(db, race_id, new_heats_by_round)
    return changed_round_ids


def eligible_racer_ids(
    db: Session, race_id: int, racing_group_id: int | None
) -> list[int]:
    """Who a general round's field is drawn from — the same query the generator uses."""
    query = db.query(models.Racer).filter(
        models.Racer.race_id == race_id, models.Racer.car_passed_inspection
    )
    if racing_group_id:
        query = query.filter(models.Racer.racing_group_id == racing_group_id)
    return [racer.id for racer in query.all()]


def _met_counts(
    heat_lanes: Sequence[Sequence[lanes.Lane]], newcomers: Sequence[int]
) -> dict[int, dict[int, int]]:
    """How often each newcomer has already raced each other racer.

    Always zero on a first admission, and not always: a racer admitted late,
    then a second one arriving later still, has a history by then.
    """
    counts: dict[int, dict[int, int]] = {racer: {} for racer in newcomers}
    joining = set(newcomers)
    for heat in heat_lanes:
        racer_ids = lanes.real_racer_ids(heat)
        for racer_id in racer_ids:
            if racer_id not in joining:
                continue
            for other in racer_ids:
                if other != racer_id:
                    counts[racer_id][other] = counts[racer_id].get(other, 0) + 1
    return counts


def usable_lanes_for_race(db: Session, race_id: int) -> list[int]:
    """Which lanes a schedule for this race may use (#171).

    Every lane the track has, less any that are out of service. The one place
    that decides, so taking a lane out of service is a change here rather than
    at each of the four call sites — #48 is the standing reminder about a rule
    that reaches only some of the paths needing it.

    A race with no track gets four lanes, as it always has.
    """
    race = db.query(models.Race).filter(models.Race.id == race_id).first()
    if race is None or race.track is None:
        return [1, 2, 3, 4]

    # `race.track.id` rather than `race.track_id`: the same value, but the
    # checker can see this one is not None after the guard above.
    out_of_service = set(lane_outages_for_track(db, race.track.id))
    return [
        lane
        for lane in range(1, race.track.lane_count + 1)
        if lane not in out_of_service
    ]


def _next_master_order_heat_number(db: Session, race_id: int) -> int:
    """One past the highest ``heat_number`` anywhere in the race, or ``1``
    if it holds none — the same starting point
    `apply_master_running_order`/`repair_master_running_order` give a fresh
    batch of *general*-round heats, reused here for a *championship* round.

    Championship rounds are deliberately left out of the master-order weave
    (`apply_master_running_order`'s own docstring) because their field is
    drawn from the general rounds' standings and cannot run before those
    finish — but every rebuild of one still starts its own numbering back
    at 1, on the unstated assumption that a race never holds more than one
    championship round to collide with. #1076 stage 2's district cell
    (chained championship rounds: a knockout, then a grand final drawing
    from it) broke that assumption — both rounds restarted at 1 and shared
    heat numbers with each other for as long as neither had been raced,
    which the master-running-order sweep's own `_assert_heat_numbers_unique`
    catches. Called only while `Race.master_running_order` is on; every
    other race is unaffected, since a championship round restarting at 1 is
    exactly right when nothing else in the race claims global uniqueness.
    """
    highest = (
        db.query(func.max(models.Heat.heat_number))
        .filter(models.Heat.race_id == race_id)
        .scalar()
    )
    return (highest or 0) + 1


def _reset_heats_in_place(
    db: Session, round_obj: models.Round, p_ids: list[int], usable_lanes: Sequence[int]
) -> bool:
    """Rewrite a round's existing heats instead of replacing the rows (#50).

    Deleting and inserting gives every heat a new id, and invalidation runs on
    *every* earlier result — so a heat the operator is looking at, or that the
    timer has armed, kept being swapped for a different row several times a
    round. Worse on SQLite, which hands the old rowid back when the deleted
    rows were the highest: the id then resolves to a heat holding a different
    field, which is how a run could be recorded against the wrong racers.

    The schedule for a given field size is deterministic, so when the shape has
    not changed the same rows can simply be rewritten. Returns False when the
    heat count differs and the caller has to regenerate properly.

    A multi-run round holds a whole number of runs' worth of heats, so the
    check is divisibility rather than equality (#230): a two-run final of two
    slots has four heats, and rewriting only when the count equalled *one*
    run's worth meant every invalidation fell through to full regeneration —
    which rebuilt a single run, collapsing the final the operator configured.

    Only ever called for a championship round (`_reset_round_to_placeholders`'s
    one caller), which is always `GENERAL` format — an elimination or
    balanced round cannot also be a championship one (`.claude/rules/
    scheduling.md`). So its `algorithm` (#1090) is meaningful here exactly as
    it is in `generate_heats_for_round`, and this goes through the same
    registry rather than calling `scheduling.generate_ppc` unconditionally —
    a championship round scheduled with `ROTATION` must keep rewriting in
    place with `ROTATION`, not silently regress to PPC the moment its field
    is invalidated and rebuilt.

    Takes the `Round` row rather than its id — every caller already has it
    on hand (`_reset_round_to_placeholders`'s three callers each query it
    for their own reasons first), so resolving `algorithm` here used to be
    a second, avoidable `Round` query on every rewrite.
    """
    round_id = round_obj.id
    existing = sorted(
        db.query(models.Heat).filter(models.Heat.round_id == round_id).all(),
        key=lambda h: h.heat_number,
    )
    if not existing:
        return False

    scheduler = SCHEDULERS[round_algorithm(round_obj)]

    # Restarting at 1 is right for the ordinary case — nothing else in the
    # race cares what number a championship round's own placeholders hold.
    # Once master running order is on, it is the one thing that does: a
    # second championship round chained off this one (or off any other)
    # would otherwise restart at 1 too and collide with it, for as long as
    # neither has been raced. See `_next_master_order_heat_number`.
    race_id = existing[0].race_id
    base = 1
    race = db.query(models.Race).filter(models.Race.id == race_id).first()
    if race is not None and race.master_running_order:
        base = _next_master_order_heat_number(db, race_id)

    plans = scheduler.generate(
        p_ids,
        usable_lanes,
        start_heat_number=base,
        rng=_schedule_rng(db, race_id, round_id),
    )
    if not plans or len(existing) % len(plans) != 0:
        return False
    for run in range(1, len(existing) // len(plans)):
        plans += scheduler.generate(
            p_ids,
            usable_lanes,
            start_heat_number=base + len(plans),
            rng=_schedule_rng(db, race_id, round_id, run=run),
        )

    for heat, plan in zip(existing, plans, strict=True):
        # Belt and braces: every path that creates a round numbers its heats
        # `base`..`base + N - 1` (1-based when master running order is off,
        # which is the ordinary case), and `existing` is sorted the same
        # way, so this is usually a no-op. Kept because the alternative is a
        # silent mismatch between a heat's number and its schedule if some
        # other path ever numbers differently.
        heat.heat_number = plan.heat_number
        # Through the ORM, so `lane_sync` projects it into `heat_lanes`.
        set_heat_lanes(
            heat,
            [
                lanes.from_participant(lane_number, participant_id)
                for lane_number, participant_id in plan.assignments
            ],
        )
    db.commit()
    return True


def invalidate_future_rounds(db: Session, race_id: int, current_round_number: int):
    """Reset later championship rounds after a result in this one changes.

    A recorded — or cleared — result moves the standings those rounds were drawn
    from, so their fields go back to placeholders and get re-advanced. A later
    round that has already been raced is left alone; see the rule as written out
    in :mod:`backend.domain.advancement`.

    The reset rewrites the existing heats where it can, so their ids survive —
    see :func:`_reset_heats_in_place`.
    """
    all_rounds = db.query(models.Round).filter(models.Round.race_id == race_id).all()
    usable_lanes = usable_lanes_for_race(db, race_id)

    for r in advancement.rounds_to_invalidate(all_rounds, current_round_number):
        if not advancement.may_rebuild(_round_heat_lanes(db, r.id)):
            continue
        _reset_round_to_placeholders(db, r, round_field_size(db, r), usable_lanes)


def _reset_round_to_placeholders(
    db: Session, round_obj: models.Round, size: int, usable_lanes: Sequence[int]
) -> None:
    """Put an unraced championship round back to ``size`` placeholder slots.

    In place where the shape allows, so heat ids survive (#50), and a full
    regeneration otherwise. The caller has already checked ``may_rebuild``.
    Three paths reset a round this way — the recorded-result cascade, a
    withdrawal, and a hand-picked line-up (#711) — and the first two each
    carried their own copy of these five lines until the third arrived.

    Takes the `Round` row, not its id — every one of the three callers
    already has it, and `_reset_heats_in_place` needs it to resolve
    `algorithm` without a query of its own.
    """
    if size > 0 and _reset_heats_in_place(
        db, round_obj, scheduling.placeholder_ids(size), usable_lanes
    ):
        return
    generate_heats_for_round(
        db, round_obj.id, num_placeholders=size, clear_existing=True
    )


def is_round_complete(db: Session, round_id: int) -> bool:
    """True when every heat in the round has a time for every real racer.

    The growing strategies ask one thing more, because between their waves
    "every scheduled heat is finished" is true while the race is still going
    — treating that as complete would advance a championship field off it.
    An elimination round needs a winner to exist; a balanced round needs its
    configured phases to have been raced.
    """
    heat_lanes = _round_heat_lanes(db, round_id)
    if not advancement.is_round_complete(heat_lanes):
        return False
    round_obj = db.query(models.Round).filter(models.Round.id == round_id).first()
    if (
        round_obj
        and round_obj.scheduling_strategy == models.SchedulingStrategy.ELIMINATION
    ):
        # Filtered to who is still checked in, the same population
        # `extend_elimination_round` fields the next wave from (#313). A car
        # that never loses — every lane it holds is skipped, not raced — sits
        # at zero losses forever; withdrawing it is the operator's only way
        # out, and it must not go on counting as a second car still alive.
        losses = elimination.losses_by_racer(heat_lanes)
        eligible = set(
            eligible_racer_ids(db, round_obj.race_id, round_obj.racing_group_id)
        )
        losses = {
            racer_id: count
            for racer_id, count in losses.items()
            if racer_id in eligible
        }
        return elimination.is_decided(losses, round_obj.elimination_losses or 1)
    if (
        round_obj
        and round_obj.scheduling_strategy == models.SchedulingStrategy.BALANCED
    ):
        apps = balanced.appearances(heat_lanes)
        return bool(apps) and max(apps.values()) >= (round_obj.balanced_phases or 1)
    return True


def populate_round_if_decided(db: Session, round_obj: models.Round) -> bool:
    """Fill a championship round's field, if its source is decided *now*.

    The one place the population question is asked (#48's shape): the
    recorded-result cascade asks it for every later round, and round creation
    asks it for the round just made — a final added after the prelims finished
    has no completion event left to wait for (#248).
    """
    if not round_obj.advancement_source:
        return False
    if round_obj.field_pinned:
        # The operator chose this field by hand (#711); the standings are
        # not consulted. Belt and braces — `rounds_to_invalidate` already
        # keeps a pinned round out of the cascade's list — but `createRound`
        # and the mutations reach here directly, and the pin is the one rule
        # this whole feature exists to protect.
        return False

    rule = advancement.AdvancementRule(
        source=round_obj.advancement_source,
        num_racers=round_obj.advancement_num_racers,
        from_bottom=round_obj.advancement_from_bottom,
    )

    def prior_rounds_complete() -> bool:
        earlier = (
            db.query(models.Round)
            .filter(
                models.Round.race_id == round_obj.race_id,
                models.Round.round_number < round_obj.round_number,
            )
            .all()
        )
        return all(is_round_complete(db, pr.id) for pr in earlier)

    if not advancement.should_populate(
        rule,
        lambda source_id: is_round_complete(db, source_id),
        prior_rounds_complete,
    ):
        return False

    from backend.services import scoring

    winner_ids = scoring.get_advancing_racers(
        db,
        round_obj.race_id,
        round_obj.advancement_source,
        rule.num_racers,
        from_bottom=rule.from_bottom,
    )
    # Putting racers in adds no times, so the round is not complete
    # afterwards and there is nothing to cascade into.
    populate_round_field(db, round_obj.id, winner_ids)
    return True


def trigger_auto_advancements(db: Session, race_id: int, completed_round_id: int):
    """Fill in any championship round whose field is now decided."""
    if not is_round_complete(db, completed_round_id):
        return

    completed_round = (
        db.query(models.Round).filter(models.Round.id == completed_round_id).first()
    )
    if not completed_round:
        return

    all_rounds = (
        db.query(models.Round)
        .filter(models.Round.race_id == race_id)
        .order_by(models.Round.round_number)
        .all()
    )
    future_rounds = advancement.rounds_to_invalidate(
        all_rounds, completed_round.round_number
    )

    for r in future_rounds:
        populate_round_if_decided(db, r)


def set_heat_lanes(heat: models.Heat, heat_lanes: Sequence[lanes.Lane]) -> None:
    """Write a heat's lanes. The one door for them.

    Every write goes through here (#119), which is what let the direction
    change — and then the storage format go — in one place rather than nine.

    The staging is not ceremony. A heat that has just been constructed has no
    id until the session flushes, and the rows need one — so the values are
    left on the instance and ``lane_sync`` writes them when the id exists.
    """
    lane_sync.stage(heat, heat_lanes)


def validate_lane_replacement(
    db: Session, heat: models.Heat, heat_lanes: Sequence[lanes.Lane]
) -> str | None:
    """The first problem with replacing ``heat``'s lanes with ``heat_lanes``,
    or ``None`` if there isn't one (#307, extended by #524, #863).

    ``updateHeatResult`` and ``recordFreeRaceResult`` replace a heat's whole
    lane set with whatever a client sends, and until now nothing checked it
    before it reached the table: an empty list wiped the schedule, a partial
    list dropped the lanes it omitted, and a nonexistent racer id surfaced as
    a raw ``sqlite3.IntegrityError``. This is the guard the armed-heat write
    path already had (``_record_results`` verifies the lane assignment it
    armed with) and the direct edit path did not.

    #490 gave a client its first way to send a *place* directly rather than
    one the server derived from a time, and nothing checked that number
    either: a negative one subtracts under ``POINTS``, where lower wins, and a
    duplicate or out-of-range one is silently wrong. Checked here for the
    same reason the lane-set checks are — this is the boundary a client's
    malformed input actually crosses.

    #863 closes two other impossible payloads: negative recorded times
    (scoring treats ``time <= 0`` as a DNF, so negative time would be first on
    a heat card and penalised in standings; 0 remains the valid DNF marker) and
    the same racer appearing in more than one lane of the same heat.

    Every legitimate caller — the Edit Results modal, the skip button, the
    re-run clear, the timer's own write, the demo seed — builds its payload by
    reading the heat's *current* lanes and returning the same set back
    (`crud.heat_lanes_of`, echoed lane-for-lane), so requiring the sent set to
    match the stored one exactly costs nothing any of them do already. Only
    the operator's raw GraphQL call has no such guarantee, which is exactly
    what this closes.

    Not called from :func:`record_heat_result` or
    :func:`update_free_race_heat_result` themselves: both are also the
    timer's write path, running outside a request on its own session, and a
    validation failure there has nowhere useful to surface — the resolvers are
    the boundary a client's malformed input actually crosses.
    """
    if not heat_lanes:
        return "A heat's lanes cannot be empty."

    dupes = lanes.duplicate_lane_numbers(heat_lanes)
    if dupes:
        return f"Lane {dupes[0]} is assigned to more than one row."

    sent = {lane.lane for lane in heat_lanes}
    existing = {lane.lane for lane in heat_lanes_of(db, heat)}
    if sent != existing:
        missing = sorted(existing - sent)
        extra = sorted(sent - existing)
        detail = "; ".join(
            part
            for part in (
                f"missing lane(s) {missing}" if missing else "",
                f"unknown lane(s) {extra}" if extra else "",
            )
            if part
        )
        return f"The lanes sent don't match this heat's schedule ({detail})."

    dupe_racers = lanes.duplicate_racer_ids(heat_lanes)
    if dupe_racers:
        return "The same racer cannot race in multiple lanes in one heat."

    racer_ids = {lane.racer_id for lane in heat_lanes if lane.racer_id is not None}
    if racer_ids:
        found = {
            row[0]
            for row in db.query(models.Racer.id).filter(
                models.Racer.race_id == heat.race_id,
                models.Racer.id.in_(racer_ids),
            )
        }
        missing_racers = racer_ids - found
        if missing_racers:
            return f"Racer {sorted(missing_racers)[0]} is not part of this heat's race."

    neg_times = lanes.negative_times(heat_lanes)
    if neg_times:
        return "A recorded time cannot be negative."

    # A place has never been validated (#524). It cost nothing while a timer
    # supplied every one of them; #490 lets a person type one directly, and
    # `POINTS` sums places with lower winning, so a bad number here is not
    # merely wrong, it is a reward. Checked here, not in
    # `record_heat_result`/`update_free_race_heat_result` themselves, for the
    # same reason the checks above are: those two are also the timer's write
    # path, running outside a request with nowhere to surface a refusal, and
    # the timer only ever writes places it derived itself.
    below_one = lanes.places_below_one(heat_lanes)
    if below_one:
        return f"Lane {below_one[0]}'s place must be 1 or higher."

    above_field = lanes.places_above_field(heat_lanes)
    if above_field:
        field = len(lanes.real_racer_ids(heat_lanes))
        return (
            f"Lane {above_field[0]}'s place is higher than the {field} "
            "racer(s) in this heat."
        )

    dupe_places = lanes.duplicate_places(heat_lanes)
    if dupe_places:
        return f"Place {dupe_places[0]} is assigned to more than one lane."

    return None


def record_heat_result(
    db: Session,
    heat_id: int,
    heat_lanes: Sequence[lanes.Lane] | None,
    *,
    source: audit.ResultSource,
) -> models.Heat | None:
    """Store a heat's results and re-settle everything downstream of them.

    The cascade runs on *every* result, which is what keeps championship fields
    correct when the operator re-runs a heat mid-round. It is also why this is
    not a plain setter — see issue #8's note about side effects, and issue #7,
    which proposes an explicit session object to own this instead.

    Takes lanes, not a serialized blob. It was the last lane-carrying signature
    in the codebase that spoke the storage format instead of the value, which
    made every caller serialize before calling and left #72 with one more shape
    to change.

    ``source`` is required, and it is keyword-only so it cannot be supplied by
    accident (#219). Results arrive here by two routes — the timer, through its
    own session and outside any request, and a person typing into the override
    box — and only the second is a GraphQL mutation. An audit log built on the
    mutation seam alone therefore records every *correction* to a time and
    never the time it corrected, which is precisely backwards for the dispute
    it exists to settle. Making the argument mandatory is the #48 lesson: a
    rule that depends on each caller remembering reaches only some of them.
    """
    heat = db.query(models.Heat).filter(models.Heat.id == heat_id).first()
    if heat and heat_lanes is not None:
        set_heat_lanes(heat, heat_lanes)
        stamp_recorded(heat, heat_lanes)
        db.commit()
        db.refresh(heat)

        if heat.round:
            invalidate_future_rounds(db, heat.race_id, heat.round.round_number)
            # Before advancement asks whether the round is complete: a round
            # whose schedule grows on results is only complete when its story
            # has ended, and extending it first keeps the two questions from
            # racing each other.
            grown = extend_elimination_round(db, heat.round.id)
            grown += extend_balanced_round(db, heat.round.id)
            if grown:
                repair_master_running_order(db, heat.race_id, {heat.round.id: grown})
            trigger_auto_advancements(db, heat.race_id, heat.round.id)
        elif heat.kind is models.HeatKind.RUN_OFF:
            # (#1015) A run-off has no `round_id` (#550), so the branch above
            # never runs for one — and its result moves the standings exactly
            # as an official one does: it resolves a tie `tiebreak()` (#540)
            # could not settle on its own, and any championship round drawn
            # from those standings may now need a different field. Reuse the
            # same door rather than opening a second one.
            _cascade_after_run_off_result(db, heat.race_id)

        _record_result_audit(db, heat, heat_lanes, source)

    return heat


def _cascade_after_run_off_result(db: Session, race_id: int) -> None:
    """Re-settle championship fields after a run-off changes the standings.

    A run-off is not scheduled *inside* a round (`round_id` is null, #550),
    so there is no "downstream of round N" the way an official result has —
    the standings a run-off might move are not scoped to a position in the
    schedule. This invalidates every championship round in the race rather
    than a suffix of them (round numbers start at 1 — #250 — so 0 is every
    round), then asks :func:`populate_round_if_decided` about each in turn,
    in round order so a chain of championship rounds fills the same way
    :func:`trigger_auto_advancements` already does.

    Safe without knowing which round the run-off's cluster actually came
    from, because of the same rule #248 states for the ordinary cascade:
    population asks about the state of the race *now*, not about which round
    just changed. A round whose own field the run-off never touched simply
    answers "already filled" or "not decided yet" and nothing about it
    changes.
    """
    invalidate_future_rounds(db, race_id, 0)
    all_rounds = (
        db.query(models.Round)
        .filter(models.Round.race_id == race_id)
        .order_by(models.Round.round_number)
        .all()
    )
    for r in all_rounds:
        populate_round_if_decided(db, r)


def _record_result_audit(
    db: Session,
    heat: models.Heat,
    heat_lanes: Sequence[lanes.Lane],
    source: audit.ResultSource,
) -> None:
    """One audit entry for a recorded heat, whichever route it came by.

    The times themselves are not copied in: they are in ``heat_lanes``, which
    is the record, and duplicating them here would make the log a second and
    divergeable copy of the results. What the entry carries is enough to find
    the heat and to know how the numbers got there.
    """
    timed = [lane for lane in heat_lanes if lane.time is not None]
    record_audit(
        db,
        "heatResultRecorded",
        role=(
            audit.ActorRole.SYSTEM.value
            if source is audit.ResultSource.TIMER
            else audit.ActorRole.OPERATOR.value
        ),
        race_id=heat.race_id,
        details={
            "source": source.value,
            "heatId": heat.id,
            "heatNumber": heat.heat_number,
            "lanesTimed": len(timed),
            "skipped": all(lane.skipped for lane in heat_lanes)
            if heat_lanes
            else False,
        },
    )


def auto_number_racers(
    db: Session, race_id: int, racer_ids: list[int] | None = None
) -> int:
    """Assign car numbers to a race's racers, or to just the ones named.

    ``racer_ids`` was annotated ``list[int | None]`` with a default of ``None``
    — the optionality had been written one level too deep, so the signature
    said "a list that may contain nothing" and meant "no list". Both callers
    pass either a `list[int]` or nothing at all.

    Numbers held by racers *outside* the set being numbered are never
    reused (#739) — numbering a partial selection used to restart counting
    from the race's own start number as though the roster were empty, so a
    subset could be handed numbers other racers still held. Numbers already
    held by a racer *inside* the set are freed for reassignment, since every
    racer in the set is about to be renumbered anyway — that is what lets
    `populate.generate_fake_racers` (#740) call this with just the racers it
    created and get a clean, non-colliding sequence without disturbing
    anyone already on the roster.

    A racer with no racing group under ``PER_GROUP`` has no range to draw
    from and is left unnumbered, same as before — there is deliberately no
    number to invent for them. Likewise a group whose range is exhausted
    stops assigning once it runs out; the racers past that point stay
    unnumbered rather than spilling into another group's range.
    """
    race = db.query(models.Race).filter(models.Race.id == race_id).first()
    if not race:
        return 0

    query = db.query(models.Racer).filter(models.Racer.race_id == race_id)
    if racer_ids is not None:
        query = query.filter(models.Racer.id.in_(racer_ids))

    racers = query.all()
    if not racers:
        return 0

    updated_count = 0

    # Numbers already spoken for by racers *not* in this call — every racer
    # being numbered here is about to get a (possibly new) number, so their
    # own current one is free to hand back out rather than blocking itself.
    being_numbered = {r.id for r in racers}
    taken: set[int] = {
        num
        for (rid, num) in db.query(models.Racer.id, models.Racer.car_number)
        .filter(
            models.Racer.race_id == race_id,
            models.Racer.car_number.isnot(None),
        )
        .all()
        if rid not in being_numbered and num is not None
    }

    if race.car_numbering_strategy == models.CarNumberingStrategy.GLOBAL:
        # Sort by ID to ensure stable ordering, or last name? Let's do ID (entry order)
        # Or maybe sort by Last Name, First Name
        racers.sort(key=lambda r: (r.last_name, r.first_name))

        current_number = race.global_start_number or 1
        for racer in racers:
            while current_number in taken:
                current_number += 1
            racer.car_number = current_number
            taken.add(current_number)
            current_number += 1
            updated_count += 1

    elif race.car_numbering_strategy == models.CarNumberingStrategy.PER_GROUP:
        # Organization racers by RacingGroup
        # We need to get all racing groups for this race to know ranges
        racing_groups = (
            db.query(models.RacingGroup)
            .filter(models.RacingGroup.race_id == race_id)
            .all()
        )
        racing_group_map = {d.id: d for d in racing_groups}

        # Pre-bucket racers
        racing_group_racers: dict[int, list[models.Racer]] = {}
        unassigned_racers: list[models.Racer] = []

        for racer in racers:
            if racer.racing_group_id:
                if racer.racing_group_id not in racing_group_racers:
                    racing_group_racers[racer.racing_group_id] = []
                racing_group_racers[racer.racing_group_id].append(racer)
            else:
                # No group, no range to draw from — left unnumbered, same as
                # a group with no configured range below (#739).
                unassigned_racers.append(racer)

        # Assign numbers per RacingGroup
        for racing_group_id, group_racers in racing_group_racers.items():
            racing_group = racing_group_map.get(racing_group_id)
            if not racing_group or racing_group.car_number_range_start is None:
                continue  # Skip if no config

            # Sort
            group_racers.sort(key=lambda r: (r.last_name, r.first_name))

            current = racing_group.car_number_range_start
            limit = racing_group.car_number_range_end

            for racer in group_racers:
                while current in taken:
                    current += 1
                if limit is not None and current > limit:
                    break  # Stop assigning once the range is exhausted;
                    # the rest stay unnumbered for the operator to notice.

                racer.car_number = current
                taken.add(current)
                current += 1
                updated_count += 1

    else:
        # MANUAL or Unset - do nothing
        return 0

    db.commit()
    return updated_count


def _write_heat_numbers(db: Session, update_map: dict[int, int]) -> list[models.Heat]:
    """Write ``heat_number`` for a set of heats and commit. The one door.

    Shared by :func:`reorder_heats` (one round, an operator's drag) and
    :func:`apply_master_running_order` (several rounds, a generated order) —
    both ultimately do the same thing: point ``Heat.heat_number``, the
    running order, at new values and persist them. Neither writes a heat row
    a second way; the difference between the two callers is entirely in what
    they are allowed to reorder, checked before this is reached.
    """
    from fastapi import HTTPException

    if not update_map:
        return []

    heats = db.query(models.Heat).filter(models.Heat.id.in_(update_map.keys())).all()
    if len(heats) != len(update_map):
        raise HTTPException(status_code=404, detail="One or more heat IDs not found")

    for heat in heats:
        heat.heat_number = update_map[heat.id]

    db.commit()

    for heat in heats:
        db.refresh(heat)

    return sorted(heats, key=lambda h: h.heat_number)


def reorder_heats(db: Session, heat_updates: list[dict]) -> list[models.Heat]:
    """
    Reorder heats within a round by updating their heat_number.

    Args:
        db: Database session
        heat_updates: List of dicts with 'heat_id' and 'new_heat_number'

    Returns:
        List of updated Heat objects

    Raises:
        HTTPException: If heats belong to different rounds or heat IDs are invalid
    """
    from fastapi import HTTPException

    if not heat_updates:
        return []

    # Fetch all heats by ID up front, only to check they share a round — the
    # drag-and-drop schedule screen reorders within one round at a time, and
    # this is the one caller that enforces that. `apply_master_running_order`
    # deliberately does not, since spanning rounds is the whole point of it.
    heat_ids = [update["heat_id"] for update in heat_updates]
    heats = db.query(models.Heat).filter(models.Heat.id.in_(heat_ids)).all()

    if len(heats) != len(heat_ids):
        raise HTTPException(status_code=404, detail="One or more heat IDs not found")

    round_ids = {heat.round_id for heat in heats}
    if len(round_ids) > 1:
        raise HTTPException(
            status_code=400, detail="Cannot reorder heats from different rounds"
        )

    update_map = {
        update["heat_id"]: update["new_heat_number"] for update in heat_updates
    }
    return _write_heat_numbers(db, update_map)


def apply_master_running_order(db: Session, race_id: int) -> list[models.Heat]:
    """Interleave every current round's *pending* heats into one running order.

    "Pending" is exactly `recorded_at is None` (#59) — a heat's spot in
    history is `recorded_at`, and that stays untouched. A recorded heat's own
    `heat_number` is therefore never rewritten here: an announcer who has
    already called heat 6 must find heat 6 unchanged.

    Each round contributes its own pending heats, in their existing order, as
    one `running_order.GroupSchedule` — `domain/running_order.py` decides how
    to weave the rounds together, not this function. `round.id` breaks ties
    between rounds whose credit comes out equal (see `interleave`'s
    docstring); it means nothing else here.

    New numbers are written through `_write_heat_numbers`, the same door
    `reorder_heats` uses, starting one past the highest `heat_number` this
    race has anywhere — recorded or pending, in every round — so a
    newly-assigned number can never collide with a heat that already has a
    place in some round's own history.

    Championship rounds are left out of the weave entirely. Their field is
    drawn from the general rounds' standings, so they cannot meaningfully run
    before those finish — and `_reset_heats_in_place` renumbers a
    championship round's heats 1..N on every rebuild, so a master number
    written onto one would not survive the first preliminary result recorded
    after it. The execution surfaces put them after every general round
    instead (`running_order.execution_sort_key`), untouched.
    """
    all_heats = get_heats(db, race_id)
    if not all_heats:
        return []

    pending = []
    for h in all_heats:
        if h.recorded_at is not None:
            continue
        assert h.round is not None  # get_heats excludes free heats (#6)
        if h.round.advancement_source is None:
            pending.append(h)
    if not pending:
        return []

    lanes_by_heat = lanes_for_heats(db, pending)

    groups: dict[int, list[running_order.HeatEntry[int]]] = {}
    for heat, heat_lanes in zip(pending, lanes_by_heat, strict=True):
        assert heat.round_id is not None  # get_heats excludes free heats (#6)
        groups.setdefault(heat.round_id, []).append(
            running_order.HeatEntry(
                handle=heat.id,
                racer_ids=frozenset(lanes.real_racer_ids(heat_lanes)),
            )
        )

    schedules = [
        running_order.GroupSchedule(group_id=round_id, heats=entries)
        for round_id, entries in groups.items()
    ]
    order = running_order.interleave(schedules)

    base = max(h.heat_number for h in all_heats) + 1
    update_map = {heat_id: base + position for position, heat_id in enumerate(order)}
    return _write_heat_numbers(db, update_map)


def repair_master_running_order(
    db: Session, race_id: int, new_heats_by_round: dict[int, list[models.Heat]]
) -> list[models.Heat]:
    """Fold heats a mid-event change just created into the running order.

    (#549, stage 3)

    Called from every seam that changes a group's heat count while a race
    is under way — :func:`admit_late_racers` (#172),
    :func:`apply_outages_to_scheduled_heats` (#171) and
    :func:`withdraw_absent_racers` (#228), which each regenerate a round
    wholesale when nothing has been raced, and :func:`record_heat_result`
    (via `extend_elimination_round`/`extend_balanced_round`), which appends a
    wave or phase to an elimination or balanced round on every recorded
    result — the third seam #1019 found, alongside a part-way admission and
    a shrinking track's own outage, that appends rather than rebuilds. None
    of these is hooked by reaching into :func:`generate_heats_for_round`
    itself, which several of them call for the "nothing raced" case: that
    function also serves `regenerateRound`, `createRoundWizard` and every
    scheduling-strategy's first wave/phase, none of which is a mid-event
    cascade this issue is about, so hooking it would repair far more than
    the seams named above. Each caller instead
    passes exactly the heats *it* just created — `record_heat_result` a
    single round's fresh wave, the other three whatever rounds their own
    cascade actually touched.

    `new_heats_by_round` is empty on a call that changed nothing (an outage
    that only vacated lanes, an admission with no eligible latecomer), and an
    empty map is a no-op — which is what makes repeated repair idempotent:
    calling it again with nothing new to fold in touches no row. It is also a
    no-op when `Race.master_running_order` is off, so every existing race
    (the flag's default) is entirely unaffected by this function existing.

    This is append-and-repair, not `applyMasterRunningOrder`'s regenerate.
    Every heat that already existed before this call — recorded or still
    pending, whether or not it has ever been through an interleave — keeps
    the `heat_number` it already had: this function never assigns a new
    heat_number to a heat it did not just receive as an input. That is what
    protects an armed heat, the same rule elimination's wave growth already
    follows (#50) — the only heats eligible for a new number here did not
    exist for the operator to have armed, so there is nothing to disarm and
    no `_revalidate_timers` call is needed (unlike a rebuild that reassigns
    lanes on an *existing* heat, this only ever touches `heat_number` on rows
    nobody could have staged before this function ran).

    Several rounds can each contribute a new wave in the same call — e.g. two
    dens both admit a latecomer through one `bulkCheckIn` — and their new
    heats are woven together by `running_order.interleave`, the same
    algorithm `applyMasterRunningOrder` uses for a whole race, scoped here to
    only what is actually new. A physical insertion between two existing
    heat_number values is not attempted: an integer column has no gap to put
    a heat in without shifting its neighbours, which is exactly the
    renumbering this function exists to avoid. So the new heats are placed
    after the highest `heat_number` the race holds anywhere, in the order
    `interleave` gives them — proportional pacing and no-consecutive-car
    apply to how the *new* heats are woven together, not retroactively to
    heats already on the board.
    """
    new_heats = [heat for heats in new_heats_by_round.values() for heat in heats]
    if not new_heats:
        return []

    race = db.query(models.Race).filter(models.Race.id == race_id).first()
    if race is None or not race.master_running_order:
        return []

    # Championship rounds stay out of the master order, exactly as
    # `apply_master_running_order` keeps them out: the execution surfaces run
    # them after every general round, and the advancement cascade renumbers
    # their heats 1..N on every rebuild anyway.
    def _is_general(heats: list[models.Heat]) -> bool:
        round_obj = heats[0].round
        assert round_obj is not None  # cascade heats always belong to a round
        return round_obj.advancement_source is None

    new_heats_by_round = {
        round_id: heats
        for round_id, heats in new_heats_by_round.items()
        if heats and _is_general(heats)
    }
    new_heats = [heat for heats in new_heats_by_round.values() for heat in heats]
    if not new_heats:
        return []

    new_lanes = lanes_for_heats(db, new_heats)
    lanes_by_id = {
        heat.id: heat_lanes
        for heat, heat_lanes in zip(new_heats, new_lanes, strict=True)
    }

    schedules = [
        running_order.GroupSchedule(
            group_id=round_id,
            heats=[
                running_order.HeatEntry(
                    handle=heat.id,
                    racer_ids=frozenset(lanes.real_racer_ids(lanes_by_id[heat.id])),
                )
                for heat in heats
            ],
        )
        for round_id, heats in new_heats_by_round.items()
    ]
    order = running_order.interleave(schedules)

    all_heats = get_heats(db, race_id)
    base = max(h.heat_number for h in all_heats) + 1
    update_map = {heat_id: base + position for position, heat_id in enumerate(order)}
    return _write_heat_numbers(db, update_map)


def bulk_delete_racers(db: Session, race_id: int, racer_ids: list[int]):
    """Delete a batch of racers, all of them expected to belong to `race_id`.

    Scoped to `race_id` since #743: a stray id belonging to a different race
    is a no-op rather than a write — belt and braces alongside the resolver's
    own refusal (`api/schema.py`'s `_race_id_for_racers`) of a list that
    spans more than one race in the first place, which is what stops a
    locked race's racer from being deleted by hiding its id behind one from
    any unlocked race.
    """
    from collections import defaultdict

    racers = (
        db.query(models.Racer)
        .filter(models.Racer.id.in_(racer_ids), models.Racer.race_id == race_id)
        .all()
    )
    by_race: dict[int, set[int]] = defaultdict(set)
    for r in racers:
        by_race[r.race_id].add(r.id)

    # Which rounds may be rebuilt has to be decided *first*, because vacating a
    # lane clears its time — and a round with no times left looks like a round
    # that was never raced. Asking afterwards regenerates a started round and
    # destroys the results it was meant to protect.
    rebuildable = [
        r
        for race_id in by_race
        for r in db.query(models.Round).filter(models.Round.race_id == race_id)
        if advancement.may_rebuild(_round_heat_lanes(db, r.id))
    ]

    # Vacate before the racers go, not after. A lane can only be matched to a
    # doomed racer while the racer is still there: `ON DELETE SET NULL` (#125)
    # nulls `heat_lanes.racer_id` the moment the delete lands, so anything
    # looking afterwards has nothing left to match on.
    #
    # `by_race` only ever holds one key now that `racers` above is scoped to
    # `race_id` — kept as a loop over a dict rather than a single call so a
    # future loosening of that scope fails toward "vacates more than one
    # race" rather than silently reintroducing an unscoped one.
    for group_race_id, ids in by_race.items():
        _vacate_lanes(db, ids, group_race_id)
    db.commit()

    # Regeneration has to see the racers gone, so that it fields the pool that
    # is actually left.
    db.query(models.Racer).filter(
        models.Racer.id.in_(racer_ids), models.Racer.race_id == race_id
    ).delete(synchronize_session=False)
    for r in racers:
        if r in db:
            db.expunge(r)
    db.commit()

    # A round that was raced keeps the holes the vacating left; only the rest
    # are rebuilt. A general round asks the field for at least two racers and
    # raises if it can't have them (#310) — the deletes above are already
    # committed by this point, so that exception must never reach the caller.
    # `withdraw_absent_racers` hits the identical situation (checked-in count
    # drops below two) and falls back to leaving the round on its vacated
    # holes instead of regenerating; do the same here rather than raising.
    for round_obj in rebuildable:
        if round_obj.advancement_source is None:
            eligible = eligible_racer_ids(
                db, round_obj.race_id, round_obj.racing_group_id
            )
            if len(eligible) < 2:
                continue
        generate_heats_for_round(db, round_obj.id, clear_existing=True)
    db.commit()


def bulk_clear_car_numbers(db: Session, race_id: int, racer_ids: list[int]):
    """Clear car numbers for a batch of racers, all expected to belong to
    `race_id`.

    Scoped since #743, the same reasoning as `bulk_delete_racers` above: a
    stray id from a different race matches nothing here rather than being
    silently cleared.
    """
    db.query(models.Racer).filter(
        models.Racer.id.in_(racer_ids), models.Racer.race_id == race_id
    ).update({models.Racer.car_number: None}, synchronize_session=False)
    db.commit()


def bulk_check_in_racers(
    db: Session, race_id: int, racer_ids: list[int], passed_inspection: bool = True
):
    """Bulk update check-in status for racers, all expected to belong to
    `race_id`. Scoped since #743 — see `bulk_delete_racers`."""
    db.query(models.Racer).filter(
        models.Racer.id.in_(racer_ids), models.Racer.race_id == race_id
    ).update(
        {models.Racer.car_passed_inspection: passed_inspection},
        synchronize_session=False,
    )
    db.commit()


def bulk_set_excluded_from_standings(
    db: Session, race_id: int, racer_ids: list[int], excluded: bool = True
) -> None:
    """Bulk set whether racers race but are not ranked (#548).

    Unlike :func:`bulk_check_in_racers`, this touches nothing but the flag
    itself — check-in still decides who fields in a heat, so there is no
    schedule to rebuild here. Scoped to `race_id` since #743, the same
    reasoning as `bulk_delete_racers` above.
    """
    db.query(models.Racer).filter(
        models.Racer.id.in_(racer_ids), models.Racer.race_id == race_id
    ).update(
        {models.Racer.excluded_from_standings: excluded},
        synchronize_session=False,
    )
    db.commit()


def create_free_race_heat(
    db: Session,
    race_id: int,
    lane_assignments: list[lanes.Lane],
) -> models.Heat:
    """Create a free race heat from the given lane assignments.

    The assignments go straight into ``lane_results`` with no times, exactly as
    a generated official heat does. "Has this been run" is then one question for
    both kinds — whether any lane holds a time (#6).

    Takes lanes rather than dicts so it goes through ``lanes.serialize`` like
    every other write. It used to ``json.dumps`` its own dicts, which is a
    second copy of the codec in the two places #72 has to change.

    Validated before anything is written (#882) — the same shape
    :func:`create_run_off_heat` checks for the same reason, since a free
    heat is exactly as much "not part of a generated round's schedule" as a
    run-off is. ``Query.randomFreeRaceLanes`` already narrows its own draw to
    ``usable_lanes_for_race`` and to checked-in racers of this race; nothing
    enforced the same on the write that persists one, so a stale cached lane
    list or a hand-built payload could name a lane out of service, a lane
    past the track, a racer belonging to a different race, or the same racer
    twice. The racer case is the worst of these: it makes the heat
    permanently unrecordable, since ``recordFreeRaceResult`` only discovers
    it afterwards through ``validate_lane_replacement``.
    """
    from datetime import datetime

    race = db.query(models.Race).filter(models.Race.id == race_id).first()
    if race is None:
        raise ValueError(f"Race {race_id} does not exist.")

    # An empty list is deliberately allowed through — `prepareHeat`'s
    # anonymous-arm fallback is tested against exactly that shape (a free
    # heat that somehow holds no rows at all), and there is nothing about a
    # missing lane to validate.
    dupe_lanes = lanes.duplicate_lane_numbers(lane_assignments)
    if dupe_lanes:
        raise ValueError(f"Lane {dupe_lanes[0]} is assigned to more than one row.")

    usable = set(usable_lanes_for_race(db, race_id))
    bad_lanes = sorted({a.lane for a in lane_assignments} - usable)
    if bad_lanes:
        raise ValueError(f"Lane {bad_lanes[0]} is not usable on this track.")

    racer_ids = [a.racer_id for a in lane_assignments if a.racer_id is not None]
    if len(racer_ids) != len(set(racer_ids)):
        raise ValueError("The same racer cannot be in two lanes at once.")

    if racer_ids:
        checked_in = {
            row[0]
            for row in db.query(models.Racer.id).filter(
                models.Racer.id.in_(racer_ids),
                models.Racer.race_id == race_id,
                models.Racer.car_passed_inspection.is_(True),
            )
        }
        missing_racers = set(racer_ids) - checked_in
        if missing_racers:
            raise ValueError(
                f"Racer {sorted(missing_racers)[0]} is not a checked-in racer "
                "in this race."
            )

    heat = models.Heat(
        race_id=race_id,
        round_id=None,
        kind=models.HeatKind.FREE,
        heat_number=_next_free_heat_number(db, race_id),
        created_at=datetime.now(UTC).isoformat(),
    )
    set_heat_lanes(heat, lane_assignments)
    db.add(heat)
    db.commit()
    db.refresh(heat)
    return heat


def _next_free_heat_number(db: Session, race_id: int) -> int:
    """Free heats have no round, so this is only a label — but it should count."""
    highest = (
        db.query(func.max(models.Heat.heat_number))
        .filter(
            models.Heat.race_id == race_id,
            models.Heat.kind == models.HeatKind.FREE,
        )
        .scalar()
    )
    return (highest or 0) + 1


def get_free_race_heat(db: Session, heat_id: int) -> models.Heat | None:
    """One free race heat by id.

    The ``kind`` check is not paranoia: it is what stops a free-race mutation
    reaching an official heat now that they share an id space. Before #6 the two
    tables had overlapping ids and this went wrong for real (#4).
    """
    return (
        db.query(models.Heat)
        .filter(
            models.Heat.id == heat_id,
            models.Heat.kind == models.HeatKind.FREE,
        )
        .first()
    )


def update_free_race_heat_result(
    db: Session,
    heat_id: int,
    lane_results: list[lanes.Lane],
    *,
    source: audit.ResultSource,
) -> models.Heat | None:
    """Record results for a free race heat.

    Lanes rather than dicts, for the same reason as
    :func:`create_free_race_heat` — one codec, in ``domain/lanes.py``.

    ``source`` for the same reason as :func:`record_heat_result`: an exhibition
    run reaches the database by the same two routes, and the log should be able
    to say which.
    """
    heat = get_free_race_heat(db, heat_id)
    if heat is None:
        return None
    set_heat_lanes(heat, lane_results)
    stamp_recorded(heat, lane_results)
    db.commit()
    db.refresh(heat)
    _record_result_audit(db, heat, lane_results, source)
    return heat


def get_free_race_heats(
    db: Session,
    race_id: int,
    limit: int = 10,
) -> list[models.Heat]:
    """The most recent free race heats for a race, newest first."""
    return (
        db.query(models.Heat)
        .filter(
            models.Heat.race_id == race_id,
            models.Heat.kind == models.HeatKind.FREE,
        )
        .order_by(models.Heat.id.desc())
        .limit(limit)
        .all()
    )


def create_run_off_heat(
    db: Session,
    race_id: int,
    settles_round_id: int | None,
    racer_ids: Sequence[int],
) -> models.Heat:
    """Create a run-off heat to settle a tie (#550).

    Mirrors :func:`create_free_race_heat`'s shape almost exactly — a heat
    with no ``round_id``, its lane assignments written through the one door
    (:func:`set_heat_lanes`) — because a run-off is exactly as much "not part
    of a generated round's schedule" as a free heat is. The one thing it adds
    is ``settles_round_id``, which names the cut it is racing to decide.

    Lanes are assigned automatically, one tied racer per usable lane, in the
    order given — the whole point is that these specific cars race each
    other once, not that the operator picks who stands where. Raises if
    there are duplicate racers, fewer than two racers (nothing to break a tie
    between), or more racers than usable lanes (nowhere to put them).

    Two more checks, kept separate because they are different facts and want
    different fixes (#901): a racer id that names nobody in this race at all
    (a stale id, or one from a different race), and a racer who belongs to
    the race but has not passed inspection — which includes a *withdrawn*
    racer, since un-checking a car leaves its results on the leaderboard
    (#228) and so leaves it visible in a tied cluster on the Standings page,
    exactly where the operator clicks "Start run-off". A run-off is a heat
    yet to run, and the rule is the same one `get_advancing_racers` already
    follows for a championship field: a slot in a race yet to run never goes
    to a car that has left the building. Refusing is deliberate rather than
    silently dropping the racer from the heat — the operator asked to settle
    a *specific* tie, and quietly racing a smaller one would settle a
    different question than the one they clicked.

    A ``settles_round_id`` naming a round from a *different* race is refused
    too (#1023): ``run_off_heats_settling`` is scoped to one race, so a
    cross-race value would never be found again — the heat would sit forever
    as an orphan, showing "Racing off" on the audience displays with no
    placement it could ever resolve to, since nothing would ever ask
    ``run_off_contested_rank`` about a round in another race.
    """
    if len(racer_ids) != len(set(racer_ids)):
        raise ValueError("Duplicate racers are not allowed in a run-off.")
    if len(set(racer_ids)) < 2:
        raise ValueError("A run-off needs at least two racers.")
    usable = sorted(usable_lanes_for_race(db, race_id))
    if len(racer_ids) > len(usable):
        raise ValueError("More tied racers than usable lanes.")

    if settles_round_id is not None:
        settles_round = (
            db.query(models.Round).filter(models.Round.id == settles_round_id).first()
        )
        if settles_round is None or settles_round.race_id != race_id:
            raise ValueError(
                "The round this run-off settles does not belong to this race."
            )

    racers_by_id = {
        racer.id: racer
        for racer in db.query(models.Racer)
        .filter(models.Racer.id.in_(racer_ids), models.Racer.race_id == race_id)
        .all()
    }
    missing_ids = sorted(set(racer_ids) - racers_by_id.keys())
    if missing_ids:
        # There is no row left to name — the id is stale or from another
        # race — so there is nothing to say beyond that, and a bare database
        # id is not something a volunteer can act on (#867's shape, one step
        # further: not a column name this time, but a number with no
        # meaning outside a debugger).
        raise ValueError("One of the tied racers does not belong to this race.")

    not_checked_in = [
        racers_by_id[racer_id]
        for racer_id in racer_ids
        if not racers_by_id[racer_id].car_passed_inspection
    ]
    if not_checked_in:
        racer = not_checked_in[0]
        label = f"{racer.first_name} {racer.last_name}".strip() or f"racer #{racer.id}"
        raise ValueError(
            f"{label} is not checked in, so this tie cannot be settled by "
            "racing them. Check them back in, or settle it another way — "
            "correct a time, or start a run-off among only the racers who "
            "are still checked in."
        )

    assignments = [
        lanes.Lane(lane=lane_num, racer_id=racer_id)
        for lane_num, racer_id in zip(usable, racer_ids, strict=False)
    ]
    heat = models.Heat(
        race_id=race_id,
        round_id=None,
        settles_round_id=settles_round_id,
        kind=models.HeatKind.RUN_OFF,
        heat_number=_next_run_off_heat_number(db, race_id),
        created_at=datetime.now(UTC).isoformat(),
    )
    set_heat_lanes(heat, assignments)
    db.add(heat)
    db.commit()
    db.refresh(heat)
    return heat


def _next_run_off_heat_number(db: Session, race_id: int) -> int:
    """Run-off heats have no round, so this is only a label (#550) — the same
    reasoning as :func:`_next_free_heat_number`."""
    highest = (
        db.query(func.max(models.Heat.heat_number))
        .filter(
            models.Heat.race_id == race_id,
            models.Heat.kind == models.HeatKind.RUN_OFF,
        )
        .scalar()
    )
    return (highest or 0) + 1


def get_run_off_heat(db: Session, heat_id: int) -> models.Heat | None:
    """One run-off heat by id — the same ``kind`` guard `get_free_race_heat`
    uses, for the same reason (#4, #6): heat ids are shared across kinds."""
    return (
        db.query(models.Heat)
        .filter(
            models.Heat.id == heat_id,
            models.Heat.kind == models.HeatKind.RUN_OFF,
        )
        .first()
    )


def run_off_heats_for_race(db: Session, race_id: int) -> list[models.Heat]:
    """Every run-off heat on a race (#550), for the GraphQL field that lists
    them all — the standings page and the schedule each filter this by their
    own `settlesRoundId` client-side."""
    return (
        db.query(models.Heat)
        .filter(
            models.Heat.race_id == race_id,
            models.Heat.kind == models.HeatKind.RUN_OFF,
        )
        .order_by(models.Heat.id)
        .all()
    )


def run_off_heats_settling(
    db: Session, race_id: int, settles_round_id: int | None
) -> list[models.Heat]:
    """A race's run-off heats scoped to exactly one standings view (#550).

    ``settles_round_id=None`` is a real, meaningful filter here — the race's
    *overall* standings, the same thing ``get_leaderboard``'s own
    ``round_id`` parameter means when absent — not "don't filter"; that is
    what :func:`run_off_heats_for_race` is for.
    """
    return (
        db.query(models.Heat)
        .filter(
            models.Heat.race_id == race_id,
            models.Heat.kind == models.HeatKind.RUN_OFF,
            models.Heat.settles_round_id == settles_round_id,
        )
        .order_by(models.Heat.id)
        .all()
    )


def delete_run_off_heat(db: Session, heat_id: int) -> bool:
    """Delete a run-off heat. Only if it hasn't been run.

    Mirrors :func:`delete_free_race_heat` — the operator's way to undo a
    run-off created by mistake, before anyone has raced it. A recorded one
    stands, the same as any other heat with results: this module's write
    path is one door, and that door does not include silently discarding a
    result.
    """
    heat = get_run_off_heat(db, heat_id)
    if heat:
        if lanes.has_results(heat_lanes_of(db, heat)):
            raise ValueError("Cannot delete run-off heat: it has results.")

        # See `delete_round`'s identical call for why.
        from backend.services import replays as replays_service

        replays_service.discard_rows_for_deleted_heats(db, [heat.id])

        db.delete(heat)
        db.commit()
        return True
    return False


def get_random_lane_assignments(
    db: Session,
    race_id: int,
    lane_numbers: Sequence[int],
    shuffle: int = 0,
) -> list[dict]:
    """
    Randomly select ``len(lane_numbers)`` checked-in racers and return lane
    assignments over exactly those lanes. If fewer racers are checked in than
    there are lanes, fill the remainder with empty slots (racer_id=None).

    Takes the lanes themselves rather than a count (#303) — a race with a
    lane out of service, or an operator's temporary per-lane disable on the
    Free Race screen, has to draw over the lanes that are actually usable,
    and a bare count cannot say which those are. ``lane_numbers`` need not be
    contiguous or start at 1.

    ``shuffle`` is which draw this is — 0 for the one a screen opens on, then
    1, 2, ... for each Re-shuffle. It is part of the key because the draw may
    be seeded, and a key naming only the race gives every draw the same answer:
    on the public demo, which sets ``TRUSTYTRACK_DEMO_SEED``, that made
    Re-shuffle a button that could not change anything.
    """
    # Ordered because the shuffle below may be seeded (`demo_seed`): a shuffle
    # is only as repeatable as the order of what it shuffles, and a query
    # without ORDER BY promises none. `lane_numbers` is sorted for the same
    # reason (#240) — a caller may hand it over as a set.
    pool = (
        db.query(models.Racer)
        .filter(models.Racer.race_id == race_id, models.Racer.car_passed_inspection)
        .order_by(models.Racer.id)
        .all()
    )
    lanes_sorted = sorted(lane_numbers)
    race = db.query(models.Race).filter(models.Race.id == race_id).first()
    demo_seed.generator(
        f"free-race lanes:{race.name if race else race_id}:{shuffle}"
    ).shuffle(pool)
    selected = pool[: len(lanes_sorted)]

    assignments = []
    for i, lane in enumerate(lanes_sorted):
        racer_id = selected[i].id if i < len(selected) else None
        assignments.append({"lane": lane, "racer_id": racer_id})
    return assignments


def bulk_move_racers_to_racing_group(
    db: Session, race_id: int, racer_ids: list[int], racing_group_id: int | None
):
    """Reassign racers to a racing group, or to none.

    `racer_ids` are all expected to belong to `race_id`; scoped since #743,
    the same reasoning as `bulk_delete_racers` above. `racing_group_id` is
    the call's own argument rather than a per-row value, so a group from a
    different race is refused outright (#804) rather than skipped per row
    the way a stray racer id is.
    """
    _validate_racing_group_membership(db, race_id, racing_group_id)
    db.query(models.Racer).filter(
        models.Racer.id.in_(racer_ids), models.Racer.race_id == race_id
    ).update({"racing_group_id": racing_group_id}, synchronize_session=False)
    db.commit()


# --------------------------------------------------------------------------- #
# Awards (#170)                                                                #
# --------------------------------------------------------------------------- #
#
# A recipient is never stored for a SPEED award — `services/awards.py` computes
# it from the standings each time. What is stored here is the rule.


def get_awards(db: Session, race_id: int) -> list[models.Award]:
    """A race's awards in presentation order.

    Ordered by `sort_order` then `id`, so awards created before anybody set an
    order still come back in a stable sequence rather than whatever the database
    happens to return.
    """
    return (
        db.query(models.Award)
        .filter(models.Award.race_id == race_id)
        .order_by(models.Award.sort_order, models.Award.id)
        .all()
    )


def _next_award_sort_order(db: Session, race_id: int) -> int:
    highest = (
        db.query(func.max(models.Award.sort_order))
        .filter(models.Award.race_id == race_id)
        .scalar()
    )
    return 0 if highest is None else int(highest) + 1


def _validate_racing_group_membership(
    db: Session, race_id: int, racing_group_id: int | None
) -> None:
    """Refuse a racing group that does not belong to this race (#759, #804).

    The foreign key only proves the row exists *somewhere* — a stray id left
    over from a form that had not yet noticed the operator switched races,
    or a hand-built GraphQL call, is otherwise accepted. Shared by
    `_validate_award_membership` (an award's own `racing_group_id`, #759) and
    every place a racer's `racing_group_id` is written directly (#804):
    `create_racer`, `update_racer` and `bulk_move_racers_to_racing_group`. An
    id that does not exist at all is a different, pre-existing question (the
    database's own foreign key refuses it); this only refuses one that
    exists in the wrong race.
    """
    if racing_group_id is not None:
        owner = (
            db.query(models.RacingGroup.race_id)
            .filter(models.RacingGroup.id == racing_group_id)
            .scalar()
        )
        if owner is not None and owner != race_id:
            # `racing_group_id` is the GraphQL argument name, not a word a
            # volunteer should read (#867) — say it with the resolved
            # terminology, the same as `delete_racing_group`'s own refusals.
            word = _racing_group_word(db, race_id)
            raise ValueError(f"That {word} belongs to a different race.")


def _validate_award_membership(
    db: Session,
    race_id: int,
    racing_group_id: int | None,
    racer_id: int | None,
) -> None:
    """Refuse a den or racer that does not belong to this award's own race
    (#759).

    Resolving a den or racer from a different race would silently and
    permanently show no recipient with nothing saying why.

    Checked regardless of the award's own `kind`: a client can set both
    `racing_group_id` and `racer_id` in the same payload, and it is
    `_clear_fields_of_other_kind` — called *after* this — that decides which
    one actually survives.
    """
    _validate_racing_group_membership(db, race_id, racing_group_id)
    if racer_id is not None:
        owner = (
            db.query(models.Racer.race_id).filter(models.Racer.id == racer_id).scalar()
        )
        if owner is not None and owner != race_id:
            raise ValueError("That racer belongs to a different race.")


def create_award(db: Session, race_id: int, award: schemas.AwardCreate) -> models.Award:
    """Add an award, at the end of the running order unless told otherwise.

    The fields that do not belong to the kind are cleared rather than trusted:
    a `SPECIAL` award with a `source` would resolve as neither one thing nor the
    other in `services/awards._rule_for`, and the client has no reason to be the
    thing that remembers.
    """
    data = award.model_dump(exclude_unset=True)
    _validate_award_membership(
        db, race_id, data.get("racing_group_id"), data.get("racer_id")
    )
    sort_order = data.pop("sort_order", None)
    db_award = models.Award(
        race_id=race_id,
        sort_order=(
            _next_award_sort_order(db, race_id) if sort_order is None else sort_order
        ),
        **data,
    )
    _clear_fields_of_other_kind(db_award)
    _set_speed_artwork_key(db_award)
    db.add(db_award)
    db.commit()
    db.refresh(db_award)
    return db_award


def last_championship_round(db: Session, race_id: int) -> models.Round | None:
    """The race's own final — the highest-`round_number` round carrying an
    `advancement_source` — for `seedChampionshipAwards` to point a fresh set
    of trophies at (#1082). The same "last championship round" #862 already
    uses for `AwardForm`'s default source and
    `resolve_championship_source_for_race`'s own chaining; kept as a third
    reader rather than a second copy of the query.
    """
    return (
        db.query(models.Round)
        .filter(
            models.Round.race_id == race_id,
            models.Round.advancement_source.is_not(None),
        )
        .order_by(models.Round.round_number.desc())
        .first()
    )


def seed_championship_awards(
    db: Session, round_obj: models.Round, *, also_seed_overall_award: bool = False
) -> list[models.Award]:
    """Create this race's championship trophies, the moment a final round
    exists to point them at (#1082).

    Called from both doors that can create a championship round —
    `createRoundWizard`'s per-round loop, for its own last round, and
    `createRound`'s championship branch, for the round it just built — right
    after that round's placeholder heats are generated, and from
    `seedChampionshipAwards` (via `seed_championship_awards_for_race` below)
    for a race whose wizard was skipped or whose seeded set was deleted.

    `domain.awards.championship_award_seed` is the pure rule; this is the
    I/O around it — the race's own `championship_trophies`, whether the race
    already carries a `SPEED` award (the whole "never seed twice" guard —
    presence, not a flag), and, for an `EACH_GROUP` final, every racing
    group in the race, the same population `round_field_size` counts to size
    that round's own field.

    Returns the created awards, in presentation order after whatever the
    race already had — or an empty list when the rule seeds nothing: no
    trophies configured, no seats in the field, or (the ordinary case, after
    the first final) a `SPEED` award already exists.

    That last case is deliberate past the obvious "don't seed twice": once
    a `SPEED` award exists, a *second* final added later through **Add
    Round** does not re-point it, even though `resolve_championship_source`
    would chain the new final to the standings the first one already
    settled. A seeded (or copied, #1088) award keeps naming the round it
    was seeded from — "awards are the operator's list once they exist," not
    a live view of whichever round is currently last (#1119's review;
    `.claude/rules/advancement-and-awards.md` has the full reasoning).

    `also_seed_overall_award` (#1076 stage 3) is the round wizard's own
    "also give one overall trophy" checkbox, offered only alongside an
    `EACH_GROUP` final — see `domain.awards.championship_award_seed`'s own
    docstring for what it adds and why it defaults off.
    """
    race = db.query(models.Race).filter(models.Race.id == round_obj.race_id).first()
    if race is None:
        return []

    is_each_group = round_obj.advancement_source == advancement.EACH_GROUP
    racing_group_ids = (
        [g.id for g in get_racing_groups(db, round_obj.race_id)]
        if is_each_group
        else []
    )
    existing_awards = get_awards(db, round_obj.race_id)

    seeds = awards.championship_award_seed(
        race.championship_trophies,
        round_obj.advancement_num_racers or 0,
        racing_group_ids,
        is_each_group=is_each_group,
        existing_awards=existing_awards,
        sort_order_start=_next_award_sort_order(db, round_obj.race_id),
        also_seed_overall=also_seed_overall_award,
    )
    if not seeds:
        return []

    source = f"{advancement.ROUND_PREFIX}{round_obj.id}"
    created: list[models.Award] = []
    for seed in seeds:
        db_award = models.Award(
            race_id=round_obj.race_id,
            name=seed.name,
            kind=models.AwardKind.SPEED,
            source=source,
            place=seed.place,
            racing_group_id=seed.racing_group_id,
            sort_order=seed.sort_order,
        )
        _set_speed_artwork_key(db_award)
        db.add(db_award)
        created.append(db_award)
    db.commit()
    for db_award in created:
        db.refresh(db_award)
    return created


def seed_championship_awards_for_race(db: Session, race_id: int) -> list[models.Award]:
    """The `seedChampionshipAwards` mutation's own door onto
    `seed_championship_awards` (#1082) — the empty-state **Add the N
    championship trophies** button finds the race's own final for itself
    rather than being handed one, since the round-creation callers already
    have it in hand from the round they just built.
    """
    round_obj = last_championship_round(db, race_id)
    if round_obj is None:
        raise ValueError("This race has no championship round yet.")
    return seed_championship_awards(db, round_obj)


def update_award(
    db: Session, award_id: int, award_update: schemas.AwardUpdate
) -> models.Award | None:
    db_award = db.query(models.Award).filter(models.Award.id == award_id).first()
    if not db_award:
        return None

    changes = award_update.model_dump(exclude_unset=True)
    _validate_award_membership(
        db,
        db_award.race_id,
        changes.get("racing_group_id"),
        changes.get("racer_id"),
    )

    # `sort_order` is NOT NULL, and the running order is `reorder_awards`'
    # business rather than the edit form's. The form sends the whole award on
    # every save, so an order it never offers arrives as an explicit null —
    # which would write null into the column. Absent means "leave it alone",
    # the same rule as `update_race` and the PIN (#192).
    if changes.get("sort_order") is None:
        changes.pop("sort_order", None)

    for key, value in changes.items():
        setattr(db_award, key, value)

    # After the update, not before: changing the kind is what makes the other
    # kind's fields stale, and the change and the fields can arrive together.
    _clear_fields_of_other_kind(db_award)
    _set_speed_artwork_key(db_award)

    db.commit()
    db.refresh(db_award)
    return db_award


def _clear_fields_of_other_kind(award: models.Award) -> None:
    """Null whichever half of the row this award's kind does not use."""
    if award.kind is models.AwardKind.SPEED:
        award.racer_id = None
        # A SPEED award has a computed recipient; a ballot for it could not
        # mean anything (#305), so switching an award to SPEED turns voting
        # off rather than leaving a stale flag a client could still read.
        award.votable = False
    else:
        award.source = None
        award.place = None
        award.from_bottom = False
        award.racing_group_id = None


def _set_speed_artwork_key(award: models.Award) -> None:
    """A `SPEED` award's artwork comes from its rule, never a picker (#306).

    Runs after `_clear_fields_of_other_kind`, so a `SPECIAL` award's
    `artwork_key` — set by the ready-made superlative picker, or left blank
    for a plain certificate — is untouched here. Whatever a client sent for a
    `SPEED` award's `artwork_key` is overwritten: the frontend offers no
    control for it, and trusting a stray value would let it drift from the
    rule the moment the rule changes.

    A rule that is not complete yet (no place) gets no artwork key rather than
    a guess — the same "not decided yet" the recipient itself resolves to.
    """
    if award.kind is not models.AwardKind.SPEED:
        return
    if award.place is None:
        award.artwork_key = None
        return
    rule = awards.SpeedRule(
        source=award.source or awards.ALL,
        place=award.place,
        racing_group_id=award.racing_group_id,
        from_bottom=award.from_bottom,
    )
    award.artwork_key = awards.default_artwork_key(rule)


def delete_award(db: Session, award_id: int) -> models.Award | None:
    db_award = db.query(models.Award).filter(models.Award.id == award_id).first()
    if db_award:
        db.delete(db_award)
        db.commit()
    return db_award


def reorder_awards(
    db: Session, race_id: int, award_ids: list[int]
) -> list[models.Award]:
    """Set the presentation order from a list of ids, first to last.

    Ids that do not belong to this race are ignored rather than raising: the
    screen sends the order it is showing, and an award deleted from another
    device between render and drop is a race, not a mistake.
    """
    by_id = {award.id: award for award in get_awards(db, race_id)}
    for position, award_id in enumerate(award_ids):
        award = by_id.get(award_id)
        if award is not None:
            award.sort_order = position
    db.commit()
    return get_awards(db, race_id)


def cast_vote(db: Session, award_id: int, racer_id: int, ballot_key: str) -> str | None:
    """Record one ballot for a `SPECIAL` award (#305).

    Returns ``None`` on success, or the reason it was refused — the same
    shape `TimerManager.release_start_gate` uses, because both are a gate a
    caller with no other feedback needs told in a sentence, not a stack trace
    from a phone that has no console open.

    A retried submission — the same ``ballot_key`` for the same award, naming
    the *same* car — is silently accepted rather than refused a second time:
    the `IntegrityError` from ``uq_award_ballot`` is caught and treated as
    success. The guard is against a doubled click or a retried request, never
    against a second vote from the same device (#305) — a fresh key is a new
    ballot.

    A reused key naming a *different* car is not that request (#868): the
    doubled-click case is one submission arriving twice with identical
    contents, and this one disagrees with the ballot already on file. Letting
    it through silently would mean "success" no longer means "your vote for
    this car is in" — the one thing a voter relies on — so it is refused with
    the ordinary already-voted message instead, and nothing is recorded for
    the second racer.
    """
    award = db.query(models.Award).filter(models.Award.id == award_id).first()
    if award is None:
        return "That award no longer exists."
    if not awards.can_be_voted_on(award.kind.value, award.votable):
        return "This award is not open for voting."

    race = db.query(models.Race).filter(models.Race.id == award.race_id).first()
    if race is None or not race.voting_open:
        return "Voting is closed."

    racer = (
        db.query(models.Racer)
        .filter(models.Racer.id == racer_id, models.Racer.race_id == award.race_id)
        .first()
    )
    if racer is None:
        return "That car is not in this race."

    db.add(
        models.AwardVote(
            award_id=award_id,
            racer_id=racer_id,
            ballot_key=ballot_key,
            cast_at=datetime.now(UTC).isoformat(),
        )
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = (
            db.query(models.AwardVote)
            .filter(
                models.AwardVote.award_id == award_id,
                models.AwardVote.ballot_key == ballot_key,
            )
            .first()
        )
        if existing is not None and existing.racer_id != racer_id:
            return "This ballot has already been cast for a different car."
    return None


def vote_counts_for_awards(
    db: Session, award_ids: Sequence[int]
) -> dict[int, dict[int, int]]:
    """Ballots for a set of awards, grouped by award and then by racer.

    One query for a whole race's awards rather than one per award — the same
    shape as `lanes_for_heats`, for the same reason: a tally screen asking
    about every votable award at once must not pay per award.
    """
    by_award: dict[int, dict[int, int]] = {award_id: {} for award_id in award_ids}
    if not award_ids:
        return by_award
    rows = (
        db.query(
            models.AwardVote.award_id,
            models.AwardVote.racer_id,
            func.count(models.AwardVote.id),
        )
        .filter(models.AwardVote.award_id.in_(award_ids))
        .group_by(models.AwardVote.award_id, models.AwardVote.racer_id)
        .all()
    )
    for award_id, racer_id, count in rows:
        by_award[award_id][racer_id] = count
    return by_award


# --- Practice race (#201) -----------------------------------------------


#: The name of the track a practice race falls back to creating.
PRACTICE_TRACK_NAME = "Practice Track"

#: Re-exported so existing callers (and the test suite) can keep saying
#: `crud.PRACTICE_RACE_NAME`; the naming rule itself now lives in
#: `domain.practice`, which needs to be importable with no database (#588).
PRACTICE_RACE_NAME = practice.PRACTICE_RACE_NAME

#: Enough racers to feel like an event without being a chore to sit through.
#: Twenty is `populate`'s default and twenty heats is most of an afternoon.
PRACTICE_RACER_COUNT = 12

#: How many cars reach the practice final.
PRACTICE_FINALISTS = 4


def practice_track(db: Session) -> models.Track:
    """A track a practice race can safely be run on.

    Any existing fake-timer track will do, and reusing one is the point: an
    operator who rehearses three times should not end up with three tracks in
    System Settings. Only a venue whose tracks are all real hardware gets a new
    one, and it gets exactly one.
    """
    existing = (
        db.query(models.Track)
        .filter(models.Track.timer_type == models.TimerType.FAKE)
        .order_by(models.Track.id)
        .first()
    )
    if existing:
        return existing

    return create_track(
        db,
        schemas.TrackCreate(
            name=PRACTICE_TRACK_NAME,
            lane_count=4,
            timer_type=models.TimerType.FAKE,
        ),
    )


def _next_practice_name(db: Session) -> str:
    """A free name, since ``races.name`` is unique.

    The rule is `domain.practice.next_practice_name`; this is just the query
    that supplies its input.
    """
    taken = {
        name
        for (name,) in db.query(models.Race.name)
        .filter(models.Race.name.like(f"{PRACTICE_RACE_NAME}%"))
        .all()
    }
    return practice.next_practice_name(taken)


def existing_practice_race(db: Session) -> models.Race | None:
    """The most recent rehearsal still on the books, if there is one (#588).

    Resuming this one — rather than building another — is what keeps a
    double click, or simply visiting Home a second time, from leaving cruft
    in the races list. `createPracticeRace` reads this before deciding
    whether to create anything, and `Query.practiceRace` reads it too, so the
    Home page can offer "Resume practice race" without re-deriving the naming
    rule itself (#48's lesson about a rule answered twice).

    Ordered by id, not by name: `PRACTICE_RACE_NAME`'s own counter does not
    survive a deletion in the middle, so an operator who deletes "Practice
    Race 2" and rehearses again gets a fresh "Practice Race 2" that is
    *newer* than a surviving "Practice Race 3" — name order and creation
    order can disagree, and only the id is honest about which came last.
    """
    candidates = (
        db.query(models.Race)
        .filter(models.Race.name.like(f"{PRACTICE_RACE_NAME}%"))
        .order_by(models.Race.id.desc())
        .all()
    )
    for race in candidates:
        if practice.is_practice_race_name(race.name):
            return race
    return None


def create_practice_race(db: Session) -> models.Race:
    """A whole event, ready to run, on a fake timer (#201).

    The operator is a parent volunteer who uses this app once a year, and the
    night before is when they want to find out what race day feels like.
    Everything needed already existed — `populate` builds a believable roster
    and the fake timer runs heats without hardware — but neither was reachable
    as a rehearsal: it took creating a race, adding racing groups, populating, checking
    everybody in and running the round wizard, which is most of the thing being
    rehearsed.

    It includes a championship round on purpose. Advancement is the part of
    race day that surprises people, and a rehearsal that stops before the final
    leaves out the bit worth practising.

    Always builds a new one — it is the primitive `existing_practice_race`
    stands in front of, not the thing a caller wanting "resume, or create if
    there isn't one" (#588) should call directly. That caller is the
    `createPracticeRace` resolver, which checks `existing_practice_race`
    first.
    """
    from backend.db import populate

    organization = (
        db.query(models.Organization).order_by(models.Organization.id).first()
    )
    if organization is None:
        raise ValueError("Set the system up before creating a practice race")

    track = practice_track(db)

    race = create_race(
        db,
        schemas.RaceCreate(
            name=_next_practice_name(db),
            organization_id=organization.id,
            track_id=track.id,
            location="Practice",
            car_numbering_strategy=models.CarNumberingStrategy.GLOBAL,
            scoring_strategy=models.ScoringStrategy.TIMED,
            championship_trophies=3,
        ),
    )

    # Checked in, because `generate_heats_for_round` fields only racers that
    # passed inspection — an uninspected roster produces an empty schedule
    # rather than an error, which is a confusing way for a rehearsal to start.
    populate.generate_fake_racers(
        db,
        race.id,
        count=PRACTICE_RACER_COUNT,
        add_racer_photos=True,
        add_car_photos=True,
        assign_racing_groups=True,
        check_in=True,
    )

    prelim = create_round(
        db,
        race.id,
        1,
        models.SchedulingStrategy.GENERAL,
        default_general_round_name(db, race),
    )
    generate_heats_for_round(db, prelim.id, clear_existing=True)

    final = create_round(
        db,
        race.id,
        2,
        models.SchedulingStrategy.GENERAL,
        "Final",
        advancement_source="ALL",
        advancement_num_racers=PRACTICE_FINALISTS,
    )
    db.flush()
    generate_heats_for_round(db, final.id, clear_existing=True)

    db.commit()
    db.refresh(race)
    return race


# --- The audit log (#219) -----------------------------------------------


#: How many entries to keep.
#:
#: An event is a few thousand rows, so this is many events' worth — and the
#: table lives on an SD card in a Raspberry Pi, which is why there is a number
#: here at all rather than a promise to look at it later. Trimmed at startup by
#: :func:`prune_audit_log`; nothing runs in the background.
AUDIT_LOG_MAX_ENTRIES = 50_000


def record_audit(
    db: Session,
    action: str,
    *,
    role: str,
    outcome: str = audit.Outcome.OK.value,
    source_ip: str | None = None,
    race_id: int | None = None,
    details: dict[str, audit.Detail] | None = None,
) -> audit.Entry:
    """Append one entry.

    Committed on its own rather than left to the caller's transaction. The
    interesting entries are the ones that accompany something going wrong, and
    an entry that rolls back with the operation it was describing is missing
    exactly when it is wanted.
    """
    at = datetime.now(UTC).isoformat()
    row = models.AuditEntry(
        at=at,
        action=action,
        role=role,
        outcome=outcome,
        source_ip=source_ip,
        race_id=race_id,
        details=json.dumps(details) if details else None,
    )
    db.add(row)
    db.commit()

    # A value, not the row. `db.commit()` expires the instance, so handing back
    # the ORM object would make reading any field of it a second SELECT — which
    # is a query per mutation for something every caller already knows, and
    # `test_query_counts.py` measures it.
    return audit.Entry(
        action=action,
        role=audit.ActorRole(role),
        at=at,
        outcome=audit.Outcome(outcome),
        source_ip=source_ip,
        race_id=race_id,
        details=dict(details or {}),
    )


def get_audit_entries(
    db: Session,
    race_id: int | None = None,
    limit: int = 200,
    before_id: int | None = None,
    categories: list[audit.AuditCategory] | None = None,
    noteworthy: bool = False,
) -> list[models.AuditEntry]:
    """The most recent entries first, newest page first.

    ``race_id`` narrows to one race *and* keeps the entries that concern no
    particular race — setting up a track, restoring a backup — out of the way.
    Paging is by id rather than by timestamp because two entries can share a
    timestamp and an offset would skip rows as new ones arrive at the head.

    ``categories`` and ``noteworthy`` (#1253) are both applied here, before
    ``LIMIT``/``before_id`` — the cursor has to be filter-scoped, or paging
    "older" under a filter would skip rows the filter excludes rather than
    genuinely older matching ones. Both are indexable on ``action``, the
    column every branch below reads.
    """
    query = db.query(models.AuditEntry)
    if race_id is not None:
        query = query.filter(models.AuditEntry.race_id == race_id)
    if categories:
        # All six selected is the same as none selected — no clause — since
        # `ACTIONS_BY_CATEGORY` between them cover every action this table
        # will ever hold; skipping the `IN` there is not an optimisation
        # this needs to special-case for either the query plan or the
        # client, only worth stating why there is no `len() == 6` branch.
        actions: set[str] = set()
        for category in categories:
            actions |= audit.ACTIONS_BY_CATEGORY.get(category, frozenset())
        query = query.filter(models.AuditEntry.action.in_(actions))
    if noteworthy:
        query = query.filter(
            (models.AuditEntry.outcome != audit.Outcome.OK.value)
            | (models.AuditEntry.action.in_(audit.NOTEWORTHY_ACTIONS))
        )
    if before_id is not None:
        query = query.filter(models.AuditEntry.id < before_id)
    return query.order_by(models.AuditEntry.id.desc()).limit(limit).all()


def prune_audit_log(db: Session, keep: int = AUDIT_LOG_MAX_ENTRIES) -> int:
    """Drop all but the newest ``keep`` entries. Returns how many went.

    Called from ``init_db`` rather than on every write: trimming per insert
    would put a count and a delete in the path of every mutation, and the table
    being briefly over its cap between restarts costs nothing.
    """
    total = db.query(func.count(models.AuditEntry.id)).scalar() or 0
    if total <= keep:
        return 0

    cutoff = (
        db.query(models.AuditEntry.id)
        .order_by(models.AuditEntry.id.desc())
        .offset(keep - 1)
        .limit(1)
        .scalar()
    )
    if cutoff is None:
        return 0

    removed = (
        db.query(models.AuditEntry)
        .filter(models.AuditEntry.id < cutoff)
        .delete(synchronize_session=False)
    )
    db.commit()
    return removed


# --------------------------------------------------------------------------- #
# Display scenes (#613)                                                        #
# --------------------------------------------------------------------------- #
#
# This module holds only the stored rows. It has no dependency on
# `services/displays.py`'s in-memory presence registry — the same boundary
# that module keeps from the database — so every function here takes the
# display state it needs (a snapshot to capture, an assignment to write) as
# plain arguments rather than reaching for the registry itself. `api/schema.py`
# is what has both: it is where a scene's stored rows and the registry's live
# state actually meet, exactly as it already is for `assignDisplay`.


def get_scenes(db: Session, race_id: int) -> list[models.Scene]:
    """A race's saved scenes, oldest first — the order they were created,
    which is also the order the quick bar offers them in."""
    return (
        db.query(models.Scene)
        .filter(models.Scene.race_id == race_id)
        .order_by(models.Scene.id)
        .all()
    )


def get_scene(db: Session, scene_id: int) -> models.Scene | None:
    return db.query(models.Scene).filter(models.Scene.id == scene_id).first()


def _scene_name_taken(
    db: Session, race_id: int, name: str, exclude_scene_id: int | None = None
) -> bool:
    query = db.query(models.Scene).filter(
        models.Scene.race_id == race_id, models.Scene.name == name
    )
    if exclude_scene_id is not None:
        query = query.filter(models.Scene.id != exclude_scene_id)
    return query.first() is not None


def create_scene(
    db: Session,
    race_id: int,
    name: str,
    captured: list[tuple[str, str, Assignment]],
) -> models.Scene:
    """Save a new named scene.

    ``captured`` is one ``(display_id, display_name, Assignment)`` per
    display the caller wants in it — ordinarily every display
    ``DisplayRegistry.for_race`` currently knows about, read by the resolver
    and handed down, since this module has no dependency on that registry.
    An empty list is a legitimate scene: a name reserved before any screen
    has connected, to be filled in later through
    :func:`upsert_scene_display`.

    Raises ``ValueError`` for a name already used by another scene in this
    race, checked ahead of the insert rather than caught as an
    ``IntegrityError`` afterwards, so the message names the actual problem
    rather than a constraint name.
    """
    if _scene_name_taken(db, race_id, name):
        raise ValueError(f'A scene named "{name}" already exists for this race.')
    scene = models.Scene(race_id=race_id, name=name)
    scene.assignments = [
        models.SceneAssignment(
            display_id=display_id,
            display_name=display_name,
            view=assignment.view,
            cycle_seconds=assignment.cycle_seconds,
            scroll_behavior=assignment.scroll_behavior,
            show_checked_in=assignment.show_checked_in,
            qr_target=assignment.qr_target,
            show_standings_ticker=assignment.show_standings_ticker,
        )
        for display_id, display_name, assignment in captured
    ]
    db.add(scene)
    db.commit()
    db.refresh(scene)
    return scene


def rename_scene(db: Session, scene_id: int, name: str) -> models.Scene | None:
    scene = get_scene(db, scene_id)
    if scene is None:
        return None
    if _scene_name_taken(db, scene.race_id, name, exclude_scene_id=scene_id):
        raise ValueError(f'A scene named "{name}" already exists for this race.')
    scene.name = name
    db.commit()
    db.refresh(scene)
    return scene


def delete_scene(db: Session, scene_id: int) -> bool:
    scene = get_scene(db, scene_id)
    if scene is None:
        return False
    db.delete(scene)
    db.commit()
    return True


def upsert_scene_display(
    db: Session,
    scene_id: int,
    display_id: str,
    display_name: str,
    assignment: Assignment,
) -> models.Scene | None:
    """Add or replace one display's entry within a scene.

    Whole-``Assignment`` in, whole row out — unlike ``assignDisplay``'s live
    equivalent, a caller here supplies every field (`api/schema.py` fills in
    whichever riders the mutation's own arguments omitted, from this entry's
    *current* stored values when it already has one, or from
    ``Assignment``'s ordinary defaults when it does not — the same
    "unspecified keeps what was there" rule ``DisplayRegistry.assign``
    follows for a live screen). This function itself just writes what it is
    given.
    """
    scene = get_scene(db, scene_id)
    if scene is None:
        return None
    existing = next((a for a in scene.assignments if a.display_id == display_id), None)
    if existing is None:
        scene.assignments.append(
            models.SceneAssignment(
                display_id=display_id,
                display_name=display_name,
                view=assignment.view,
                cycle_seconds=assignment.cycle_seconds,
                scroll_behavior=assignment.scroll_behavior,
                show_checked_in=assignment.show_checked_in,
                qr_target=assignment.qr_target,
                show_standings_ticker=assignment.show_standings_ticker,
            )
        )
    else:
        existing.display_name = display_name
        existing.view = assignment.view
        existing.cycle_seconds = assignment.cycle_seconds
        existing.scroll_behavior = assignment.scroll_behavior
        existing.show_checked_in = assignment.show_checked_in
        existing.qr_target = assignment.qr_target
        existing.show_standings_ticker = assignment.show_standings_ticker
    db.commit()
    db.refresh(scene)
    return scene


def remove_scene_display(
    db: Session, scene_id: int, display_id: str
) -> models.Scene | None:
    """Drop one display from a scene — the operator deciding a screen that
    left the venue should no longer be part of it."""
    scene = get_scene(db, scene_id)
    if scene is None:
        return None
    scene.assignments = [a for a in scene.assignments if a.display_id != display_id]
    db.commit()
    db.refresh(scene)
    return scene
