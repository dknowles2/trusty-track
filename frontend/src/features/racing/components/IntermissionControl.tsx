import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery } from 'urql';
import { Icon } from '@mdi/react';
import { mdiChevronDown, mdiChevronUp, mdiCoffee, mdiPause, mdiPlay, mdiPlus, mdiStop } from '@mdi/js';
import {
  END_INTERMISSION_MUTATION,
  EXTEND_INTERMISSION_MUTATION,
  GET_RACE_INTERMISSION,
  PAUSE_INTERMISSION_MUTATION,
  RESUME_INTERMISSION_MUTATION,
  START_INTERMISSION_MUTATION,
} from '../graphql/queries';
import { useRaceStateChanged } from '../../core/hooks/useRaceStateChanged';
import { useAlert } from '../../../context/AlertContext';
import { errorText } from '../../../utils/errors';
import {
  EXTEND_SECONDS,
  INTERMISSION_PRESETS,
  MAX_DURATION_SECONDS,
  formatCountdown,
  isLiveActive,
  liveRemainingSeconds,
  NONE,
  type IntermissionData,
} from '../intermission';

const MAX_DURATION_MINUTES = MAX_DURATION_SECONDS / 60;
import type {
  EndIntermissionMutation,
  EndIntermissionMutationVariables,
  ExtendIntermissionMutation,
  ExtendIntermissionMutationVariables,
  GetRaceIntermissionQuery,
  GetRaceIntermissionQueryVariables,
  PauseIntermissionMutation,
  PauseIntermissionMutationVariables,
  ResumeIntermissionMutation,
  ResumeIntermissionMutationVariables,
  StartIntermissionMutation,
  StartIntermissionMutationVariables,
} from '../../../gql/operations';

interface IntermissionControlProps {
  raceId: number;
  /**
   * Render as a single toggle button with the presets in a popover, rather
   * than the always-expanded bar (#940). The bar used to be mounted above
   * the Race tab and permanently held its first row for an action called a
   * few times an event; a compact instance is mounted inside
   * `RaceExecution.tsx`'s own headers instead, one per screen state so the
   * control is never unreachable. The logic above is unchanged either way —
   * only this and the JSX below differ.
   */
  compact?: boolean;
}

/**
 * Starting, extending, pausing and ending a race-scoped break (#592).
 *
 * Mounted inside `RaceExecution.tsx`'s own card headers (#940) — that is
 * where the operator is standing when a break is called or ends, the same
 * reasoning that put the displays registry on its own tab rather than in
 * System Settings. The round-summary modal offers the same presets from its
 * own "Take a break" row (see `RaceExecution.tsx`); this is the
 * always-available control for calling one mid-round or from the schedule
 * screen, not only right after a round ends.
 */
export default function IntermissionControl({ raceId, compact = false }: IntermissionControlProps) {
  const { showAlert } = useAlert();
  const [customOpen, setCustomOpen] = useState(false);
  const [customMinutes, setCustomMinutes] = useState('15');
  // Local to this control, not persisted (#177 stage 3) — unlike the
  // duration presets, nothing else about a break is remembered across
  // sessions either (`customMinutes` resets to '15' on every mount), so
  // there is no existing per-race storage this would be joining. Defaults
  // on whenever it is offered at all: an operator who turned on stored
  // clips and has one to show most likely wants the checkbox already
  // ticked rather than one more click every time.
  const [highlightsWanted, setHighlightsWanted] = useState(true);

  const [{ data }, reExecute] = useQuery<
    GetRaceIntermissionQuery,
    GetRaceIntermissionQueryVariables
  >({
    query: GET_RACE_INTERMISSION,
    variables: { raceId },
    pause: !raceId,
  });

  // Offered only when there is something for it to show — the same two
  // conditions `crud.start_intermission` refuses on the server, checked
  // here first so the checkbox never invites a click that would fail.
  const highlightsAvailable = Boolean(data?.initialConfig?.keepReplays) && (data?.race?.replayCount ?? 0) > 0;

  // Another tab — or another mutation on this one — can change the break;
  // this is the display's own leash reused rather than a bespoke poll (see
  // "Telling an audience display what to show" in CLAUDE.md).
  useRaceStateChanged(raceId, () => reExecute({ requestPolicy: 'network-only' }));

  const intermission: IntermissionData = data?.race?.intermission ?? NONE;

  // Ticks the display once a second while a countdown is actually running,
  // so `formatCountdown` reflects the passing second with no server round
  // trip. Not while paused — nothing is counting down, so there is nothing
  // to re-render for.
  const [, setTick] = useState(0);
  useEffect(() => {
    if (!intermission.active || intermission.paused) return;
    const id = window.setInterval(() => setTick((t) => t + 1), 1000);
    return () => window.clearInterval(id);
  }, [intermission.active, intermission.paused, intermission.endsAt]);

  const [, startIntermission] = useMutation<
    StartIntermissionMutation,
    StartIntermissionMutationVariables
  >(START_INTERMISSION_MUTATION);
  const [, extendIntermission] = useMutation<
    ExtendIntermissionMutation,
    ExtendIntermissionMutationVariables
  >(EXTEND_INTERMISSION_MUTATION);
  const [, pauseIntermission] = useMutation<
    PauseIntermissionMutation,
    PauseIntermissionMutationVariables
  >(PAUSE_INTERMISSION_MUTATION);
  const [, resumeIntermission] = useMutation<
    ResumeIntermissionMutation,
    ResumeIntermissionMutationVariables
  >(RESUME_INTERMISSION_MUTATION);
  const [, endIntermission] = useMutation<
    EndIntermissionMutation,
    EndIntermissionMutationVariables
  >(END_INTERMISSION_MUTATION);

  const run = async (
    action: () => Promise<{ error?: unknown }>,
    failureMessage: string,
  ) => {
    const result = await action();
    if (result.error) {
      showAlert(errorText(result.error, failureMessage), 'Error');
      return;
    }
    reExecute({ requestPolicy: 'network-only' });
  };

  const handleStart = (seconds: number) => {
    setCustomOpen(false);
    return run(
      () =>
        startIntermission({
          raceId,
          durationSeconds: seconds,
          label: null,
          highlights: highlightsAvailable && highlightsWanted,
        }),
      'The intermission could not be started.',
    );
  };

  const handleCustomStart = () => {
    const minutes = parseFloat(customMinutes);
    if (!Number.isFinite(minutes) || minutes <= 0) {
      showAlert('Enter a number of minutes greater than zero.', 'Invalid duration');
      return;
    }
    if (minutes > MAX_DURATION_MINUTES) {
      showAlert(
        `Enter a duration of ${MAX_DURATION_MINUTES} minutes or less.`,
        'Invalid duration',
      );
      return;
    }
    return handleStart(Math.round(minutes * 60));
  };

  const handleExtend = () =>
    run(
      () => extendIntermission({ raceId, seconds: EXTEND_SECONDS }),
      'The intermission could not be extended.',
    );

  const handlePauseResume = () =>
    intermission.paused
      ? run(
          () => resumeIntermission({ raceId }),
          'The intermission could not be resumed.',
        )
      : run(() => pauseIntermission({ raceId }), 'The intermission could not be paused.');

  const handleEnd = () =>
    run(() => endIntermission({ raceId }), 'The intermission could not be ended.');

  const now = new Date();
  const active = isLiveActive(intermission, now);
  const remainingForCompact = active ? liveRemainingSeconds(intermission, now) : 0;

  // Shown beside the duration presets, in both layouts, only while there
  // is something highlights could show (#177 stage 3) — a checkbox that
  // always disappoints ("Show replay highlights" with nothing stored) is
  // worse than no checkbox at all, the same reasoning the ceremony's own
  // view option follows (`.claude/rules/displays.md`'s "offered only when
  // the race has an award"). When it is absent, a one-line note says why,
  // so an operator who wants it knows where to turn it on rather than
  // wondering whether the feature exists at all.
  const highlightsToggle = highlightsAvailable ? (
    <label
      style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '0.85rem' }}
    >
      <input
        type="checkbox"
        data-testid="intermission-highlights-checkbox"
        checked={highlightsWanted}
        onChange={(e) => setHighlightsWanted(e.target.checked)}
      />
      Show replay highlights
    </label>
  ) : (
    <span style={{ fontSize: '0.75rem', color: 'var(--muted-text-color)' }}>
      Turn on Keep replay clips in System Settings to show highlights
    </span>
  );

  // The popover closes on an outside click, the same pattern
  // `RaceDetails.tsx`'s overflow menu uses — only wired up in compact mode,
  // since the bar has nothing to pop over.
  const [popoverOpen, setPopoverOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!compact || !popoverOpen) return;
    const handleClickOutside = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setPopoverOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, [compact, popoverOpen]);

  if (compact) {
    return (
      <div ref={containerRef} data-testid="intermission-control" style={{ position: 'relative', display: 'inline-block' }}>
        <button
          type="button"
          className="secondary-btn"
          data-testid="intermission-toggle"
          onClick={() => setPopoverOpen((o) => !o)}
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: '6px',
            padding: '6px 12px',
            fontSize: '0.85rem',
            ...(active
              ? { border: '1px solid var(--cub-scouting-gold)', background: 'var(--warning-bg-color)' }
              : {}),
          }}
        >
          <Icon path={mdiCoffee} size={0.8} />
          {active ? (
            <span
              data-testid="intermission-countdown"
              style={{ fontFamily: 'var(--font-body)', fontVariantNumeric: 'tabular-nums', fontWeight: 'bold' }}
            >
              {intermission.paused ? 'Paused · ' : ''}
              {formatCountdown(remainingForCompact)}
            </span>
          ) : (
            <span>Take a break</span>
          )}
          <Icon path={popoverOpen ? mdiChevronUp : mdiChevronDown} size={0.6} />
        </button>
        {popoverOpen && (
          <div
            data-testid="intermission-popover"
            style={{
              position: 'absolute',
              top: 'calc(100% + 6px)',
              right: 0,
              zIndex: 20,
              background: 'var(--surface-color)',
              border: '1px solid var(--input-border-color)',
              borderRadius: '12px',
              boxShadow: '0 4px 12px rgba(0,0,0,0.15)',
              padding: '12px',
              minWidth: '260px',
              display: 'flex',
              flexDirection: 'column',
              gap: '10px',
            }}
          >
            {active ? (
              <>
                <span style={{ fontWeight: 'bold' }}>{intermission.label || 'Intermission'}</span>
                {intermission.highlights && data?.race?.highlightsSummary && (
                  <span data-testid="intermission-highlights-summary" style={{ fontSize: '0.8rem' }}>
                    Highlights: {data.race.highlightsSummary.clipCount} clip
                    {data.race.highlightsSummary.clipCount === 1 ? '' : 's'} from{' '}
                    {data.race.highlightsSummary.roundName || `Round ${data.race.highlightsSummary.roundNumber}`}
                  </span>
                )}
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px' }}>
                  <button
                    type="button"
                    className="secondary-btn"
                    onClick={handleExtend}
                    style={{ padding: '6px 12px', fontSize: '0.85rem', display: 'flex', alignItems: 'center', gap: '4px' }}
                  >
                    <Icon path={mdiPlus} size={0.7} /> 5 min
                  </button>
                  <button
                    type="button"
                    className="secondary-btn"
                    onClick={handlePauseResume}
                    style={{ padding: '6px 12px', fontSize: '0.85rem', display: 'flex', alignItems: 'center', gap: '4px' }}
                  >
                    <Icon path={intermission.paused ? mdiPlay : mdiPause} size={0.7} />
                    {intermission.paused ? 'Resume' : 'Pause'}
                  </button>
                  <button
                    type="button"
                    className="secondary-btn"
                    onClick={handleEnd}
                    style={{ padding: '6px 12px', fontSize: '0.85rem', display: 'flex', alignItems: 'center', gap: '4px' }}
                  >
                    <Icon path={mdiStop} size={0.7} /> End now
                  </button>
                </div>
              </>
            ) : (
              <>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px' }}>
                  {INTERMISSION_PRESETS.map((preset) => (
                    <button
                      key={preset.seconds}
                      type="button"
                      className="secondary-btn"
                      data-testid={`intermission-preset-${preset.seconds}`}
                      onClick={() => handleStart(preset.seconds)}
                      style={{ padding: '6px 12px', fontSize: '0.85rem' }}
                    >
                      {preset.label}
                    </button>
                  ))}
                </div>
                {customOpen ? (
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                    <input
                      type="number"
                      min={1}
                      max={MAX_DURATION_MINUTES}
                      step={1}
                      value={customMinutes}
                      onChange={(e) => setCustomMinutes(e.target.value)}
                      style={{ width: '64px' }}
                      aria-label="Custom break length, in minutes"
                    />
                    <span style={{ fontSize: '0.8rem' }}>min</span>
                    <button
                      type="button"
                      className="primary-btn"
                      onClick={handleCustomStart}
                      style={{ padding: '6px 12px', fontSize: '0.85rem' }}
                    >
                      Start
                    </button>
                  </div>
                ) : (
                  <button
                    type="button"
                    className="secondary-btn"
                    data-testid="intermission-custom-btn"
                    onClick={() => setCustomOpen(true)}
                    style={{ padding: '6px 12px', fontSize: '0.85rem', alignSelf: 'flex-start' }}
                  >
                    Custom
                  </button>
                )}
                {highlightsToggle}
              </>
            )}
          </div>
        )}
      </div>
    );
  }

  if (!active) {
    return (
      <div
        data-testid="intermission-control"
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          alignItems: 'center',
          gap: '8px',
          padding: '10px 14px',
          marginBottom: '16px',
          borderRadius: '12px',
          border: '1px solid var(--input-border-color)',
          background: 'var(--surface-tint-color)',
        }}
      >
        <Icon path={mdiCoffee} size={0.9} />
        <span style={{ fontWeight: 'bold', marginRight: '4px' }}>Take a break:</span>
        {INTERMISSION_PRESETS.map((preset) => (
          <button
            key={preset.seconds}
            type="button"
            className="secondary-btn"
            data-testid={`intermission-preset-${preset.seconds}`}
            onClick={() => handleStart(preset.seconds)}
            style={{ padding: '6px 12px', fontSize: '0.85rem' }}
          >
            {preset.label}
          </button>
        ))}
        {customOpen ? (
          <>
            <input
              type="number"
              min={1}
              max={MAX_DURATION_MINUTES}
              step={1}
              value={customMinutes}
              onChange={(e) => setCustomMinutes(e.target.value)}
              style={{ width: '64px' }}
              aria-label="Custom break length, in minutes"
            />
            <span style={{ fontSize: '0.8rem' }}>min</span>
            <button
              type="button"
              className="primary-btn"
              onClick={handleCustomStart}
              style={{ padding: '6px 12px', fontSize: '0.85rem' }}
            >
              Start
            </button>
          </>
        ) : (
          <button
            type="button"
            className="secondary-btn"
            data-testid="intermission-custom-btn"
            onClick={() => setCustomOpen(true)}
            style={{ padding: '6px 12px', fontSize: '0.85rem' }}
          >
            Custom
          </button>
        )}
        {highlightsToggle}
      </div>
    );
  }

  const remaining = liveRemainingSeconds(intermission, now);

  return (
    <div
      data-testid="intermission-control"
      style={{
        display: 'flex',
        flexWrap: 'wrap',
        alignItems: 'center',
        gap: '12px',
        padding: '10px 14px',
        marginBottom: '16px',
        borderRadius: '12px',
        border: '1px solid var(--cub-scouting-gold)',
        background: 'var(--warning-bg-color)',
      }}
    >
      <Icon path={mdiCoffee} size={1} />
      <span style={{ fontWeight: 'bold' }}>{intermission.label || 'Intermission'}</span>
      {intermission.highlights && data?.race?.highlightsSummary && (
        <span data-testid="intermission-highlights-summary" style={{ fontSize: '0.8rem' }}>
          Highlights: {data.race.highlightsSummary.clipCount} clip
          {data.race.highlightsSummary.clipCount === 1 ? '' : 's'} from{' '}
          {data.race.highlightsSummary.roundName || `Round ${data.race.highlightsSummary.roundNumber}`}
        </span>
      )}
      {/* Not a system `monospace` (#821) — see `.overlay-time` in
          `index.css`. */}
      <span
        data-testid="intermission-countdown"
        style={{
          fontFamily: 'var(--font-body)',
          fontVariantNumeric: 'tabular-nums',
          fontSize: '1.3rem',
          fontWeight: 'bold',
        }}
      >
        {formatCountdown(remaining)}
      </span>
      {intermission.paused && (
        <span style={{ fontSize: '0.8rem', textTransform: 'uppercase', fontWeight: 'bold' }}>
          Paused
        </span>
      )}
      <button
        type="button"
        className="secondary-btn"
        onClick={handleExtend}
        style={{ padding: '6px 12px', fontSize: '0.85rem', display: 'flex', alignItems: 'center', gap: '4px' }}
      >
        <Icon path={mdiPlus} size={0.7} /> 5 min
      </button>
      <button
        type="button"
        className="secondary-btn"
        onClick={handlePauseResume}
        style={{ padding: '6px 12px', fontSize: '0.85rem', display: 'flex', alignItems: 'center', gap: '4px' }}
      >
        <Icon path={intermission.paused ? mdiPlay : mdiPause} size={0.7} />
        {intermission.paused ? 'Resume' : 'Pause'}
      </button>
      <button
        type="button"
        className="secondary-btn"
        onClick={handleEnd}
        style={{ padding: '6px 12px', fontSize: '0.85rem', display: 'flex', alignItems: 'center', gap: '4px' }}
      >
        <Icon path={mdiStop} size={0.7} /> End now
      </button>
    </div>
  );
}
