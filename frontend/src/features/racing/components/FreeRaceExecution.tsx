import React, { useState, useEffect, useRef } from 'react';
import { useMutation, useSubscription, gql } from 'urql';
import { FakeTimerMole } from './FakeTimerMole';
import { SerialProxyConnector } from './SerialProxyConnector';
import { TIMER_STATUS_SUBSCRIPTION, PREPARE_HEAT } from '../graphql/queries';
import Modal from '../../../components/ui/Modal';
import { Icon } from '@mdi/react';
import { mdiRefresh, mdiPencil, mdiRacingHelmet, mdiTrophy, mdiArrowRight } from '@mdi/js';
import { LaneAssignment } from './FreeRaceLaneSetup';
import RacerAvatar from '../../management/components/RacerAvatar';
import type { Lane, LaneInput } from '../types';
import { assignPlaces, cleared, formatLaneTime, shouldDerivePlacesForFreeRace, toInput } from '../lanes';
import { TimerStatusBadge } from './TimerStatusBadge';
import { useAlert } from '../../../context/AlertContext';
import { useTerminology } from '../../../context/TerminologyContext';
import { errorText } from '../../../utils/errors';
import type {
  DeleteFreeRaceHeatMutation,
  DeleteFreeRaceHeatMutationVariables,
  FreeRaceHeatSubscription,
  FreeRaceHeatSubscriptionVariables,
  PrepareHeatMutation,
  PrepareHeatMutationVariables,
  RecordFreeRaceResultMutation,
  RecordFreeRaceResultMutationVariables,
  ResetTimerMutation,
  ResetTimerMutationVariables,
  TimerStatusSubscription,
  TimerStatusSubscriptionVariables,
} from '../../../gql/operations';

const RESET_TIMER = gql`
  mutation ResetTimer($trackId: Int!) {
    resetTimer(trackId: $trackId)
  }
`;

interface RacerSummary {
  id: number;
  firstName: string;
  lastName: string;
  carNumber: number | null;
  racerImageUrl?: string | null;
}

interface FreeRaceExecutionProps {
  heatId: number;
  laneAssignments: LaneAssignment[];
  racers: Record<number, RacerSummary>;
  timerType: string | null;
  trackId?: number | null;
  onRunAnother: () => void;
  debugMode?: boolean;
}

const RECORD_FREE_RACE_RESULT = gql`
  mutation RecordFreeRaceResult($heatId: Int!, $lanes: [HeatLaneInput!]!) {
    recordFreeRaceResult(heatId: $heatId, lanes: $lanes) {
      id
      recorded
      lanes {
        lane
        racerId
        placeholderSlot
        time
        place
        skipped
      }
    }
  }
`;

const DELETE_FREE_RACE_HEAT = gql`
  mutation DeleteFreeRaceHeat($heatId: Int!) {
    deleteFreeRaceHeat(heatId: $heatId)
  }
`;

const FREE_RACE_HEAT_SUBSCRIPTION = gql`
  subscription FreeRaceHeat($heatId: Int!) {
    freeRaceHeat(heatId: $heatId) {
      id
      recorded
      lanes {
        lane
        racerId
        placeholderSlot
        time
        place
        skipped
      }
    }
  }
`;

export const FreeRaceExecution: React.FC<FreeRaceExecutionProps> = ({
  heatId,
  laneAssignments,
  racers,
  timerType,
  trackId,
  onRunAnother,
}) => {
  const { showConfirm, showAlert } = useAlert();
  const { vehicle, vehicleLower } = useTerminology();
  const [results, setResults] = useState<Lane[] | null>(null);
  const lastPreparedIdRef = useRef<number | null>(null);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [isEditModalOpen, setIsEditModalOpen] = useState(false);
  const [editingResults, setEditingResults] = useState<LaneInput[]>([]);

  const [, recordResult] = useMutation<RecordFreeRaceResultMutation, RecordFreeRaceResultMutationVariables>(
    RECORD_FREE_RACE_RESULT,
  );
  const [, deleteFreeRaceHeat] = useMutation<
    DeleteFreeRaceHeatMutation,
    DeleteFreeRaceHeatMutationVariables
  >(DELETE_FREE_RACE_HEAT);
  const [, resetTimer] = useMutation<ResetTimerMutation, ResetTimerMutationVariables>(RESET_TIMER);
  const [, prepareHeat] = useMutation<PrepareHeatMutation, PrepareHeatMutationVariables>(PREPARE_HEAT);

  // Subscribe to the specific free race heat to get results when they arrive
  const [heatSubResult] = useSubscription<
    FreeRaceHeatSubscription,
    FreeRaceHeatSubscription,
    FreeRaceHeatSubscriptionVariables
  >({
    query: FREE_RACE_HEAT_SUBSCRIPTION,
    variables: { heatId },
  });

  // A free heat holds its schedule in `lanes` from the moment it is created, so
  // `lanes` alone cannot say whether it has been *run*. `recorded` answers that
  // — the server checks whether anything was timed (#6).
  const heatSub = heatSubResult.data?.freeRaceHeat;
  const [prevRecorded, setPrevRecorded] = useState<boolean | undefined>(undefined);
  const currentRecorded: boolean | undefined = heatSub?.recorded;

  if (currentRecorded !== prevRecorded) {
    setPrevRecorded(currentRecorded);
    setResults(currentRecorded ? (heatSub?.lanes ?? []) : null);
  }

  // Subscribe to timer status
  const [subResult] = useSubscription<
    TimerStatusSubscription,
    TimerStatusSubscription,
    TimerStatusSubscriptionVariables
  >({
    query: TIMER_STATUS_SUBSCRIPTION,
    variables: { trackId: trackId ?? 0 },
    pause: !trackId,
  });

  const timerState: string = subResult.data?.timerStatus?.status?.state ?? 'IDLE';

  // Results are completed if we have lane_results from the backend
  // In Phase 1, we expect the backend to record results automatically
  // but we might need to fetch them if they aren't in props yet.
  // Actually, FreeRaceTab might give us the updated heat.
  // For now, let's just drive isRunning/isCompleted from timerState and local state

  const isRunning = timerState === 'RUNNING';
  const isCompleted = results !== null;

  // A track with no timer (#490): arming is refused server-side, and this
  // screen's only route to a result is the same hand-entry modal Override
  // uses on Race Execution.
  const hasTimer = timerType !== 'NONE';

  // Reset timer state when it stops
  const [prevIsRunning, setPrevIsRunning] = useState(isRunning);
  if (isRunning !== prevIsRunning) {
    setPrevIsRunning(isRunning);
    if (!isRunning) {
      setElapsedSeconds(0);
    }
  }

  // Auto-prepare heat when a new heatId is provided
  useEffect(() => {
    if (hasTimer && timerState === 'IDLE' && results === null && heatId) {
      if (heatId !== lastPreparedIdRef.current) {
        prepareHeat({ heatId, isFreeRace: true });
        lastPreparedIdRef.current = heatId;
      }
    }
    // Only run when heatId, timerState, results or hasTimer changes
  }, [heatId, timerState, results, prepareHeat, hasTimer]);


  // Timer for elapsed display
  useEffect(() => {
    if (!isRunning) {
      return;
    }
    const start = Date.now();
    const interval = setInterval(() => {
      setElapsedSeconds((Date.now() - start) / 1000);
    }, 100);
    return () => clearInterval(interval);
  }, [isRunning]);

  const openEditModal = () => {
    const base: LaneInput[] = results
      ? results.map(toInput)
      : laneAssignments.map((a) => ({
        lane: a.lane,
        racerId: a.racerId,
        placeholderSlot: null,
        time: null,
        place: null,
        skipped: false,
      }));
    setEditingResults(base.map((r) => ({ ...r })));
    setIsEditModalOpen(true);
  };

  const handleSaveEdit = async () => {
    // A recorded 0.0 (or any time <= 0) is a DNF, not a finish — assignPlaces
    // mirrors the backend rule (issue #308) so a hand-corrected DNF is never
    // stamped first place by an ascending sort that treats it as the fastest.
    // That only applies on a timed track, though: on a no-timer track (#490)
    // the modal below takes a hand-typed place directly, and assignPlaces
    // reading "no time anywhere" as "clear every place" would erase it
    // (#526) — shouldDerivePlacesForFreeRace is the same gate the official
    // Override/Edit modal applies via shouldDerivePlaces.
    const finalResults = shouldDerivePlacesForFreeRace(hasTimer)
      ? assignPlaces(editingResults)
      : editingResults;

    const res = await recordResult({ heatId, lanes: finalResults });
    if (res.error) {
      // The screen must not flip to "completed" showing times the server
      // never stored — a viewer-role device holding no PIN, or a dropped
      // connection, would otherwise disagree with the freeRaceHeat
      // subscription for the rest of the session.
      showAlert(errorText(res.error, 'The results could not be saved.'), 'Error');
      return;
    }

    setResults(
      res.data?.recordFreeRaceResult?.lanes ??
        finalResults.map((l) => ({
          lane: l.lane,
          racerId: l.racerId ?? null,
          placeholderSlot: l.placeholderSlot ?? null,
          time: l.time ?? null,
          place: l.place ?? null,
          skipped: l.skipped ?? false,
        })),
    );

    setIsEditModalOpen(false);
  };

  const handleNextHeat = async () => {
    // If not completed, we should probably delete the current heat to avoid clutter
    if (!isCompleted) {
      const delRes = await deleteFreeRaceHeat({ heatId });
      if (delRes.error) {
        showAlert(errorText(delRes.error, 'The heat could not be deleted.'), 'Error');
        return;
      }
      if (trackId) {
        const resetRes = await resetTimer({ trackId });
        if (resetRes.error) {
          showAlert(errorText(resetRes.error, 'The timer could not be reset.'), 'Error');
          return;
        }
      }
    }
    onRunAnother();
  };

  const handleResetHeat = async () => {
    const confirmed = await showConfirm(
      isCompleted
        ? "This will clear the current results and allow you to run this heat again."
        : "This will reset the timer and get it ready for this heat.",
      "Reset Heat",
      "Reset",
      "danger"
    );
    if (confirmed) {
      if (isCompleted) {
        // `cleared` keeps the lane assignment and drops the times, which is
        // what re-running means. This used to send `results: "null"`, left
        // over from when the mutation took the blob as a string — the required
        // `lanes` variable was simply missing, so the server kept the old
        // times while the screen showed an empty heat.
        const clearRes = await recordResult({ heatId, lanes: cleared(results ?? []) });
        if (clearRes.error) {
          showAlert(errorText(clearRes.error, 'The results could not be cleared.'), 'Error');
          return;
        }
        setResults(null);
      }
      lastPreparedIdRef.current = null; // Allow re-prepare
      if (trackId) {
        const resetRes = await resetTimer({ trackId });
        if (resetRes.error) {
          showAlert(errorText(resetRes.error, 'The timer could not be reset.'), 'Error');
          return;
        }
      }
      const prepRes = await prepareHeat({ heatId, isFreeRace: true });
      if (prepRes.error) {
        showAlert(errorText(prepRes.error, 'The timer could not be prepared for this heat.'), 'Error');
        return;
      }
      lastPreparedIdRef.current = heatId;
    }
  };

  const handlePlaceChange = (index: number, value: string) => {
    // Same sanity check the official Override/Edit modal applies to a
    // hand-typed place (#524): a positive whole number, or unplaced.
    const parsed = parseInt(value, 10);
    const place = Number.isInteger(parsed) && parsed >= 1 ? parsed : null;
    setEditingResults((prev) => prev.map((x, i) => (i === index ? { ...x, place } : x)));
  };

  const getRacerDisplay = (racerId: number | null) => {
    if (racerId === null) return null;
    const r = racers[racerId];
    if (!r) return `Racer #${racerId}`;
    return `${r.firstName} ${r.lastName}${r.carNumber != null ? ` #${r.carNumber}` : ''}`;
  };

  const pendingResults = subResult.data?.timerStatus?.status?.pendingResults ?? [];

  const laneResultMap: Record<number, Lane> = {};
  if (results) {
    results.forEach((r) => { laneResultMap[r.lane] = r; });
  } else {
    // Show pending results if official results aren't in yet
    pendingResults.forEach((r: { lane: number; time: number | null; place: number | null }) => {
      laneResultMap[r.lane] = {
        lane: r.lane,
        racerId: laneAssignments.find(a => a.lane === r.lane)?.racerId ?? null,
        placeholderSlot: null,
        time: r.time,
        place: r.place,
        skipped: false,
      };
    });
  }

  const showProxyControls = timerType === 'AUTO_DETECT_PROXY';

  return (
    <div style={{ maxWidth: '1000px', margin: '0 auto' }}>
      <div style={{ background: 'var(--surface-color)', borderRadius: '12px', padding: '30px', boxShadow: '0 4px 12px rgba(0,0,0,0.15)', borderTop: '8px solid var(--scouting-blue)' }}>
        {showProxyControls && trackId != null && (
          <SerialProxyConnector trackId={trackId} />
        )}
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '20px' }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '12px', flexWrap: 'wrap' }}>
              <h2 style={{ margin: 0, fontSize: '2rem' }}>Free Race Heat</h2>
              {trackId != null && hasTimer && <TimerStatusBadge trackId={trackId} />}
              <Icon path={mdiRacingHelmet} size={1.2} color="var(--scouting-blue)" />
            </div>
            <div style={{
              background: 'var(--info-panel-bg-color)',
              borderRadius: '12px',
              padding: '4px 12px',
              fontSize: '0.85rem',
              fontWeight: 'bold',
              color: 'var(--scouting-blue)',
              marginTop: '5px',
              display: 'inline-block'
            }}>
              Results do not affect standings
            </div>
          </div>

          <div style={{ display: 'flex', gap: '10px' }}>
            {isCompleted ? (
              <>
                <button
                  onClick={handleResetHeat}
                  style={{
                    padding: '4px 12px',
                    fontSize: '0.9rem',
                    background: 'var(--caution-bg-color)',
                    color: 'var(--caution-text-color)',
                    border: '1px solid var(--caution-border-color)',
                    borderRadius: '4px',
                    cursor: 'pointer',
                    fontWeight: 'bold',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '5px'
                  }}
                >
                  <Icon path={mdiRefresh} size={0.7} /> Reset Heat
                </button>
                <button
                  onClick={openEditModal}
                  style={{
                    padding: '4px 12px',
                    fontSize: '0.9rem',
                    background: 'var(--surface-soft-color)',
                    color: 'var(--text-emphasis-color)',
                    border: '1px solid var(--input-border-color)',
                    borderRadius: '4px',
                    cursor: 'pointer',
                    fontWeight: 'bold',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '5px'
                  }}
                >
                  <Icon path={mdiPencil} size={0.7} /> Edit
                </button>
                <button
                  onClick={onRunAnother}
                  className="primary-btn"
                  style={{
                    padding: '4px 12px',
                    fontSize: '0.9rem',
                    background: 'var(--scouting-blue)',
                    color: 'var(--on-primary-color)',
                    border: 'none',
                    borderRadius: '4px',
                    cursor: 'pointer',
                    fontWeight: 'bold',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '5px'
                  }}
                >
                  <Icon path={mdiArrowRight} size={0.7} /> Next Heat
                </button>
              </>
            ) : !hasTimer ? (
              // No timer to arm (#490) — the only route to a result is
              // hand entry, so it is offered directly rather than behind a
              // "Waiting for Timer..." message nothing is ever going to
              // resolve.
              <button
                onClick={openEditModal}
                className="primary-btn"
                style={{
                  padding: '6px 16px',
                  fontSize: '0.95rem',
                  background: 'var(--cub-scouting-gold)',
                  color: 'var(--text-emphasis-color)',
                  border: 'none',
                  borderRadius: '6px',
                  cursor: 'pointer',
                  fontWeight: 'bold',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '5px'
                }}
              >
                <Icon path={mdiPencil} size={0.7} /> Enter Results
              </button>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '10px', alignItems: 'flex-end' }}>
                <div style={{
                  padding: '8px 20px',
                  fontSize: '1.15rem',
                  background: isRunning ? 'var(--active-accent-color)' : 'var(--background-color)',
                  color: isRunning ? 'var(--on-primary-color)' : 'var(--text-muted-color)',
                  borderRadius: '4px',
                  fontWeight: 'bold',
                  border: isRunning ? 'none' : '1px solid var(--border-color)',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '10px'
                }}>
                  {isRunning && <span className="pulse-dot" style={{ width: '12px', height: '12px', background: 'var(--surface-color)', borderRadius: '50%' }} />}
                  {isRunning ? `Racing... ${elapsedSeconds.toFixed(1)}s` : 'Waiting for Timer...'}
                </div>
                <div style={{ display: 'flex', gap: '8px' }}>
                  <button
                    onClick={handleResetHeat}
                    className="secondary-btn"
                    style={{ padding: '6px 12px', fontSize: '0.8rem', background: 'var(--caution-bg-color)', color: 'var(--caution-text-color)', border: '1px solid var(--caution-border-color)', display: 'flex', alignItems: 'center', gap: '4px' }}
                  >
                    <Icon path={mdiRefresh} size={0.6} /> Reset Heat
                  </button>
                  <button
                    onClick={handleNextHeat}
                    className="secondary-btn"
                    style={{ padding: '6px 12px', fontSize: '0.8rem', display: 'flex', alignItems: 'center', gap: '4px' }}
                  >
                    <Icon path={mdiArrowRight} size={0.6} /> Next Heat
                  </button>
                </div>
                <style>{`
                      .pulse-dot { animation: pulse 1s infinite; }
                      @keyframes pulse { 0% { opacity: 0.4; } 50% { opacity: 1; } 100% { opacity: 0.4; } }
                  `}</style>
              </div>
            )}
          </div>
        </div>

        <div style={{ display: 'grid', gap: '15px' }}>
          {laneAssignments.map((a) => {
            const r = laneResultMap[a.lane];
            const racer = a.racerId ? racers[a.racerId] : null;
            const isEmpty = a.racerId === null;

            return (
              <div key={a.lane} style={{
                display: 'flex',
                alignItems: 'center',
                padding: '15px',
                background: 'var(--surface-tint-color)',
                borderRadius: '8px',
                borderLeft: '5px solid var(--scouting-blue)',
                opacity: isEmpty ? 0.6 : 1
              }}>
                <div style={{ fontSize: '1.2rem', fontWeight: 'bold', width: '80px', color: 'var(--text-muted-color)' }}>Lane {a.lane}</div>

                <div style={{
                  flex: 1,
                  padding: '10px 15px',
                  background: r?.place === 1 ? 'var(--highlight-blue-tint-color)' : 'transparent',
                  border: r?.place === 1 ? '1px solid var(--scouting-blue)' : '1px solid transparent',
                  borderRadius: '8px',
                  display: 'flex',
                  alignItems: 'center'
                }}>
                  <div style={{ width: '80px', height: '80px', borderRadius: '50%', overflow: 'hidden', marginRight: '15px', background: 'transparent', display: 'flex', justifyContent: 'center', alignItems: 'center' }}>
                    <RacerAvatar
                      racer={{
                        id: a.racerId || 0,
                        first_name: racer?.firstName || '',
                        last_name: racer?.lastName || '',
                        racer_image_url: racer?.racerImageUrl
                      }}
                      size="80px"
                    />
                  </div>

                  <div style={{ flex: 1 }}>
                    {isEmpty ? (
                      <em style={{ color: 'var(--text-faint-color)', fontSize: '1.3rem' }}>(empty)</em>
                    ) : (
                      <>
                        <div style={{ fontSize: '1.3rem', fontWeight: 'bold' }}>{racer?.firstName} {racer?.lastName}</div>
                        {racer?.carNumber != null && <div style={{ fontSize: '0.9rem', color: 'var(--text-muted-color)' }}>{vehicle} #{racer.carNumber}</div>}
                      </>
                    )}
                  </div>

                  <div style={{ display: 'flex', alignItems: 'center', gap: '20px' }}>
                    <div style={{ fontSize: '1.5rem', fontFamily: 'var(--font-body)', fontVariantNumeric: 'tabular-nums', fontWeight: 'bold' }}>
                      {formatLaneTime(r?.time) ?? '--'}
                    </div>
                    {r?.place != null && (
                      <div style={{
                        display: 'flex',
                        flexDirection: 'column',
                        alignItems: 'center',
                        width: '60px',
                        padding: '5px',
                        borderRadius: '8px',
                        background: r.place === 1 ? 'var(--scouting-blue)' :
                          r.place === 2 ? 'var(--surface-strong-color)' :
                            r.place === 3 ? 'var(--rank-bronze-color)' : 'transparent',
                        color: r.place === 1 ? 'var(--on-primary-color)' : 'inherit',
                        boxShadow: r.place <= 3 ? '0 2px 4px rgba(0,0,0,0.1)' : 'none'
                      }}>
                        {r.place <= 3 ? (
                          <Icon
                            path={mdiTrophy}
                            size={1}
                            color={r.place === 1 ? 'var(--on-primary-color)' :
                              r.place === 2 ? 'var(--rank-silver-icon-color)' : 'var(--rank-bronze-icon-color)'}
                          />
                        ) : (
                          <span style={{ fontSize: '1.2rem', fontWeight: 'bold' }}>{r.place}th</span>
                        )}
                        {r.place <= 3 && <span style={{ fontSize: '0.7rem', fontWeight: 'bold', lineHeight: 1 }}>
                          {r.place === 1 ? '1st' : r.place === 2 ? '2nd' : '3rd'}
                        </span>}
                      </div>
                    )}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Fake timer mole */}
      {timerType === 'FAKE' && (
        <FakeTimerMole
          isOpen={!isCompleted}
          heatId={heatId}
          trackId={trackId ?? 0}
          isFreeRace={true}
        />
      )}

      {/* Edit results modal */}
      <Modal isOpen={isEditModalOpen} onClose={() => setIsEditModalOpen(false)} title="Edit Free Race Results">
        <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
          {/* A no-timer track (#490) has nothing to arm and no time to read
              off, so the modal takes a hand-typed finishing order instead —
              the same column swap the official Override/Edit modal makes,
              keyed here on the track's timer rather than the race's scoring
              strategy, since a free heat is never scored either way (#526). */}
          {!hasTimer && (
            <p style={{ margin: 0, color: 'var(--text-muted-color)', fontSize: '0.9rem' }}>
              No timer is connected to this track. Enter each {vehicleLower}'s finishing place
              instead.
            </p>
          )}
          {editingResults.map((r, idx) => (
            <div key={r.lane} style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
              <span style={{ minWidth: '60px', fontWeight: 'bold', color: 'var(--text-muted-color)' }}>Lane {r.lane}</span>
              <span style={{ flex: 1 }}>
                {r.racerId == null ? <em style={{ color: 'var(--text-faint-color)' }}>(empty)</em> : getRacerDisplay(r.racerId)}
              </span>
              {hasTimer ? (
                <input
                  type="number"
                  step="0.0001"
                  min="0"
                  value={r.time ?? ''}
                  onChange={(e) => {
                    const val = e.target.value === '' ? null : parseFloat(e.target.value);
                    setEditingResults((prev) =>
                      prev.map((x, i) => (i === idx ? { ...x, time: val } : x))
                    );
                  }}
                  placeholder="Time (s)"
                  style={{ padding: '6px', borderRadius: '4px', border: '1px solid var(--input-border-color)', width: '120px', textAlign: 'right' }}
                  disabled={r.racerId == null}
                />
              ) : (
                <input
                  type="number"
                  step="1"
                  min="1"
                  value={r.place ?? ''}
                  onChange={(e) => handlePlaceChange(idx, e.target.value)}
                  placeholder="Place"
                  style={{ padding: '6px', borderRadius: '4px', border: '1px solid var(--input-border-color)', width: '120px', textAlign: 'right' }}
                  disabled={r.racerId == null}
                />
              )}
            </div>
          ))}
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px', marginTop: '8px' }}>
            <button onClick={() => setIsEditModalOpen(false)} style={{ padding: '8px 18px', borderRadius: '6px', border: '1px solid var(--input-border-color)', background: 'var(--surface-color)', cursor: 'pointer' }}>
              Cancel
            </button>
            <button onClick={handleSaveEdit} style={{ padding: '8px 18px', borderRadius: '6px', border: 'none', background: 'var(--error)', color: 'var(--on-primary-color)', fontWeight: 'bold', cursor: 'pointer' }}>
              Save Results
            </button>
          </div>
        </div>
      </Modal>
    </div>
  );
};
