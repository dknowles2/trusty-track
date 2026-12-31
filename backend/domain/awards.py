"""Who won what (#170).

Every pack derby hands out awards, and until this the app could produce
standings and nothing else. The gap that mattered was not the speed trophies —
those fall out of the leaderboard — but the ones a person decides: Best Paint,
Most Original, Judges' Choice. There was nowhere to put them, so they lived on
paper and the app never knew.

An award is one name and one recipient. There are two kinds, and the difference
is *where the recipient comes from*:

``SPEED``
    The award names a **source**, not a winner. "Top of the prelim standings",
    "winner of the final", "fastest Wolf" — the recipient is computed, so it
    stays correct when a time is corrected after the award was defined. This is
    the same reasoning as #17: standings are computed on demand and never
    stored, and an award that snapshotted a racer id would be the first thing in
    the app to disagree with the leaderboard.

``SPECIAL``
    The award carries a racer chosen by a person, and no source. Nothing here
    can work out who painted the best car.

That split is the whole design. Everything else is a form and a list.

Nothing in this module touches a database. `services/awards.py` loads the
standings and calls :func:`recipient_of`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from backend.domain.advancement import (
    ALL,
    ROUND_PREFIX,
    Standing,
    is_round_scoped,
    round_id_in,
)

__all__ = [
    "MEDAL",
    "ALL",
    "ROUND_PREFIX",
    "SPECIAL",
    "SPEED",
    "TORTOISE",
    "TROPHY",
    "AwardSeed",
    "SpeedRule",
    "can_be_voted_on",
    "championship_award_seed",
    "default_artwork_key",
    "eligible_standings",
    "ordinal",
    "place_is_contested",
    "rank_tally",
    "recipient_of",
    "sources_for",
]

#: The two kinds of award. Values equal their names so they cross the GraphQL
#: boundary as plain strings, like the other enum-ish vocabulary here.
SPEED = "SPEED"
SPECIAL = "SPECIAL"

#: Artwork keys a `SPEED` award's rule maps to (#306). Plain strings, the same
#: way `SPEED`/`SPECIAL` are — the frontend's `artwork.tsx` is the one place
#: that says which picture a key draws, this module only says which key a rule
#: gets.
TROPHY = "trophy"
MEDAL = "medal"
TORTOISE = "tortoise"


@dataclass(frozen=True)
class SpeedRule:
    """Which position in which standings an award is for.

    ``source`` is either ``"ALL"`` — the race's default prelim standings — or
    ``"ROUND:<id>"`` for one round's. It is the same vocabulary
    :class:`backend.domain.advancement.AdvancementRule` uses, parsed by the same
    functions, deliberately: an operator who has set up a championship round
    already knows what "ROUND:4" means.

    **``EACH_GROUP`` is not a source here, and that is the one departure.** For
    advancement it means "the top N of *each* racing group", which yields a set of
    racers — right for filling a field, wrong for an award, which has exactly
    one recipient. A racing group-scoped award is instead an ordinary source with
    ``racing_group_id`` set, so "fastest Wolf" is the pack standings narrowed to the
    Wolves. Six of them is six awards, which is also how they are presented.

    ``place`` is 1-based: 1 is the winner. Sub-1 places are refused rather than
    silently treated as 1, because `standings[place - 1]` with ``place = 0``
    would index from the end and hand the trophy to the slowest car.

    ``from_bottom`` flips which end ``place`` counts from, so ``place = 1``
    with it set is the *slowest* car — the same flip
    :attr:`backend.domain.advancement.AdvancementRule.from_bottom` makes for a
    Slowest Race bracket, and deliberately the same word for it. Plenty of
    packs give a trophy to the slowest car, and it is the standings they
    already have read from the other end rather than a third kind of source.
    """

    source: str
    place: int
    racing_group_id: int | None = None
    from_bottom: bool = False

    def __post_init__(self) -> None:
        if self.place < 1:
            raise ValueError(f"Place must be 1 or higher (got {self.place}).")

    @property
    def is_round_scoped(self) -> bool:
        return is_round_scoped(self.source)

    @property
    def source_round_id(self) -> int | None:
        """The round this award reads, or ``None`` if it is not round-scoped."""
        return round_id_in(self.source)


def eligible_standings(
    rule: SpeedRule, standings: Sequence[Standing]
) -> Sequence[Standing]:
    """``standings``, narrowed to the racing group and put in the rule's own
    direction — the shared first half of :func:`recipient_of`,
    :func:`place_is_contested` and :mod:`backend.domain.roll_down`, so none
    of the three can narrow differently.
    """
    eligible = standings
    if rule.racing_group_id is not None:
        eligible = [s for s in standings if s.racing_group_id == rule.racing_group_id]

    if rule.from_bottom:
        # Narrow first, then reverse: "slowest Wolf" is the Wolves read
        # backwards, not the pack read backwards and then filtered.
        eligible = [s for s in reversed(eligible) if s.has_raced]

    return eligible


def recipient_of(rule: SpeedRule, standings: Sequence[Standing]) -> int | None:
    """The racer holding this award's place, or ``None`` if nobody does yet.

    ``standings`` must already be sorted best-first and scoped to the rule's
    source; the caller does that, because which heats count is a database
    question. What is decided here is the narrowing and the position.

    ``None`` is the ordinary answer for most of an event, not an error: an award
    for third place has no recipient until three cars have run, and a racing-group award
    has none until somebody in that racing group has. The presentation screen shows the
    award with no name against it, which is what the announcer is looking at
    anyway.

    A ``from_bottom`` award counts from the other end, and drops racers who
    have not raced before it does — the leaderboard sorts them below everyone
    with a result, so the raw bottom of the standings is cars that never ran.
    Handing the slowest-car trophy to a child who was not there is the one way
    this award goes wrong in a room. Same rule, same reason, as
    :func:`backend.domain.advancement._picking_order`.
    """
    eligible = eligible_standings(rule, standings)
    index = rule.place - 1
    if index >= len(eligible):
        return None
    return eligible[index].racer_id


def place_is_contested(
    rule: SpeedRule, standings: Sequence[Standing], position: int | None = None
) -> bool:
    """Whether this award's place is a tie the tiebreak chain left standing (#540).

    ``standings`` must carry each row's ``rank`` — see
    :class:`backend.domain.advancement.Standing` — the same value
    :func:`backend.domain.scoring.standings_ranks` stamped it with. Narrowed
    and ordered exactly as :func:`recipient_of` narrows and orders, so the two
    always agree on which row *is* the recipient.

    ``position`` is the 1-based row the award actually resolved to —
    :attr:`backend.domain.roll_down.Resolution.position` — and, when given, is
    what gets checked instead of ``rule.place`` (#757). With
    ``Race.oneTrophyPerRacer`` on, the roll-down can seat the recipient
    several rows below an award's configured place, and a tie at that
    *nominal* row says nothing about whether the row the trophy actually
    landed on is contested: the nominal row can be a tie the roll-down has
    already stepped past (nobody there is the real recipient), and the real
    recipient's row can be a tie ``rule.place`` never looks at. A caller with
    no roll-down to consult — a plain domain-level check, or the isolated
    resolution `one_trophy_per_racer=False` gives every race that existed
    before #615 — omits it and gets ``rule.place`` back, which is exactly what
    :func:`backend.domain.roll_down.resolve_awards` computes as ``position``
    for that case too, so the two never disagree.

    A place shares its rank with the row immediately above or below it in
    that narrowed order — never both at once being required, since a rank can
    be shared by more than two rows — and that sharing is exactly what an
    unresolved tie looks like once it has been stamped: a resolved pair stops
    sharing a rank. ``False`` once nobody yet holds this place, the same as
    :func:`recipient_of`'s ``None``: there is nothing to contest about a
    trophy nobody has run for.
    """
    eligible = eligible_standings(rule, standings)
    index = (position - 1) if position is not None else (rule.place - 1)
    if index >= len(eligible):
        return False

    rank = eligible[index].rank
    if rank is None:
        return False
    tied_above = index > 0 and eligible[index - 1].rank == rank
    tied_below = index + 1 < len(eligible) and eligible[index + 1].rank == rank
    return tied_above or tied_below


def default_artwork_key(rule: SpeedRule) -> str:
    """Which artwork a `SPEED` award gets — no picker involved (#306).

    A speed award's rule already says what kind of trophy it is: first place,
    a lesser place, or the slowest car. Offering a picker on top of that would
    be asking the operator to describe an award they have already described,
    the same reasoning that keeps `EACH_GROUP` out of the source vocabulary above.

    `from_bottom` wins over `place`: a "3rd slowest" award is still a slowest-
    car award, not a bronze medal — there is no ladder of slowness worth six
    different pictures for.
    """
    if rule.from_bottom:
        return TORTOISE
    return TROPHY if rule.place == 1 else MEDAL


def can_be_voted_on(kind: str, votable: bool) -> bool:
    """Whether an award may ever take a ballot (#305).

    A `SPEED` award has a computed recipient and no ballot could mean
    anything — this is the rule `crud._clear_fields_of_other_kind` and
    `crud.cast_vote` both lean on, stated once so neither can drift from the
    other.
    """
    return kind == SPECIAL and votable


def rank_tally(counts: Mapping[int, int]) -> list[tuple[int, int]]:
    """``(racer_id, vote_count)`` pairs, most votes first (#305).

    Ties are broken by racer id so the order is deterministic rather than
    whatever the database happens to return — the same reasoning as
    `backend.domain.scoring.rank_key` for the leaderboard, applied to a much
    shorter list.
    """
    return sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))


def sources_for(round_ids: Sequence[int]) -> list[str]:
    """Every source string a race with these rounds can offer.

    The pack standings first, then one entry per round. Exists so the operator
    screen and the validation agree on what is offerable without either
    rebuilding the `ROUND:<id>` spelling.
    """
    return [ALL] + [f"{ROUND_PREFIX}{round_id}" for round_id in round_ids]


def ordinal(place: int) -> str:
    """``1st``, ``2nd``, ``3rd``, ``4th``… — the backend's own copy of
    ``awardText.ordinal`` (#1082). The frontend's version turns a stored rule
    into a sentence at render time; this one is needed a step earlier, to
    give a *seeded* award a stored ``name`` before anything renders it. Kept
    as two copies rather than one shared vocabulary crossing the API boundary
    for the same reason the rest of this app's enum-ish strings do — there is
    nothing to keep in sync, since both sides only ever compute it from a
    plain integer.
    """
    remainder = place % 100
    if 11 <= remainder <= 13:
        return f"{place}th"
    return {1: f"{place}st", 2: f"{place}nd", 3: f"{place}rd"}.get(
        place % 10, f"{place}th"
    )


@dataclass(frozen=True)
class AwardSeed:
    """One `SPEED` award :func:`championship_award_seed` says to create.

    Not yet an :class:`~backend.db.schemas.AwardCreate` — this module knows
    nothing of Pydantic or SQLAlchemy — but the same fields, so
    `crud.seed_championship_awards` only has to attach `race_id` and
    `source`.
    """

    name: str
    place: int
    racing_group_id: int | None
    sort_order: int


def championship_award_seed(
    trophies: int,
    field_size: int,
    racing_group_ids: Sequence[int],
    *,
    is_each_group: bool,
    existing_awards: Sequence[Any],
    sort_order_start: int = 0,
    also_seed_overall: bool = False,
) -> list[AwardSeed]:
    """The championship trophies a fresh final earns (#1082).

    ``Race.championship_trophies`` used to mean nothing to the backend at
    all — see this module's own note, corrected below, and
    ``.claude/rules/advancement-and-awards.md``. This is the rule that makes
    it true: one `SPEED` award per place ``1..trophies``, or one set per
    racing group when the final draws its field from each group separately
    (``advancement_source == EACH_GROUP`` — see `AwardForm`'s "one departure
    from advancement's vocabulary" for why a racing-group award is an
    ordinary source narrowed by ``racing_group_id`` rather than a fourth
    source of its own).

    **Never seeds twice, never overwrites.** ``existing_awards`` is the whole
    guard, checked for *any* award whose ``kind`` is `SPEED` — presence, not
    a flag, exactly as the issue asks: a race that already carries one,
    however it got there (a round created before, or a set copied by the
    race setup wizard's "copy awards from a previous race" step), gets
    nothing added here, and an operator who deletes every seeded award and
    reruns the wizard gets nothing back either. A `SPECIAL` award (Best
    Paint, judged before any final exists) does not block seeding — only a
    `SPEED` award means "the trophies already exist." Read structurally
    (``getattr(award, "kind", None)``) rather than typed against an ORM row
    or a Strawberry input, the same shape `domain.audit._fields_of` uses, so
    this module stays importable with no database and a caller can pass
    plain objects in a test. Trophies is `Race.championship_trophies`; a
    race asking for none (or a stray non-positive value) seeds nothing.

    **`place` never exceeds the final's own field** — the floor relationship
    in the other direction. `RoundConfigModal` enforces
    ``advancement_num_racers >= championship_trophies`` for an ordinary
    final, so in the common case ``field_size`` never binds; it exists for
    the round that can disagree — a hand-built request, or a *Slowest Race*
    bracket, whose "how many to pick" floor is 1 rather than the trophy
    count. ``field_size <= 0`` means "not known" (a request the caller could
    not size, rather than a field of zero) and is not treated as a bound.

    **``also_seed_overall`` adds one race-wide set alongside the per-group
    one, only meaningful — and only ever passed — when ``is_each_group``
    is true** (#1076 stage 3's "one grand-final trophy", the one thing an
    ``EACH_GROUP`` final never seeded on its own: a district derby's grand
    final draws its field from every rank at once and races them together,
    so "fastest in that round" is a real, single-recipient question — the
    per-rank sets answer "fastest in *this* rank", not "fastest of
    everyone here", and before this an operator got the rank trophies for
    free and added the grand-final one by hand (`docs/district-derby.md`,
    `districtDerby.spec.ts`). Off by default: every existing `EACH_GROUP`
    final — a pack's own by-den championship, not only a district's —
    seeds exactly as it always has unless a caller opts in, so this is
    additive rather than a change to what "seed the trophies" already
    means for everyone. The overall set is appended after every per-group
    one, in the same ``1..effective_trophies`` shape and the same
    ``"1st Place"``-style naming — `racing_group_id=None` is what makes
    it read as "fastest in this round" rather than "fastest in this rank"
    once resolved (`eligible_standings` narrows only when a rule carries a
    group id).
    """
    if trophies < 1:
        return []
    if any(getattr(award, "kind", None) == SPEED for award in existing_awards):
        return []

    effective_trophies = trophies if field_size <= 0 else min(trophies, field_size)
    if effective_trophies < 1:
        return []

    group_ids: Sequence[int | None] = racing_group_ids if is_each_group else (None,)
    if is_each_group and also_seed_overall:
        group_ids = (*group_ids, None)

    seeds: list[AwardSeed] = []
    sort_order = sort_order_start
    for group_id in group_ids:
        for place in range(1, effective_trophies + 1):
            seeds.append(
                AwardSeed(
                    name=f"{ordinal(place)} Place",
                    place=place,
                    racing_group_id=group_id,
                    sort_order=sort_order,
                )
            )
            sort_order += 1
    return seeds
