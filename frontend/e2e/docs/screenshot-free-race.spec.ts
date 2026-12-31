/**
 * Screenshots of Free Race, for docs/free-race.md.
 *
 * Run with:
 *   npx playwright test --config=playwright.screenshots.config.ts \
 *     e2e/docs/screenshot-free-race.spec.ts
 *
 * Builds its own race with its own fake-timer track, so the mole appears and
 * a heat can actually be run start to finish without hardware.
 */

import { test, expect, screenshotLocator } from './screenshots-setup';
import * as fs from 'fs';
import * as path from 'path';
import { fileURLToPath } from 'url';
import { activeFreeRaceHeatId, attemptName, ensureConfigured, gql, organizationId, ownTrack, photosFor, runFakeHeat } from './support';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SCREENSHOT_DIR = path.resolve(__dirname, '../../../docs/assets/screenshots/free-race');

const RACERS = [
    { first: 'Alex', last: 'Rivera', car: 3, name: 'Blue Streak' },
    { first: 'Sam', last: 'Okafor', car: 7, name: 'Thunderbolt' },
    { first: 'Jordan', last: 'Chen', car: 11, name: 'Silver Arrow' },
    { first: 'Riley', last: 'Novak', car: 14, name: 'Red Comet' },
    { first: 'Casey', last: 'Ahmed', car: 18, name: 'Night Owl' },
    { first: 'Morgan', last: 'Silva', car: 22, name: 'Green Machine' },
];

test('screenshot free race', async ({ page }) => {
    fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
    await page.setViewportSize({ width: 1280, height: 900 });

    await ensureConfigured(page);

    const raceOrganizationId = await organizationId(page);
    // Its own track, created through the API so the backend spins up a timer
    // manager for it — that is what puts the fake timer mole on screen.
    // Suffixed on retry (#829, #1219) so a retry does not collide on track
    // name if attempt 1 leaked before cleanup.
    const trackName = attemptName('Free Race Track');
    const trackId = await ownTrack(page, trackName, 4, 'FAKE');

    const race = await gql(
        page,
        `mutation Create($race: RaceInput!) { createRace(race: $race) { id } }`,
        {
            race: {
                // Not the same name the printables spec uses: `races.name` is
                // unique, and running every docs spec in one go shares one
                // backend, so a shared name makes whichever runs second fail.
                // `attemptName` covers the same collision on a retry (#1219).
                name: attemptName('Pack 42 Free Race Night'),
                dateTime: '2026-03-14T09:30:00',
                location: 'St Anne’s Parish Hall',
                organizationId: raceOrganizationId,
                trackId,
                scoringStrategy: 'TIMED',
                carNumberingStrategy: 'MANUAL',
            },
        },
    );
    const raceId = race.createRace.id;

    for (const [index, racer] of RACERS.entries()) {
        await gql(
            page,
            `mutation Racer($racer: RacerInput!) { createRacer(racer: $racer) { id } }`,
            {
                racer: {
                    raceId,
                    firstName: racer.first,
                    lastName: racer.last,
                    carNumber: racer.car,
                    carName: racer.name,
                    // Only checked-in racers can be put in a lane.
                    carPassedInspection: true,
                    ...(await photosFor(page, index)),
                },
            },
        );
    }

    await page.goto(`/race/${raceId}/control/free-race`);
    await expect(page.getByText('Free Race Setup')).toBeVisible();
    // `randomFreeRaceLanes` is its own query, fired after the setup screen
    // itself has rendered — the page shows "Loading random assignments..."
    // (`FreeRaceLaneSetup.tsx`) until it answers, so a sleep here is a guess
    // about how long that round trip takes rather than a wait on it, and
    // under load the guess sometimes lost: the picture caught the loading
    // placeholder instead of the drawn lanes (#970).
    await expect(page.getByText('Loading random assignments...')).toBeHidden();
    await page.screenshot({ path: path.join(SCREENSHOT_DIR, '01-lane-setup-random.png') });

    // 06: the lane toggle row (#303), for "Turning a lane off for a few
    // heats" — that section had no picture at all, because 01-03 predate the
    // row and simply showing it unmodified in one of them would not
    // illustrate what "click one to switch it off" means. Lane 2 off, so the
    // row shows both states at once; toggled back on afterwards so 01-05
    // still depict every lane enabled, as their own captions assume.
    const laneToggleRow = page.getByTestId('lane-toggle-row');
    await laneToggleRow.getByLabel(/Lane 2/).click();
    await expect(laneToggleRow.getByLabel(/Lane 2/)).not.toBeChecked();
    await screenshotLocator(laneToggleRow, { path: path.join(SCREENSHOT_DIR, '06-lane-toggle.png') });
    await laneToggleRow.getByLabel(/Lane 2/).click();
    await expect(laneToggleRow.getByLabel(/Lane 2/)).toBeChecked();

    await page.getByRole('button', { name: /Manual/ }).click();
    await page.waitForTimeout(500);
    await page.screenshot({ path: path.join(SCREENSHOT_DIR, '02-lane-setup-manual.png') });

    await page.getByRole('button', { name: /Open Track/ }).click();
    await page.waitForTimeout(500);
    await page.screenshot({ path: path.join(SCREENSHOT_DIR, '03-lane-setup-anonymous.png') });

    // Back to Random so the heat has a full field of named racers.
    await page.getByRole('button', { name: /Random/ }).click();
    await page.waitForTimeout(500);
    await page.getByRole('button', { name: /Start Free Race Heat/ }).click();
    await expect(page.getByText('Free Race Heat')).toBeVisible();
    await page.waitForTimeout(700);
    await page.screenshot({ path: path.join(SCREENSHOT_DIR, '04-heat-armed.png') });

    // The fake timer mole: arm, then finish, which records times.
    await runFakeHeat(page, await activeFreeRaceHeatId(page, raceId), {
        isFreeRace: true,
        settle: 600,
    });
    await page.waitForTimeout(1500);
    await page.screenshot({ path: path.join(SCREENSHOT_DIR, '05-heat-results.png') });
});
