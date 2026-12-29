/**
 * Shared helpers for the instant replay end-to-end specs
 * (`instantReplay.spec.ts`, `instantReplayWebKitAndRerun.spec.ts`, and
 * `instantReplayStored.spec.ts`).
 *
 * The suite is split across three files so CI can shard the `replay` project
 * across separate runners (each still running one worker against its own
 * backend and Vite server, preserving the isolation from #1205 and #1212).
 */

import { expect, type Page } from '@playwright/test';
import { gql, readHeats, type Heat } from './support';

export async function openCamera(page: Page, raceId: number, id: string, extraParams = ''): Promise<void> {
    await page.goto(`/race/${raceId}/camera?fake=1&displayId=${id}${extraParams}`);
    await page.waitForLoadState('networkidle');
}

export async function openObservation(page: Page, raceId: number, id: string) {
    await page.goto(`/race/${raceId}/observation?displayId=${id}`);
    await page.waitForLoadState('networkidle');
}

/** Two runs per lane, rather than `support.ts`'s own `createSchedule`
 * (one) — this spec wants at least three heats: a warm-up, the one under
 * test, and a third to prepare afterward and prove the clip is purged. */
export async function scheduleWithSpareHeats(page: Page, raceId: number, runsPerLane = 2): Promise<void> {
    await gql(
        page,
        `mutation IRSchedule($raceId: Int!, $config: WizardConfigurationInput!) {
            createRoundWizard(raceId: $raceId, config: $config) { id }
        }`,
        { raceId, config: { generalRound: { type: 'ALL', runsPerLane }, championshipRounds: [] } },
    );
}

export async function officialHeatsInOrder(page: Page, raceId: number): Promise<Heat[]> {
    const heats = await readHeats(page, raceId);
    return heats.filter((h) => h.roundId !== null).sort((a, b) => a.heatNumber - b.heatNumber);
}

export async function runHeatToStart(page: Page, heatId: number): Promise<void> {
    await gql(page, `mutation IRPrep($heatId: Int!) { prepareHeat(heatId: $heatId) }`, { heatId });
    await gql(page, `mutation IRStart($heatId: Int!) { fakeTimerStart(heatId: $heatId) }`, { heatId });
}

export async function finishHeat(page: Page, heatId: number): Promise<void> {
    await gql(page, `mutation IRFinish($heatId: Int!) { fakeTimerFinish(heatId: $heatId) }`, { heatId });
}

/**
 * Waits for one camera's clip to actually exist server-side for the given
 * heat's *current* run — call this any time after `finishHeat`, not before.
 *
 * Replaces `camera.waitForResponse` watching the upload's own `POST
 * /replay/` (#1205). That wait sat on the camera page's own network
 * listener for up to 90s, which is a listener on the Vite dev proxy every
 * other spec's clicks and GraphQL calls share on this shard — under CI
 * contention the proxy itself started dropping connections
 * (`ECONNRESET`/`EPIPE`) while a slow WebCodecs encode-and-upload held that
 * wait open, and unrelated specs on other workers failed on ordinary clicks
 * and GraphQL posts while it did. `gql()` (used here, as it already is for
 * every other piece of setup in this file) talks straight to the backend
 * — it never touches the proxy at all — so polling `heatReplay(raceId)`
 * through it adds no load to the one resource every worker on this shard
 * was contending for. The assertion strength is the same: the clip must
 * actually be in the server's live replay store, keyed on the exact
 * `(heatId, recordedAt)` pair this run just produced — not merely "some
 * earlier clip from this camera exists," which a bare `cameraId` check
 * would have let a stale warm-up (or, for a re-run, the *previous* run's)
 * clip satisfy.
 *
 * `heat.recordedAt` and the camera's own clip are read in the same poll
 * rather than the heat's `recordedAt` being fetched once up front: a fresh
 * `fakeTimerFinish` GraphQL round trip completing does not guarantee a
 * *separate* request immediately afterward already sees the committed
 * result (`TimerManager` writes through its own session outside the
 * request lifecycle — `.claude/rules/timers.md`'s "`TimerManager` writes to
 * the DB via its own `SessionLocal()`, outside the request lifecycle").
 * Measured directly: a single up-front read threw "heat N has not been
 * recorded yet" on six of twelve tests in one run, immediately after
 * `finishHeat` had already resolved. Folding both reads into the one poll
 * tolerates that gap the same way the 90s ceiling already tolerates a slow
 * encode, rather than treating a heat not yet visible as a hard failure.
 *
 * `previousRecordedAt`, when given, excludes a `recordedAt` this camera
 * already satisfied — the one case where the *same* heat is waited on
 * twice (a re-run): without it, the second wait would be satisfied
 * instantly by the first run's own clip, never actually waiting for the
 * correction to land. Returns the `recordedAt` it matched, so a caller
 * re-running the same heat can pass it back in as the next call's
 * `previousRecordedAt`.
 */
export async function waitForClipUpload(
    page: Page,
    raceId: number,
    heatId: number,
    cameraId: string,
    previousRecordedAt: string | null = null,
): Promise<string> {
    let matchedRecordedAt: string | null = null;
    await expect
        .poll(
            async () => {
                const data = await gql<{
                    race: { heats: { id: number; recordedAt: string | null }[] };
                    heatReplay: { heatId: number; recordedAt: string; clips: { cameraId: string }[] } | null;
                }>(
                    page,
                    `query IRPollReplay($raceId: Int!) {
                        race(raceId: $raceId) { heats { id recordedAt } }
                        heatReplay(raceId: $raceId) { heatId recordedAt clips { cameraId } }
                    }`,
                    { raceId },
                );
                const heat = data.race.heats.find((h) => h.id === heatId);
                if (!heat || heat.recordedAt === null || heat.recordedAt === previousRecordedAt) {
                    return false;
                }
                const current = data.heatReplay;
                const matched =
                    current !== null &&
                    current.heatId === heatId &&
                    current.recordedAt === heat.recordedAt &&
                    current.clips.some((c) => c.cameraId === cameraId);
                if (matched) matchedRecordedAt = heat.recordedAt;
                return matched;
            },
            { timeout: 90000, message: `no clip from ${cameraId} landed for heat ${heatId}` },
        )
        .toBe(true);
    // `expect.poll` only returns once its predicate is `true`, which is the
    // one path `matchedRecordedAt` is ever left unset by — this satisfies
    // the type checker without weakening the assertion above.
    return matchedRecordedAt ?? previousRecordedAt ?? '';
}

/**
 * `keepReplays` and its retention bound (#177 stage 2) — install-wide,
 * shared with every other spec in this run, the same `debugAndThemes.spec.ts`
 * exception this file's own header docs don't otherwise take: each caller
 * restores it afterward. Reads the current `initialConfig` (including the
 * full track list so `updateInitialConfig` preserves every track unchanged)
 * and updates it directly through GraphQL rather than navigating through
 * `/system-settings` on every test setup and teardown.
 */
export async function setKeepReplays(
    page: Page,
    { on, retentionHeats }: { on: boolean; retentionHeats?: number },
): Promise<void> {
    const { initialConfig } = await gql<{
        initialConfig: {
            organizationName: string | null;
            tracks: {
                id: number;
                name: string;
                laneCount: number;
                lengthFeet: number | null;
                timerType: string;
                serialPort: string | null;
                timerProfile: string | null;
                remoteStartInstalled: boolean;
                reverseLanes: boolean;
                scaleRatio: number;
                showScaleSpeed: boolean;
                laneColors: string[];
            }[];
        };
    }>(
        page,
        `query IRReadInitialConfig {
            initialConfig {
                organizationName
                tracks {
                    id
                    name
                    laneCount
                    lengthFeet
                    timerType
                    serialPort
                    timerProfile
                    remoteStartInstalled
                    reverseLanes
                    scaleRatio
                    showScaleSpeed
                    laneColors
                }
            }
        }`,
    );

    const hasRetention = on && retentionHeats !== undefined;
    await gql(
        page,
        `mutation IRSetKeepReplays($config: InitialConfigInput!) {
            updateInitialConfig(config: $config) {
                keepReplays
                replayRetentionHeats
            }
        }`,
        {
            config: {
                organizationName: initialConfig.organizationName ?? 'Test Pack',
                tracks: initialConfig.tracks.map((t) => ({
                    id: t.id,
                    name: t.name,
                    laneCount: t.laneCount,
                    lengthFeet: t.lengthFeet,
                    timerType: t.timerType,
                    serialPort: t.serialPort,
                    timerProfile: t.timerProfile,
                    remoteStartInstalled: t.remoteStartInstalled,
                    reverseLanes: t.reverseLanes,
                    scaleRatio: t.scaleRatio,
                    showScaleSpeed: t.showScaleSpeed,
                    laneColors: t.laneColors,
                })),
                keepReplays: on,
                replayRetentionHeats: hasRetention ? retentionHeats : null,
                clearReplayRetentionHeats: !hasRetention,
            },
        },
    );
}

