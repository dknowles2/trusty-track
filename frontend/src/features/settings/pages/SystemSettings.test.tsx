// @vitest-environment jsdom
import '../../../setupTests';
import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, cleanup, fireEvent, waitFor, within } from '@testing-library/react';
import SystemSettings from './SystemSettings';
import { MemoryRouter } from 'react-router-dom';
import { AlertProvider } from '../../../context/AlertContext';
import { print } from 'graphql';

/**
 * The document a `useMutation` mock was handed, as text.
 *
 * This page's own documents are plain template literals; the Lane outage panel
 * it renders uses urql's `gql` tag, which yields a DocumentNode with no
 * `.includes`. Normalising here rather than at each call site.
 */
const documentText = (query: unknown): string =>
    typeof query === 'string' ? query : print(query as Parameters<typeof print>[0]);
import { useQuery, useMutation } from 'urql';

/**
 * Open one of the settings sections.
 *
 * A configured install shows one section at a time behind a nav down the left
 * (the first run does not — it is a wizard, and shows the lot). So a test
 * about a track, a lane or the backup panel has to say where it is looking.
 */
const openSection = async (id: 'general' | 'appearance' | 'access' | 'tracks' | 'advanced' | 'backup') => {
    const user = (await import('@testing-library/user-event')).default.setup();
    await user.click(await screen.findByTestId(`settings-nav-${id}`));
};

// Mock urql
vi.mock('urql', async (importOriginal) => {
    const actual = await importOriginal<typeof import('urql')>();
    return {
        ...actual,
        useQuery: vi.fn(),
        useMutation: vi.fn(),
    };
});

// Cleanup after each test
afterEach(() => {
    cleanup();
    vi.clearAllMocks();
});

const mockNavigate = vi.fn();
vi.mock('react-router-dom', async () => {
    const actual = await vi.importActual('react-router-dom');
    return {
        ...actual,
        useNavigate: () => mockNavigate,
    };
});

describe('SystemSettings', () => {
    it('allows adding and removing tracks', async () => {
        (useQuery as any).mockReturnValue([{
            data: { initialConfig: { initialized: false, organizationName: '', tracks: [] } },
            fetching: false,
            error: null
        }, vi.fn()]);
        (useMutation as any).mockReturnValue([{ fetching: false }, vi.fn()]);

        // AlertProvider because the Backup panel reports a failed download or
        // restore through it; the app wraps every route the same way.
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>
        );

        // Initially one track - wait for loading to finish
        expect(await screen.findByPlaceholderText('e.g. Main Track')).toBeInTheDocument();

        // Add another track
        const addButton = screen.getByText('+ Add Another Track');
        fireEvent.click(addButton);

        // Should now have two track name inputs
        const trackInputs = screen.getAllByPlaceholderText('e.g. Main Track');
        expect(trackInputs.length).toBe(2);

        // Remove the first track
        const removeButtons = screen.getAllByTitle('Remove Track');
        fireEvent.click(removeButtons[0]);

        // Should be back to one
        expect(screen.getAllByPlaceholderText('e.g. Main Track').length).toBe(1);
    });

    it('enforces at least one track', async () => {
        (useQuery as any).mockReturnValue([{
            data: { initialConfig: { initialized: false, organizationName: '', tracks: [] } },
            fetching: false,
            error: null
        }, vi.fn()]);
        (useMutation as any).mockReturnValue([{ fetching: false }, vi.fn()]);

        // AlertProvider because the Backup panel reports a failed download or
        // restore through it; the app wraps every route the same way.
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>
        );

        // Wait for loading
        await screen.findByPlaceholderText('e.g. Main Track');

        // Try to remove the only track - there should be no remove button if only one track
        expect(screen.queryByTitle('Remove Track')).not.toBeInTheDocument();

        // Add one, then remove one
        fireEvent.click(screen.getByText('+ Add Another Track'));
        expect(screen.getAllByTitle('Remove Track').length).toBe(2);

        fireEvent.click(screen.getAllByTitle('Remove Track')[0]);
        expect(screen.queryByTitle('Remove Track')).not.toBeInTheDocument();
    });

    it('submits correctly with multiple tracks', async () => {
        (useQuery as any).mockReturnValue([{
            data: { initialConfig: { initialized: false, organizationName: '', tracks: [] } },
            fetching: false,
            error: null
        }, vi.fn()]);

        const mockCreateMutation = vi.fn().mockResolvedValue({ data: { createInitialConfig: { initialized: true } } });
        (useMutation as any).mockImplementation((query: any) =>
            documentText(query).includes('mutation CreateInitialConfig')
                ? [{ fetching: false }, mockCreateMutation]
                : [{ fetching: false }, vi.fn()],
        );

        const user = (await import('@testing-library/user-event')).default.setup();

        // AlertProvider because the Backup panel reports a failed download or
        // restore through it; the app wraps every route the same way.
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>
        );

        await user.type(await screen.findByLabelText('Organization Name'), 'Test Pack');

        // Edit first track
        const trackNameInputs = screen.getAllByPlaceholderText('e.g. Main Track');
        await user.clear(trackNameInputs[0]);
        await user.type(trackNameInputs[0], 'Fast Track');

        // Add second track
        await user.click(screen.getByText('+ Add Another Track'));
        // Wait for new input to appear
        await waitFor(() => expect(screen.getAllByPlaceholderText('e.g. Main Track').length).toBe(2));

        const newTrackNameInputs = screen.getAllByPlaceholderText('e.g. Main Track');
        await user.clear(newTrackNameInputs[1]);
        await user.type(newTrackNameInputs[1], 'Slow Track');

        await user.click(screen.getByText('Save Settings'));

        expect(mockCreateMutation).toHaveBeenCalledWith({
            config: {
                organizationName: 'Test Pack',
                // `debugMode` and the two theme fields are no longer part of
                // this payload at all (#1079, #1080) — `setDebugMode`/
                // `setThemes` are their own mutations now; see the test
                // below for those.
                //
                // The name-display picker's own default (#552) — full names,
                // sent as an ordinary explicit value the same way the themes
                // above are.
                nameDisplay: 'FULL',
                // Stored replay clips (#177 stage 2) — off, and the
                // retention boxes were never touched, so both bounds are
                // "leave alone" said explicitly, the same shape as
                // `clearTerminology` just below.
                keepReplays: false,
                telemetryEnabled: true,
                clearReplayRetentionHeats: true,
                clearReplayRetentionMb: true,
                // The terminology checkbox was never touched, so this is
                // "leave it null" said explicitly — the same shape as
                // `clearWeightLimit` (#496 stage 3).
                clearTerminology: true,
                tracks: [
                    // A fake timer carries no model: it is chosen by transport, and a model
                    // travelling with one would linger unseen if the operator switched back.
                    // Neither track has an id yet — both were added on this screen, before
                    // ever being saved (#318).
                    { id: null, name: 'Fast Track', laneCount: 3, lengthFeet: 40, timerType: 'FAKE', serialPort: null, timerProfile: null, remoteStartInstalled: false, reverseLanes: false, scaleRatio: 25, showScaleSpeed: true, laneColors: [] },
                    { id: null, name: 'Slow Track', laneCount: 3, lengthFeet: 40, timerType: 'FAKE', serialPort: null, timerProfile: null, remoteStartInstalled: false, reverseLanes: false, scaleRatio: 25, showScaleSpeed: true, laneColors: [] }
                ]
            }
        });

        await waitFor(() => {
            expect(mockNavigate).toHaveBeenCalledWith('/');
        });
    });
    it('saves a backend-connected track with no serial port, so the server can find it', async () => {
        // The serial port field used to be `required`, which made the whole
        // auto-detection path unreachable from the UI: the operator could not
        // submit the form without typing a device path, which is the thing
        // probing exists to avoid (issue #89).
        const user = (await import('@testing-library/user-event')).default.setup();
        const mockCreateMutation = vi.fn().mockResolvedValue({ data: {} });

        (useQuery as any).mockReturnValue([{
            data: { initialConfig: { initialized: false, organizationName: '', tracks: [] } },
            fetching: false,
            error: null
        }, vi.fn()]);
        (useMutation as any).mockImplementation((query: any) =>
            documentText(query).includes('mutation CreateInitialConfig')
                ? [{ fetching: false }, mockCreateMutation]
                : [{ fetching: false }, vi.fn()],
        );

        // AlertProvider because the Backup panel reports a failed download or
        // restore through it; the app wraps every route the same way.
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>
        );

        await user.type(await screen.findByLabelText('Organization Name'), 'Test Pack');

        const timerType = screen.getByDisplayValue('Fake Timer (Simulated — for practice)');
        await user.selectOptions(timerType, 'AUTO_DETECT_BACKEND');

        // The field appears, and is left empty.
        const port = await screen.findByPlaceholderText('Leave blank to detect automatically');
        expect(port).not.toBeRequired();
        expect(port).toHaveValue('');

        await user.click(screen.getByText('Save Settings'));

        await waitFor(() => expect(mockCreateMutation).toHaveBeenCalled());
        const { config } = mockCreateMutation.mock.calls[0][0];
        expect(config.tracks[0].timerType).toBe('AUTO_DETECT_BACKEND');
        expect(config.tracks[0].serialPort).toBeFalsy();

        // First run finishes by landing on Home. Waiting for it here (rather
        // than leaving the submit's own 100ms settle-then-navigate as a
        // floating promise) is what keeps that later `navigate('/')` call
        // from firing during whichever test happens to run next.
        await waitFor(() => expect(mockNavigate).toHaveBeenCalledWith('/'));
    });

    it('writes a freshly-set operator PIN before setDebugMode/setThemes fire, so neither is refused (#1079, #1080)', async () => {
        // Reproduces a real CI break: `setDebugMode`/`setThemes` fired with
        // whatever PIN this device was using *before* the save — blank, on
        // an unsecured first-run install — and the moment `createInitialConfig`
        // sets a real operator PIN, `resolve_role` stops treating an
        // unauthenticated caller as OPERATOR. Both mutations were refused
        // with "needs the operator PIN" on the very call that had just set
        // it, which `screenshot-first-run.spec.ts` caught downstream as a
        // refused `createRace` once the wizard never actually finished.
        (useQuery as any).mockReturnValue([{
            data: { initialConfig: { initialized: false, organizationName: '', tracks: [] } },
            fetching: false,
            error: null
        }, vi.fn()]);

        const mockCreateMutation = vi.fn().mockResolvedValue({ data: { createInitialConfig: { initialized: true } } });
        const pinAtCallTime: (string | null)[] = [];
        const recordPin = () => {
            pinAtCallTime.push(window.localStorage.getItem('trustytrack.pin'));
            return Promise.resolve({ data: {} });
        };
        const mockSetDebugMode = vi.fn().mockImplementation(recordPin);
        const mockSetThemes = vi.fn().mockImplementation(recordPin);
        (useMutation as any).mockImplementation((query: any) => {
            const text = documentText(query);
            if (text.includes('mutation CreateInitialConfig')) return [{ fetching: false }, mockCreateMutation];
            if (text.includes('mutation SetDebugMode')) return [{ fetching: false }, mockSetDebugMode];
            if (text.includes('mutation SetThemes')) return [{ fetching: false }, mockSetThemes];
            return [{ fetching: false }, vi.fn()];
        });

        const user = (await import('@testing-library/user-event')).default.setup();
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>
        );

        await user.type(await screen.findByLabelText('Organization Name'), 'Test Pack');
        await user.type(screen.getByLabelText('Operator PIN'), '1234');

        await user.click(screen.getByText('Save Settings'));

        await waitFor(() => expect(mockSetDebugMode).toHaveBeenCalled());
        await waitFor(() => expect(mockSetThemes).toHaveBeenCalled());
        // Neither call happened before the PIN this save just set was
        // already in this device's own storage.
        expect(pinAtCallTime).toEqual(['1234', '1234']);
    });
});

describe('the mutation matcher beside a gql-tagged mutation', () => {
    afterEach(cleanup);

    // A saved track mounts TrackRecords, which calls `useMutation` with a
    // `gql`-tagged DocumentNode rather than this page's own template-literal
    // strings. A matcher that calls `query.includes(...)` directly throws
    // `query.includes is not a function` the instant that mounts — normalising
    // through `documentText` first is what lets both kinds of document share a
    // fixture.

    it('still resolves the right mutation once a saved track joins the fixture', async () => {
        const mockUpdate = vi.fn().mockResolvedValue({ data: { updateInitialConfig: { initialized: true } } });
        (useQuery as any).mockReturnValue([{
            data: {
                initialConfig: {
                    initialized: true,
                    organizationName: 'Pack 42',
                    debugMode: false,
                    tracks: [
                        { id: 1, name: 'Main Track', laneCount: 4, lengthFeet: 40, timerType: 'FAKE', serialPort: null, timerProfile: null, remoteStartInstalled: false, historicalRecords: [] },
                    ],
                },
            },
            fetching: false,
            error: null,
        }, vi.fn()]);
        (useMutation as any).mockImplementation((query: any) =>
            documentText(query).includes('mutation UpdateInitialConfig')
                ? [{ fetching: false }, mockUpdate]
                : [{ fetching: false }, vi.fn()],
        );

        const user = (await import('@testing-library/user-event')).default.setup();

        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('tracks');
        await user.click(screen.getByText('Save Settings'));

        await waitFor(() => expect(mockUpdate).toHaveBeenCalled());
    });
});

describe('Save Settings stays on the page once the install is already configured (#1003)', () => {
    it('shows the saved toast and does not navigate to Home', async () => {
        const mockUpdate = vi.fn().mockResolvedValue({ data: { updateInitialConfig: { initialized: true } } });
        (useQuery as any).mockReturnValue([{
            data: {
                initialConfig: {
                    initialized: true,
                    organizationName: 'Pack 42',
                    debugMode: false,
                    tracks: [
                        { id: 1, name: 'Main Track', laneCount: 4, lengthFeet: 40, timerType: 'FAKE', serialPort: null, timerProfile: null, remoteStartInstalled: false, historicalRecords: [] },
                    ],
                },
            },
            fetching: false,
            error: null,
        }, vi.fn()]);
        (useMutation as any).mockImplementation((query: any) =>
            documentText(query).includes('mutation UpdateInitialConfig')
                ? [{ fetching: false }, mockUpdate]
                : [{ fetching: false }, vi.fn()],
        );

        const user = (await import('@testing-library/user-event')).default.setup();

        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('tracks');
        await user.click(screen.getByText('Save Settings'));

        await waitFor(() => expect(mockUpdate).toHaveBeenCalled());
        await waitFor(() => expect(screen.getByText('Settings saved')).toBeInTheDocument());

        expect(mockNavigate).not.toHaveBeenCalled();
    });
});

describe('a saved track with no length', () => {
    it('stays editable rather than blocking the whole form', async () => {
        // `lengthFeet` is nullable on the server and `createTrack` does not
        // require it, so a track can legitimately have none. The input is
        // `required`, so a null rendered an empty box and the form silently
        // refused to submit — every other setting on the page along with it,
        // and nothing on screen naming the track at fault.
        //
        // The submit handler already treated a missing length as 40. The form
        // now shows that rather than contradicting it.
        (useQuery as any).mockReturnValue([{
            data: {
                initialConfig: {
                    initialized: true,
                    organizationName: 'Pack 42',
                    debugMode: false,
                    tracks: [
                        { id: 1, name: 'Main Track', laneCount: 4, lengthFeet: 40, timerType: 'FAKE', serialPort: null, timerProfile: null, remoteStartInstalled: false },
                        // Created through the API, which does not ask for a length.
                        { id: 2, name: 'Second Track', laneCount: 6, lengthFeet: null, timerType: 'FAKE', serialPort: null, timerProfile: null, remoteStartInstalled: false },
                    ],
                },
            },
            fetching: false,
            error: null,
        }, vi.fn()]);

        const mockUpdate = vi.fn().mockResolvedValue({ data: { updateInitialConfig: { initialized: true } } });
        (useMutation as any).mockImplementation((query: any) =>
            documentText(query).includes('mutation UpdateInitialConfig')
                ? [{ fetching: false }, mockUpdate]
                : [{ fetching: false }, vi.fn()],
        );

        const user = (await import('@testing-library/user-event')).default.setup();

        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('tracks');

        const lengths = await screen.findAllByLabelText('Length (Feet)');
        expect((lengths[1] as HTMLInputElement).value).toBe('40');
        // The whole point: nothing on the form is blocking submission.
        expect(document.querySelector('form')!.checkValidity()).toBe(true);

        await user.click(screen.getByText('Save Settings'));

        await waitFor(() => expect(mockUpdate).toHaveBeenCalled());
        expect(mockUpdate.mock.calls[0][0].config.tracks[1].lengthFeet).toBe(40);
    });
});

describe('removing a track from the middle of the list', () => {
    afterEach(cleanup);

    it('sends the surviving tracks by id, not by their new position (#318)', async () => {
        // The server matches a submitted track to its database row by id
        // (#318). Sending no id — the old, position-based behaviour — for a
        // track that already has one would have the server update whichever
        // row now sits at that position, silently renaming and
        // reconfiguring it.
        (useQuery as any).mockReturnValue([{
            data: {
                initialConfig: {
                    initialized: true,
                    organizationName: 'Pack 42',
                    debugMode: false,
                    tracks: [
                        { id: 1, name: 'Track A', laneCount: 4, lengthFeet: 40, timerType: 'FAKE', serialPort: null, timerProfile: null, remoteStartInstalled: false },
                        { id: 2, name: 'Track B', laneCount: 3, lengthFeet: 40, timerType: 'FAKE', serialPort: null, timerProfile: null, remoteStartInstalled: false },
                        { id: 3, name: 'Track C', laneCount: 2, lengthFeet: 40, timerType: 'FAKE', serialPort: null, timerProfile: null, remoteStartInstalled: false },
                    ],
                },
            },
            fetching: false,
            error: null,
        }, vi.fn()]);

        const mockUpdate = vi.fn().mockResolvedValue({ data: { updateInitialConfig: { initialized: true } } });
        (useMutation as any).mockImplementation((query: any) =>
            documentText(query).includes('mutation UpdateInitialConfig')
                ? [{ fetching: false }, mockUpdate]
                : [{ fetching: false }, vi.fn()],
        );

        const user = (await import('@testing-library/user-event')).default.setup();

        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('tracks');

        // Remove Track B, the middle one.
        const removeButtons = await screen.findAllByTitle('Remove Track');
        await user.click(removeButtons[1]);

        await user.click(screen.getByText('Save Settings'));

        await waitFor(() => expect(mockUpdate).toHaveBeenCalled());
        const sentTracks = mockUpdate.mock.calls[0][0].config.tracks;
        expect(sentTracks).toHaveLength(2);
        expect(sentTracks[0]).toMatchObject({ id: 1, name: 'Track A' });
        expect(sentTracks[1]).toMatchObject({ id: 3, name: 'Track C' });
    });
});

describe('lanes out of service', () => {
    afterEach(cleanup);

    // It belongs to a track, so it lives in that track's card. It was briefly
    // its own section at the foot of the page, which meant repeating the
    // track's name to say which track it meant.

    const configuredWith = (tracks: unknown[]) => {
        (useQuery as any).mockReturnValue([{
            data: {
                initialConfig: {
                    initialized: true,
                    organizationName: 'Pack 42',
                    debugMode: false,
                    tracks,
                },
            },
            fetching: false,
            error: null,
        }, vi.fn()]);
        (useMutation as any).mockReturnValue([{ fetching: false }, vi.fn()]);
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );
    };

    it('offers a control per lane of a saved track', async () => {
        configuredWith([
            { id: 1, name: 'Main Track', laneCount: 3, lengthFeet: 40, timerType: 'FAKE', serialPort: null, timerProfile: null, remoteStartInstalled: false, laneOutages: [2] },
        ]);

        await openSection('tracks');

        expect(await screen.findByLabelText('Lane 1 works')).toBeChecked();
        expect(screen.getByLabelText('Lane 2 works')).not.toBeChecked();
        expect(screen.getByLabelText('Lane 3 works')).toBeChecked();
    });

    it('leads with how many lanes are left', async () => {
        configuredWith([
            { id: 1, name: 'Main Track', laneCount: 4, lengthFeet: 40, timerType: 'FAKE', serialPort: null, timerProfile: null, remoteStartInstalled: false, laneOutages: [3] },
        ]);

        await openSection('tracks');

        expect(
            await screen.findByText(/3 of 4 lanes in use — Lane 3 out of service/),
        ).toBeInTheDocument();
    });

    it('is absent from a track that has not been saved yet', async () => {
        // No id, so nothing to set an outage against — and a track that does
        // not exist cannot have a broken lane.
        configuredWith([
            { id: 1, name: 'Main Track', laneCount: 2, lengthFeet: 40, timerType: 'FAKE', serialPort: null, timerProfile: null, remoteStartInstalled: false, laneOutages: [] },
        ]);
        const user = (await import('@testing-library/user-event')).default.setup();

        await openSection('tracks');
        await user.click(await screen.findByText('+ Add Another Track'));

        // Still only the saved track's two lanes.
        expect(screen.getAllByLabelText(/^Lane \d+ works$/)).toHaveLength(2);
    });
});

describe('checking one track\'s timer', () => {
    afterEach(cleanup);

    const configuredWith = (tracks: unknown[]) => {
        (useQuery as any).mockReturnValue([{
            data: {
                initialConfig: {
                    initialized: true,
                    organizationName: 'Pack 42',
                    debugMode: false,
                    tracks,
                },
            },
            fetching: false,
            error: null,
        }, vi.fn()]);
        (useMutation as any).mockReturnValue([{ fetching: false }, vi.fn()]);
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );
    };

    const saved = (over: Record<string, unknown> = {}) => ({
        id: 4, name: 'Main Track', laneCount: 4, lengthFeet: 40, timerType: 'FAKE',
        serialPort: null, timerProfile: null, remoteStartInstalled: false, ...over,
    });

    it('links from the track to that track on the diagnostics page', async () => {
        // "Is my timer working" is about one timer, so the way in is on that
        // timer's card — and it carries the track, or a multi-track venue
        // lands on a page of panels and has to guess which is theirs.
        configuredWith([saved()]);
        await openSection('tracks');

        expect(screen.getByRole('link', { name: /check this timer/i })).toHaveAttribute(
            'href',
            '/timer-check#timer-4',
        );
    });

    it('is absent from a track that has not been saved yet', async () => {
        // No id, so nothing to point at — the same rule the lanes and records
        // panels follow.
        configuredWith([saved()]);
        const user = (await import('@testing-library/user-event')).default.setup();
        await openSection('tracks');

        await user.click(screen.getByText('+ Add Another Track'));

        expect(screen.getAllByRole('link', { name: /check this timer/i })).toHaveLength(1);
    });
});

describe('the Backup panel', () => {
    afterEach(cleanup);

    // Rendered here rather than only in its own file because the failure this
    // guards against is the panel not reaching the page at all — a bad import
    // or a wrong condition, which #15 showed passes tsc, eslint and every unit
    // test while the screen shows nothing.

    it('is offered once there is something to back up', async () => {
        (useQuery as any).mockReturnValue([{
            data: {
                initialConfig: {
                    initialized: true,
                    organizationName: 'Pack 42',
                    debugMode: false,
                    tracks: [
                        { id: 1, name: 'Main Track', laneCount: 4, lengthFeet: 40, timerType: 'FAKE', serialPort: null, timerProfile: null, remoteStartInstalled: false },
                    ],
                },
            },
            fetching: false,
            error: null,
        }, vi.fn()]);
        (useMutation as any).mockReturnValue([{ fetching: false }, vi.fn()]);

        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('backup');

        expect(
            await screen.findByRole('button', { name: /download a backup/i }),
        ).toBeInTheDocument();
    });

    it('opens straight onto Backup when the URL names it (#1024)', async () => {
        // `BackupPanel.tsx` sets `?section=backup` on the URL right before a
        // restore's own reload, since a plain reload has nothing else to
        // remember which section the operator was on — landing back on
        // General otherwise, with nothing on screen saying the restore
        // happened.
        (useQuery as any).mockReturnValue([{
            data: {
                initialConfig: {
                    initialized: true,
                    organizationName: 'Pack 42',
                    debugMode: false,
                    tracks: [
                        { id: 1, name: 'Main Track', laneCount: 4, lengthFeet: 40, timerType: 'FAKE', serialPort: null, timerProfile: null, remoteStartInstalled: false },
                    ],
                },
            },
            fetching: false,
            error: null,
        }, vi.fn()]);
        (useMutation as any).mockReturnValue([{ fetching: false }, vi.fn()]);

        render(
            <MemoryRouter initialEntries={['/system-settings?section=backup']}>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        // No `openSection('backup')` click — the URL alone should land here.
        expect(
            await screen.findByRole('button', { name: /download a backup/i }),
        ).toBeInTheDocument();
    });

    it('is absent on the first run, when there is nothing to replace', async () => {
        (useQuery as any).mockReturnValue([{
            data: { initialConfig: { initialized: false, tracks: [] } },
            fetching: false,
            error: null,
        }, vi.fn()]);
        (useMutation as any).mockReturnValue([{ fetching: false }, vi.fn()]);

        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await screen.findByPlaceholderText('e.g. Main Track');
        expect(screen.queryByRole('button', { name: /restore from a backup/i })).toBeNull();
    });
});

describe('the settings sections', () => {
    afterEach(cleanup);

    const renderWith = (initialConfig: Record<string, unknown>) => {
        (useQuery as any).mockReturnValue([{
            data: { initialConfig },
            fetching: false,
            error: null,
        }, vi.fn()]);
        (useMutation as any).mockReturnValue([{ fetching: false }, vi.fn()]);
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );
    };

    const configured = {
        initialized: true,
        organizationName: 'Pack 42',
        debugMode: false,
        tracks: [
            { id: 1, name: 'Main Track', laneCount: 4, lengthFeet: 40, timerType: 'FAKE', serialPort: null, timerProfile: null, remoteStartInstalled: false },
        ],
    };

    it('shows the whole form at once on the first run, Debugging Mode included', async () => {
        // A wizard is not sectioned. Somebody who has never seen the app is
        // not going to go looking for the two fields they have not filled in
        // — and that includes Debugging Mode (#659), which still has to
        // appear somewhere in the one-page wizard even though it now lives
        // in its own section on a configured install.
        renderWith({ initialized: false, organizationName: '', tracks: [] });

        expect(await screen.findByLabelText('Organization Name')).toBeInTheDocument();
        expect(screen.getByPlaceholderText('e.g. Main Track')).toBeInTheDocument();
        expect(screen.getByLabelText('Operator PIN')).toBeInTheDocument();
        expect(screen.getByLabelText('Troubleshooting Mode')).toBeInTheDocument();
        expect(screen.queryByTestId('settings-nav')).toBeNull();
    });

    it('puts Tracks ahead of the collapsed Look & sound section on the first run (#851)', async () => {
        // The two fields that change anything before a heat runs are the
        // organization's name and a track's lane count. Twenty-three theme
        // swatches and a three-panel preview used to sit between them and
        // "Access" — this pins that Tracks now comes first, and that
        // Look & sound's bulk sits behind a closed disclosure so it is
        // still reachable (the wizard still "shows the lot") without
        // competing with the track question for a first-timer's attention.
        renderWith({ initialized: false, organizationName: '', tracks: [] });

        const tracksPanel = await screen.findByTestId('tracks-panel');
        const appearancePanel = screen.getByTestId('appearance-panel');
        const accessPanel = screen.getByTestId('access-panel');

        // Document order: general, tracks, access, appearance, advanced.
        expect(
            tracksPanel.compareDocumentPosition(appearancePanel) & Node.DOCUMENT_POSITION_FOLLOWING,
        ).toBeTruthy();
        expect(
            tracksPanel.compareDocumentPosition(accessPanel) & Node.DOCUMENT_POSITION_FOLLOWING,
        ).toBeTruthy();
        expect(
            accessPanel.compareDocumentPosition(appearancePanel) & Node.DOCUMENT_POSITION_FOLLOWING,
        ).toBeTruthy();

        // Still every field, just not open by default: the swatches are in
        // the document (a first-timer can still meet the setting) but not
        // visible until the disclosure is opened.
        const swatch = screen.getByTestId('app-theme-option-field-uniform');
        expect(swatch).not.toBeVisible();

        await fireEvent.click(screen.getByText(/Look & sound/));
        expect(swatch).toBeVisible();
    });

    it('keeps the Replays block behind its own closed disclosure on the first run (#1298)', async () => {
        // Advanced renders inline on the wizard, with no nav — but an
        // off-by-default *storage* option sitting in plain view on a
        // section whose own blurb says "not for a first look" reads as a
        // decision the wizard is asking for. A closed `<details>`, the
        // same shape Look & sound's own disclosure uses, keeps it in the
        // document (a first-timer can still meet the setting) without
        // competing for attention. Debugging Mode is unaffected — an
        // ordinary boolean with no such hazard.
        renderWith({ initialized: false, organizationName: '', tracks: [] });

        expect(await screen.findByLabelText('Troubleshooting Mode')).toBeVisible();
        const checkbox = screen.getByTestId('keep_replays');
        expect(checkbox).not.toBeVisible();

        await fireEvent.click(screen.getByText(/Replays — keep finish-line clips/));
        expect(checkbox).toBeVisible();
    });

    it('shows one section at a time once the install is configured', async () => {
        renderWith(configured);

        expect(await screen.findByTestId('settings-nav')).toBeInTheDocument();
        // General is where it opens.
        expect(screen.getByLabelText('Organization Name')).toBeInTheDocument();
        expect(screen.queryByLabelText('Track Name')).toBeNull();
        expect(screen.queryByRole('button', { name: /download a backup/i })).toBeNull();

        await openSection('tracks');
        expect(screen.getByLabelText('Track Name')).toBeInTheDocument();
        expect(screen.queryByLabelText('Organization Name')).toBeNull();
    });

    it('keeps Debugging Mode out of General, in its own Advanced section (#659)', async () => {
        // It used to sit at the foot of General, which put it near the top
        // of the whole page once the page was sectioned — an operator opening
        // Settings landed on the one control most likely to confuse them.
        renderWith(configured);

        expect(await screen.findByTestId('settings-nav')).toBeInTheDocument();
        expect(screen.getByTestId('settings-nav-advanced')).toBeInTheDocument();
        // General is on screen (it is where the nav opens) and does not hold it.
        expect(screen.getByTestId('general-panel')).toBeInTheDocument();
        expect(screen.queryByLabelText('Troubleshooting Mode')).toBeNull();

        await openSection('advanced');
        expect(screen.getByLabelText('Troubleshooting Mode')).toBeInTheDocument();
        expect(screen.queryByTestId('general-panel')).toBeNull();
    });

    it('renames the nav entry to "Look & sound" (#1298) — sound is not appearance, and the test id and blurb stay put', async () => {
        // The section id (`appearance`) and every test id (`settings-nav-
        // appearance`, `appearance-panel`) are unchanged — they are not
        // user-facing, and renaming them would churn every spec in this
        // file and several e2e ones for nothing. Only the label an operator
        // reads changes.
        renderWith(configured);

        expect(await screen.findByTestId('settings-nav-appearance')).toHaveTextContent('Look & sound');
    });

    it('keeps Sound effects inside the renamed Look & sound panel, after the three theme pickers (#1298)', async () => {
        renderWith(configured);

        await openSection('appearance');

        const appearancePanel = screen.getByTestId('appearance-panel');
        expect(within(appearancePanel).getByTestId('sound-settings-section')).toBeInTheDocument();
    });

    it('moves Replays out of Look & sound and into Advanced, beside Debugging Mode (#1298)', async () => {
        // The block itself, its test ids and its behaviour are unchanged —
        // only which section renders it. Stored clips are disk storage, not
        // a look or a sound.
        renderWith(configured);

        await openSection('appearance');
        expect(screen.queryByTestId('replay-retention-fields')).not.toBeInTheDocument();

        await openSection('advanced');
        const advancedPanel = screen.getByTestId('advanced-panel');
        expect(within(advancedPanel).getByTestId('replay-retention-fields')).toBeInTheDocument();
        expect(within(advancedPanel).getByLabelText('Troubleshooting Mode')).toBeInTheDocument();
    });

    it('renders the Replays block inline on the sectioned page, not behind a disclosure (#1298)', async () => {
        // The closed-by-default `<details>` is a wizard-only concession —
        // an operator who has already opened Advanced from the nav asked
        // to be here, the same reasoning Look & sound's own disclosure is
        // skipped for once the install is configured.
        renderWith(configured);

        await openSection('advanced');
        expect(screen.queryByText(/Replays — keep finish-line clips/)).toBeNull();
        expect(screen.getByTestId('keep_replays')).toBeVisible();
    });

    it('the Advanced checkbox saves through setDebugMode, and the save payload carries none of the three split-out fields (#1079, #1080)', async () => {
        const mockUpdate = vi.fn().mockResolvedValue({ data: {} });
        const mockSetDebugMode = vi.fn().mockResolvedValue({ data: {} });
        const mockSetThemes = vi.fn().mockResolvedValue({ data: {} });
        (useQuery as any).mockReturnValue([{
            data: { initialConfig: configured },
            fetching: false,
            error: null,
        }, vi.fn()]);
        (useMutation as any).mockImplementation((query: any) => {
            const text = documentText(query);
            if (text.includes('mutation UpdateInitialConfig')) return [{ fetching: false }, mockUpdate];
            if (text.includes('mutation SetDebugMode')) return [{ fetching: false }, mockSetDebugMode];
            if (text.includes('mutation SetThemes')) return [{ fetching: false }, mockSetThemes];
            return [{ fetching: false }, vi.fn()];
        });

        const user = (await import('@testing-library/user-event')).default.setup();
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('advanced');
        await user.click(screen.getByLabelText('Troubleshooting Mode'));
        await user.click(screen.getByText('Save Settings'));

        await waitFor(() => expect(mockSetDebugMode).toHaveBeenCalledWith({ enabled: true }));
        await waitFor(() => expect(mockUpdate).toHaveBeenCalled());

        const sent = mockUpdate.mock.calls[0][0].config;
        expect(sent.debugMode).toBeUndefined();
        expect(sent.displayTheme).toBeUndefined();
        expect(sent.printablesTheme).toBeUndefined();
    });

    it('on an already-configured install, setting a fresh operator PIN sequences setDebugMode/setThemes after it is written, not concurrently (#1079, #1080)', async () => {
        // The identical hazard the wizard test above pins, reached from an
        // ordinary Settings save instead: this install had no PIN yet (every
        // caller was OPERATOR), the operator sets one here alongside
        // Debugging Mode, and `updateInitialConfig`'s own success is what
        // makes the new PIN real. Racing `setDebugMode`/`setThemes` against
        // it — the shape used when no PIN is changing — would send them
        // with this device's still-blank header.
        const mockUpdate = vi.fn().mockResolvedValue({ data: {} });
        const pinAtCallTime: (string | null)[] = [];
        const recordPin = () => {
            pinAtCallTime.push(window.localStorage.getItem('trustytrack.pin'));
            return Promise.resolve({ data: {} });
        };
        const mockSetDebugMode = vi.fn().mockImplementation(recordPin);
        const mockSetThemes = vi.fn().mockImplementation(recordPin);
        (useQuery as any).mockReturnValue([{
            data: { initialConfig: configured },
            fetching: false,
            error: null,
        }, vi.fn()]);
        (useMutation as any).mockImplementation((query: any) => {
            const text = documentText(query);
            if (text.includes('mutation UpdateInitialConfig')) return [{ fetching: false }, mockUpdate];
            if (text.includes('mutation SetDebugMode')) return [{ fetching: false }, mockSetDebugMode];
            if (text.includes('mutation SetThemes')) return [{ fetching: false }, mockSetThemes];
            return [{ fetching: false }, vi.fn()];
        });

        const user = (await import('@testing-library/user-event')).default.setup();
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('access');
        await user.type(screen.getByLabelText('Operator PIN'), '5678');
        await openSection('advanced');
        await user.click(screen.getByLabelText('Troubleshooting Mode'));
        await user.click(screen.getByText('Save Settings'));

        await waitFor(() => expect(mockSetDebugMode).toHaveBeenCalled());
        await waitFor(() => expect(mockSetThemes).toHaveBeenCalled());
        expect(pinAtCallTime).toEqual(['5678', '5678']);
    });

    it('keeps an edit made in a section that is no longer on screen', async () => {
        // The fields live on the page, not in the section, so switching is not
        // a discard — and one Save covers all three form sections.
        renderWith(configured);
        const user = (await import('@testing-library/user-event')).default.setup();

        const name = await screen.findByLabelText('Organization Name');
        await user.clear(name);
        await user.type(name, 'Pack 99');

        await openSection('tracks');
        await openSection('general');

        expect(screen.getByLabelText('Organization Name')).toHaveValue('Pack 99');
    });

    it('sends the operator to the section holding the problem', async () => {
        // The browser only validates what it is rendering, and with one
        // section on screen the offending field usually is not. Reporting
        // "Your organization needs a name" while showing the track form would
        // be a dead end.
        const mockUpdate = vi.fn().mockResolvedValue({ data: {} });
        (useQuery as any).mockReturnValue([{
            data: { initialConfig: { ...configured, organizationName: '' } },
            fetching: false,
            error: null,
        }, vi.fn()]);
        (useMutation as any).mockImplementation((query: any) =>
            documentText(query).includes('mutation UpdateInitialConfig')
                ? [{ fetching: false }, mockUpdate]
                : [{ fetching: false }, vi.fn()],
        );
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );
        const user = (await import('@testing-library/user-event')).default.setup();

        await openSection('tracks');
        await user.click(screen.getByText('Save Settings'));

        expect(await screen.findByText(/organization needs a name/i)).toBeInTheDocument();
        expect(screen.getByLabelText('Organization Name')).toBeInTheDocument();
        expect(mockUpdate).not.toHaveBeenCalled();
    });
});

describe('the Appearance section (#498)', () => {
    afterEach(() => {
        cleanup();
        window.localStorage.clear();
    });

    const configured = {
        initialized: true,
        organizationName: 'Pack 42',
        debugMode: false,
        displayTheme: 'MATCH_APP',
        printablesTheme: 'MATCH_APP',
        tracks: [
            { id: 1, name: 'Main Track', laneCount: 4, lengthFeet: 40, timerType: 'FAKE', serialPort: null, timerProfile: null, remoteStartInstalled: false },
        ],
    };

    it('opens on Field Uniform by default, with a live preview', async () => {
        (useQuery as any).mockReturnValue([{ data: { initialConfig: configured }, fetching: false, error: null }, vi.fn()]);
        (useMutation as any).mockReturnValue([{ fetching: false }, vi.fn()]);
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('appearance');

        expect(screen.getByTestId('app-theme-option-field-uniform')).toHaveAttribute('aria-pressed', 'true');
        expect(screen.getByTestId('display-theme-option-MATCH_APP')).toHaveAttribute('aria-pressed', 'true');
        expect(screen.getByTestId('printables-theme-option-MATCH_APP')).toHaveAttribute('aria-pressed', 'true');
        // The option's own label — renamed from "Match App theme" (#528),
        // which promised a relationship the Display/Printables surfaces
        // cannot deliver.
        expect(screen.getAllByText('Field Uniform (default)')).toHaveLength(2);
        expect(screen.queryByText('Match App theme')).toBeNull();
        // The App picker itself has no "Field Uniform (default)" option — it
        // already lists Field Uniform among the seven ordinary swatches.
        expect(screen.queryByTestId('app-theme-option-MATCH_APP')).toBeNull();
        expect(screen.getByTestId('appearance-preview')).toBeInTheDocument();
    });

    it('previews what the wall and the printer will actually render, not the App picker\'s own theme (#528)', async () => {
        // A device whose own App theme is Sawdust & Pine, with Display and
        // Printables both left on the default ("Field Uniform (default)",
        // stored as 'MATCH_APP'). Before #528 the preview resolved MATCH_APP
        // against the App picker's current value, so this scenario showed
        // Sawdust & Pine's Display/Printables palettes in Settings while the
        // actual wall display and printed page rendered Field Uniform's —
        // the exact preview-disagrees-with-reality bug the issue reports.
        window.localStorage.setItem('trustytrack.appTheme', 'sawdust-and-pine');
        (useQuery as any).mockReturnValue([{ data: { initialConfig: configured }, fetching: false, error: null }, vi.fn()]);
        (useMutation as any).mockReturnValue([{ fetching: false }, vi.fn()]);
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('appearance');

        expect(screen.getByTestId('appearance-preview-app')).toHaveAttribute('data-theme', 'sawdust-and-pine');
        // Both resolve to Field Uniform — what the wall/printer actually
        // show — not to the App panel's Sawdust & Pine.
        expect(screen.getByTestId('appearance-preview-display')).toHaveAttribute('data-theme', 'field-uniform');
        expect(screen.getByTestId('appearance-preview-printables')).toHaveAttribute('data-theme', 'field-uniform');
    });

    it('seeds the pickers from a saved install-wide theme', async () => {
        (useQuery as any).mockReturnValue([{
            data: { initialConfig: { ...configured, displayTheme: 'old-glory', printablesTheme: 'newsprint' } },
            fetching: false,
            error: null,
        }, vi.fn()]);
        (useMutation as any).mockReturnValue([{ fetching: false }, vi.fn()]);
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('appearance');

        expect(screen.getByTestId('display-theme-option-old-glory')).toHaveAttribute('aria-pressed', 'true');
        expect(screen.getByTestId('printables-theme-option-newsprint')).toHaveAttribute('aria-pressed', 'true');
    });

    it('sends the chosen Display/Printables theme through setThemes, never through updateInitialConfig, and stores the App theme only in localStorage', async () => {
        // `setThemes`, not `updateInitialConfig`, carries the two install-wide
        // theme fields now (#1080) — one writer per field, split out so the
        // demo can offer this control while refusing the rest of the form.
        const mockUpdate = vi.fn().mockResolvedValue({ data: {} });
        const mockSetThemes = vi.fn().mockResolvedValue({ data: {} });
        (useQuery as any).mockReturnValue([{ data: { initialConfig: configured }, fetching: false, error: null }, vi.fn()]);
        (useMutation as any).mockImplementation((query: any) =>
            documentText(query).includes('mutation UpdateInitialConfig')
                ? [{ fetching: false }, mockUpdate]
                : documentText(query).includes('mutation SetThemes')
                    ? [{ fetching: false }, mockSetThemes]
                    : [{ fetching: false }, vi.fn()],
        );
        const user = (await import('@testing-library/user-event')).default.setup();
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('appearance');
        await user.click(screen.getByTestId('app-theme-option-old-glory'));
        await user.click(screen.getByTestId('display-theme-option-under-the-lights'));
        await user.click(screen.getByTestId('printables-theme-option-clear-sight'));

        await user.click(screen.getByText('Save Settings'));

        await waitFor(() => expect(mockSetThemes).toHaveBeenCalled());
        expect(mockSetThemes).toHaveBeenCalledWith({
            displayTheme: 'under-the-lights',
            printablesTheme: 'clear-sight',
        });

        // The rest of the form's save no longer carries either field at all.
        await waitFor(() => expect(mockUpdate).toHaveBeenCalled());
        const sent = mockUpdate.mock.calls[0][0].config;
        expect(sent.displayTheme).toBeUndefined();
        expect(sent.printablesTheme).toBeUndefined();
        // Never sent — the App theme lives only on this device.
        expect(sent.appTheme).toBeUndefined();
        // Written before either mutation is even asked (#1080) — see the
        // demo-refusal test below for why that ordering is the point.
        await waitFor(() =>
            expect(window.localStorage.getItem('trustytrack.appTheme')).toBe('old-glory'),
        );
    });

    it('applies the App theme even when the save mutation is refused', async () => {
        // The demo refuses `updateInitialConfig` whole, but the App theme
        // needs no server round trip at all (#1080) — this is what proves
        // it no longer sits behind that mutation's own success.
        const mockUpdate = vi.fn().mockResolvedValue({
            error: {
                graphQLErrors: [{ message: 'updateInitialConfig is not available on the demo' }],
            },
        });
        const mockSetThemes = vi.fn().mockResolvedValue({ data: {} });
        (useQuery as any).mockReturnValue([{ data: { initialConfig: configured }, fetching: false, error: null }, vi.fn()]);
        (useMutation as any).mockImplementation((query: any) =>
            documentText(query).includes('mutation UpdateInitialConfig')
                ? [{ fetching: false }, mockUpdate]
                : documentText(query).includes('mutation SetThemes')
                    ? [{ fetching: false }, mockSetThemes]
                    : [{ fetching: false }, vi.fn()],
        );
        const user = (await import('@testing-library/user-event')).default.setup();
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('appearance');
        await user.click(screen.getByTestId('app-theme-option-old-glory'));

        await user.click(screen.getByText('Save Settings'));

        await waitFor(() => expect(mockUpdate).toHaveBeenCalled());
        // The refusal still surfaces to the operator.
        await screen.findByText('updateInitialConfig is not available on the demo');
        // But the App theme took effect anyway.
        expect(window.localStorage.getItem('trustytrack.appTheme')).toBe('old-glory');
    });

    it('offers per-device sound effects controls (#554)', async () => {
        (useQuery as any).mockReturnValue([{ data: { initialConfig: configured }, fetching: false, error: null }, vi.fn()]);
        (useMutation as any).mockReturnValue([{ fetching: false }, vi.fn()]);
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('appearance');
        expect(screen.getByTestId('sound-settings-section')).toBeInTheDocument();
        const toggle = screen.getByTestId('sound-master-toggle');
        expect(toggle).not.toBeChecked();
    });
});

describe('Terminology (#496 stage 3; #551 adds the vehicle term, and stage 4 of that issue its artwork)', () => {
    const configured = {
        initialized: true,
        organizationName: 'Pack 42',
        debugMode: false,
        displayTheme: 'MATCH_APP',
        printablesTheme: 'MATCH_APP',
        racingGroupSingular: null,
        racingGroupPlural: null,
        organizationSingular: null,
        organizationPlural: null,
        vehicleSingular: null,
        vehiclePlural: null,
        vehicleArtworkKey: null,
        tracks: [
            { id: 1, name: 'Main Track', laneCount: 4, lengthFeet: 40, timerType: 'FAKE', serialPort: null, timerProfile: null, remoteStartInstalled: false },
        ],
    };

    it('opens unchecked with no fields when nothing has been customized', async () => {
        (useQuery as any).mockReturnValue([{ data: { initialConfig: configured }, fetching: false, error: null }, vi.fn()]);
        (useMutation as any).mockReturnValue([{ fetching: false }, vi.fn()]);
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('general');

        expect(screen.getByLabelText('Use different words for “Den”, “Pack” and “Car”')).not.toBeChecked();
        expect(screen.queryByLabelText('One racing group (was “Den”)')).toBeNull();
        expect(screen.queryByLabelText('One vehicle (was “Car”)')).toBeNull();
        expect(screen.queryByLabelText('Vehicle picture')).toBeNull();
    });

    it('seeds the checkbox and fields from a saved override', async () => {
        (useQuery as any).mockReturnValue([{
            data: {
                initialConfig: {
                    ...configured,
                    racingGroupSingular: 'Class',
                    racingGroupPlural: 'Classes',
                    organizationSingular: 'Club',
                    organizationPlural: 'Clubs',
                    vehicleSingular: 'Rocket',
                    vehiclePlural: 'Rockets',
                    vehicleArtworkKey: 'rocket',
                },
            },
            fetching: false,
            error: null,
        }, vi.fn()]);
        (useMutation as any).mockReturnValue([{ fetching: false }, vi.fn()]);
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('general');

        expect(screen.getByLabelText('Use different words for “Den”, “Pack” and “Car”')).toBeChecked();
        expect(screen.getByLabelText('One racing group (was “Den”)')).toHaveValue('Class');
        expect(screen.getByLabelText('The organization itself (was “Pack”)')).toHaveValue('Club');
        expect(screen.getByLabelText('One vehicle (was “Car”)')).toHaveValue('Rocket');
        expect(screen.getByTestId('vehicle_artwork_key-option-rocket')).toHaveAttribute('aria-pressed', 'true');
    });

    it('seeds the checkbox when only the vehicle word has been customized', async () => {
        (useQuery as any).mockReturnValue([{
            data: {
                initialConfig: {
                    ...configured,
                    vehicleSingular: 'Boat',
                    vehiclePlural: 'Boats',
                },
            },
            fetching: false,
            error: null,
        }, vi.fn()]);
        (useMutation as any).mockReturnValue([{ fetching: false }, vi.fn()]);
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('general');

        expect(screen.getByLabelText('Use different words for “Den”, “Pack” and “Car”')).toBeChecked();
        expect(screen.getByLabelText('One vehicle (was “Car”)')).toHaveValue('Boat');
    });

    it('seeds the checkbox when only the vehicle artwork has been customized (#551, stage 4)', async () => {
        (useQuery as any).mockReturnValue([{
            data: {
                initialConfig: {
                    ...configured,
                    vehicleArtworkKey: 'boat',
                },
            },
            fetching: false,
            error: null,
        }, vi.fn()]);
        (useMutation as any).mockReturnValue([{ fetching: false }, vi.fn()]);
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('general');

        expect(screen.getByLabelText('Use different words for “Den”, “Pack” and “Car”')).toBeChecked();
        expect(screen.getByTestId('vehicle_artwork_key-option-boat')).toHaveAttribute('aria-pressed', 'true');
        // The word stays the built-in default — the picture is an
        // independent column, not derived from the word (#551, stage 4).
        expect(screen.getByLabelText('One vehicle (was “Car”)')).toHaveValue('Car');
    });

    it('sends clearTerminology when the box is left unchecked', async () => {
        const mockUpdate = vi.fn().mockResolvedValue({ data: {} });
        (useQuery as any).mockReturnValue([{ data: { initialConfig: configured }, fetching: false, error: null }, vi.fn()]);
        (useMutation as any).mockImplementation((query: any) =>
            documentText(query).includes('mutation UpdateInitialConfig')
                ? [{ fetching: false }, mockUpdate]
                : [{ fetching: false }, vi.fn()],
        );
        const user = (await import('@testing-library/user-event')).default.setup();
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('general');
        await user.click(screen.getByText('Save Settings'));

        await waitFor(() => expect(mockUpdate).toHaveBeenCalled());
        const sent = mockUpdate.mock.calls[0][0].config;
        expect(sent.clearTerminology).toBe(true);
        expect(sent.racingGroupSingular).toBeUndefined();
        expect(sent.vehicleSingular).toBeUndefined();
        expect(sent.vehicleArtworkKey).toBeUndefined();
    });

    it('sends the seven words, and no clearTerminology, once the box is checked', async () => {
        const mockUpdate = vi.fn().mockResolvedValue({ data: {} });
        (useQuery as any).mockReturnValue([{ data: { initialConfig: configured }, fetching: false, error: null }, vi.fn()]);
        (useMutation as any).mockImplementation((query: any) =>
            documentText(query).includes('mutation UpdateInitialConfig')
                ? [{ fetching: false }, mockUpdate]
                : [{ fetching: false }, vi.fn()],
        );
        const user = (await import('@testing-library/user-event')).default.setup();
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('general');
        await user.click(screen.getByLabelText('Use different words for “Den”, “Pack” and “Car”'));
        await user.clear(screen.getByLabelText('One racing group (was “Den”)'));
        await user.type(screen.getByLabelText('One racing group (was “Den”)'), 'Class');
        await user.clear(screen.getByLabelText('One vehicle (was “Car”)'));
        await user.type(screen.getByLabelText('One vehicle (was “Car”)'), 'Rocket');
        await user.click(screen.getByTestId('vehicle_artwork_key-option-rocket'));
        await user.click(screen.getByText('Save Settings'));

        await waitFor(() => expect(mockUpdate).toHaveBeenCalled());
        const sent = mockUpdate.mock.calls[0][0].config;
        expect(sent.racingGroupSingular).toBe('Class');
        // The other three were left at the seeded default rather than the
        // organization's own saved words, but they still travel — one box
        // controls all seven together.
        expect(sent.racingGroupPlural).toBe('Dens');
        expect(sent.organizationSingular).toBe('Pack');
        expect(sent.organizationPlural).toBe('Packs');
        expect(sent.vehicleSingular).toBe('Rocket');
        expect(sent.vehiclePlural).toBe('Cars');
        expect(sent.vehicleArtworkKey).toBe('rocket');
        expect(sent.clearTerminology).toBeUndefined();
    });
});

describe('the organization/event kind picker in front of the six words (#928, part 2)', () => {
    const configured = {
        initialized: true,
        organizationName: 'Pack 42',
        debugMode: false,
        displayTheme: 'MATCH_APP',
        printablesTheme: 'MATCH_APP',
        racingGroupSingular: null,
        racingGroupPlural: null,
        organizationSingular: null,
        organizationPlural: null,
        vehicleSingular: null,
        vehiclePlural: null,
        vehicleArtworkKey: null,
        tracks: [
            { id: 1, name: 'Main Track', laneCount: 4, lengthFeet: 40, timerType: 'FAKE', serialPort: null, timerProfile: null, remoteStartInstalled: false },
        ],
    };

    const setup = async () => {
        (useQuery as any).mockReturnValue([{ data: { initialConfig: configured }, fetching: false, error: null }, vi.fn()]);
        (useMutation as any).mockReturnValue([{ fetching: false }, vi.fn()]);
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );
        await openSection('general');
        return (await import('@testing-library/user-event')).default.setup();
    };

    it('opens on Pinewood Derby and Cub Scouts, with the words box unchecked', async () => {
        await setup();

        expect(screen.getByLabelText(/^Pinewood Derby/)).toBeChecked();
        expect(screen.getByLabelText(/^Cub Scouts/)).toBeChecked();
        expect(screen.getByLabelText('Use different words for “Den”, “Pack” and “Car”')).not.toBeChecked();
    });

    it('choosing Awana fills in its words and checks the box', async () => {
        const user = await setup();

        await user.click(screen.getByLabelText(/^Awana/));

        expect(screen.getByLabelText('Use different words for “Den”, “Pack” and “Car”')).toBeChecked();
        expect(screen.getByLabelText('One racing group (was “Den”)')).toHaveValue('Group');
        expect(screen.getByLabelText('The organization itself (was “Pack”)')).toHaveValue('Club');
        expect(screen.getByLabelText('One vehicle (was “Car”)')).toHaveValue('Car');
    });

    it('a Space Derby changes only the vehicle word', async () => {
        const user = await setup();

        await user.click(screen.getByLabelText(/^Space Derby/));

        expect(screen.getByLabelText('One vehicle (was “Car”)')).toHaveValue('Rocket');
        expect(screen.getByLabelText('The organization itself (was “Pack”)')).toHaveValue('Pack');
    });

    it('a district or council derby is offered only once Cub Scouts is chosen, and sets District/Rank', async () => {
        const user = await setup();

        expect(screen.getByLabelText(/^A district or council derby/)).toBeInTheDocument();
        await user.click(screen.getByLabelText(/^A district or council derby/));

        expect(screen.getByLabelText('One racing group (was “Den”)')).toHaveValue('Rank');
        expect(screen.getByLabelText('The organization itself (was “Pack”)')).toHaveValue('District');

        // Switching to a kind with no scales removes the question rather
        // than leaving it showing a choice that no longer applies.
        await user.click(screen.getByLabelText(/^A school/));
        expect(screen.queryByLabelText(/^A district or council derby/)).toBeNull();
    });

    it('choosing the built-in combination again leaves the box unchecked', async () => {
        const user = await setup();

        await user.click(screen.getByLabelText(/^Awana/));
        expect(screen.getByLabelText('Use different words for “Den”, “Pack” and “Car”')).toBeChecked();

        await user.click(screen.getByLabelText(/^Cub Scouts/));
        expect(screen.getByLabelText('Use different words for “Den”, “Pack” and “Car”')).not.toBeChecked();
    });

    it('editing a word afterward does not change which answer is selected', async () => {
        const user = await setup();

        await user.click(screen.getByLabelText(/^Awana/));
        await user.clear(screen.getByLabelText('One racing group (was “Den”)'));
        await user.type(screen.getByLabelText('One racing group (was “Den”)'), 'Squad');

        // Nothing records which preset was picked (#928) — the radio stays
        // selected even though the field it seeded has since been hand-edited.
        expect(screen.getByLabelText(/^Awana/)).toBeChecked();
        expect(screen.getByLabelText('One racing group (was “Den”)')).toHaveValue('Squad');
    });
});

describe('Name display (#552)', () => {
    const configured = {
        initialized: true,
        organizationName: 'Pack 42',
        debugMode: false,
        displayTheme: 'MATCH_APP',
        printablesTheme: 'MATCH_APP',
        nameDisplay: null,
        racingGroupSingular: null,
        racingGroupPlural: null,
        organizationSingular: null,
        organizationPlural: null,
        vehicleSingular: null,
        vehiclePlural: null,
        vehicleArtworkKey: null,
        tracks: [
            { id: 1, name: 'Main Track', laneCount: 4, lengthFeet: 40, timerType: 'FAKE', serialPort: null, timerProfile: null, remoteStartInstalled: false },
        ],
    };

    it('defaults to Full name when nothing has been saved', async () => {
        (useQuery as any).mockReturnValue([{ data: { initialConfig: configured }, fetching: false, error: null }, vi.fn()]);
        (useMutation as any).mockReturnValue([{ fetching: false }, vi.fn()]);
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('general');

        expect(screen.getByLabelText(/^Full name/)).toBeChecked();
    });

    it('seeds the picker from a saved abbreviation', async () => {
        (useQuery as any).mockReturnValue([{
            data: { initialConfig: { ...configured, nameDisplay: 'LAST_INITIAL' } },
            fetching: false,
            error: null,
        }, vi.fn()]);
        (useMutation as any).mockReturnValue([{ fetching: false }, vi.fn()]);
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('general');

        expect(screen.getByLabelText(/^First name and last initial/)).toBeChecked();
    });

    it('sends the chosen value as an ordinary field, needing no clear flag', async () => {
        const mockUpdate = vi.fn().mockResolvedValue({ data: {} });
        (useQuery as any).mockReturnValue([{ data: { initialConfig: configured }, fetching: false, error: null }, vi.fn()]);
        (useMutation as any).mockImplementation((query: any) =>
            documentText(query).includes('mutation UpdateInitialConfig')
                ? [{ fetching: false }, mockUpdate]
                : [{ fetching: false }, vi.fn()],
        );
        const user = (await import('@testing-library/user-event')).default.setup();
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('general');
        await user.click(screen.getByLabelText(/^First name only/));
        await user.click(screen.getByText('Save Settings'));

        await waitFor(() => expect(mockUpdate).toHaveBeenCalled());
        expect(mockUpdate.mock.calls[0][0].config.nameDisplay).toBe('FIRST_ONLY');
    });
});

describe('Scale speed (#610 stage 3)', () => {
    afterEach(cleanup);

    const configuredWith = (tracks: unknown[]) => {
        (useQuery as any).mockReturnValue([{
            data: {
                initialConfig: {
                    initialized: true,
                    organizationName: 'Pack 42',
                    debugMode: false,
                    tracks,
                },
            },
            fetching: false,
            error: null,
        }, vi.fn()]);
    };

    const saved = (over: Record<string, unknown> = {}) => ({
        id: 1, name: 'Main Track', laneCount: 4, lengthFeet: 40, timerType: 'FAKE',
        serialPort: null, timerProfile: null, remoteStartInstalled: false,
        scaleRatio: 25, showScaleSpeed: true, ...over,
    });

    it('renders the stored ratio when scale speed is on', async () => {
        configuredWith([saved({ scaleRatio: 30 })]);
        (useMutation as any).mockReturnValue([{ fetching: false }, vi.fn()]);
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('tracks');

        expect(await screen.findByLabelText('Show scale speed')).toBeChecked();
        expect(screen.getByLabelText(/^Scale /)).toHaveValue(30);
    });

    it('hides the ratio input once the checkbox is off', async () => {
        // Stored, not discarded — the field is only hidden, so a track that
        // has turned scale speed off keeps whatever ratio it last had.
        configuredWith([saved({ showScaleSpeed: false })]);
        (useMutation as any).mockReturnValue([{ fetching: false }, vi.fn()]);
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('tracks');

        expect(await screen.findByLabelText('Show scale speed')).not.toBeChecked();
        expect(screen.queryByLabelText(/^Scale /)).toBeNull();
    });

    it('shows the ratio input again once the checkbox is switched back on', async () => {
        configuredWith([saved({ showScaleSpeed: false })]);
        (useMutation as any).mockReturnValue([{ fetching: false }, vi.fn()]);
        const user = (await import('@testing-library/user-event')).default.setup();
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('tracks');
        await user.click(await screen.findByLabelText('Show scale speed'));

        expect(screen.getByLabelText(/^Scale /)).toBeInTheDocument();
    });

    it('reports an edited ratio and a toggled flag into the submitted TrackInput', async () => {
        configuredWith([saved()]);
        const mockUpdate = vi.fn().mockResolvedValue({ data: { updateInitialConfig: { initialized: true } } });
        (useMutation as any).mockImplementation((query: any) =>
            documentText(query).includes('mutation UpdateInitialConfig')
                ? [{ fetching: false }, mockUpdate]
                : [{ fetching: false }, vi.fn()],
        );
        const user = (await import('@testing-library/user-event')).default.setup();
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('tracks');

        const ratio = await screen.findByLabelText(/^Scale /);
        await user.clear(ratio);
        await user.type(ratio, '16');

        await user.click(screen.getByText('Save Settings'));

        await waitFor(() => expect(mockUpdate).toHaveBeenCalled());
        expect(mockUpdate.mock.calls[0][0].config.tracks[0]).toMatchObject({
            scaleRatio: 16,
            showScaleSpeed: true,
        });
    });

    it('submits the default ratio, not the cleared zero, once the field is hidden (#773, #875)', async () => {
        // The end-to-end version of the two halves `sections.test.ts` and
        // `TrackCard`'s own `parseFloat(...) || 0` each cover in isolation:
        // clearing the ratio input leaves `track.scaleRatio` at 0, and
        // `firstProblem` deliberately does not block Save once "Show scale
        // speed" is off — but `updateInitialConfig`'s `TrackInput.scaleRatio`
        // is refused by the server at zero regardless of the flag. What
        // actually keeps that zero off the wire is `SystemSettings.tsx`'s own
        // `scaleRatio > 0 ? scaleRatio : DEFAULT_SCALE_RATIO` in its submit
        // mapper — this proves the whole path, not just the two halves.
        configuredWith([saved()]);
        const mockUpdate = vi.fn().mockResolvedValue({ data: { updateInitialConfig: { initialized: true } } });
        (useMutation as any).mockImplementation((query: any) =>
            documentText(query).includes('mutation UpdateInitialConfig')
                ? [{ fetching: false }, mockUpdate]
                : [{ fetching: false }, vi.fn()],
        );
        const user = (await import('@testing-library/user-event')).default.setup();
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('tracks');

        const ratio = await screen.findByLabelText(/^Scale /);
        await user.clear(ratio);

        await user.click(screen.getByLabelText('Show scale speed'));
        expect(screen.queryByLabelText(/^Scale /)).toBeNull();

        await user.click(screen.getByText('Save Settings'));

        await waitFor(() => expect(mockUpdate).toHaveBeenCalled());
        expect(mockUpdate.mock.calls[0][0].config.tracks[0]).toMatchObject({
            scaleRatio: 25,
            showScaleSpeed: false,
        });
    });

    it('refuses a non-positive ratio with a sentence naming the track', async () => {
        // The server refuses this regardless of "Show scale speed" — a
        // stored ratio nothing could ever use is wrong to save, not just
        // wrong to display — so the client catches it too
        // (`sections.ts`'s `firstProblem`), the same way it catches a bad
        // lane count. The input's own `min` would otherwise catch this
        // itself while its section is on screen, so the edit happens on
        // Tracks and the save happens after switching away — the same
        // "browser cannot point at a field it is not rendering" case
        // `firstProblem` exists for.
        configuredWith([saved()]);
        const mockUpdate = vi.fn().mockResolvedValue({ data: {} });
        (useMutation as any).mockImplementation((query: any) =>
            documentText(query).includes('mutation UpdateInitialConfig')
                ? [{ fetching: false }, mockUpdate]
                : [{ fetching: false }, vi.fn()],
        );
        const user = (await import('@testing-library/user-event')).default.setup();
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('tracks');

        const ratio = await screen.findByLabelText(/^Scale /);
        await user.clear(ratio);
        await user.type(ratio, '0');

        await openSection('general');
        await user.click(screen.getByText('Save Settings'));

        expect(
            await screen.findByText(/Main Track needs a scale number greater than zero/i),
        ).toBeInTheDocument();
        expect(mockUpdate).not.toHaveBeenCalled();
    });
});

describe('Lane colors (#611 stage 3)', () => {
    afterEach(cleanup);

    const configuredWith = (tracks: unknown[]) => {
        (useQuery as any).mockReturnValue([{
            data: {
                initialConfig: {
                    initialized: true,
                    organizationName: 'Pack 42',
                    debugMode: false,
                    tracks,
                },
            },
            fetching: false,
            error: null,
        }, vi.fn()]);
    };

    const saved = (over: Record<string, unknown> = {}) => ({
        id: 1, name: 'Main Track', laneCount: 4, lengthFeet: 40, timerType: 'FAKE',
        serialPort: null, timerProfile: null, remoteStartInstalled: false,
        scaleRatio: 25, showScaleSpeed: true, laneColors: [], ...over,
    });

    it('renders the stored colors, one control per lane', async () => {
        configuredWith([saved({ laneColors: ['#E53935', '', '#1E88E5', ''] })]);
        (useMutation as any).mockReturnValue([{ fetching: false }, vi.fn()]);
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('tracks');

        expect(await screen.findByLabelText('Lane 1 color')).toHaveValue('#e53935');
        expect(screen.getByLabelText('Lane 3 color')).toHaveValue('#1e88e5');
        // A lane past the end of the array, or a blank entry, renders as
        // "no color configured" rather than crashing on a missing index.
        expect(screen.getByLabelText('Lane 2 color')).toHaveValue('#ffffff');
    });

    it('reports an edited color and the standard preset into the submitted TrackInput', async () => {
        configuredWith([saved()]);
        const mockUpdate = vi.fn().mockResolvedValue({ data: { updateInitialConfig: { initialized: true } } });
        (useMutation as any).mockImplementation((query: any) =>
            documentText(query).includes('mutation UpdateInitialConfig')
                ? [{ fetching: false }, mockUpdate]
                : [{ fetching: false }, vi.fn()],
        );
        const user = (await import('@testing-library/user-event')).default.setup();
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await openSection('tracks');
        await user.click(await screen.findByRole('button', { name: /use standard colors/i }));
        await user.click(screen.getByText('Save Settings'));

        await waitFor(() => expect(mockUpdate).toHaveBeenCalled());
        expect(mockUpdate.mock.calls[0][0].config.tracks[0]).toMatchObject({
            laneColors: ['#E53935', '#FAFAFA', '#1E88E5', '#FDD835'],
        });
    });

    it('sends an empty list for a track nobody has colored', async () => {
        configuredWith([saved()]);
        const mockUpdate = vi.fn().mockResolvedValue({ data: { updateInitialConfig: { initialized: true } } });
        (useMutation as any).mockImplementation((query: any) =>
            documentText(query).includes('mutation UpdateInitialConfig')
                ? [{ fetching: false }, mockUpdate]
                : [{ fetching: false }, vi.fn()],
        );
        const user = (await import('@testing-library/user-event')).default.setup();
        render(
            <MemoryRouter>
                <AlertProvider>
                    <SystemSettings />
                </AlertProvider>
            </MemoryRouter>,
        );

        await user.click(await screen.findByText('Save Settings'));

        await waitFor(() => expect(mockUpdate).toHaveBeenCalled());
        expect(mockUpdate.mock.calls[0][0].config.tracks[0]).toMatchObject({
            laneColors: [],
        });
    });
});
