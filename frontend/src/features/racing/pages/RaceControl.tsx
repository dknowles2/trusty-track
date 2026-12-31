import { useState, useEffect, useMemo, useCallback, useRef, type CSSProperties } from 'react';
import { useParams, useNavigate, useLocation } from 'react-router-dom';
import { useQuery, useMutation, useSubscription } from 'urql';
import { useRaceStateChanged } from '../../core/hooks/useRaceStateChanged';
import { useRole } from '../../core/hooks/useRole';
import { NEEDS_OPERATOR_PIN_MESSAGE } from '../../core/roleMessage';
import { arrayMove } from '@dnd-kit/sortable';
import { useNarrowViewport } from '../../core/hooks/useNarrowViewport';
import { useAlert } from '../../../context/AlertContext';
import { errorText } from '../../../utils/errors';
import { ScheduleManagement } from '../components/ScheduleManagement';
import { RaceExecution } from '../components/RaceExecution';
import LaneBadge from '../../../components/ui/LaneBadge';
import { colorForLane } from '../../settings/laneColors';
import ReadinessStrip from '../components/ReadinessStrip';
import { FreeRaceTab } from '../components/FreeRaceTab';
import EditRaceButton from '../../management/components/EditRaceButton';
import DocsLink from '../../../components/ui/DocsLink';
import type { DocsKey } from '../../../docs/docsLink';
import CameraBadges from '../../observation/components/CameraBadges';
import HeatReplayModal from '../../observation/components/HeatReplayModal';
import {
  GET_RACE_CONTROL_DATA,
  HEAT_SESSION_SUBSCRIPTION,
  CREATE_ROUND_MUTATION,
  REGENERATE_ROUND_MUTATION,
  DELETE_ROUND_MUTATION,
  DELETE_HEAT_MUTATION,
  REORDER_HEATS_MUTATION,
  UPDATE_HEAT_RESULT_MUTATION,
  UPDATE_RACE_AUTO_ADVANCE_MUTATION,
  APPLY_MASTER_RUNNING_ORDER_MUTATION,
  PIN_ROUND_FIELD_MUTATION,
  UNPIN_ROUND_FIELD_MUTATION,
} from '../graphql/queries';
import type {
  ApplyMasterRunningOrderMutation,
  ApplyMasterRunningOrderMutationVariables,
  CreateRoundMutation,
  CreateRoundMutationVariables,
  DeleteHeatMutation,
  DeleteHeatMutationVariables,
  DeleteRoundMutation,
  DeleteRoundMutationVariables,
  GetRaceControlDataQuery,
  GetRaceControlDataQueryVariables,
  HeatSessionSubscription,
  HeatSessionSubscriptionVariables,
  PinRoundFieldMutation,
  PinRoundFieldMutationVariables,
  RegenerateRoundMutation,
  RegenerateRoundMutationVariables,
  ReorderHeatsMutation,
  ReorderHeatsMutationVariables,
  UnpinRoundFieldMutation,
  UnpinRoundFieldMutationVariables,
  UpdateHeatResultMutation,
  UpdateHeatResultMutationVariables,
  UpdateRaceAutoAdvanceMutation,
  UpdateRaceAutoAdvanceMutationVariables,
} from '../../../gql/operations';
import { Icon } from '@mdi/react';
import { mdiCalendarRange, mdiFlagCheckered, mdiRacingHelmet, mdiPlay, mdiRefresh, mdiChevronDown, mdiChevronRight, mdiDotsHorizontal, mdiPencil, mdiPlayCircleOutline } from '@mdi/js';
import type { Heat, Racer, Round, AdvancementStatus, LaneInput, Lane, EliminationChart } from '../types';
import { hasRun, hasTime, hasTimes, byPlace, cleared, assignPlaces, formatLaneTime, shouldDerivePlaces, skippedHeats } from '../lanes';
import { executionComparator, isUnfinished } from '../runningOrder';
import { decidedRoundIds, observeAdvanced, type SeenRounds } from '../roundCompletion';
import { hasTerminalRound, heatSetKey, observeRaceComplete, type SeenComplete } from '../raceCompletion';
import {
  deleteRoundConfirmMessage,
  regenerateRoundConfirmMessage,
  regenerateWouldDiscardChanges,
  reRunHeatConfirmMessage,
} from '../scheduleConfirm';
import { shouldShowReadiness } from '../readiness';
import { estimatePace } from '../pace';
import { expectedHeatCount } from '../growingRounds';
import { ESTIMATED_HEAT_DURATION_MIN } from '../../../utils/constants';
import RaceViewHeading from '../../core/components/RaceViewHeading';
import { RACE_LOCKED_MESSAGE } from '../../core/raceLockMessage';

export default function RaceControl() {
  const { showAlert, showConfirm, showToast } = useAlert();
  const { raceId } = useParams<{ raceId: string }>();
  const navigate = useNavigate();
  const id = parseInt(raceId || '0');
  // #892: "Edit race" reaches updateRace, operator-only — a check-in
  // tablet used to see it fully enabled next to Add Round/Delete/Regenerate/
  // Re-Run (gated in `ScheduleManagement.tsx`) and find out only when a
  // mutation came back refused.
  const { isOperator } = useRole();

  const [selectedHeatId, setSelectedHeatId] = useState<number | null>(null);
  const [generating, setGenerating] = useState(false);
  // Previous Heats collapses to one summary row per heat under 600px
  // (#1152) — a phone screen has no room for every lane of every heat, and
  // this list is a reference an operator glances at, not one read closely.
  // Which heats are expanded back out to their full lane list, by id; a
  // heat leaves this set once it scrolls out of Previous Heats entirely
  // (it becomes the active heat, or a later heat's own re-run displaces
  // it), which is fine — there is nothing to remember once the row is
  // gone.
  const [expandedPreviousHeatIds, setExpandedPreviousHeatIds] = useState<Set<number>>(new Set());
  // Which Previous Heats row's ▶ is open, if any (#177 stage 2) — at most
  // one modal at a time, the same "one open editor" shape the roster and
  // schedule already use, rather than per-row state nobody but the open
  // row's own modal ever reads.
  const [replayModalHeatId, setReplayModalHeatId] = useState<number | null>(null);
  const narrowViewport = useNarrowViewport();
  // #1148: under the same 768px width the bottom tab bar itself keys on
  // (`Navigation.tsx`'s own `MOBILE_BREAKPOINT`), the header's own "Race
  // Control" heading repeats the tab bar's "Control" label, and the tab
  // strip becomes the page's first row instead — a different breakpoint
  // than `narrowViewport` above, which is about the Previous Heats list
  // restructuring at 600px, not this page's own chrome.
  const mobileChrome = useNarrowViewport(768);
  const [controlMenuOpen, setControlMenuOpen] = useState(false);

  useEffect(() => {
    if (!controlMenuOpen) return;
    const handleClickOutside = (event: MouseEvent) => {
      const target = event.target as Element;
      if (target.closest('.dropdown')) return;
      setControlMenuOpen(false);
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, [controlMenuOpen]);
  const [roundSummary, setRoundSummary] = useState<AdvancementStatus | null>(null);
  // The whole race has just finished (#847) — `roundSummary`'s counterpart
  // for the race rather than one round. Sticky the same way: set once by a
  // genuine edge in the effect below, so a page opened on an already-finished
  // race does not greet the operator with a celebration (see
  // `raceCompletion.ts`'s `seen === null` rule).
  const [raceJustCompleted, setRaceJustCompleted] = useState(false);
  // Which completed schedule that was (#916) — `raceFlow.ts`'s
  // `raceSummaryKey`, threaded through so a *different* schedule completing
  // while `raceJustCompleted` is still (or again) `true` is told apart from
  // the one already celebrated, even with no observed dip in between. See
  // `raceCompletion.ts`'s `heatSetKey` and `raceFlow.ts`'s own docstring.
  const [raceSummaryKey, setRaceSummaryKey] = useState<string | null>(null);

  // A championship round's line-up chosen by hand (#711). `handPickRoundId`
  // is the modal's own open/closed state, controlled here rather than in
  // `ScheduleManagement` because it has to be reachable from two places: the
  // round's own "Pick by hand" button on that screen, and automatically once
  // a round created with the wizard's "I'll choose who races myself"
  // checkbox comes back from the server — `pendingHandPickRoundId` marks
  // that round the moment the mutation resolves, and the effect below opens
  // the picker once it actually appears in the refetched race data, so the
  // modal has real suggestion data to seed its rows from rather than opening
  // on two blank rows.
  const [handPickRoundId, setHandPickRoundId] = useState<number | null>(null);
  const [pendingHandPickRoundId, setPendingHandPickRoundId] = useState<number | null>(null);

  // Which rounds we had already seen decided (#13). A ref rather than state:
  // it is bookkeeping for the detector and nothing renders from it. Keeping it
  // in state is what forced the old effect to depend on its own output and
  // defer half its work to the next pass.
  const seenAdvancedRounds = useRef<SeenRounds>(null);
  // Same bookkeeping, for whether the race as a whole was already finished
  // the last time we looked (#847).
  const seenRaceComplete = useRef<SeenComplete>(null);

  // Nothing resets this screen when the race changes, because the route keys
  // it on the race id and a different race is a different component. That is
  // stronger than the effect it replaces, which had to name every piece of
  // state to clear — including `seenAdvancedRounds`, so that an already-decided
  // round in the new race read as history rather than as news. A remount gets
  // that right for state nobody has thought about yet.

  const [result, reExecute] = useQuery<GetRaceControlDataQuery, GetRaceControlDataQueryVariables>({
    query: GET_RACE_CONTROL_DATA,
    variables: { id },
    pause: !id || isNaN(id),
  });

  const [, createRoundMutation] = useMutation<CreateRoundMutation, CreateRoundMutationVariables>(
    CREATE_ROUND_MUTATION,
  );
  const [, regenerateRoundMutation] = useMutation<
    RegenerateRoundMutation,
    RegenerateRoundMutationVariables
  >(REGENERATE_ROUND_MUTATION);
  const [, deleteRoundMutation] = useMutation<DeleteRoundMutation, DeleteRoundMutationVariables>(
    DELETE_ROUND_MUTATION,
  );
  const [, deleteHeatMutation] = useMutation<DeleteHeatMutation, DeleteHeatMutationVariables>(
    DELETE_HEAT_MUTATION,
  );
  const [, reorderHeatsMutation] = useMutation<ReorderHeatsMutation, ReorderHeatsMutationVariables>(
    REORDER_HEATS_MUTATION,
  );
  const [, updateHeatResultMutation] = useMutation<
    UpdateHeatResultMutation,
    UpdateHeatResultMutationVariables
  >(UPDATE_HEAT_RESULT_MUTATION);
  const [, updateRaceMutation] = useMutation<
    UpdateRaceAutoAdvanceMutation,
    UpdateRaceAutoAdvanceMutationVariables
  >(UPDATE_RACE_AUTO_ADVANCE_MUTATION);
  const [, applyMasterRunningOrderMutation] = useMutation<
    ApplyMasterRunningOrderMutation,
    ApplyMasterRunningOrderMutationVariables
  >(APPLY_MASTER_RUNNING_ORDER_MUTATION);
  const [, pinRoundFieldMutation] = useMutation<
    PinRoundFieldMutation,
    PinRoundFieldMutationVariables
  >(PIN_ROUND_FIELD_MUTATION);
  const [, unpinRoundFieldMutation] = useMutation<
    UnpinRoundFieldMutation,
    UnpinRoundFieldMutationVariables
  >(UNPIN_ROUND_FIELD_MUTATION);

  // Keep every open tab in sync. Heat results and check-ins arrive with the
  // updated entity and merge into the normalized cache; only structural
  // changes cost a refetch. See useRaceStateChanged.
  useRaceStateChanged(id, () => reExecute({ requestPolicy: 'network-only' }));

  const { data, fetching, error } = result;
  const race = data?.race;
  const heats = useMemo(() => race?.heats || [], [race?.heats]);

  // Every heat the race will ever run has now run (#847) — independent of
  // whatever heat the operator has selected, unlike the On Deck panel's own
  // "Race Complete!" text, which only asks about the position of the
  // *active* heat and so would say the same thing about the second-to-last
  // heat of the race as about the truly last one.
  //
  // Tightening this to "and a championship round exists" was tried and
  // reverted (#874): a race built one round at a time from the Add Round
  // dialog has no championship round yet the moment its sole preliminary
  // finishes, and nothing in the data says the operator is not about to add
  // one — but a race that was *always* going to be prelims-only produces the
  // identical shape (one general round, fully raced, no advancement
  // source), and #856's own test races exactly that through the wizard and
  // expects this summary. The two cases are not distinguishable from what is
  // stored; there is no "the operator does not intend to add another round"
  // fact anywhere to read. See `hasTerminalRound` in `raceCompletion.ts` for
  // where that distinction is used instead — not to gate whether this fires,
  // but to soften what it *says* when firing might be premature.
  const isRaceComplete = useMemo(
    () => heats.length > 0 && heats.every((h: Heat) => hasRun(h.lanes)),
    [heats]
  );

  // What `isRaceComplete` was computed over (#916) — a championship round
  // appended mid-event and then immediately fully recorded can go straight
  // from one completed schedule to a *different*, larger completed one
  // inside a single refetch, with the client never rendering the
  // in-between incomplete state. `observeRaceComplete` needs the id set to
  // tell those two completions apart; see its own docstring.
  const heatIds = useMemo(() => heats.map((h: Heat) => h.id), [heats]);

  // The earliest skipped-and-never-rerun heat anywhere in the race (#1001),
  // for the Race Complete! modal, which has no single round in view.
  const raceSkippedHeat = useMemo(() => skippedHeats(heats)[0] ?? null, [heats]);

  // Whether the schedule already holds a round that could only be a genuine
  // ending — a round drawing its field from another round's standings
  // (#874). Passed to the summary modal so it can tell "every heat that
  // exists has run, and this looks like the real end" from "...and a
  // championship could still be coming," without ever refusing to show up:
  // silence would be just as wrong for the race #856 tests, which really is
  // done after its one and only round.
  const hasChampionshipRound = useMemo(
    () => hasTerminalRound(race?.rounds ?? []),
    [race?.rounds]
  );

  // This race's learned turnaround pace (#591), over every recorded heat in
  // the race — not just the round on screen, since staging and reset time is
  // a property of how this event is being run, not of any one round.
  const pace = useMemo(
    () => estimatePace(heats.map((h: Heat) => h.recordedAt), ESTIMATED_HEAT_DURATION_MIN),
    [heats]
  );
  const racers = useMemo(() => {
    const map: Record<number, Racer> = {};
    (race?.racers || []).forEach((r: Racer) => {
      map[r.id] = r;
    });
    return map;
  }, [race?.racers]);

  // Every racer who may be named in a hand-picked championship field (#711)
  // — checked-in racers only, the same population `pinRoundField` itself
  // validates against (#228: a hand pick does not override check-in).
  const checkedInRacers = useMemo(
    () => (race?.racers ?? []).filter((r: Racer) => r.carPassedInspection),
    [race?.racers]
  );

  /* The race-wide running order (#549). `(roundNumber, heatNumber)` for every
   * race with `masterRunningOrder` off; the interleaved `heatNumber` sequence
   * — championship rounds after every general round — once it is on. The rule
   * is `runningOrder.ts`, the mirror of the one the `currentlyRacing` and
   * `onDeck` subscriptions read on the backend, so this screen and the wall
   * displays cannot disagree about which heat is next. */
  const masterRunningOrder = race?.masterRunningOrder ?? false;
  const championshipRoundIds = useMemo(
    () =>
      new Set<number>(
        (race?.rounds ?? [])
          .filter((round: Round) => round.advancementSource)
          .map((round: Round) => round.id),
      ),
    [race?.rounds],
  );
  const orderHeats = useMemo(
    () => executionComparator(masterRunningOrder, championshipRoundIds),
    [masterRunningOrder, championshipRoundIds],
  );

  // The earliest skipped-and-never-rerun heat among the *general* rounds,
  // for the Round Complete! modal's "run it first" line (#1001). The round
  // this modal is about is the newly-decided championship round itself
  // (`decidedRoundIds` in `roundCompletion.ts`, filtered to a round holding
  // an `advancementSource`) — its own heats are freshly populated from the
  // standings and were never skippable — so the skip worth surfacing here
  // is in whichever general round(s) just finished and fed that decision.
  // Skipping a heat is a legitimate way for a round to finish, but it means
  // the advancement cascade already ran without that heat's real result;
  // this is what lets the operator get back to it before trusting the
  // line-up on screen.
  const roundSkippedHeat = useMemo(() => {
    if (!roundSummary) return null;
    return skippedHeats(heats.filter((h: Heat) => !championshipRoundIds.has(h.roundId)))[0] ?? null;
  }, [heats, roundSummary, championshipRoundIds]);

  /**
   * The heat armed or running on this track right now, or null (#345).
   *
   * `heatId` omitted is the tell: `_build_heat_session` in `schema.py` then
   * falls back to the timer manager's own `active_heat_id`, which is exactly
   * "whatever is on the track", not the heat this screen happens to be
   * showing. That is what makes it self-clearing — it goes back to null the
   * moment the heat is aborted or its result is recorded, with no local
   * bookkeeping to fall out of step. `ScheduleManagement` reads it to protect
   * that heat from being dragged, reordered or deleted out from under the
   * operator; a local `useState` here could only ever be set to null.
   */
  const trackId = race?.track?.id ?? null;
  const [heatSessionResult] = useSubscription<
    HeatSessionSubscription,
    HeatSessionSubscription,
    HeatSessionSubscriptionVariables
  >({
    query: HEAT_SESSION_SUBSCRIPTION,
    variables: { trackId: trackId ?? 0, heatId: null },
    pause: trackId === null,
  });
  const activeHeatId: number | null = heatSessionResult.data?.heatSession?.heatId ?? null;

  useEffect(() => {
    if (fetching || !race?.rounds) return;

    const advancedIds = decidedRoundIds(race.rounds);

    const { seen, completedRoundId } = observeAdvanced(seenAdvancedRounds.current, advancedIds);
    seenAdvancedRounds.current = seen;
    if (completedRoundId === null) return;

    const round = race.rounds.find((r: Round) => r.id === completedRoundId);
    if (round) {
      setRoundSummary({ ...round.advancementStatus, roundId: round.id });
    }
  }, [race?.rounds, fetching]);

  // The race as a whole has just finished (#847) — the same edge-detection
  // shape as the round summary above, one level up. Raised here by a genuine
  // edge in the effect; cleared below, during render, the same way
  // `roundSummary` is (#856).
  useEffect(() => {
    if (fetching || !race?.heats) return;

    const { seen, justCompleted } = observeRaceComplete(
      seenRaceComplete.current,
      isRaceComplete,
      heatIds
    );
    seenRaceComplete.current = seen;
    if (justCompleted) {
      setRaceJustCompleted(true);
      setRaceSummaryKey(heatSetKey(heatIds));
    }
  }, [fetching, race?.heats, isRaceComplete, heatIds]);

  // Opens the hand-pick picker for a round the wizard just created with
  // "I'll choose who races myself" checked (#711), the moment that round
  // shows up in the refetched race data — see the state declaration above
  // for why this waits rather than opening on the mutation's own response.
  // Adjusted during render rather than in an effect, the same shape
  // `RaceControl` already uses to pin its active heat: an effect would
  // leave the picker closed for a frame before opening it.
  if (
    pendingHandPickRoundId != null &&
    (race?.rounds ?? []).some((r: Round) => r.id === pendingHandPickRoundId)
  ) {
    setHandPickRoundId(pendingHandPickRoundId);
    setPendingHandPickRoundId(null);
  }

  // A round's field, or the whole race, can stop being decided after its
  // summary has already been raised (#856) — correcting an earlier
  // preliminary result resets every later championship round's field back to
  // placeholders (`.claude/rules/advancement-and-awards.md`), and clearing
  // any heat's result can un-complete a race that had just finished. Neither
  // is necessarily the heat on screen, so the two explicit clears above (a
  // re-run of the active heat, dismissing the summary) do not cover it, and
  // `raceJustCompleted` had no clear at all.
  //
  // Adjusted during render rather than in an effect, for the same reason as
  // the hand-pick picker above: an effect calling `setState` here would trip
  // `react-hooks/set-state-in-effect` (a bare "if this prop-derived condition
  // holds, sync that into state" is exactly the shape it flags), and would
  // leave a stale, no-longer-true summary on screen for one extra frame
  // regardless. This does not undo dismissal — a dismissed summary already
  // reads `roundSummary === null` / `raceJustCompleted` unaffected by this
  // check, so there is nothing here to re-open it; it only ever moves a
  // *currently displayed* stale summary back to absent, which is what lets
  // `raceFlow.ts`'s own "the round stopped being decided" branch (driven by
  // `hasRoundSummary`/`hasRaceSummary` flipping false) actually fire and
  // close the modal if it is still up.
  if (roundSummary && race?.rounds && !fetching) {
    const stillDecided = decidedRoundIds(race.rounds).some((id) => id === roundSummary.roundId);
    if (!stillDecided) {
      setRoundSummary(null);
    }
  }
  if (raceJustCompleted && race?.heats && !fetching && !isRaceComplete) {
    setRaceJustCompleted(false);
    setRaceSummaryKey(null);
  }

  const handleAddRound = async (config: {
    schedulingStrategy?: string;
    name: string;
    advancementSource?: string;
    advancementNumRacers?: number;
    advancementFromBottom?: boolean;
    eliminationLosses?: number;
    balancedPhases?: number;
    runsPerLane?: number;
    generalType?: string;
    pickFieldByHand?: boolean;
    /** "How heats are built" (#1090, part D) — meaningless outside GENERAL,
     * the same as `generalType`; `RoundConfigModal` only ever sends it
     * alongside that style. */
    algorithm?: string;
  }) => {
    if (!id) return;
    setGenerating(true);
    try {
      const result = await createRoundMutation({
        raceId: id,
        roundData: {
          schedulingStrategy: config.schedulingStrategy || 'GENERAL',
          name: config.name,
          advancementSource: config.advancementSource,
          advancementNumRacers: config.advancementNumRacers,
          advancementFromBottom: config.advancementFromBottom || false,
          eliminationLosses: config.eliminationLosses ?? null,
          balancedPhases: config.balancedPhases ?? null,
          runsPerLane: config.runsPerLane || 1,
          generalType: config.generalType || 'ALL',
          algorithm: config.algorithm
        }
      });

      if (result.error) throw result.error;

      reExecute({ requestPolicy: 'network-only' });
      setSelectedHeatId(null);

      // "I'll choose who races myself" (#711) — the round is created and
      // scheduled the usual way, and this is what hands off to the picker
      // once it has a real round to hand off to (see the effect above).
      // `createRound` returns a list — `EACH_GROUP` can create several
      // general rounds in one call — but the checkbox only shows on the
      // championship tab, which always creates exactly one.
      const createdRoundId = result.data?.createRound?.[0]?.id;
      if (config.pickFieldByHand && createdRoundId != null) {
        setPendingHandPickRoundId(createdRoundId);
      }
    } catch (e: unknown) {
      console.error("Failed to add round", e);
      showAlert(errorText(e, "The round could not be added."), "Error");
    } finally {
      setGenerating(false);
    }
  };

  // A round's own name, falling back to its number when nothing was typed —
  // the same fallback `ScheduleManagement.tsx`'s own aria-labels use, so a
  // confirmation names the round the same way the button beside it does.
  const roundLabel = (round: Round | undefined, roundId: number): string =>
    round?.name || `Round ${round?.roundNumber ?? roundId}`;

  const handleRegenerateRound = async (roundId: number, silent: boolean = false) => {
    if (!silent) {
      const round = race?.rounds.find((r: Round) => r.id === roundId);
      const roundHeats = heats.filter((h: Heat) => h.roundId === roundId);
      // #939: skip the prompt only when nothing an operator did on purpose
      // — a hand pick, an applied master running order, or a drag — is at
      // stake. See `regenerateWouldDiscardChanges`'s own docstring for how
      // "was this dragged" is told apart from an untouched round with only
      // what the client already holds.
      if (regenerateWouldDiscardChanges(roundHeats, !!round?.fieldPinned, !!race?.masterRunningOrder)) {
        const confirmed = await showConfirm(
          regenerateRoundConfirmMessage(roundLabel(round, roundId)),
          "Regenerate Round",
          "Regenerate",
          "danger"
        );
        if (!confirmed) return;
      }
    }

    try {
      setGenerating(true);
      const result = await regenerateRoundMutation({ roundId });
      if (result.error) throw result.error;

      reExecute({ requestPolicy: 'network-only' });
      setSelectedHeatId(null);
      if (!silent) {
        showToast("Schedule regenerated successfully.", "success");
      }
    } catch (e: unknown) {
      console.error("Failed to regenerate round", e);
      showAlert(errorText(e, "The schedule could not be regenerated."), "Error");
    } finally {
      setGenerating(false);
    }
  };

  const handleDeleteRound = async (roundId: number) => {
    // #939: the backend refuses a round holding a result (`crud.delete_round`),
    // so what is always at stake here is an unraced round — one that may
    // still hold a hand-picked field, a drag-reordered running order, or a
    // place in an applied master running order. Always confirmed, the same
    // bar `handleDeleteHeat` already holds itself to below.
    const round = race?.rounds.find((r: Round) => r.id === roundId);
    const roundHeats = heats.filter((h: Heat) => h.roundId === roundId);
    const confirmed = await showConfirm(
      deleteRoundConfirmMessage(roundLabel(round, roundId), roundHeats.length),
      "Delete Round",
      "Delete",
      "danger"
    );
    if (!confirmed) return;

    try {
      setGenerating(true);
      const result = await deleteRoundMutation({ roundId });
      if (result.error) throw result.error;

      reExecute({ requestPolicy: 'network-only' });
      setSelectedHeatId(null);
      showToast("Round deleted successfully.", "success");
    } catch (e: unknown) {
      console.error("Failed to delete round", e);
      showAlert(errorText(e, "The round could not be deleted."), "Error");
    } finally {
      setGenerating(false);
    }
  };

  const handleDeleteHeat = async (heatId: number) => {
    const confirmed = await showConfirm(
      "Are you sure you want to delete this heat?",
      "Delete Heat",
      "Delete",
      "danger"
    );
    if (!confirmed) return;

    try {
      setGenerating(true);
      const result = await deleteHeatMutation({ heatId });
      if (result.error) throw result.error;

      reExecute({ requestPolicy: 'network-only' });
      if (selectedHeatId === heatId) {
        setSelectedHeatId(null);
      }
      showToast("Heat deleted successfully.", "success");
    } catch (e: unknown) {
      console.error("Failed to delete heat", e);
      showAlert(errorText(e, "The heat could not be deleted."), "Error");
    } finally {
      setGenerating(false);
    }
  };

  // Returns whether the save landed (#765) rather than swallowing the
  // outcome: `RaceExecution.tsx` has two callers — Skip Heat and the
  // Override/Edit modal — that must not act as though a refused save
  // succeeded (advancing past an unmarked heat, closing a modal and
  // discarding what the operator typed). This still alerts here, so neither
  // caller needs its own copy of "say why it failed" — it only also reports
  // success or failure so they can decide what a failure means for *them*.
  const handleUpdateResult = useCallback(async (heatId: number, results: LaneInput[]): Promise<boolean> => {
      try {
          const heat = heats.find((h: Heat) => h.id === heatId);
          if (!heat) return false;

          // Times become places (#490's part 2); hand-typed places under
          // `POINTS` are sent exactly as entered — there is no time to
          // derive them from, and `assignPlaces` reads "no time anywhere" as
          // "clear every place".
          const placedResults = shouldDerivePlaces(race?.scoringStrategy)
              ? assignPlaces(results)
              : results;

          const result = await updateHeatResultMutation({
              heatId,
              lanes: placedResults,
          });
          if (result.error) throw result.error;

          // Round completion is not decided here: the effect above compares
          // this refetch's advancement status against what it saw last and
          // raises the summary itself (`roundCompletion.ts`).
          reExecute({ requestPolicy: 'network-only' });
          return true;
      } catch (e) {
          console.error("Failed to update results", e);
          showAlert(errorText(e, "Failed to update results."), "Error");
          return false;
      }
  }, [heats, race, updateHeatResultMutation, reExecute, showAlert]);

  // Throws on failure rather than swallowing it, so this can be handed to
  // ScheduleManagement's onReorderHeats directly: its own catch/toast/revert
  // is what runs for a failed drag, not a copy of it here. handleRunHeat is
  // the other caller and does its own catch, for its own UX (an alert rather
  // than a toast, since it also has to skip navigating to the Race tab).
  const handleReorderHeats = useCallback(async (updates: { heat_id: number, new_heat_number: number }[]) => {
    const formattedUpdates = updates.map(u => ({
      heatId: u.heat_id,
      newHeatNumber: u.new_heat_number
    }));
    const result = await reorderHeatsMutation({ heatUpdates: formattedUpdates });
    if (result.error) throw result.error;
    reExecute({ requestPolicy: 'network-only' });
  }, [reorderHeatsMutation, reExecute]);

  // Re-Run is Run after a clear (#1295) — there is no separate "clear
  // without starting" gesture any more. The `shouldStart` parameter this
  // used to take let the Schedule tab's Re-Run stop after the clear and
  // leave the operator on the Schedule tab, but neither `35f1aae9` (the
  // feature-architecture refactor that introduced it) nor #1139 (the
  // row/card split that carried it through) recorded a reason for that
  // stop, and the docs never described it either. Clearing a heat's result
  // and then doing nothing left the operator to notice the row now read
  // "Run", click it a second time, or switch to the Race tab by hand and
  // hope it landed on the right heat — the #130 pin means it usually
  // didn't, since manual navigation shows whatever heat was already pinned,
  // not the one just cleared.
  const handleRunHeat = useCallback(async (heat: Heat) => {
    if (hasRun(heat.lanes)) {
        // #1083: the button reads "Re-Run" — rather than "Run" — exactly
        // when there is a recorded time or place to lose (`hasTimes`, not
        // `hasRun`: a heat that was only ever skipped has nothing on it, and
        // asking here would be pure friction on the same click the button's
        // own label already promises is free). Named by heat number so a
        // dialog left open while the operator's selection moves elsewhere is
        // visibly stale, and how many lanes hold a result so the clear's
        // size is not a surprise.
        if (hasTimes(heat.lanes)) {
            const confirmed = await showConfirm(
                reRunHeatConfirmMessage(heat.heatNumber, heat.lanes.filter(hasTime).length),
                'Re-run Heat',
                'Re-run',
                'danger'
            );
            if (!confirmed) return;
        }

        // Clear results locally first (Optimistic UI Update would be complex with urql, so we just clear on server)
        try {
            const result = await updateHeatResultMutation({
                heatId: heat.id,
                lanes: cleared(heat.lanes),
            });
            if (result.error) throw result.error;

            reExecute({ requestPolicy: 'network-only' });
            setRoundSummary(null); // Clear any summary
        } catch (error) {
            console.error("Failed to clear results for re-run", error);
            showToast(errorText(error, "Could not reset the heat. Please try again."), "error");
            return;
        }
    }

    // If this is a future heat, move it to be the next one in its round.
    //
    // Not under a master running order: renumbering a round 1..N would
    // yank its heats to the head of the interleave (#549) — and the
    // renumbering only exists so the display order shows the jumped-to
    // heat as next, which selecting it below already does.
    if (!masterRunningOrder) {
        const roundHeats = heats
          .filter((h: Heat) => h.roundId === heat.roundId)
          .sort((a: Heat, b: Heat) => a.heatNumber - b.heatNumber);

        // Deliberately not `hasRun`: a skipped heat still counts as somewhere to
        // jump back to.
        const firstUncompletedIndex = roundHeats.findIndex((h: Heat) => !hasTimes(h.lanes));

        const targetIndex = roundHeats.findIndex((h: Heat) => h.id === heat.id);

        // Only reorder if we're jumping ahead of at least one uncompleted heat
        if (firstUncompletedIndex !== -1 && targetIndex > firstUncompletedIndex) {
            const reordered = arrayMove(roundHeats, targetIndex, firstUncompletedIndex) as Heat[];
            const updates = reordered.map((h: Heat, idx) => ({
                heat_id: h.id,
                new_heat_number: idx + 1
            }));

            try {
                await handleReorderHeats(updates);
            } catch (e) {
                console.error("Failed to reorder heats", e);
                showAlert(errorText(e, "Failed to reorder heats."), "Error");
                // Don't move the operator to the Race tab believing the
                // schedule changed.
                return;
            }
        }
    }

    setSelectedHeatId(heat.id);
    navigate(`/race/${id}/control/race`);
  }, [heats, masterRunningOrder, updateHeatResultMutation, reExecute, handleReorderHeats, navigate, id, showToast, showAlert, showConfirm]);


  // Rounds whose field comes from the bottom of the standings — a Slowest
  // Race bracket. An undecided slot there is "Slowest N", not "Top N".
  const slowestRoundIds = new Set<number>(
      (race?.rounds ?? [])
          .filter((round: Round) => round.advancementFromBottom)
          .map((round: Round) => round.id)
  );

  // A round's own racing group, by round id (#549 stage 4) — what labels a
  // heat in the master running order. Absent for a round scoped to no single
  // group, which `ScheduleManagement` reads as an ordinary state, not a
  // missing one. Resolved against `race.racingGroups`, which the query
  // already fetches for the roster toggle — a second name-carrying field on
  // `Round` would be a second copy of the same name.
  const roundGroupLabel = useMemo(() => {
      const groupsById = new Map<number, string>();
      (race?.racingGroups ?? []).forEach((g: { id: number; name: string }) => {
          groupsById.set(g.id, g.name);
      });
      const labels: Record<number, string> = {};
      (race?.rounds ?? []).forEach((round: Round) => {
          if (round.racingGroupId != null) {
              const name = groupsById.get(round.racingGroupId);
              if (name) labels[round.id] = name;
          }
      });
      return labels;
  }, [race?.racingGroups, race?.rounds]);

  // An elimination round's record so far, wave by wave (#710), by round id.
  // `Round.eliminationChart` is already null for every other scheduling
  // strategy, so this map only ever holds elimination rounds — which is what
  // `ScheduleManagement` uses to decide which rounds offer the chart toggle
  // at all.
  const eliminationCharts = useMemo(() => {
      const charts: Record<number, EliminationChart> = {};
      (race?.rounds ?? []).forEach((round: Round) => {
          if (round.eliminationChart) {
              charts[round.id] = round.eliminationChart;
          }
      });
      return charts;
  }, [race?.rounds]);

  // Recomputes the whole interleave from scratch — a deliberate, re-runnable
  // operator action from the Schedule screen, not the automatic mid-event
  // repair a lane outage or a latecomer triggers on its own seam (#549
  // stage 3). Throws on failure, same shape as `handleReorderHeats`, so
  // `ScheduleManagement`'s own catch/toast runs for it.
  const handleApplyMasterRunningOrder = useCallback(async () => {
      const result = await applyMasterRunningOrderMutation({ raceId: id });
      if (result.error) throw result.error;
      reExecute({ requestPolicy: 'network-only' });
  }, [applyMasterRunningOrderMutation, id, reExecute]);

  // Choosing a championship round's line-up by hand (#711). Errors are
  // caught and shown here, not rethrown — `PickFieldModal`'s own submit
  // handler just awaits and closes, the same "the caller alerts, the modal
  // doesn't" split `handleAddRound`/`RoundConfigModal` already use.
  const handlePinRoundField = useCallback(async (roundId: number, racerIds: number[]) => {
    try {
      const result = await pinRoundFieldMutation({ raceId: id, roundId, racerIds });
      if (result.error) throw result.error;
      reExecute({ requestPolicy: 'network-only' });
      showToast('Lineup saved.', 'success');
    } catch (e: unknown) {
      console.error('Failed to pin round field', e);
      showAlert(errorText(e, 'The lineup could not be saved.'), 'Error');
    }
  }, [pinRoundFieldMutation, id, reExecute, showToast, showAlert]);

  // Handing a hand-picked line-up back to the standings (#711). Confirmed
  // first: an unraced round is re-fielded immediately (a different set of
  // heats), and a raced one may go stale the moment the pin comes off —
  // both are a real change the operator should mean to make, the same bar
  // `handleDeleteRound`/`handleDeleteHeat` hold their own confirms to.
  const handleUnpinRoundField = useCallback(async (roundId: number) => {
    const confirmed = await showConfirm(
      "Let the standings choose this round's lineup again? Your hand-picked lineup will be replaced.",
      'Use the standings',
      'Use standings'
    );
    if (!confirmed) return;
    try {
      const result = await unpinRoundFieldMutation({ raceId: id, roundId });
      if (result.error) throw result.error;
      reExecute({ requestPolicy: 'network-only' });
      showToast('Lineup returned to the standings.', 'success');
    } catch (e: unknown) {
      console.error('Failed to unpin round field', e);
      showAlert(errorText(e, 'The lineup could not be returned to the standings.'), 'Error');
    }
  }, [unpinRoundFieldMutation, id, reExecute, showToast, showAlert, showConfirm]);

  const getRacerName = (id: number, fromBottom?: boolean) => {
      if (id < 0) {
          return `${fromBottom ? 'Slowest' : 'Top'} ${Math.abs(id)}`;
      }
      const r = racers[id];
      if (!r) return `Racer #${id}`;
      return `${r.firstName} ${r.lastName} (#${r.carNumber})`;
  };

  // The same question asked of a structured lane, where an undecided
  // championship slot is a field rather than a negative id.
  const laneRacerName = (lane: Lane, fromBottom?: boolean) => {
      if (lane.placeholderSlot !== null) {
          return `${fromBottom ? 'Slowest' : 'Top'} ${lane.placeholderSlot}`;
      }
      if (lane.racerId === null) return '—';
      return getRacerName(lane.racerId);
  };

  const location = useLocation();
  const viewMode = location.pathname.includes('/control/race')
    ? 'EXECUTION'
    : location.pathname.includes('/control/free-race')
    ? 'FREE_RACE'
    : 'SCHEDULE';

  // Re-fetch on view change to ensure fresh data (e.g., after reordering in Schedule)
  useEffect(() => {
    reExecute({ requestPolicy: 'network-only' });
  }, [viewMode, reExecute]);

  // The running order for navigation only — `orderHeats` decides which heat
  // is "next", not what to call it. A championship round is renumbered 1..N
  // by every advancement rebuild (`.claude/rules/race-day-ui.md`'s
  // `execution_sort_key`), so a position counted across the whole array here
  // used to disagree with that round's own `heatNumber` the moment it
  // followed a raced general round — the final's heats read "12, 13, 14" on
  // this screen while the Schedule tab, heat sheet and Live display, which
  // read `heatNumber` straight off the heat, called them "Heat 1, 2, 3"
  // (#995). Fixed by not inventing a second number at all: every display
  // below reads `heat.heatNumber`, the same one every other screen already
  // shows, with the round's own name beside it.
  const sortedHeatsEx = useMemo(() => {
    return [...heats].sort(orderHeats);
  }, [heats, orderHeats]);

  /** The heat on screen: what the operator picked, else where the race is up to.
   *
   * Derived rather than written into state by an effect. The effect had to run
   * after every change to the heats *and* to the selection, and it left a
   * render in between showing the wrong heat. It also could not cope with a
   * selection that had ceased to exist — a heat deleted or a round
   * regenerated — where this simply falls back.
   */
  const activeExecutionHeat = useMemo(() => {
      const chosen = selectedHeatId !== null
          ? sortedHeatsEx.find((h: Heat) => h.id === selectedHeatId)
          : undefined;
      if (chosen) return chosen;
      // The first heat still to be run, or the last one if the race is over.
      return sortedHeatsEx.find((h: Heat) => !hasRun(h.lanes))
          ?? sortedHeatsEx[sortedHeatsEx.length - 1]
          ?? null;
  }, [sortedHeatsEx, selectedHeatId]);

  /* Pin whatever the fallback landed on, so the screen stays there (#130).
   *
   * The fallback is "the first heat still to be run", and recording a heat
   * changes which heat that is — so without this the view slid to the next
   * heat within a render of the result arriving. That took the recorded heat's
   * **Edit** button with it, leaving Re-Run — which *clears* the result — as
   * the only route back to a mistyped time.
   *
   * It also made `raceFlow.ts` unobservable. The machine takes the *active*
   * heat's phase as its input, so it never saw RECORDED, never entered
   * COUNTING_DOWN, and `autoAdvanceHeat` did nothing in either position while
   * the screen advanced regardless. Advancing is the toggle's job and the Next
   * Heat button's, which is what both were built for.
   *
   * Adjusted during render rather than in an effect. An effect would show the
   * unpinned heat for a frame and then correct it, which is the flicker the
   * memo above was written to avoid; React re-runs the component immediately
   * on a setState during its own render, so there is no such frame. It
   * converges in one pass — after this the memo finds `chosen` and the
   * condition is false — and it is self-healing, because a pinned heat that
   * stops existing sends the memo back to the fallback and pins the new answer.
   *
   * The pin is only as good as the heats it is reading. A client shown stale
   * heats pins the wrong one and, being a pin, never corrects — so anything
   * changing results behind this component's back has to tell it. Operators
   * are covered, because their own writes and the timer's both publish to the
   * subscriptions this page listens on; a *test* driving the backend directly
   * is not, and has to reload. See `e2e/docs/screenshots.spec.ts`.
   */
  if (activeExecutionHeat && selectedHeatId !== activeExecutionHeat.id) {
      setSelectedHeatId(activeExecutionHeat.id);
  }

  const currentIndex = activeExecutionHeat
      ? sortedHeatsEx.findIndex((h: Heat) => h.id === activeExecutionHeat.id)
      : -1;

  /**
   * The first heat *after* the current one, in running order, that has not
   * run — not simply the positional successor (#1084). Re-Run can bring an
   * earlier heat back to the front of the queue while later heats still hold
   * their results, and the positional successor in that case is one of those
   * already-completed heats: On Deck named it, Next Heat jumped to it, and
   * `hasNextHeat` told `raceFlow.ts` there was somewhere to advance to when
   * there may be nothing left unfinished at all.
   *
   * `isUnfinished` (`runningOrder.ts`) is the client mirror of the backend's
   * own filter — `Subscription.on_deck`'s `_unfinished(...)` — so this
   * screen and the wall displays agree about what is next even when a heat
   * behind the frontier has just been re-run.
   */
  const nextExecutionHeat = currentIndex !== -1
      ? sortedHeatsEx.slice(currentIndex + 1).find(isUnfinished) ?? null
      : null;

  const completedPreviousHeats = useMemo(() => {
    // Most recent first: the running order, reversed.
    return [...sortedHeatsEx]
      .filter((h: Heat) => h.id !== activeExecutionHeat?.id && hasRun(h.lanes))
      .sort((a: Heat, b: Heat) => orderHeats(b, a));
  }, [sortedHeatsEx, activeExecutionHeat, orderHeats]);

  const handleNextHeat = useCallback(() => {
      setRoundSummary(null);
      if (nextExecutionHeat) {
          setSelectedHeatId(nextExecutionHeat.id);
      }
  }, [nextExecutionHeat]);

  const currentRoundHeats = useMemo(() => {
    if (!activeExecutionHeat) return [];
    return heats.filter((h: Heat) => h.roundId === activeExecutionHeat.roundId);
  }, [heats, activeExecutionHeat]);

  const activeRound = useMemo(
    () => race?.rounds?.find((r: Round) => r.id === activeExecutionHeat?.roundId),
    [race?.rounds, activeExecutionHeat]
  );
  const isGrowingRound =
    activeRound?.schedulingStrategy === 'BALANCED' ||
    activeRound?.schedulingStrategy === 'ELIMINATION';
  /**
   * Balanced's own `expectedHeatCount` is exact — phases times cars-per-lane,
   * nobody added or removed mid-round — so only Elimination's floor gets the
   * "at least" hedge passed down to `RaceExecution`. `isGrowingRound` above
   * stays broader: both formats still need the estimate to size a pending
   * round with no heats yet, only Elimination needs the wording that says
   * the estimate is a floor rather than a plain figure.
   */
  const isUncertainEstimate = activeRound?.schedulingStrategy === 'ELIMINATION';

  const recordedHeatsInRound = useMemo(
    () => currentRoundHeats.filter((h: Heat) => hasRun(h.lanes)).length,
    [currentRoundHeats]
  );

  /**
   * A growing round has no pending heats at all until the recorded-result
   * cascade appends the next wave or phase (#1022) — `currentRoundHeats`
   * only ever holds what has been generated *so far*, not the schedule's
   * eventual size the way a General round's rows already are. `expectedHeatCount`
   * estimates that eventual size from the round's own format and the field
   * it has already fielded (the distinct real racer ids across its own
   * heats — every eligible racer appears from the first wave/phase on, so
   * this needs no separate roster count and stays correct for a round
   * scoped to one racing group too).
   */
  const estimatedTotalHeatsInRound = useMemo(() => {
    if (!isGrowingRound || !activeRound) return undefined;
    const racerIds = new Set<number>();
    for (const heat of currentRoundHeats) {
      for (const lane of heat.lanes) {
        if (lane.racerId != null) racerIds.add(lane.racerId);
      }
    }
    return expectedHeatCount(activeRound, racerIds.size, race?.track?.laneCount ?? 4);
  }, [isGrowingRound, activeRound, currentRoundHeats, race?.track?.laneCount]);

  const totalHeatsInRound =
    estimatedTotalHeatsInRound != null
      ? Math.max(estimatedTotalHeatsInRound, currentRoundHeats.length)
      : currentRoundHeats.length;
  const remainingHeatsInRound =
    estimatedTotalHeatsInRound != null
      ? Math.max(totalHeatsInRound - recordedHeatsInRound, 0)
      : totalHeatsInRound - recordedHeatsInRound;

  /**
   * Between waves: every heat this round has generated so far is finished,
   * but the round is not actually decided, so the cascade is about to
   * field another one. Elimination has an exact signal for "actually
   * decided" (the chart's own `decided` flag); balanced has none, but its
   * own heat count is *exact* rather than estimated (`growingRounds.ts`),
   * so "fewer heats exist than the round will need" is itself the signal.
   */
  const nextWaveExpected =
    isGrowingRound &&
    currentRoundHeats.length > 0 &&
    currentRoundHeats.length === recordedHeatsInRound &&
    (activeRound?.schedulingStrategy === 'ELIMINATION'
      ? !(activeRound?.eliminationChart?.decided ?? false)
      : estimatedTotalHeatsInRound != null &&
        currentRoundHeats.length < estimatedTotalHeatsInRound);

  const upcomingRounds = useMemo(() => {
    if (!activeExecutionHeat) return [];
    // Under a master running order, rounds run concurrently rather than in
    // sequence, so "upcoming" means any other round with a heat still to run
    // — a later round *number* says nothing about when its next heat is up.
    const stillHasHeatsToRun = new Set<number>(
      heats.filter((h: Heat) => !hasRun(h.lanes)).map((h: Heat) => h.roundId)
    );
    const isUpcoming = (h: Heat) =>
      masterRunningOrder
        ? h.roundId !== activeExecutionHeat.roundId && stillHasHeatsToRun.has(h.roundId)
        : h.roundNumber > activeExecutionHeat.roundNumber;
    const rounds: Record<number, { roundNumber: number, roundName: string | null, totalHeats: number, roundId: number }> = {};
    heats.forEach((h: Heat) => {
      if (isUpcoming(h)) {
        if (!rounds[h.roundId]) {
          rounds[h.roundId] = {
            roundNumber: h.roundNumber,
            roundName: h.roundName,
            totalHeats: 0,
            roundId: h.roundId
          };
        }
        rounds[h.roundId].totalHeats++;
      }
    });
    return Object.values(rounds).sort((a, b) => a.roundNumber - b.roundNumber);
  }, [heats, activeExecutionHeat, masterRunningOrder]);

  // The pre-flight check (#200). It answers, before the first heat is armed,
  // the four questions the operator otherwise discovers one error at a time —
  // and it goes as soon as anything has been recorded, because from then on the
  // race has answered them by demonstration.
  const anyHeatRecorded = heats.some((heat: Heat) => hasTimes(heat.lanes));

  if (fetching && !data) return <div>Loading Race Control...</div>;

  if (error && !race) return (
    <div className="container" style={{ padding: '2rem' }}>
      <RaceViewHeading title="Race Control" />
      <p style={{ color: 'var(--error-color)' }}>{errorText(error, 'The race could not be loaded.')}</p>
    </div>
  );

  if (!race && !fetching) return (
    <div className="container">
      <RaceViewHeading title="Race Control" />
      <p>No active race found. Please return home and select a race.</p>
    </div>
  );

  // The three-way Schedule/Race/Free Race pill — shared between the desktop
  // header row below and the mobile-chrome header, which makes it the
  // page's first row instead of following an "Race Control" heading that
  // only repeats the bottom tab bar's own "Control" label (#1148). Under
  // mobileChrome it drops each button's icon and shrinks the padding —
  // with the icon and 16px of horizontal padding on all three, the pill
  // does not fit one line beside the overflow trigger at 390px and wraps
  // to two, which is exactly the doubled-height chrome this issue is
  // about; text alone at the tighter padding fits comfortably.
  const tabButtonStyle = (active: boolean): CSSProperties => ({
    padding: mobileChrome ? '6px 10px' : '6px 16px',
    fontSize: mobileChrome ? '0.85rem' : '0.95rem',
    whiteSpace: 'nowrap',
    borderRadius: '20px',
    border: 'none',
    background: active ? 'var(--surface-color)' : 'transparent',
    boxShadow: active ? '0 2px 4px rgba(0,0,0,0.1)' : 'none',
    fontWeight: active ? 'bold' : 'normal',
    cursor: 'pointer',
    display: 'flex',
    alignItems: 'center',
    gap: '8px',
  });
  const tabStripButtons = (
    <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'center', background: 'var(--surface-strong-color)', padding: '5px', borderRadius: '25px' }}>
        <button onClick={() => navigate(`/race/${id}/control/schedule`)} style={tabButtonStyle(viewMode === 'SCHEDULE')}>
            {!mobileChrome && <Icon path={mdiCalendarRange} size={0.8} />} Schedule
        </button>
        <button onClick={() => navigate(`/race/${id}/control/race`)} style={tabButtonStyle(viewMode === 'EXECUTION')}>
            {!mobileChrome && <Icon path={mdiFlagCheckered} size={0.8} />} Race
        </button>
        <button onClick={() => navigate(`/race/${id}/control/free-race`)} style={tabButtonStyle(viewMode === 'FREE_RACE')}>
            {!mobileChrome && <Icon path={mdiRacingHelmet} size={0.8} />} Free Race
        </button>
    </div>
  );

  // Which guide this tab's own ? icon opens (#1194) — the active tab, since
  // Schedule/Race/Free Race are different enough questions to want different
  // pages.
  const docsKeyForTab: Record<'SCHEDULE' | 'EXECUTION' | 'FREE_RACE', DocsKey> = {
    SCHEDULE: 'control-schedule',
    EXECUTION: 'control-race',
    FREE_RACE: 'control-free-race',
  };

  // The "Edit race" action, shared by the desktop pill and the mobile
  // overflow entry below — both navigate to the roster's own edit modal
  // (`RaceDetails.tsx`'s `?edit=true` handling), never a settings route of
  // its own.
  const goToEditRace = () => navigate(`/race/${id}?edit=true`);

  // "Edit race" is a standalone pill at ordinary widths and an entry in the
  // tab strip's own overflow under 768px — there is no room left for a
  // standalone pill beside the tab strip at phone width (#1148). Race
  // settings had no route from Race Control at all — only from the Roster
  // page's own "Edit race" button (#589, #949) — so both forms open the
  // same modal there rather than inventing a settings page of its own.
  const editRaceControl = mobileChrome ? (
    <div className="dropdown" style={{ position: 'relative' }}>
      <button
        type="button"
        className="secondary-btn"
        onClick={() => setControlMenuOpen(o => !o)}
        aria-label="Race Control menu"
        aria-expanded={controlMenuOpen}
        data-testid="race-control-overflow"
        style={{ display: 'flex', alignItems: 'center', padding: '6px 10px', height: '36px' }}
      >
        <Icon path={mdiDotsHorizontal} size={0.8} />
      </button>
      {controlMenuOpen && (
        <div className="dropdown-content" style={{ display: 'block', right: 0, left: 'auto' }}>
          <button
            type="button"
            onClick={() => { setControlMenuOpen(false); goToEditRace(); }}
            disabled={!isOperator}
            title={!isOperator ? NEEDS_OPERATOR_PIN_MESSAGE : undefined}
            data-testid="race-control-edit-race"
            style={{ display: 'flex', alignItems: 'center', gap: '8px' }}
          >
            <Icon path={mdiPencil} size={0.7} /> Edit race
          </button>
          {/* #1297: the same "Learn more" the ⋯ menu already carried before
              the shared heading existed — `docsInOverflow` below is what
              tells `RaceViewHeading` not to also draw a bare `?` icon here. */}
          <DocsLink docsKey={docsKeyForTab[viewMode]} label="Learn more" />
        </div>
      )}
    </div>
  ) : (
    <EditRaceButton
      onClick={goToEditRace}
      disabled={!isOperator}
      title={!isOperator ? NEEDS_OPERATOR_PIN_MESSAGE : undefined}
      data-testid="race-control-edit-race"
    />
  );

  // The header row itself is one `RaceViewHeading` now (#1296, #1297): the
  // title/badge/docs-link `<h1>` (hidden under 768px, same as every other
  // race view) and, in its `actions` slot, the tab strip beside whichever
  // form of "Edit race" this width uses. The tab strip's own `flex: 1`
  // is what makes it fill the middle of the row — `RaceViewHeading`'s own
  // actions wrapper is `flex: 1` too, so there is free row space for it to
  // consume in the first place; see that component's own comment on why
  // that is the shape a bare pushed-right button and a strip that fills
  // the middle can share.
  const controlHeader = (
    <RaceViewHeading
      title="Race Control"
      locked={!!race?.isLocked}
      docsKey={docsKeyForTab[viewMode]}
      docsInOverflow
      testId="race-control-header"
      actions={
        <>
          <div style={{ display: 'flex', justifyContent: 'center', flex: 1, minWidth: 0 }}>
            {tabStripButtons}
          </div>
          {editRaceControl}
        </>
      }
    />
  );

  return (
    <div className="container" style={{ padding: mobileChrome ? '8px 12px' : '2rem' }}>
      {controlHeader}

      {/* One badge per registered camera (#177 stage 1b) — "Finish line —
          connected, last clip 2s ago" — so an operator can tell a camera
          is actually listening without opening the Displays page. Renders
          nothing when this race has no cameras, which is every race until
          somebody opens /camera. */}
      <CameraBadges raceId={id} />

      {/* The lock (#585). Scheduling and result entry below are disabled
          rather than hidden — see ScheduleManagement's and RaceExecution's
          own `raceLocked` prop — and this is the one sentence saying why. */}
      {race?.isLocked && (
        <div
          data-testid="race-locked-banner"
          style={{
            background: 'var(--warning-bg-color)',
            color: 'var(--warning-strong-color)',
            border: '1px solid var(--warning-strong-border-color)',
            borderRadius: '8px',
            padding: '10px 16px',
            marginBottom: '16px',
            fontSize: '0.9rem',
          }}
        >
          {RACE_LOCKED_MESSAGE}
        </div>
      )}

      {/* Pre-flight (#200). Not on the Free Race tab, where an exhibition run
          does not care whether the championship schedule exists. Displays
          moved to its own race-row page (#958), so it no longer needs a
          carve-out here either. */}
      {shouldShowReadiness(anyHeatRecorded) && (viewMode === 'SCHEDULE' || viewMode === 'EXECUTION') && (
        // `ReadinessStrip` carries its own fixed 1.25rem bottom margin, sized
        // for a full-width desktop layout — this wrapper claws some of it
        // back under mobileChrome, the same trick used for `SetupChecklist`
        // on the roster page, so the strip does not push the heat card
        // further than the pre-flight checklist itself needs to (#1148).
        <div style={{ marginBottom: mobileChrome ? '-12px' : 0 }}>
          <ReadinessStrip
            raceId={id}
            trackId={race?.track?.id ?? null}
            timerType={race?.track?.timerType ?? null}
            registeredCount={race?.registeredCount ?? 0}
            checkedInCount={race?.checkedInCount ?? 0}
            heatCount={heats.length}
            hideWhenReady={mobileChrome}
          />
        </div>
      )}

      {viewMode === 'FREE_RACE' ? (
        <FreeRaceTab
          raceId={id}
          laneCount={race?.track?.laneCount ?? 4}
          laneOutages={race?.track?.laneOutages ?? []}
          timerType={race?.track?.timerType ?? null}
          trackId={race?.track?.id ?? null}
          racers={racers}
          debugMode={data?.initialConfig?.debugMode ?? false}
        />
      ) : viewMode === 'EXECUTION' ? (
        heats.length === 0 ? (
          <div style={{ textAlign: 'center', padding: '40px', background: 'var(--surface-color)', borderRadius: '8px' }}>
            <p>No heats available. Please add a round in the Schedule view first.</p>
          </div>
        ) : (
          <>
            {/* The Race tab is where the operator is standing when a break
                is called or ends (#592) — the same reasoning that put the
                displays registry on its own tab rather than in System
                Settings. The full-width bar this used to be permanently held
                the tab's first row for an action called a few times an event
                (#940); a compact instance is mounted inside
                `RaceExecution.tsx`'s own card headers now, one per screen
                state so the control stays reachable whatever the heat is
                doing. */}
            <RaceExecution
              raceId={id}
              activeExecutionHeat={activeExecutionHeat || null}
              nextExecutionHeat={nextExecutionHeat}
              activeHeatId={activeHeatId}
              onRunHeat={handleRunHeat}
              onNextHeat={handleNextHeat}
              getRacerName={getRacerName}
              slowestRoundIds={slowestRoundIds}
              onUpdateResult={handleUpdateResult}
              scoringStrategy={race?.scoringStrategy}
              timerType={race?.track?.timerType}
              trackId={race?.track?.id ?? null}
              laneColors={race?.track?.laneColors ?? []}
              racers={racers}
              roundSummary={roundSummary}
              roundSkippedHeat={roundSkippedHeat}
              raceSkippedHeat={raceSkippedHeat}
              raceJustCompleted={raceJustCompleted}
              raceSummaryKey={raceSummaryKey}
              hasChampionshipRound={hasChampionshipRound}
              autoAdvanceHeat={race?.autoAdvanceHeat ?? false}
              masterRunningOrder={masterRunningOrder}
              remainingHeatsInRound={remainingHeatsInRound}
              totalHeatsInRound={totalHeatsInRound}
              isUncertainEstimate={isUncertainEstimate}
              nextWaveExpected={nextWaveExpected}
              pace={pace}
              upcomingRounds={upcomingRounds}
              debugMode={data?.initialConfig?.debugMode ?? false}
              raceLocked={race?.isLocked ?? false}
              replayModalOpen={replayModalHeatId !== null}
              onToggleAutoAdvance={async (value) => {
                try {
                  const result = await updateRaceMutation({ id, race: { autoAdvanceHeat: value } });
                  if (result.error) throw result.error;
                  reExecute({ requestPolicy: 'network-only' });
                } catch (e: unknown) {
                  console.error('Failed to update auto-advance setting', e);
                  showAlert(errorText(e, 'Failed to update auto-advance setting.'), 'Error');
                }
              }}
            />
            {completedPreviousHeats.length > 0 && (
              <div style={{ maxWidth: '1000px', margin: '24px auto 0' }}>
                <h3 style={{ marginBottom: '12px', color: 'var(--text-strong-muted-color)', fontWeight: 600 }}>Previous Heats</h3>
                <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
                  {completedPreviousHeats.map((heat: Heat) => {
                    const isSkipped = heat.lanes.some((l) => l.skipped);
                    const timed = hasTimes(heat.lanes);
                    const sorted = byPlace(heat.lanes);
                    const winner = sorted[0];
                    // Collapsed on a phone (#1152): one row summarizing the
                    // heat, expanding on tap to the full lane list below —
                    // an operator glances at this list, and does not need
                    // every lane of every heat on screen at once to do it.
                    // Desktop stays always-expanded, unchanged.
                    const collapsible = narrowViewport;
                    const isExpanded = !collapsible || expandedPreviousHeatIds.has(heat.id);
                    const toggleExpanded = () => {
                        setExpandedPreviousHeatIds((prev) => {
                            const next = new Set(prev);
                            if (next.has(heat.id)) next.delete(heat.id);
                            else next.add(heat.id);
                            return next;
                        });
                    };
                    return (
                      <div key={heat.id} className="previous-heat-row" style={{
                        background: 'var(--surface-color)',
                        borderRadius: '12px',
                        padding: '14px 20px',
                        boxShadow: '0 2px 8px rgba(0,0,0,0.08)',
                        borderLeft: isSkipped && !timed ? '4px solid var(--danger-accent-color)' : '4px solid var(--success-accent-color)'
                      }}>
                        <div
                          style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: collapsible && !isExpanded ? 0 : '10px', gap: '10px', cursor: collapsible ? 'pointer' : 'default' }}
                          {...(collapsible
                            ? {
                                role: 'button' as const,
                                tabIndex: 0,
                                'aria-expanded': isExpanded,
                                onClick: toggleExpanded,
                                onKeyDown: (e: React.KeyboardEvent<HTMLDivElement>) => {
                                  if ((e.target as HTMLElement).closest('button')) return;
                                  if (e.key === 'Enter' || e.key === ' ') {
                                    e.preventDefault();
                                    toggleExpanded();
                                  }
                                },
                              }
                            : {})}
                        >
                          <div style={{ display: 'flex', alignItems: 'center', gap: '10px', minWidth: 0 }}>
                            {collapsible && (
                                <Icon path={isExpanded ? mdiChevronDown : mdiChevronRight} size={0.7} color="var(--text-muted-color)" />
                            )}
                            <span style={{ fontWeight: 'bold', fontSize: '1rem', flexShrink: 0 }}>Heat {heat.heatNumber}</span>
                            {isSkipped && !timed && (
                                <span style={{ background: 'var(--danger-bg-color)', color: 'var(--danger-strong-color)', fontSize: '0.7rem', padding: '2px 6px', borderRadius: '4px', fontWeight: 'bold', textTransform: 'uppercase', flexShrink: 0 }}>Skipped</span>
                            )}
                            {/* The collapsed row's own summary — winner and
                                time — so a glance at the closed row still
                                says who won, the same thing the list is for. */}
                            {collapsible && !isExpanded && winner && !(isSkipped && !timed) && (
                                <span className="previous-heat-summary" style={{ color: 'var(--text-subtle-color)', fontSize: '0.85rem', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', minWidth: 0 }}>
                                    {laneRacerName(winner, slowestRoundIds.has(heat.roundId))}
                                    {formatLaneTime(winner.time) ? ` · ${formatLaneTime(winner.time)}` : ''}
                                </span>
                            )}
                          </div>
                          <div style={{ display: 'flex', alignItems: 'center', gap: '10px', flexShrink: 0 }}>
                            {(!collapsible || isExpanded) && (
                                <span style={{ color: 'var(--text-subtle-color)', fontSize: '0.85rem' }}>{heat.roundName || `Round ${heat.roundNumber}`}</span>
                            )}
                            {heat.replays.length > 0 && (
                                <button
                                    type="button"
                                    aria-label="Play replay"
                                    onClick={(e) => { e.stopPropagation(); setReplayModalHeatId(heat.id); }}
                                    style={{
                                        background: 'none',
                                        border: 'none',
                                        color: 'var(--scouting-blue)',
                                        cursor: 'pointer',
                                        padding: '4px',
                                        display: 'flex',
                                        alignItems: 'center',
                                    }}
                                    title="Play replay"
                                    data-testid={`heat-replay-btn-${heat.id}`}
                                >
                                    <Icon path={mdiPlayCircleOutline} size={0.8} />
                                </button>
                            )}
                            <button
                                onClick={(e) => { e.stopPropagation(); handleRunHeat(heat); }}
                                style={{
                                    padding: '4px 10px',
                                    fontSize: '0.8rem',
                                    background: isSkipped && !timed ? 'var(--cub-scouting-gold)' : 'var(--background-color)',
                                    border: '1px solid var(--border-color)',
                                    borderRadius: '4px',
                                    cursor: 'pointer',
                                    display: 'flex',
                                    alignItems: 'center',
                                    gap: '4px',
                                    fontWeight: 'bold'
                                }}
                            >
                                <Icon path={isSkipped && !timed ? mdiPlay : mdiRefresh} size={0.6} />
                                {isSkipped && !timed ? 'Run' : 'Re-run'}
                            </button>
                          </div>
                        </div>
                        {/* #1008: reported as a racer's name running
                            straight into the time with no visible gap on a
                            phone. This list is a CSS Grid (`display: grid`)
                            and each row below is a flex row nested inside
                            one grid item — and *both* the grid item and (see
                            the name span further down) the flex item default
                            their automatic minimum size to their own
                            content's width unless told `minWidth: 0`. With
                            no `minWidth: 0` on the row itself, a long enough
                            name grew the grid item's own track past the
                            phone's width rather than being confined to it —
                            `minWidth: 0` on the flex item further down only
                            has anything to shrink *into* once the row
                            containing it stops growing to fit that
                            unwrapped content. */}
                        {isExpanded && (
                          <div style={{ display: 'grid', gap: '2px', marginTop: collapsible ? '10px' : 0 }}>
                            {sorted.map((r) => (
                              <div
                                key={r.lane}
                                className="previous-heat-lane-row"
                                style={{ display: 'flex', alignItems: 'center', gap: '10px', fontSize: '0.9rem', padding: '5px 0', borderBottom: '1px solid var(--background-color)', minWidth: 0 }}
                              >
                                <span style={{
                                  minWidth: '26px',
                                  height: '26px',
                                  borderRadius: '50%',
                                  background: r.place === 1 ? 'var(--cub-scouting-gold)' : r.place === 2 ? 'var(--surface-strong-color)' : r.place === 3 ? 'var(--rank-bronze-color)' : 'var(--surface-soft-color)',
                                  display: 'flex',
                                  alignItems: 'center',
                                  justifyContent: 'center',
                                  fontWeight: 'bold',
                                  fontSize: '0.75rem',
                                  flexShrink: 0
                                }}>{r.place ?? '–'}</span>
                                <LaneBadge
                                    color={colorForLane(race?.track?.laneColors ?? [], r.lane)}
                                    style={{ color: 'var(--text-subtle-color)', minWidth: '52px', fontSize: '0.85rem' }}
                                >
                                    Lane {r.lane}
                                </LaneBadge>
                                {/* #1008: this span had no `minWidth: 0` or
                                    `overflow: hidden`, so at phone width — a
                                    lane badge, a place circle and the time all
                                    fixed-width, this the only flexible column
                                    — its automatic min size stayed the full
                                    name's content width rather than shrinking,
                                    and the overflowing text (default
                                    `overflow: visible`) painted straight over
                                    the time next to it rather than being
                                    clipped or wrapped. Same fix `RaceExecution.tsx`'s
                                    own lane rows already use. */}
                                <span className="previous-heat-racer-name" style={{ flex: 1, minWidth: 0, overflow: 'hidden', whiteSpace: 'nowrap', textOverflow: 'ellipsis', fontWeight: r.place === 1 ? 600 : 'normal' }}>{laneRacerName(r, slowestRoundIds.has(heat.roundId))}</span>
                                <span className="previous-heat-time" style={{ fontFamily: 'var(--font-body)', fontVariantNumeric: 'tabular-nums', color: 'var(--text-heading-alt-color)', flexShrink: 0 }}>{formatLaneTime(r.time) ?? '–'}</span>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
            {replayModalHeatId !== null && (() => {
              const replayHeat = completedPreviousHeats.find((h: Heat) => h.id === replayModalHeatId);
              // The finish-frame markers' own lane data (#177 stage 4) —
              // built the same way this same screen's own Previous Heats
              // list already reads a lane's name (`laneRacerName`).
              const replayLanes = (replayHeat?.lanes ?? []).map((lane: Lane) => ({
                lane: lane.lane,
                racerName: laneRacerName(lane, slowestRoundIds.has(replayHeat!.roundId)),
                time: lane.time,
                skipped: lane.skipped,
              }));
              return (
                <HeatReplayModal
                  isOpen
                  onClose={() => setReplayModalHeatId(null)}
                  heatLabel={`Heat ${replayHeat?.heatNumber ?? ''}`}
                  clips={replayHeat?.replays ?? []}
                  lanes={replayLanes}
                  laneColor={(lane) => colorForLane(race?.track?.laneColors ?? [], lane)}
                />
              );
            })()}
          </>
        )
      ) : (
        <ScheduleManagement
          raceId={id}
          heats={heats}
          generating={generating}
          activeHeatId={activeHeatId}
          onAddRound={handleAddRound}
          onRegenerateRound={handleRegenerateRound}
          onDeleteRound={handleDeleteRound}
          onDeleteHeat={handleDeleteHeat}
          onRefetchHeats={async () => { reExecute({ requestPolicy: 'network-only' }); }}
          onRunHeat={handleRunHeat}
          onReorderHeats={handleReorderHeats}
          masterRunningOrder={masterRunningOrder}
          raceLocked={race?.isLocked ?? false}
          isOperator={isOperator}
          championshipRoundIds={championshipRoundIds}
          roundGroupLabel={roundGroupLabel}
          eliminationCharts={eliminationCharts}
          onApplyMasterRunningOrder={handleApplyMasterRunningOrder}
          getRacerName={getRacerName}
          laneCount={race?.track?.laneCount || 4}
          laneColors={race?.track?.laneColors ?? []}
          racerCount={checkedInRacers.length}
          totalRacerCount={race?.racers?.length || 0}
          racingGroupCount={race?.racingGroups?.length || 0}
          championshipTrophies={race?.championshipTrophies || 3}
          lastChampionshipRound={
            // A championship round can chain off the latest round that has
            // standings of its own — another championship round, or an
            // elimination round, whose ROUND:<id> leaderboard reads survival.
            (race?.rounds ?? [])
              .filter(
                (round: Round) =>
                  round.advancementSource || round.schedulingStrategy === 'ELIMINATION'
              )
              .sort((a: Round, b: Round) => b.roundNumber - a.roundNumber)[0] ?? null
          }
          staleRoundIds={
            new Set(
              (race?.rounds ?? [])
                .filter((round: Round) => round.advancementStatus.fieldIsStale)
                .map((round: Round) => round.id),
            )
          }
          contestedRoundIds={
            new Set(
              (race?.rounds ?? [])
                .filter((round: Round) => round.advancementStatus.contestedCut)
                .map((round: Round) => round.id),
            )
          }
          rounds={race?.rounds ?? []}
          checkedInRacers={checkedInRacers}
          handPickRoundId={handPickRoundId}
          onOpenHandPickModal={setHandPickRoundId}
          onCloseHandPickModal={() => setHandPickRoundId(null)}
          onPinRoundField={handlePinRoundField}
          onUnpinRoundField={handleUnpinRoundField}
        />
      )}
    </div>
  );
}
