import { render, screen, within, fireEvent, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import { AlertProvider } from '../../../context/AlertContext';
import Navigation from './Navigation';
import * as Urql from 'urql';
import { readLastRace, writeLastRace } from '../lastRace';
import { GET_RACES_NAV, INITIAL_CONFIG_QUERY } from '../graphql/queries';

vi.mock('urql', async () => {
    const actual = await vi.importActual('urql');
    return {
        ...actual,
        useQuery: vi.fn(),
        useMutation: vi.fn(),
        useSubscription: vi.fn(),
    };
});

describe('Navigation Component', () => {
    const mockUseQuery = Urql.useQuery as any;
    const mockUseMutation = Urql.useMutation as any;
    const mockUseSubscription = Urql.useSubscription as any;

    beforeEach(() => {
        vi.clearAllMocks();
        window.localStorage.clear();
        mockUseQuery.mockReturnValue([{
            data: {
                races: [
                    { id: 1, name: 'Race 1' },
                    { id: 2, name: 'Race 2' }
                ]
            },
            fetching: false,
            error: undefined
        }]);

        mockUseMutation.mockReturnValue([{}, vi.fn()]);

        // No signal has arrived yet — the ordinary state for every test that
        // isn't specifically about #300.
        mockUseSubscription.mockReturnValue([{ data: undefined, fetching: false, error: undefined }]);

        // Reset innerWidth
        Object.defineProperty(window, 'innerWidth', { writable: true, configurable: true, value: 1024 });
    });

    it('renders desktop navigation by default', async () => {
        render(
            <AlertProvider>
                <MemoryRouter>
                    <Navigation />
                </MemoryRouter>
            </AlertProvider>
        );

        expect(screen.getByText('Trusty Track')).toBeInTheDocument();
        // Race selector might show "Select a Race" or the active race name depending on logic
        expect(screen.getByText('Select a Race')).toBeInTheDocument();
        expect(screen.getByText('System Settings')).toBeInTheDocument();
        expect(screen.queryByLabelText('Open Menu')).not.toBeInTheDocument();
    });

    it('renders mobile navigation when viewport is small', async () => {
        Object.defineProperty(window, 'innerWidth', { writable: true, configurable: true, value: 500 });
        window.dispatchEvent(new Event('resize'));

        render(
            <AlertProvider>
                <MemoryRouter>
                    <Navigation />
                </MemoryRouter>
            </AlertProvider>
        );

        await waitFor(() => {
            expect(screen.getByLabelText('Open Menu')).toBeInTheDocument();
        });
        expect(screen.queryByText('Select a Race')).not.toBeInTheDocument();
        expect(screen.queryByText('Settings')).not.toBeInTheDocument();
    });

    it('opens and closes the mobile menu', async () => {
        Object.defineProperty(window, 'innerWidth', { writable: true, configurable: true, value: 500 });
        window.dispatchEvent(new Event('resize'));

        render(
            <AlertProvider>
                <MemoryRouter>
                    <Navigation />
                </MemoryRouter>
            </AlertProvider>
        );

        await waitFor(() => {
            expect(screen.getByLabelText('Open Menu')).toBeInTheDocument();
        });

        fireEvent.click(screen.getByLabelText('Open Menu'));

        await waitFor(() => {
            expect(screen.getByText('Races')).toBeInTheDocument();
            expect(screen.getByText('Race 1')).toBeInTheDocument();
            expect(screen.getByText('System Settings')).toBeInTheDocument();
        });

        fireEvent.click(screen.getByLabelText('Close Menu'));

        await waitFor(() => {
            expect(screen.queryByText('Races')).not.toBeVisible();
        });
    });

    it('displays race sub-links in mobile menu when a race is active', async () => {
        Object.defineProperty(window, 'innerWidth', { writable: true, configurable: true, value: 500 });
        window.dispatchEvent(new Event('resize'));

        render(
            <AlertProvider>
                <MemoryRouter initialEntries={['/race/1']}>
                    <Navigation />
                </MemoryRouter>
            </AlertProvider>
        );

        await waitFor(() => {
            fireEvent.click(screen.getByLabelText('Open Menu'));
        });

        // Scoped to the drawer: the same six links are also on the bottom
        // tab bar (#952) once a race is active, so an unscoped query matches
        // twice.
        const drawer = within(screen.getByTestId('mobile-drawer'));
        await waitFor(() => {
            // One row of race navigation, so every race view is here — the
            // per-page Roster/Standings/Awards/Stats toggle is gone.
            expect(drawer.getByText('Roster')).toBeInTheDocument();
            expect(drawer.getByText('Control')).toBeInTheDocument();
            expect(drawer.getByText('Standings')).toBeInTheDocument();
            expect(drawer.getByText('Awards')).toBeInTheDocument();
            expect(drawer.getByText('Stats')).toBeInTheDocument();
            expect(drawer.getByText('Displays')).toBeInTheDocument();
        });
    });

    it('shows the race name in the mobile header and a bottom tab bar sharing the same links (#952)', async () => {
        Object.defineProperty(window, 'innerWidth', { writable: true, configurable: true, value: 500 });
        window.dispatchEvent(new Event('resize'));

        render(
            <AlertProvider>
                <MemoryRouter initialEntries={['/race/1']}>
                    <Navigation />
                </MemoryRouter>
            </AlertProvider>
        );

        // The mobile pill names the race, standing in for the hidden desktop
        // pill and the hidden race-nav row.
        const pill = await screen.findByTestId('race-selector-pill-mobile');
        expect(within(pill).getByText('Race 1')).toBeInTheDocument();

        // The tab bar carries the same six links as the desktop row, and
        // does not need the drawer open.
        const tabBar = within(screen.getByTestId('mobile-tab-bar'));
        expect(tabBar.getByText('Roster')).toBeInTheDocument();
        expect(tabBar.getByText('Control')).toBeInTheDocument();
        expect(tabBar.getByText('Standings')).toBeInTheDocument();
        expect(tabBar.getByText('Awards')).toBeInTheDocument();
        expect(tabBar.getByText('Stats')).toBeInTheDocument();
        expect(tabBar.getByText('Displays')).toBeInTheDocument();

        // Opening the pill opens the same drawer the hamburger does.
        fireEvent.click(pill);
        await waitFor(() => {
            expect(screen.getByTestId('mobile-drawer')).toHaveStyle({ visibility: 'visible' });
        });
    });

    it('shows no mobile tab bar or race pill off a race page', async () => {
        Object.defineProperty(window, 'innerWidth', { writable: true, configurable: true, value: 500 });
        window.dispatchEvent(new Event('resize'));

        render(
            <AlertProvider>
                <MemoryRouter>
                    <Navigation />
                </MemoryRouter>
            </AlertProvider>
        );

        await waitFor(() => {
            expect(screen.getByLabelText('Open Menu')).toBeInTheDocument();
        });
        expect(screen.queryByTestId('mobile-tab-bar')).not.toBeInTheDocument();
        expect(screen.queryByTestId('race-selector-pill-mobile')).not.toBeInTheDocument();
    });

    it('maps RaceFormData snake_case to camelCase when creating a race', async () => {
        const mockExecuteMutation = vi.fn().mockResolvedValue({
            data: { createRace: { id: 3 } },
            error: undefined,
        });
        mockUseMutation.mockReturnValue([{}, mockExecuteMutation]);
        mockUseQuery
            .mockReturnValueOnce([{ data: { races: [{ id: 1, name: 'Race 1' }] }, fetching: false, error: undefined }])
            .mockReturnValue([{ data: { tracks: [{ id: 1, name: 'Track A' }] }, fetching: false, error: undefined }]);

        render(
            <AlertProvider>
                <MemoryRouter>
                    <Navigation />
                </MemoryRouter>
            </AlertProvider>
        );

        // Open the create race dropdown and click "New Race..."
        fireEvent.click(screen.getByText('Select a Race'));
        await waitFor(() => expect(screen.getByText('New Race...')).toBeInTheDocument());
        fireEvent.click(screen.getByText('New Race...'));

        await waitFor(() => expect(screen.getByText('Create New Race Event')).toBeInTheDocument());

        // The setup wizard (#662) sits in front of the form: the mocked
        // context query answers with no races, so it opens on the questions,
        // and two Nexts — the default answers, the scaffolded dens — reach it.
        fireEvent.click(screen.getByTestId('setup-next'));
        fireEvent.click(screen.getByTestId('setup-next'));

        // Fill in the required name field and submit
        fireEvent.change(screen.getByPlaceholderText('e.g. 2024 Pinewood Derby'), { target: { value: 'Test Race' } });
        fireEvent.click(screen.getByText('Create Race'));

        await waitFor(() => {
            expect(mockExecuteMutation).toHaveBeenCalledWith({
                race: expect.objectContaining({
                    name: 'Test Race',
                    trackId: expect.any(Number),
                    dateTime: expect.any(String),
                    scoringStrategy: expect.any(String),
                    carNumberingStrategy: expect.any(String),
                    globalStartNumber: expect.any(Number),
                    championshipTrophies: expect.any(Number),
                    // The reported bug (#332): this handler used to build its
                    // own input object and left weightLimitOz out, so a race
                    // created from "New Race…" got no weight check while the
                    // form on screen showed one ticked.
                    weightLimitOz: expect.any(Number),
                    // The wizard's scaffolded dens ride along in the same
                    // mutation (#662).
                    racingGroups: expect.arrayContaining([expect.objectContaining({ name: 'Lion' })]),
                }),
            });
            // Ensure no snake_case keys are passed
            const callArg = mockExecuteMutation.mock.calls[0][0].race;
            expect(callArg).not.toHaveProperty('track_id');
            expect(callArg).not.toHaveProperty('date_time');
            expect(callArg).not.toHaveProperty('scoring_strategy');
            expect(callArg).not.toHaveProperty('car_numbering_strategy');
            expect(callArg).not.toHaveProperty('global_start_number');
            expect(callArg).not.toHaveProperty('championship_trophies');
            expect(callArg).not.toHaveProperty('weight_limit_oz');
        });
    });

    // #300: a race created, renamed or deleted in another tab left this list
    // stale until a reload — GET_RACES_NAV was fetched once on mount and
    // nothing here ever asked again.
    it('re-fetches the race list when racesChanged signals a change elsewhere', async () => {
        const reexecuteRacesNav = vi.fn();
        // Keyed on which query is being asked for, not on call order: #959's
        // own "adjust state during render" comparisons can retry a render
        // (and so call `useQuery` again) within the same commit whenever
        // `navData` first arrives, and a plain `mockReturnValueOnce` sequence
        // hands the *next* caller — whichever query that happens to be — the
        // wrong tuple. The two results are built once and reused rather than
        // built fresh per call — a fresh object every call is what real urql
        // does not do (its own state is stable across a render retried
        // within the same commit), and returning one here made the
        // render-time comparison see "new" data forever.
        const racesNavResult = [
            { data: { races: [{ id: 1, name: 'Race 1' }] }, fetching: false, error: undefined },
            reexecuteRacesNav,
        ];
        const otherResult = [{ data: undefined, fetching: false, error: undefined }, vi.fn()];
        mockUseQuery.mockImplementation((args: { query: unknown }) =>
            args.query === GET_RACES_NAV ? racesNavResult : otherResult,
        );
        mockUseSubscription.mockReturnValue([{ data: { racesChanged: true }, error: undefined }]);

        render(
            <AlertProvider>
                <MemoryRouter>
                    <Navigation />
                </MemoryRouter>
            </AlertProvider>
        );

        await waitFor(() => {
            expect(reexecuteRacesNav).toHaveBeenCalledWith({ requestPolicy: 'network-only' });
        });
    });

    it('does not re-fetch the race list before racesChanged has fired', () => {
        const reexecuteRacesNav = vi.fn();
        mockUseQuery
            .mockReturnValueOnce([
                { data: { races: [{ id: 1, name: 'Race 1' }] }, fetching: false, error: undefined },
                reexecuteRacesNav,
            ])
            .mockReturnValue([{ data: undefined, fetching: false, error: undefined }]);
        mockUseSubscription.mockReturnValue([{ data: undefined, error: undefined }]);

        render(
            <AlertProvider>
                <MemoryRouter>
                    <Navigation />
                </MemoryRouter>
            </AlertProvider>
        );

        expect(reexecuteRacesNav).not.toHaveBeenCalled();
    });

    // #959: leaving a race for an install page used to drop it entirely — the
    // pill fell back to "Select a Race" the same as Home.
    describe('remembering the last race', () => {
        it('remembers the active race, for reading back on an install page', () => {
            render(
                <AlertProvider>
                    <MemoryRouter initialEntries={['/race/1']}>
                        <Navigation />
                    </MemoryRouter>
                </AlertProvider>
            );

            expect(readLastRace()).toEqual({ id: 1, name: 'Race 1' });
        });

        it('shows the remembered race on an install page instead of "Select a Race"', () => {
            writeLastRace({ id: 1, name: 'Race 1' });

            render(
                <AlertProvider>
                    <MemoryRouter initialEntries={['/system-settings']}>
                        <Navigation />
                    </MemoryRouter>
                </AlertProvider>
            );

            expect(screen.getByTestId('race-selector-pill')).toHaveTextContent('Race 1');
            expect(screen.queryByText('Select a Race')).not.toBeInTheDocument();
        });

        it('still shows "Select a Race" on Home even with a race remembered', () => {
            writeLastRace({ id: 1, name: 'Race 1' });

            render(
                <AlertProvider>
                    <MemoryRouter initialEntries={['/']}>
                        <Navigation />
                    </MemoryRouter>
                </AlertProvider>
            );

            expect(screen.getByText('Select a Race')).toBeInTheDocument();
        });

        it('forgets a remembered race once racesChanged reveals it no longer exists', () => {
            writeLastRace({ id: 9, name: 'Deleted Race' });
            mockUseQuery.mockReturnValue([{
                data: { races: [{ id: 1, name: 'Race 1' }] },
                fetching: false,
                error: undefined,
            }]);

            render(
                <AlertProvider>
                    <MemoryRouter initialEntries={['/system-settings']}>
                        <Navigation />
                    </MemoryRouter>
                </AlertProvider>
            );

            expect(readLastRace()).toBeNull();
            expect(screen.getByText('Select a Race')).toBeInTheDocument();
        });
    });

    describe('accessibility (#1387)', () => {
        it('exposes aria-expanded/aria-haspopup on the race switcher pill and closes it on Escape', () => {
            mockUseQuery.mockReturnValue([{
                data: { races: [{ id: 1, name: 'Race 1', isLocked: false }] },
                fetching: false,
                error: undefined,
            }]);

            render(
                <AlertProvider>
                    <MemoryRouter initialEntries={['/race/1']}>
                        <Navigation />
                    </MemoryRouter>
                </AlertProvider>
            );

            const pill = screen.getByTestId('race-selector-pill');
            expect(pill).toHaveAttribute('type', 'button');
            expect(pill).toHaveAttribute('aria-haspopup', 'menu');
            expect(pill).toHaveAttribute('aria-expanded', 'false');

            fireEvent.click(pill);
            expect(pill).toHaveAttribute('aria-expanded', 'true');

            fireEvent.keyDown(document, { key: 'Escape' });
            expect(pill).toHaveAttribute('aria-expanded', 'false');
        });

        it('marks the mobile drawer as a modal dialog and closes it on Escape', () => {
            const origInnerWidth = window.innerWidth;
            Object.defineProperty(window, 'innerWidth', { writable: true, configurable: true, value: 390 });
            try {
                mockUseQuery.mockReturnValue([{
                    data: { races: [{ id: 1, name: 'Race 1', isLocked: false }] },
                    fetching: false,
                    error: undefined,
                }]);

                render(
                    <AlertProvider>
                        <MemoryRouter initialEntries={['/race/1']}>
                            <Navigation />
                        </MemoryRouter>
                    </AlertProvider>
                );

                const drawer = screen.getByTestId('mobile-drawer');
                expect(drawer).toHaveAttribute('role', 'dialog');
                expect(drawer).not.toHaveAttribute('aria-modal', 'true');

                fireEvent.click(screen.getByLabelText('Open Menu'));
                expect(drawer).toHaveAttribute('aria-modal', 'true');

                fireEvent.keyDown(document, { key: 'Escape' });
                expect(drawer).not.toHaveAttribute('aria-modal', 'true');
            } finally {
                Object.defineProperty(window, 'innerWidth', { writable: true, configurable: true, value: origInnerWidth });
            }
        });
    });

    // #1456: the PIN padlock used to live only inside the mobile drawer footer,
    // hiding it from the top header bar on narrow viewports (and rendering the
    // locked icon white-on-white inside the drawer).
    describe('mobile header unlock button (#1456)', () => {
        function mockPinConfig(pinRequired: boolean, isOperator: boolean) {
            const racesNavResult = [
                { data: { races: [{ id: 1, name: 'Race 1', isLocked: false }] }, fetching: false, error: undefined },
                vi.fn(),
            ];
            const configResult = [
                {
                    data: {
                        initialConfig: {
                            version: '1.0.0',
                            pinRequired,
                            isOperator,
                        },
                    },
                    fetching: false,
                    error: undefined,
                },
                vi.fn(),
            ];
            mockUseQuery.mockImplementation((args: { query: unknown }) =>
                args.query === INITIAL_CONFIG_QUERY ? configResult : racesNavResult,
            );
        }

        it('shows the lock button in the mobile top header bar without opening the drawer', () => {
            Object.defineProperty(window, 'innerWidth', { writable: true, configurable: true, value: 500 });
            mockPinConfig(true, false);

            render(
                <AlertProvider>
                    <MemoryRouter>
                        <Navigation />
                    </MemoryRouter>
                </AlertProvider>
            );

            const unlockBtn = screen.getByLabelText('Enter the PIN to make changes');
            expect(unlockBtn).toBeVisible();
            // Not inside the closed mobile drawer.
            const drawer = screen.getByTestId('mobile-drawer');
            expect(within(drawer).queryByLabelText('Enter the PIN to make changes')).not.toBeInTheDocument();

            // Clicking opens the PIN dialog directly from the mobile header.
            fireEvent.click(unlockBtn);
            expect(screen.getByRole('dialog', { name: 'Enter PIN' })).toBeVisible();
        });

        it('shows the unlocked padlock in the mobile top header bar when already unlocked', () => {
            Object.defineProperty(window, 'innerWidth', { writable: true, configurable: true, value: 500 });
            mockPinConfig(true, true);

            render(
                <AlertProvider>
                    <MemoryRouter initialEntries={['/race/1']}>
                        <Navigation />
                    </MemoryRouter>
                </AlertProvider>
            );

            const forgetBtn = screen.getByLabelText('Forget the PIN on this device');
            expect(forgetBtn).toBeVisible();
            const drawer = screen.getByTestId('mobile-drawer');
            expect(within(drawer).queryByLabelText('Forget the PIN on this device')).not.toBeInTheDocument();
        });

        it('hides the lock button on mobile when no PIN is configured', () => {
            Object.defineProperty(window, 'innerWidth', { writable: true, configurable: true, value: 500 });
            mockPinConfig(false, true);

            render(
                <AlertProvider>
                    <MemoryRouter>
                        <Navigation />
                    </MemoryRouter>
                </AlertProvider>
            );

            expect(screen.queryByLabelText('Enter the PIN to make changes')).not.toBeInTheDocument();
            expect(screen.queryByLabelText('Forget the PIN on this device')).not.toBeInTheDocument();
        });
    });
});
