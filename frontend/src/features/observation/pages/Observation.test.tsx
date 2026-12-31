// @vitest-environment jsdom
import '../../../setupTests';
import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, waitFor, cleanup, act, within } from '@testing-library/react';
import Observation from './Observation';
import { DEFAULT_TERMINOLOGY, TerminologyProvider } from '../../../context/TerminologyContext';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { useQuery, useSubscription } from 'urql';
import {
    LeaderboardSubscription,
    OnDeckSubscription,
    CurrentlyRacingSubscription,
    TimingStatsSubscription,
    ActiveFreeRaceHeatSubscription,
    DisplayAssignmentSubscription
} from '../graphql/queries';
import { TIMER_STATUS_SUBSCRIPTION } from '../../racing/graphql/queries';

// Mock urql
vi.mock('urql', async (importOriginal) => {
    const actual = await importOriginal<typeof import('urql')>();
    return {
        ...actual,
        useQuery: vi.fn(),
        useSubscription: vi.fn(),
    };
});

const DEFAULT_JSDOM_INNER_WIDTH = window.innerWidth;

// Cleanup after each test
afterEach(() => {
    cleanup();
    vi.clearAllMocks();
    // Restores jsdom's own default (1024) for any test that widened the
    // window to clear `displayDensity.ts`'s on-deck-depth width threshold
    // (#1073 part 2) — a value one test sets must not leak into the next.
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: DEFAULT_JSDOM_INNER_WIDTH });
});

describe('Observation Page', () => {
    const mockRacersData = {
        race: {
            id: 1,
            racers: [
                { id: 1, firstName: 'Speedy', lastName: 'McQueen', carNumber: 95, racerImageUrl: null },
                { id: 2, firstName: 'Doc', lastName: 'Hudson', carNumber: 51, racerImageUrl: null },
                { id: 3, firstName: 'Mater', lastName: 'Tow', carNumber: 1, racerImageUrl: null },
            ],
        }
    };

    const setupMocks = (overrides: any = {}, racersData: any = mockRacersData) => {
        (useQuery as any).mockReturnValue([{ data: racersData, fetching: false, error: null }]);

        const defaultSubs = {
            leaderboard: [],
            onDeck: [],
            currentlyRacing: null,
            timingStats: null,
            activeFreeRaceHeat: null,
            // Which heat the timer is armed for. `null` is "nothing armed",
            // which is what makes a free race an exhibition only when it is
            // actually on the track (#142).
            armedHeatId: null,
            // What this screen has been told, including its own name and the
            // identify counter (#495). `null` is "no payload yet", which is
            // what most tests below the naming ones want.
            displayAssignment: null,
            ...overrides
        };

        (useSubscription as any).mockImplementation(({ query }: { query: any }) => {
            if (query === LeaderboardSubscription) return [{ data: { leaderboard: defaultSubs.leaderboard } }];
            if (query === OnDeckSubscription) return [{ data: { onDeck: defaultSubs.onDeck } }];
            if (query === CurrentlyRacingSubscription) return [{ data: { currentlyRacing: defaultSubs.currentlyRacing } }];
            if (query === TimingStatsSubscription) return [{ data: { timingStats: defaultSubs.timingStats } }];
            if (query === ActiveFreeRaceHeatSubscription) return [{ data: { activeFreeRaceHeat: defaultSubs.activeFreeRaceHeat } }];
            if (query === TIMER_STATUS_SUBSCRIPTION) return [{ data: { timerStatus: { status: { activeHeatId: defaultSubs.armedHeatId } } } }];
            if (query === DisplayAssignmentSubscription) return [{ data: { displayAssignment: defaultSubs.displayAssignment } }];
            return [{ data: null }];
        });
    };

    it('displays Now Racing and On Deck heats correctly', async () => {
        setupMocks({
            currentlyRacing: {
                id: 2, roundNumber: 1, heatNumber: 2,
                lanes: [{ lane: 1, racerId: 2, placeholderSlot: null }],
            },
            onDeck: [{
                id: 3, roundNumber: 1, heatNumber: 3,
                lanes: [{ lane: 1, racerId: 3, placeholderSlot: null }],
            }]
        });

        render(
            <MemoryRouter initialEntries={['/race/1/observation']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Now Racing')).toBeInTheDocument();
            expect(screen.getByText('(Round 1, Heat 2)')).toBeInTheDocument();
            expect(screen.getByText('On Deck')).toBeInTheDocument();
        });

        expect(screen.getAllByText('Doc Hudson').length).toBeGreaterThan(0);
        expect(screen.getAllByText('Mater Tow').length).toBeGreaterThan(0);
    });

    it("shows the track's configured lane colours beside a lane number (#611)", async () => {
        setupMocks(
            {
                currentlyRacing: {
                    id: 2, roundNumber: 1, heatNumber: 2,
                    lanes: [{ lane: 1, racerId: 2, placeholderSlot: null }],
                },
                onDeck: [{
                    id: 3, roundNumber: 1, heatNumber: 3,
                    lanes: [{ lane: 1, racerId: 3, placeholderSlot: null }],
                }],
            },
            {
                race: {
                    ...mockRacersData.race,
                    track: { id: 1, laneColors: ['#E53935'] },
                },
            },
        );

        render(
            <MemoryRouter initialEntries={['/race/1/observation']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );

        // Lane 1 is red on both cards — Now Racing and On Deck each render a
        // heat card through the same `renderHeatCard`, and both put their
        // single racer in lane 1.
        await waitFor(() => {
            expect(screen.getAllByTitle('Red lane').length).toBe(2);
        });
    });

    it('shows a second heat so cars can be staged a heat early (#209)', async () => {
        // The child named on screen is in the bleachers rather than watching
        // it, so a display that names only the next heat names them at the
        // moment the announcer is already calling for them.
        //
        // jsdom's own default viewport (1024×768) is deliberately *under*
        // `displayDensity.ts`'s on-deck-depth width threshold (1100px, #1073
        // part 2 — three heat cards do not fit one row until then), which
        // is what this suite's own jsdom-default check elsewhere pins. This
        // test is about the "After That" *rendering rule* given the data,
        // not about density at a particular width, so it widens the window
        // to clear that threshold rather than asserting a card away density
        // would legitimately hide at the default width.
        Object.defineProperty(window, 'innerWidth', { configurable: true, value: 1920 });
        setupMocks({
            currentlyRacing: {
                id: 2, roundNumber: 1, heatNumber: 2,
                lanes: [{ lane: 1, racerId: 1, placeholderSlot: null }],
            },
            onDeck: [
                {
                    id: 3, roundNumber: 1, heatNumber: 3,
                    lanes: [{ lane: 1, racerId: 2, placeholderSlot: null }],
                },
                {
                    id: 4, roundNumber: 1, heatNumber: 4,
                    lanes: [{ lane: 1, racerId: 3, placeholderSlot: null }],
                },
            ],
        });

        render(
            <MemoryRouter initialEntries={['/race/1/observation']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('On Deck')).toBeInTheDocument();
        });
        expect(screen.getByText('After That')).toBeInTheDocument();
        expect(screen.getByText('(Round 1, Heat 4)')).toBeInTheDocument();
    });

    it('leaves the second card off when there is no heat after next', async () => {
        // The last two heats of a race, where an empty card on the wall would
        // read as something being broken.
        setupMocks({
            currentlyRacing: {
                id: 2, roundNumber: 1, heatNumber: 2,
                lanes: [{ lane: 1, racerId: 1, placeholderSlot: null }],
            },
            onDeck: [
                {
                    id: 3, roundNumber: 1, heatNumber: 3,
                    lanes: [{ lane: 1, racerId: 2, placeholderSlot: null }],
                },
            ],
        });

        render(
            <MemoryRouter initialEntries={['/race/1/observation']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('On Deck')).toBeInTheDocument();
        });
        expect(screen.queryByText('After That')).not.toBeInTheDocument();
    });

    it('names the lane a car is really in, not its position in the list', async () => {
        // #141. Lane 2 is vacant — a racer deleted after the schedule was
        // generated, or a championship slot nobody has qualified for yet. The
        // car in lane 3 must still be announced as lane 3; numbering the
        // survivors 1, 2, 3… told the audience the wrong lane for every car
        // after the gap, on the screen they are watching.
        setupMocks({
            currentlyRacing: {
                id: 2, roundNumber: 1, heatNumber: 2,
                lanes: [
                    { lane: 1, racerId: 2, placeholderSlot: null },
                    { lane: 2, racerId: null, placeholderSlot: null },
                    { lane: 3, racerId: 3, placeholderSlot: null },
                ],
            },
        });

        render(
            <MemoryRouter initialEntries={['/race/1/observation']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Now Racing')).toBeInTheDocument();
        });

        expect(screen.getByText('Lane 1')).toBeInTheDocument();
        expect(screen.getByText('Lane 3')).toBeInTheDocument();
        // The empty lane has nobody to show, so it is not on screen at all —
        // but it must not hand its number to the car behind it.
        expect(screen.queryByText('Lane 2')).not.toBeInTheDocument();
    });

    it('handles case with no upcoming heats', async () => {
        setupMocks();

        render(
            <MemoryRouter initialEntries={['/race/1/observation']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Now Racing')).toBeInTheDocument();
            expect(screen.getAllByText('No heat scheduled')).toHaveLength(2);
        });
    });

    it('shows a free race in Now Racing while the timer is armed for it', async () => {
        setupMocks({
            activeFreeRaceHeat: {
                id: 99,
                lanes: [{ lane: 1, racerId: 1 }],
            },
            armedHeatId: 99,
        });

        render(
            <MemoryRouter initialEntries={['/race/1/observation']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Now Racing')).toBeInTheDocument();
            expect(screen.getByText('Exhibition')).toBeInTheDocument();
            expect(screen.getAllByText('Speedy McQueen').length).toBeGreaterThan(0);
        });
    });

    it('shows a free race even while official heats are still to run', async () => {
        // #142. `currentlyRacing` returns the first *unfinished* official heat,
        // so it is truthy for the whole event — and the old rule
        // (`!officialCurrentHeat && activeFreeRace`) therefore never fired
        // while a race was on. A demonstration run for a scout whose car broke
        // reached the wall before the schedule existed, or after the trophies,
        // and at no point in between.
        setupMocks({
            currentlyRacing: {
                id: 2, roundNumber: 1, heatNumber: 2,
                lanes: [{ lane: 1, racerId: 2, placeholderSlot: null }],
            },
            activeFreeRaceHeat: {
                id: 99,
                lanes: [{ lane: 1, racerId: 1 }],
            },
            armedHeatId: 99,
        });

        render(
            <MemoryRouter initialEntries={['/race/1/observation']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Exhibition')).toBeInTheDocument();
        });
        // The exhibition's racer, not the scheduled heat's.
        expect(screen.getAllByText('Speedy McQueen').length).toBeGreaterThan(0);
        expect(screen.queryByText('(Round 1, Heat 2)')).not.toBeInTheDocument();
    });

    it('a free race the timer is not armed for does not displace the scheduled heat', async () => {
        // A free heat created and then abandoned stays "active" until it is run
        // or deleted. It is not on the track just because nobody tidied it up.
        setupMocks({
            currentlyRacing: {
                id: 2, roundNumber: 1, heatNumber: 2,
                lanes: [{ lane: 1, racerId: 2, placeholderSlot: null }],
            },
            activeFreeRaceHeat: {
                id: 99,
                lanes: [{ lane: 1, racerId: 1 }],
            },
            armedHeatId: null,
        });

        render(
            <MemoryRouter initialEntries={['/race/1/observation']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('(Round 1, Heat 2)')).toBeInTheDocument();
            expect(screen.queryByText('Exhibition')).not.toBeInTheDocument();
            expect(screen.getAllByText('Doc Hudson').length).toBeGreaterThan(0);
        });
    });

    it('displays Timing Stats correctly', async () => {
        setupMocks({
            timingStats: {
                heatId: 1,
                roundName: 'Round 1',
                heatNumber: 1,
                lanes: [
                    { laneNumber: 1, racerName: 'Speedy McQueen', carName: '95', time: 3.5, place: 1 }
                ]
            }
        });

        render(
            <MemoryRouter initialEntries={['/race/1/observation']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );

        // Switch to Timing Stats tab
        const timingTab = screen.getByText("Last Heat's Times");
        timingTab.click();

        await waitFor(() => {
            expect(screen.getByText('Last Completed: Round 1 / Heat 1')).toBeInTheDocument();
            expect(screen.getByText('Speedy McQueen')).toBeInTheDocument();
            expect(screen.getByText('3.500s')).toBeInTheDocument();
        });
    });

    it('renders the timing rows with Display tokens, not App tokens (#527)', async () => {
        // #527: these rows used to read --surface-color / --text-color /
        // --text-muted-color / --border-color, which inherit from the
        // *viewing device's own* App theme rather than the organisation's
        // Display theme — white-on-white once the old .projector-mode
        // !important overrides masking it stopped matching. A second-place
        // lane exercises the non-gold-highlight background branch.
        setupMocks({
            timingStats: {
                heatId: 1,
                roundName: 'Round 1',
                heatNumber: 1,
                lanes: [
                    { laneNumber: 1, racerName: 'Speedy McQueen', carName: '95', time: 3.5, place: 2 },
                ],
            },
        });

        const { container } = render(
            <MemoryRouter initialEntries={['/race/1/observation']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );

        const timingTab = screen.getByText("Last Heat's Times");
        timingTab.click();

        await waitFor(() => {
            expect(screen.getByText('Speedy McQueen')).toBeInTheDocument();
        });

        const row = container.querySelector('.timing-list-item') as HTMLElement;
        const racerName = container.querySelector('.timing-racer-name') as HTMLElement;
        const carName = container.querySelector('.timing-car-name') as HTMLElement;
        expect(row).toBeTruthy();
        expect(row.getAttribute('style')).toMatch(/var\(--display-card-bg-color\)/);
        expect(row.getAttribute('style')).toMatch(/var\(--display-border-color\)/);
        expect(row.getAttribute('style')).not.toMatch(/var\(--surface-tint-color/);
        expect(row.getAttribute('style')).not.toMatch(/var\(--border-color\)/);
        expect(carName.getAttribute('style')).toMatch(/var\(--display-text-muted-color\)/);
        expect(carName.getAttribute('style')).not.toMatch(/var\(--text-muted-color\)/);
        // Ancestors set --display-text-color rather than --text-color, so the
        // rank/name inherit the right colour instead of the viewing device's
        // own App theme.
        expect(racerName.closest('.timing-list-wrapper')?.getAttribute('style')).toMatch(
            /var\(--display-surface-color\)/,
        );
    });

    it('renders in Projector Mode correctly', async () => {
        setupMocks({
            leaderboard: [
                { racerId: 1, score: 3.2, heatsCompleted: 2, rank: 1 }
            ]
        });

        render(
            <MemoryRouter initialEntries={['/race/1/observation?projector=true']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText(/Current Standings/)).toBeInTheDocument();
            // In projector mode, buttons and tabs are hidden
            expect(screen.queryByText('Launch Projector Mode')).not.toBeInTheDocument();
            // Table should be visible
            expect(screen.getByText('Speedy')).toBeInTheDocument();
            expect(screen.getByText('McQueen')).toBeInTheDocument();
        });

        // The container should have the projector-mode class
        const container = screen.getByText(/Now Racing/).closest('.container');
        expect(container).toHaveClass('projector-mode');
    });

    it('labels a POINTS race by points rather than seconds, and keeps the shared rank instead of renumbering it (#329)', async () => {
        const racersData = {
            race: {
                id: 1,
                scoringStrategy: 'POINTS',
                racers: [
                    { id: 1, firstName: 'Speedy', lastName: 'McQueen', carNumber: 95, racerImageUrl: null },
                    { id: 2, firstName: 'Doc', lastName: 'Hudson', carNumber: 51, racerImageUrl: null },
                    { id: 3, firstName: 'Mater', lastName: 'Tow', carNumber: 1, racerImageUrl: null },
                ],
            }
        };

        setupMocks({
            leaderboard: [
                // #226: two racers tied for first share rank 1; Mater is 3rd,
                // not 2nd — the audience display must not renumber them.
                { racerId: 1, score: 12, heatsCompleted: 4, rank: 1 },
                { racerId: 2, score: 12, heatsCompleted: 4, rank: 1 },
                { racerId: 3, score: 20, heatsCompleted: 4, rank: 3 },
            ],
        }, racersData);

        render(
            <MemoryRouter initialEntries={['/race/1/observation']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Points')).toBeInTheDocument();
        });

        // A POINTS total is not a time — the header must not still say
        // "Avg Time", and the score must not carry a fabricated "s" suffix.
        expect(screen.queryByText('Avg Time')).not.toBeInTheDocument();
        expect(screen.queryByText('12.000s')).not.toBeInTheDocument();
        expect(screen.getAllByText('12').length).toBe(2);
        expect(screen.getByText('20')).toBeInTheDocument();

        const mcqueenRow = screen.getByText('Speedy McQueen').closest('tr');
        const docRow = screen.getByText('Doc Hudson').closest('tr');
        const materRow = screen.getByText('Mater Tow').closest('tr');
        expect(mcqueenRow?.querySelector('.standing-rank')?.textContent).toBe('1');
        expect(docRow?.querySelector('.standing-rank')?.textContent).toBe('1');
        expect(materRow?.querySelector('.standing-rank')?.textContent).toBe('3');
    });

    it('prints a TIMED average to three decimals, matching every other screen (#763)', async () => {
        // This page used to define its own `formatScore` (`toFixed(4)`),
        // disagreeing with the shared `scoringStrategyText.formatScore`
        // every other screen — the operator's own Standings page, the
        // projector view — already uses at three decimals.
        const racersData = {
            race: {
                id: 1,
                scoringStrategy: 'TIMED',
                racers: [
                    { id: 1, firstName: 'Speedy', lastName: 'McQueen', carNumber: 95, racerImageUrl: null },
                ],
            }
        };

        setupMocks({
            leaderboard: [
                { racerId: 1, score: 3.41412257608823, heatsCompleted: 4, rank: 1 },
            ],
        }, racersData);

        render(
            <MemoryRouter initialEntries={['/race/1/observation']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('3.414s')).toBeInTheDocument();
        });
        expect(screen.queryByText('3.4141s')).not.toBeInTheDocument();
    });

    it('notes a DNF beside a TIMED score, without inferring it from the score (#898)', async () => {
        const racersData = {
            race: {
                id: 1,
                scoringStrategy: 'TIMED',
                racers: [
                    { id: 1, firstName: 'Speedy', lastName: 'McQueen', carNumber: 95, racerImageUrl: null },
                    { id: 2, firstName: 'Doc', lastName: 'Hudson', carNumber: 51, racerImageUrl: null },
                ],
            }
        };

        setupMocks({
            leaderboard: [
                // A real DNF and a genuine slow finish reach the identical
                // score — #873/#897's own trap — so only dnfCount tells them
                // apart.
                { racerId: 1, score: 9.999, heatsCompleted: 2, dnfCount: 1, rank: 1 },
                { racerId: 2, score: 9.999, heatsCompleted: 2, dnfCount: 0, rank: 1 },
            ],
        }, racersData);

        render(
            <MemoryRouter initialEntries={['/race/1/observation']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getAllByText('9.999s').length).toBe(2);
        });
        // The note, not a replacement — both rows still show the score.
        expect(screen.getByText('(1 DNF)')).toBeInTheDocument();
    });

    // #1145: a checked-in racer whose first heat has not run yet reaches
    // this page as `score: 0, heatsCompleted: 0` — every scoring strategy's
    // untouched starting value, which used to print as a suspiciously fast
    // "0.000s" rather than "hasn't raced yet".
    it('shows a dash rather than 0.000s for a racer with no completed heat, on the Standings tab', async () => {
        const racersData = {
            race: {
                id: 1,
                scoringStrategy: 'TIMED',
                racers: [
                    { id: 1, firstName: 'Speedy', lastName: 'McQueen', carNumber: 95, racerImageUrl: null },
                    { id: 2, firstName: 'Doc', lastName: 'Hudson', carNumber: 51, racerImageUrl: null },
                ],
            }
        };

        setupMocks({
            leaderboard: [
                { racerId: 1, score: 3.2, heatsCompleted: 2, rank: 1 },
                { racerId: 2, score: 0, heatsCompleted: 0, rank: 2 },
            ],
        }, racersData);

        render(
            <MemoryRouter initialEntries={['/race/1/observation']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Doc Hudson')).toBeInTheDocument();
        });
        expect(screen.queryByText('0.000s')).not.toBeInTheDocument();
        const row = screen.getByText('Doc Hudson').closest('tr');
        expect(row).toHaveTextContent('—');
    });

    // Same bug, the projector layout's own "Current Standings" panel
    // (top 5 only — reachable with a small enough roster).
    it('shows a dash rather than 0.000s for a racer with no completed heat, in Projector Mode', async () => {
        setupMocks({
            leaderboard: [
                { racerId: 1, score: 3.2, heatsCompleted: 2, rank: 1 },
                { racerId: 2, score: 0, heatsCompleted: 0, rank: 2 },
            ],
        });

        render(
            <MemoryRouter initialEntries={['/race/1/observation?projector=true']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Hudson')).toBeInTheDocument();
        });
        expect(screen.queryByText('0.000s')).not.toBeInTheDocument();
        const row = screen.getByText('Hudson').closest('tr');
        expect(row).toHaveTextContent('—');
    });

    it('projector standings label a POINTS race by points and keep the shared rank (#329)', async () => {
        const racersData = {
            race: {
                id: 1,
                scoringStrategy: 'POINTS',
                racers: [
                    { id: 1, firstName: 'Speedy', lastName: 'McQueen', carNumber: 95, racerImageUrl: null },
                    { id: 2, firstName: 'Doc', lastName: 'Hudson', carNumber: 51, racerImageUrl: null },
                ],
            }
        };

        setupMocks({
            leaderboard: [
                { racerId: 1, score: 12, heatsCompleted: 4, rank: 1 },
                { racerId: 2, score: 12, heatsCompleted: 4, rank: 1 },
            ],
        }, racersData);

        render(
            <MemoryRouter initialEntries={['/race/1/observation?projector=true']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getAllByText('Points').length).toBeGreaterThan(0);
        });

        expect(screen.queryByText('Avg Time')).not.toBeInTheDocument();
        expect(screen.getAllByText('12').length).toBe(2);

        // Both racers tied for first — neither is renumbered to 2nd.
        const rankCells = document.querySelectorAll('.projector-standings-rank-col');
        expect(Array.from(rankCells).map((el) => el.textContent)).toEqual(['1', '1']);
    });

    it("shows a racer's racingGroup category as a label when their racingGroup has one (#298, #496 stage 2)", async () => {
        const racersWithRacingGroups = {
            race: {
                id: 1,
                racers: [
                    { id: 1, firstName: 'Speedy', lastName: 'McQueen', carNumber: 95, racerImageUrl: null, racingGroupId: 1 },
                    { id: 2, firstName: 'Doc', lastName: 'Hudson', carNumber: 51, racerImageUrl: null, racingGroupId: 2 },
                    { id: 3, firstName: 'Mater', lastName: 'Tow', carNumber: 1, racerImageUrl: null, racingGroupId: null },
                ],
                racingGroups: [
                    { id: 1, name: 'Wolves', color: '#000', division: 'Wolf' },
                    { id: 2, name: 'Unassigned', color: '#111', division: null },
                ],
            }
        };

        setupMocks({
            currentlyRacing: {
                id: 2, roundNumber: 1, heatNumber: 2,
                lanes: [{ lane: 1, racerId: 1, placeholderSlot: null }],
            },
            leaderboard: [
                { racerId: 1, score: 3.2, heatsCompleted: 2, rank: 1, racingGroupDivision: 'Wolf' },
                { racerId: 2, score: 3.5, heatsCompleted: 2, rank: 2, racingGroupDivision: null },
            ],
        }, racersWithRacingGroups);

        render(
            <MemoryRouter initialEntries={['/race/1/observation']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Now Racing')).toBeInTheDocument();
        });

        // The racer in "Now Racing" is in the Wolves racingGroup, which has a category —
        // shown on the heat card, and again on the live standings below it.
        expect(screen.getAllByText('Wolf').length).toBeGreaterThan(0);
        // Doc's racingGroup has no category, so his standings row names none.
        const docRow = screen.getByText('Doc Hudson').closest('tr');
        expect(docRow?.textContent).not.toMatch(/Wolf/);
    });

    it('does not flash the overlay for the subscription\'s opening payload (#335)', async () => {
        // A projector that just loaded (or reconnected) receives an opening
        // snapshot for whatever heat finished last — possibly minutes ago.
        // That is history, not news, and must not pop the overlay.
        const timingStats = {
            heatId: 1,
            recordedAt: '2026-01-01T00:00:00Z',
            roundName: 'Round 1',
            heatNumber: 1,
            lanes: [
                { laneNumber: 1, racerName: 'Speedy McQueen', carName: '95', time: 3.5, place: 1, racerImageUrl: 'http://example.com/speedy.jpg' },
            ]
        };

        setupMocks({ timingStats });

        render(
            <MemoryRouter initialEntries={['/race/1/observation?projector=true']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Now Racing')).toBeInTheDocument();
        });

        expect(screen.queryByText('Heat Results')).not.toBeInTheDocument();
    });

    it('shows the overlay for a heat that finishes after the page has loaded, and re-shows it when the same heat is re-recorded', async () => {
        let timingStats: any = {
            heatId: 1,
            recordedAt: '2026-01-01T00:00:00Z',
            roundName: 'Round 1',
            heatNumber: 1,
            lanes: [
                { laneNumber: 1, racerName: 'Speedy McQueen', carName: '95', time: 3.5, place: 1, racerImageUrl: 'http://example.com/speedy.jpg' },
                { laneNumber: 2, racerName: 'Doc Hudson', carName: '51', time: 3.6, place: 2, racerImageUrl: null },
            ]
        };

        (useQuery as any).mockReturnValue([{ data: mockRacersData, fetching: false, error: null }]);
        (useSubscription as any).mockImplementation(({ query }: { query: any }) => {
            if (query === LeaderboardSubscription) return [{ data: { leaderboard: [] } }];
            if (query === OnDeckSubscription) return [{ data: { onDeck: [] } }];
            if (query === CurrentlyRacingSubscription) return [{ data: { currentlyRacing: null } }];
            if (query === TimingStatsSubscription) return [{ data: { timingStats } }];
            if (query === ActiveFreeRaceHeatSubscription) return [{ data: { activeFreeRaceHeat: null } }];
            if (query === TIMER_STATUS_SUBSCRIPTION) return [{ data: { timerStatus: { status: { activeHeatId: null } } } }];
            return [{ data: null }];
        });

        vi.useFakeTimers();

        // A fresh element on every call — reusing one const across `rerender`
        // calls makes React bail out at the root (identical props, no local
        // state change on that fiber) without ever calling `Observation`
        // again, silently defeating the mock update below it.
        const renderTree = () => (
            <MemoryRouter initialEntries={['/race/1/observation?projector=true']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );
        const { rerender } = render(renderTree());

        // The opening payload: no overlay yet.
        expect(screen.queryByText('Heat Results')).not.toBeInTheDocument();

        // Heat 2 finishes.
        timingStats = { ...timingStats, heatId: 2, recordedAt: '2026-01-01T00:05:00Z' };
        act(() => {
            rerender(renderTree());
        });

        expect(screen.getByText('Heat Results')).toBeInTheDocument();
        expect(screen.getByText('Speedy McQueen')).toBeInTheDocument();
        const firstPlaceRow = screen.getByText('Speedy McQueen').closest('.overlay-result-item');
        expect(firstPlaceRow).toHaveClass('first-place');
        const avatarImg = screen.getByAltText('Speedy McQueen');
        expect(avatarImg).toHaveAttribute('src', 'http://example.com/speedy.jpg');

        // Fast-forward past the 5-second timeout.
        act(() => {
            vi.advanceTimersByTime(6000);
        });
        expect(screen.queryByText('Heat Results')).not.toBeInTheDocument();

        // Heat 2 is re-recorded — same round, same heat number, same heat id
        // — but a new `recordedAt`. The old key (`roundName`-`heatNumber`)
        // never changed for this case, so the overlay never fired again.
        timingStats = { ...timingStats, recordedAt: '2026-01-01T00:10:00Z' };
        act(() => {
            rerender(renderTree());
        });

        expect(screen.getByText('Heat Results')).toBeInTheDocument();

        vi.useRealTimers();
    });

    describe('scale speed beside a lane\'s time (#610)', () => {
        it('shows the scale speed on the timing view when the lane carries one', async () => {
            setupMocks({
                timingStats: {
                    heatId: 1,
                    roundName: 'Round 1',
                    heatNumber: 1,
                    lanes: [
                        { laneNumber: 1, racerName: 'Speedy McQueen', carName: '95', time: 3.2, place: 1, scaleMph: 213.1 },
                    ]
                }
            });

            render(
                <MemoryRouter initialEntries={['/race/1/observation']}>
                    <Routes>
                        <Route path="/race/:raceId/observation" element={<Observation />} />
                    </Routes>
                </MemoryRouter>
            );

            screen.getByText("Last Heat's Times").click();

            await waitFor(() => {
                expect(screen.getByText('3.200s')).toBeInTheDocument();
            });
            expect(screen.getByText('· 213 mph')).toBeInTheDocument();
        });

        it('shows nothing extra when the lane carries no scale speed', async () => {
            setupMocks({
                timingStats: {
                    heatId: 1,
                    roundName: 'Round 1',
                    heatNumber: 1,
                    lanes: [
                        { laneNumber: 1, racerName: 'Speedy McQueen', carName: '95', time: 3.2, place: 1, scaleMph: null },
                    ]
                }
            });

            render(
                <MemoryRouter initialEntries={['/race/1/observation']}>
                    <Routes>
                        <Route path="/race/:raceId/observation" element={<Observation />} />
                    </Routes>
                </MemoryRouter>
            );

            screen.getByText("Last Heat's Times").click();

            await waitFor(() => {
                expect(screen.getByText('3.200s')).toBeInTheDocument();
            });
            expect(screen.queryByText(/mph/)).not.toBeInTheDocument();
        });

        it('shows the scale speed in the projector results overlay', async () => {
            // Same shape as "shows the overlay for a heat that finishes after
            // the page has loaded" above: the opening payload (heat 1) is
            // history, and heat 2 finishing afterwards is news that pops the
            // overlay (#335).
            let timingStats: any = {
                heatId: 1,
                recordedAt: '2026-01-01T00:00:00Z',
                roundName: 'Round 1',
                heatNumber: 1,
                lanes: [
                    { laneNumber: 1, racerName: 'Speedy McQueen', carName: '95', time: 3.6, place: 1, racerImageUrl: null, scaleMph: null },
                ]
            };

            (useQuery as any).mockReturnValue([{ data: mockRacersData, fetching: false, error: null }]);
            (useSubscription as any).mockImplementation(({ query }: { query: any }) => {
                if (query === LeaderboardSubscription) return [{ data: { leaderboard: [] } }];
                if (query === OnDeckSubscription) return [{ data: { onDeck: [] } }];
                if (query === CurrentlyRacingSubscription) return [{ data: { currentlyRacing: null } }];
                if (query === TimingStatsSubscription) return [{ data: { timingStats } }];
                if (query === ActiveFreeRaceHeatSubscription) return [{ data: { activeFreeRaceHeat: null } }];
                if (query === TIMER_STATUS_SUBSCRIPTION) return [{ data: { timerStatus: { status: { activeHeatId: null } } } }];
                return [{ data: null }];
            });

            const renderTree = () => (
                <MemoryRouter initialEntries={['/race/1/observation?projector=true']}>
                    <Routes>
                        <Route path="/race/:raceId/observation" element={<Observation />} />
                    </Routes>
                </MemoryRouter>
            );
            const { rerender } = render(renderTree());
            expect(screen.queryByText('Heat Results')).not.toBeInTheDocument();

            timingStats = {
                ...timingStats,
                heatId: 2,
                recordedAt: '2026-01-01T00:05:00Z',
                lanes: [
                    { laneNumber: 1, racerName: 'Speedy McQueen', carName: '95', time: 3.2, place: 1, racerImageUrl: null, scaleMph: 213.1 },
                ],
            };
            act(() => {
                rerender(renderTree());
            });

            expect(screen.getByText('Heat Results')).toBeInTheDocument();
            expect(screen.getByText('· 213 mph')).toBeInTheDocument();
        });
    });

    describe('naming this screen (#495)', () => {
        const renderTree = () => (
            <MemoryRouter initialEntries={['/race/1/observation']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );

        it('shows a small badge naming the screen on its first payload, not the flash', async () => {
            setupMocks({
                displayAssignment: { name: 'Plucky Puffin', identifySeq: 3, assigned: false, view: 'STANDINGS', cycleSeconds: 10 },
            });

            render(renderTree());

            await waitFor(() => {
                expect(screen.getByTestId('identify-connect-badge')).toHaveTextContent('Plucky Puffin');
            });
            expect(screen.queryByTestId('identify-flash')).not.toBeInTheDocument();
        });

        it('flashes the name across the screen when identifySeq rises after the opening payload', async () => {
            let displayAssignment: any = {
                name: 'Plucky Puffin',
                identifySeq: 3,
                assigned: false,
                view: 'STANDINGS',
                cycleSeconds: 10,
            };
            (useQuery as any).mockReturnValue([{ data: mockRacersData, fetching: false, error: null }]);
            (useSubscription as any).mockImplementation(({ query }: { query: any }) => {
                if (query === LeaderboardSubscription) return [{ data: { leaderboard: [] } }];
                if (query === OnDeckSubscription) return [{ data: { onDeck: [] } }];
                if (query === CurrentlyRacingSubscription) return [{ data: { currentlyRacing: null } }];
                if (query === TimingStatsSubscription) return [{ data: { timingStats: null } }];
                if (query === ActiveFreeRaceHeatSubscription) return [{ data: { activeFreeRaceHeat: null } }];
                if (query === TIMER_STATUS_SUBSCRIPTION) return [{ data: { timerStatus: { status: { activeHeatId: null } } } }];
                if (query === DisplayAssignmentSubscription) return [{ data: { displayAssignment } }];
                return [{ data: null }];
            });

            const { rerender } = render(renderTree());
            await waitFor(() => {
                expect(screen.getByTestId('identify-connect-badge')).toBeInTheDocument();
            });
            expect(screen.queryByTestId('identify-flash')).not.toBeInTheDocument();

            // The operator presses Identify: the seq this display already
            // holds rises.
            displayAssignment = { ...displayAssignment, identifySeq: 4 };
            act(() => {
                rerender(renderTree());
            });

            expect(screen.getByTestId('identify-flash')).toHaveTextContent('Plucky Puffin');
        });

        it('ignores the seq a reconnect arrives holding — must not flash on a wifi hiccup', async () => {
            // A fresh mount with no prior `seen` gets the connect badge for
            // whatever seq it opens with, never the full-screen flash — the
            // same `seen === null` rule `resultsOverlay.ts` uses.
            setupMocks({
                displayAssignment: { name: 'Plucky Puffin', identifySeq: 7, assigned: false, view: 'STANDINGS', cycleSeconds: 10 },
            });

            render(renderTree());

            await waitFor(() => {
                expect(screen.getByTestId('identify-connect-badge')).toBeInTheDocument();
            });
            expect(screen.queryByTestId('identify-flash')).not.toBeInTheDocument();
        });

        it('shows nothing when this display has not been told a name yet', async () => {
            setupMocks({ displayAssignment: null });

            render(renderTree());

            await waitFor(() => {
                expect(screen.getByText('Now Racing')).toBeInTheDocument();
            });
            expect(screen.queryByTestId('identify-connect-badge')).not.toBeInTheDocument();
            expect(screen.queryByTestId('identify-flash')).not.toBeInTheDocument();
        });

        // #1071 — the break branch used to omit `IdentifyPresence` entirely,
        // so Identify silently did nothing while a break was up.
        it('flashes the name during a break, with the overlay still up underneath it (#1071)', () => {
            let displayAssignment: any = {
                name: 'Plucky Puffin',
                identifySeq: 3,
                assigned: false,
                view: 'STANDINGS',
                cycleSeconds: 10,
            };
            const raceData = {
                race: {
                    ...mockRacersData.race,
                    intermission: {
                        active: true,
                        remainingSeconds: 120,
                        paused: false,
                        label: 'Snack break',
                        endsAt: new Date(Date.now() + 120_000).toISOString(),
                    },
                },
            };
            (useQuery as any).mockReturnValue([{ data: raceData, fetching: false, error: null }]);
            (useSubscription as any).mockImplementation(({ query }: { query: any }) => {
                if (query === LeaderboardSubscription) return [{ data: { leaderboard: [] } }];
                if (query === OnDeckSubscription) return [{ data: { onDeck: [] } }];
                if (query === CurrentlyRacingSubscription) return [{ data: { currentlyRacing: null } }];
                if (query === TimingStatsSubscription) return [{ data: { timingStats: null } }];
                if (query === ActiveFreeRaceHeatSubscription) return [{ data: { activeFreeRaceHeat: null } }];
                if (query === TIMER_STATUS_SUBSCRIPTION) return [{ data: { timerStatus: { status: { activeHeatId: null } } } }];
                if (query === DisplayAssignmentSubscription) return [{ data: { displayAssignment } }];
                return [{ data: null }];
            });

            const { rerender } = render(renderTree());
            expect(screen.getByTestId('intermission-overlay')).toBeInTheDocument();
            expect(screen.getByTestId('identify-connect-badge')).toBeInTheDocument();
            expect(screen.queryByTestId('identify-flash')).not.toBeInTheDocument();

            // The operator presses Identify while the break is still
            // counting down — exactly the moment #1071's report says this is
            // reached for.
            displayAssignment = { ...displayAssignment, identifySeq: 4 };
            act(() => {
                rerender(renderTree());
            });

            expect(screen.getByTestId('identify-flash')).toHaveTextContent('Plucky Puffin');
            // The break is still what the room sees underneath the flash.
            expect(screen.getByTestId('intermission-overlay')).toBeInTheDocument();
        });

        // The seam a unit test of `observeIdentify` alone cannot catch (#1071):
        // the bug is in what the page does with the component's lifecycle
        // across a break starting and ending, not in the pure rule itself.
        it('does not read the end of a break as a fresh connection — seen survives it (#1071, #1072)', () => {
            let displayAssignment: any = {
                name: 'Plucky Puffin',
                identifySeq: 3,
                assigned: false,
                view: 'STANDINGS',
                cycleSeconds: 10,
            };
            let raceData: any = {
                race: {
                    ...mockRacersData.race,
                    intermission: {
                        active: true,
                        remainingSeconds: 120,
                        paused: false,
                        label: 'Snack break',
                        endsAt: new Date(Date.now() + 120_000).toISOString(),
                    },
                },
            };
            (useQuery as any).mockImplementation(() => [{ data: raceData, fetching: false, error: null }]);
            (useSubscription as any).mockImplementation(({ query }: { query: any }) => {
                if (query === LeaderboardSubscription) return [{ data: { leaderboard: [] } }];
                if (query === OnDeckSubscription) return [{ data: { onDeck: [] } }];
                if (query === CurrentlyRacingSubscription) return [{ data: { currentlyRacing: null } }];
                if (query === TimingStatsSubscription) return [{ data: { timingStats: null } }];
                if (query === ActiveFreeRaceHeatSubscription) return [{ data: { activeFreeRaceHeat: null } }];
                if (query === TIMER_STATUS_SUBSCRIPTION) return [{ data: { timerStatus: { status: { activeHeatId: null } } } }];
                if (query === DisplayAssignmentSubscription) return [{ data: { displayAssignment } }];
                return [{ data: null }];
            });

            vi.useFakeTimers();
            const { rerender } = render(renderTree());
            expect(screen.getByTestId('identify-connect-badge')).toBeInTheDocument();

            // Let the opening connect badge fade, so the only badge left to
            // explain, if one shows up, is a genuinely new one.
            act(() => {
                vi.advanceTimersByTime(4000);
            });
            expect(screen.queryByTestId('identify-connect-badge')).not.toBeInTheDocument();

            // Identify, mid-break: the flash fires.
            displayAssignment = { ...displayAssignment, identifySeq: 4 };
            act(() => {
                rerender(renderTree());
            });
            expect(screen.getByTestId('identify-flash')).toHaveTextContent('Plucky Puffin');

            // The break ends. The payload's `identifySeq` (4) has not moved —
            // nothing new happened — so this must not be read as a fresh
            // connection just because the view underneath changed.
            raceData = {
                race: {
                    ...mockRacersData.race,
                    intermission: { active: false, remainingSeconds: 0, paused: false, label: null, endsAt: null },
                },
            };
            act(() => {
                rerender(renderTree());
            });

            expect(screen.getByText('Now Racing')).toBeInTheDocument();
            expect(screen.queryByTestId('identify-connect-badge')).not.toBeInTheDocument();

            vi.useRealTimers();
        });
    });

    describe('spectator mode (#1182)', () => {
        // A phone that reached this page by scanning the wall's QR code
        // (`qrCode.ts`'s `?spectator=1`) must not register as a display.
        // The real urql client never delivers data on a subscription while
        // `pause` is true — that is what actually keeps the phone out of
        // the operator's Displays list — so this mock has to honour `pause`
        // too, or the test would pass regardless of whether the page ever
        // paused anything.
        const setupMocksHonoringPause = (displayAssignment: any) => {
            (useQuery as any).mockReturnValue([{ data: mockRacersData, fetching: false, error: null }]);
            (useSubscription as any).mockImplementation(({ query, pause }: { query: any; pause?: boolean }) => {
                if (query === LeaderboardSubscription) return [{ data: { leaderboard: [] } }];
                if (query === OnDeckSubscription) return [{ data: { onDeck: [] } }];
                if (query === CurrentlyRacingSubscription) return [{ data: { currentlyRacing: null } }];
                if (query === TimingStatsSubscription) return [{ data: { timingStats: null } }];
                if (query === ActiveFreeRaceHeatSubscription) return [{ data: { activeFreeRaceHeat: null } }];
                if (query === TIMER_STATUS_SUBSCRIPTION) return [{ data: { timerStatus: { status: { activeHeatId: null } } } }];
                if (query === DisplayAssignmentSubscription) {
                    return [{ data: pause ? undefined : { displayAssignment } }];
                }
                return [{ data: null }];
            });
        };

        const renderTree = (search = '') => (
            <MemoryRouter initialEntries={[`/race/1/observation${search}`]}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );

        it('marks the page as a spectator and never registers as a display', async () => {
            setupMocksHonoringPause({
                name: 'Plucky Puffin',
                identifySeq: 3,
                assigned: false,
                view: 'STANDINGS',
                cycleSeconds: 10,
            });

            render(renderTree('?spectator=1'));

            await waitFor(() => {
                expect(screen.getByText('Now Racing')).toBeInTheDocument();
            });

            expect(document.querySelector('[data-spectator="true"]')).toBeInTheDocument();
            // The subscription was paused, so this tab never received a name
            // to show — no connect badge, no flash, exactly as an unassigned
            // display that never connected would look.
            expect(screen.queryByTestId('identify-connect-badge')).not.toBeInTheDocument();
            expect(screen.queryByTestId('identify-flash')).not.toBeInTheDocument();
        });

        it('registers normally, with no spectator marker, when opened with no flag', async () => {
            setupMocksHonoringPause({
                name: 'Plucky Puffin',
                identifySeq: 3,
                assigned: false,
                view: 'STANDINGS',
                cycleSeconds: 10,
            });

            render(renderTree());

            await waitFor(() => {
                expect(screen.getByTestId('identify-connect-badge')).toHaveTextContent('Plucky Puffin');
            });
            expect(document.querySelector('[data-spectator="true"]')).not.toBeInTheDocument();
        });
    });

    describe('an assignment change during a break (#1072)', () => {
        const renderTreeWithCeremony = () => (
            <MemoryRouter initialEntries={['/race/1/observation']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                    <Route path="/race/:raceId/awards/present" element={<div>ceremony route</div>} />
                </Routes>
            </MemoryRouter>
        );

        it('does not carry out a newly assigned view until the break ends', () => {
            let displayAssignment: any = {
                name: 'Plucky Puffin',
                identifySeq: 0,
                assigned: true,
                view: 'STANDINGS',
                cycleSeconds: 10,
            };
            let raceData: any = {
                race: {
                    ...mockRacersData.race,
                    intermission: {
                        active: true,
                        remainingSeconds: 120,
                        paused: false,
                        label: 'Snack break',
                        endsAt: new Date(Date.now() + 120_000).toISOString(),
                    },
                },
            };
            (useQuery as any).mockImplementation(() => [{ data: raceData, fetching: false, error: null }]);
            (useSubscription as any).mockImplementation(({ query }: { query: any }) => {
                if (query === LeaderboardSubscription) return [{ data: { leaderboard: [] } }];
                if (query === OnDeckSubscription) return [{ data: { onDeck: [] } }];
                if (query === CurrentlyRacingSubscription) return [{ data: { currentlyRacing: null } }];
                if (query === TimingStatsSubscription) return [{ data: { timingStats: null } }];
                if (query === ActiveFreeRaceHeatSubscription) return [{ data: { activeFreeRaceHeat: null } }];
                if (query === TIMER_STATUS_SUBSCRIPTION) return [{ data: { timerStatus: { status: { activeHeatId: null } } } }];
                if (query === DisplayAssignmentSubscription) return [{ data: { displayAssignment } }];
                return [{ data: null }];
            });

            const { rerender } = render(renderTreeWithCeremony());
            expect(screen.getByTestId('intermission-overlay')).toBeInTheDocument();

            // The operator applies the Awards preset while the break is
            // still counting down — #1072's own report.
            displayAssignment = { ...displayAssignment, view: 'AWARDS' };
            act(() => {
                rerender(renderTreeWithCeremony());
            });

            // The break must still be up — a scene applied mid-break is not
            // itself an event the break yields to (#592).
            expect(screen.getByTestId('intermission-overlay')).toBeInTheDocument();
            expect(screen.queryByText('ceremony route')).not.toBeInTheDocument();

            // The break ends: only now is the assignment carried out.
            raceData = {
                race: {
                    ...mockRacersData.race,
                    intermission: { active: false, remainingSeconds: 0, paused: false, label: null, endsAt: null },
                },
            };
            act(() => {
                rerender(renderTreeWithCeremony());
            });

            expect(screen.getByText('ceremony route')).toBeInTheDocument();
        });
    });

    describe('the Display theme, pushed live (#586)', () => {
        const renderTree = () => (
            <MemoryRouter initialEntries={['/race/1/observation']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );

        it('re-applies the theme when a later displayAssignment payload carries a new one, with no reload', async () => {
            let displayAssignment: any = {
                name: 'Plucky Puffin',
                identifySeq: 0,
                assigned: false,
                view: 'STANDINGS',
                cycleSeconds: 10,
                displayThemeSetting: 'old-glory',
            };
            (useQuery as any).mockReturnValue([{ data: mockRacersData, fetching: false, error: null }]);
            (useSubscription as any).mockImplementation(({ query }: { query: any }) => {
                if (query === LeaderboardSubscription) return [{ data: { leaderboard: [] } }];
                if (query === OnDeckSubscription) return [{ data: { onDeck: [] } }];
                if (query === CurrentlyRacingSubscription) return [{ data: { currentlyRacing: null } }];
                if (query === TimingStatsSubscription) return [{ data: { timingStats: null } }];
                if (query === ActiveFreeRaceHeatSubscription) return [{ data: { activeFreeRaceHeat: null } }];
                if (query === TIMER_STATUS_SUBSCRIPTION) return [{ data: { timerStatus: { status: { activeHeatId: null } } } }];
                if (query === DisplayAssignmentSubscription) return [{ data: { displayAssignment } }];
                return [{ data: null }];
            });

            const { rerender } = render(renderTree());
            await waitFor(() => {
                expect(document.querySelector('.container')).toHaveAttribute('data-theme', 'old-glory');
            });

            // The operator changes the Display theme in System Settings — no
            // reload, just the next payload on the subscription this screen
            // already holds open.
            displayAssignment = { ...displayAssignment, displayThemeSetting: 'newsprint' };
            act(() => {
                rerender(renderTree());
            });

            expect(document.querySelector('.container')).toHaveAttribute('data-theme', 'newsprint');
        });
    });

    describe('intermission overlay (#592)', () => {
        const withIntermission = (intermission: any) => ({
            race: { ...mockRacersData.race, intermission },
        });

        it('takes over the screen while a break is active', async () => {
            setupMocks({}, withIntermission({
                active: true,
                remainingSeconds: 272,
                paused: false,
                label: 'Snack break',
                endsAt: new Date(Date.now() + 272_000).toISOString(),
            }));

            render(
                <MemoryRouter initialEntries={['/race/1/observation']}>
                    <Routes>
                        <Route path="/race/:raceId/observation" element={<Observation />} />
                    </Routes>
                </MemoryRouter>
            );

            await waitFor(() => {
                expect(screen.getByTestId('intermission-overlay')).toBeInTheDocument();
            });
            expect(screen.getByTestId('intermission-label')).toHaveTextContent('Snack break');
            // The ordinary Now Racing / On Deck cards must not render
            // underneath the break screen.
            expect(screen.queryByText('Now Racing')).toBeNull();
        });

        it('shows the ordinary page once nothing is active', async () => {
            setupMocks({}, withIntermission({
                active: false,
                remainingSeconds: 0,
                paused: false,
                label: null,
                endsAt: null,
            }));

            render(
                <MemoryRouter initialEntries={['/race/1/observation']}>
                    <Routes>
                        <Route path="/race/:raceId/observation" element={<Observation />} />
                    </Routes>
                </MemoryRouter>
            );

            await waitFor(() => {
                expect(screen.getByText('Now Racing')).toBeInTheDocument();
            });
            expect(screen.queryByTestId('intermission-overlay')).toBeNull();
        });

        it('falls back to the ordinary page once a locally-ticked countdown has run out', async () => {
            // No new event arrived to say the break ended — the payload is
            // stale — but the deadline (a few seconds ago) has passed, and
            // isLiveActive is what catches that without a server round trip.
            setupMocks({}, withIntermission({
                active: true,
                remainingSeconds: 5,
                paused: false,
                label: 'Snack break',
                endsAt: new Date(Date.now() - 5_000).toISOString(),
            }));

            render(
                <MemoryRouter initialEntries={['/race/1/observation']}>
                    <Routes>
                        <Route path="/race/:raceId/observation" element={<Observation />} />
                    </Routes>
                </MemoryRouter>
            );

            await waitFor(() => {
                expect(screen.getByText('Now Racing')).toBeInTheDocument();
            });
            expect(screen.queryByTestId('intermission-overlay')).toBeNull();
        });
    });

    describe('standings only (#663)', () => {
        const renderTree = () => (
            <MemoryRouter initialEntries={['/race/1/observation']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );

        it('hides Now Racing and On Deck, and shows the leaderboard full-screen', async () => {
            setupMocks({
                displayAssignment: {
                    name: 'Plucky Puffin',
                    identifySeq: 0,
                    assigned: true,
                    view: 'STANDINGS_ONLY',
                    cycleSeconds: 10,
                    scrollBehavior: 'PAGING',
                },
                leaderboard: [{ racerId: 1, score: 3.2, heatsCompleted: 2, rank: 1 }],
                currentlyRacing: {
                    id: 2,
                    roundNumber: 1,
                    heatNumber: 2,
                    lanes: [{ lane: 1, racerId: 2, placeholderSlot: null }],
                },
                onDeck: [
                    {
                        id: 3,
                        roundNumber: 1,
                        heatNumber: 3,
                        lanes: [{ lane: 1, racerId: 3, placeholderSlot: null }],
                    },
                ],
            });

            render(renderTree());

            await waitFor(() => {
                expect(screen.getByTestId('standings-only-view')).toBeInTheDocument();
            });
            expect(screen.queryByText('Now Racing')).not.toBeInTheDocument();
            expect(screen.queryByText('On Deck')).not.toBeInTheDocument();
            expect(screen.getByText('Speedy McQueen')).toBeInTheDocument();
        });

        it('hides the app chrome, the same as projector mode and the slideshow', async () => {
            setupMocks({
                displayAssignment: {
                    name: 'Plucky Puffin',
                    identifySeq: 0,
                    assigned: true,
                    view: 'STANDINGS_ONLY',
                    cycleSeconds: 10,
                    scrollBehavior: 'PAGING',
                },
            });

            render(renderTree());

            await waitFor(() => {
                expect(screen.getByTestId('standings-only-view')).toBeInTheDocument();
            });
            expect(document.querySelector('.container.projector-mode')).toBeInTheDocument();
        });

        it('carries the operator’s chosen scroll behavior through to the view', async () => {
            setupMocks({
                displayAssignment: {
                    name: 'Plucky Puffin',
                    identifySeq: 0,
                    assigned: true,
                    view: 'STANDINGS_ONLY',
                    cycleSeconds: 10,
                    scrollBehavior: 'SMOOTH',
                },
                leaderboard: Array.from({ length: 30 }, (_, i) => ({
                    racerId: i + 1,
                    score: 3 + i,
                    heatsCompleted: 1,
                    rank: i + 1,
                })),
            });

            render(renderTree());

            await waitFor(() => {
                expect(screen.getByTestId('standings-only-view')).toBeInTheDocument();
            });
            // Smooth scrolling has nothing to page through, so it never shows
            // a page indicator — paging's own control.
            expect(screen.queryByTestId('standings-only-page-indicator')).not.toBeInTheDocument();
        });

        it('yields to an intermission (#592) — a break is a fact about the race, not the assigned view', async () => {
            // Same rule the standard, slideshow and projector modes already
            // follow: an operator calling a break must reach every screen
            // regardless of what it was showing, including one dedicated
            // entirely to the leaderboard.
            setupMocks(
                {
                    displayAssignment: {
                        name: 'Plucky Puffin',
                        identifySeq: 0,
                        assigned: true,
                        view: 'STANDINGS_ONLY',
                        cycleSeconds: 10,
                        scrollBehavior: 'PAGING',
                    },
                },
                {
                    race: {
                        ...mockRacersData.race,
                        intermission: {
                            active: true,
                            remainingSeconds: 120,
                            paused: false,
                            label: 'Snack break',
                            endsAt: new Date(Date.now() + 120_000).toISOString(),
                        },
                    },
                },
            );

            render(renderTree());

            await waitFor(() => {
                expect(screen.getByTestId('intermission-overlay')).toBeInTheDocument();
            });
            expect(screen.queryByTestId('standings-only-view')).not.toBeInTheDocument();
        });
    });

    describe('check-in progress (#612)', () => {
        const renderTree = () => (
            <MemoryRouter initialEntries={['/race/1/observation']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );

        const checkinRacersData = {
            race: {
                id: 1,
                racers: [
                    { id: 1, firstName: 'Speedy', lastName: 'McQueen', carNumber: 95, racerImageUrl: null, racingGroupId: 1, carPassedInspection: true },
                    { id: 2, firstName: 'Doc', lastName: 'Hudson', carNumber: 51, racerImageUrl: null, racingGroupId: 1, carPassedInspection: false },
                ],
                racingGroups: [{ id: 1, name: 'Wolves', color: '#f00', division: null }],
            },
        };

        it('hides Now Racing and On Deck, and shows check-in progress by racing group', async () => {
            setupMocks(
                {
                    displayAssignment: {
                        name: 'Plucky Puffin',
                        identifySeq: 0,
                        assigned: true,
                        view: 'CHECKIN',
                        cycleSeconds: 10,
                        scrollBehavior: 'PAGING',
                        showCheckedIn: true,
                    },
                    currentlyRacing: {
                        id: 2,
                        roundNumber: 1,
                        heatNumber: 2,
                        lanes: [{ lane: 1, racerId: 2, placeholderSlot: null }],
                    },
                },
                checkinRacersData,
            );

            render(renderTree());

            await waitFor(() => {
                expect(screen.getByTestId('checkin-view')).toBeInTheDocument();
            });
            expect(screen.queryByText('Now Racing')).not.toBeInTheDocument();
            expect(screen.queryByText('On Deck')).not.toBeInTheDocument();
            expect(screen.getByText('1 of 2 checked in')).toBeInTheDocument();
            expect(screen.getByTestId('checkin-group-1')).toHaveTextContent('Doc Hudson');
        });

        it('hides the app chrome, the same as projector mode and the slideshow', async () => {
            setupMocks(
                {
                    displayAssignment: {
                        name: 'Plucky Puffin',
                        identifySeq: 0,
                        assigned: true,
                        view: 'CHECKIN',
                        cycleSeconds: 10,
                        scrollBehavior: 'PAGING',
                        showCheckedIn: true,
                    },
                },
                checkinRacersData,
            );

            render(renderTree());

            await waitFor(() => {
                expect(screen.getByTestId('checkin-view')).toBeInTheDocument();
            });
            expect(document.querySelector('.container.projector-mode')).toBeInTheDocument();
        });

        it('drops already-checked-in racers when the operator sets pending-only', async () => {
            setupMocks(
                {
                    displayAssignment: {
                        name: 'Plucky Puffin',
                        identifySeq: 0,
                        assigned: true,
                        view: 'CHECKIN',
                        cycleSeconds: 10,
                        scrollBehavior: 'PAGING',
                        showCheckedIn: false,
                    },
                },
                checkinRacersData,
            );

            render(renderTree());

            await waitFor(() => {
                expect(screen.getByTestId('checkin-view')).toBeInTheDocument();
            });
            const wolves = screen.getByTestId('checkin-group-1');
            expect(wolves).not.toHaveTextContent('Speedy McQueen');
            expect(wolves).toHaveTextContent('Doc Hudson');
        });

        it('says racing is underway once a heat has been recorded, without hiding the roster', async () => {
            setupMocks(
                {
                    displayAssignment: {
                        name: 'Plucky Puffin',
                        identifySeq: 0,
                        assigned: true,
                        view: 'CHECKIN',
                        cycleSeconds: 10,
                        scrollBehavior: 'PAGING',
                        showCheckedIn: true,
                    },
                    timingStats: {
                        heatId: 1,
                        roundName: 'All Pack',
                        heatNumber: 1,
                        globalHeatNumber: null,
                        recordedAt: new Date().toISOString(),
                        lanes: [{ laneNumber: 1, place: 1, racerName: 'Speedy McQueen', time: 3.2 }],
                    },
                },
                checkinRacersData,
            );

            render(renderTree());

            await waitFor(() => {
                expect(screen.getByTestId('checkin-racing-underway')).toBeInTheDocument();
            });
            expect(screen.getByTestId('checkin-view')).toBeInTheDocument();
            expect(screen.getByTestId('checkin-group-1')).toHaveTextContent('Doc Hudson');
        });

        it('yields to an intermission (#592) — a break is a fact about the race, not the assigned view', async () => {
            setupMocks(
                {
                    displayAssignment: {
                        name: 'Plucky Puffin',
                        identifySeq: 0,
                        assigned: true,
                        view: 'CHECKIN',
                        cycleSeconds: 10,
                        scrollBehavior: 'PAGING',
                        showCheckedIn: true,
                    },
                },
                {
                    race: {
                        ...checkinRacersData.race,
                        intermission: {
                            active: true,
                            remainingSeconds: 120,
                            paused: false,
                            label: 'Snack break',
                            endsAt: new Date(Date.now() + 120_000).toISOString(),
                        },
                    },
                },
            );

            render(renderTree());

            await waitFor(() => {
                expect(screen.getByTestId('intermission-overlay')).toBeInTheDocument();
            });
            expect(screen.queryByTestId('checkin-view')).not.toBeInTheDocument();
        });
    });

    describe('broadcast overlay (#616)', () => {
        const renderTree = () => (
            <MemoryRouter initialEntries={['/race/1/observation']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );

        const overlayAssignment = (overrides: Record<string, unknown> = {}) => ({
            name: 'Plucky Puffin',
            identifySeq: 0,
            assigned: true,
            view: 'OVERLAY',
            cycleSeconds: 10,
            scrollBehavior: 'PAGING',
            showCheckedIn: true,
            qrTarget: 'STANDINGS',
            showStandingsTicker: true,
            ...overrides,
        });

        it('renders the lower-third bar with the current heat and hides Now Racing / On Deck', async () => {
            setupMocks({
                displayAssignment: overlayAssignment(),
                currentlyRacing: {
                    id: 2, roundNumber: 1, heatNumber: 2,
                    lanes: [{ lane: 1, racerId: 2, placeholderSlot: null }],
                },
            });

            render(renderTree());

            await waitFor(() => {
                expect(screen.getByTestId('overlay-view')).toBeInTheDocument();
            });
            expect(screen.getByTestId('overlay-lower-third')).toHaveTextContent('Round 1, Heat 2');
            expect(screen.getByTestId('overlay-lower-third')).toHaveTextContent('Doc Hudson');
            expect(screen.queryByText('Now Racing')).not.toBeInTheDocument();
            expect(screen.queryByText('On Deck')).not.toBeInTheDocument();
        });

        it('hides the app chrome and paints no background of its own, the same as every other full-screen view', async () => {
            setupMocks({ displayAssignment: overlayAssignment() });

            render(renderTree());

            await waitFor(() => {
                expect(screen.getByTestId('overlay-view')).toBeInTheDocument();
            });
            const root = document.querySelector('.container.projector-mode') as HTMLElement;
            expect(root).toBeInTheDocument();
            // The one deliberate departure from every sibling view: no
            // `--display-bg-color`, so a camera feed composited underneath
            // this in OBS shows through.
            expect(root.style.backgroundColor).toBe('transparent');
        });

        it('says "Between heats" when nothing is armed, rather than an empty bar', async () => {
            setupMocks({ displayAssignment: overlayAssignment() });

            render(renderTree());

            await waitFor(() => {
                expect(screen.getByTestId('overlay-lower-third')).toHaveTextContent('Between heats');
            });
        });

        it('shows the compact standings ticker by default', async () => {
            setupMocks({
                displayAssignment: overlayAssignment(),
                leaderboard: [
                    { racerId: 1, score: 3.501, heatsCompleted: 2, rank: 1 },
                    { racerId: 2, score: 3.9, heatsCompleted: 2, rank: 2 },
                ],
            });

            render(renderTree());

            await waitFor(() => {
                expect(screen.getByTestId('overlay-standings-ticker')).toBeInTheDocument();
            });
            expect(screen.getByTestId('overlay-standings-ticker')).toHaveTextContent('Speedy McQueen');
        });

        it('hides the standings ticker once the operator turns it off', async () => {
            setupMocks({
                displayAssignment: overlayAssignment({ showStandingsTicker: false }),
                leaderboard: [{ racerId: 1, score: 3.5, heatsCompleted: 1, rank: 1 }],
            });

            render(renderTree());

            await waitFor(() => {
                expect(screen.getByTestId('overlay-view')).toBeInTheDocument();
            });
            expect(screen.queryByTestId('overlay-standings-ticker')).not.toBeInTheDocument();
        });

        it('yields to an intermission (#592) — a break is a fact about the race, not the assigned view', async () => {
            setupMocks(
                { displayAssignment: overlayAssignment() },
                {
                    race: {
                        ...mockRacersData.race,
                        intermission: {
                            active: true,
                            remainingSeconds: 60,
                            paused: false,
                            label: 'Snack break',
                            endsAt: new Date(Date.now() + 60_000).toISOString(),
                        },
                    },
                },
            );

            render(renderTree());

            await waitFor(() => {
                expect(screen.getByTestId('intermission-overlay')).toBeInTheDocument();
            });
            expect(screen.queryByTestId('overlay-view')).not.toBeInTheDocument();
        });

        it('reveals a finish banner for a heat that completes after load, and lets it go after it lingers', async () => {
            let timingStats: any = {
                heatId: 1,
                recordedAt: '2026-01-01T00:00:00Z',
                roundName: 'Round 1',
                heatNumber: 1,
                lanes: [
                    { laneNumber: 1, racerName: 'Speedy McQueen', carName: '95', time: 3.5, place: 1 },
                ],
            };

            (useQuery as any).mockReturnValue([{ data: mockRacersData, fetching: false, error: null }]);
            (useSubscription as any).mockImplementation(({ query }: { query: any }) => {
                if (query === LeaderboardSubscription) return [{ data: { leaderboard: [] } }];
                if (query === OnDeckSubscription) return [{ data: { onDeck: [] } }];
                if (query === CurrentlyRacingSubscription) return [{ data: { currentlyRacing: null } }];
                if (query === TimingStatsSubscription) return [{ data: { timingStats } }];
                if (query === ActiveFreeRaceHeatSubscription) return [{ data: { activeFreeRaceHeat: null } }];
                if (query === TIMER_STATUS_SUBSCRIPTION) return [{ data: { timerStatus: { status: { activeHeatId: null } } } }];
                if (query === DisplayAssignmentSubscription) return [{ data: { displayAssignment: overlayAssignment() } }];
                return [{ data: null }];
            });

            vi.useFakeTimers();

            const { rerender } = render(renderTree());

            // The opening payload is history, not news (#335) — no banner yet.
            expect(screen.queryByTestId('overlay-finish-banner')).not.toBeInTheDocument();

            // Heat 2 finishes.
            timingStats = { ...timingStats, heatId: 2, recordedAt: '2026-01-01T00:05:00Z' };
            act(() => {
                rerender(renderTree());
            });

            expect(screen.getByTestId('overlay-finish-banner')).toBeInTheDocument();
            expect(screen.getByTestId('overlay-finish-banner')).toHaveTextContent('Speedy McQueen');

            // Under the 10-second linger, still up.
            act(() => {
                vi.advanceTimersByTime(9000);
            });
            expect(screen.getByTestId('overlay-finish-banner')).toBeInTheDocument();

            // Past it, gone.
            act(() => {
                vi.advanceTimersByTime(2000);
            });
            expect(screen.queryByTestId('overlay-finish-banner')).not.toBeInTheDocument();

            vi.useRealTimers();
        });
    });

    // #869 — the screen used to end an event with two "No heat scheduled"
    // panels and a leaderboard headed by whoever led the qualifying rounds,
    // not the champion.
    describe('race finished (#869)', () => {
        const finishedRacersData = {
            race: {
                id: 1,
                racers: [
                    { id: 1, firstName: 'Dot', lastName: 'Power', carNumber: 103, racerImageUrl: null },
                    { id: 2, firstName: 'Uma', lastName: 'Spark', carNumber: 104, racerImageUrl: null },
                ],
                heats: [
                    { id: 1, recordedAt: '2026-03-14T09:30:00Z' },
                    { id: 2, recordedAt: '2026-03-14T09:40:00Z' },
                ],
                rounds: [{ id: 10, name: null, roundNumber: 1, advancementSource: null }],
            },
        };

        it('replaces the Now Racing / On Deck panels with a finished takeover once every heat has run', () => {
            setupMocks({}, finishedRacersData);

            render(
                <MemoryRouter initialEntries={['/race/1/observation']}>
                    <Routes>
                        <Route path="/race/:raceId/observation" element={<Observation />} />
                    </Routes>
                </MemoryRouter>
            );

            expect(screen.getByTestId('race-finished-overlay')).toBeInTheDocument();
            expect(screen.getByText('Race complete!')).toBeInTheDocument();
            expect(screen.queryByText('Now Racing')).not.toBeInTheDocument();
        });

        it("shows the championship round's own placings when there is a raced one", () => {
            const withChampionship = {
                race: {
                    ...finishedRacersData.race,
                    rounds: [
                        { id: 10, name: null, roundNumber: 1, advancementSource: null },
                        { id: 20, name: 'Grand Finals', roundNumber: 2, advancementSource: 'ALL' },
                    ],
                    // The same `useQuery` mock answers both the initial-data
                    // call and the championship round's own query, so this
                    // is what `finalRoundData?.race?.leaderboard` reads.
                    leaderboard: [
                        { racerId: 2, rank: 1, score: 3.0, heatsCompleted: 1 },
                        { racerId: 1, rank: 2, score: 3.2, heatsCompleted: 1 },
                    ],
                },
            };
            setupMocks({}, withChampionship);

            render(
                <MemoryRouter initialEntries={['/race/1/observation']}>
                    <Routes>
                        <Route path="/race/:raceId/observation" element={<Observation />} />
                    </Routes>
                </MemoryRouter>
            );

            expect(screen.getByText('Grand Finals results')).toBeInTheDocument();
            expect(screen.getByText('Uma Spark')).toBeInTheDocument();
        });

        it('does not show the takeover while something is still on deck', () => {
            setupMocks(
                { onDeck: [{ id: 3, roundNumber: 1, heatNumber: 3, lanes: [] }] },
                finishedRacersData,
            );

            render(
                <MemoryRouter initialEntries={['/race/1/observation']}>
                    <Routes>
                        <Route path="/race/:raceId/observation" element={<Observation />} />
                    </Routes>
                </MemoryRouter>
            );

            expect(screen.queryByTestId('race-finished-overlay')).not.toBeInTheDocument();
        });

        it('does not show the takeover before racing has started', () => {
            // No heats at all — the pre-race state, which already showed
            // "No heat scheduled" correctly and is not what #869 is about.
            setupMocks({}, mockRacersData);

            render(
                <MemoryRouter initialEntries={['/race/1/observation']}>
                    <Routes>
                        <Route path="/race/:raceId/observation" element={<Observation />} />
                    </Routes>
                </MemoryRouter>
            );

            expect(screen.queryByTestId('race-finished-overlay')).not.toBeInTheDocument();
            expect(screen.getByText('Now Racing')).toBeInTheDocument();
        });

        // #1020: a race whose only round is an elimination round has no
        // championship round at all, and the prelim-scoped `leaderboard`
        // subscription never carries anything for one by design
        // (`services/scoring._scoring_heats` excludes elimination heats) —
        // so the room used to see "Race complete!" over a blank screen, the
        // one thing an elimination race exists to produce. This mirrors the
        // "shows the championship round's own placings" test above, reusing
        // the same `useQuery` mock quirk (every call returns the identical
        // mocked `race`, so `race.leaderboard` backs whichever round-scoped
        // query is actually in play).
        it("falls back to the elimination round's own standings when the race has no championship round", () => {
            const eliminationOnlyFinished = {
                race: {
                    ...finishedRacersData.race,
                    rounds: [
                        {
                            id: 30,
                            name: 'Elimination Round',
                            roundNumber: 1,
                            advancementSource: null,
                            schedulingStrategy: 'ELIMINATION',
                        },
                    ],
                    // Losses, not a time — Uma (2) survives longer than Dot (4).
                    leaderboard: [
                        { racerId: 2, rank: 1, score: 2, heatsCompleted: 5 },
                        { racerId: 1, rank: 2, score: 4, heatsCompleted: 6 },
                    ],
                },
            };
            setupMocks({}, eliminationOnlyFinished);

            render(
                <MemoryRouter initialEntries={['/race/1/observation']}>
                    <Routes>
                        <Route path="/race/:raceId/observation" element={<Observation />} />
                    </Routes>
                </MemoryRouter>
            );

            expect(screen.getByTestId('race-finished-overlay')).toBeInTheDocument();
            expect(screen.getByText('Elimination Round results')).toBeInTheDocument();
            const winnerRow = screen.getByText('Uma Spark').closest('div[style*="align-items: center"]');
            expect(winnerRow).not.toBeNull();
            // The score column reads losses, not a time — "2", not "2.000s".
            expect(within(winnerRow as HTMLElement).getByText('2')).toBeInTheDocument();
            expect(within(winnerRow as HTMLElement).getByText('Losses')).toBeInTheDocument();
            expect(screen.getAllByText('Losses')).toHaveLength(2);
            expect(screen.queryByText(/\d\.\d{3}s/)).toBeNull();
        });
    });

    // The phone tier (#1144): a parent's phone, scanning the Displays
    // panel's own QR code, rather than a wall display or a propped-up
    // tablet — `density.phoneTier`, read off `window.innerWidth` below
    // `displayDensity.ts`'s own 600px threshold.
    describe('the phone tier (#1144)', () => {
        const renderTree = () => (
            <MemoryRouter initialEntries={['/race/1/observation']}>
                <Routes>
                    <Route path="/race/:raceId/observation" element={<Observation />} />
                </Routes>
            </MemoryRouter>
        );

        it('renders the phone layout, hiding Launch Projector Mode, at 390px wide', async () => {
            Object.defineProperty(window, 'innerWidth', { configurable: true, value: 390 });
            setupMocks({
                currentlyRacing: {
                    id: 2, roundNumber: 1, heatNumber: 2,
                    lanes: [{ lane: 1, racerId: 2, placeholderSlot: null }],
                },
                onDeck: [{
                    id: 3, roundNumber: 1, heatNumber: 3,
                    lanes: [{ lane: 1, racerId: 3, placeholderSlot: null }],
                }],
                leaderboard: [{ racerId: 1, score: 3.2, heatsCompleted: 2, rank: 1 }],
            });

            render(renderTree());

            await waitFor(() => {
                expect(screen.getByTestId('observation-standard-phone')).toBeInTheDocument();
            });
            expect(screen.queryByText('Launch Projector Mode')).not.toBeInTheDocument();
            expect(screen.getByText('Now Racing')).toBeInTheDocument();
            expect(screen.getByText('On Deck')).toBeInTheDocument();
            expect(screen.getAllByText('Doc Hudson').length).toBeGreaterThan(0);
            expect(screen.getAllByText('Mater Tow').length).toBeGreaterThan(0);
            expect(screen.getByText('Speedy McQueen')).toBeInTheDocument();
        });

        it('keeps the desktop layout, Launch Projector Mode included, exactly at 600px', async () => {
            Object.defineProperty(window, 'innerWidth', { configurable: true, value: 600 });
            setupMocks({});

            render(renderTree());

            await waitFor(() => {
                expect(screen.getByText('Now Racing')).toBeInTheDocument();
            });
            expect(screen.queryByTestId('observation-standard-phone')).not.toBeInTheDocument();
            expect(screen.getByText('Launch Projector Mode')).toBeInTheDocument();
        });

        it('renders a name at least 14px on the standings list, clearing the issue\'s own floor', async () => {
            Object.defineProperty(window, 'innerWidth', { configurable: true, value: 390 });
            setupMocks({
                leaderboard: [{ racerId: 1, score: 3.2, heatsCompleted: 2, rank: 1 }],
            });

            render(renderTree());

            await waitFor(() => {
                expect(screen.getByTestId('observation-standard-phone')).toBeInTheDocument();
            });
            // jsdom does not compute `rem` against a root font size, so this
            // reads the literal style — `1rem` is 16px at the default 16px
            // root, past the issue's own 14px floor.
            const name = screen.getAllByText('Speedy McQueen')[0];
            expect(name.closest('.standing-racer-name')?.getAttribute('style')).toMatch(/font-size:\s*1rem/);
        });

        it('moves the identify badge into the flow on the standings-only view, rather than fixed over the Runs column', async () => {
            Object.defineProperty(window, 'innerWidth', { configurable: true, value: 390 });
            setupMocks({
                displayAssignment: {
                    name: 'Plucky Puffin',
                    identifySeq: 0,
                    assigned: true,
                    view: 'STANDINGS_ONLY',
                    cycleSeconds: 10,
                    scrollBehavior: 'PAGING',
                },
                leaderboard: [{ racerId: 1, score: 3.2, heatsCompleted: 2, rank: 1 }],
            });

            render(renderTree());

            await waitFor(() => {
                expect(screen.getByTestId('standings-only-view')).toBeInTheDocument();
            });
            const badge = screen.getByTestId('identify-connect-badge');
            expect(badge.getAttribute('style')).not.toMatch(/position:\s*fixed/);
        });

        it('keeps the identify badge fixed on the standings-only view at the desktop width, unchanged', async () => {
            Object.defineProperty(window, 'innerWidth', { configurable: true, value: 1024 });
            setupMocks({
                displayAssignment: {
                    name: 'Plucky Puffin',
                    identifySeq: 0,
                    assigned: true,
                    view: 'STANDINGS_ONLY',
                    cycleSeconds: 10,
                    scrollBehavior: 'PAGING',
                },
                leaderboard: [{ racerId: 1, score: 3.2, heatsCompleted: 2, rank: 1 }],
            });

            render(renderTree());

            await waitFor(() => {
                expect(screen.getByTestId('standings-only-view')).toBeInTheDocument();
            });
            const badge = screen.getByTestId('identify-connect-badge');
            expect(badge.getAttribute('style')).toMatch(/position:\s*fixed/);
        });

        it('stacks the check-in view to one den per row', async () => {
            Object.defineProperty(window, 'innerWidth', { configurable: true, value: 390 });
            setupMocks({
                displayAssignment: {
                    name: 'Plucky Puffin',
                    identifySeq: 0,
                    assigned: true,
                    view: 'CHECKIN',
                    cycleSeconds: 10,
                    scrollBehavior: 'PAGING',
                },
            }, {
                race: {
                    ...mockRacersData.race,
                    racingGroups: [{ id: 1, name: 'Wolves', color: '#888', division: null }],
                    racers: mockRacersData.race.racers.map((r) => ({ ...r, racingGroupId: 1, carPassedInspection: false })),
                },
            });

            render(renderTree());

            await waitFor(() => {
                expect(screen.getByTestId('checkin-view')).toBeInTheDocument();
            });
            const grid = screen.getByTestId('checkin-group-1').parentElement!;
            expect(grid.style.gridTemplateColumns).toBe('1fr');
        });
    });

    describe('Projector Mode dual photos (#1457)', () => {
        const racersWithBothPhotos = {
            race: {
                id: 1,
                resolvedNameDisplay: 'FULL',
                racers: [
                    {
                        id: 1,
                        firstName: 'Speedy',
                        lastName: 'McQueen',
                        carNumber: 95,
                        racerImageUrl: '/static/speedy.jpg',
                        carImageUrl: '/static/speedy-car.jpg',
                    },
                    {
                        id: 2,
                        firstName: 'Doc',
                        lastName: 'Hudson',
                        carNumber: 51,
                        racerImageUrl: '/static/doc.jpg',
                        carImageUrl: '/static/doc-car.jpg',
                    },
                    {
                        id: 3,
                        firstName: 'Mater',
                        lastName: 'Tow',
                        carNumber: 1,
                        racerImageUrl: null,
                        carImageUrl: '/static/mater-car.jpg',
                    },
                ],
            },
        };

        it('shows both racer portrait and car photo on Now Racing, On Deck, and Current Standings', async () => {
            setupMocks(
                {
                    currentlyRacing: {
                        id: 2,
                        roundNumber: 1,
                        heatNumber: 2,
                        lanes: [{ lane: 1, racerId: 1, placeholderSlot: null }],
                    },
                    onDeck: [
                        {
                            id: 3,
                            roundNumber: 1,
                            heatNumber: 3,
                            lanes: [
                                { lane: 1, racerId: 2, placeholderSlot: null },
                                { lane: 2, racerId: 3, placeholderSlot: null },
                            ],
                        },
                    ],
                    leaderboard: [
                        { racerId: 1, score: 3.123, heatsCompleted: 2, rank: 1 },
                    ],
                },
                racersWithBothPhotos,
            );

            render(
                <MemoryRouter initialEntries={['/race/1/observation?projector=true']}>
                    <Routes>
                        <Route path="/race/:raceId/observation" element={<Observation />} />
                    </Routes>
                </MemoryRouter>,
            );

            await waitFor(() => {
                expect(screen.getByText('Now Racing')).toBeInTheDocument();
            });

            // Speedy appears in Now Racing AND Current Standings — both places show portrait + car
            const speedyPortraits = screen.getAllByAltText('Speedy McQueen') as HTMLImageElement[];
            const speedyCars = screen.getAllByAltText("Speedy McQueen's car") as HTMLImageElement[];
            expect(speedyPortraits.length).toBe(2);
            expect(speedyCars.length).toBe(2);
            speedyPortraits.forEach((img) => expect(img.getAttribute('src')).toBe('/static/speedy.jpg'));
            speedyCars.forEach((img) => expect(img.getAttribute('src')).toBe('/static/speedy-car.jpg'));

            // Doc on On Deck shows both portrait and car
            expect((screen.getByAltText('Doc Hudson') as HTMLImageElement).getAttribute('src')).toBe('/static/doc.jpg');
            expect((screen.getByAltText("Doc Hudson's car") as HTMLImageElement).getAttribute('src')).toBe('/static/doc-car.jpg');

            // Mater on On Deck has only a car photo — shows car photo without a portrait
            expect(screen.queryByAltText('Mater Tow')).not.toBeInTheDocument();
            expect((screen.getByAltText("Mater Tow's car") as HTMLImageElement).getAttribute('src')).toBe('/static/mater-car.jpg');
        });

        it('hides racer portraits under abbreviated nameDisplay while still showing car photos', async () => {
            setupMocks(
                {
                    currentlyRacing: {
                        id: 2,
                        roundNumber: 1,
                        heatNumber: 2,
                        lanes: [{ lane: 1, racerId: 1, placeholderSlot: null }],
                    },
                },
                {
                    race: {
                        ...racersWithBothPhotos.race,
                        resolvedNameDisplay: 'LAST_INITIAL',
                    },
                },
            );

            render(
                <MemoryRouter initialEntries={['/race/1/observation?projector=true']}>
                    <Routes>
                        <Route path="/race/:raceId/observation" element={<Observation />} />
                    </Routes>
                </MemoryRouter>,
            );

            await waitFor(() => {
                expect(screen.getByText('Speedy M.')).toBeInTheDocument();
            });

            expect(screen.queryByAltText('Speedy McQueen')).not.toBeInTheDocument();
            expect(screen.queryByAltText('Speedy M.')).not.toBeInTheDocument();
            const carImg = screen.getByAltText("Speedy M.'s car") as HTMLImageElement;
            expect(carImg.getAttribute('src')).toBe('/static/speedy-car.jpg');
        });

        it('shows both racer portrait and car photo on the Heat Results Overlay', async () => {
            // Opening snapshot (marked seen, does not open overlay)
            setupMocks(
                {
                    timingStats: {
                        heatId: 1,
                        recordedAt: '2026-01-01T00:00:00Z',
                        roundName: 'Round 1',
                        heatNumber: 1,
                        lanes: [
                            {
                                laneNumber: 1,
                                racerName: 'Speedy McQueen',
                                carName: 'Lightning',
                                time: 3.1,
                                place: 1,
                                racerImageUrl: '/static/speedy.jpg',
                                carImageUrl: '/static/speedy-car.jpg',
                                scaleMph: null,
                            },
                        ],
                    },
                },
                racersWithBothPhotos,
            );

            const { rerender } = render(
                <MemoryRouter initialEntries={['/race/1/observation?projector=true']}>
                    <Routes>
                        <Route path="/race/:raceId/observation" element={<Observation />} />
                    </Routes>
                </MemoryRouter>,
            );

            // New heat finishes — opens the results overlay
            setupMocks(
                {
                    timingStats: {
                        heatId: 2,
                        recordedAt: '2026-01-01T00:05:00Z',
                        roundName: 'Round 1',
                        heatNumber: 2,
                        lanes: [
                            {
                                laneNumber: 1,
                                racerName: 'Speedy McQueen',
                                carName: 'Lightning',
                                time: 3.05,
                                place: 1,
                                racerImageUrl: '/static/speedy.jpg',
                                carImageUrl: '/static/speedy-car.jpg',
                                scaleMph: null,
                            },
                        ],
                    },
                },
                racersWithBothPhotos,
            );

            rerender(
                <MemoryRouter initialEntries={['/race/1/observation?projector=true']}>
                    <Routes>
                        <Route path="/race/:raceId/observation" element={<Observation />} />
                    </Routes>
                </MemoryRouter>,
            );

            await waitFor(() => {
                expect(screen.getByText('Heat Results')).toBeInTheDocument();
            });

            const overlay = screen.getByText('Heat Results').closest('.results-overlay') as HTMLElement;
            expect(within(overlay).getByAltText('Speedy McQueen').getAttribute('src')).toBe('/static/speedy.jpg');
            expect(within(overlay).getByAltText("Speedy McQueen's car").getAttribute('src')).toBe('/static/speedy-car.jpg');
        });

        it('hides portraits on the Heat Results Overlay under FIRST_ONLY while showing car photos and privacy-safe initials', async () => {
            const firstOnlyRace = {
                race: {
                    ...racersWithBothPhotos.race,
                    resolvedNameDisplay: 'FIRST_ONLY',
                },
            };

            setupMocks(
                {
                    timingStats: {
                        heatId: 1,
                        recordedAt: '2026-01-01T00:00:00Z',
                        roundName: 'Round 1',
                        heatNumber: 1,
                        lanes: [
                            {
                                laneNumber: 1,
                                racerName: 'Speedy',
                                carName: 'Lightning',
                                time: 3.1,
                                place: 1,
                                racerImageUrl: '/static/speedy.jpg',
                                carImageUrl: '/static/speedy-car.jpg',
                                scaleMph: null,
                            },
                        ],
                    },
                },
                firstOnlyRace,
            );

            const { rerender } = render(
                <MemoryRouter initialEntries={['/race/1/observation?projector=true']}>
                    <Routes>
                        <Route path="/race/:raceId/observation" element={<Observation />} />
                    </Routes>
                </MemoryRouter>,
            );

            setupMocks(
                {
                    timingStats: {
                        heatId: 2,
                        recordedAt: '2026-01-01T00:05:00Z',
                        roundName: 'Round 1',
                        heatNumber: 2,
                        lanes: [
                            {
                                laneNumber: 1,
                                racerName: 'Speedy',
                                carName: 'Lightning',
                                time: 3.05,
                                place: 1,
                                racerImageUrl: '/static/speedy.jpg',
                                carImageUrl: '/static/speedy-car.jpg',
                                scaleMph: null,
                            },
                            {
                                laneNumber: 2,
                                racerName: 'Doc',
                                carName: 'Hornet',
                                time: 3.25,
                                place: 2,
                                racerImageUrl: '/static/doc.jpg',
                                carImageUrl: null,
                                scaleMph: null,
                            },
                        ],
                    },
                },
                firstOnlyRace,
            );

            rerender(
                <MemoryRouter initialEntries={['/race/1/observation?projector=true']}>
                    <Routes>
                        <Route path="/race/:raceId/observation" element={<Observation />} />
                    </Routes>
                </MemoryRouter>,
            );

            await waitFor(() => {
                expect(screen.getByText('Heat Results')).toBeInTheDocument();
            });

            const overlay = screen.getByText('Heat Results').closest('.results-overlay') as HTMLElement;
            // Lane 1: portrait hidden, car photo shown
            expect(within(overlay).queryByAltText('Speedy')).not.toBeInTheDocument();
            expect(within(overlay).getByAltText("Speedy's car").getAttribute('src')).toBe('/static/speedy-car.jpg');
            // Lane 2: portrait hidden, no car photo -> privacy-safe initials derived from "Doc"
            expect(within(overlay).queryByAltText('Doc')).not.toBeInTheDocument();
            const docInitials = within(overlay).getByText('D');
            expect(docInitials.closest('.projector-initials-avatar')?.getAttribute('title')).toBe('Doc');
            expect(overlay.innerHTML).not.toContain('McQueen');
            expect(overlay.innerHTML).not.toContain('Hudson');
        });

        it('renders single-portrait and single-car lanes cleanly on the Heat Results Overlay', async () => {
            setupMocks(
                {
                    timingStats: {
                        heatId: 1,
                        recordedAt: '2026-01-01T00:00:00Z',
                        roundName: 'Round 1',
                        heatNumber: 1,
                        lanes: [],
                    },
                },
                racersWithBothPhotos,
            );

            const { rerender } = render(
                <MemoryRouter initialEntries={['/race/1/observation?projector=true']}>
                    <Routes>
                        <Route path="/race/:raceId/observation" element={<Observation />} />
                    </Routes>
                </MemoryRouter>,
            );

            setupMocks(
                {
                    timingStats: {
                        heatId: 2,
                        recordedAt: '2026-01-01T00:05:00Z',
                        roundName: 'Round 1',
                        heatNumber: 2,
                        lanes: [
                            {
                                laneNumber: 1,
                                racerName: 'Speedy McQueen',
                                carName: 'Lightning',
                                time: 3.05,
                                place: 1,
                                racerImageUrl: '/static/speedy.jpg',
                                carImageUrl: null,
                                scaleMph: null,
                            },
                            {
                                laneNumber: 2,
                                racerName: 'Mater Tow',
                                carName: 'Rusty',
                                time: 3.35,
                                place: 2,
                                racerImageUrl: null,
                                carImageUrl: '/static/mater-car.jpg',
                                scaleMph: null,
                            },
                        ],
                    },
                },
                racersWithBothPhotos,
            );

            rerender(
                <MemoryRouter initialEntries={['/race/1/observation?projector=true']}>
                    <Routes>
                        <Route path="/race/:raceId/observation" element={<Observation />} />
                    </Routes>
                </MemoryRouter>,
            );

            await waitFor(() => {
                expect(screen.getByText('Heat Results')).toBeInTheDocument();
            });

            const overlay = screen.getByText('Heat Results').closest('.results-overlay') as HTMLElement;
            const portrait = within(overlay).getByAltText('Speedy McQueen') as HTMLImageElement;
            expect(portrait.getAttribute('src')).toBe('/static/speedy.jpg');
            expect(portrait.getAttribute('alt')).toBe('Speedy McQueen');
            expect(within(overlay).queryByAltText("Speedy McQueen's car")).not.toBeInTheDocument();

            const car = within(overlay).getByAltText("Mater Tow's car") as HTMLImageElement;
            expect(car.getAttribute('src')).toBe('/static/mater-car.jpg');
            expect(within(overlay).queryByAltText('Mater Tow')).not.toBeInTheDocument();
        });

        it('uses configured vehicle terminology from useTerminology() in Projector photo alt text', async () => {
            setupMocks(
                {
                    currentlyRacing: {
                        id: 2,
                        roundNumber: 1,
                        heatNumber: 2,
                        lanes: [{ lane: 1, racerId: 1, placeholderSlot: null }],
                    },
                },
                racersWithBothPhotos,
            );

            render(
                <TerminologyProvider
                    value={{
                        ...DEFAULT_TERMINOLOGY,
                        vehicleSingular: 'Rocket',
                        vehiclePlural: 'Rockets',
                        vehicleArtworkKey: 'rocket',
                    }}
                >
                    <MemoryRouter initialEntries={['/race/1/observation?projector=true']}>
                        <Routes>
                            <Route path="/race/:raceId/observation" element={<Observation />} />
                        </Routes>
                    </MemoryRouter>
                </TerminologyProvider>,
            );

            await waitFor(() => {
                expect(screen.getByText('Now Racing')).toBeInTheDocument();
            });

            expect(screen.getByAltText("Speedy McQueen's rocket").getAttribute('src')).toBe('/static/speedy-car.jpg');
            expect(screen.queryByAltText("Speedy McQueen's car")).not.toBeInTheDocument();
        });

        it('maps carImageUrl into RaceFinishedOverlay when the race is complete', async () => {
            setupMocks(
                {
                    currentlyRacing: null,
                    onDeck: [],
                    leaderboard: [
                        { racerId: 1, score: 3.123, heatsCompleted: 2, rank: 1 },
                    ],
                },
                {
                    race: {
                        ...racersWithBothPhotos.race,
                        heats: [{ id: 1, recordedAt: '2026-03-14T09:30:00Z' }],
                        rounds: [{ id: 10, name: null, roundNumber: 1, advancementSource: null }],
                    },
                },
            );

            render(
                <MemoryRouter initialEntries={['/race/1/observation?projector=true']}>
                    <Routes>
                        <Route path="/race/:raceId/observation" element={<Observation />} />
                    </Routes>
                </MemoryRouter>,
            );

            await waitFor(() => {
                expect(screen.getByTestId('race-finished-overlay')).toBeInTheDocument();
            });

            const overlay = screen.getByTestId('race-finished-overlay');
            expect(within(overlay).getByAltText('Speedy McQueen').getAttribute('src')).toBe('/static/speedy.jpg');
            expect(within(overlay).getByAltText("Speedy McQueen's car").getAttribute('src')).toBe('/static/speedy-car.jpg');
        });

        it.each([
            { label: '4 lanes without record break -> default', laneCount: 4, recordBreak: null, expectedClass: null },
            {
                label: '4 lanes with record break -> compact',
                laneCount: 4,
                recordBreak: { newSeconds: 2.95, newHolder: 'Speedy McQueen', previousSeconds: 3.01, previousHolder: 'Doc Hudson', previousRaceName: 'Derby 2025' },
                expectedClass: 'results-overlay-compact',
            },
            { label: '5 lanes -> compact', laneCount: 5, recordBreak: null, expectedClass: 'results-overlay-compact' },
            { label: '7 lanes -> dense', laneCount: 7, recordBreak: null, expectedClass: 'results-overlay-dense' },
        ])('selects the right Heat Results Overlay density class ($label)', async ({ laneCount, recordBreak, expectedClass }) => {
            const makeLanes = (count: number) =>
                Array.from({ length: count }, (_, idx) => ({
                    laneNumber: idx + 1,
                    racerName: `Racer ${idx + 1}`,
                    carName: `Car ${idx + 1}`,
                    time: 3.0 + idx * 0.1,
                    place: idx + 1,
                    racerImageUrl: '/static/speedy.jpg',
                    carImageUrl: '/static/speedy-car.jpg',
                    scaleMph: null,
                }));

            setupMocks(
                {
                    timingStats: {
                        heatId: 1,
                        recordedAt: '2026-01-01T00:00:00Z',
                        roundName: 'Round 1',
                        heatNumber: 1,
                        lanes: [],
                    },
                },
                racersWithBothPhotos,
            );

            const { rerender } = render(
                <MemoryRouter initialEntries={['/race/1/observation?projector=true']}>
                    <Routes>
                        <Route path="/race/:raceId/observation" element={<Observation />} />
                    </Routes>
                </MemoryRouter>,
            );

            setupMocks(
                {
                    timingStats: {
                        heatId: 2,
                        recordedAt: '2026-01-01T00:05:00Z',
                        roundName: 'Round 1',
                        heatNumber: 2,
                        lanes: makeLanes(laneCount),
                        recordBreak,
                    },
                },
                racersWithBothPhotos,
            );

            rerender(
                <MemoryRouter initialEntries={['/race/1/observation?projector=true']}>
                    <Routes>
                        <Route path="/race/:raceId/observation" element={<Observation />} />
                    </Routes>
                </MemoryRouter>,
            );

            await waitFor(() => {
                expect(screen.getByText('Heat Results')).toBeInTheDocument();
            });

            const overlay = screen.getByText('Heat Results').closest('.results-overlay') as HTMLElement;
            if (expectedClass) {
                expect(overlay.classList.contains(expectedClass)).toBe(true);
            } else {
                expect(overlay.classList.contains('results-overlay-compact')).toBe(false);
                expect(overlay.classList.contains('results-overlay-dense')).toBe(false);
            }
        });

        it('applies narrow-card and stacked LaneBadge thresholds for 3+ lane portrait tablets and 7+ lane landscape', async () => {
            const origWidth = window.innerWidth;
            const origHeight = window.innerHeight;
            const setViewport = (w: number, h: number) => {
                Object.defineProperty(window, 'innerWidth', { configurable: true, value: w });
                Object.defineProperty(window, 'innerHeight', { configurable: true, value: h });
            };
            const makeRace = (laneCount: number) => ({
                race: {
                    id: 1,
                    resolvedNameDisplay: 'FULL',
                    track: { id: 1, laneCount, laneColors: ['#e53935', '#1e88e5', '#43a047', '#fdd835', '#8e24aa', '#fb8c00', '#00acc1'] },
                    racers: Array.from({ length: laneCount }, (_, i) => ({
                        id: i + 1,
                        firstName: `Racer${i + 1}`,
                        lastName: 'Test',
                        carNumber: i + 1,
                        racerImageUrl: '/static/speedy.jpg',
                        carImageUrl: '/static/speedy-car.jpg',
                    })),
                },
            });
            const makeHeat = (laneCount: number) => ({
                id: 2,
                roundNumber: 1,
                heatNumber: 2,
                lanes: Array.from({ length: laneCount }, (_, i) => ({ lane: i + 1, racerId: i + 1, placeholderSlot: null })),
            });

            try {
                // Portrait tablet (768x1024), 2 lanes -> full "Lane 1" and compact "#1"
                setViewport(768, 1024);
                setupMocks({ currentlyRacing: makeHeat(2) }, makeRace(2));
                const r2 = render(
                    <MemoryRouter initialEntries={['/race/1/observation?projector=true']}>
                        <Routes>
                            <Route path="/race/:raceId/observation" element={<Observation />} />
                        </Routes>
                    </MemoryRouter>,
                );
                await waitFor(() => expect(screen.getByText('Lane 1')).toBeInTheDocument());
                expect(screen.getByText('#1')).toBeInTheDocument();
                r2.unmount();

                // Portrait tablet (768x1024), 3 lanes -> compact "L1" + "#1" + stacked LaneBadge
                setupMocks({ currentlyRacing: makeHeat(3) }, makeRace(3));
                const r3 = render(
                    <MemoryRouter initialEntries={['/race/1/observation?projector=true']}>
                        <Routes>
                            <Route path="/race/:raceId/observation" element={<Observation />} />
                        </Routes>
                    </MemoryRouter>,
                );
                await waitFor(() => expect(screen.getByText('L1')).toBeInTheDocument());
                expect(screen.getByText('#1')).toBeInTheDocument();
                expect((screen.getByText('L1') as HTMLElement).style.flexDirection).toBe('column');
                r3.unmount();

                // Narrow portrait preview (390x844), 4 lanes -> compact "L1" + horizontal LaneBadge (verticalStackedPortrait)
                setViewport(390, 844);
                setupMocks({ currentlyRacing: makeHeat(4) }, makeRace(4));
                const r4 = render(
                    <MemoryRouter initialEntries={['/race/1/observation?projector=true']}>
                        <Routes>
                            <Route path="/race/:raceId/observation" element={<Observation />} />
                        </Routes>
                    </MemoryRouter>,
                );
                await waitFor(() => expect(screen.getByText('L1')).toBeInTheDocument());
                expect((screen.getByText('L1') as HTMLElement).style.flexDirection).not.toBe('column');
                r4.unmount();

                // Landscape (1280x720), 7 lanes -> compact "L1" + stacked photo pair + stacked LaneBadge
                setViewport(1280, 720);
                setupMocks({ currentlyRacing: makeHeat(7) }, makeRace(7));
                render(
                    <MemoryRouter initialEntries={['/race/1/observation?projector=true']}>
                        <Routes>
                            <Route path="/race/:raceId/observation" element={<Observation />} />
                        </Routes>
                    </MemoryRouter>,
                );
                await waitFor(() => expect(screen.getByText('L1')).toBeInTheDocument());
                expect((screen.getByText('L1') as HTMLElement).style.flexDirection).toBe('column');
                expect(screen.getAllByTestId('projector-photo-pair')[0].getAttribute('data-stacked')).toBe('true');
            } finally {
                setViewport(origWidth, origHeight);
            }
        });
    });
});
