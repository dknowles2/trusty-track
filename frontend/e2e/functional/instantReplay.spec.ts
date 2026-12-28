/**
 * Instant replay end to end (#177 stage 1b, extended by stages 2, 3 and 4):
 * a camera captures through `FakeCamera` (`?fake=1`), uploads to
 * `POST /replay/`, and a display with `replays` on plays the clip back
 * after its own results overlay. Stage 4 adds finish-frame markers, the
 * slow-motion window and multi-camera ordering — its own tests are the
 * standalone "results-flow overlay shows finish-frame markers" test below
 * and the last two tests inside the `describe.serial` block, which need a
 * *stored* clip (Keep replay clips on) to open the ▶ modal from the
 * Schedule tab.
 *
 * Two browser contexts beside the operator's, the same reason
 * `displays.spec.ts` uses two: a camera and a display are different
 * machines, and neither holds a PIN.
 *
 * **Every test warms up on one heat before the heat it actually asserts
 * on.** `observeHeatResult`'s own `seen === null` rule (`resultsOverlay.ts`,
 * reused here unchanged) treats the *first* non-null payload a fresh
 * subscription ever receives as history, not news — right for a screen
 * reconnecting mid-event, and it means the very first heat of a brand-new
 * race never fires the camera's own capture either, the same "edge, not a
 * state" property `screenshot-observation.spec.ts` already works around by
 * recording a heat "while the projector tab is watching." A warm-up heat
 * moves `seenHeatResult`/`seenReplay` off `null` before anything under
 * test is recorded.
 *
 * **Every extra `browser.newContext()` this file opens gets an explicit
 * `.close()` before its test returns — cameras always did; displays now
 * do too (#1205).** Playwright's own `page`/`context` fixtures are
 * test-scoped and close themselves; a context opened by hand inside a test
 * body is not, and `browser` itself is worker-scoped, so a context nobody
 * closes lives on into whichever test this worker runs next. This file's
 * own twelve tests used to be spread across up to four workers, each
 * running only a few of them, interleaved with dozens of unrelated, light
 * specs — so a leaked display context or two rarely accumulated far
 * before Playwright recycled the worker. Now that the whole file runs on
 * one worker's single, continuous browser session
 * (`playwright.config.ts`'s `replay` project), every leaked context from
 * every earlier test in the file is still open — a live WebSocket
 * subscription, a rendering `<video>` — when a later test starts, and
 * ten of them (every `display`/`displayOn`/`displayOff`/`ceremonyDisplay`/
 * `laterDisplay` this file ever opened, across six tests, none of them
 * closed) reliably wedged whichever test happened to run last: not the
 * *same* test each time, which is what pointed at cumulative resource
 * exhaustion rather than a bug in any one test's own logic. Reproduced
 * directly — the last test in the file hung for its own describe block's
 * full 600s ceiling in three separate runs, and running the same tests
 * without whatever ran before them passed in seconds every time.
 */

import { test, expect } from '@playwright/test';
import { ensureConfigured, gql, seedRace, trackPoolName } from './support';
import {
    finishHeat,
    officialHeatsInOrder,
    openCamera,
    openObservation,
    runHeatToStart,
    scheduleWithSpareHeats,
    waitForClipUpload,
} from './instantReplayHelpers';

// Raised from 180s/45s-per-upload to 300s/90s (#177 stage 4 review) once
// this file's own camera-heavy test count grew from four to seven — the
// same "headroom under a busy CI runner" reasoning the `describe.serial`
// block below already gives its own 90s upload waits, now applied to the
// file's top-level tests too. A CI run reproduced this concretely: with
// stage 4's tests added, `a heat re-run plays its corrected clip`
// (unmodified, pre-existing) hit its old 45s `waitForResponse` ceiling
// twice under shared-runner contention, while every other job on the same
// PR passed — evidence of headroom, not of a logic break in that test.
test.setTimeout(300_000);


test('a camera uploads through FakeCamera, and a replays-on display plays the clip', async ({ browser, page }) => {
    await ensureConfigured(page);
    const { raceId } = await seedRace(page, 'Instant Replay Playback Race');
    await scheduleWithSpareHeats(page, raceId, 3);
    const heats = await officialHeatsInOrder(page, raceId);
    expect(heats.length).toBeGreaterThanOrEqual(4);
    const [timingWarmUp, replayWarmUp, underTest, afterward] = heats;

    const cameraContext = await browser.newContext();
    const camera = await cameraContext.newPage();
    await openCamera(camera, raceId, 'spec-camera-playback');
    await expect(camera.getByTestId('camera-status-line')).toContainText('Listening to', {
        timeout: 15000,
    });

    // The camera registered against the race's own track with no picker
    // anywhere (#1293) — the Displays panel's camera row says so too,
    // read-only, rather than offering a blank "Choose a track…" over every
    // track in the install.
    const trackName = trackPoolName(test.info().parallelIndex);
    await page.goto(`/race/${raceId}/displays`);
    await expect(page.getByTestId('displays-list')).toContainText(`Listening to ${trackName}`, {
        timeout: 15000,
    });

    const display = await (await browser.newContext()).newPage();
    await openObservation(display, raceId, 'spec-display-playback');

    // First warm-up: moves the camera's own `timingStats`-keyed `seen`
    // state off `null` — see this file's own header docs. Deliberately no
    // clip is asserted here; the whole point is that it is swallowed as
    // the subscription's own opening observation.
    await runHeatToStart(page, timingWarmUp.id);
    await finishHeat(page, timingWarmUp.id);
    await camera.waitForTimeout(2000);

    // Second warm-up: the camera now captures and uploads normally (its own
    // `seen` is warm), which produces this race's *first* clip — and a
    // first clip is exactly what a fresh `heatReplay` subscription's own
    // opening payload would be, so the *display*'s copy of the same rule
    // swallows it too. Needed once, for the display's own `seenReplay`.
    await runHeatToStart(page, replayWarmUp.id);
    await finishHeat(page, replayWarmUp.id);
    await waitForClipUpload(page, raceId, replayWarmUp.id, 'spec-camera-playback');
    await display.waitForTimeout(2000);

    // The heat under test.
    await runHeatToStart(page, underTest.id);
    await finishHeat(page, underTest.id);
    await waitForClipUpload(page, raceId, underTest.id, 'spec-camera-playback');
    await expect(camera.getByTestId('camera-status-line')).toContainText('uploaded', { timeout: 15000 });

    // Nothing further in this test needs the camera capturing — closing its
    // context here rather than at the test's own end stops the real
    // VideoEncoder pipeline from burning CPU on a shared CI runner for the
    // ~60s the playback assertions below can take, freeing that headroom for
    // whatever else this worker's shard is running alongside it.
    await cameraContext.close();

    // The display, with replays on by default, plays the clip.
    const video = display.getByTestId('replay-video');
    await expect(video).toBeVisible({ timeout: 15000 });
    await expect(video).toHaveAttribute('src', /\/replay\//);

    // It shows twice (the default `showings`) and then disappears on its own.
    await expect(display.getByTestId('replay-player')).toBeHidden({ timeout: 60000 });

    // Preparing the next heat purges the previous heat's clip (#177 stage
    // 1a's retention rule) — nothing left for a fresh display to show.
    await runHeatToStart(page, afterward.id);
    const laterDisplay = await (await browser.newContext()).newPage();
    await openObservation(laterDisplay, raceId, 'spec-display-late');
    await laterDisplay.waitForTimeout(2000);
    await expect(laterDisplay.getByTestId('replay-video')).toHaveCount(0);

    // Finish the spare heat so the track is not left with an
    // armed-and-never-finished heat for whatever runs after this
    // (`.claude/rules/timers.md`'s #337) — this file now runs its own
    // twelve tests one after another on one worker's single track (#1205),
    // so a heat left RUNNING here is no longer a rare adjacency, it is the
    // very next test, every time. Confirmed the hard way: without this, the
    // next test's own `prepareHeat` never gets a chance to run and every
    // heat after this one in the file goes unrecorded.
    await finishHeat(page, afterward.id);
    // See this file's own header docs — every extra context gets closed now.
    await display.context().close();
    await laterDisplay.context().close();
});

test('the results-flow overlay shows finish-frame markers, and they are not clickable (#177 stage 4)', async ({
    browser,
    page,
}) => {
    await ensureConfigured(page);
    const { raceId } = await seedRace(page, 'Instant Replay Overlay Markers Race');
    await scheduleWithSpareHeats(page, raceId, 3);
    const heats = await officialHeatsInOrder(page, raceId);
    expect(heats.length).toBeGreaterThanOrEqual(3);
    const [timingWarmUp, replayWarmUp, underTest] = heats;

    const cameraContext = await browser.newContext();
    const camera = await cameraContext.newPage();
    await openCamera(camera, raceId, 'spec-camera-overlay-marks');
    await expect(camera.getByTestId('camera-status-line')).toContainText('Listening to', {
        timeout: 15000,
    });

    const display = await (await browser.newContext()).newPage();
    await openObservation(display, raceId, 'spec-display-overlay-marks');

    await runHeatToStart(page, timingWarmUp.id);
    await finishHeat(page, timingWarmUp.id);
    await camera.waitForTimeout(2000);

    await runHeatToStart(page, replayWarmUp.id);
    await finishHeat(page, replayWarmUp.id);
    await waitForClipUpload(page, raceId, replayWarmUp.id, 'spec-camera-overlay-marks');
    await display.waitForTimeout(2000);

    await runHeatToStart(page, underTest.id);
    await finishHeat(page, underTest.id);
    await waitForClipUpload(page, raceId, underTest.id, 'spec-camera-overlay-marks');
    await cameraContext.close();

    const video = display.getByTestId('replay-video');
    await expect(video).toBeVisible({ timeout: 15000 });

    // The timeline strip renders — one tick per lane that actually
    // finished inside the clip — but every tick is `disabled`: the
    // auto-playing overlay is not something anybody is meant to touch
    // (`ReplayPlayer`'s own `controls` flag is what the modal below sets
    // and this overlay never does). `disabled` is the assertion itself —
    // a disabled `<button>` cannot fire a click handler at all, by HTML's
    // own semantics, so there is nothing further to prove by clicking one;
    // the clip's own short, twice-through playback (`showings`) makes "is
    // it still playing a moment later" an inherently racy thing to assert
    // on instead.
    const marks = display.locator('[data-testid^="replay-finish-mark-"]');
    await expect(marks.first()).toBeVisible({ timeout: 15000 });
    await expect(marks.first()).toBeDisabled();
    await display.context().close();
});

test('a display with replays off never shows the clip', async ({ browser, page }) => {
    await ensureConfigured(page);
    const { raceId } = await seedRace(page, 'Instant Replay Off Race');
    await scheduleWithSpareHeats(page, raceId);
    const [warmUp, underTest] = await officialHeatsInOrder(page, raceId);

    const camera = await (await browser.newContext()).newPage();
    await openCamera(camera, raceId, 'spec-camera-off');
    await expect(camera.getByTestId('camera-status-line')).toContainText('Listening to', {
        timeout: 15000,
    });

    const display = await (await browser.newContext()).newPage();
    await openObservation(display, raceId, 'spec-display-off');

    // Turn replays off for this display before anything is recorded.
    await gql(
        page,
        `mutation IRAssignOff($displayId: String!) {
            assignDisplay(displayId: $displayId, view: STANDINGS, replays: false) { displayId }
        }`,
        { displayId: 'spec-display-off' },
    );

    await runHeatToStart(page, warmUp.id);
    await finishHeat(page, warmUp.id);
    await camera.waitForTimeout(2000);

    await runHeatToStart(page, underTest.id);
    await finishHeat(page, underTest.id);
    await waitForClipUpload(page, raceId, underTest.id, 'spec-camera-off');
    // Nothing further needs the camera capturing — see the first test's own
    // comment on why this is closed as soon as it stops being needed.
    await camera.context().close();

    // The clip exists (the camera uploaded it) — this display simply never
    // acts on it.
    await display.waitForTimeout(3000);
    await expect(display.getByTestId('replay-video')).toHaveCount(0);
    await display.context().close();
});

test('a reconnecting display does not replay a result from before it reloaded', async ({ browser, page }) => {
    await ensureConfigured(page);
    const { raceId } = await seedRace(page, 'Instant Replay Reconnect Race');
    await scheduleWithSpareHeats(page, raceId);
    const [warmUp, underTest] = await officialHeatsInOrder(page, raceId);

    const camera = await (await browser.newContext()).newPage();
    await openCamera(camera, raceId, 'spec-camera-reconnect');
    await expect(camera.getByTestId('camera-status-line')).toContainText('Listening to', {
        timeout: 15000,
    });

    const display = await (await browser.newContext()).newPage();
    await openObservation(display, raceId, 'spec-display-reconnect');

    await runHeatToStart(page, warmUp.id);
    await finishHeat(page, warmUp.id);
    await camera.waitForTimeout(2000);

    await runHeatToStart(page, underTest.id);
    await finishHeat(page, underTest.id);
    await waitForClipUpload(page, raceId, underTest.id, 'spec-camera-reconnect');
    // Nothing further needs the camera capturing — see the first test's own
    // comment on why this is closed as soon as it stops being needed.
    await camera.context().close();

    // Let the clip actually finish uploading and the server settle before
    // reloading — the reconnect has to land *after* the clip already exists,
    // which is the case that must not replay.
    await display.waitForTimeout(2000);

    // A reload is a fresh subscription: `heatReplay`'s opening payload for
    // this new connection already names the clip that exists right now, and
    // the `seen === null` rule must treat that as history, not news.
    await display.reload();
    await display.waitForLoadState('networkidle');
    await display.waitForTimeout(3000);
    await expect(display.getByTestId('replay-video')).toHaveCount(0);
    await display.context().close();
});

test('a clip cut long after the ring has evicted its own opening keyframe still plays', async ({ browser, page }) => {
    // The regression a review caught before merge: a `MediaRecorder`-based
    // capture pipeline carried its container header only in the very first
    // timesliced chunk of a recording session, and the ring's own age-based
    // eviction discarded that chunk like any other once the session ran
    // longer than the ring's own capacity — which every real capture does,
    // since a camera is opened and aimed well before the first heat.
    // `capture.ts` now forces a fresh keyframe roughly every second and
    // `mux.ts` writes a fresh container header for whatever chunks a cut
    // hands it, so this should no longer depend on chunk 0 surviving at all
    // — proven here by actually waiting past the ring's own capacity before
    // cutting anything, then asserting the resulting clip is not merely
    // *uploaded* but genuinely decodable.
    //
    // `ringMs=3000` shrinks `Camera.tsx`'s own ~10s default down to 3s for
    // this page only — a real camera never sets this. The property under
    // test (a cut long after the ring's own opening keyframe is gone) does
    // not depend on the window's actual size, only on it having rolled over
    // at least once; a real 10s wait proved the identical thing at ~4x the
    // wall-clock cost and ~4x the encoded frames, on a shard already running
    // the rest of the functional suite alongside it.
    await ensureConfigured(page);
    const { raceId } = await seedRace(page, 'Instant Replay Eviction Race');
    await scheduleWithSpareHeats(page, raceId, 3);
    const heats = await officialHeatsInOrder(page, raceId);
    expect(heats.length).toBeGreaterThanOrEqual(3);
    // Three heats warm up two independent `seen === null` edges before the
    // one under test — the camera's own (`timingStats`) and the display's
    // own (`heatReplay`), exactly as the first test in this file explains.
    const [camWarmUp, displayWarmUp, underTest] = heats;

    const camera = await (await browser.newContext()).newPage();
    await openCamera(camera, raceId, 'spec-camera-eviction', '&ringMs=3000');
    await expect(camera.getByTestId('camera-status-line')).toContainText('Listening to', {
        timeout: 15000,
    });

    const display = await (await browser.newContext()).newPage();
    await openObservation(display, raceId, 'spec-display-eviction');

    // Warm-up 1: swallowed by the camera's own `seenHeatResult` — no clip
    // yet.
    await runHeatToStart(page, camWarmUp.id);
    await finishHeat(page, camWarmUp.id);
    await camera.waitForTimeout(2000);

    // Warm-up 2: the camera now captures — this race's first clip, which is
    // exactly what the display's own fresh `heatReplay` subscription reads
    // as its opening payload and swallows in turn.
    await runHeatToStart(page, displayWarmUp.id);
    await finishHeat(page, displayWarmUp.id);
    await waitForClipUpload(page, raceId, displayWarmUp.id, 'spec-camera-eviction');
    await display.waitForTimeout(1000);

    // Sit past the shrunk 3s ring — several keyframe cycles beyond it — before
    // cutting anything under test. This is the actual shape of the bug: not
    // "a clip cut inside the ring's own opening window," but a camera left
    // running well past it, which is every real capture.
    await camera.waitForTimeout(4500);

    await runHeatToStart(page, underTest.id);
    await finishHeat(page, underTest.id);
    await waitForClipUpload(page, raceId, underTest.id, 'spec-camera-eviction');
    // Nothing further needs the camera capturing — see the first test's own
    // comment on why this is closed as soon as it stops being needed.
    await camera.context().close();

    // Not just "an upload happened" — an upload happens whether or not the
    // file is playable, which is exactly how the original bug shipped with
    // every automated check green. The clip must actually decode.
    const video = display.getByTestId('replay-video');
    await expect(video).toBeVisible({ timeout: 15000 });
    await expect
        .poll(async () => video.evaluate((el: HTMLVideoElement) => el.readyState), { timeout: 10000 })
        .toBeGreaterThanOrEqual(2); // HAVE_CURRENT_DATA or better — real decoded frame data
    const duration = await video.evaluate((el: HTMLVideoElement) => el.duration);
    expect(Number.isFinite(duration)).toBe(true);
    expect(duration).toBeGreaterThan(0);
    await display.context().close();
});

