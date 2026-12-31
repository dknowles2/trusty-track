/**
 * Is the timer talking?
 *
 * The serial log already existed, but only behind a panel on the race
 * execution screen — so answering "is my timer working" meant creating a
 * group, a track, a race, a round and a heat first. That is a lot of ceremony
 * for a question you want to ask once, on the kitchen table, the week before
 * the derby.
 *
 * This is that question on its own page. It adds no capability the backend did
 * not already have; it makes the capability reachable.
 */
import React, { useEffect, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { useQuery, useSubscription, useMutation } from 'urql';
import { gql } from 'urql';
import { buildDisplayLines } from '../../racing/serialLog';
import { formatLaneTime } from '../../racing/lanes';
import type { SerialLogEntry } from '../../racing/serialLog';
import { SerialProxyConnector } from '../../racing/components/SerialProxyConnector';
import { useAlert } from '../../../context/AlertContext';
import { useTerminology } from '../../../context/TerminologyContext';
import { errorText } from '../../../utils/errors';
import { fetchTimerReport, issueUrl, testInstruction } from '../timerTest';
import { claimedCapabilities } from '../timerCapabilities';
import { useRole } from '../../core/hooks/useRole';
import { NEEDS_OPERATOR_PIN_MESSAGE } from '../../core/roleMessage';
import BackLink from '../../core/components/BackLink';
import DocsLink from '../../../components/ui/DocsLink';
import type {
    DiagnosticForceResultsMutation,
    DiagnosticForceResultsMutationVariables,
    DiagnosticReconnectTimerMutation,
    DiagnosticReconnectTimerMutationVariables,
    DiagnosticResetTimerMutation,
    DiagnosticResetTimerMutationVariables,
    DiagnosticStartTimerTestMutation,
    DiagnosticStartTimerTestMutationVariables,
    DiagnosticTimerStatusSubscription,
    DiagnosticTimerStatusSubscriptionVariables,
    DiagnosticTracksQuery,
    DiagnosticTracksQueryVariables,
} from '../../../gql/operations';

const DIAGNOSTIC_TRACKS = gql`
  query DiagnosticTracks {
    tracks {
      id
      name
      timerType
      serialPort
      laneCount
    }
  }
`;

const DIAGNOSTIC_TIMER_STATUS = gql`
  subscription DiagnosticTimerStatus($trackId: Int!) {
    timerStatus(trackId: $trackId) {
      trackId
      status {
        state
        deviceName
        deviceProvenance
        port
        laneCount
        lastError
        testRun
        indicatesTimingStarted
        hasCountdownClock
        hasPhotoFinishTrigger
        pendingResults {
          lane
          time
          place
        }
        serialLog {
          direction
          data
          timestamp
        }
      }
    }
  }
`;

const DIAGNOSTIC_RECONNECT = gql`
  mutation DiagnosticReconnectTimer($trackId: Int!) {
    reconnectTimer(trackId: $trackId)
  }
`;

const DIAGNOSTIC_RESET = gql`
  mutation DiagnosticResetTimer($trackId: Int!) {
    resetTimer(trackId: $trackId)
  }
`;

const DIAGNOSTIC_START_TEST = gql`
  mutation DiagnosticStartTimerTest($trackId: Int!) {
    startTimerTest(trackId: $trackId)
  }
`;

const DIAGNOSTIC_FORCE_RESULTS = gql`
  mutation DiagnosticForceResults($trackId: Int!) {
    forceResults(trackId: $trackId)
  }
`;

interface Track {
    id: number;
    name: string;
    timerType: string;
    serialPort: string | null;
    laneCount: number;
}

/**
 * What each state means, in the operator's terms rather than the protocol's.
 *
 * `CONNECTED` is called out deliberately. It means the port is open but the
 * device has not identified itself, and until #93 a perfectly healthy timer
 * could sit there all event — so an operator seeing it needs to know whether
 * to wait or to start unplugging things.
 */
type StateHelp = { label: string; tone: string; detail: string | ((timerType: string, vehiclesLower: string) => string) };

// DISCONNECTED is the one state whose fix depends on the transport: a
// backend-direct track is plugged into this machine and the Connect button
// below does the rest, but a proxied one is plugged into whoever's browser is
// looking at this page, and the button that opens *that* port is the proxy
// connector, not "Connect".
const disconnectedDetail = (timerType: string): string =>
    timerType === 'AUTO_DETECT_PROXY'
        ? 'Trusty Track cannot see a timer. Check the cable, then use Connect Hardware Timer below — on the laptop the timer is plugged into.'
        : 'Trusty Track cannot see a timer. Check the cable, then press Connect.';

// READY's wording names the vehicle (#551) — "cars" by default, but this
// reads as nonsense at a rocket or boat event. Takes the resolved plural
// rather than appending an "s" to the singular — English plurals are
// irregular, and that rule already has one owner (`resolve_terminology`).
const readyDetail = (_timerType: string, vehiclesLower: string): string =>
    `The start gate is closed with ${vehiclesLower} behind it.`;

const STATE_HELP: Record<string, StateHelp> = {
    DISCONNECTED: {
        label: 'Not connected',
        tone: 'var(--neutral-accent-color)',
        detail: disconnectedDetail,
    },
    CONNECTED: {
        label: 'Connected, waiting for timer to respond',
        tone: 'var(--active-accent-color)',
        detail:
            'Something is plugged in, but it has not said what it is. Trusty Track keeps asking ' +
            'every few seconds. If this never clears, whatever is plugged in is probably not the timer.',
    },
    IDLE: {
        label: 'Ready',
        tone: 'var(--success-accent-color)',
        detail: 'The timer answered and is waiting for a heat.',
    },
    ARMED: {
        label: 'Armed',
        tone: 'var(--info-accent-color)',
        detail: 'Lanes have been set and the timer is waiting for the start gate.',
    },
    READY: {
        label: 'Staged',
        tone: 'var(--info-accent-color)',
        detail: readyDetail,
    },
    RUNNING: {
        label: 'Racing',
        tone: 'var(--running-accent-color)',
        detail: 'The gate has opened and the timer is counting.',
    },
    RESULTS_OVERDUE: {
        label: 'Results overdue',
        tone: 'var(--danger-accent-color)',
        detail:
            'The race started but the finish was never reported. Finish the heat from Race ' +
            'Control, or check the finish-line sensors.',
    },
    FAULT: {
        label: 'Connection problem',
        tone: 'var(--danger-accent-color)',
        detail: 'The connection failed. The reason is shown below.',
    },
};

// Was a stack of platform UI monospace fonts this app has never bundled —
// none of `ui-monospace`, `SFMono-Regular`, `Menlo` or `Consolas` exist on
// most of what this app ships to (a Raspberry Pi least of all), so this
// read the host's own fallback rather than anything the app controls
// (#821). `--font-mono` is the bundled Roboto Mono.
const MONO = 'var(--font-mono)';

function renderData(data: string): React.ReactNode {
    return data.split(/(\\r\\n|\\r|\\n)/).map((part, i) => {
        if (part === '\\r\\n' || part === '\\n') {
            return (
                <React.Fragment key={i}>
                    <span style={{ color: 'var(--text-placeholder-color)' }}>{part}</span>
                    <br />
                </React.Fragment>
            );
        }
        if (part === '\\r') {
            return <span key={i} style={{ color: 'var(--text-placeholder-color)' }}>{part}</span>;
        }
        return <span key={i}>{part}</span>;
    });
}

interface PendingResult {
    lane: number;
    time: number | null;
    place: number | null;
}

/**
 * The bench test (#235): arm every lane with no heat behind it, let the owner
 * work the gate and sensors by hand, and turn what happened into a report we
 * can fix a profile from. Results shown here are recorded nowhere.
 */
const TimerTestPanel: React.FC<{
    trackId: number;
    state: string;
    testRun: boolean;
    deviceName: string | null;
    lastError: string | null;
    pendingResults: PendingResult[];
    // #892: `startTimerTest`/`forceResults` are operator-only
    // (backend/api/auth.py's OPERATOR_ONLY_MUTATIONS). Defaults `true` so
    // every existing caller (and any install with no PIN set) renders
    // exactly as before.
    isOperator?: boolean;
}> = ({ trackId, state, testRun, deviceName, lastError, pendingResults, isOperator = true }) => {
    const { showAlert } = useAlert();
    const [, startTest] = useMutation<
        DiagnosticStartTimerTestMutation,
        DiagnosticStartTimerTestMutationVariables
    >(DIAGNOSTIC_START_TEST);
    const [, forceResults] = useMutation<
        DiagnosticForceResultsMutation,
        DiagnosticForceResultsMutationVariables
    >(DIAGNOSTIC_FORCE_RESULTS);
    const [downloading, setDownloading] = useState(false);

    const testActive = testRun && state !== 'IDLE';
    const testFinished = testRun && state === 'IDLE';
    const instruction = testRun ? testInstruction(state) : null;
    const busyWithARealHeat =
        !testRun && ['ARMED', 'READY', 'RUNNING'].includes(state);

    const handleStart = async () => {
        const outcome = await startTest({ trackId });
        if (outcome.error || outcome.data?.startTimerTest === false) {
            showAlert(
                outcome.error
                    ? errorText(outcome.error, 'The test could not start.')
                    : 'The test could not start — is a real heat armed?',
                'Error',
            );
        }
    };

    const handleDownload = async () => {
        setDownloading(true);
        try {
            const { url, filename } = await fetchTimerReport(trackId);
            const anchor = document.createElement('a');
            anchor.href = url;
            anchor.download = filename;
            anchor.click();
            URL.revokeObjectURL(url);
        } catch (error) {
            showAlert(errorText(error, 'The download failed.'), 'Error');
        } finally {
            setDownloading(false);
        }
    };

    return (
        <div
            data-testid={`timer-test-panel-${trackId}`}
            style={{
                border: '1px solid var(--surface-strong-color)',
                borderRadius: '8px',
                padding: '0.75rem 1rem',
                margin: '0 0 0.75rem',
            }}
        >
            <h3 style={{ fontSize: '0.95rem', margin: '0 0 0.4rem' }}>Test this timer</h3>
            <p style={{ color: 'var(--text-strong-muted-color)', fontSize: '0.85rem', margin: '0 0 0.6rem' }}>
                Runs the timer through a pretend heat — no race needed, and nothing is
                recorded. You work the gate and trip the finish sensors by hand; the
                report you can download afterward is what a fix gets built from.
            </p>

            <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
                <button
                    type="button"
                    data-testid={`start-timer-test-${trackId}`}
                    onClick={handleStart}
                    disabled={testActive || busyWithARealHeat || !isOperator}
                    title={
                        busyWithARealHeat
                            ? 'A real heat is armed — finish it first.'
                            : !isOperator
                              ? NEEDS_OPERATOR_PIN_MESSAGE
                              : undefined
                    }
                >
                    {testFinished ? 'Run it again' : 'Start a test run'}
                </button>
                {testActive && state === 'RUNNING' && (
                    <button
                        type="button"
                        onClick={() => forceResults({ trackId })}
                        disabled={!isOperator}
                        title={!isOperator ? NEEDS_OPERATOR_PIN_MESSAGE : undefined}
                    >
                        Finish test now
                    </button>
                )}
                {(testFinished || testActive) && (
                    <button
                        type="button"
                        data-testid={`download-timer-report-${trackId}`}
                        onClick={handleDownload}
                        disabled={downloading}
                    >
                        {downloading ? 'Preparing…' : 'Download the report'}
                    </button>
                )}
                {testFinished && (
                    <a
                        href={issueUrl({
                            deviceName,
                            state,
                            lastError,
                            resultsSeen: pendingResults.length > 0,
                        })}
                        target="_blank"
                        rel="noopener noreferrer"
                        style={{ alignSelf: 'center', fontSize: '0.9rem' }}
                    >
                        Report a problem
                    </a>
                )}
            </div>

            {instruction && (
                <p
                    data-testid={`timer-test-instruction-${trackId}`}
                    style={{
                        background: 'var(--info-panel-bg-color)',
                        border: '1px solid var(--info-panel-border-color)',
                        borderRadius: '8px',
                        padding: '0.5rem 0.75rem',
                        margin: '0.6rem 0 0',
                        fontSize: '0.9rem',
                    }}
                >
                    {instruction}
                </p>
            )}

            {testRun && pendingResults.length > 0 && (
                <table style={{ marginTop: '0.6rem', fontSize: '0.9rem', borderCollapse: 'collapse' }}>
                    <thead>
                        <tr>
                            <th style={{ textAlign: 'left', paddingRight: '1rem' }}>Lane</th>
                            <th style={{ textAlign: 'left', paddingRight: '1rem' }}>Time</th>
                            <th style={{ textAlign: 'left' }}>Place</th>
                        </tr>
                    </thead>
                    <tbody>
                        {[...pendingResults]
                            .sort((a, b) => a.lane - b.lane)
                            .map((r) => (
                                <tr key={r.lane}>
                                    <td style={{ paddingRight: '1rem' }}>{r.lane}</td>
                                    <td style={{ paddingRight: '1rem', fontFamily: MONO }}>
                                        {formatLaneTime(r.time) ?? '—'}
                                    </td>
                                    <td>{r.place ?? '—'}</td>
                                </tr>
                            ))}
                    </tbody>
                </table>
            )}
            {testFinished && (
                <p style={{ color: 'var(--success-color)', fontSize: '0.85rem', margin: '0.5rem 0 0' }}>
                    Test finished. If anything above looks wrong — times missing, lanes
                    swapped, nothing at all — download the report and use{' '}
                    <strong>Report a problem</strong> to send it to us.
                </p>
            )}
        </div>
    );
};

const TrackTimer: React.FC<{
    track: Track;
    highlighted: boolean;
    // #892: `reconnectTimer`/`resetTimer` are operator-only
    // (backend/api/auth.py's OPERATOR_ONLY_MUTATIONS). Defaults `true` so
    // every existing caller (and any install with no PIN set) renders
    // exactly as before.
    isOperator?: boolean;
}> = ({ track, highlighted, isOperator = true }) => {
    const { showAlert } = useAlert();
    const { vehiclesLower } = useTerminology();
    const logEndRef = useRef<HTMLDivElement>(null);
    const [, reconnect] = useMutation<
        DiagnosticReconnectTimerMutation,
        DiagnosticReconnectTimerMutationVariables
    >(DIAGNOSTIC_RECONNECT);
    const [, reset] = useMutation<DiagnosticResetTimerMutation, DiagnosticResetTimerMutationVariables>(
        DIAGNOSTIC_RESET,
    );

    const [result] = useSubscription<
        DiagnosticTimerStatusSubscription,
        DiagnosticTimerStatusSubscription,
        DiagnosticTimerStatusSubscriptionVariables
    >({
        query: DIAGNOSTIC_TIMER_STATUS,
        variables: { trackId: track.id },
    });

    const status = result.data?.timerStatus?.status;
    const capabilities = status ? claimedCapabilities(status) : [];
    const state: string = status?.state ?? 'DISCONNECTED';
    const serialLog: SerialLogEntry[] = status?.serialLog ?? [];
    const isNoTimer = track.timerType === 'NONE';
    // A no-timer track's manager sits in IDLE forever (`services/timer/devices
    // /no_timer.py`) — it never opens a port, so there is nothing for
    // `STATE_HELP`'s "Ready"/"waiting for a heat" wording to be about. Its own
    // label replaces the device-state one rather than trying to make that
    // table say something true about a device that does not exist.
    const help = isNoTimer
        ? { label: 'No timer', tone: 'var(--neutral-accent-color)', detail: '' }
        : (STATE_HELP[state] ?? {
              label: state,
              tone: 'var(--neutral-accent-color)',
              detail: '',
          });
    const detail = typeof help.detail === 'function' ? help.detail(track.timerType, vehiclesLower) : help.detail;

    useEffect(() => {
        logEndRef.current?.scrollIntoView({ behavior: 'smooth' });
    }, [serialLog.length]);

    const run = async (
        fn: typeof reconnect | typeof reset,
        what: string,
    ) => {
        const outcome = await fn({ trackId: track.id });
        if (outcome.error) {
            showAlert(errorText(outcome.error, `Could not ${what}.`), 'Error');
        }
    };

    const isFake = track.timerType === 'FAKE';
    // Neither has hardware to check: the fake timer invents results and this
    // track has none configured at all (#490).
    const noHardware = isFake || isNoTimer;
    const lines = buildDisplayLines(serialLog);

    return (
        <section
            // The track card in Settings links straight here, so the section
            // has to be addressable. `timer-` rather than `track-`, because a
            // track already means something on the settings page.
            id={`timer-${track.id}`}
            style={{
                border: `2px solid ${help.tone}`,
                borderRadius: '12px',
                padding: '1rem 1.25rem',
                marginBottom: '1.5rem',
                background: 'var(--surface-color)',
                // Arrived here from this track's settings card. Scrolling to
                // the section is not enough on its own — a page whose panels
                // all fit does not scroll at all, and then nothing on screen
                // says which of them was asked for. A ring rather than the
                // border, which is already carrying the timer's state.
                boxShadow: highlighted ? '0 0 0 4px var(--cub-scouting-gold)' : undefined,
            }}
        >
            <header style={{ display: 'flex', alignItems: 'baseline', gap: '0.75rem', flexWrap: 'wrap' }}>
                <h2 style={{ margin: 0, fontSize: '1.15rem' }}>{track.name}</h2>
                <span style={{ color: help.tone, fontWeight: 600 }}>{help.label}</span>
                <span style={{ marginLeft: 'auto', color: 'var(--text-muted-color)', fontSize: '0.85rem' }}>
                    {track.laneCount} lanes
                </span>
            </header>

            {detail && (
                <p style={{ margin: '0.5rem 0 0.75rem', color: 'var(--text-strong-muted-color)', fontSize: '0.9rem' }}>
                    {detail}
                </p>
            )}

            <dl
                style={{
                    display: 'grid',
                    gridTemplateColumns: 'max-content 1fr',
                    gap: '0.25rem 1rem',
                    margin: '0 0 0.75rem',
                    fontSize: '0.9rem',
                }}
            >
                <dt style={{ color: 'var(--text-muted-color)' }}>Connection</dt>
                <dd style={{ margin: 0 }}>
                    {isFake
                        ? 'Fake timer (no hardware)'
                        : isNoTimer
                          ? 'No timer — results are entered by hand'
                          : track.timerType === 'AUTO_DETECT_BACKEND'
                            ? 'USB timer plugged into the Trusty Track computer'
                            : 'USB timer plugged into another computer (via browser)'}
                </dd>

                {!isNoTimer && (
                    <>
                        <dt style={{ color: 'var(--text-muted-color)' }}>Device</dt>
                        <dd style={{ margin: 0 }}>{status?.deviceName ?? 'unknown'}</dd>

                        <dt style={{ color: 'var(--text-muted-color)' }}>Port</dt>
                        <dd style={{ margin: 0, fontFamily: MONO }}>
                            {status?.port ?? (track.serialPort || 'none yet')}
                            {!track.serialPort && status?.port && (
                                <span style={{ fontFamily: 'inherit', color: 'var(--success-accent-color)', marginLeft: '0.5rem' }}>
                                    found automatically
                                </span>
                            )}
                        </dd>
                    </>
                )}
            </dl>

            {/*
              Most device descriptions are adapted from DerbyNet and have never
              been run against the hardware they describe. Saying so where the
              operator can see it beats letting a name imply support.
            */}
            {status?.deviceProvenance && (
                <p
                    style={{
                        background: 'var(--warning-bg-color)',
                        border: '1px solid var(--warning-alt-border-color)',
                        borderRadius: '8px',
                        padding: '0.5rem 0.75rem',
                        margin: '0 0 0.75rem',
                        fontSize: '0.85rem',
                        color: 'var(--warning-brown-color)',
                    }}
                >
                    {status.deviceProvenance}
                </p>
            )}

            {/*
              Datasheet claims about the connected model (#553) — shown only
              once a device has identified itself, and only when it claims at
              least one, so a model with none does not grow an empty heading.
            */}
            {status?.deviceName && capabilities.length > 0 && (
                <div style={{ margin: '0 0 0.75rem' }}>
                    <h3 style={{ fontSize: '0.85rem', margin: '0 0 0.3rem', color: 'var(--text-muted-color)' }}>
                        Supported features (per manufacturer)
                    </h3>
                    <ul style={{ margin: 0, paddingLeft: '1.25rem', fontSize: '0.9rem' }}>
                        {capabilities.map((capability) => (
                            <li key={capability.key}>{capability.label}</li>
                        ))}
                    </ul>
                </div>
            )}

            {status?.lastError && (
                <p
                    style={{
                        background: 'var(--danger-notice-bg-color)',
                        border: '1px solid var(--danger-notice-border-color)',
                        borderRadius: '8px',
                        padding: '0.5rem 0.75rem',
                        margin: '0 0 0.75rem',
                        fontSize: '0.9rem',
                    }}
                >
                    {status.lastError}
                </p>
            )}

            {!noHardware && (
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.75rem', flexWrap: 'wrap' }}>
                    {track.timerType === 'AUTO_DETECT_BACKEND' && (
                        <button
                            type="button"
                            onClick={() => run(reconnect, 'connect')}
                            disabled={!isOperator}
                            title={!isOperator ? NEEDS_OPERATOR_PIN_MESSAGE : undefined}
                        >
                            {track.serialPort ? 'Connect' : 'Search for the timer'}
                        </button>
                    )}
                    <button
                        type="button"
                        onClick={() => run(reset, 'reset the timer')}
                        disabled={!isOperator}
                        title={!isOperator ? NEEDS_OPERATOR_PIN_MESSAGE : undefined}
                    >
                        Reset
                    </button>
                    {/*
                      A proxied timer is plugged into whoever's browser is
                      looking at this page, not this machine — so there is no
                      backend "Connect" for it, and the affordance that opens
                      the port is this connector (#330). It is the same
                      component RaceExecution and FreeRaceExecution mount, so
                      a port opened here stays open when the operator moves on
                      to a real heat.
                    */}
                    {track.timerType === 'AUTO_DETECT_PROXY' && (
                        <SerialProxyConnector trackId={track.id} inline />
                    )}
                </div>
            )}

            {!noHardware && (
                <TimerTestPanel
                    trackId={track.id}
                    state={state}
                    testRun={status?.testRun ?? false}
                    deviceName={status?.deviceName ?? null}
                    lastError={status?.lastError ?? null}
                    pendingResults={status?.pendingResults ?? []}
                    isOperator={isOperator}
                />
            )}

            {isFake ? (
                <p style={{ color: 'var(--text-muted-color)', fontSize: '0.9rem', margin: 0 }}>
                    This track is set to the fake timer, so there is no hardware to check. Change it
                    on the <Link to="/system-settings">System Settings</Link> page.
                </p>
            ) : isNoTimer ? (
                <p style={{ color: 'var(--text-muted-color)', fontSize: '0.9rem', margin: 0 }}>
                    This track has no timer configured, so there is no hardware to check. Every
                    heat's result is entered by hand from the race screen. Add a timer on the{' '}
                    <Link to="/system-settings">System Settings</Link> page if you get one later.
                </p>
            ) : (
                <div>
                    <h3 style={{ fontSize: '0.9rem', margin: '0 0 0.4rem', color: 'var(--text-muted-color)' }}>
                        Timer messages
                    </h3>
                    <div
                        style={{
                            background: '#1e1e1e',
                            color: '#dcdcdc',
                            fontFamily: MONO,
                            fontSize: '0.78rem',
                            borderRadius: '8px',
                            padding: '0.6rem 0.75rem',
                            maxHeight: '260px',
                            overflowY: 'auto',
                        }}
                    >
                        {lines.length === 0 ? (
                            <span style={{ color: 'var(--text-subtle-color)' }}>Nothing yet.</span>
                        ) : (
                            lines.map((line, i) => (
                                <div key={i} style={{ whiteSpace: 'pre-wrap' }}>
                                    <span
                                        style={{
                                            color: line.direction === 'TX' ? '#6fbcff' : '#a6e22e',
                                        }}
                                    >
                                        {line.direction === 'TX' ? '→ ' : '← '}
                                    </span>
                                    {renderData(line.data)}
                                    {line.description && (
                                        <span style={{ color: 'var(--text-subtle-color)' }}> {line.description}</span>
                                    )}
                                </div>
                            ))
                        )}
                        <div ref={logEndRef} />
                    </div>
                </div>
            )}
        </section>
    );
};

const TimerDiagnostics: React.FC = () => {
    const [{ data, fetching, error }] = useQuery<DiagnosticTracksQuery, DiagnosticTracksQueryVariables>({
        query: DIAGNOSTIC_TRACKS,
    });
    const tracks: Track[] = data?.tracks ?? [];
    const { hash } = useLocation();
    // #892: startTimerTest, forceResults, reconnectTimer and resetTimer are
    // all operator-only (backend/api/auth.py's OPERATOR_ONLY_MUTATIONS).
    // This page has no route-level role gate — a check-in tablet or an
    // unauthenticated display can open /timer-check the same as the
    // operator — so the buttons that reach those mutations gate themselves.
    const { isOperator } = useRole();

    // A router navigation does not scroll to a fragment the way a page load
    // does, and the sections do not exist until the tracks have arrived — so
    // this waits for both rather than firing on mount. `getElementById` rather
    // than `querySelector`, so a hand-typed hash cannot throw a selector error
    // on a page somebody opened because something was already wrong.
    useEffect(() => {
        if (!hash || tracks.length === 0) return;
        document.getElementById(hash.slice(1))?.scrollIntoView({ block: 'start' });
    }, [hash, tracks.length]);

    // A `#timer-<id>` hash means this was opened from a track's own card in
    // Settings' Tracks section (`TrackCard.tsx`) — land back there rather
    // than on General, which is what a plain `/system-settings` reopens to
    // (#1077). The two nav links into this page carry no hash and get the
    // section-less destination they always have.
    const backDestination = hash.startsWith('#timer-')
        ? { to: '/system-settings?section=tracks', label: 'Back to settings' }
        : { to: '/system-settings', label: 'Back to settings' };

    return (
        <div style={{ padding: '1.5rem', maxWidth: '820px', margin: '0 auto' }}>
            <BackLink destination={backDestination} />
            <h1 style={{ marginTop: 0, display: 'flex', alignItems: 'center', gap: '10px' }}>
                Timer check
                <DocsLink docsKey="timer-check" />
            </h1>
            <p style={{ color: 'var(--text-strong-muted-color)' }}>
                Live view of every track's timer. Use this before the event to confirm the timer is
                plugged in and talking, without setting up a race first. The{' '}
                <DocsLink docsKey="timer-check" label="Hardware Timer guide" />{' '}
                covers connecting one, what each state means, and how to send us a test report.
            </p>

            {fetching && <p>Loading…</p>}
            {error && (
                <p style={{ color: 'var(--danger-plain-color)' }}>
                    {errorText(error, 'The timers could not be loaded.')}
                </p>
            )}
            {!fetching && tracks.length === 0 && (
                <p>
                    No tracks are configured yet. Add one on the{' '}
                    <Link to="/system-settings">System Settings</Link> page.
                </p>
            )}

            {tracks.map(track => (
                <TrackTimer
                    key={track.id}
                    track={track}
                    highlighted={hash === `#timer-${track.id}`}
                    isOperator={isOperator}
                />
            ))}
        </div>
    );
};

export default TimerDiagnostics;
