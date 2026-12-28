/**
 * Instant replay stored retention, Schedule-tab playback modal, and
 * intermission highlights end to end (#177 stages 2–4).
 * Split from `instantReplay.spec.ts` so CI can shard the `replay` project
 * across runners while keeping each runner single-worker.
 */

import { test, expect } from '@playwright/test';
import { ensureConfigured, gql, seedRace } from './support';
import {
    finishHeat,
    officialHeatsInOrder,
    openCamera,
    openObservation,
    runHeatToStart,
    scheduleWithSpareHeats,
    setKeepReplays,
    waitForClipUpload,
} from './instantReplayHelpers';

test.setTimeout(300_000);

test.describe.serial('stored retention and intermission highlights, install-wide, so these four run serially rather than racing each other over the shared keepReplays flag (#177 stages 2 and 3)', () => {
    // Confined to one worker (serial mode), with a real System Settings
    // round trip between most of the four tests and two camera uploads
    // apiece — comfortably inside the file's own 180s default alone, but
    // this group also raises its own upload waits to 90s (from the file's
    // usual 45s) for headroom under a busy CI runner, and four tests'
    // worth of that has to fit under one ceiling.
    //
    // Stage 3's own "highlights" test used to sit in a second, sibling
    // `describe.serial` block. Each block serialized *within* itself but
    // not against the other, and `playwright.config.ts`'s `fullyParallel:
    // true` let the two run concurrently in different workers against the
    // same backend whenever the whole file runs together — reproduced
    // directly: "no ▶ appears... when Keep replay clips is off" (this
    // block's own second test) failed because the highlights test had
    // flipped the install-wide flag back on while that assertion's heat
    // was still in flight. CI's own sharding happened to keep the two
    // blocks apart, which was incidental isolation, not a fix — a
    // rebalanced shard could have started flaking it at any time. One
    // block, one worker, is what actually serializes them against each
    // other.
    //
    // Was raised to 600s from an original 400s once #177 stage 4 added two
    // more camera-heavy tests to this block, back when this whole file still
    // shared the `chromium` worker pool: six tests' worth of real WebCodecs
    // encoding on this block's own worker, contending with whatever else of
    // the file was running on the *other* workers at the same time. That
    // contention is gone twice over since: #1205 put the whole file on one
    // single, continuous `replay` worker, so nothing in this file ever runs
    // concurrently with another part of it any more; and #1212 orders `replay`
    // strictly after `chromium` in CI (`ci.yml`'s `e2e` job), so nothing
    // outside this file is driving the shared Vite dev server while this
    // block runs either. 600s was sized for a contention model that no
    // longer applies — but lowering it is only a mitigation (a stall still
    // costs whatever the new ceiling is, once, before a retry clears it), and
    // the real fix is the ordering above, so this stays evidence-driven
    // rather than guessed down.
    //
    // Measured against two green CI runs on this tree (35303267590,
    // 35309685831), from the `[replay]` list-reporter timestamps: every test
    // in this block completes in 12–29s, the slowest being "retention keeps
    // only the last N heats' clips" (28.3s and 29.0s) — the one test here
    // making three sequential `waitForClipUpload` calls, each independently
    // capped at 90s. 300_000 keeps better than 10x margin over that observed
    // max (300s / 29s ≈ 10.3x, comfortably past the 3x floor) while still
    // covering that same test's three 90s upload-wait ceilings stacked to
    // their full extent (270s) plus headroom for its surrounding 15s
    // assertions, in the pathological case where every one of them is
    // genuinely just slow rather than stalled outright. A real stall — the
    // kind #1212 found, silent for the entire ceiling with an `ECONNRESET` in
    // the Vite log — now surfaces in half the time instead of ten minutes.
    test.describe.configure({ timeout: 300_000 });

    test.afterAll(async ({ browser }) => {
        // Belt and braces beyond each test's own `finally`: whichever test
        // ran last leaves the install-wide flag exactly as every other spec
        // in the suite assumes it — off — even if a test above threw before
        // reaching its own restore.
        const page = await (await browser.newContext()).newPage();
        await ensureConfigured(page);
        await setKeepReplays(page, { on: false });
        await page.context().close();
    });

    test('the Schedule tab offers a ▶ once Keep replay clips is on, playing a decodable clip, and it survives the next heat', async ({
        browser,
        page,
    }) => {
        await ensureConfigured(page);
        const { raceId } = await seedRace(page, 'Instant Replay Stored Race');
        await scheduleWithSpareHeats(page, raceId, 3);
        const heats = await officialHeatsInOrder(page, raceId);
        expect(heats.length).toBeGreaterThanOrEqual(4);
        const [camWarmUp, displayWarmUp, underTest, afterward] = heats;

        await setKeepReplays(page, { on: true });

        try {
            const camera = await (await browser.newContext()).newPage();
            await openCamera(camera, raceId, 'spec-camera-stored');
            await expect(camera.getByTestId('camera-status-line')).toContainText('Listening to', {
                timeout: 15000,
            });

            // Two warm-ups, exactly as every other test in this file — the
            // camera's own `seen === null` edge, then the first clip a fresh
            // `heatReplay` subscription would otherwise swallow. Stage 2's own
            // storage does not depend on a display being open at all, but the
            // camera still needs to be past its own warm-up before it captures
            // anything.
            await runHeatToStart(page, camWarmUp.id);
            await finishHeat(page, camWarmUp.id);
            await camera.waitForTimeout(2000);

            await runHeatToStart(page, displayWarmUp.id);
            await finishHeat(page, displayWarmUp.id);
            await waitForClipUpload(page, raceId, displayWarmUp.id, 'spec-camera-stored');

            await runHeatToStart(page, underTest.id);
            await finishHeat(page, underTest.id);
            await waitForClipUpload(page, raceId, underTest.id, 'spec-camera-stored');
            await camera.context().close();

            await page.goto(`/race/${raceId}/control/schedule`);
            await page.waitForLoadState('networkidle');
            const replayButton = page.getByTestId(`heat-replay-btn-${underTest.id}`);
            await expect(replayButton).toBeVisible({ timeout: 15000 });

            await replayButton.click();
            const video = page.getByTestId('replay-video');
            await expect(video).toBeVisible({ timeout: 15000 });
            await expect(video).toHaveAttribute('src', /\/replay\//);
            await expect
                .poll(async () => video.evaluate((el: HTMLVideoElement) => el.duration), { timeout: 10000 })
                .toBeGreaterThan(0);
            await page.keyboard.press('Escape');

            // Preparing the *next* heat is stage 1a's own purge trigger
            // (`discard_or_retain`) — with the setting on, it must be a no-op:
            // the ▶ for the heat under test survives. Finished, not just
            // armed — an armed-and-never-finished heat leaves the track's
            // one `TimerManager` RUNNING, which refuses to arm a later
            // heat (`.claude/rules/timers.md`'s #337) and would starve
            // every later test sharing this worker's own track.
            await runHeatToStart(page, afterward.id);
            await finishHeat(page, afterward.id);
            await page.goto(`/race/${raceId}/control/schedule`);
            await page.waitForLoadState('networkidle');
            await expect(page.getByTestId(`heat-replay-btn-${underTest.id}`)).toBeVisible({ timeout: 15000 });
        } finally {
            await setKeepReplays(page, { on: false });
        }
    });

    test('no ▶ appears on the Schedule tab when Keep replay clips is off', async ({ browser, page }) => {
        await ensureConfigured(page);
        const { raceId } = await seedRace(page, 'Instant Replay No Storage Race');
        await scheduleWithSpareHeats(page, raceId);
        const [warmUp, underTest] = await officialHeatsInOrder(page, raceId);

        const camera = await (await browser.newContext()).newPage();
        await openCamera(camera, raceId, 'spec-camera-no-storage');
        await expect(camera.getByTestId('camera-status-line')).toContainText('Listening to', {
            timeout: 15000,
        });

        await runHeatToStart(page, warmUp.id);
        await finishHeat(page, warmUp.id);
        await camera.waitForTimeout(2000);

        await runHeatToStart(page, underTest.id);
        await finishHeat(page, underTest.id);
        await waitForClipUpload(page, raceId, underTest.id, 'spec-camera-no-storage');
        await camera.context().close();

        // The clip exists (the camera uploaded it, and it plays on a display
        // right after the results overlay) — it is simply never persisted as a
        // `HeatReplay` row, since `keepReplays` is off, which is this
        // install's own default and so needs no setup here.
        await page.goto(`/race/${raceId}/control/schedule`);
        await page.waitForLoadState('networkidle');
        await expect(page.getByText(`Heat ${underTest.heatNumber}`)).toBeVisible();
        await expect(page.getByTestId(`heat-replay-btn-${underTest.id}`)).toHaveCount(0);
    });

    test('retention keeps only the last N heats\' clips', async ({ browser, page }) => {
        await ensureConfigured(page);
        const { raceId } = await seedRace(page, 'Instant Replay Retention Race');
        await scheduleWithSpareHeats(page, raceId, 3);
        const heats = await officialHeatsInOrder(page, raceId);
        expect(heats.length).toBeGreaterThanOrEqual(4);
        const [camWarmUp, first, second, third] = heats;

        // N=1: only the most recently active heat's clip should ever survive.
        await setKeepReplays(page, { on: true, retentionHeats: 1 });

        try {
            const camera = await (await browser.newContext()).newPage();
            await openCamera(camera, raceId, 'spec-camera-retention');
            await expect(camera.getByTestId('camera-status-line')).toContainText('Listening to', {
                timeout: 15000,
            });

            await runHeatToStart(page, camWarmUp.id);
            await finishHeat(page, camWarmUp.id);
            await camera.waitForTimeout(2000);

            await runHeatToStart(page, first.id);
            await finishHeat(page, first.id);
            await waitForClipUpload(page, raceId, first.id, 'spec-camera-retention');

            await page.goto(`/race/${raceId}/control/schedule`);
            await page.waitForLoadState('networkidle');
            await expect(page.getByTestId(`heat-replay-btn-${first.id}`)).toBeVisible({ timeout: 15000 });

            await runHeatToStart(page, second.id);
            await finishHeat(page, second.id);
            await waitForClipUpload(page, raceId, second.id, 'spec-camera-retention');
            await camera.context().close();

            // N=1 purged the first heat's clip the moment the second's landed.
            await page.goto(`/race/${raceId}/control/schedule`);
            await page.waitForLoadState('networkidle');
            await expect(page.getByTestId(`heat-replay-btn-${second.id}`)).toBeVisible({ timeout: 15000 });
            await expect(page.getByTestId(`heat-replay-btn-${first.id}`)).toHaveCount(0);

            // Mutation-test the bound itself: raise it, run a third heat, and
            // confirm the second heat's clip — which N=1 would have purged the
            // identical way — now survives.
            await setKeepReplays(page, { on: true, retentionHeats: 1000 });
            const camera2 = await (await browser.newContext()).newPage();
            await openCamera(camera2, raceId, 'spec-camera-retention-2');
            await expect(camera2.getByTestId('camera-status-line')).toContainText('Listening to', {
                timeout: 15000,
            });
            await runHeatToStart(page, third.id);
            await finishHeat(page, third.id);
            await waitForClipUpload(page, raceId, third.id, 'spec-camera-retention-2');
            await camera2.context().close();

            await page.goto(`/race/${raceId}/control/schedule`);
            await page.waitForLoadState('networkidle');
            await expect(page.getByTestId(`heat-replay-btn-${third.id}`)).toBeVisible({ timeout: 15000 });
            await expect(page.getByTestId(`heat-replay-btn-${second.id}`)).toBeVisible({ timeout: 15000 });
        } finally {
            await setKeepReplays(page, { on: false });
        }
    });

    test('a highlights break plays the fastest heat first, on every display including one with replays off, and clears on End now', async ({
        browser,
        page,
    }) => {
        await ensureConfigured(page);
        const { raceId } = await seedRace(page, 'Instant Replay Highlights Race');
        await scheduleWithSpareHeats(page, raceId, 3);
        const heats = await officialHeatsInOrder(page, raceId);
        expect(heats.length).toBeGreaterThanOrEqual(4);
        const [camWarmUp, first, second, spare] = heats;

        await setKeepReplays(page, { on: true });

        try {
            const camera = await (await browser.newContext()).newPage();
            await openCamera(camera, raceId, 'spec-camera-highlights');
            await expect(camera.getByTestId('camera-status-line')).toContainText('Listening to', {
                timeout: 15000,
            });

            await runHeatToStart(page, camWarmUp.id);
            await finishHeat(page, camWarmUp.id);
            await camera.waitForTimeout(2000);

            await runHeatToStart(page, first.id);
            await finishHeat(page, first.id);
            await waitForClipUpload(page, raceId, first.id, 'spec-camera-highlights');

            await runHeatToStart(page, second.id);
            await finishHeat(page, second.id);
            await waitForClipUpload(page, raceId, second.id, 'spec-camera-highlights');
            await camera.context().close();

            // The fake timer's own results are random (3.0-4.0s) — read the
            // two heats' winning times back rather than assuming which one
            // is faster, so the "fastest first" assertion below is honest
            // regardless of the draw.
            const recorded = await officialHeatsInOrder(page, raceId);
            const winner = (heatId: number): { heatNumber: number; time: number } => {
                const heat = recorded.find((h) => h.id === heatId);
                if (!heat) throw new Error(`heat ${heatId} not found`);
                const lane = heat.lanes.find((l) => l.place === 1);
                if (!lane || lane.time == null) throw new Error(`heat ${heatId} has no timed winner`);
                return { heatNumber: heat.heatNumber, time: lane.time };
            };
            const firstWinner = winner(first.id);
            const secondWinner = winner(second.id);
            const fastestHeatNumber =
                firstWinner.time <= secondWinner.time ? firstWinner.heatNumber : secondWinner.heatNumber;

            // Three displays: one with replays on (the default), one with it
            // explicitly off — highlights are the operator's own choice for
            // the break, not the ordinary after-heat replay that setting
            // controls (`.claude/rules/displays.md`'s "Intermission
            // highlights"), so both must show the reel — and one on the
            // awards-ceremony route, which (#592, #1072) takes a break over
            // exactly like every other display and must show the identical
            // reel rather than falling back to its own next-up preview.
            const displayOn = await (await browser.newContext()).newPage();
            await openObservation(displayOn, raceId, 'spec-display-highlights-on');
            const displayOff = await (await browser.newContext()).newPage();
            await openObservation(displayOff, raceId, 'spec-display-highlights-off');
            const ceremonyDisplay = await (await browser.newContext()).newPage();
            await ceremonyDisplay.goto(`/race/${raceId}/awards/present?displayId=spec-display-highlights-ceremony`);
            await ceremonyDisplay.waitForLoadState('networkidle');
            await gql(
                page,
                `mutation IRAssignHighlightsOff($displayId: String!) {
                    assignDisplay(displayId: $displayId, view: STANDINGS, replays: false) { displayId }
                }`,
                { displayId: 'spec-display-highlights-off' },
            );

            await page.goto(`/race/${raceId}/control`);
            await page.waitForLoadState('networkidle');
            await page.getByRole('button', { name: 'Race', exact: true }).click();
            const toggle = page.getByTestId('intermission-toggle');
            await expect(toggle).toBeVisible({ timeout: 15000 });
            await toggle.click();
            const popover = page.getByTestId('intermission-popover');
            const highlightsCheckbox = popover.getByTestId('intermission-highlights-checkbox');
            await expect(highlightsCheckbox).toBeVisible({ timeout: 15000 });
            await expect(highlightsCheckbox).toBeChecked();
            await popover.getByTestId('intermission-preset-300').click();

            for (const display of [displayOn, displayOff, ceremonyDisplay]) {
                const video = display.getByTestId('replay-video');
                await expect(video).toBeVisible({ timeout: 15000 });
                await expect(video).toHaveAttribute('src', /\/replay\//);
                await expect(display.getByTestId('intermission-highlight-caption')).toContainText(
                    `Heat ${fastestHeatNumber}`,
                );
            }

            await gql(page, `mutation IREndBreak($raceId: Int!) { endIntermission(raceId: $raceId) { id } }`, {
                raceId,
            });

            for (const display of [displayOn, displayOff, ceremonyDisplay]) {
                await expect(display.getByTestId('replay-video')).toHaveCount(0, { timeout: 15000 });
            }
            // See this file's own header docs — every extra context gets
            // closed now, three of them here rather than one.
            for (const display of [displayOn, displayOff, ceremonyDisplay]) {
                await display.context().close();
            }

            // Finish the round's last heat so the track is not left with an
            // armed-and-never-finished heat for whatever runs after this
            // (`.claude/rules/timers.md`'s #337).
            await runHeatToStart(page, spare.id);
            await finishHeat(page, spare.id);
        } finally {
            await setKeepReplays(page, { on: false });
        }
    });

    test('the ▶ modal shows a finish-frame marker per lane; clicking one freezes the clip, and "." steps a frame (#177 stage 4)', async ({
        browser,
        page,
    }) => {
        await ensureConfigured(page);
        const { raceId, laneCount } = await seedRace(page, 'Instant Replay Finish Frames Race');
        await scheduleWithSpareHeats(page, raceId, 3);
        const heats = await officialHeatsInOrder(page, raceId);
        expect(heats.length).toBeGreaterThanOrEqual(4);
        const [camWarmUp, displayWarmUp, underTest, afterward] = heats;

        await setKeepReplays(page, { on: true });

        try {
            const camera = await (await browser.newContext()).newPage();
            await openCamera(camera, raceId, 'spec-camera-finish-frames');
            await expect(camera.getByTestId('camera-status-line')).toContainText('Listening to', {
                timeout: 15000,
            });

            await runHeatToStart(page, camWarmUp.id);
            await finishHeat(page, camWarmUp.id);
            await camera.waitForTimeout(2000);

            await runHeatToStart(page, displayWarmUp.id);
            await finishHeat(page, displayWarmUp.id);
            await waitForClipUpload(page, raceId, displayWarmUp.id, 'spec-camera-finish-frames');

            await runHeatToStart(page, underTest.id);
            await finishHeat(page, underTest.id);
            await waitForClipUpload(page, raceId, underTest.id, 'spec-camera-finish-frames');
            await camera.context().close();

            await page.goto(`/race/${raceId}/control/schedule`);
            await page.waitForLoadState('networkidle');
            const replayButton = page.getByTestId(`heat-replay-btn-${underTest.id}`);
            await expect(replayButton).toBeVisible({ timeout: 15000 });
            await replayButton.click();

            const dialog = page.getByRole('dialog');
            const video = dialog.getByTestId('replay-video');
            await expect(video).toBeVisible({ timeout: 15000 });
            await expect
                .poll(async () => video.evaluate((el: HTMLVideoElement) => el.duration), { timeout: 10000 })
                .toBeGreaterThan(0);

            // One tick per lane the fake timer actually finished — the whole
            // point of #177 stage 4's wait-for-the-post-roll fix (see
            // `.claude/rules/displays.md`) is that every lane's own finish
            // now lands inside the produced clip's own duration.
            const marks = dialog.locator('[data-testid^="replay-finish-mark-"]');
            await expect(marks).toHaveCount(laneCount, { timeout: 15000 });

            // Sorted left to right by when each lane crosses — `.first()` is
            // the fastest lane, whichever one the fake timer happened to make
            // it.
            const fastest = marks.first();
            const ariaLabel = await fastest.getAttribute('aria-label');
            expect(ariaLabel).toMatch(/^Seek to L\d+ /);

            await fastest.click();
            await expect
                .poll(async () => video.evaluate((el: HTMLVideoElement) => el.paused), { timeout: 5000 })
                .toBe(true);
            await expect(dialog.getByTestId('replay-finish-caption')).toBeVisible({ timeout: 5000 });

            const frozenAt = await video.evaluate((el: HTMLVideoElement) => el.currentTime);

            // "." steps one frame (1/30s) forward while paused — the keydown
            // bubbles from whatever the click just focused up to the
            // player's own frame, which is the element actually listening.
            await page.keyboard.press('.');
            await expect
                .poll(async () => video.evaluate((el: HTMLVideoElement) => el.currentTime), { timeout: 5000 })
                .toBeGreaterThan(frozenAt);
            const steppedTo = await video.evaluate((el: HTMLVideoElement) => el.currentTime);
            expect(steppedTo - frozenAt).toBeCloseTo(1 / 30, 2);

            await page.keyboard.press('Escape');

            // Finish the spare heat so the track is not left with an
            // armed-and-never-finished heat for whatever runs after this.
            await runHeatToStart(page, afterward.id);
            await finishHeat(page, afterward.id);
        } finally {
            await setKeepReplays(page, { on: false });
        }
    });

    test("two cameras' clips list in the operator's own order in the ▶ modal's camera picker (#177 stage 4)", async ({
        browser,
        page,
    }) => {
        await ensureConfigured(page);
        const { raceId } = await seedRace(page, 'Instant Replay Camera Order Race');
        await scheduleWithSpareHeats(page, raceId, 3);
        const heats = await officialHeatsInOrder(page, raceId);
        expect(heats.length).toBeGreaterThanOrEqual(4);
        const [warmUp, displayWarmUp, underTest, afterward] = heats;

        await setKeepReplays(page, { on: true });

        try {
            const cameraA = await (await browser.newContext()).newPage();
            await openCamera(cameraA, raceId, 'spec-camera-order-a');
            await expect(cameraA.getByTestId('camera-status-line')).toContainText('Listening to', {
                timeout: 15000,
            });

            const cameraB = await (await browser.newContext()).newPage();
            await openCamera(cameraB, raceId, 'spec-camera-order-b');
            await expect(cameraB.getByTestId('camera-status-line')).toContainText('Listening to', {
                timeout: 15000,
            });

            // Both cameras are registered now — order them before either
            // uploads a single clip, so this is purely a test of
            // `setCameraOrder`/`_order_replay_clips`, not of upload timing.
            await gql(
                page,
                `mutation IRSetOrderB($displayId: String!, $order: Int!) {
                    setCameraOrder(displayId: $displayId, order: $order) { displayId cameraOrder }
                }`,
                { displayId: 'spec-camera-order-b', order: 0 },
            );
            await gql(
                page,
                `mutation IRSetOrderA($displayId: String!, $order: Int!) {
                    setCameraOrder(displayId: $displayId, order: $order) { displayId cameraOrder }
                }`,
                { displayId: 'spec-camera-order-a', order: 1 },
            );

            await runHeatToStart(page, warmUp.id);
            await finishHeat(page, warmUp.id);
            await cameraA.waitForTimeout(2000);

            await runHeatToStart(page, displayWarmUp.id);
            await finishHeat(page, displayWarmUp.id);
            await Promise.all([
                waitForClipUpload(page, raceId, displayWarmUp.id, 'spec-camera-order-a'),
                waitForClipUpload(page, raceId, displayWarmUp.id, 'spec-camera-order-b'),
            ]);

            await runHeatToStart(page, underTest.id);
            await finishHeat(page, underTest.id);
            await Promise.all([
                waitForClipUpload(page, raceId, underTest.id, 'spec-camera-order-a'),
                waitForClipUpload(page, raceId, underTest.id, 'spec-camera-order-b'),
            ]);
            await cameraA.context().close();
            await cameraB.context().close();

            await page.goto(`/race/${raceId}/control/schedule`);
            await page.waitForLoadState('networkidle');
            const replayButton = page.getByTestId(`heat-replay-btn-${underTest.id}`);
            await expect(replayButton).toBeVisible({ timeout: 15000 });
            await replayButton.click();

            const picker = page.getByTestId('heat-replay-camera-picker');
            await expect(picker).toBeVisible({ timeout: 15000 });
            const pickerButtons = picker.locator('button');
            await expect(pickerButtons).toHaveCount(2);
            await expect(pickerButtons.nth(0)).toHaveText('spec-camera-order-b');
            await expect(pickerButtons.nth(1)).toHaveText('spec-camera-order-a');
            await page.keyboard.press('Escape');

            await runHeatToStart(page, afterward.id);
            await finishHeat(page, afterward.id);
        } finally {
            await setKeepReplays(page, { on: false });
        }
    });

    test('pressing Space to resume a frozen earlier-heat replay does not also advance the active heat (#177 stage 4, PR review)', async ({
        browser,
        page,
    }) => {
        // A PR review reproduced this live: `HeatReplayModal` portals to
        // `document.body` (`Modal.tsx`), so its own Space-to-resume keydown
        // used to bubble past this component's place in the React tree and
        // reach `RaceExecution.tsx`'s global `window` shortcut listener too
        // — pressing Space to resume a *frozen, earlier* heat's replay
        // (opened from Previous Heats, not the Schedule tab) silently
        // advanced the *active*, just-recorded heat underneath the modal.
        // Fixed two ways: `ReplayPlayer`'s own `handleKeyDown` now calls
        // `stopPropagation()` on every key it handles, and `RaceExecution`
        // gets a `replayModalOpen` prop (`RaceControl.tsx`'s
        // `replayModalHeatId !== null`) folded into its own `modalOpen`
        // shortcut gate as a second, independent guard.
        await ensureConfigured(page);
        const { raceId } = await seedRace(page, 'Instant Replay Space Collision Race');
        await scheduleWithSpareHeats(page, raceId, 3);
        const heats = await officialHeatsInOrder(page, raceId);
        expect(heats.length).toBeGreaterThanOrEqual(5);
        const [camWarmUp, displayWarmUp, target, activeHeat, spareNext] = heats;

        await setKeepReplays(page, { on: true });

        try {
            const camera = await (await browser.newContext()).newPage();
            await openCamera(camera, raceId, 'spec-camera-space-collision');
            await expect(camera.getByTestId('camera-status-line')).toContainText('Listening to', {
                timeout: 15000,
            });

            await runHeatToStart(page, camWarmUp.id);
            await finishHeat(page, camWarmUp.id);
            await camera.waitForTimeout(2000);

            await runHeatToStart(page, displayWarmUp.id);
            await finishHeat(page, displayWarmUp.id);
            await waitForClipUpload(page, raceId, displayWarmUp.id, 'spec-camera-space-collision');

            // `target` is the heat whose replay gets frozen and resumed —
            // it has to be recorded (and its clip stored) *before* Race
            // Control's Race tab is ever opened, so the tab's own
            // first-render pin (`RaceControl.tsx`'s "the first heat still
            // to be run") lands on `activeHeat`, not on `target`.
            await runHeatToStart(page, target.id);
            await finishHeat(page, target.id);
            await waitForClipUpload(page, raceId, target.id, 'spec-camera-space-collision');
            await camera.context().close();

            await page.goto(`/race/${raceId}/control/race`);
            await page.waitForLoadState('networkidle');
            await expect(
                page.getByRole('heading', { level: 2, name: `Heat ${activeHeat.heatNumber}` }),
            ).toBeVisible({ timeout: 15000 });

            // Record the pinned heat while the page stays open — no
            // reload. The live `raceStateChanged`/`heatSession`
            // subscriptions catch the page up, and `RaceControl.tsx`'s own
            // pin (#130) keeps the screen on `activeHeat` rather than
            // sliding forward to `spareNext` the instant it is recorded —
            // exactly the "just recorded, haven't clicked Next Heat yet"
            // state the review's own reproduction needs.
            await runHeatToStart(page, activeHeat.id);
            await finishHeat(page, activeHeat.id);
            await expect(page.getByTestId('heat-phase-badge')).toContainText('Recorded', {
                timeout: 15000,
            });
            await expect(page.getByTestId('next-heat-button')).toBeEnabled({ timeout: 15000 });

            // Open the *earlier* heat's replay from Previous Heats — the
            // review's own reproduction path, not the Schedule tab's ▶.
            const replayButton = page.getByTestId(`heat-replay-btn-${target.id}`);
            await expect(replayButton).toBeVisible({ timeout: 15000 });
            await replayButton.click();

            const dialog = page.getByRole('dialog');
            const video = dialog.getByTestId('replay-video');
            await expect(video).toBeVisible({ timeout: 15000 });
            const firstMark = dialog.locator('[data-testid^="replay-finish-mark-"]').first();
            await expect(firstMark).toBeVisible({ timeout: 15000 });
            await firstMark.click();
            await expect
                .poll(async () => video.evaluate((el: HTMLVideoElement) => el.paused), { timeout: 5000 })
                .toBe(true);

            // The collision: Space is meant to resume *this* video, not
            // advance the heat behind the modal.
            await page.keyboard.press(' ');
            await expect
                .poll(async () => video.evaluate((el: HTMLVideoElement) => el.paused), { timeout: 5000 })
                .toBe(false);

            // The active heat must still be the one the operator was
            // watching, not the one Space would otherwise have advanced to.
            await expect(
                page.getByRole('heading', { level: 2, name: `Heat ${activeHeat.heatNumber}` }),
            ).toBeVisible();
            await expect(
                page.getByRole('heading', { level: 2, name: `Heat ${spareNext.heatNumber}` }),
            ).toHaveCount(0);

            await dialog.getByRole('button', { name: 'Close', exact: true }).click();

            // Finish the spare heat so the track is not left with an
            // armed-and-never-finished heat for whatever runs after this.
            await runHeatToStart(page, spareNext.id);
            await finishHeat(page, spareNext.id);
        } finally {
            await setKeepReplays(page, { on: false });
        }
    });
});
