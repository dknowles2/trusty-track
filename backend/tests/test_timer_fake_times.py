"""The fake timer's times, and why they can be made to repeat.

Random by default, because a fake timer that reported 3.412 s every time you
re-ran the same heat reads as the app being broken rather than as the timer
being fake.

Repeatable on request, because the documentation screenshots race on it. With
a fresh time in every image, every screenshot differed on every run — so a
change to one page rewrote roughly fifty binary files, and two branches
touching the documentation conflicted on all fifty. None of that churn is
visible in a diff, which is what made it read as noise rather than as something
with a cause.
"""

import pytest

from backend import demo_seed
from backend.db import models
from backend.services.timer.devices import (
    ALL_PROFILES,
    DEFAULT_PROFILE,
    FAKE,
    by_key,
    fake,
)
from backend.services.timer.devices.base import LaneResult
from backend.services.timer.manager import TimerManager, device_for
from backend.services.timer.state_machine import TimerState


@pytest.fixture
def seeded(monkeypatch):
    monkeypatch.setenv(demo_seed.SEED_VARIABLE, "a-fixed-seed")


class TestWithoutASeed:
    def test_two_runs_of_the_same_heat_differ(self, monkeypatch):
        monkeypatch.delenv(demo_seed.SEED_VARIABLE, raising=False)

        first = fake.lane_times([1, 2, 3, 4], key="Derby#1")
        second = fake.lane_times([1, 2, 3, 4], key="Derby#1")

        assert [t for _, t in first] != [t for _, t in second]


@pytest.mark.usefixtures("seeded")
class TestWithASeed:
    def test_the_same_heat_gets_the_same_times(self):
        assert fake.lane_times([1, 2, 3], key="Derby#1") == fake.lane_times(
            [1, 2, 3], key="Derby#1"
        )

    def test_a_different_heat_gets_different_times(self):
        """Otherwise every heat of the race would be a dead heat, and the
        standings screenshot would be a column of identical averages."""
        first = fake.lane_times([1, 2, 3], key="Derby#1")
        second = fake.lane_times([1, 2, 3], key="Derby#2")

        assert [t for _, t in first] != [t for _, t in second]

    def test_a_heat_does_not_depend_on_what_ran_before_it(self):
        """The property the key exists for.

        A single generator drawn from in the order heats happened to be run
        would give a spec regenerated on its own different times from the same
        spec regenerated alongside the others — so the screenshots would churn
        again, for a reason nobody could see in the diff.
        """
        alone = fake.lane_times([1, 2], key="Derby#7")

        for other in range(5):
            fake.lane_times([1, 2], key=f"Other Race#{other}")
        after_others = fake.lane_times([1, 2], key="Derby#7")

        assert alone == after_others


class TestTheTimesThemselves:
    def test_fastest_first_so_the_order_is_the_placement(self):
        times = [t for _, t in fake.lane_times([1, 2, 3, 4, 5, 6], key="k")]

        assert times == sorted(times)

    def test_every_lane_gets_one(self):
        assert {lane for lane, _ in fake.lane_times([2, 4, 5], key="k")} == {2, 4, 5}

    def test_they_land_in_the_window(self):
        for _, seconds in fake.lane_times(list(range(1, 9)), key="k"):
            assert fake.FASTEST_SECONDS <= seconds < fake.SLOWEST_SECONDS

    def test_no_lanes_is_no_times(self):
        assert fake.lane_times([], key="k") == []

    def test_times_are_rounded_like_a_real_device_rather_than_raw_float_noise(self):
        """Issue #763. Before the fix this was
        ``FASTEST_SECONDS + source.random() * span`` with nothing rounding
        it, so a heat's time could be ``3.41412257608823`` -- visible,
        digit for digit, in the Edit modal's input and in a CSV export.
        Every real timer profile reports a handful of decimal digits, never
        raw float noise, so the fake one should too.
        """
        for _, seconds in fake.lane_times(list(range(1, 9)), key="rounding"):
            assert round(seconds, 3) == seconds, (
                f"{seconds!r} carries more than three decimal places"
            )

    def test_rounding_never_pushes_a_time_up_to_the_window_s_edge(self):
        """A value at the very top of the window (e.g. 3.99961) rounds to
        4.0, which is `SLOWEST_SECONDS` itself -- exactly what
        `test_they_land_in_the_window` above says never happens. Repeated
        rather than assumed from one seed, since the failure only shows up
        within 0.0005 of the ceiling."""
        for offset in range(1, 1000):
            key = f"edge-{offset}"
            for _, seconds in fake.lane_times([1], key=key):
                assert fake.FASTEST_SECONDS <= seconds < fake.SLOWEST_SECONDS

    def test_rounded_time_clamps_exact_ceiling_and_preserves_floor(self):
        assert fake._rounded_time(fake.FASTEST_SECONDS) == fake.FASTEST_SECONDS
        assert fake._rounded_time(3.99961) == 3.999
        assert fake._rounded_time(fake.SLOWEST_SECONDS) == 3.999
        assert fake._rounded_time(3.5004) == 3.5


class TestFakeProfileAndManager:
    def test_fake_profile_invariants_and_registry(self):
        assert FAKE.key == "fake"
        assert FAKE.name == "Fake Timer"
        assert FAKE.baud_rate == 0
        assert FAKE.requires_serial is False
        assert FAKE.gate_state_is_knowable is False
        assert FAKE.gate_open_starts_race is False
        assert FAKE.polls_the_gate() is False
        assert FAKE.releases_the_gate() is False
        assert FAKE.indicates_timing_started is False
        assert FAKE.has_countdown_clock is False
        assert FAKE.has_photo_finish_trigger is False
        assert FAKE.probe == ()
        assert FAKE.identification == ()
        assert FAKE.prepare_heat_commands(0b11111111) == []
        assert FAKE.abort_commands() == []
        assert FAKE.force_results_commands() == []
        assert FAKE.parse_line(b"A=3.001!") is None
        assert FAKE.is_identified_by(b"anything") is False

        assert FAKE not in ALL_PROFILES
        assert by_key("fake") is FAKE
        assert device_for(models.TimerType.FAKE, "microwizard") is FAKE
        assert (
            device_for(models.TimerType.AUTO_DETECT_BACKEND, "fake") is DEFAULT_PROFILE
        )

    async def test_fake_manager_lifecycle_and_reset_never_disconnects(self):
        mgr = TimerManager(
            track_id=1, device=FAKE, remote_start_installed=True, lane_count=8
        )
        assert mgr._state is TimerState.IDLE
        assert mgr.can_remote_start() is False
        assert (
            await mgr.release_start_gate() == "Fake Timer cannot release the start gate"
        )

        # Arm an 8-lane heat (exceeds default max_lanes=6; no mask commands sent)
        assert (
            await mgr.prepare_heat(
                heat_id=10,
                kind=models.HeatKind.OFFICIAL,
                lane_mask=0b11111111,
            )
            is True
        )
        assert mgr._state is TimerState.ARMED

        # Wrong heat_id rejected; matching heat_id transitions to RUNNING
        assert await mgr.inject_race_started_if_armed(999) is False
        assert await mgr.inject_race_started_if_armed(10) is True
        assert mgr._state is TimerState.RUNNING

        # Abort returns cleanly to IDLE
        await mgr.abort_heat()
        assert mgr._state is TimerState.IDLE
        assert mgr._active_heat_id is None

        # Bench test heat arms and finishes cleanly via force_results
        assert await mgr.prepare_test_heat(4, guard_busy=True) is True
        assert mgr._state is TimerState.ARMED
        assert mgr._test_run is True
        await mgr.inject_event(LaneResult(lane=1, time_seconds=3.123, place=1))
        await mgr.force_results()
        assert mgr._state is TimerState.IDLE
        assert mgr._test_run is True

        # Reset from FAULT lands in IDLE, never DISCONNECTED
        mgr._state = TimerState.FAULT
        mgr._last_error = "synthetic fault"
        await mgr.reset()
        assert mgr._state is TimerState.IDLE
        assert mgr._last_error is None
        assert mgr._test_run is False
