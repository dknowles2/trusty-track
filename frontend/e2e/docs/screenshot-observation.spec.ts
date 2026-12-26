/**
 * The audience-display screenshots, for docs/audience-display.md and
 * docs/reference/display-views.md.
 *
 * Run with:
 *   npx playwright test --config=playwright.screenshots.config.ts \
 *     e2e/docs/screenshot-observation.spec.ts
 *
 * Split out of `race-day.spec.ts`, which raced a whole event through the
 * browser and then photographed the observation page at the end of it. These
 * pictures only need *a race that has finished*, which the API builds in a
 * couple of seconds — so they no longer wait on the race-day chain and the two
 * run side by side.
 *
 * It races on a **track of its own**. Two of these pictures are about the
 * record-break banner, whose baseline is every other race the track has ever
 * seen; on the shared track its content would depend on which other specs had
 * run, which is exactly the churn the seeding work exists to prevent.
 *
 * `observation/04` (the staging panels) is not here. It can only be taken
 * while there is a heat after next, so it belongs mid-round and stays in
 * `race-day.spec.ts`.
 */

import { test, expect, screenshotLocator } from './screenshots-setup';
import type { Locator, Page } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';
import { fileURLToPath } from 'url';
import {
    attemptName,
    ensureConfigured,
    gql,
    ownTrack,
    readHeats,
    readRounds,
    recordEveryHeat,
    runRoundWizard,
    seedRacingGroups,
    seedHistoricalRecord,
    seedRace,
    seedRacers,
} from './support';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SCREENSHOT_DIR = path.resolve(
    __dirname,
    '../../../docs/assets/screenshots/observation',
);

/**
 * Wait until the server counts this display as connected, or as gone.
 *
 * The page having drawn says nothing about this: a display registers when its
 * subscription's socket opens, and the first heat card comes from an ordinary
 * query that can easily beat it on a loaded runner. Closing a context is the
 * same in reverse — the server notices a moment later.
 */
async function waitForDisplay(
    page: Page,
    raceId: number,
    displayId: string,
    connected: boolean,
): Promise<void> {
    await expect
        .poll(
            async () => {
                const { displays } = await gql<{
                    displays: Array<{ displayId: string; connected: boolean }>;
                }>(
                    page,
                    `query DisplayPresence($id: Int!) {
                        displays(raceId: $id) { displayId connected }
                    }`,
                    { id: raceId },
                );
                return displays.find((known) => known.displayId === displayId)?.connected;
            },
            { message: `${displayId} connected: ${connected}`, timeout: 30000 },
        )
        .toBe(connected);
}

/**
 * One of the app's own sample images, as a data URL.
 *
 * Read from disk rather than inlined: these are the illustrations
 * `populateRace` hands out, so the slideshow looks like a real event rather
 * than like a test fixture.
 */
function sampleImage(kind: 'racers' | 'cars'): string {
    const dir = path.resolve(__dirname, '../../../backend/assets/defaults', kind);
    const file = fs.readdirSync(dir).filter((name) => name.endsWith('.png')).sort()[0];
    return `data:image/png;base64,${fs.readFileSync(path.join(dir, file)).toString('base64')}`;
}

const DENS = [
    { name: 'Wolves', color: '#8B4513', division: 'Wolf' },
    { name: 'Bears', color: '#1E5631', division: 'Bear' },
];

// Listed fastest first; the times below are assigned in this order, so the
// standings are this order. Every one is under the 3.899 seeded below, so the
// record breaks — deterministically, on this spec's own track.
const RACERS = [
    { first: 'Ada', last: 'Lovelace', car: 3, carName: 'Blue Streak', racingGroup: 'Bears' },
    { first: 'Grace', last: 'Hopper', car: 7, carName: 'Thunderbolt', racingGroup: 'Wolves' },
    { first: 'Alan', last: 'Turing', car: 11, carName: 'Silver Arrow', racingGroup: 'Wolves' },
    { first: 'Katherine', last: 'Johnson', car: 14, carName: 'Red Comet', racingGroup: 'Bears' },
    { first: 'Mae', last: 'Jemison', car: 18, carName: 'Night Owl', racingGroup: 'Wolves' },
    { first: 'Chien-Shiung', last: 'Wu', car: 22, carName: 'Green Machine', racingGroup: 'Bears' },
    { first: 'Rosalind', last: 'Franklin', car: 26, carName: 'Gold Rush', racingGroup: 'Wolves' },
    { first: 'Percy', last: 'Julian', car: 31, carName: 'Copper Bolt', racingGroup: 'Bears' },
];

/** Slower than any car above, so the record it sets is a real break. */
const PREVIOUS_RECORD = 3.899;

/**
 * Waits for a display row's Previous/Next-award and Identify controls to
 * read enabled and to **stay** enabled, rather than settling for the first
 * instant they do (#1068).
 *
 * Why this exact wait: `AwardCeremony.tsx` mounts under
 * `React.StrictMode` (`main.tsx`) against the docs' dev-server build
 * (`playwright.screenshots.config.ts`'s `webServer` runs `npm run dev`, not
 * a production build), which double-invokes its mount effect the first time
 * the route renders — its `displayAssignment` subscription opens, closes and
 * reopens in quick succession, each edge its own
 * `DisplayRegistry.connect()`/`disconnect()` (`backend/services/displays.py`)
 * and its own publish to this row. `connected = connections > 0` gates
 * `.secondary-btn`'s disabled (grey) vs enabled (gold) styling on exactly
 * these three buttons, so a plain `toBeEnabled()` assertion can be satisfied
 * by the *first*, transient "connected" and move on, leaving the capture a
 * few lines later free to land inside the disconnect that follows it.
 * `waitForLoadState('networkidle')` was tried in this spot and removed for
 * the same reason this file's own #843 note already gives for not trusting
 * it after a client-side `navigate()` (which is what assigning the ceremony
 * does): it is not a wait on the thing that is actually racing, only an
 * incidental delay that happened to usually outlast it.
 *
 * So this polls the actual DOM state the screenshot depends on, and only
 * resolves once every control has read enabled continuously for `stableMs`
 * — any reversion (the second disable, if it is still ahead) restarts the
 * clock, the same "assert the settled state, not a state" shape
 * `settleTransitions` uses for a CSS transition's own `finished` promise.
 */
async function waitForCeremonyControlsSettled(
    displayRow: Locator,
    { stableMs = 500, pollMs = 50, timeoutMs = 15_000 } = {},
): Promise<void> {
    const buttons = [
        displayRow.getByRole('button', { name: /Previous award/ }),
        displayRow.getByRole('button', { name: /Next award/ }),
        displayRow.getByRole('button', { name: /^Identify/ }),
    ];
    const deadline = Date.now() + timeoutMs;
    let enabledSince: number | null = null;
    for (;;) {
        const disabled = await Promise.all(buttons.map((button) => button.isDisabled()));
        const now = Date.now();
        if (disabled.every((value) => !value)) {
            enabledSince ??= now;
            if (now - enabledSince >= stableMs) return;
        } else {
            enabledSince = null;
        }
        if (now > deadline) {
            throw new Error(
                'Ceremony controls did not settle enabled in time — still mid reconnect churn?',
            );
        }
        await new Promise((resolve) => setTimeout(resolve, pollMs));
    }
}

test('screenshot the audience displays', async ({ page, browser }) => {
    fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
    await page.setViewportSize({ width: 1200, height: 800 });
    await ensureConfigured(page);

    // A configured length (#610) — `ownTrack` otherwise leaves it null, and
    // with no length there is nothing for scale speed to compute from, so
    // the results overlay and timing view would show no speed at all.
    // Suffixed on retry (#829, #1219) so a retry does not collide on track
    // name if attempt 1 leaked before cleanup.
    const trackName = attemptName('Audience Display Track');
    const trackId = await ownTrack(page, trackName, 4, 'FAKE', 40);
    await seedHistoricalRecord(page, trackId, PREVIOUS_RECORD);

    const raceId = await seedRace(page, {
        name: attemptName('Pack 42 Display Derby'),
        trackId,
        dateTime: '2026-03-07T10:00:00',
        location: 'School Gym',
    });
    const racingGroupIds = await seedRacingGroups(page, raceId, DENS);
    const racerIds = await seedRacers(page, raceId, RACERS, racingGroupIds);
    const timeOf = new Map(
        RACERS.map((racer, index) => [racerIds[racer.car], 3.02 + index * 0.11]),
    );

    await runRoundWizard(page, raceId, { championshipRacers: 3 });

    // Every heat but the last three. The observation page is about what is on
    // the track *now* — "Now Racing", "On Deck" and "After That", which is what
    // the caption beneath picture 01 claims it shows — and a race with nothing
    // left to run has only the first of those. Three unfinished heats is the
    // fewest that fills all three panels.
    const rounds = await readRounds(page, raceId);
    const prelim = rounds.find((round) => round.advancementSource === null)!;
    const prelimHeats = (await readHeats(page, raceId)).filter(
        (heat) => heat.roundId === prelim.id,
    );
    await recordEveryHeat(page, prelimHeats.slice(0, -3), timeOf);

    // 01: the full observation page.
    await page.goto(`/race/${raceId}/observation`);
    await expect(page.locator('.heat-card').first()).toBeVisible();
    // Assert the two staging panels rather than trusting the seeding: the
    // caption beneath this picture names all three, and a page that had run out
    // of heats would still screenshot perfectly well.
    await expect(page.locator('.heat-cards-layout')).toHaveAttribute('data-on-deck-count', '2');
    await page.waitForLoadState('networkidle');
    await page.screenshot({ path: path.join(SCREENSHOT_DIR, '01-observation-overview.png') });

    // 09: the photo slideshow (#175). The photos are seeded here rather than
    // relied upon, because this is the only shot that depends on a racer
    // having an image — and a screenshot that silently documents the empty
    // state is exactly the failure the audit of this suite kept turning up.
    const racerPhoto = sampleImage('racers');
    const carPhoto = sampleImage('cars');
    for (const racer of RACERS.slice(0, 4)) {
        const head = await gql<{ uploadImage: string }>(
            page,
            `mutation DisplayHead($d: String!) { uploadImage(dataUrl: $d) }`,
            { d: racerPhoto },
        );
        const car = await gql<{ uploadImage: string }>(
            page,
            `mutation DisplayCar($d: String!) { uploadImage(dataUrl: $d) }`,
            { d: carPhoto },
        );
        await gql(
            page,
            `mutation DisplayPhotos($id: Int!, $racer: RacerInput!) {
                updateRacer(id: $id, racer: $racer) { id }
            }`,
            {
                id: racerIds[racer.car],
                racer: {
                    firstName: racer.first,
                    lastName: racer.last,
                    racerImageUrl: head.uploadImage,
                    carImageUrl: car.uploadImage,
                },
            },
        );
    }

    await page.goto(`/race/${raceId}/observation?view=slideshow`);
    // Wait for a slide rather than for the network: the empty state and the
    // loading state look alike at a glance, and a screenshot taken during the
    // first fetch would document the wrong one.
    await expect(page.getByTestId('slideshow')).toBeVisible();
    await expect(page.getByTestId('slideshow').locator('img').first()).toBeVisible();
    await page.screenshot({ path: path.join(SCREENSHOT_DIR, '09-slideshow.png') });

    // 08: the operator's list of displays (#174). A display registers by
    // holding its subscription open, so the screen has to stay open in a
    // second context while this page is captured — navigating this one away
    // closes the socket and the row honestly, but unhelpfully, reads
    // "Not connected".
    //
    // The list is composed rather than photographed as it has accumulated:
    // every context that has sat on an observation page is registered by now,
    // so the row count would otherwise follow how many this run happened to
    // open.
    //
    // This tab goes to the Displays page *first*: it is a display too while
    // it sits on the Live page, and clearing one whose socket is still open
    // just brings it back.
    await page.goto(`/race/${raceId}/displays`);
    await page.waitForLoadState('networkidle');

    const registered = await gql<{ displays: Array<{ displayId: string }> }>(
        page,
        `query DisplayKnown($id: Int!) { displays(raceId: $id) { displayId } }`,
        { id: raceId },
    );
    for (const known of registered.displays ?? []) {
        await gql(page, `mutation DisplayForget($id: String!) { forgetDisplay(displayId: $id) }`, {
            id: known.displayId,
        });
    }

    // A screen that has since dropped off the wifi, which is the row the prose
    // beside this picture is about — and the reason nothing removes one
    // automatically. Left un-renamed on purpose (#522): a screen that vanished
    // before anyone got to it is exactly the one still showing the whimsical
    // name it gave itself, and the picture is the only place that claim is
    // ever illustrated. `whimsical_name` (`backend/domain/display_names.py`)
    // seeds its draw from the display's own id, so a fixed `?displayId=` —
    // honoured by `displayIdentity.ts`'s `displayId(urlDisplayId)`, the same
    // way `newDisplayWindowUrl` bakes one in for a real second screen — is
    // what makes the animal it lands on stable between runs rather than a
    // fresh one every time (#1259). Namespaced to this spec so no other docs
    // spec's own fixed id collides with it.
    const goneContext = await browser.newContext();
    const goneScreen = await goneContext.newPage();
    await goneScreen.goto(`/race/${raceId}/observation?displayId=docs-observation-gone`);
    await goneScreen.waitForLoadState('networkidle');
    await expect(goneScreen.locator('.heat-card').first()).toBeVisible();
    // It has to have registered before it goes, or there is no row to show.
    await waitForDisplay(page, raceId, 'docs-observation-gone', true);
    await goneContext.close();
    await waitForDisplay(page, raceId, 'docs-observation-gone', false);

    // The one that stays connected and gets renamed below. Its whimsical
    // default is overwritten by that rename, so it does not need a fixed id
    // for *this* picture's own sake — but a random id here is otherwise
    // exactly the shape #1259 found, so it is fixed too rather than leaving a
    // second, merely-currently-harmless source of the same nondeterminism in
    // the file.
    const displayContext = await browser.newContext();
    const audienceScreen = await displayContext.newPage();
    await audienceScreen.goto(`/race/${raceId}/observation?displayId=docs-observation-second`);
    await audienceScreen.waitForLoadState('networkidle');
    await expect(audienceScreen.locator('.heat-card').first()).toBeVisible();

    // Name the one that is still connected, which is what the page beside this
    // picture tells operators to do — "a list of Display 1, Display 2,
    // Display 3 is no help when you are trying to change the one at the
    // back". The disconnected row is left alone deliberately: the picture is
    // meant to show both halves of the feature at once — a screen the
    // operator has renamed, and one still carrying the default name it chose
    // for itself.
    //
    // By its own id, not "whichever is connected right now": that renamed
    // nothing at all when a slow runner asked before this screen's socket
    // had opened, and the wait for 'Gym north' below then never ended.
    await waitForDisplay(page, raceId, 'docs-observation-second', true);
    await gql(
        page,
        `mutation DisplayRename($id: String!, $name: String!) {
            renameDisplay(displayId: $id, name: $name) { displayId }
        }`,
        { id: 'docs-observation-second', name: 'Gym north' },
    );

    // The ceremony is offered as a view only once a race has an award to
    // announce, so this race needs one before picture 11 can be taken. Seeded
    // before the reload below, which is what the panel re-reads it on.
    await gql(
        page,
        `mutation DisplayAward($id: Int!, $award: AwardInput!) {
            createAward(raceId: $id, award: $award) { id }
        }`,
        { id: raceId, award: { name: 'Fastest Car', kind: 'SPEED', source: 'ALL', place: 1 } },
    );

    await page.reload();
    await page.waitForLoadState('networkidle');
    await expect(page.locator('[data-testid^="display-"]').first().getByText('Gym north')).toBeVisible();
    // Scoped to the display list itself (#1259), not a full-page capture —
    // the caption is a claim about these two rows, and the "Other devices"
    // address blocks above them embed a fresh, unseedable `displayId` in
    // both the camera address's own text and (were the backend's QR guard
    // ever widened to allow `/camera`, which it does not yet) its QR code —
    // see `.claude/rules/documentation.md`'s 08 paragraph for the measured
    // drift this scoping closes off, the same #1230 shape as
    // `district-derby/01-district-scale.png`'s own modal-only crop.
    await screenshotLocator(page.getByTestId('displays-list'), {
        path: path.join(SCREENSHOT_DIR, '08-displays-panel.png'),
    });

    // 11: the ceremony controls on a display row. Taken after 08 rather than
    // instead of it — 08 is the panel's ordinary look, and a row parked on the
    // ceremony is not it. Assigning navigates the audience screen to the
    // ceremony route, which is fine: it is closed a moment later.
    // By name, not `.first()`: assigning the ceremony navigates the audience
    // screen to its own route, and while its subscription crosses that gap the
    // row briefly counts as disconnected — the list re-sorts (connected first,
    // then name) and the still-default-named "gone" row takes the top slot
    // for a beat. A `.first()` locator re-resolves at every use, so the
    // screenshot could clip whichever row had just landed there.
    const displayRow = page.locator('[data-testid^="display-"]', { hasText: 'Gym north' });
    await displayRow.getByRole('combobox').selectOption('AWARDS');
    await expect(displayRow.getByRole('button', { name: /Next award/ })).toBeVisible();
    // The row itself crosses the same gap: while the audience screen's old
    // subscription has closed and its ceremony page's has not yet opened, the
    // row reads "Not connected" with a ✕ beside it and Identify disabled, and
    // every wait above can be satisfied on either side of that beat — the
    // Next-award buttons are rendered (merely disabled) throughout. The
    // ordering that makes this a real guarantee is the server's: the ceremony
    // page only reaches its route once the observation page has unmounted
    // (its subscription's `complete` is on the wire), and the reconnect's
    // `_publish_displays` runs before the new subscription's opening payload
    // — so once the audience tab is on the ceremony route, a row that reads
    // connected is the settled one, not the stale pre-navigation one.
    await audienceScreen.waitForURL(/\/awards\/present/);
    // The ceremony page's own subscription still has a beat of churn ahead of
    // it once the route lands — React's StrictMode double-invokes the mount
    // effect in this dev-server build (`main.tsx`), so the subscription that
    // registers this display opens, closes and reopens once more in quick
    // succession, each edge its own `connections += 1`/`-= 1` on
    // `DisplayRegistry` (`backend/services/displays.py`) and its own publish
    // to the operator's `displays` list. `connected = connections > 0` is
    // exactly what gates `.secondary-btn`'s disabled/enabled styling on the
    // Previous/Next/Identify controls below — a disabled `.secondary-btn` is
    // grey (`var(--surface-strong-color)`) and an enabled one is gold
    // (`var(--cub-scouting-gold)`), which is the whole of what the flake in
    // #1068 was: not a slow paint, but this screenshot genuinely catching
    // the row disabled on one run and enabled on another.
    //
    // A single `toBeEnabled()` check is not enough to close this: it resolves
    // the first instant the check reads true, which under StrictMode's
    // double-invoke is plausibly the *first*, transient "connected" —
    // Playwright's polling is fast enough to catch it before the follow-up
    // disconnect/reconnect ever lands — so the assertion can pass and the
    // capture a few lines later can still fall inside the disabled window
    // that follows it. `waitForLoadState('networkidle')` was tried here next
    // and removed: it follows a client-side `navigate()`
    // (`Observation.tsx`'s `navigate('/awards/present')`), and this file's
    // own #843 note already records that `networkidle` does not reliably
    // track an SPA navigation, only a real document load — it happened to
    // add enough incidental delay (the ceremony route's own award-list
    // fetch) to usually outlast the churn, without being a wait on the thing
    // that was actually racing.
    //
    // So wait on that thing directly: poll the three controls' `disabled`
    // state until it reads enabled *and stays enabled* for a stretch longer
    // than the double-invoke's own round trip, restarting the clock on any
    // reversion. That is deliberately stronger than a single assertion —
    // catching the settled state, not just a state — the same shape
    // `settleTransitions` polls animations to their `finished` promise rather
    // than trusting one frame.
    await waitForCeremonyControlsSettled(displayRow);
    await expect(displayRow.getByText('Not connected')).toBeHidden();
    // Wait for the reconnect to settle the ordering before capturing, or the
    // row can move between a locator lookup and the screenshot.
    await expect(page.locator('[data-testid^="display-"]').first()).toContainText('Gym north');
    // `screenshotLocator` rather than a `boundingBox()` + `page.screenshot`
    // clip (#1068): a pre-measured clip is a snapshot of where the row *was*,
    // and this row has just spent this whole block moving and re-sorting —
    // `Locator.screenshot()` re-resolves the box at capture time instead. It
    // also gets the row its own hover-park and `settleTransitions` treatment
    // (see that function's doc comment), which matters here specifically:
    // `.secondary-btn`'s background is what these controls' disabled state
    // differs by (`.secondary-btn:disabled` vs the gold default), and that
    // colour is a `transition: background-color 0.2s` off the plain `button`
    // rule — exactly the shape `race-setup/11-edit-race-settings.png` needed
    // this same helper for.
    await screenshotLocator(displayRow, { path: path.join(SCREENSHOT_DIR, '11-ceremony-controls.png') });

    await displayContext.close();

    // 02: the race navigation, which is what the section around it is about —
    // finding the Displays tab, where Live is now opened from (#958). It
    // used to be a second copy of 01, captioned as showing a URL that a
    // Playwright screenshot cannot contain (#144).
    //
    // Taken here, while `page` is still on the Displays page from the
    // ceremony work above, rather than after navigating to `/observation` —
    // the operator chrome hides unconditionally there now (#958), so the
    // race-nav row this picture is about would not exist on that page any
    // more.
    //
    // `page.locator('nav').last()` used to be `.first()` too, since the page
    // has exactly one `<nav>` element — the top header bar with the logo and
    // the race picker. The row holding the Displays tab is a `<div
    // data-testid="race-nav">` underneath it (Navigation.tsx), so that lookup
    // always captured the header and never the tabs the caption points at.
    // `screenshotLocator` (08's and 11's own captures, above) scrolls its
    // target into view and leaves the page there — `displays-list` sits
    // below both "This computer" and "Other devices", so 08's capture alone
    // is enough to carry the scroll position (#1259) past this point unless
    // it is reset, which put `race-nav` off the top of the viewport (a
    // negative `y`) and made `navBox.height` compute negative below.
    await page.evaluate(() => window.scrollTo(0, 0));
    const raceNav = page.getByTestId('race-nav');
    await expect(raceNav.getByRole('link', { name: /Displays/i })).toBeVisible();
    const navBox = await raceNav.boundingBox();
    await page.screenshot({
        path: path.join(SCREENSHOT_DIR, '02-observation-url.png'),
        ...(navBox ? { clip: { x: 0, y: 0, width: 1200, height: navBox.y + navBox.height + 10 } } : {}),
    });

    await page.goto(`/race/${raceId}/observation`);
    await expect(page.locator('.heat-card').first()).toBeVisible();
    await page.waitForLoadState('networkidle');

    // 03: the "Now Racing" card area.
    const nowRacingCard = page.locator('.heat-card').first();
    const cardBox = await nowRacingCard.boundingBox();
    await page.screenshot({
        path: path.join(SCREENSHOT_DIR, '03-now-racing-panel.png'),
        ...(cardBox
            ? { clip: { x: cardBox.x, y: cardBox.y, width: cardBox.width, height: cardBox.height } }
            : {}),
    });

    // Ensure the Standings tab is active. This is the *observation page's* own
    // standings/timing tab, not the race-mode toggle that #186 removed — it is
    // still a button, and clicking the navigation link instead navigates away
    // from the page being screenshotted.
    await page.getByRole('button', { name: /Standings/i }).click();

    // 05: the standings table itself, not another copy of the whole page (#144).
    const standingsTable = page.locator('table').first();
    await expect(standingsTable).toBeVisible();
    await standingsTable.scrollIntoViewIfNeeded();
    const standingsBox = await standingsTable.boundingBox();
    await page.screenshot({
        path: path.join(SCREENSHOT_DIR, '05-live-leaderboard.png'),
        ...(standingsBox
            ? {
                  clip: {
                      x: 0,
                      y: standingsBox.y - 60,
                      width: 1200,
                      height: Math.min(standingsBox.height + 80, 700),
                  },
              }
            : {}),
    });

    // 06: the "Launch Projector Mode" button, which is what the caption points
    // at — this was a fifth copy of the full page (#144).
    await page.evaluate(() => window.scrollTo(0, 0));
    const projectorButton = page.getByRole('button', { name: /Launch Projector Mode/i });
    await expect(projectorButton).toBeVisible();
    const buttonBox = await projectorButton.boundingBox();
    await page.screenshot({
        path: path.join(SCREENSHOT_DIR, '06-projector-mode-button.png'),
        ...(buttonBox
            ? { clip: { x: 0, y: 0, width: 1200, height: buttonBox.y + buttonBox.height + 20 } }
            : {}),
    });

    // 07: projector mode — opens in a new tab, caught with the heat-results
    // overlay up, which is what the caption claims. The overlay is an *edge*,
    // not a state (#335, #392): a freshly opened projector treats the
    // subscription's opening payload as history and shows nothing — so the
    // heat has to finish while this tab is watching. Record the next pending
    // heat once the page has settled; its times are the seeded ones, all under
    // the historical record, so the banner over the overlay says the same
    // thing on every run.
    const newPagePromise = page.context().waitForEvent('page');
    await projectorButton.click();
    const projectorPage = await newPagePromise;
    await projectorPage.waitForLoadState('networkidle');
    await expect(projectorPage.locator('.heat-card, .projector-mode').first()).toBeVisible();
    await recordEveryHeat(page, prelimHeats.slice(-3, -2), timeOf);
    await expect(projectorPage.getByText('Heat Results')).toBeVisible();
    await expect(projectorPage.getByText('New track record!')).toBeVisible();
    // `animations: 'disabled'` by hand: the fixture in `screenshots-setup.ts`
    // wraps the spec's own page, and this is a second tab the app opened.
    await projectorPage.screenshot({
        path: path.join(SCREENSHOT_DIR, '07-projector-mode-full.png'),
        animations: 'disabled',
    });
    await projectorPage.close();

    // No 09 of the whole page. It was a sixth copy captioned "without photos",
    // which is honest only because that fixture had none, and is therefore
    // exactly what 01 already shows. That section points at 01 now (#144).

    // 10: the record banner on the Timing Stats view. The baseline is the
    // record as it stood before today, which on this spec's own track is the
    // single historical entry seeded above — so the break is the same break on
    // every run, and it is what puts the banner over the projector overlay in
    // 07 as well.
    await page.goto(`/race/${raceId}/observation?view=timing`);
    await page.waitForLoadState('networkidle');
    const bannerLocator = page.getByTestId('timing-record-banner');
    await expect(bannerLocator).toBeVisible();
    // The banner sits below the fold on this viewport (the lane results above
    // it push it past 800px), so `boundingBox()` reported a y past the bottom
    // of what `page.screenshot()` actually captures — the clip below was
    // computed correctly against coordinates the screenshot never rendered,
    // which is what clipped the banner out entirely. Scroll it into view
    // first, matching what every other clipped shot in this spec does through
    // `scrollIntoViewIfNeeded` or by construction.
    await bannerLocator.scrollIntoViewIfNeeded();
    const recordBanner = await bannerLocator.boundingBox();
    await page.screenshot({
        path: path.join(SCREENSHOT_DIR, '10-record-banner.png'),
        ...(recordBanner
            ? {
                  clip: {
                      x: 0,
                      y: Math.max(0, recordBanner.y - 70),
                      width: 1200,
                      height: recordBanner.height + 100,
                  },
              }
            : {}),
    });
});
