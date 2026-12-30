/**
 * What a display shows, and who decides it (#174).
 *
 * A screen used to take its view entirely from its own URL, so changing one
 * meant walking to it. It can now be told instead — but the URL still works,
 * and that fallback is what makes the feature safe to add: a display nobody
 * has assigned behaves exactly as it did before, so an operator who never
 * opens the list loses nothing.
 *
 * The precedence rule is the whole of this module, and it is not the obvious
 * one. See `resolveView`.
 */

import type { TerminologyWords } from '../../context/TerminologyContext';

export type DisplayView =
    | 'STANDINGS'
    | 'TIMING'
    | 'CYCLE'
    | 'PROJECTOR'
    | 'AWARDS'
    | 'SLIDESHOW'
    | 'STANDINGS_ONLY'
    | 'CHECKIN'
    | 'QRCODE'
    | 'OVERLAY';

/**
 * Which page `QRCODE` points a phone at (#614) — mirrors
 * `backend/domain/displays.py::QRTarget` exactly, the same relationship
 * `DisplayView` has with its own backend enum.
 */
export type QRTarget = 'STANDINGS' | 'VOTE';

/** The live audience display over the voting ballot — every race has
 * standings to point at, and only some ever turn voting on. */
export const DEFAULT_QR_TARGET: QRTarget = 'STANDINGS';

/**
 * How the `STANDINGS_ONLY` view gets through a list too long for one screen
 * (#663) — mirrors `backend/domain/displays.py::ScrollBehavior` exactly, the
 * same relationship `DisplayView` has with its own backend enum.
 */
export type ScrollBehavior = 'PAGING' | 'SMOOTH';

/** Paging over smooth-scrolling — the more familiar of the two. */
export const DEFAULT_SCROLL_BEHAVIOR: ScrollBehavior = 'PAGING';

/** Whether `CHECKIN` lists everybody or only the racers still pending —
 * `CHECKIN`'s own rider, the same shape as `ScrollBehavior` for
 * `STANDINGS_ONLY`. Defaults to listing everybody. */
export const DEFAULT_SHOW_CHECKED_IN = true;

/** Whether `OVERLAY` shows its compact top-5 standings ticker alongside
 * its lower-third bar (#616) — `OVERLAY`'s own rider, the same shape as
 * `DEFAULT_SHOW_CHECKED_IN`. Defaults to on: a lower-third bar alone
 * leaves the screen blank between heats, and the ticker is what fills it. */
export const DEFAULT_SHOW_STANDINGS_TICKER = true;

/** What the observation page actually does, once everything is resolved. */
export interface ViewBehaviour {
    tab: 'standings' | 'timing';
    projector: boolean;
    cycle: boolean;
    /** The racers' photographs, rotating (#175). */
    slideshow: boolean;
    /**
     * The leaderboard alone, filling the whole screen (#663) — no Now
     * Racing / On Deck panels.
     */
    standingsOnly: boolean;
    /**
     * Who has checked in and who has not, grouped by racing group (#612) —
     * the "Please Check-In" kiosk.
     */
    checkin: boolean;
    /**
     * A large, high-contrast QR code that opens this race on a phone
     * (#614) — the answer to "how do I get fifty parents in a gym onto the
     * right address" that shouting an IP address never was.
     */
    qrcode: boolean;
    /**
     * A transparent broadcast graphic for an OBS Studio Browser Source
     * (#616) — a lower-third bar plus a finish banner, meant to be
     * composited over camera video rather than shown on its own.
     */
    overlay: boolean;
    cycleMs: number;
    /** How `standingsOnly` gets through a list too long for one screen. */
    scrollBehavior: ScrollBehavior;
    /** Whether `checkin` lists everybody, or only who is still pending. */
    showCheckedIn: boolean;
    /** Which page `qrcode` points a phone at. */
    qrTarget: QRTarget;
    /** Whether `overlay` shows its compact top-5 standings ticker. */
    showStandingsTicker: boolean;
    /** The ceremony is its own route, so the page redirects rather than renders. */
    redirectTo: string | null;
}

/** What the URL asked for, if anything. */
export interface UrlIntent {
    view: string | null;
    projector: boolean;
    cycle: boolean;
    cycleMs: number;
    scrollBehavior: ScrollBehavior;
    showCheckedIn: boolean;
    qrTarget: QRTarget;
    showStandingsTicker: boolean;
}

export function readUrl(params: URLSearchParams): UrlIntent {
    return {
        view: params.get('view'),
        projector: params.get('projector') === 'true',
        cycle: params.get('cycle') === 'true',
        cycleMs: parseInt(params.get('cycle_interval') || '10000'),
        scrollBehavior: params.get('scroll') === 'smooth' ? 'SMOOTH' : DEFAULT_SCROLL_BEHAVIOR,
        showCheckedIn: params.get('checkin_show') !== 'pending',
        qrTarget: params.get('qr_target') === 'vote' ? 'VOTE' : DEFAULT_QR_TARGET,
        // Named after what it hides, the same shape as `checkin_show=pending`
        // above — a streamer who wants the bar alone types one word.
        showStandingsTicker: params.get('overlay_standings') !== 'hidden',
    };
}

export function behaviourFor(
    view: DisplayView,
    cycleSeconds: number,
    raceId: number,
    scrollBehavior: ScrollBehavior = DEFAULT_SCROLL_BEHAVIOR,
    showCheckedIn: boolean = DEFAULT_SHOW_CHECKED_IN,
    qrTarget: QRTarget = DEFAULT_QR_TARGET,
    showStandingsTicker: boolean = DEFAULT_SHOW_STANDINGS_TICKER,
): ViewBehaviour {
    const base = {
        projector: false,
        cycle: false,
        slideshow: false,
        standingsOnly: false,
        checkin: false,
        qrcode: false,
        overlay: false,
        cycleMs: cycleSeconds * 1000,
        scrollBehavior,
        showCheckedIn,
        qrTarget,
        showStandingsTicker,
        redirectTo: null,
    };
    switch (view) {
        case 'TIMING':
            return { ...base, tab: 'timing' };
        case 'CYCLE':
            return { ...base, tab: 'standings', cycle: true };
        case 'PROJECTOR':
            return { ...base, tab: 'standings', projector: true };
        case 'SLIDESHOW':
            return { ...base, tab: 'standings', slideshow: true };
        case 'STANDINGS_ONLY':
            return { ...base, tab: 'standings', standingsOnly: true };
        case 'CHECKIN':
            return { ...base, tab: 'standings', checkin: true };
        case 'QRCODE':
            return { ...base, tab: 'standings', qrcode: true };
        case 'OVERLAY':
            return { ...base, tab: 'standings', overlay: true };
        case 'AWARDS':
            return { ...base, tab: 'standings', redirectTo: `/race/${raceId}/awards/present` };
        case 'STANDINGS':
        default:
            return { ...base, tab: 'standings' };
    }
}

/**
 * An assignment wins over the URL — but only once one has arrived.
 *
 * The obvious rule is "URL first, assignment as a default", and it is wrong.
 * The point of the feature is that the operator does not have to walk to the
 * screen, and a screen opened at `?view=timing` months ago would then be
 * permanently unassignable from across the room. So the assignment wins.
 *
 * The subtlety is *before* one arrives. The socket takes a moment, and a
 * display that ignored its URL in the meantime would flash the standings on
 * its way to whatever it was told — on a projector, in front of everybody. So
 * the URL is what it shows until the server says otherwise, which is also
 * exactly the behaviour of a display nobody ever assigns.
 */
export function resolveView(
    assignment: {
        view: DisplayView;
        cycleSeconds: number;
        scrollBehavior?: ScrollBehavior;
        showCheckedIn?: boolean;
        qrTarget?: QRTarget;
        showStandingsTicker?: boolean;
    } | null,
    url: UrlIntent,
    raceId: number,
): ViewBehaviour {
    if (assignment) {
        return behaviourFor(
            assignment.view,
            assignment.cycleSeconds,
            raceId,
            assignment.scrollBehavior ?? DEFAULT_SCROLL_BEHAVIOR,
            assignment.showCheckedIn ?? DEFAULT_SHOW_CHECKED_IN,
            assignment.qrTarget ?? DEFAULT_QR_TARGET,
            assignment.showStandingsTicker ?? DEFAULT_SHOW_STANDINGS_TICKER,
        );
    }
    return {
        tab: url.view === 'timing' ? 'timing' : 'standings',
        projector: url.projector,
        cycle: url.cycle,
        // Reachable by URL too, so a display nobody assigns can still be a
        // photo kiosk — the fallback stays complete rather than gaining a view
        // only the operator's list can select.
        slideshow: url.view === 'slideshow',
        standingsOnly: url.view === 'standings_only',
        checkin: url.view === 'checkin',
        qrcode: url.view === 'qrcode',
        overlay: url.view === 'overlay',
        cycleMs: url.cycleMs,
        scrollBehavior: url.scrollBehavior,
        showCheckedIn: url.showCheckedIn,
        qrTarget: url.qrTarget,
        showStandingsTicker: url.showStandingsTicker,
        redirectTo: null,
    };
}

/**
 * When in the evening a view is actually useful — the `<optgroup>` heading
 * on the Displays panel's select, and the grouping `groupedViewOptions`
 * folds the flat list into (#948). A closed set rather than a boolean per
 * moment: a view belongs to exactly one point in the evening, the same
 * "one option, one bucket" shape `viewOptionsFor`'s AWARDS gating already
 * assumes.
 */
export type ViewGroup = 'During racing' | 'Between heats' | 'Before racing' | 'After';

/** The order groups are offered in — a rough timeline of an event, morning
 * to evening. */
const GROUP_ORDER: readonly ViewGroup[] = ['During racing', 'Between heats', 'Before racing', 'After'];

/**
 * Views `viewOptionsFor` may drop for a race with no recorded time anywhere
 * (#1329) — `TIMING` ("Last heat's times") shows a time column that is
 * always blank on a pure `POINTS` race, and `CYCLE` alternates it in with
 * Standings, so half the cycle is the same half-empty screen. Declared once
 * so the filter and its exception (below) read the same list rather than
 * two literals that could drift.
 */
const TIME_DEPENDENT_VIEWS: readonly DisplayView[] = ['TIMING', 'CYCLE'];

/**
 * The choices the operator is offered, in the order they are offered.
 *
 * `cycles` marks the views that advance on a timer the operator can set —
 * the tab cycle, the photo slideshow, and the standings-only view. The
 * seconds control on the Displays panel reads this rather than naming
 * views, so a future view that cycles gets its control by declaring it
 * here.
 *
 * `description` is one sentence naming what the view actually shows — the
 * line under the select on the Displays panel (#948). It is lifted from
 * `docs/reference/displays.md`'s own words rather than written fresh, so
 * the two cannot say different things about the same view; that page stays
 * the one place the full explanation lives. It takes the resolved
 * terminology words rather than reading `useTerminology()` itself, the same
 * split `setupChecklist.ts`'s `checklistFor` uses — a plain function even
 * for the seven entries that never look at the words it is handed, so every
 * entry has the same shape and a test can call all ten the same way.
 */
export const VIEW_OPTIONS: readonly {
    view: DisplayView;
    label: string;
    cycles: boolean;
    group: ViewGroup;
    description: (words: TerminologyWords) => string;
}[] = [
    {
        view: 'STANDINGS',
        label: 'Standings',
        cycles: false,
        group: 'During racing',
        description: () => 'The live leaderboard, plus the Now Racing / On Deck / After That panels.',
    },
    {
        view: 'TIMING',
        label: "Last heat's times",
        cycles: false,
        group: 'During racing',
        description: (words) =>
            `The most recently recorded heat: every ${words.vehicleLower} in finishing order, with place and time.`,
    },
    {
        view: 'CYCLE',
        label: 'Cycle between both',
        cycles: true,
        group: 'During racing',
        description: () => "Standings and Last heat's times, alternating on a timer you set.",
    },
    {
        view: 'PROJECTOR',
        label: 'Projector',
        cycles: false,
        group: 'During racing',
        description: () =>
            'The full-screen, high-contrast layout: the live heat large on one side, top-five standings on the other, and a brief results overlay after each heat.',
    },
    {
        view: 'SLIDESHOW',
        label: 'Racer photos',
        cycles: true,
        group: 'Between heats',
        description: (words) =>
            `A slideshow of the check-in photos: headshot, ${words.vehicleLower}, name, number, and ${words.groupLower}.`,
    },
    {
        view: 'STANDINGS_ONLY',
        label: 'Standings only',
        cycles: true,
        group: 'Between heats',
        description: () => 'The leaderboard alone, filling the whole screen — no Now Racing / On Deck panels.',
    },
    {
        view: 'CHECKIN',
        label: 'Check-in progress',
        cycles: false,
        group: 'Before racing',
        description: (words) => `Who has checked in and who has not, grouped by ${words.groupLower}.`,
    },
    {
        view: 'QRCODE',
        label: 'QR code',
        cycles: false,
        group: 'Between heats',
        description: () => 'A large, scannable code that opens this race on a phone.',
    },
    {
        view: 'OVERLAY',
        label: 'Livestream overlay (OBS)',
        cycles: false,
        group: 'During racing',
        description: () => 'A transparent graphic for streaming this race on OBS Studio.',
    },
    {
        view: 'AWARDS',
        label: 'Awards ceremony',
        cycles: false,
        group: 'After',
        description: () => 'The ceremony, one award at a time — advanced by a person, not on a timer.',
    },
];

/**
 * Folds a (possibly already-filtered, e.g. by `viewOptionsFor`) list into
 * the `<optgroup>` buckets the Displays panel renders, in the fixed
 * During racing / Between heats / Before racing / After order — a pure data
 * transform so it is testable with no JSX involved, and so there is exactly
 * one list describing the groups rather than the grouping being redone in
 * markup. An empty group (the ceremony filtered out of a race with no
 * awards) is dropped rather than rendered as an empty `<optgroup>`.
 */
export function groupedViewOptions(
    options: readonly (typeof VIEW_OPTIONS)[number][],
): readonly { group: ViewGroup; options: readonly (typeof VIEW_OPTIONS)[number][] }[] {
    return GROUP_ORDER.map((group) => ({
        group,
        options: options.filter((option) => option.group === group),
    })).filter((entry) => entry.options.length > 0);
}

/** Whether a view advances on a timer whose interval the operator can set. */
export function viewCycles(view: DisplayView): boolean {
    return VIEW_OPTIONS.some((option) => option.view === view && option.cycles);
}

/** Whether a view offers the paging/smooth-scroll choice (#663). Only
 * `STANDINGS_ONLY` does today — a list that fills the whole screen is the
 * one place "how do I get through more than fits" is a real question; every
 * other cycling view already fits in one screenful and just alternates. */
export function viewScrolls(view: DisplayView): boolean {
    return view === 'STANDINGS_ONLY';
}

/** Whether a view offers the "list everybody / pending only" choice (#612).
 * Only `CHECKIN` does — it is the one view a large pack might want trimmed
 * to save screen room, the same reasoning `viewScrolls` gives
 * `STANDINGS_ONLY`. */
export function viewHasCheckedInToggle(view: DisplayView): boolean {
    return view === 'CHECKIN';
}

/** Whether a view offers the "which page does it open" choice (#614). Only
 * `QRCODE` does — it is the one view with a page to choose between. */
export function viewHasQrTargetToggle(view: DisplayView): boolean {
    return view === 'QRCODE';
}

/** Whether a view offers the "show the standings ticker" choice (#616). Only
 * `OVERLAY` does — it is the one view whose lower-third bar leaves room
 * between heats for something else to fill. */
export function viewHasStandingsTickerToggle(view: DisplayView): boolean {
    return view === 'OVERLAY';
}

/**
 * The views to offer for one screen.
 *
 * The ceremony is left out of a race that has no awards. Choosing it there
 * sends the screen to a page whose only content is a line saying there is
 * nothing to announce — and most races never have any, since the awards are
 * optional. An option that can only disappoint is worse than one that is not
 * there.
 *
 * `TIMING` ("Last heat's times") and `CYCLE` ("Cycle between both") are left
 * out the same way for a race with no recorded time anywhere (#1329) — a
 * pure `POINTS` race, scored entirely by typed-in finishing place. `TIMING`
 * promises "every {car} in finishing order, with place and time," and the
 * time half is permanently blank there; `CYCLE` alternates that same
 * half-empty screen in with Standings, so half the cycle is worse than
 * `TIMING` alone. `Race.hasRecordedTimes` (`domain.scoring.
 * has_any_recorded_time`, computed once server-side and shared with the
 * Stats page's identical gap) is the one fact this checks — not the race's
 * `scoringStrategy`, since a `TIMED`/`CUMULATIVE_TIME`/`FASTEST_TIME` race on
 * a track with no electronic timer can still have real, hand-typed times on
 * record (`.claude/rules/scoring.md`'s Scoring section), and a `POINTS` race
 * is not actually barred from ever recording one either (a run-off, say).
 * Asking the derived fact rather than guessing from the strategy is what
 * keeps this option offered exactly when it would show something.
 *
 * Each is kept when the screen is already showing it, whatever the race
 * holds — individually, not as a pair: a screen on `TIMING` keeps that one
 * option but still loses `CYCLE`, the same shape a row whose current view is
 * missing from its own list would otherwise render a select with nothing
 * chosen, telling the operator nothing about what the screen is doing.
 * Reachable for the ceremony by deleting the last award mid-show, and for
 * `TIMING`/`CYCLE` by a correction that removes a race's only recorded time
 * after a screen was already assigned to one of them.
 *
 * This is an *offer*, not a permission. The server still accepts either
 * assignment regardless of what the race holds, and the pages themselves
 * render honestly for what they are actually given — a second copy of
 * either rule on the server would be one more thing to keep in step for no
 * gain.
 *
 * `STANDINGS_ONLY`, `CHECKIN`, `QRCODE` and `OVERLAY` need no such gating —
 * unlike the ceremony (or `TIMING`/`CYCLE`) none of the four has anything it
 * can be missing (there is always a leaderboard, always a roster, this
 * race's own address always resolves to something even before voting is
 * ever turned on, and a heat can always be armed even before the first one
 * has run), so all four are offered unconditionally like every other
 * ordinary view.
 */
export function viewOptionsFor(
    hasAwards: boolean,
    current: DisplayView,
    hasRecordedTimes: boolean,
): readonly (typeof VIEW_OPTIONS)[number][] {
    let options = VIEW_OPTIONS;
    if (!hasAwards && current !== 'AWARDS') {
        options = options.filter((option) => option.view !== 'AWARDS');
    }
    if (!hasRecordedTimes) {
        // Each of the two is dropped individually unless it is the exact
        // view the screen is already showing — a screen on `TIMING` keeps
        // that option but still loses `CYCLE`, the same "only the current
        // one survives" shape the ceremony's own exception uses (it has
        // only one option to keep; this filter has two to consider).
        options = options.filter(
            (option) =>
                !(TIME_DEPENDENT_VIEWS as readonly DisplayView[]).includes(option.view) ||
                option.view === current,
        );
    }
    return options;
}
