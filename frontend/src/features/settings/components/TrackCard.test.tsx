import { fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import { AlertProvider } from '../../../context/AlertContext';
import { useMutation } from 'urql';
import TrackCard, { type TimerModel, type TrackFields } from './TrackCard';

// TrackCard itself talks to no mutation, but with an id it renders the
// lanes-in-service and track-records panels, and both do — the same mock
// TrackRecords.test.tsx and TrackLanes.test.tsx use.
vi.mock('urql', async (importOriginal) => {
    const actual = await importOriginal<typeof import('urql')>();
    return { ...actual, useMutation: vi.fn() };
});

function mockMutations() {
    (vi.mocked(useMutation) as ReturnType<typeof vi.fn>).mockReturnValue([
        { fetching: false },
        vi.fn(),
    ]);
}

const baseTrack: TrackFields = {
    name: 'Main Track',
    laneCount: 4,
    lengthFeet: 32,
    timerType: 'FAKE',
    serialPort: '',
    timerProfile: '',
    remoteStartInstalled: false,
    reverseLanes: false,
    scaleRatio: 25,
    showScaleSpeed: false,
};

const standardModel: TimerModel = {
    key: 'microwizard',
    name: 'Micro Wizard',
    provenance: 'Adapted from the Micro Wizard protocol notes.',
    detectable: true,
    baudRate: 9600,
    dataBits: 8,
    stopBits: 1,
    parity: 'N',
};

const undetectableModel: TimerModel = {
    key: 'oddball',
    name: 'Oddball Timer',
    provenance: 'A device with unusual framing.',
    detectable: false,
    baudRate: 1200,
    dataBits: 7,
    stopBits: 2,
    parity: 'E',
};

const models: TimerModel[] = [standardModel, undetectableModel];

function renderCard(
    trackOverrides: Partial<TrackFields> = {},
    cardOverrides: { canRemove?: boolean; timerModels?: TimerModel[]; demoMode?: boolean } = {},
) {
    mockMutations();
    const onChange = vi.fn();
    const onRemove = vi.fn();
    const onLaneOutages = vi.fn();
    const onRecords = vi.fn();
    const onLaneColors = vi.fn();
    render(
        <MemoryRouter>
            <AlertProvider>
                <TrackCard
                    index={0}
                    track={{ ...baseTrack, ...trackOverrides }}
                    timerModels={cardOverrides.timerModels ?? models}
                    canRemove={cardOverrides.canRemove ?? true}
                    demoMode={cardOverrides.demoMode}
                    onChange={onChange}
                    onRemove={onRemove}
                    onLaneOutages={onLaneOutages}
                    onRecords={onRecords}
                    onLaneColors={onLaneColors}
                />
            </AlertProvider>
        </MemoryRouter>,
    );
    return { onChange, onRemove, onLaneOutages, onRecords, onLaneColors };
}

afterEach(() => vi.clearAllMocks());

describe('TrackCard', () => {
    it('reports a name edit through onChange', () => {
        const { onChange } = renderCard();
        fireEvent.change(screen.getByLabelText('Track Name'), {
            target: { value: 'Back Track' },
        });
        expect(onChange).toHaveBeenCalledWith('name', 'Back Track');
    });

    describe('card title', () => {
        it("is the track's own name", () => {
            renderCard({ name: 'Main Track' });
            expect(screen.getByTestId('track-card-title-0')).toHaveTextContent('Main Track');
        });

        it('falls back to Track {n} (1-based) while the name is blank', () => {
            render(
                <MemoryRouter>
                    <AlertProvider>
                        <TrackCard
                            index={1}
                            track={{ ...baseTrack, name: '' }}
                            timerModels={models}
                            canRemove
                            onChange={vi.fn()}
                            onRemove={vi.fn()}
                            onLaneOutages={vi.fn()}
                            onRecords={vi.fn()}
                            onLaneColors={vi.fn()}
                        />
                    </AlertProvider>
                </MemoryRouter>,
            );
            expect(screen.getByTestId('track-card-title-1')).toHaveTextContent('Track 2');
        });

        it('falls back to Track 1 for a blank name at index 0', () => {
            mockMutations();
            renderCard({ name: '' });
            expect(screen.getByTestId('track-card-title-0')).toHaveTextContent('Track 1');
        });

        it('treats a whitespace-only name as blank', () => {
            mockMutations();
            renderCard({ name: '   ' });
            expect(screen.getByTestId('track-card-title-0')).toHaveTextContent('Track 1');
        });

        it('updates live as Track Name is edited', () => {
            mockMutations();
            const onChange = vi.fn();
            const { rerender } = render(
                <MemoryRouter>
                    <AlertProvider>
                        <TrackCard
                            index={0}
                            track={{ ...baseTrack, name: '' }}
                            timerModels={models}
                            canRemove
                            onChange={onChange}
                            onRemove={vi.fn()}
                            onLaneOutages={vi.fn()}
                            onRecords={vi.fn()}
                            onLaneColors={vi.fn()}
                        />
                    </AlertProvider>
                </MemoryRouter>,
            );
            expect(screen.getByTestId('track-card-title-0')).toHaveTextContent('Track 1');

            rerender(
                <MemoryRouter>
                    <AlertProvider>
                        <TrackCard
                            index={0}
                            track={{ ...baseTrack, name: 'Gym Track' }}
                            timerModels={models}
                            canRemove
                            onChange={onChange}
                            onRemove={vi.fn()}
                            onLaneOutages={vi.fn()}
                            onRecords={vi.fn()}
                            onLaneColors={vi.fn()}
                        />
                    </AlertProvider>
                </MemoryRouter>,
            );
            expect(screen.getByTestId('track-card-title-0')).toHaveTextContent('Gym Track');
        });

        it('no longer renders "The track" as a heading', () => {
            renderCard();
            expect(screen.queryByText('The track')).not.toBeInTheDocument();
        });

        it('renders "Timer", not "The timer", as the remaining divider', () => {
            renderCard();
            // One level below the card's own title, so the outline reads
            // card → its one divider rather than two sibling headings.
            expect(screen.getByRole('heading', { name: 'Timer', level: 4 })).toBeInTheDocument();
            expect(screen.queryByText('The timer')).not.toBeInTheDocument();
        });
    });

    it('parses lane count and length as numbers, falling back to 0 for a blank field', () => {
        const { onChange } = renderCard();

        fireEvent.change(screen.getByLabelText('Lanes'), { target: { value: '6' } });
        expect(onChange).toHaveBeenCalledWith('laneCount', 6);

        fireEvent.change(screen.getByLabelText('Lanes'), { target: { value: '' } });
        expect(onChange).toHaveBeenCalledWith('laneCount', 0);

        fireEvent.change(screen.getByLabelText('Length (Feet)'), { target: { value: '40' } });
        expect(onChange).toHaveBeenCalledWith('lengthFeet', 40);
    });

    it('shows a Remove Track control only when the card says it can be removed', () => {
        renderCard({}, { canRemove: false });
        expect(screen.queryByTitle('Remove Track')).not.toBeInTheDocument();
    });

    it('calls onRemove when Remove Track is clicked', async () => {
        const { onRemove } = renderCard({}, { canRemove: true });
        await userEvent.click(screen.getByTitle('Remove Track'));
        expect(onRemove).toHaveBeenCalled();
    });

    describe('scale speed', () => {
        it('hides the ratio input until "Show scale speed" is checked', () => {
            renderCard({ showScaleSpeed: false });
            expect(screen.queryByLabelText(/^Scale \(1:25/)).not.toBeInTheDocument();
        });

        it('reports the checkbox through onChange', async () => {
            const { onChange } = renderCard({ showScaleSpeed: false });
            await userEvent.click(screen.getByRole('checkbox', { name: /show scale speed/i }));
            expect(onChange).toHaveBeenCalledWith('showScaleSpeed', true);
        });

        it('shows the ratio input, with the current value, once scale speed is on', () => {
            renderCard({ showScaleSpeed: true, scaleRatio: 25 });
            expect(screen.getByLabelText(/^Scale \(1:25/)).toHaveValue(25);
        });

        it('reports a ratio edit through onChange, parsed as a number', () => {
            const { onChange } = renderCard({ showScaleSpeed: true, scaleRatio: 25 });
            fireEvent.change(screen.getByLabelText(/^Scale \(1:25/), {
                target: { value: '32' },
            });
            expect(onChange).toHaveBeenCalledWith('scaleRatio', 32);
        });

        describe('the no-timer note (#1329 gap 3)', () => {
            it('appears for a track with no electronic timer', () => {
                renderCard({ timerType: 'NONE' });
                expect(
                    screen.getByText(/This track has no electronic timer/),
                ).toBeInTheDocument();
            });

            it('is absent for a track with a real or fake timer', () => {
                renderCard({ timerType: 'FAKE' });
                expect(
                    screen.queryByText(/This track has no electronic timer/),
                ).not.toBeInTheDocument();
            });

            it('shows regardless of whether "Show scale speed" is checked — it warns before turning it on', () => {
                renderCard({ timerType: 'NONE', showScaleSpeed: false });
                expect(
                    screen.getByText(/This track has no electronic timer/),
                ).toBeInTheDocument();
            });

            it('never disables the checkbox or the ratio input', async () => {
                const { onChange } = renderCard({ timerType: 'NONE', showScaleSpeed: true, scaleRatio: 25 });
                expect(screen.getByRole('checkbox', { name: /show scale speed/i })).toBeEnabled();
                const ratio = screen.getByLabelText(/^Scale \(1:25/);
                expect(ratio).toBeEnabled();
                fireEvent.change(ratio, { target: { value: '10' } });
                expect(onChange).toHaveBeenCalledWith('scaleRatio', 10);
            });
        });
    });

    describe('lanes in service', () => {
        it('is absent for a track that has not been saved yet (no id)', () => {
            renderCard();
            expect(screen.queryByText('Lanes in service')).not.toBeInTheDocument();
        });

        it('appears, and says it saves immediately, once the track has an id', () => {
            renderCard({ id: 12, laneOutages: [] });
            expect(screen.getByText('Lanes in service')).toBeInTheDocument();
            expect(screen.getByText(/applies immediately/i)).toBeInTheDocument();
        });

        it("is built from this track's own lane count and outages", () => {
            renderCard({ id: 12, laneCount: 3, laneOutages: [2] });
            expect(screen.getByLabelText('Lane 1 works')).toBeChecked();
            expect(screen.getByLabelText('Lane 2 works')).not.toBeChecked();
            expect(screen.getByLabelText('Lane 3 works')).toBeChecked();
            expect(screen.queryByLabelText('Lane 4 works')).not.toBeInTheDocument();
        });
    });

    describe('lane colors', () => {
        it('is present even for a track that has not been saved yet (no id)', () => {
            // Unlike lanes in service and track records, lane colors save
            // with the rest of the form rather than on click, so there is no
            // row to hang the color on and no reason to gate it on an id.
            renderCard({ id: undefined });
            expect(screen.getByText('Lane colors (optional)')).toBeInTheDocument();
        });

        it('renders one control per lane, from the track\'s own lane count', () => {
            renderCard({ laneCount: 3 });
            expect(screen.getByLabelText('Lane 1 color')).toBeInTheDocument();
            expect(screen.getByLabelText('Lane 2 color')).toBeInTheDocument();
            expect(screen.getByLabelText('Lane 3 color')).toBeInTheDocument();
            expect(screen.queryByLabelText('Lane 4 color')).not.toBeInTheDocument();
        });

        it('reports a color edit through onLaneColors, keyed to the lane', () => {
            const { onLaneColors } = renderCard({ laneCount: 4, laneColors: [] });
            fireEvent.change(screen.getByLabelText('Lane 2 color'), {
                target: { value: '#1e88e5' },
            });
            expect(onLaneColors).toHaveBeenCalledWith(['', '#1e88e5']);
        });

        it('offers a clear button only for a lane with a color set', () => {
            renderCard({ laneCount: 2, laneColors: ['#E53935', ''] });
            expect(screen.getByLabelText('Clear lane 1 color')).toBeInTheDocument();
            expect(screen.queryByLabelText('Clear lane 2 color')).not.toBeInTheDocument();
        });

        it('clears one lane without touching the others', async () => {
            const { onLaneColors } = renderCard({
                laneCount: 2,
                laneColors: ['#E53935', '#1E88E5'],
            });
            await userEvent.click(screen.getByLabelText('Clear lane 1 color'));
            expect(onLaneColors).toHaveBeenCalledWith(['', '#1E88E5']);
        });

        it('offers the standard preset for a lane count it covers', async () => {
            const { onLaneColors } = renderCard({ laneCount: 4, laneColors: [] });
            await userEvent.click(screen.getByRole('button', { name: /use standard colors/i }));
            expect(onLaneColors).toHaveBeenCalledWith(['#E53935', '#FAFAFA', '#1E88E5', '#FDD835']);
        });

        it('offers no preset button past six lanes', () => {
            renderCard({ laneCount: 7, laneColors: [] });
            expect(
                screen.queryByRole('button', { name: /use standard colors/i }),
            ).not.toBeInTheDocument();
        });

        it('hides Clear all when no lane has a color', () => {
            renderCard({ laneCount: 4, laneColors: [] });
            expect(screen.queryByRole('button', { name: /clear all/i })).not.toBeInTheDocument();
        });

        it('offers Clear all once some lane has a color', () => {
            renderCard({ laneCount: 4, laneColors: ['#E53935', '', '', ''] });
            expect(screen.getByRole('button', { name: /clear all/i })).toBeInTheDocument();
        });

        it('clears every lane at once', async () => {
            const { onLaneColors } = renderCard({
                laneCount: 4,
                laneColors: ['#E53935', '#FAFAFA', '#1E88E5', '#FDD835'],
            });
            await userEvent.click(screen.getByRole('button', { name: /clear all/i }));
            expect(onLaneColors).toHaveBeenCalledWith([]);
        });
    });

    describe('lanes in service placement and look (#1252)', () => {
        // compareDocumentPosition returns a bitmask; DOCUMENT_POSITION_FOLLOWING
        // (4) is set when the node passed in comes *after* the node it was
        // called on, i.e. `before.compareDocumentPosition(after) & FOLLOWING`
        // is truthy.
        function isBefore(before: Node, after: Node) {
            return Boolean(before.compareDocumentPosition(after) & Node.DOCUMENT_POSITION_FOLLOWING);
        }

        it('sits directly under the lane count, ahead of length and lane colors', () => {
            renderCard({ id: 12, laneCount: 3, laneOutages: [] });

            const lanesInput = screen.getByLabelText('Lanes');
            const lanesInService = screen.getByText('Lanes in service');
            const lengthInput = screen.getByLabelText('Length (Feet)');
            const laneColors = screen.getByText('Lane colors (optional)');

            expect(isBefore(lanesInput, lanesInService)).toBe(true);
            expect(isBefore(lanesInService, lengthInput)).toBe(true);
            expect(isBefore(lengthInput, laneColors)).toBe(true);
        });

        it('gives the in-service chip a checkbox class, and the color chip a swatch class', () => {
            // jsdom applies no stylesheet, so this only pins the class names
            // each chip carries — that the two classes actually draw
            // different shapes (squared checkbox chip vs. circular swatch)
            // is asserted against computed style in
            // `e2e/functional/timerModel.spec.ts`, in a real browser.
            renderCard({ id: 12, laneCount: 2, laneOutages: [], laneColors: [] });

            const laneWorks = screen.getByLabelText('Lane 1 works');
            expect(laneWorks.closest('.lane-service-chip')).not.toBeNull();

            const laneColor = screen.getByLabelText('Lane 1 color');
            expect(laneColor).toHaveClass('lane-color-swatch');
        });
    });

    describe('"Check this timer" link', () => {
        it('is absent for a track that has not been saved yet (no id)', () => {
            renderCard();
            expect(screen.queryByRole('link', { name: /check this timer/i })).not.toBeInTheDocument();
        });

        it("points at this track's own fragment on the diagnostics page", () => {
            renderCard({ id: 12 });
            expect(screen.getByRole('link', { name: /check this timer/i })).toHaveAttribute(
                'href',
                '/timer-check#timer-12',
            );
        });
    });

    describe('timer type', () => {
        it('offers exactly the fake, backend, proxy and hand-entry options', () => {
            renderCard();
            const options = within(screen.getByLabelText('Timer Type'))
                .getAllByRole('option')
                .map((o) => (o as HTMLOptionElement).value);
            expect(options).toEqual(['FAKE', 'AUTO_DETECT_BACKEND', 'AUTO_DETECT_PROXY', 'NONE']);
        });

        it('reports a change through onChange', () => {
            const { onChange } = renderCard({ timerType: 'FAKE' });
            fireEvent.change(screen.getByLabelText('Timer Type'), {
                target: { value: 'AUTO_DETECT_BACKEND' },
            });
            expect(onChange).toHaveBeenCalledWith('timerType', 'AUTO_DETECT_BACKEND');
        });

        it('hides the model, serial port and remote-start controls for the fake timer', () => {
            renderCard({ timerType: 'FAKE' });
            expect(screen.queryByLabelText(/Timer Model/)).not.toBeInTheDocument();
            expect(screen.queryByLabelText(/Serial Port/)).not.toBeInTheDocument();
            expect(screen.queryByText(/remote start gate/i)).not.toBeInTheDocument();
        });

        it('hides the same controls, and explains hand entry, for NONE', () => {
            renderCard({ timerType: 'NONE' });
            expect(
                screen.getByText(/won't try to use a timer/i),
            ).toBeInTheDocument();
            expect(screen.queryByLabelText(/Timer Model/)).not.toBeInTheDocument();
            expect(screen.queryByLabelText(/Serial Port/)).not.toBeInTheDocument();
            expect(screen.queryByText(/remote start gate/i)).not.toBeInTheDocument();
        });

        it('shows the model picker and remote start, but not a serial port, for the browser proxy', () => {
            renderCard({ timerType: 'AUTO_DETECT_PROXY' });
            expect(screen.getByLabelText(/Timer Model/)).toBeInTheDocument();
            expect(screen.getByText(/remote start gate/i)).toBeInTheDocument();
            expect(screen.queryByLabelText(/Serial Port/)).not.toBeInTheDocument();
        });

        it('shows the serial port field only for the backend-direct timer', () => {
            renderCard({ timerType: 'AUTO_DETECT_BACKEND' });
            expect(screen.getByLabelText(/Serial Port/)).toBeInTheDocument();
        });

        it('offers all four options when not in the cloud demo', () => {
            renderCard({}, { demoMode: false });
            const options = within(screen.getByLabelText('Timer Type'))
                .getAllByRole('option')
                .map((o) => (o as HTMLOptionElement).value);
            expect(options).toEqual(['FAKE', 'AUTO_DETECT_BACKEND', 'AUTO_DETECT_PROXY', 'NONE']);
        });

        it('omits both auto-detect options in the cloud demo, leaving Fake and No timer with an explanation', () => {
            renderCard({ timerType: 'FAKE' }, { demoMode: true });
            const options = within(screen.getByLabelText('Timer Type'))
                .getAllByRole('option')
                .map((o) => (o as HTMLOptionElement).value);
            expect(options).toEqual(['FAKE', 'NONE']);
            expect(
                screen.queryByText(/not available in the online demo/i),
            ).not.toBeInTheDocument();
            expect(
                screen.getByText(/shared cloud demo has no hardware timer/i),
            ).toBeInTheDocument();
        });

        it('keeps the backend option, with an unavailable note, when a track is already set to it in the demo', () => {
            renderCard({ timerType: 'AUTO_DETECT_BACKEND' }, { demoMode: true });
            const options = within(screen.getByLabelText('Timer Type'))
                .getAllByRole('option')
                .map((o) => (o as HTMLOptionElement).value);
            expect(options).toEqual(['FAKE', 'AUTO_DETECT_BACKEND', 'NONE']);
            expect(screen.getByText(/not available in the online demo/i)).toBeInTheDocument();
            // The specific note already says the option is unavailable; the
            // general "here's what's left" explanation would be redundant.
            expect(
                screen.queryByText(/shared cloud demo has no hardware timer/i),
            ).not.toBeInTheDocument();
        });

        it('keeps the browser-proxy option, with an unavailable note, when a track is already set to it in the demo', () => {
            renderCard({ timerType: 'AUTO_DETECT_PROXY' }, { demoMode: true });
            const options = within(screen.getByLabelText('Timer Type'))
                .getAllByRole('option')
                .map((o) => (o as HTMLOptionElement).value);
            expect(options).toEqual(['FAKE', 'AUTO_DETECT_PROXY', 'NONE']);
            expect(screen.getByText(/not available in the online demo/i)).toBeInTheDocument();
        });

        it('offers no auto-detect option, and its own explanation, for NONE in the cloud demo', () => {
            renderCard({ timerType: 'NONE' }, { demoMode: true });
            const options = within(screen.getByLabelText('Timer Type'))
                .getAllByRole('option')
                .map((o) => (o as HTMLOptionElement).value);
            expect(options).toEqual(['FAKE', 'NONE']);
            expect(
                screen.getByText(/shared cloud demo has no hardware timer/i),
            ).toBeInTheDocument();
        });
    });

    describe('timer model', () => {
        it('reports a chosen model through onChange', () => {
            const { onChange } = renderCard({ timerType: 'AUTO_DETECT_BACKEND' });
            fireEvent.change(screen.getByLabelText(/Timer Model/), {
                target: { value: 'microwizard' },
            });
            expect(onChange).toHaveBeenCalledWith('timerProfile', 'microwizard');
        });

        it('warns that an undetectable model must be chosen explicitly', () => {
            renderCard({ timerType: 'AUTO_DETECT_BACKEND', timerProfile: 'oddball' });
            expect(screen.getByText(/only way to use it/i)).toBeInTheDocument();
        });

        it('says nothing about detectability for a model that can identify itself', () => {
            renderCard({ timerType: 'AUTO_DETECT_BACKEND', timerProfile: 'microwizard' });
            expect(screen.queryByText(/only way to use it/i)).not.toBeInTheDocument();
        });

        it('warns about non-standard framing for a model that uses it', () => {
            renderCard({ timerType: 'AUTO_DETECT_BACKEND', timerProfile: 'oddball' });
            expect(screen.getByText(/non-standard USB connection settings/)).toBeInTheDocument();
        });

        it('says nothing about framing for a standard 9600 8-N-1 model', () => {
            renderCard({ timerType: 'AUTO_DETECT_BACKEND', timerProfile: 'microwizard' });
            expect(screen.queryByText(/non-standard USB connection settings/)).not.toBeInTheDocument();
        });
    });

    describe('remote start', () => {
        it('reports the checkbox through onChange', async () => {
            const { onChange } = renderCard({
                timerType: 'AUTO_DETECT_BACKEND',
                remoteStartInstalled: false,
            });
            await userEvent.click(screen.getByRole('checkbox', { name: /remote start gate/i }));
            expect(onChange).toHaveBeenCalledWith('remoteStartInstalled', true);
        });
    });

    describe('reversed cable', () => {
        it('is offered alongside remote start for a real timer', () => {
            renderCard({ timerType: 'AUTO_DETECT_BACKEND' });
            expect(screen.getByText(/wired backwards/i)).toBeInTheDocument();
        });

        it('is absent for the fake timer and for hand entry', () => {
            renderCard({ timerType: 'FAKE' });
            expect(screen.queryByText(/wired backwards/i)).not.toBeInTheDocument();
            renderCard({ timerType: 'NONE' });
            expect(screen.queryByText(/wired backwards/i)).not.toBeInTheDocument();
        });

        it('reports the checkbox through onChange', async () => {
            const { onChange } = renderCard({
                timerType: 'AUTO_DETECT_BACKEND',
                reverseLanes: false,
            });
            await userEvent.click(screen.getByRole('checkbox', { name: /wired backwards/i }));
            expect(onChange).toHaveBeenCalledWith('reverseLanes', true);
        });
    });
});
