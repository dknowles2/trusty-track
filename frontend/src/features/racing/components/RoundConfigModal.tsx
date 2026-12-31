import React, { useEffect, useRef, useState } from 'react';
import { useQuery } from 'urql';
import Modal from '../../../components/ui/Modal';
import { Icon } from '@mdi/react';
import { mdiInformation } from '@mdi/js';
import { useTerminology } from '../../../context/TerminologyContext';
import { HowItsRacedFields, type RaceStyle } from './HowItsRacedFields';
import { WhichCarsRaceFields } from './WhichCarsRaceFields';
import { PickFieldByHandCheckbox } from './PickFieldByHandCheckbox';
import { FormatFields } from './FormatFields';
import { HowHeatsAreBuiltFields } from './HowHeatsAreBuiltFields';
import { SCHEDULING_ALGORITHMS } from '../graphql/queries';
import type {
  SchedulingAlgorithmsQuery,
  SchedulingAlgorithmsQueryVariables,
} from '../../../gql/operations';

interface RoundConfigModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSubmit: (config: {
    name: string;
    schedulingStrategy: string;
    advancementSource?: string;
    advancementNumRacers?: number;
    advancementFromBottom?: boolean;
    eliminationLosses?: number;
    balancedPhases?: number;
    runsPerLane: number;
    generalType?: string;
    pickFieldByHand?: boolean;
    /** "How heats are built" (#1090, part D) — meaningless outside GENERAL,
     * the same as `generalType`; only ever sent alongside it. */
    algorithm?: string;
  }) => Promise<void>;
  racerCount: number;
  totalRacerCount?: number;
  racingGroupCount: number;
  laneCount: number;
  championshipTrophies: number;
  hasGeneralRound: boolean;
  /** The latest championship round, when one exists — what a new round can
   * chain from ("top ten, then top three"). Null before any exist. */
  lastChampionshipRound?: { id: number; name: string | null } | null;
  /** The id of this race's sole Elimination qualifying round, when it has
   * one and no other general round exists to feed the aggregate standings
   * instead (`championshipChaining.ts`'s `soleEliminationRoundId`, #1054).
   * Elimination heats never feed the aggregate standings
   * (`.claude/rules/scheduling.md`'s "Ladderless elimination"), so
   * "Overall"/"Each {group}" would draw from an empty field forever here —
   * the same reason `createRoundWizard` chains its own first championship
   * round to the elimination round rather than offering a source that can
   * never fill. Null for every other race shape (no general round yet, a
   * General or Balanced qualifier, or a mixed race), where those two options
   * work exactly as they always have. */
  eliminationRoundId?: number | null;
}

export const RoundConfigModal: React.FC<RoundConfigModalProps> = ({
  isOpen,
  onClose,
  onSubmit,
  racerCount,
  totalRacerCount,
  racingGroupCount,
  laneCount,
  championshipTrophies,
  hasGeneralRound,
  lastChampionshipRound,
  eliminationRoundId = null
}) => {
  const { group, vehiclesLower } = useTerminology();
  const [type, setType] = useState<'GENERAL' | 'CHAMPIONSHIP'>('GENERAL');
  const [generalType, setGeneralType] = useState<'ALL' | 'EACH_GROUP'>('ALL');
  const [raceStyle, setRaceStyle] = useState<RaceStyle>('GENERAL');
  const [eliminationLosses, setEliminationLosses] = useState(3);
  const [balancedPhases, setBalancedPhases] = useState(Math.max(1, laneCount));
  // "How heats are built" (#1090, part D) — meaningless outside GENERAL,
  // same as `generalType` above.
  const [algorithm, setAlgorithm] = useState('PPC');
  const [name, setName] = useState('');
  // Defaults to the elimination round's own survivors when that is the
  // only working answer for this race (#1054) — otherwise "Overall", as
  // always. A lazy initializer rather than an effect: by the time this
  // modal can be opened, the race's rounds are already loaded, so there is
  // no later moment at which this would need to change out from under an
  // operator already using the picker.
  const [source, setSource] = useState<'ALL' | 'EACH_GROUP' | 'PREVIOUS' | 'ELIMINATION'>(
    () => (eliminationRoundId != null ? 'ELIMINATION' : 'ALL')
  );
  const [numTopRacers, setNumTopRacers] = useState(championshipTrophies);
  const [fromBottom, setFromBottom] = useState(false);
  const [pickFieldByHand, setPickFieldByHand] = useState(false);
  const [runsPerLane, setRunsPerLane] = useState(1);
  const [loading, setLoading] = useState(false);

  // Every registered algorithm at this exact field/lane shape (#1090, part
  // D) — feeds the "How heats are built" disclosure below.
  const [{ data: schedulingAlgorithmsData }] = useQuery<
    SchedulingAlgorithmsQuery,
    SchedulingAlgorithmsQueryVariables
  >({
    query: SCHEDULING_ALGORITHMS,
    variables: { racerCount, laneCount },
  });
  const schedulingOptions = schedulingAlgorithmsData?.schedulingAlgorithms ?? [];

  /** The modal stays mounted across a close/reopen (it is the parent that
   * toggles `isOpen`), so nothing above resets on its own. A general round
   * can be deleted while it is closed, and without this a `type` of
   * CHAMPIONSHIP chosen last time it was open would survive into a reopen
   * where `hasGeneralRound` is now false — briefly true (the tab reads
   * `effectiveType`, so it never *shows* CHAMPIONSHIP), but the moment an
   * operator schedules a new general round and reopens, the stale tab
   * silently comes back. Reset on the open transition, not on every render
   * while open, or a mid-session change to `hasGeneralRound` would bounce an
   * operator mid-edit back to General. */
  const wasOpen = useRef(isOpen);
  useEffect(() => {
    if (isOpen && !wasOpen.current) {
      setType('GENERAL');
      setName('');
      setPickFieldByHand(false);
    }
    wasOpen.current = isOpen;
  }, [isOpen]);

  /** Switch tab, and give the round the default name for its kind.
   *
   * Done here rather than in an effect watching `type`: the name follows the
   * tab the operator clicked, so the click is where it belongs. An effect had
   * to run after the render that changed the tab, which is a second render to
   * say something already known.
   */
  const chooseType = (next: 'GENERAL' | 'CHAMPIONSHIP') => {
    setType(next);
    setName(next === 'CHAMPIONSHIP' ? (fromBottom ? 'Slowest Race' : 'Championship Round') : '');
  };

  /** Flip the direction, and swap the default name along with it — but only
   * if the operator has not typed their own. */
  const chooseDirection = (nextFromBottom: boolean) => {
    setFromBottom(nextFromBottom);
    if (name === '' || name === 'Championship Round' || name === 'Slowest Race') {
      setName(nextFromBottom ? 'Slowest Race' : 'Championship Round');
    }
  };

  /** Same rule for the general round's race style. */
  const chooseStyle = (next: RaceStyle) => {
    setRaceStyle(next);
    if (name === '' || name === 'Elimination Round' || name === 'Balanced Round') {
      setName(
        next === 'ELIMINATION' ? 'Elimination Round'
        : next === 'BALANCED' ? 'Balanced Round'
        : ''
      );
    }
  };

  // A championship round needs a general round to draw its field from. If the
  // last one is deleted while this is open, the choice is no longer available
  // — derived rather than corrected afterwards, so there is never a render in
  // which the modal offers something impossible.
  const effectiveType = hasGeneralRound ? type : 'GENERAL';

  // The submit button's own count (#947) — "By {group}" is the one format
  // that creates more than one round, one per racing group, matching the
  // "Will create N rounds" note shown right above the Format picker.
  // Everything else, including every championship round, is exactly one.
  const roundsToCreate =
    effectiveType === 'GENERAL' && raceStyle === 'GENERAL' && generalType === 'EACH_GROUP'
      ? racingGroupCount
      : 1;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    try {
      const isElimination = effectiveType === 'GENERAL' && raceStyle === 'ELIMINATION';
      const isBalanced = effectiveType === 'GENERAL' && raceStyle === 'BALANCED';
      await onSubmit({
        name,
        schedulingStrategy: isElimination ? 'ELIMINATION' : isBalanced ? 'BALANCED' : 'GENERAL',
        advancementSource:
          effectiveType === 'CHAMPIONSHIP'
            ? source === 'PREVIOUS' && lastChampionshipRound
              ? `ROUND:${lastChampionshipRound.id}`
              : source === 'ELIMINATION' && eliminationRoundId != null
                ? `ROUND:${eliminationRoundId}`
                : source
            : undefined,
        advancementNumRacers: effectiveType === 'CHAMPIONSHIP' ? numTopRacers : undefined,
        advancementFromBottom: effectiveType === 'CHAMPIONSHIP' ? fromBottom : undefined,
        eliminationLosses: isElimination ? eliminationLosses : undefined,
        balancedPhases: isBalanced ? balancedPhases : undefined,
        runsPerLane,
        generalType: effectiveType === 'GENERAL' && !isElimination && !isBalanced ? generalType : undefined,
        pickFieldByHand: effectiveType === 'CHAMPIONSHIP' ? pickFieldByHand : undefined,
        algorithm: effectiveType === 'GENERAL' && !isElimination && !isBalanced ? algorithm : undefined
      });
      onClose();
    } catch (error) {
      console.error('Failed to create round:', error);
    } finally {
      setLoading(false);
    }
  };

  const labelStyle: React.CSSProperties = {
    display: 'block',
    marginBottom: '0.5rem',
    fontWeight: 'bold',
    fontSize: '0.9rem',
    color: 'var(--text-color)'
  };

  const tabStyle = (active: boolean): React.CSSProperties => ({
    flex: 1,
    padding: '10px',
    textAlign: 'center',
    cursor: 'pointer',
    border: 'none',
    borderBottom: active ? '3px solid var(--scouting-blue)' : '3px solid transparent',
    fontWeight: active ? 'bold' : 'normal',
    fontSize: 'inherit',
    color: active ? 'var(--scouting-blue)' : 'var(--text-muted-color)',
    transition: 'all 0.2s',
    background: active ? 'var(--surface-hover-color)' : 'none'
  });

  return (
    <Modal isOpen={isOpen} onClose={onClose} title="Add Round" maxWidth="500px">
      <form onSubmit={handleSubmit}>
        {/* Type Tabs */}
        <div role="tablist" style={{ display: 'flex', marginBottom: '20px', borderBottom: '1px solid var(--divider-color)' }}>
          <button
            type="button"
            role="tab"
            aria-selected={effectiveType === 'GENERAL'}
            style={tabStyle(effectiveType === 'GENERAL')}
            onClick={() => chooseType('GENERAL')}
          >
            Qualifying Round
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={effectiveType === 'CHAMPIONSHIP'}
            aria-disabled={!hasGeneralRound}
            style={{
              ...tabStyle(effectiveType === 'CHAMPIONSHIP'),
              opacity: hasGeneralRound ? 1 : 0.5,
              cursor: hasGeneralRound ? 'pointer' : 'not-allowed'
            }}
            onClick={() => {
              if (hasGeneralRound) {
                chooseType('CHAMPIONSHIP');
              }
            }}
            title={!hasGeneralRound ? "Schedule at least one qualifying round first" : ""}
          >
            Championship Round
          </button>
        </div>

        {/* This reads the raw `type`, not `effectiveType` — the point of the
            banner is to explain why the operator was bounced back to the
            General tab. `effectiveType` is General exactly when this
            condition would need to hold, so testing it here made the banner
            unreachable. */}
        {!hasGeneralRound && type === 'CHAMPIONSHIP' && (
           <div style={{ padding: '10px', background: 'var(--caution-bg-color)', border: '1px solid var(--caution-border-color)', borderRadius: '4px', marginBottom: '15px', display: 'flex', alignItems: 'center', gap: '8px', fontSize: '0.85rem' }}>
             <Icon path={mdiInformation} size={0.7} color="var(--caution-icon-color)" />
             Championship rounds require an existing qualifying round as a source.
           </div>
        )}

        {racerCount < 2 && (
           <div style={{ padding: '10px', background: 'var(--caution-bg-color)', border: '1px solid var(--caution-border-color)', borderRadius: '4px', marginBottom: '15px', display: 'flex', alignItems: 'center', gap: '8px', fontSize: '0.85rem', color: 'var(--caution-text-color)' }}>
             <Icon path={mdiInformation} size={0.7} color="var(--caution-icon-color)" />
             At least 2 checked-in {vehiclesLower} are required to generate heats.
           </div>
        )}

        {totalRacerCount !== undefined && totalRacerCount > racerCount && (
           <div style={{ padding: '10px', background: 'var(--surface-hover-color)', border: '1px solid var(--divider-color)', borderRadius: '4px', marginBottom: '15px', display: 'flex', alignItems: 'center', gap: '8px', fontSize: '0.85rem', color: 'var(--text-muted-color)' }}>
             <Icon path={mdiInformation} size={0.7} color="var(--text-muted-color)" />
             {racerCount} of {totalRacerCount} {vehiclesLower} checked in. Only checked-in {vehiclesLower} are put into heats.
           </div>
        )}

        <div style={{ display: 'flex', flexDirection: 'column', gap: '20px', marginBottom: '25px' }}>
          {/* Round Name */}
          <div>
            <label htmlFor="roundName" style={labelStyle}>Round Name</label>
            <input
              id="roundName"
              type="text"
              placeholder={effectiveType === 'GENERAL' ? "e.g. Qualifying Round" : "e.g. Finals"}
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="form-control"
              disabled={loading}
            />
          </div>

          {effectiveType === 'GENERAL' ? (
            <>
              {/* How the round is raced. */}
              <HowItsRacedFields
                raceStyle={raceStyle}
                onChooseStyle={chooseStyle}
                laneCount={laneCount}
                loading={loading}
                balancedPhases={balancedPhases}
                onBalancedPhasesChange={setBalancedPhases}
                eliminationLosses={eliminationLosses}
                onEliminationLossesChange={setEliminationLosses}
                labelStyle={labelStyle}
                mutedColor="var(--text-muted-color)"
              />

              {raceStyle !== 'GENERAL' ? null : (
                <>
                  <FormatFields
                    type={generalType}
                    onChooseType={setGeneralType}
                    racingGroupCount={racingGroupCount}
                    loading={loading}
                    labelStyle={labelStyle}
                    mutedColor="var(--text-muted-color)"
                  />

                  {/* How heats are built (#1090, part D) — collapsed by
                      default; most packs never open it. */}
                  <HowHeatsAreBuiltFields
                    algorithm={algorithm}
                    onChooseAlgorithm={setAlgorithm}
                    options={schedulingOptions}
                    loading={loading}
                    labelStyle={labelStyle}
                    mutedColor="var(--text-muted-color)"
                  />
                </>
              )}
            </>
          ) : (
            <>
              {/* Which end of the standings the field comes from. */}
              <WhichCarsRaceFields
                fromBottom={fromBottom}
                onChooseDirection={chooseDirection}
                loading={loading}
                labelStyle={labelStyle}
                mutedColor="var(--text-muted-color)"
              />

              {/* Championship Config */}
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '15px' }}>
                <div>
                  <label style={labelStyle}>{fromBottom ? `Slowest ${vehiclesLower} from` : 'Top performers from'}</label>
                  <select
                    value={source}
                    onChange={(e) =>
                      setSource(e.target.value as 'ALL' | 'EACH_GROUP' | 'PREVIOUS' | 'ELIMINATION')
                    }
                    className="form-control"
                    disabled={loading}
                  >
                    {/* "Overall"/"Each {group}" have no candidates to ever
                        fill them when this race's only qualifying round is
                        Elimination (#1054) — elimination heats never feed
                        the aggregate standings. Offer the elimination
                        round's own survivors explicitly instead. */}
                    {eliminationRoundId == null && <option value="ALL">Overall</option>}
                    {eliminationRoundId == null && (
                      <option value="EACH_GROUP">Each {group}</option>
                    )}
                    {eliminationRoundId != null && (
                      <option value="ELIMINATION">Elimination Round (survivors)</option>
                    )}
                    {lastChampionshipRound && (
                      <option value="PREVIOUS">
                        {lastChampionshipRound.name || 'Previous championship round'}
                      </option>
                    )}
                  </select>
                </div>
                <div>
                  <label htmlFor="numToPick" style={labelStyle}>Number to pick</label>
                  <input
                    id="numToPick"
                    type="number"
                    min={fromBottom ? 1 : championshipTrophies}
                    max={racerCount}
                    value={numTopRacers}
                    onChange={(e) =>
                      setNumTopRacers(
                        Math.max(fromBottom ? 1 : championshipTrophies, parseInt(e.target.value) || 1)
                      )
                    }
                    className="form-control"
                    disabled={loading}
                  />
                </div>
              </div>
              {eliminationRoundId != null && (
                <div style={{ fontSize: '0.75rem', color: 'var(--text-muted-color)', fontStyle: 'italic', display: 'flex', alignItems: 'center', gap: '5px' }}>
                  <Icon path={mdiInformation} size={0.6} color="var(--text-muted-color)" />
                  This race's qualifying round is Elimination, so "Overall" and
                  "Each {group}" have no results to draw from — this round
                  draws from the Elimination round's own survivors instead.
                </div>
              )}
              {/* The trophy minimum is about handing out championship trophies,
                  which a slowest race does not do. */}
              {!fromBottom && (
                <div style={{ fontSize: '0.75rem', color: 'var(--text-muted-color)', fontStyle: 'italic', display: 'flex', alignItems: 'center', gap: '5px' }}>
                  <Icon path={mdiInformation} size={0.6} color="var(--text-muted-color)" />
                  Minimum pick count ({championshipTrophies}) matches your championship trophy setting.
                </div>
              )}

              {/* Skips the automatic pick entirely (#711) — the round is
                  still created and scheduled the usual way, but this screen
                  hands off to the schedule's own picker for the line-up
                  itself rather than filling it from the standings above. */}
              <PickFieldByHandCheckbox
                checked={pickFieldByHand}
                onChange={setPickFieldByHand}
                loading={loading}
                mutedColor="var(--text-muted-color)"
              />
            </>
          )}

          {/* Runs per lane — only for General. The growing styles have their own
              count: losses for elimination, phases for balanced. */}
          {!(effectiveType === 'GENERAL' && raceStyle !== 'GENERAL') && (
          <div style={{ width: '50%' }}>
            <label style={labelStyle}>Runs per lane</label>
            <input
              type="number"
              min="1"
              max="10"
              value={runsPerLane}
              onChange={(e) => setRunsPerLane(parseInt(e.target.value) || 1)}
              className="form-control"
              disabled={loading}
            />
          </div>
          )}
        </div>

        <div style={{ display: 'flex', gap: '10px', justifyContent: 'flex-end', borderTop: '1px solid var(--divider-color)', paddingTop: '20px' }}>
          <button
            type="button"
            onClick={onClose}
            className="secondary-btn"
            disabled={loading}
          >
            Cancel
          </button>
          <button
            type="submit"
            className="primary-btn"
            disabled={loading || racerCount < 2}
          >
            {loading ? 'Creating...' : roundsToCreate > 1 ? 'Add rounds' : 'Add round'}
          </button>
        </div>
      </form>
    </Modal>
  );
};
