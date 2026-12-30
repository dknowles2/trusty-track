"""The armed heat disappearing or changing underneath the timer.

A heat id is not a stable handle. ``invalidate_future_rounds`` regenerates
every later championship round on *every* earlier result — deleting the rows
and inserting new ones — so an operator who arms a championship heat and then
corrects a preliminary time has the row replaced while the cars are on the
track.
"""

import asyncio

import pytest
from sqlalchemy.orm import Session

from backend.db import crud, models, schemas
from backend.domain import audit, lanes
from backend.services.timer.devices import FAKE
from backend.services.timer.devices.base import LaneResult
from backend.services.timer.manager import TimerManager
from backend.services.timer.state_machine import TimerState
from backend.tests.helpers import as_lanes, lane_dicts


def _setup(db: Session, label: str, extra_round: bool, racer_count: int = 6):
    """A race with a preliminary round and a top-4 `ALL` final.

    ``racer_count`` matters to any test that needs correcting a preliminary to
    actually re-field the final. With 6 racers and 4 finalists, no correction can
    change more than 2 of them, so for some schedules the field is re-drawn
    identically and the timer rightly stays armed — see #57. Ask for 8 when the
    test's claim depends on the field changing.
    """
    crud.create_initial_config(
        db,
        schemas.InitialConfigCreate(
            organization_name=f"G{label}",
            tracks=[
                schemas.TrackCreate(
                    name=f"T{label}",
                    lane_count=4,
                    length_feet=40,
                    timer_type=models.TimerType.FAKE,
                )
            ],
        ),
    )
    group = (
        db.query(models.Organization)
        .filter(models.Organization.name == f"G{label}")
        .one()
    )
    track = db.query(models.Track).filter(models.Track.name == f"T{label}").one()
    crud.create_race(
        db,
        schemas.RaceCreate(
            name=f"R{label}", organization_id=group.id, track_id=track.id
        ),
    )
    race = db.query(models.Race).filter(models.Race.name == f"R{label}").one()
    for i in range(racer_count):
        crud.create_racer(
            db,
            schemas.RacerCreate(
                first_name=f"R{i}",
                last_name="T",
                car_number=i + 1,
                race_id=race.id,
                car_passed_inspection=True,
            ),
        )
    db.commit()

    r1 = crud.create_round(db, race.id, 1, models.SchedulingStrategy.GENERAL, "Prelim")
    db.flush()
    crud.generate_heats_for_round(db, r1.id)
    r2 = crud.create_round(
        db,
        race.id,
        2,
        models.SchedulingStrategy.GENERAL,
        "Finals",
        advancement_source="ALL",
        advancement_num_racers=4,
    )
    db.flush()
    crud.generate_heats_for_round(db, r2.id, num_placeholders=4)

    if extra_round:
        # A round after the championship one, so its heats are no longer the
        # highest rowids and SQLite cannot hand their ids back on regeneration.
        r3 = crud.create_round(
            db,
            race.id,
            3,
            models.SchedulingStrategy.GENERAL,
            "Super",
            advancement_source=f"ROUND:{r2.id}",
            advancement_num_racers=2,
        )
        db.flush()
        crud.generate_heats_for_round(db, r3.id, num_placeholders=2)

    return race, r1, r2


def _run_heat(db: Session, heat, offset: float = 0.0, reverse: bool = False) -> None:
    results = lane_dicts(db, heat)
    for res in results:
        rid = res.get("racer_id")
        if rid is None or rid < 0:
            continue
        base = (10 - rid) if reverse else rid
        res["time"] = 1.0 + offset + base / 100.0
    crud.record_heat_result(
        db, heat.id, as_lanes(results), source=audit.ResultSource.OPERATOR
    )


def _armed_manager(db: Session, heat) -> TimerManager:
    """A manager armed for `heat`, exactly as the prepareHeat mutation does."""
    racer_by_lane = {
        lane.lane: lane.racer_id
        for lane in crud.heat_lanes_of(db, heat)
        if lane.racer_id is not None
    }
    mask = 0
    for lane_no in racer_by_lane:
        mask |= 1 << (lane_no - 1)
    return (
        TimerManager(track_id=1, device=FAKE, session_factory=lambda: db),
        racer_by_lane,
        mask,
    )


async def _arm(db: Session, heat):
    mgr, racer_by_lane, mask = _armed_manager(db, heat)
    await mgr.prepare_heat(
        heat.id, models.HeatKind.OFFICIAL, lane_mask=mask, racer_by_lane=racer_by_lane
    )
    return mgr


async def _finish(mgr: TimerManager) -> None:
    for lane in range(1, 5):
        await mgr._handle_event(
            LaneResult(lane=lane, time_seconds=3.0 + lane / 10, place=lane)
        )
    await mgr.force_record()


@pytest.mark.anyio
async def test_a_deleted_heat_does_not_wedge_the_timer(db: Session):
    """It used to return early, leaving RUNNING on a heat that was gone.

    Invalidation no longer deletes the row (#50 follow-up — see
    `test_invalidation_keeps_the_armed_heat_id`), so the heat is deleted
    outright here. That path is still live: `deleteHeat`, `deleteRound`, and
    the regeneration fallback when a round's shape changes.
    """
    race, r1, _ = _setup(db, "wedge", extra_round=True)
    target = crud.get_heats(db, race.id, round_id=r1.id)[0]
    mgr = await _arm(db, target)

    db.delete(target)
    db.commit()

    await _finish(mgr)

    status = mgr.status()
    assert status.state == TimerState.IDLE.value
    assert status.active_heat_id is None
    assert status.last_error and "active heat was deleted" in status.last_error.lower()


@pytest.mark.anyio
async def test_invalidation_keeps_the_armed_heat_id(db: Session):
    """The row survives a rebuild now, so the id cannot dangle or be reused.

    This is what removes the *silent* failure. A surviving row still has its
    field re-drawn, which the lane check catches — but it can no longer be a
    different heat wearing the same id.
    """
    race, r1, r2 = _setup(db, "stable", extra_round=True)
    for heat in crud.get_heats(db, race.id, round_id=r1.id):
        _run_heat(db, heat)

    before = [h.id for h in crud.get_heats(db, race.id, round_id=r2.id)]

    # Correcting a preliminary time invalidates the championship round.
    _run_heat(db, crud.get_heats(db, race.id, round_id=r1.id)[0], offset=0.5)

    assert [h.id for h in crud.get_heats(db, race.id, round_id=r2.id)] == before


@pytest.mark.anyio
async def test_a_reused_heat_id_does_not_take_the_results(db: Session):
    """The dangerous one: the id resolves, but to a different field.

    SQLite hands a rowid back when the deleted rows were the highest, so the
    lookup succeeds and returns a heat whose lanes have been re-drawn from the
    new standings. Recording would attribute each lane's time to whoever now
    occupies that lane.
    """
    race, r1, r2 = _setup(db, "reuse", extra_round=False)
    for heat in crud.get_heats(db, race.id, round_id=r1.id):
        _run_heat(db, heat)

    target = crud.get_heats(db, race.id, round_id=r2.id)[0]
    armed_lanes = [lane.racer_id for lane in crud.heat_lanes_of(db, target)]
    mgr = await _arm(db, target)

    # Re-record the prelim with the order flipped, so the championship field is
    # drawn differently and lands different racers in different lanes.
    for heat in crud.get_heats(db, race.id, round_id=r1.id):
        _run_heat(db, heat, reverse=True)
    db.expire_all()

    reused = db.query(models.Heat).filter(models.Heat.id == target.id).first()
    assert reused is not None, "this test needs the id to be reused"
    assert [lane.racer_id for lane in crud.heat_lanes_of(db, reused)] != armed_lanes, (
        "this test needs the lanes to have changed"
    )

    await _finish(mgr)

    db.expire_all()
    after = db.query(models.Heat).filter(models.Heat.id == target.id).one()
    assert not lanes.has_results(crud.heat_lanes_of(db, after)), (
        "times were written against a heat the timer never armed"
    )
    status = mgr.status()
    assert status.state == TimerState.IDLE.value
    assert (
        status.last_error
        and "lane assignments for this heat changed" in status.last_error.lower()
    )


@pytest.mark.anyio
async def test_the_times_are_kept_for_the_operator(db: Session):
    """The run happened. Losing the numbers as well would be its own bug."""
    race, r1, r2 = _setup(db, "keep", extra_round=True)
    for heat in crud.get_heats(db, race.id, round_id=r1.id):
        _run_heat(db, heat)

    target = crud.get_heats(db, race.id, round_id=r2.id)[0]
    mgr = await _arm(db, target)
    _run_heat(db, crud.get_heats(db, race.id, round_id=r1.id)[0], offset=0.5)

    await _finish(mgr)

    pending = mgr.status().pending_results
    assert len(pending) == 4
    assert {p["lane"] for p in pending} == {1, 2, 3, 4}


@pytest.mark.anyio
async def test_an_unchanged_heat_still_records(db: Session):
    """The ordinary path, which the guard must not get in the way of."""
    race, r1, _ = _setup(db, "normal", extra_round=False)
    target = crud.get_heats(db, race.id, round_id=r1.id)[0]
    mgr = await _arm(db, target)

    await _finish(mgr)

    db.expire_all()
    after = db.query(models.Heat).filter(models.Heat.id == target.id).one()
    assert lanes.has_results(crud.heat_lanes_of(db, after))
    assert mgr.status().state == TimerState.IDLE.value
    assert mgr.status().active_heat_id is None


@pytest.mark.anyio
async def test_a_free_heat_with_nobody_assigned_still_records(db: Session):
    """`racer_by_lane` is empty there, so there is nothing to verify against.

    An exhibition run arms the whole track deliberately; the guard has to sit
    out rather than refuse every free race.
    """
    race, _, _ = _setup(db, "free", extra_round=False)
    # Empty lanes, no racers — what the "arm the whole track" branch of
    # `prepareHeat` produces a mask for.
    free = crud.create_free_race_heat(
        db, race.id, as_lanes([{"lane": n, "racer_id": None} for n in range(1, 5)])
    )
    mgr = TimerManager(track_id=1, device=FAKE, session_factory=lambda: db)
    await mgr.prepare_heat(free.id, models.HeatKind.FREE, lane_mask=0b1111)

    await _finish(mgr)

    db.expire_all()
    after = db.query(models.Heat).filter(models.Heat.id == free.id).one()
    assert lanes.has_results(crud.heat_lanes_of(db, after))
    assert mgr.status().state == TimerState.IDLE.value


@pytest.mark.anyio
async def test_arming_without_a_racer_mapping_still_records(db: Session):
    """`racer_by_lane` is optional on `prepare_heat`, so absent means "unknown".

    Absent is not the same as "no racers", and treating it that way would make
    every heat with racers refuse to record. Six existing tests in the suite
    arm this way; this one says why it has to keep working.
    """
    race, r1, _ = _setup(db, "nomap", extra_round=False)
    target = crud.get_heats(db, race.id, round_id=r1.id)[0]

    mgr = TimerManager(track_id=1, device=FAKE, session_factory=lambda: db)
    await mgr.prepare_heat(target.id, models.HeatKind.OFFICIAL, lane_mask=0b1111)

    await _finish(mgr)

    db.expire_all()
    after = db.query(models.Heat).filter(models.Heat.id == target.id).one()
    assert lanes.has_results(crud.heat_lanes_of(db, after))
    assert mgr.status().state == TimerState.IDLE.value


class TestProactiveDisarm:
    """Telling the operator before the cars run, not after (#50 follow-up).

    Recording already refuses a stale heat, but only once a run has happened
    and the times have to be keyed in by hand. The mutations that rewrite heats
    now disarm the timer at the moment they do it, while the track is empty.

    Driven through GraphQL rather than through `revalidate_armed_heat`: the
    thing being added is the call, so a test that invokes the method directly
    passes whether or not the resolver makes it.
    """

    @pytest.fixture(autouse=True)
    def registry(self):
        """Own `TIMER_MANAGERS` for each test — it is process-wide."""
        from backend.api.main import TIMER_MANAGERS

        saved = dict(TIMER_MANAGERS)
        TIMER_MANAGERS.clear()
        yield TIMER_MANAGERS
        TIMER_MANAGERS.clear()
        TIMER_MANAGERS.update(saved)

    def _arm_on_registry(self, db: Session, registry, race, heat):
        # `asyncio.run`, not `get_event_loop` — the anyio tests above have
        # already closed the loop that would return, and these tests are sync
        # because `TestClient` is. Arming touches `_event_lock`; nothing on the
        # revalidate path does, so a throwaway loop here is safe.
        racer_by_lane = {
            lane.lane: lane.racer_id
            for lane in crud.heat_lanes_of(db, heat)
            if lane.racer_id is not None
        }
        mgr = TimerManager(
            track_id=race.track_id,
            device=FAKE,
            session_factory=lambda: db,
        )
        asyncio.run(
            mgr.prepare_heat(
                heat.id,
                models.HeatKind.OFFICIAL,
                lane_mask=0b1111,
                racer_by_lane=racer_by_lane,
            )
        )
        registry[race.track_id] = mgr
        return mgr

    def test_correcting_a_prelim_disarms_a_stale_championship_heat(
        self, client, db: Session, registry
    ):
        # Eight racers, not the default six: the claim here is that a *changed*
        # field disarms, so the correction has to change one. Four finalists out
        # of six means any correction leaves at least two of them in the field,
        # and for roughly one schedule in thirty the final was re-drawn
        # identically — which correctly stays armed, so the test failed about one
        # suite run in ten (#57). Eight racers over eight heats gives everyone
        # four runs, so a single ~9s time takes an average from ~1.05 to ~3.0 and
        # drops all four of a heat's racers out of the top four.
        race, r1, r2 = _setup(db, "disarm", extra_round=False, racer_count=8)
        for heat in crud.get_heats(db, race.id, round_id=r1.id):
            _run_heat(db, heat)
        db.commit()

        target = crud.get_heats(db, race.id, round_id=r2.id)[0]
        armed_field = {
            lane.lane: lane.racer_id
            for lane in crud.heat_lanes_of(db, target)
            if lane.racer_id is not None
        }
        mgr = self._arm_on_registry(db, registry, race, target)
        assert mgr.status().state == TimerState.ARMED.value

        # Re-record the prelim with the order flipped, which re-fields the final.
        prelim = crud.get_heats(db, race.id, round_id=r1.id)[0]
        payload = [
            {
                "lane": lane.lane,
                "racerId": lane.racer_id,
                "placeholderSlot": None,
                "time": 9.0 - (lane.racer_id or 0) / 100.0,
                "place": lane.lane,
            }
            for lane in crud.heat_lanes_of(db, prelim)
        ]
        resp = client.post(
            "/graphql",
            json={
                "query": """
                    mutation Update($heatId: Int!, $lanes: [HeatLaneInput!]!) {
                        updateHeatResult(heatId: $heatId, lanes: $lanes) { id }
                    }
                """,
                "variables": {"heatId": prelim.id, "lanes": payload},
            },
        )
        assert resp.status_code == 200
        assert resp.json().get("errors") is None, resp.json()

        # The precondition, asserted rather than assumed. Without this the test
        # passes vacuously whenever the correction happens not to move anyone —
        # which is what #57 was, and what a future change to `_setup` or to
        # advancement could quietly reintroduce.
        db.refresh(target)
        assert {
            lane.lane: lane.racer_id
            for lane in crud.heat_lanes_of(db, target)
            if lane.racer_id is not None
        } != armed_field

        status = mgr.status()
        assert status.state == TimerState.IDLE.value
        assert status.active_heat_id is None
        assert status.last_error and "timer has been cleared" in status.last_error

    def test_deleting_the_armed_heat_disarms_it(self, client, db: Session, registry):
        race, r1, _ = _setup(db, "deleted", extra_round=False)
        db.commit()
        target = crud.get_heats(db, race.id, round_id=r1.id)[0]
        mgr = self._arm_on_registry(db, registry, race, target)

        resp = client.post(
            "/graphql",
            json={
                "query": "mutation D($heatId: Int!) { deleteHeat(heatId: $heatId) }",
                "variables": {"heatId": target.id},
            },
        )
        assert resp.status_code == 200
        assert resp.json().get("errors") is None, resp.json()

        status = mgr.status()
        assert status.state == TimerState.IDLE.value
        assert (
            status.last_error and "active heat was deleted" in status.last_error.lower()
        )

    def test_deleting_a_racer_disarms_a_stale_heat(self, client, db: Session, registry):
        """`deleteRacer` rebuilds an unraced round's heats through
        `bulk_delete_racers` — the same #50 risk any other rebuild carries,
        and until now the only rebuild path with no guard (#309).
        """
        race, r1, _ = _setup(db, "delracer", extra_round=False)
        db.commit()
        target = crud.get_heats(db, race.id, round_id=r1.id)[0]
        mgr = self._arm_on_registry(db, registry, race, target)

        # Any racer in the round works: `generate_heats_for_round` rebuilds
        # the whole round, not just the heats the deleted racer was in.
        victim = db.query(models.Racer).filter(models.Racer.race_id == race.id).first()

        resp = client.post(
            "/graphql",
            json={
                "query": "mutation D($id: Int!) { deleteRacer(id: $id) }",
                "variables": {"id": victim.id},
            },
        )
        assert resp.status_code == 200
        assert resp.json().get("errors") is None, resp.json()

        status = mgr.status()
        assert status.state == TimerState.IDLE.value
        assert status.last_error

    def test_bulk_deleting_racers_disarms_a_stale_heat(
        self, client, db: Session, registry
    ):
        """The check-in desk's bulk path onto the same gap (#309)."""
        race, r1, _ = _setup(db, "bulkdelracer", extra_round=False)
        db.commit()
        target = crud.get_heats(db, race.id, round_id=r1.id)[0]
        mgr = self._arm_on_registry(db, registry, race, target)

        victims = [
            r.id
            for r in db.query(models.Racer)
            .filter(models.Racer.race_id == race.id)
            .limit(2)
            .all()
        ]

        resp = client.post(
            "/graphql",
            json={
                "query": (
                    "mutation D($ids: [Int!]!) { bulkDeleteRacers(racerIds: $ids) }"
                ),
                "variables": {"ids": victims},
            },
        )
        assert resp.status_code == 200
        assert resp.json().get("errors") is None, resp.json()

        status = mgr.status()
        assert status.state == TimerState.IDLE.value
        assert status.last_error

    def test_deleting_the_race_disarms_its_armed_heat(
        self, client, db: Session, registry
    ):
        """`deleteRace` removes every heat of both kinds with no revalidate,
        reachable when deleting a practice or second race on a shared track
        while a heat is armed (#309).
        """
        race, r1, _ = _setup(db, "delrace", extra_round=False)
        db.commit()
        target = crud.get_heats(db, race.id, round_id=r1.id)[0]
        mgr = self._arm_on_registry(db, registry, race, target)

        resp = client.post(
            "/graphql",
            json={
                "query": "mutation D($id: Int!) { deleteRace(id: $id) }",
                "variables": {"id": race.id},
            },
        )
        assert resp.status_code == 200
        assert resp.json().get("errors") is None, resp.json()

        status = mgr.status()
        assert status.state == TimerState.IDLE.value
        assert (
            status.last_error and "active heat was deleted" in status.last_error.lower()
        )

    def test_an_untouched_heat_stays_armed(self, client, db: Session, registry):
        """The guard must not disarm the operator mid-race for no reason."""
        race, r1, _ = _setup(db, "untouched", extra_round=False)
        db.commit()
        heats = crud.get_heats(db, race.id, round_id=r1.id)
        target, other = heats[0], heats[1]
        mgr = self._arm_on_registry(db, registry, race, target)

        # Record a *different* heat in the same round. Nothing re-fields the
        # armed one — a general round's field is the roster.
        payload = [
            {
                "lane": lane.lane,
                "racerId": lane.racer_id,
                "placeholderSlot": None,
                "time": 3.0 + lane.lane / 10,
                "place": lane.lane,
            }
            for lane in crud.heat_lanes_of(db, other)
        ]
        resp = client.post(
            "/graphql",
            json={
                "query": """
                    mutation Update($heatId: Int!, $lanes: [HeatLaneInput!]!) {
                        updateHeatResult(heatId: $heatId, lanes: $lanes) { id }
                    }
                """,
                "variables": {"heatId": other.id, "lanes": payload},
            },
        )
        assert resp.json().get("errors") is None, resp.json()

        status = mgr.status()
        assert status.state == TimerState.ARMED.value
        assert status.active_heat_id == target.id
