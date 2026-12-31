import { Fragment, useState, useEffect, useMemo, useRef } from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { useQuery, useMutation } from 'urql';
import type {
  BulkAutoNumberMutation,
  BulkAutoNumberMutationVariables,
  BulkCheckInMutation,
  BulkCheckInMutationVariables,
  BulkClearNumbersMutation,
  BulkClearNumbersMutationVariables,
  BulkDeleteRacersMutation,
  BulkDeleteRacersMutationVariables,
  BulkMoveToRacingGroupMutation,
  BulkMoveToRacingGroupMutationVariables,
  BulkSetExcludedFromStandingsMutation,
  BulkSetExcludedFromStandingsMutationVariables,
  CreateRacerMutation,
  CreateRacerMutationVariables,
  DeleteRaceMutation,
  DeleteRaceMutationVariables,
  GetRaceDetailsQuery,
  GetRaceDetailsQueryVariables,
  PopulateRaceMutation,
  PopulateRaceMutationVariables,
  UpdateRaceMutation,
  UpdateRaceMutationVariables,
  UpdateRacerMutation,
  UpdateRacerMutationVariables,
} from '../../../gql/operations';
import { useRaceStateChanged } from '../../core/hooks/useRaceStateChanged';
import { useNarrowViewport } from '../../core/hooks/useNarrowViewport';
import { useRole } from '../../core/hooks/useRole';
import { NEEDS_CHECKIN_PIN_MESSAGE, NEEDS_OPERATOR_PIN_MESSAGE } from '../../core/roleMessage';

import { useAlert } from '../../../context/AlertContext';
import { useTerminology } from '../../../context/TerminologyContext';

import { getContrastColor } from '../../../utils/colors';
import { errorText } from '../../../utils/errors';
import {
  PHOTOS_REFUSED_ON_DEMO_MESSAGE,
  useIsRefusedOnDemo,
} from '../../core/hooks/useDemoRefusal';
import RacerForm, { RacerData, RacingGroup } from '../components/RacerForm';
import NoHeatsBadge from '../components/NoHeatsBadge';
import ExcludedFromStandingsBadge from '../components/ExcludedFromStandingsBadge';
import RacingGroupManager from '../components/RacingGroupManager';
import Modal from '../../../components/ui/Modal';
import RaceForm, { RaceFormData } from '../components/RaceForm';
import { isRaceSectionId, type RaceSectionId } from '../raceSettingsSections';
import DeleteLockedRaceModal from '../components/DeleteLockedRaceModal';
import QueryError from '../../core/components/QueryError';
import RaceViewHeading from '../../core/components/RaceViewHeading';
import ImportRacersModal from '../components/ImportRacersModal';
import RosterImportModal, { IMPORT_OTHER_SOFTWARE_LABEL } from '../components/RosterImportModal';
import SetupChecklist from '../components/SetupChecklist';
import CheckInProgress from '../components/CheckInProgress';
import SortableHeader from '../components/SortableHeader';
import BulkPhotoUploadModal from '../components/BulkPhotoUploadModal';
import RacerAvatar from '../components/RacerAvatar';
import EditRaceButton from '../components/EditRaceButton';
import DocsLink from '../../../components/ui/DocsLink';
import { Icon } from '@mdi/react';
import {
  mdiMagnify, mdiNumeric, mdiPencil,
  mdiChevronDown, mdiLightningBolt, mdiFileUpload, mdiDatabaseImport, mdiDotsHorizontal, mdiClose,
  mdiCheckDecagram, mdiPlus, mdiAccountGroup, mdiCamera, mdiPrinter,
  mdiQrcodeScan, mdiTrophyBroken
} from '@mdi/js';
import CheckInScanner from '../../printables/components/CheckInScanner';
import * as GQL from '../graphql/queries';
import { DEFAULT_SORT, nextSortState, sortRacers, type SortKey, type SortState } from '../rosterSort';
import { groupRacersByRacingGroup } from '../groupRacersByRacingGroup';
import { raceSummaryLine } from '../raceSummary';
import { RACE_LOCKED_MESSAGE } from '../../core/raceLockMessage';

const DEFAULT_HOME_UNIT_LABEL = 'Home Pack';

/**
 * The shapes the query actually returns, derived rather than restated.
 *
 * These were hand-written copies, and they had drifted: `carNumber` was
 * `number | string`, and every nullable field was declared optional rather than
 * nullable. A hand-written copy of a generated type agrees with the server
 * right up until the document changes, which is what `trackId` going missing
 * from this query demonstrated.
 */
type GQLRace = NonNullable<GetRaceDetailsQuery['race']>;
type GQLRacingGroup = GQLRace['racingGroups'][number];
type GQLRacer = GQLRace['racers'][number];

interface Race extends RaceFormData {
    id: number;
}

interface Racer extends RacerData {
  id: number;
}

export default function RaceDetails() {
  const { raceId } = useParams<{ raceId: string }>();
  const parsedRaceId = useMemo(() => raceId ? parseInt(raceId) : 0, [raceId]);
  const { showAlert, showConfirm, showToast } = useAlert();
  const { group, groups, groupLower, groupsLower, vehicle, vehicleLower, vehiclesLower } = useTerminology();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();

  // GraphQL Queries
  // Typed with the generated operation type on purpose. Untyped, `data` is
  // `any`, and reading a field the document does not select compiles happily
  // and is `undefined` at runtime — which is how `trackId` went missing from
  // this query and silently moved every edited race to the first track.
  const [raceDetailsResult, reexecuteRaceDetails] = useQuery<
    GetRaceDetailsQuery,
    GetRaceDetailsQueryVariables
  >({
    query: GQL.GET_RACE_DETAILS,
    variables: { raceId: parsedRaceId },
    pause: !parsedRaceId,
  });

  // Keep every open tab in sync; see useRaceStateChanged for which changes
  // still need a refetch.
  useRaceStateChanged(parsedRaceId, () =>
    reexecuteRaceDetails({ requestPolicy: 'network-only' })
  );

  const { data, fetching, error } = raceDetailsResult;
  // "Home Pack" — the race's own resolved label (#1076, stage 1), always
  // the *organization's* own word (never this race's own override of it —
  // see `Race.homeUnitLabel`'s docstring). Falls back to the built-in
  // wording before the query has answered.
  const homeUnitLabel = data?.race?.homeUnitLabel ?? DEFAULT_HOME_UNIT_LABEL;

  // GraphQL Mutations
  const [, updateRaceMutation] = useMutation<UpdateRaceMutation, UpdateRaceMutationVariables>(GQL.UPDATE_RACE);
  const [, deleteRaceMutation] = useMutation<DeleteRaceMutation, DeleteRaceMutationVariables>(GQL.DELETE_RACE);
  const [, bulkAutoNumberMutation] = useMutation<
    BulkAutoNumberMutation,
    BulkAutoNumberMutationVariables
  >(GQL.BULK_AUTO_NUMBER);
  const [, bulkClearNumbersMutation] = useMutation<
    BulkClearNumbersMutation,
    BulkClearNumbersMutationVariables
  >(GQL.BULK_CLEAR_NUMBERS);
  const [, bulkCheckInMutation] = useMutation<BulkCheckInMutation, BulkCheckInMutationVariables>(GQL.BULK_CHECK_IN);
  const [, bulkSetExcludedFromStandingsMutation] = useMutation<
    BulkSetExcludedFromStandingsMutation,
    BulkSetExcludedFromStandingsMutationVariables
  >(GQL.BULK_SET_EXCLUDED_FROM_STANDINGS);
  const [, bulkMoveToRacingGroupMutation] = useMutation<
    BulkMoveToRacingGroupMutation,
    BulkMoveToRacingGroupMutationVariables
  >(GQL.BULK_MOVE_TO_RACING_GROUP);
  const [, bulkDeleteRacersMutation] = useMutation<
    BulkDeleteRacersMutation,
    BulkDeleteRacersMutationVariables
  >(GQL.BULK_DELETE_RACERS);
  const [, populateRaceMutation] = useMutation<PopulateRaceMutation, PopulateRaceMutationVariables>(GQL.POPULATE_RACE);

  // Mapped Data from Query
  const race = useMemo(() => {
    if (!data?.race) return null;
    return {
      id: data.race.id,
      name: data.race.name,
      // `RaceForm` drives controlled inputs from these, and React warns on a
      // null `value`. GraphQL sends null for an unset optional; the form's
      // vocabulary for the same thing is an empty string.
      date_time: data.race.dateTime ?? '',
      location: data.race.location ?? '',
      // Nullable in the schema: a race need not name a track. `RaceForm` reads
      // absence as "default to the first one", which is right when creating and
      // is exactly what made a *missing* value destructive when editing.
      track_id: data.race.trackId ?? undefined,
      scoring_strategy: data.race.scoringStrategy,
      tiebreaker: data.race.tiebreaker,
      drop_worst_runs: data.race.dropWorstRuns,
      car_numbering_strategy: data.race.carNumberingStrategy,
      global_start_number: data.race.globalStartNumber,
      championship_trophies: data.race.championshipTrophies,
      weight_limit_oz: data.race.weightLimitOz,
      // Same null-to-empty-string convention as date_time/location above —
      // the QR code display view's own text (#614), optional either way.
      qr_headline: data.race.qrHeadline ?? '',
      qr_wifi_note: data.race.qrWifiNote ?? '',
      master_running_order: data.race.masterRunningOrder,
      // Raw overrides, null where this race inherits the organization's
      // word (#496 stage 3; #551 adds the vehicle pair) — `RaceForm`'s
      // checkbox is on exactly when these are non-null.
      racing_group_singular: data.race.racingGroupSingular ?? null,
      racing_group_plural: data.race.racingGroupPlural ?? null,
      organization_singular: data.race.organizationSingular ?? null,
      organization_plural: data.race.organizationPlural ?? null,
      vehicle_singular: data.race.vehicleSingular ?? null,
      vehicle_plural: data.race.vehiclePlural ?? null,
      vehicle_artwork_key: data.race.vehicleArtworkKey ?? null,
      exclude_round_winners_from_qualifying_standings: data.race.excludeRoundWinnersFromQualifyingStandings,
      // At most one trophy per racer (#615) — RaceForm's checkbox reads
      // this back the same way every other update-only flag here does.
      one_trophy_per_racer: data.race.oneTrophyPerRacer,
      // Raw override, null where this race inherits the organization's
      // name-display setting (#552) — `RaceForm`'s checkbox is on exactly
      // when this is non-null.
      name_display: data.race.nameDisplay ?? null,
      // Raw overrides, null where this race inherits the install-wide
      // Display/Printables themes (#1081) — `RaceForm`'s Appearance
      // pickers read these back the same way the name-display checkbox
      // reads its own field above.
      display_theme: data.race.displayTheme ?? null,
      printables_theme: data.race.printablesTheme ?? null,
      // Locked against further edits (#585) — `RaceForm`'s lock/unlock
      // toggle reads this back the same way every other field here does.
      is_locked: data.race.isLocked,
    } satisfies Race;
  }, [data]);

  const racers = useMemo<Racer[]>(() => {
    if (!data?.race?.racers) return [];
    return data.race.racers.map((r: GQLRacer) => ({
      id: r.id,
      first_name: r.firstName,
      last_name: r.lastName,
      car_number: r.carNumber ?? undefined,
      racing_group_id: r.racingGroupId ?? undefined,
      car_name: r.carName ?? undefined,
      car_passed_inspection: r.carPassedInspection,
      car_weight: r.carWeight ?? undefined,
      racer_image_url: r.racerImageUrl ?? undefined,
      car_image_url: r.carImageUrl ?? undefined,
      racer_image_original_url: r.racerImageOriginalUrl ?? undefined,
      car_image_original_url: r.carImageOriginalUrl ?? undefined,
      racer_image_edit: r.racerImageEdit ?? undefined,
      car_image_edit: r.carImageEdit ?? undefined,
      excluded_from_standings: r.excludedFromStandings,
      home_unit: r.homeUnit ?? undefined,
    }));
  }, [data]);

  const racingGroups = useMemo<RacingGroup[]>(() => {
    if (!data?.race?.racingGroups) return [];
    return data.race.racingGroups.map((d: GQLRacingGroup) => ({
      id: d.id,
      name: d.name,
      color: d.color,
      division: d.division ?? undefined,
      car_number_range_start: d.carNumberRangeStart ?? undefined,
      car_number_range_end: d.carNumberRangeEnd ?? undefined,
    }));
  }, [data]);

  const tracks = useMemo(() => data?.tracks || [], [data]);

  // Who is in a heat. Its emptiness doubles as "no round has been generated
  // yet", which is what keeps the "No heats" badge quiet while a roster is
  // still being built — before the first round, nobody is scheduled and
  // flagging everybody would say nothing.
  const scheduledRacerIds = useMemo(
    () => data?.race?.scheduledRacerIds ?? [],
    [data],
  );
  const anyHeatsScheduled = scheduledRacerIds.length > 0;

  // What the setup checklist reads (#199, extended by #847). Every number is
  // one the page already had, except the round count — see the query for why
  // `scheduledRacerIds` cannot stand in for it. `hasScheduledHeats` reuses
  // that same field (`anyHeatsScheduled`, above) rather than a query per
  // round (#1088) — a round can exist with zero heats (a copied plan with
  // no roster yet), and "Generate a schedule" must not read done for one.
  // `awardCount` and `isLocked` back the awards/printables steps — see
  // `setupChecklist.ts` for why locking, not a dismiss control, is what
  // quiets either of them.
  const setupProgress = useMemo(
    () => ({
      racingGroupCount: data?.race?.racingGroups?.length ?? 0,
      racerCount: data?.race?.registeredCount ?? 0,
      checkedInCount: data?.race?.checkedInCount ?? 0,
      roundCount: data?.race?.rounds?.length ?? 0,
      hasScheduledHeats: anyHeatsScheduled,
      awardCount: data?.race?.awards?.length ?? 0,
      isLocked: data?.race?.isLocked ?? false,
    }),
    [data, anyHeatsScheduled],
  );

  const loading = fetching && !data;
  const lockedTitle = RACE_LOCKED_MESSAGE;

  // #892: a VIEWER (a wall display, or a phone with nobody's PIN) reaching
  // this page used to see every roster control fully enabled and find out
  // it could do nothing only after pressing Save Racer. Everything on this
  // page that mutates is check-in-level or higher (createRacer,
  // checkInRacer, bulkCheckIn, ... — see backend/api/auth.py's
  // CHECKIN_MUTATIONS) except "Manage {group}" and "Edit race", which
  // are operator-only.
  //
  // Two pairs each: the *combined* one folds in the existing lock check,
  // for controls that are already disabled while the race is locked; the
  // *role* one is role alone, for "Edit race" — the one control that has
  // to stay reachable on a locked race, since it is how an operator unlocks
  // one (`RaceForm`'s own isLocked checkbox).
  const { canCheckIn, isOperator } = useRole();
  const checkinRoleTitle = !canCheckIn ? NEEDS_CHECKIN_PIN_MESSAGE : undefined;
  const checkinTitle = race?.is_locked ? lockedTitle : checkinRoleTitle;
  const checkinDisabled = !!race?.is_locked || !canCheckIn;
  const operatorRoleTitle = !isOperator ? NEEDS_OPERATOR_PIN_MESSAGE : undefined;
  const operatorTitle = race?.is_locked ? lockedTitle : operatorRoleTitle;
  const operatorDisabled = !!race?.is_locked || !isOperator;

  // Photos are refused before the click, not after the upload fails
  // (#1092, #1095) — read from the server's own list rather than a second
  // hand-kept one on the client.
  const photosRefusedOnDemo = useIsRefusedOnDemo('uploadImage');
  const uploadPhotosTitle = photosRefusedOnDemo ? PHOTOS_REFUSED_ON_DEMO_MESSAGE : checkinTitle;
  const uploadPhotosDisabled = checkinDisabled || photosRefusedOnDemo;

  // Racer Form State
  const [showRacerForm, setShowRacerForm] = useState(false);
  const [showImportModal, setShowImportModal] = useState(false);
  // One modal for every "not CSV" program, not one flag per program (#1086)
  // — RosterImportModal opens on its own chooser step when `source` is left
  // unset.
  const [showOtherImportModal, setShowOtherImportModal] = useState(false);
  const [showRacingGroupManager, setShowRacingGroupManager] = useState(false);
  const [editingRacer, setEditingRacer] = useState<Racer | undefined>(undefined);
  const [racerFormTitle, setRacerFormTitle] = useState('Add New Racer');
  const [racerFormSubmitLabel, setRacerFormSubmitLabel] = useState('Save Racer');
  // Whether the form is open *as* a check-in (#848) rather than an ordinary
  // add or edit — reached from the row's Check In / Checked In-Edit button or
  // a scan, never from Add Racer. While true, the primary button's label
  // tracks the toggle live, so declining ("this car failed inspection") reads
  // as "Save without checking in" rather than a "Save Check-in" that lies.
  const [racerFormCheckInMode, setRacerFormCheckInMode] = useState(false);

  const [showBulkPhotoUpload, setShowBulkPhotoUpload] = useState(false);
  const [showScanner, setShowScanner] = useState(false);

  // Populate Modal
  const [showPopulateModal, setShowPopulateModal] = useState(false);
  const [populateCount, setPopulateCount] = useState(20);
  const [popAddRacerPhotos, setPopAddRacerPhotos] = useState(true);
  const [popAddCarPhotos, setPopAddCarPhotos] = useState(true);
  const [popAssignRacingGroups, setPopAssignRacingGroups] = useState(true);
  const [popCheckIn, setPopCheckIn] = useState(false);

  // Race Edit State
  const [isEditingRace, setIsEditingRace] = useState(false);
  // Deleting a locked race (#585) — the type-the-name confirmation, rather
  // than the ordinary yes/no one `handleDeleteRace` uses otherwise.
  const [showDeleteLockedModal, setShowDeleteLockedModal] = useState(false);

  // Home's "Edit race" row action (#589) and Race Control's own settings
  // link both land here rather than on a route of their own — the edit form
  // has always been this page's modal, not a page, so a direct link opens
  // it with `?edit=true` instead of inventing `/race/:id/settings`.
  //
  // Opening the modal is an "adjust state while rendering" case, not an
  // effect (React's own name for this — see "You Might Not Need an Effect"):
  // it compares against the *previous render's* value of the param, which is
  // what lets the operator reopen the modal via the same link a second time.
  // A plain `if (param === 'true') setIsEditingRace(true)` inside an effect
  // reads as the same fix and calls a `useState` setter unconditionally on
  // every render where the param is present, including the render right
  // after the operator has closed the modal by hand but before the param
  // below has finished being stripped.
  const editParam = searchParams.get('edit');
  // `?section=` names which of the sectioned edit form's sections it should
  // open on, read at the same render-time comparison as `edit` since the
  // two params only ever mean something together (#970). Opening straight
  // onto a section — rather than opening on Event and then clicking there,
  // as the doc screenshot of the Scoring section used to — is what removes
  // a whole class of flake described on `RaceForm`'s own `initialSection`
  // prop: nothing to click means nothing to grow the dialog, nothing to
  // re-centre it, and no stray pointer left resting over the nav. Ignored
  // unless it names a real section, so a stale or misspelled value falls
  // back to the form's own default rather than landing on no section at all.
  const sectionParam = searchParams.get('section');
  const [editSection, setEditSection] = useState<RaceSectionId | undefined>(undefined);
  const [prevEditParam, setPrevEditParam] = useState<string | null>(null);
  if (editParam !== prevEditParam) {
    setPrevEditParam(editParam);
    // #892: the button that sets this same state is disabled for anyone but
    // the operator, but a `?edit=true` link — Race Control's own "Edit
    // race" button, or a bookmark — reaches this state directly and would
    // otherwise open the form for a role that cannot save it. `isOperator`
    // below is read from `useRole()`, declared further down; this branch
    // still runs after it because the whole component body runs top to
    // bottom on every render before anything is returned.
    if (editParam === 'true' && isOperator) {
      setIsEditingRace(true);
      setEditSection(isRaceSectionId(sectionParam) ? sectionParam : undefined);
    }
  }

  // Stripping the param is a genuine effect — synchronizing the browser's
  // own address bar, not this component's state — so it stays one. Left in
  // place, reloading this tab or coming back to it with the browser's Back
  // button would reopen a modal nobody asked for this time.
  useEffect(() => {
    if (searchParams.get('edit') !== 'true') return;
    setSearchParams(prev => {
      const next = new URLSearchParams(prev);
      next.delete('edit');
      next.delete('section');
      return next;
    }, { replace: true });
  }, [searchParams, setSearchParams]);

  // Roster View State
  const [isGroupedByRacingGroup, setIsGroupedByRacingGroup] = useState(false);
  const [isAddRacerDropdownOpen, setIsAddRacerDropdownOpen] = useState(false);
  const [isMoreMenuOpen, setIsMoreMenuOpen] = useState(false);
  // #1148: under the same 768px width the bottom tab bar itself keys on,
  // the page header repeats the tab bar's own "Roster" label (the race's
  // own name is already shown in the mobile nav's race pill), and the
  // sticky region above the table shrinks to search + the selection bar —
  // the heading, check-in progress and the Add Racer/Scan/overflow toolbar
  // move into one compact, non-sticky row above it instead.
  const mobileChrome = useNarrowViewport(768);
  const [isMoveToRacingGroupOpen, setIsMoveToRacingGroupOpen] = useState(false);
  const [searchTerm, setSearchTerm] = useState('');
  const [sort, setSort] = useState<SortState>(DEFAULT_SORT);

  // Selection State
  const [selectedRacerIds, setSelectedRacerIds] = useState<number[]>([]);

  // Where the checklist's "Select ... to check in" action (#849) scrolls to
  // — the roster's own bulk selection bar, once something is selected, is
  // below the fold on a laptop with a checklist and a settings summary above
  // it.
  const rosterSectionRef = useRef<HTMLDivElement>(null);

  // Handle click outside for dropdowns
  useEffect(() => {
    if (!isAddRacerDropdownOpen && !isMoreMenuOpen && !isMoveToRacingGroupOpen) return;

    const handleClickOutside = (event: MouseEvent) => {
      const target = event.target as Element;
      // Don't close if clicking the dropdown button or content
      if (target.closest('.dropdown') || target.classList.contains('split-btn-arrow')) {
        return;
      }
      setIsAddRacerDropdownOpen(false);
      setIsMoreMenuOpen(false);
      setIsMoveToRacingGroupOpen(false);
    };

    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, [isAddRacerDropdownOpen, isMoreMenuOpen, isMoveToRacingGroupOpen]);


  const refreshData = () => {
    reexecuteRaceDetails({ requestPolicy: 'network-only' });
  };

  const handleUpdateRace = async (formData: RaceFormData) => {
      try {
          const updateInput = formData;
          // Map snake_case to camelCase for GQL input
          const raceInput = {
              name: updateInput.name,
              dateTime: updateInput.date_time,
              location: updateInput.location,
              trackId: updateInput.track_id,
              scoringStrategy: updateInput.scoring_strategy,
              tiebreaker: updateInput.tiebreaker,
              dropWorstRuns: updateInput.drop_worst_runs,
              carNumberingStrategy: updateInput.car_numbering_strategy,
              globalStartNumber: updateInput.global_start_number,
              championshipTrophies: updateInput.championship_trophies,
              weightLimitOz: updateInput.weight_limit_oz ?? undefined,
              // Absent means "leave alone" for every field here, so turning
              // the weight check off has to be said explicitly (#205).
              clearWeightLimit: updateInput.weight_limit_oz == null,
              // The QR code display view's own text (#614). Unlike the
              // weight limit above, an empty string is itself the "no
              // override" value here — RaceForm always carries a string
              // (never null) for these two, so this is always sent, and
              // sending '' is exactly how the backend clears a previously
              // set headline or Wi-Fi note back to the derived default.
              qrHeadline: updateInput.qr_headline ?? '',
              qrWifiNote: updateInput.qr_wifi_note ?? '',
              // `false` is an ordinary value here, not a sentinel needing its
              // own clear flag (#549 stage 4) — it is already what every
              // race had before this setting existed.
              masterRunningOrder: updateInput.master_running_order,
              excludeRoundWinnersFromQualifyingStandings: updateInput.exclude_round_winners_from_qualifying_standings,
              oneTrophyPerRacer: updateInput.one_trophy_per_racer,
              racingGroupSingular: updateInput.racing_group_singular ?? undefined,
              racingGroupPlural: updateInput.racing_group_plural ?? undefined,
              organizationSingular: updateInput.organization_singular ?? undefined,
              organizationPlural: updateInput.organization_plural ?? undefined,
              vehicleSingular: updateInput.vehicle_singular ?? undefined,
              vehiclePlural: updateInput.vehicle_plural ?? undefined,
              vehicleArtworkKey: updateInput.vehicle_artwork_key ?? undefined,
              // Same trap as the weight limit above, for the per-race
              // terminology override (#496 stage 3; #551 adds the vehicle
              // pair): absent means leave alone, so going back to
              // inheriting needs its own flag.
              clearTerminology: updateInput.racing_group_singular == null,
              nameDisplay: updateInput.name_display ?? undefined,
              // Same trap again, for the per-race name-display override
              // (#552): `'FULL'` set explicitly is a real override here,
              // distinct from inheriting, so going back to null needs its
              // own flag too.
              clearNameDisplay: updateInput.name_display == null,
              displayTheme: updateInput.display_theme ?? undefined,
              printablesTheme: updateInput.printables_theme ?? undefined,
              // Same trap again, for the per-race Display/Printables theme
              // override (#1081): `'MATCH_APP'` set explicitly is a real
              // override here, distinct from inheriting, so going back to
              // null needs its own flag too.
              clearDisplayTheme: updateInput.display_theme == null,
              clearPrintablesTheme: updateInput.printables_theme == null,
              isLocked: updateInput.is_locked,
          };
          const result = await updateRaceMutation({ id: parsedRaceId, race: raceInput });
          if (result.error) throw result.error;
          setIsEditingRace(false);
          refreshData();
      } catch (e: unknown) {
          console.error("Failed to update race", e);
          // A rename to a name already in use is the one refusal this can
          // actually reach (#748) — the server names the race, and a
          // generic message gave no clue the fix was a different name.
          showAlert(errorText(e, "Failed to update race details"), "Error");
      }
  };

  const performDeleteRace = async () => {
    try {
        const result = await deleteRaceMutation({ id: parsedRaceId });
        if (result.error) throw result.error;
        // Redirect to home
        window.location.href = '/';
    } catch (e: unknown) {
        console.error("Failed to delete race", e);
        showAlert(errorText(e, "Failed to delete race"), "Error");
    }
  };

  // A locked race stays deletable, but requires typing its exact name first
  // (#585) — the one click that undoes everything, on the race an operator
  // is least likely to be reading every word of a dialog for. An unlocked
  // race keeps the ordinary yes/no confirm.
  const handleDeleteRace = async () => {
    if (race?.is_locked) {
        setShowDeleteLockedModal(true);
        return;
    }

    const confirmed = await showConfirm(
        `Are you sure you want to delete this race?\n\nThis action cannot be undone and will delete all racers, ${groupsLower}, rounds, heats, and results associated with it.`,
        "Delete Race",
        "Delete",
        "danger"
    );

    if (!confirmed) {
        return;
    }

    await performDeleteRace();
  };

  // Racer Actions
  const handleAddRacerClick = () => {
    setEditingRacer(undefined);
    setRacerFormTitle('Add New Racer');
    setRacerFormSubmitLabel('Save Racer');
    setRacerFormCheckInMode(false);
    setShowRacerForm(true);
  };

  // Reached from the row's Check In button (not yet inspected) and from its
  // Checked In / Edit button (already inspected) alike, and from a scan
  // (#848). The dialog used to seed its toggle straight from the racer's
  // stored state either way, so opening it from Check In — the obvious path
  // of type the weight, press Save Check-in — showed the toggle *off*, and an
  // operator who never looked twice at it saved a racer who stayed
  // unchecked. Defaulting it on here is the fix: it matches what pressing
  // Check In already said the operator wants, and the toggle stays reachable
  // so they can still decline a car that fails inspection. An already
  // checked-in racer reached through Checked In / Edit keeps reflecting its
  // real stored state (already true) — nothing about opening an edit implies
  // un-checking anybody.
  const handleCheckInClick = (racer: Racer) => {
      setEditingRacer(racer.car_passed_inspection ? racer : { ...racer, car_passed_inspection: true });
      setRacerFormTitle('Racer Check In');
      setRacerFormSubmitLabel('Save Check-in');
      setRacerFormCheckInMode(true);
      setShowRacerForm(true);
  };

  // The setup checklist's "Check in ..." step (#849): select everyone — this
  // step is only ever the one to act on while nobody at all is checked in —
  // and scroll down to the roster's own bulk Check In control, the route a
  // pack whose den just arrived together actually wants, rather than opening
  // one racer's dialog at a time.
  const handleChecklistCheckIn = () => {
      setSelectedRacerIds(prev => Array.from(new Set([...prev, ...racers.map(r => r.id)])));
      rosterSectionRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  // A scan identifies a racer; from there it is the same check-in the operator
  // would have reached by finding them in the roster.
  const handleScanned = (racerId: number) => {
      const racer = racers.find(r => r.id === racerId);
      if (!racer) return;
      setShowScanner(false);
      handleCheckInClick(racer);
  };

  const [, createRacerMutation] = useMutation<CreateRacerMutation, CreateRacerMutationVariables>(GQL.CREATE_RACER);
  const [, updateRacerMutation] = useMutation<UpdateRacerMutation, UpdateRacerMutationVariables>(GQL.UPDATE_RACER);

  const saveRacer = async (formData: RacerData) => {
      // Map snake_case to camelCase for GQL input. `updateRacer` used to
      // drop an explicit null the same way it dropped an absent field
      // (#747) — a form field left blank could never actually clear a
      // stored value. `null` here, alongside the matching `clear*` flag, is
      // what lets it: harmless on `createRacer`, which reads none of the
      // clear flags and treats a null the same as never having been asked
      // (#789's auto-numbering, say).
      const racerInput = {
          firstName: formData.first_name,
          lastName: formData.last_name,
          carNumber: formData.car_number ?? null,
          racingGroupId: formData.racing_group_id ?? null,
          carName: formData.car_name || null,
          carPassedInspection: formData.car_passed_inspection,
          carWeight: formData.car_weight ?? null,
          racerImageUrl: formData.racer_image_url || null,
          carImageUrl: formData.car_image_url || null,
          // The original and the crop that produced the current image
          // (#1241). Sent whenever the image URL is, because the resolver
          // treats an image URL arriving *without* its pairing as a plain
          // upload and resets the pairing; absent means "leave alone" for
          // these exactly as for every other field here, so a caller that
          // sends neither the image nor its pairing touches none of them.
          racerImageOriginalUrl: formData.racer_image_original_url || null,
          carImageOriginalUrl: formData.car_image_original_url || null,
          racerImageEdit: formData.racer_image_edit || null,
          carImageEdit: formData.car_image_edit || null,
          excludedFromStandings: formData.excluded_from_standings,
          homeUnit: formData.home_unit || null,
          raceId: parsedRaceId,
          clearRacingGroup: formData.racing_group_id == null,
          clearCarNumber: formData.car_number == null,
          clearCarName: !formData.car_name,
          clearCarWeight: formData.car_weight == null,
          clearRacerImage: !formData.racer_image_url,
          clearCarImage: !formData.car_image_url,
          clearHomeUnit: !formData.home_unit,
      };

      if (editingRacer) {
          const result = await updateRacerMutation({ id: editingRacer.id, racer: racerInput });
          if (result.error) throw result.error;
      } else {
          const result = await createRacerMutation({ racer: racerInput });
          if (result.error) throw result.error;
      }
      refreshData();
  };

  const handleRacerFormSubmit = async (formData: RacerData) => {
      try {
          await saveRacer(formData);
          setShowRacerForm(false);
      } catch (e: unknown) {
          console.error("Failed to save", e);
          showAlert(errorText(e, "Failed to save racer"), "Error");
      }
  };

  // "Save and add another" (#202). It rethrows where the ordinary save
  // swallows, because the form only clears itself on success — reporting a
  // failed save as done would throw away what the operator had typed.
  const handleRacerFormSubmitAndContinue = async (formData: RacerData) => {
      try {
          await saveRacer(formData);
      } catch (e: unknown) {
          console.error("Failed to save", e);
          showAlert(errorText(e, "Failed to save racer"), "Error");
          throw e;
      }
  };

  // Selection Handlers
  //
  // Select-all is scoped to the rows the search is currently showing (#769):
  // toggling it never touches a selection made while some other search was
  // active. Selecting adds the visible rows to whatever was already picked
  // (a hidden pick is left standing, not silently dropped); deselecting
  // removes only the visible ones, for the same reason.
  const toggleSelectAll = () => {
    const filteredIds = new Set(filteredRacers.map(r => r.id));
    const everyVisibleSelected =
      filteredRacers.length > 0 && filteredRacers.every(r => selectedRacerIds.includes(r.id));

    if (everyVisibleSelected) {
      setSelectedRacerIds(prev => prev.filter(id => !filteredIds.has(id)));
    } else {
      setSelectedRacerIds(prev => Array.from(new Set([...prev, ...filteredIds])));
    }
  };

  const toggleSelectRacer = (racerId: number) => {
    setSelectedRacerIds(prev =>
      prev.includes(racerId)
        ? prev.filter(id => id !== racerId)
        : [...prev, racerId]
    );
  };

  // Bulk Handlers
  //
  // Every one of these acts on `visibleSelectedRacerIds` — the intersection
  // of the selection with the current search (#769) — never on the raw
  // `selectedRacerIds`, which can hold a racer a search is currently hiding.
  // A hidden tick must never be touched by a click the operator fired at
  // what they could see.
  //
  // The additive ones — auto-number, check in, move to racingGroup — leave the
  // selection standing after they succeed (#420). The desk works a queue:
  // select everyone, auto-number, then check in, and re-ticking select-all
  // between two clicks that both meant "these racers" is the friction the
  // selection bar exists to remove. Clear numbers and delete keep clearing
  // it — both remove data rather than adding to it, so a stale selection
  // there is a chance to repeat a destructive action by mistake rather than
  // a convenience. They only clear the *visible* ids they just acted on,
  // though — a hidden selection they never touched must survive them.
  // #1005: running the mutation is a shared last step; what differs is which
  // ids get sent, decided by the confirm dialogs above it.
  const runAutoNumber = async (ids: number[]) => {
    if (ids.length === 0) return;
    try {
      const result = await bulkAutoNumberMutation({ racerIds: ids });
      if (result.error) throw result.error;
      refreshData();
      // A toast, not the blocking "Bulk Auto-Number Result" modal every
      // other bulk action already avoids (#420's own reasoning) — Auto
      // number is additive and the operator's next click should not have
      // to dismiss anything first.
      showToast(`Auto-numbered ${result.data?.bulkAutoNumber ?? 0} ${vehiclesLower}`, 'success');
    } catch (e) {
      showToast(errorText(e, `Failed to auto-number ${vehiclesLower}`), 'error');
    }
  };

  const handleBulkAutoNumber = async () => {
    // Renumbering inside the selection frees every number already held by a
    // racer in it (.claude/rules/roster.md's #739 rule) — including a
    // checked-in racer's own, whose printed pit pass names the number about
    // to change. Nothing on screen said so before #1005; a checked-in racer
    // in the selection now gets a choice rather than a silent renumber.
    const checkedInSelected = racers.filter(
      (r) => visibleSelectedRacerIds.includes(r.id) && r.car_passed_inspection,
    );

    if (checkedInSelected.length === 0) {
      await runAutoNumber(visibleSelectedRacerIds);
      return;
    }

    const total = visibleSelectedRacerIds.length;
    const othersCount = total - checkedInSelected.length;

    if (othersCount === 0) {
      // Every selected racer is already checked in — there is no "others"
      // option to offer, only whether to proceed at all.
      const confirmed = await showConfirm(
        `All ${total} selected ${total === 1 ? vehicle.toLowerCase() : vehiclesLower} ${total === 1 ? 'is' : 'are'} already checked in. Renumbering ${total === 1 ? 'it' : 'them'} means reprinting ${total === 1 ? 'its' : 'their'} pit pass${total === 1 ? '' : 'es'}.`,
        'Renumber Checked-In Racers?',
        `Renumber all ${total}`,
        'danger',
      );
      if (!confirmed) return;
      await runAutoNumber(visibleSelectedRacerIds);
      return;
    }

    const numberOnlyOthers = await showConfirm(
      `${checkedInSelected.length} of the ${total} selected racers are already checked in. Renumbering them means reprinting their pit passes.\n\nNumber only the ${othersCount} others?`,
      'Auto-Number Racers',
      `Number only the ${othersCount} others`,
      'primary',
    );

    if (numberOnlyOthers) {
      const checkedInIds = new Set(checkedInSelected.map((r) => r.id));
      await runAutoNumber(visibleSelectedRacerIds.filter((id) => !checkedInIds.has(id)));
      return;
    }

    const renumberAll = await showConfirm(
      `Renumber all ${total} racers, including the ${checkedInSelected.length} already checked in?`,
      'Renumber Checked-In Racers?',
      `Renumber all ${total}`,
      'danger',
    );
    if (!renumberAll) return;
    await runAutoNumber(visibleSelectedRacerIds);
  };

  const handleBulkClearNumbers = async () => {
    const count = visibleSelectedRacerIds.length;
    const confirmed = await showConfirm(
      `Clear ${vehicleLower} numbers for ${count} ${count === 1 ? 'racer' : 'racers'}?`,
      "Clear Numbers",
      "Clear",
      "primary"
    );
    if (!confirmed) return;

    try {
      const result = await bulkClearNumbersMutation({ racerIds: visibleSelectedRacerIds });
      if (result.error) throw result.error;
      refreshData();
      setSelectedRacerIds(prev => prev.filter(id => !visibleSelectedRacerIds.includes(id)));
    } catch (e) {
      showAlert(errorText(e, "Failed to clear racer numbers"), "Error");
    }
  };

  const handleBulkCheckIn = async () => {
    const confirmed = await showConfirm(
      `Mark ${visibleSelectedRacerIds.length} racers as passed inspection and checked-in?`,
      "Bulk Check-In",
      "Check In",
      "primary"
    );
    if (!confirmed) return;

    try {
      const result = await bulkCheckInMutation({ racerIds: visibleSelectedRacerIds, passedInspection: true });
      if (result.error) throw result.error;
      refreshData();
      setIsMoreMenuOpen(false);
    } catch (e) {
      showAlert(errorText(e, "Failed to bulk check-in racers"), "Error");
    }
  };

  const handleBulkSetExcludedFromStandings = async () => {
    const confirmed = await showConfirm(
      `Mark ${visibleSelectedRacerIds.length} racers as racing but not ranked? They will still race, and be shown on the audience displays — just left out of the standings, advancement and awards.`,
      "Racing, Not Ranked",
      "Mark",
      "primary"
    );
    if (!confirmed) return;

    try {
      const result = await bulkSetExcludedFromStandingsMutation({ racerIds: visibleSelectedRacerIds, excluded: true });
      if (result.error) throw result.error;
      refreshData();
      setIsMoreMenuOpen(false);
    } catch (e) {
      showAlert(errorText(e, "Failed to update racers"), "Error");
    }
  };

  const handleBulkMoveToRacingGroup = async (racingGroupId: number | null) => {
    try {
      const result = await bulkMoveToRacingGroupMutation({ racerIds: visibleSelectedRacerIds, racingGroupId });
      if (result.error) throw result.error;
      refreshData();
      setIsMoveToRacingGroupOpen(false);
      setIsMoreMenuOpen(false);
    } catch (e) {
      showAlert(errorText(e, `Failed to move racers to ${groupLower}`), "Error");
    }
  };

  const handleBulkDelete = async () => {
    const scheduledSelected = visibleSelectedRacerIds.filter(id => scheduledRacerIds.includes(id));

    let message = `Are you sure you want to delete ${visibleSelectedRacerIds.length} racers? This action cannot be undone.`;
    if (scheduledSelected.length > 0) {
      message += "\n\nWARNING: Some selected racers are scheduled in heats. Unstarted rounds will be rebuilt, and started heats will have empty lanes.";
    }

    const confirmed = await showConfirm(
      message,
      "Delete Racers",
      "Delete",
      "danger"
    );
    if (!confirmed) return;

    try {
      const result = await bulkDeleteRacersMutation({ racerIds: visibleSelectedRacerIds });
      if (result.error) throw result.error;
      refreshData();
      setSelectedRacerIds(prev => prev.filter(id => !visibleSelectedRacerIds.includes(id)));
    } catch (e) {
      showAlert(errorText(e, "Failed to delete racers"), "Error");
    }
  };

  // Sorted as well as filtered (#203). The API returns insertion order, which
  // is arbitrary to everyone except whoever typed it in; both the table and the
  // mobile cards read this, so there is one order rather than two.
  const filteredRacers = sortRacers(
    racers.filter(racer => {
        const searchLower = searchTerm.toLowerCase();
        const racingGroupName = racingGroups.find(d => d.id === racer.racing_group_id)?.name || '';

        return (
            (racer.first_name || '').toLowerCase().includes(searchLower) ||
            (racer.last_name || '').toLowerCase().includes(searchLower) ||
            (racer.car_number || '').toString().includes(searchLower) ||
            racingGroupName.toLowerCase().includes(searchLower) ||
            (racer.home_unit || '').toLowerCase().includes(searchLower)
        );
    }),
    racingGroups,
    sort,
  );

  // Whether the column/row line for a racer's home unit renders at all
  // (#1076, stage 1) — nobody has one at an ordinary single-pack race, and
  // an empty column would be visible chrome (and docs-screenshot drift)
  // for nothing. Read off the *unfiltered* roster so the column does not
  // pop in and out as a search narrows the visible rows.
  const anyHomeUnit = racers.some(r => r.home_unit);
  const rosterColumnCount = anyHomeUnit ? 8 : 7;

  // #769: the selection can hold a racer the current search has hidden.
  // Everything that counts, displays, or acts on "the selection" reads this
  // instead of `selectedRacerIds` directly — the raw state still remembers a
  // hidden pick (so clearing the search reveals it ticked again), but
  // nothing visible ever claims to include, or acts on, a row it cannot show.
  // A plain derived value rather than a `useMemo`, matching `filteredRacers`
  // itself just above (also plain) — `filteredRacers` is rebuilt every
  // render regardless, so memoizing only this one small filter over it
  // bought nothing, and having it in the source is what tripped the React
  // Compiler's `preserve-manual-memoization` check the moment this value
  // was read from a callback handed to a list of buttons below (Move to
  // {group}): it could not reconcile that manual `useMemo` against its own
  // inference once this value was reachable from there too.
  const visibleSelectedRacerIds = selectedRacerIds.filter(id => filteredRacers.some(r => r.id === id));

  const toggleSort = (key: SortKey) => setSort(current => nextSortState(current, key));

  // The grouped view, shared between the desktop table and the mobile cards
  // (#437) — both used to build this bucketing and sorting themselves, with
  // no test of either copy. A plain value rather than `useMemo` for the same
  // reason as `visibleSelectedRacerIds` above: `filteredRacers` is already
  // rebuilt every render, so this bought no real memoization, and keeping it
  // as manual memoization the React Compiler must "preserve" is what broke
  // once `handleBulkMoveToRacingGroup` (below) also read `filteredRacers`
  // from inside a list of buttons.
  const groupedRacers = groupRacersByRacingGroup(filteredRacers, racingGroups, group);

  const renderRacerCard = (racer: Racer) => {
    const racingGroup = racingGroups.find(d => d.id === racer.racing_group_id);
    const isSelected = selectedRacerIds.includes(racer.id);

    // #1148: one row per racer — a 40px avatar, name/number/group on a
    // single line, a status pill and the selection checkbox, ~64px tall
    // rather than the ~235px stacked card this replaces (avatar, a "DEN"
    // row, a full-width status button each on their own line — 1.5 racers
    // per screen). The `<label>` wiring from #1168 still makes the whole
    // row the tap target for selection; the status pill is a real,
    // separately-clickable `<button>` (Check In, or Checked In to reopen
    // for editing) rather than a decorative badge, so it needs to sit
    // outside that label's own toggle behaviour — clicking a labelable
    // element like a nested `<button>` does not forward the click to the
    // label's own control (the browser's own label-activation rule), so
    // no `stopPropagation` dance is needed to keep the two independent.
    return (
      <div key={racer.id} className="racer-card" style={{
          backgroundColor: isSelected ? 'var(--surface-hover-color)' : 'var(--surface-color)',
          borderColor: isSelected ? 'var(--selection-accent-color)' : 'var(--divider-color)'
      }}>
          {/* `htmlFor` is load-bearing, not decoration: a `<label>` with no
              `for` implicitly associates with its *first* labelable
              descendant in DOM order, and the status `<button>` below is
              labelable too — without an explicit `for` pointing past it at
              the checkbox, tapping the name forwarded to the button
              instead (opening Check In) and the checkbox never toggled. */}
          <label className="racer-card-header" htmlFor={`racer-row-select-${racer.id}`}>
              <RacerAvatar
                  racer={racer}
                  size="40px"
                  className="racer-card-photo"
              />
              <div className="racer-card-name-group">
                  <span className="racer-card-name">
                      {racer.first_name} {racer.last_name}
                      <span className="racer-card-meta">
                          {' '}· #{racer.car_number || '—'}
                          {racer.racing_group_id && (
                              <>
                                  {' '}·{' '}
                                  <span style={{ color: racingGroup?.color || 'inherit' }}>
                                      {racingGroup?.name || group}
                                  </span>
                              </>
                          )}
                          {racer.home_unit && <>{' '}· {racer.home_unit}</>}
                      </span>
                  </span>
              </div>

              {/* Compact badges — most rows render neither (both return
                  `null`), so this rarely costs any of the row's height
                  budget. */}
              <NoHeatsBadge
                  racer={{ id: racer.id, carPassedInspection: racer.car_passed_inspection }}
                  scheduledRacerIds={scheduledRacerIds}
                  anyHeatsScheduled={anyHeatsScheduled}
              />
              <ExcludedFromStandingsBadge
                  racer={{ id: racer.id, excludedFromStandings: racer.excluded_from_standings }}
              />

              <button
                  type="button"
                  onClick={(e) => { e.preventDefault(); handleCheckInClick(racer); }}
                  className="racer-card-status-pill"
                  disabled={checkinDisabled}
                  title={checkinTitle}
                  data-checked-in={racer.car_passed_inspection}
              >
                  {racer.car_passed_inspection ? (
                      <><Icon path={mdiCheckDecagram} size={0.65} /> Checked In</>
                  ) : (
                      'Check In'
                  )}
              </button>

              <input
                  id={`racer-row-select-${racer.id}`}
                  type="checkbox"
                  checked={isSelected}
                  onChange={() => toggleSelectRacer(racer.id)}
                  className="racer-card-checkbox"
              />
          </label>
      </div>
    );
  };

  if (loading && !race) return <p>Loading...</p>;

  if (error && !race) {
    return (
      <QueryError
        error={error}
        fallback="The race details could not be loaded."
        onRetry={() => reexecuteRaceDetails({ requestPolicy: 'network-only' })}
      />
    );
  }

  // Shared between the desktop sticky region (unchanged) and the narrow
  // one below, which keeps only this and the search box sticky (#1148) —
  // defined once so the two layouts cannot drift on what a bulk action
  // actually does.
  const selectionBarBlock = visibleSelectedRacerIds.length > 0 && (
      <div
          data-testid="roster-selection-bar"
          style={{
              display: 'flex',
              alignItems: 'center',
              gap: '8px',
              flexWrap: 'wrap',
              marginTop: '0.75rem',
              padding: '8px 12px',
              borderRadius: '8px',
              background: 'var(--info-highlight-bg-color)',
              border: '1px solid var(--info-highlight-border-color)'
          }}
      >
          <strong style={{ fontSize: '0.85rem', color: 'var(--scouting-blue)', whiteSpace: 'nowrap' }}>
              {visibleSelectedRacerIds.length} selected
          </strong>
          <button
              className="secondary-btn"
              onClick={handleBulkCheckIn}
              disabled={checkinDisabled}
              title={checkinTitle}
              style={{ display: 'flex', alignItems: 'center', gap: '4px', padding: '4px 10px', fontSize: '0.8rem', height: '28px' }}
              data-testid="bulk-check-in-btn"
          >
              <Icon path={mdiCheckDecagram} size={0.6} /> Check In
          </button>
          <button
              className="secondary-btn"
              onClick={handleBulkSetExcludedFromStandings}
              disabled={checkinDisabled}
              style={{ display: 'flex', alignItems: 'center', gap: '4px', padding: '4px 10px', fontSize: '0.8rem', height: '28px' }}
              data-testid="bulk-excluded-from-standings-btn"
              title={
                  checkinTitle ||
                  'Still races and shows on the audience displays — just left out of the standings, advancement and awards'
              }
          >
              <Icon path={mdiTrophyBroken} size={0.6} /> Racing, not ranked
          </button>
          <button
              className="secondary-btn"
              onClick={handleBulkAutoNumber}
              disabled={checkinDisabled}
              title={checkinTitle}
              style={{ display: 'flex', alignItems: 'center', gap: '4px', padding: '4px 10px', fontSize: '0.8rem', height: '28px' }}
              data-testid="bulk-auto-number-btn"
          >
              <Icon path={mdiNumeric} size={0.6} /> Auto number
          </button>
          <button
              className="secondary-btn"
              onClick={handleBulkClearNumbers}
              disabled={checkinDisabled}
              title={checkinTitle}
              style={{ display: 'flex', alignItems: 'center', gap: '4px', padding: '4px 10px', fontSize: '0.8rem', height: '28px' }}
              data-testid="bulk-clear-numbers-btn"
          >
              <Icon path={mdiPlus} size={0.6} style={{ transform: 'rotate(45deg)' }} /> Clear numbers
          </button>

          {/* Still a menu, because a pack has six racingGroups and they will not
              fit on the bar. It opens downward now rather than flying out
              sideways, so there is no space left to measure — the
              hover-and-flip machinery went with it. */}
          <div className="dropdown" style={{ position: 'relative' }}>
              <button
                  className="secondary-btn"
                  onClick={() => setIsMoveToRacingGroupOpen(!isMoveToRacingGroupOpen)}
                  disabled={checkinDisabled}
                  title={checkinTitle}
                  style={{ display: 'flex', alignItems: 'center', gap: '4px', padding: '4px 10px', fontSize: '0.8rem', height: '28px' }}
                  data-testid="bulk-move-to-racing-group-expand-btn"
                  aria-expanded={isMoveToRacingGroupOpen}
              >
                  <Icon path={mdiAccountGroup} size={0.6} /> Move to {group}
                  <Icon path={mdiChevronDown} size={0.5} />
              </button>
              {isMoveToRacingGroupOpen && (
                  <div className="dropdown-content" style={{ display: 'block', minWidth: '170px' }}>
                      {racingGroups.map(racingGroup => (
                          <button
                              key={racingGroup.id}
                              onClick={() => handleBulkMoveToRacingGroup(racingGroup.id)}
                              style={{ display: 'flex', alignItems: 'center', gap: '8px' }}
                              data-testid={`bulk-move-to-racing-group-${racingGroup.id}`}
                          >
                              <span style={{ width: '8px', height: '8px', borderRadius: '50%', backgroundColor: racingGroup.color }}></span>
                              {racingGroup.name}
                          </button>
                      ))}
                      <button onClick={() => handleBulkMoveToRacingGroup(null)} data-testid="bulk-move-to-unassigned">Unassigned</button>
                  </div>
              )}
          </div>

          <button
              className="secondary-btn"
              onClick={handleBulkDelete}
              disabled={checkinDisabled}
              title={checkinTitle}
              style={{ display: 'flex', alignItems: 'center', gap: '4px', padding: '4px 10px', fontSize: '0.8rem', height: '28px', color: 'var(--error)' }}
              data-testid="bulk-delete-btn"
          >
              Delete
          </button>

          <button
              className="secondary-btn"
              onClick={() => setSelectedRacerIds([])}
              style={{ marginLeft: 'auto', background: 'transparent', padding: '4px 8px', height: '28px' }}
              aria-label="Clear selection"
              data-testid="clear-selection"
          >
              <Icon path={mdiClose} size={0.7} />
          </button>
      </div>
  );

  return (
    <div className="container" style={{ padding: mobileChrome ? '0.5rem 0.75rem' : '2rem' }}>
      {/* The page header (#949). It replaces the old "Race Settings" card —
          a heading, an Edit Details button, and a four-cell grid read once
          while setting the race up and never again — which, together with
          the checklist below, used to push the roster table about 660px
          down an 800px screen. The grid becomes one muted line under the
          race's own name, with the edit button beside it; "Edit race"
          matches the word Home's row menu and Race Control's own button
          already use (#589), ahead of #947's rename of this button
          specifically. */}
      <div style={{ marginBottom: mobileChrome ? 0 : '1rem' }}>
          {/* #1296/#1297: the heading — title (the race's own name, #949),
              the Locked badge and the docs link — is `RaceViewHeading`'s own
              job now, including hiding itself under 768px; the summary line
              under it, which exists to explain the heading's own settings
              grid it replaced (#949), still drops separately, since it is
              not part of the heading row. "Edit race" moves into the roster
              toolbar's own ⋯ overflow below on a phone instead of standing
              alone here — `docsInOverflow` is what keeps the component from
              also drawing a second `?` icon there, since "Roster guide"
              already lives in that menu. The locked notice below stays
              regardless of width — it is safety information, not
              orientation chrome. */}
          <RaceViewHeading
              title={race?.name}
              locked={!!race?.is_locked}
              docsKey="roster"
              docsInOverflow
              testId="roster-heading"
              // On a phone, "Edit race" lives in the roster toolbar's own
              // `roster-more-menu` overflow (below) instead — a standalone
              // pill here would be a second copy of the identical control.
              actions={
                  mobileChrome ? undefined : (
                      <EditRaceButton
                          onClick={() => setIsEditingRace(true)}
                          disabled={!isOperator}
                          title={operatorRoleTitle}
                          data-testid="edit-race-btn"
                      />
                  )
              }
          />
          {!mobileChrome && (
              <p data-testid="race-summary-line" style={{ margin: '0.35rem 0 0', color: 'var(--text-muted-color)', fontSize: '0.9rem' }}>
                  {raceSummaryLine(
                      {
                          scoring_strategy: race?.scoring_strategy,
                          car_numbering_strategy: race?.car_numbering_strategy,
                          championship_trophies: race?.championship_trophies,
                          track_name: Array.isArray(tracks) ? tracks.find(t => t.id === race?.track_id)?.name : undefined,
                      },
                      group,
                  )}
              </p>
          )}
          {race?.is_locked && (
              <p
                  data-testid="race-locked-notice"
                  style={{
                      background: 'var(--warning-bg-color)',
                      color: 'var(--warning-strong-color)',
                      border: '1px solid var(--warning-strong-border-color)',
                      borderRadius: '8px',
                      padding: '8px 12px',
                      margin: '0.75rem 0 0',
                      fontSize: '0.85rem',
                  }}
              >
                  {RACE_LOCKED_MESSAGE}
              </p>
          )}
      </div>

      {/* What to do next, while anything is still outstanding (#199). It
          removes itself once the race is set up, and collapses to one line
          once check-in starts (#949) — the two optional steps most packs
          never tick off, Set up awards and Print anything you need, would
          otherwise sit atop the roster for the rest of the day. */}
      {/* #1148: `SetupChecklist` carries its own fixed bottom margin (2rem
          open, 1rem collapsed) with no prop to shrink it — this wrapper's
          negative margin claws back some of that on a phone, where every
          pixel before the check-in queue counts. A small overlap while the
          checklist is open by hand is a cosmetic cost, not a functional
          one — nothing here is a tap target. */}
      <div style={{ marginBottom: mobileChrome ? '-12px' : 0 }}>
        <SetupChecklist
            progress={setupProgress}
            onAction={{
                racingGroups: () => setShowRacingGroupManager(true),
                racers: handleAddRacerClick,
                checkin: handleChecklistCheckIn,
                schedule: () => navigate(`/race/${parsedRaceId}/control`),
                awards: () => navigate(`/race/${parsedRaceId}/awards`),
                // The hub (#957) rather than the roster's own picker, with pit
                // passes preselected — this step exists for check-in, and
                // pit passes are the document that step is about.
                printables: () => navigate(`/race/${parsedRaceId}/print?kind=pit-pass`),
            }}
        />
      </div>

      {/* Edit Race Modal */}
      {/* Wider than the default: the edit form is sectioned (#587), with a
          nav column beside the fields, and at 500px the two would fight for
          the width. The create form on Home stays at the default — it has
          no nav, so nothing there needs the room. */}
      <Modal
          isOpen={isEditingRace}
          onClose={() => setIsEditingRace(false)}
          title="Edit Race Details"
          maxWidth="800px"
      >
          {race && (
            <RaceForm
                initialData={race}
                initialSection={editSection}
                onSubmit={handleUpdateRace}
                onCancel={() => setIsEditingRace(false)}
                onDelete={handleDeleteRace}
                submitLabel="Save Changes"
                isEditing
            />
          )}
      </Modal>

      {race && (
        <DeleteLockedRaceModal
            isOpen={showDeleteLockedModal}
            raceName={race.name}
            onCancel={() => setShowDeleteLockedModal(false)}
            onConfirm={async () => {
                setShowDeleteLockedModal(false);
                await performDeleteRace();
            }}
        />
      )}

      {/* Roster Section

          Three controls on the first row rather than six. Manage racingGroups, photos
          and print are things an operator does once before an event, so they
          sit behind the overflow; add and scan are the two reached for over and
          over. Bulk Actions is gone entirely — it was a button that spent most
          of the day disabled, which is space spent saying "not yet". What it
          held is now a selection bar that exists only when something is
          selected. */}
      {/* `data-testid="roster-section"` wraps the toolbar/header through the
          table and the mobile cards — added for `screenshot-district-derby
          .spec.ts`'s `02-roster-home-pack.png` (#1279), which needs both the
          sticky `roster-header` *and* the table it sits above in one crop.
          Scoping to the table div alone (`desktop-only-table`, formerly
          `data-testid="roster-table"`, now unused and removed) put
          `screenshotLocator`'s scroll-into-view under the sticky header
          rather than above it — `roster-header` is a sibling of the table,
          not an ancestor, so it stayed pinned over the top of the capture
          and hid the roster's actual first row. A plain, unstyled wrapper
          (no `overflow`/`transform`) does not change `roster-header`'s own
          sticky positioning, which is relative to its nearest scrolling
          ancestor — the page, unaffected by an inert parent div — not to
          this wrapper. */}
      <div data-testid="roster-section">
      {mobileChrome && (
        <>
          {/* #1148: a compact, non-sticky utility row replaces the heading,
              check-in progress and full toolbar under 768px — every action
              they held (Populate/Import, Manage {groups}, Upload Photos,
              Print…, Group by {group}, and now Edit race) collapses into
              this one overflow, so the sticky region below shrinks to
              search plus the selection bar. */}
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px', marginBottom: '0.35rem' }}>
            <CheckInProgress
                checkedIn={racers.filter(r => r.car_passed_inspection).length}
                registered={racers.length}
            />
            <div style={{ display: 'flex', alignItems: 'center', gap: '6px', marginLeft: 'auto' }}>
              <button
                  className="secondary-btn"
                  onClick={handleAddRacerClick}
                  disabled={checkinDisabled}
                  title={checkinTitle || 'Add Racer'}
                  aria-label="Add Racer"
                  style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', width: '32px', height: '32px', padding: 0 }}
              >
                  <Icon path={mdiPlus} size={0.8} />
              </button>
              <button
                  className="secondary-btn"
                  onClick={() => setShowScanner(true)}
                  disabled={checkinDisabled}
                  title={checkinTitle || 'Scan'}
                  aria-label="Scan"
                  style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', width: '32px', height: '32px', padding: 0 }}
              >
                  <Icon path={mdiQrcodeScan} size={0.8} />
              </button>
              <div className="dropdown" style={{ position: 'relative' }}>
                <button
                    className="secondary-btn"
                    onClick={() => setIsMoreMenuOpen(o => !o)}
                    aria-label="More roster actions"
                    aria-expanded={isMoreMenuOpen}
                    data-testid="roster-more-menu"
                    style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', width: '32px', height: '32px', padding: 0 }}
                >
                    <Icon path={mdiDotsHorizontal} size={0.8} />
                </button>
                {isMoreMenuOpen && (
                    <div className="dropdown-content" style={{ display: 'block', right: 0, left: 'auto', minWidth: '210px' }}>
                        <button
                            onClick={() => { setShowPopulateModal(true); setIsMoreMenuOpen(false); }}
                            disabled={!isOperator}
                            title={operatorRoleTitle || 'Add Sample Racers'}
                            style={{ display: 'flex', alignItems: 'center', gap: '8px' }}
                        >
                            <Icon path={mdiLightningBolt} size={0.7} color="var(--cub-scouting-gold)" /> Add Sample Racers
                        </button>
                        <button
                            onClick={() => { setShowImportModal(true); setIsMoreMenuOpen(false); }}
                            disabled={!canCheckIn}
                            title={checkinRoleTitle}
                            style={{ display: 'flex', alignItems: 'center', gap: '8px' }}
                        >
                            <Icon path={mdiFileUpload} size={0.7} /> Import from CSV
                        </button>
                        <button
                            onClick={() => { setShowOtherImportModal(true); setIsMoreMenuOpen(false); }}
                            disabled={!canCheckIn}
                            title={checkinRoleTitle}
                            style={{ display: 'flex', alignItems: 'center', gap: '8px' }}
                        >
                            <Icon path={mdiDatabaseImport} size={0.7} /> {IMPORT_OTHER_SOFTWARE_LABEL}
                        </button>
                        <button
                            onClick={() => { setShowRacingGroupManager(true); setIsMoreMenuOpen(false); }}
                            disabled={operatorDisabled}
                            title={operatorTitle}
                            style={{ display: 'flex', alignItems: 'center', gap: '8px' }}
                        >
                            <Icon path={mdiAccountGroup} size={0.7} /> Manage {groups}
                        </button>
                        <button
                            onClick={() => { setShowBulkPhotoUpload(true); setIsMoreMenuOpen(false); }}
                            disabled={uploadPhotosDisabled}
                            title={uploadPhotosTitle}
                            style={{ display: 'flex', alignItems: 'center', gap: '8px' }}
                        >
                            <Icon path={mdiCamera} size={0.7} /> Upload Photos
                        </button>
                        <button
                            onClick={() => {
                                setIsMoreMenuOpen(false);
                                navigate(
                                    visibleSelectedRacerIds.length > 0
                                        ? `/race/${parsedRaceId}/print?racers=${visibleSelectedRacerIds.join(',')}`
                                        : `/race/${parsedRaceId}/print`
                                );
                            }}
                            style={{ display: 'flex', alignItems: 'center', gap: '8px' }}
                        >
                            <Icon path={mdiPrinter} size={0.7} /> Print…
                            {visibleSelectedRacerIds.length > 0 && ` (${visibleSelectedRacerIds.length})`}
                        </button>
                        <label style={{ display: 'flex', alignItems: 'center', gap: '8px', padding: '12px 16px', cursor: 'pointer' }}>
                            <input
                                type="checkbox"
                                checked={isGroupedByRacingGroup}
                                onChange={e => setIsGroupedByRacingGroup(e.target.checked)}
                            />
                            Group by {group}
                        </label>
                        {/* Moved here from a standalone header pill (#949, #589)
                            — there is no room left for it beside the search box
                            at phone width, and it still opens the identical
                            `?edit=true` modal on this same page. */}
                        <button
                            onClick={() => { setIsMoreMenuOpen(false); setIsEditingRace(true); }}
                            disabled={!isOperator}
                            title={operatorRoleTitle}
                            data-testid="edit-race-btn"
                            style={{ display: 'flex', alignItems: 'center', gap: '8px' }}
                        >
                            <Icon path={mdiPencil} size={0.7} /> Edit race
                        </button>
                        <DocsLink docsKey="roster" label="Roster guide" />
                    </div>
                )}
              </div>
            </div>
          </div>

          {/* Sticky region shrinks to search + the selection bar (#1148). */}
          <div
            ref={rosterSectionRef}
            className="roster-header"
            style={{
              position: 'sticky',
              top: 0,
              zIndex: 10,
              background: 'var(--background-color)',
              marginBottom: '6px',
              borderBottom: '1px solid var(--divider-color)',
              paddingBottom: '5px',
            }}
          >
            <div className="search-container" style={{ display: 'flex', alignItems: 'center', position: 'relative' }}>
                <Icon path={mdiMagnify} size={0.7} style={{ position: 'absolute', left: '10px', color: 'var(--text-faint-color)' }} />
                <input
                    type="text"
                    placeholder="Search racers..."
                    value={searchTerm}
                    onChange={(e) => setSearchTerm(e.target.value)}
                    style={{
                        padding: '5px 12px 5px 30px',
                        borderRadius: '20px',
                        border: '1px solid var(--border-color)',
                        fontSize: '0.85rem',
                        width: '100%',
                        height: '32px'
                    }}
                />
            </div>
            {selectionBarBlock}
          </div>
        </>
      )}

      {/* Sticky under the nav while the table scrolls (#949). The nav itself
          is `position: relative`, so it scrolls away with the rest of the
          page and this catches at the top of the viewport in its place —
          the search box a desk working a long roster from a tablet needs
          reachable without scrolling back up past every row it has already
          searched past. An opaque background is load-bearing: without it,
          rows scrolling underneath would show through the gaps between
          this row's own controls. The selection bar (#420) lives inside
          this same element, so it is carried along with it rather than
          left behind under the fold when a bulk action's controls appear. */}
      {!mobileChrome && (
      <div
        ref={rosterSectionRef}
        className="roster-header"
        style={{
          position: 'sticky',
          top: 0,
          zIndex: 10,
          background: 'var(--background-color)',
          marginBottom: '1rem',
          borderBottom: '1px solid var(--divider-color)',
          paddingBottom: '0.75rem',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
            <h2 style={{ margin: 0, fontSize: '1.4rem' }}>
                Racer Roster{' '}
                <span style={{ fontSize: '0.9rem', fontWeight: 'normal', color: 'var(--text-muted-color)', marginLeft: '8px' }}>
                    {/* #1008: a search filter used to shrink this count with
                        no explanation, while the checked-in progress beside
                        it (from the *unfiltered* roster) kept its own total —
                        two numbers that looked like they disagreed about how
                        many racers there are. Naming both when filtered says
                        what changed; the plain total returns once the search
                        clears. */}
                    ({racers.length === filteredRacers.length
                        ? racers.length
                        : `${filteredRacers.length} of ${racers.length} shown`})
                </span>
            </h2>

            {/* How far check-in has got (#204). It lives here rather than only
                on Home, because this is the page the question gets asked on. */}
            {/* Counted from the racers the page already holds rather than
                read off `race.checkedInCount`. A check-in on another device
                arrives as a RACER event carrying that racer, which graphcache
                merges — so a derived count updates live, where the scalar on
                Race has nothing to recompute it and sits stale until a
                refetch. Same reasoning as #12. */}
            <CheckInProgress
                checkedIn={racers.filter(r => r.car_passed_inspection).length}
                registered={racers.length}
            />

            <div className="roster-controls" style={{ display: 'flex', gap: '8px', alignItems: 'center', marginLeft: 'auto' }}>
                <div className="dropdown" style={{ position: 'relative' }}>
                    <div className="split-btn-container">
                        <button
                            className="secondary-btn split-btn-main"
                            onClick={handleAddRacerClick}
                            disabled={checkinDisabled}
                            title={checkinTitle}
                            style={{ backgroundColor: 'var(--scouting-blue)', color: 'var(--on-primary-color)', display: 'flex', alignItems: 'center', gap: '4px', padding: '6px 12px', fontSize: '0.85rem', height: '32px', whiteSpace: 'nowrap' }}
                        >
                            <Icon path={mdiPlus} size={0.7} /> Add Racer
                        </button>
                        <button
                            className="secondary-btn split-btn-arrow"
                            style={{ backgroundColor: 'var(--scouting-blue)', color: 'var(--on-primary-color)', padding: '6px 8px', height: '32px' }}
                            onClick={(e) => {
                                e.stopPropagation();
                                setIsAddRacerDropdownOpen(!isAddRacerDropdownOpen);
                            }}
                            disabled={checkinDisabled}
                            title={checkinTitle}
                            aria-label="More ways to add racers"
                        >
                            <Icon path={mdiChevronDown} size={0.7} />
                        </button>
                    </div>
                    {isAddRacerDropdownOpen && (
                        <div
                            className="dropdown-content"
                            style={{ display: 'block' }}
                            onClick={(e) => e.stopPropagation()}
                        >
                            {/* populateRace is operator-only (it also seeds a
                                schedule and, until now, was one confirm click
                                away for the desk) — gated on role alone, not
                                the combined check-in title, since a check-in
                                device reaching this menu at all means the
                                race is not locked. */}
                            <button
                                onClick={() => {
                                    setShowPopulateModal(true);
                                    setIsAddRacerDropdownOpen(false);
                                }}
                                disabled={!isOperator}
                                title={operatorRoleTitle || 'Add Sample Racers'}
                                style={{ display: 'flex', alignItems: 'center', gap: '8px' }}
                            >
                                <Icon path={mdiLightningBolt} size={0.7} color="var(--cub-scouting-gold)" /> Add Sample Racers
                            </button>
                            <button
                                onClick={() => {
                                    setShowImportModal(true);
                                    setIsAddRacerDropdownOpen(false);
                                }}
                                disabled={!canCheckIn}
                                title={checkinRoleTitle}
                                style={{ display: 'flex', alignItems: 'center', gap: '8px' }}
                            >
                                <Icon path={mdiFileUpload} size={0.7} /> Import from CSV
                            </button>
                            <button
                                onClick={() => {
                                    setShowOtherImportModal(true);
                                    setIsAddRacerDropdownOpen(false);
                                }}
                                disabled={!canCheckIn}
                                title={checkinRoleTitle}
                                style={{ display: 'flex', alignItems: 'center', gap: '8px' }}
                            >
                                <Icon path={mdiDatabaseImport} size={0.7} /> {IMPORT_OTHER_SOFTWARE_LABEL}
                            </button>
                        </div>
                    )}
                </div>

                <button
                    className="secondary-btn"
                    onClick={() => setShowScanner(true)}
                    disabled={checkinDisabled}
                    title={checkinTitle}
                    style={{ display: 'flex', alignItems: 'center', gap: '4px', padding: '6px 12px', fontSize: '0.85rem', height: '32px', whiteSpace: 'nowrap' }}
                >
                    <Icon path={mdiQrcodeScan} size={0.7} /> Scan
                </button>

                <div className="dropdown" style={{ position: 'relative' }}>
                    <button
                        className="secondary-btn"
                        onClick={() => setIsMoreMenuOpen(!isMoreMenuOpen)}
                        style={{ display: 'flex', alignItems: 'center', padding: '6px 10px', fontSize: '0.85rem', height: '32px' }}
                        aria-label="More roster actions"
                        aria-expanded={isMoreMenuOpen}
                        data-testid="roster-more-menu"
                    >
                        <Icon path={mdiDotsHorizontal} size={0.8} />
                    </button>
                    {isMoreMenuOpen && (
                        <div className="dropdown-content" style={{ display: 'block', right: 0, left: 'auto', minWidth: '190px' }}>
                            <button
                                onClick={() => { setShowRacingGroupManager(true); setIsMoreMenuOpen(false); }}
                                disabled={operatorDisabled}
                                title={operatorTitle}
                                style={{ display: 'flex', alignItems: 'center', gap: '8px' }}
                            >
                                <Icon path={mdiAccountGroup} size={0.7} /> Manage {groups}
                            </button>
                            <button
                                onClick={() => { setShowBulkPhotoUpload(true); setIsMoreMenuOpen(false); }}
                                disabled={uploadPhotosDisabled}
                                title={uploadPhotosTitle}
                                style={{ display: 'flex', alignItems: 'center', gap: '8px' }}
                            >
                                <Icon path={mdiCamera} size={0.7} /> Upload Photos
                            </button>
                            {/* The selection carries over, but an empty one is
                                not an empty print run — the print page reads it
                                as the whole roster, which is what "print the pit
                                passes" means the morning of a race. Scoped to
                                the visible selection (#769): a racer a search
                                is hiding right now was not deliberately
                                pointed at by this click. */}
                            <button
                                onClick={() => {
                                    setIsMoreMenuOpen(false);
                                    navigate(
                                        visibleSelectedRacerIds.length > 0
                                            ? `/race/${parsedRaceId}/print?racers=${visibleSelectedRacerIds.join(',')}`
                                            : `/race/${parsedRaceId}/print`
                                    );
                                }}
                                style={{ display: 'flex', alignItems: 'center', gap: '8px' }}
                            >
                                <Icon path={mdiPrinter} size={0.7} /> Print…
                                {visibleSelectedRacerIds.length > 0 && ` (${visibleSelectedRacerIds.length})`}
                            </button>
                        </div>
                    )}
                </div>
            </div>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '12px', flexWrap: 'wrap', marginTop: '0.75rem' }}>
            <div className="search-container" style={{ display: 'flex', alignItems: 'center', position: 'relative', flex: '1 1 200px', maxWidth: '340px' }}>
                <Icon path={mdiMagnify} size={0.7} style={{ position: 'absolute', left: '10px', color: 'var(--text-faint-color)' }} />
                <input
                    type="text"
                    placeholder="Search racers..."
                    value={searchTerm}
                    onChange={(e) => setSearchTerm(e.target.value)}
                    style={{
                        padding: '6px 12px 6px 30px',
                        borderRadius: '20px',
                        border: '1px solid var(--border-color)',
                        fontSize: '0.85rem',
                        width: '100%',
                        height: '32px'
                    }}
                />
            </div>

            <label style={{ display: 'flex', alignItems: 'center', gap: '8px', cursor: 'pointer' }}>
                <span style={{ fontSize: '0.8rem', color: 'var(--text-muted-color)', fontWeight: 500, whiteSpace: 'nowrap' }}>Group by {group}</span>
                <span className="toggle-switch small">
                    <input
                        type="checkbox"
                        checked={isGroupedByRacingGroup}
                        onChange={e => setIsGroupedByRacingGroup(e.target.checked)}
                    />
                    <span className="slider"></span>
                </span>
            </label>
        </div>

        {selectionBarBlock}
      </div>
      )}

      <div style={{ overflowX: 'auto' }} className="desktop-only-table">
            <table style={{ width: '100%', borderCollapse: 'collapse', border: '1px solid var(--border-color)', borderRadius: '8px', overflow: 'hidden' }} className="responsive-table">
                <thead style={{ backgroundColor: 'var(--scouting-blue)', color: 'var(--on-primary-color)' }}>
                    <tr>
                        <th style={{ padding: '12px', textAlign: 'center', width: '40px' }}>
                            <input
                                type="checkbox"
                                data-testid="select-all-header"
                                // #769: compared against the visible selection, not
                                // the raw one — a selection made under a different
                                // search used to leave this neither checked nor
                                // indeterminate even when every row on screen was
                                // ticked.
                                checked={visibleSelectedRacerIds.length > 0 && visibleSelectedRacerIds.length === filteredRacers.length}
                                ref={el => {
                                    if (el) el.indeterminate = visibleSelectedRacerIds.length > 0 && visibleSelectedRacerIds.length < filteredRacers.length;
                                }}
                                onChange={toggleSelectAll}
                                style={{ transform: 'scale(1.2)' }}
                            />
                        </th>
                        <SortableHeader label={`${vehicle} #`} sortKey="car_number" sort={sort} onSort={toggleSort} />
                        {/* Photo is the one column with nothing to sort on. */}
                        <th style={{ padding: '12px', textAlign: 'center' }}>Photo</th>
                        <SortableHeader label="First Name" sortKey="first_name" sort={sort} onSort={toggleSort} />
                        <SortableHeader label="Last Name" sortKey="last_name" sort={sort} onSort={toggleSort} />
                        <SortableHeader label={group} sortKey="racingGroup" sort={sort} onSort={toggleSort} />
                        {anyHomeUnit && (
                            <SortableHeader label={homeUnitLabel} sortKey="home_unit" sort={sort} onSort={toggleSort} />
                        )}
                        <SortableHeader label="Status / Edit" sortKey="status" sort={sort} onSort={toggleSort} align="center" />
                    </tr>
                </thead>
                <tbody>
                    {filteredRacers.length === 0 ? (
                        <tr><td data-label="Status" colSpan={rosterColumnCount} style={{ padding: '20px', textAlign: 'center' }}>
                            {searchTerm ? 'No racers found matching your search.' : 'No racers registered yet.'}
                        </td></tr>
                    ) : isGroupedByRacingGroup ? (
                        // Grouped View
                        groupedRacers.map(group => {
                            const { racingGroupName, racingGroupColor } = group;

                            return (
                                // A keyed Fragment, not <>: the shorthand takes
                                // no key, and a racingGroup header plus its rows have
                                // to be siblings of the other groups' rows for
                                // the table to be valid.
                                <Fragment key={`group-${group.racingGroupId}`}>
                                    <tr className="group-row" style={{ backgroundColor: 'var(--surface-tint-color)', borderTop: '2px solid var(--border-color)' }}>
                                        <td colSpan={rosterColumnCount} style={{ padding: '12px', fontWeight: 'bold', fontSize: '1.1rem' }}>
                                            <span style={{
                                                display: 'inline-block',
                                                width: '12px',
                                                height: '12px',
                                                borderRadius: '50%',
                                                backgroundColor: racingGroupColor,
                                                marginRight: '8px'
                                            }}></span>
                                            {racingGroupName} ({group.items.length})
                                        </td>
                                    </tr>
                                    {group.items.map(racer => (
                                         <tr
                                            key={racer.id}
                                            className="racer-row"
                                            style={{
                                                borderBottom: '1px solid var(--divider-color)',
                                                backgroundColor: selectedRacerIds.includes(racer.id) ? 'var(--surface-hover-color)' : undefined
                                            }}
                                         >
                                             <td data-label="Select" style={{ padding: '12px', textAlign: 'center' }}>
                                                <input
                                                    type="checkbox"
                                                    className="row-checkbox"
                                                    data-testid={`racer-select-${racer.id}`}
                                                    checked={selectedRacerIds.includes(racer.id)}
                                                    onChange={() => toggleSelectRacer(racer.id)}
                                                    style={{
                                                        transform: 'scale(1.1)',
                                                        opacity: selectedRacerIds.includes(racer.id) ? 1 : 0
                                                    }}
                                                />
                                            </td>
                                            <td data-label={`${vehicle} #`} style={{ padding: '12px' }}>{racer.car_number || '-'}</td>
                                            <td data-label="Photo" style={{ padding: '12px', textAlign: 'center' }}>
                                                <RacerAvatar
                                                    racer={racer}
                                                    size="40px"
                                                    style={{ margin: '0 auto', border: '2px solid var(--surface-color)', boxShadow: '0 2px 4px rgba(0,0,0,0.1)' }}
                                                />
                                            </td>
                                            <td data-label="First Name" style={{ padding: '12px' }}>{racer.first_name}</td>
                                            <td data-label="Last Name" style={{ padding: '12px' }}>{racer.last_name}</td>
                                            <td data-label={group} style={{ padding: '12px' }}>
                                                {racer.racing_group_id ? (
                                                    <span style={{
                                                        padding: '4px 8px',
                                                        borderRadius: '12px',
                                                        backgroundColor: racingGroups.find(d => d.id === racer.racing_group_id)?.color || 'var(--divider-color)',
                                                        color: getContrastColor(racingGroups.find(d => d.id === racer.racing_group_id)?.color || '#eee'),
                                                        fontSize: '0.85rem',
                                                        fontWeight: 'bold'
                                                    }}>
                                                        {racingGroups.find(d => d.id === racer.racing_group_id)?.name || 'Unknown'}
                                                    </span>
                                                ) : '-'}
                                            </td>
                                            {anyHomeUnit && (
                                                <td data-label={homeUnitLabel} style={{ padding: '12px' }}>
                                                    {racer.home_unit || '-'}
                                                </td>
                                            )}
                                            <td data-label="Status/Edit" style={{ padding: '12px', textAlign: 'center' }}>
                                                <button
                                                    onClick={() => handleCheckInClick(racer)}
                                                    disabled={checkinDisabled}
                                                    title={checkinTitle}
                                                    style={{
                                                        background: racer.car_passed_inspection ? 'var(--success-bg-color)' : 'var(--cub-scouting-gold)',
                                                        border: `1px solid ${racer.car_passed_inspection ? 'var(--success-accent-color)' : 'var(--border-color)'}`,
                                                        borderRadius: '20px',
                                                        padding: '6px 12px',
                                                        cursor: checkinDisabled ? 'not-allowed' : 'pointer',
                                                        color: racer.car_passed_inspection ? 'var(--success-color)' : 'var(--scouting-blue)',
                                                        fontSize: '0.85rem',
                                                        display: 'inline-flex',
                                                        alignItems: 'center',
                                                        gap: '5px',
                                                        minWidth: '120px',
                                                        justifyContent: 'center'
                                                    }}
                                                >
                                                     {racer.car_passed_inspection ? (
                                                         <><Icon path={mdiCheckDecagram} size={0.7} /> Checked In / Edit</>
                                                     ) : (
                                                         'Check In'
                                                     )}
                                                 </button>
                                                 <NoHeatsBadge
                                                     racer={{ id: racer.id, carPassedInspection: racer.car_passed_inspection }}
                                                     scheduledRacerIds={scheduledRacerIds}
                                                     anyHeatsScheduled={anyHeatsScheduled}
                                                 />
                                                 <ExcludedFromStandingsBadge
                                                     racer={{ id: racer.id, excludedFromStandings: racer.excluded_from_standings }}
                                                 />
                                            </td>
                                        </tr>
                                    ))}
                                </Fragment>
                            );
                        })
                    ) : (
                        // Standard View
                          filteredRacers.map(racer => (
                            <tr
                                key={racer.id}
                                className="racer-row"
                                style={{
                                    borderBottom: '1px solid var(--divider-color)',
                                    backgroundColor: selectedRacerIds.includes(racer.id) ? 'var(--surface-hover-color)' : undefined
                                }}
                            >
                                <td data-label="Select" style={{ padding: '12px', textAlign: 'center' }}>
                                    <span className="cell-value">
                                        <input
                                            type="checkbox"
                                            className="row-checkbox"
                                            data-testid={`racer-select-${racer.id}`}
                                            checked={selectedRacerIds.includes(racer.id)}
                                            onChange={() => toggleSelectRacer(racer.id)}
                                            style={{
                                                transform: 'scale(1.1)',
                                                opacity: selectedRacerIds.includes(racer.id) ? 1 : 0
                                            }}
                                        />
                                    </span>
                                </td>
                                <td data-label={`${vehicle} #`} style={{ padding: '12px' }}><span className="cell-value">{racer.car_number || '-'}</span></td>
                                <td data-label="Photo" style={{ padding: '12px', textAlign: 'center' }}>
                                    <span className="cell-value">
                                        <RacerAvatar
                                            racer={racer}
                                            size="40px"
                                            style={{ margin: '0 auto', border: '2px solid var(--surface-color)', boxShadow: '0 2px 4px rgba(0,0,0,0.1)' }}
                                        />
                                    </span>
                                </td>
                                <td data-label="First Name" style={{ padding: '12px' }}><span className="cell-value">{racer.first_name}</span></td>
                                <td data-label="Last Name" style={{ padding: '12px' }}><span className="cell-value">{racer.last_name}</span></td>
                                <td data-label={group} style={{ padding: '12px' }}>
                                    <span className="cell-value">
                                        {racer.racing_group_id ? (
                                            <span style={{
                                                padding: '4px 8px',
                                                borderRadius: '12px',
                                                backgroundColor: racingGroups.find(d => d.id === racer.racing_group_id)?.color || 'var(--divider-color)',
                                                color: getContrastColor(racingGroups.find(d => d.id === racer.racing_group_id)?.color || '#eee'),
                                                fontSize: '0.85rem',
                                                fontWeight: 'bold'
                                            }}>
                                                {racingGroups.find(d => d.id === racer.racing_group_id)?.name || 'Unknown'}
                                            </span>
                                        ) : '-'}
                                    </span>
                                </td>
                                {anyHomeUnit && (
                                    <td data-label={homeUnitLabel} style={{ padding: '12px' }}>
                                        <span className="cell-value">{racer.home_unit || '-'}</span>
                                    </td>
                                )}
                                <td data-label="Status/Edit" style={{ padding: '12px', textAlign: 'center' }}>
                                    <span className="cell-value" style={{ display: 'flex', justifyContent: 'center' }}>
                                        <button
                                            onClick={() => handleCheckInClick(racer)}
                                            disabled={checkinDisabled}
                                            title={checkinTitle}
                                            style={{
                                                background: racer.car_passed_inspection ? 'var(--success-bg-color)' : 'var(--cub-scouting-gold)',
                                                border: `1px solid ${racer.car_passed_inspection ? 'var(--success-accent-color)' : 'var(--border-color)'}`,
                                                borderRadius: '20px',
                                                padding: '6px 12px',
                                                cursor: checkinDisabled ? 'not-allowed' : 'pointer',
                                                color: racer.car_passed_inspection ? 'var(--success-color)' : 'var(--scouting-blue)',
                                                fontSize: '0.85rem',
                                                display: 'inline-flex',
                                                alignItems: 'center',
                                                gap: '5px',
                                                minWidth: '120px',
                                                justifyContent: 'center'
                                            }}
                                        >
                                             {racer.car_passed_inspection ? (
                                                 <><Icon path={mdiCheckDecagram} size={0.7} /> Checked In / Edit</>
                                             ) : (
                                                 'Check In'
                                             )}
                                         </button>
                                         <NoHeatsBadge
                                             racer={{ id: racer.id, carPassedInspection: racer.car_passed_inspection }}
                                             scheduledRacerIds={scheduledRacerIds}
                                             anyHeatsScheduled={anyHeatsScheduled}
                                         />
                                         <ExcludedFromStandingsBadge
                                             racer={{ id: racer.id, excludedFromStandings: racer.excluded_from_standings }}
                                         />
                                    </span>
                                </td>
                            </tr>
                        ))
                    )}
                </tbody>
            </table>
      </div>

      {/* Mobile Card Layout */}
      <div className="mobile-only-cards">
          {filteredRacers.length === 0 ? (
              <div style={{ padding: '20px', textAlign: 'center', background: 'var(--surface-color)', borderRadius: '12px', border: '1px solid var(--divider-color)' }}>
                  {searchTerm ? 'No racers found matching your search.' : 'No racers registered yet.'}
              </div>
          ) : isGroupedByRacingGroup ? (
              // Mobile Grouped View
              groupedRacers.map(group => (
                  <div key={`mobile-group-${group.racingGroupId}`}>
                      <div className="mobile-racing-group-header" style={{ borderLeftColor: group.racingGroupColor }}>
                          {group.racingGroupName} ({group.items.length})
                      </div>
                      {group.items.map(racer => renderRacerCard(racer))}
                  </div>
              ))
          ) : (
              // Mobile Standard View
              filteredRacers.map(racer => renderRacerCard(racer))
          )}
      </div>
      </div>

      {/* Racer Form Modal */}
      <Modal
         isOpen={showRacerForm}
         onClose={() => setShowRacerForm(false)}
         title={racerFormTitle}
      >
        <RacerForm
            key={editingRacer?.id ?? 'new'}
            initialData={editingRacer}
            raceId={race ? race.id : undefined}
            onSubmit={handleRacerFormSubmit}
            onCancel={() => setShowRacerForm(false)}
            submitLabel={racerFormSubmitLabel}
            checkInMode={racerFormCheckInMode}
            weightLimitOz={data?.race?.weightLimitOz}
            homeUnitLabel={data?.race?.homeUnitLabel}
            // The roster this page already fetched, threaded down for the
            // duplicate car number warning (#811) — no second query.
            existingRacers={racers}
            excludeRacerId={editingRacer?.id}
            // Only when adding: editing one racer has no "another" to go on
            // to, and check-in is a different act again.
            onSubmitAndContinue={editingRacer ? undefined : handleRacerFormSubmitAndContinue}
        />
      </Modal>

      {/* Check-in Scanner Modal. Mounted only while open so the camera is
          released the moment it closes. */}
      <Modal
        isOpen={showScanner}
        onClose={() => setShowScanner(false)}
        title="Scan to Check In"
      >
          {showScanner && (
              <CheckInScanner
                  raceId={parsedRaceId}
                  racers={racers}
                  onRacer={handleScanned}
                  onClose={() => setShowScanner(false)}
              />
          )}
      </Modal>

      {/* Racing Group Manager Modal */}
      <Modal
        isOpen={showRacingGroupManager}
        onClose={() => setShowRacingGroupManager(false)}
        title={`Manage ${groups}`}
      >
          {race ? (
             <RacingGroupManager
                raceId={race.id}
                onUpdate={refreshData}
              />
          ) : <p>Loading race details...</p>}
      </Modal>

      {/* Import Racers Modal */}
      {race && (
          <ImportRacersModal
            isOpen={showImportModal}
            onClose={() => setShowImportModal(false)}
            raceId={race.id}
            onImportSuccess={refreshData}
            homeUnitLabel={homeUnitLabel}
          />
      )}

      {/* Import from another racing program (#618 GPRM, #661 DerbyNet).
          One mount, no `source` -- the modal opens on its own chooser step
          and asks which program (#1086), rather than one menu entry and one
          mount per program. */}
      {race && (
          <RosterImportModal
            isOpen={showOtherImportModal}
            onClose={() => setShowOtherImportModal(false)}
            raceId={race.id}
            onImportSuccess={refreshData}
          />
      )}

      {/* Bulk Photo Upload Modal */}
      {showBulkPhotoUpload && (
          <BulkPhotoUploadModal
              isOpen={showBulkPhotoUpload}
              onClose={() => setShowBulkPhotoUpload(false)}
              onSuccess={refreshData}
              racers={racers}
          />
      )}

      {/* Populate Modal */}
      <Modal
        isOpen={showPopulateModal}
        onClose={() => setShowPopulateModal(false)}
        title="Add Sample Racers"
      >
          <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
              <p style={{ color: 'var(--text-muted-color)', lineHeight: '1.5' }}>
                  Add sample racers to test your race setup. Choose how many racers to add —
                  they will get random names, {groupsLower}, and photos.
              </p>

              <div style={{ display: 'flex', flexDirection: 'column', gap: '5px' }}>
                  <label htmlFor="pop-count" style={{ fontWeight: 'bold' }}>Number of Racers:</label>
                  <input
                      id="pop-count"
                      type="number"
                      min="1"
                      max="200"
                      value={populateCount}
                      onChange={(e) => setPopulateCount(parseInt(e.target.value) || 0)}
                      style={{ padding: '8px', borderRadius: '4px', border: '1px solid var(--input-border-color)' }}
                  />
              </div>

              <div style={{ display: 'flex', flexDirection: 'column', gap: '8px', marginTop: '10px' }}>
                  {/* Refused on the demo regardless of the count cap
                      (#1092) — a generated image is still a disk write with
                      no credential, same reasoning as `uploadImage`. Shown
                      unchecked and disabled rather than hidden, so a
                      visitor can see photos are a thing this does, just not
                      here. */}
                  <label
                      style={{ display: 'flex', alignItems: 'center', gap: '8px', cursor: photosRefusedOnDemo ? 'not-allowed' : 'pointer', opacity: photosRefusedOnDemo ? 0.5 : 1 }}
                      title={photosRefusedOnDemo ? PHOTOS_REFUSED_ON_DEMO_MESSAGE : undefined}
                  >
                      <input
                          type="checkbox"
                          checked={!photosRefusedOnDemo && popAddRacerPhotos}
                          disabled={photosRefusedOnDemo}
                          onChange={(e) => setPopAddRacerPhotos(e.target.checked)}
                      />
                      Add Racer Photos
                  </label>
                  <label
                      style={{ display: 'flex', alignItems: 'center', gap: '8px', cursor: photosRefusedOnDemo ? 'not-allowed' : 'pointer', opacity: photosRefusedOnDemo ? 0.5 : 1 }}
                      title={photosRefusedOnDemo ? PHOTOS_REFUSED_ON_DEMO_MESSAGE : undefined}
                  >
                      <input
                          type="checkbox"
                          checked={!photosRefusedOnDemo && popAddCarPhotos}
                          disabled={photosRefusedOnDemo}
                          onChange={(e) => setPopAddCarPhotos(e.target.checked)}
                      />
                      Add {vehicle} Photos
                  </label>
                  <label style={{ display: 'flex', alignItems: 'center', gap: '8px', cursor: 'pointer' }}>
                      <input
                          type="checkbox"
                          checked={popAssignRacingGroups}
                          onChange={(e) => setPopAssignRacingGroups(e.target.checked)}
                      />
                      Assign to {groups}
                  </label>
                  <label style={{ display: 'flex', alignItems: 'center', gap: '8px', cursor: 'pointer' }}>
                      <input
                          type="checkbox"
                          checked={popCheckIn}
                          onChange={(e) => setPopCheckIn(e.target.checked)}
                      />
                      Check In Automatically
                  </label>
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px', marginTop: '1rem' }}>
                  <button
                    onClick={async () => {
                        if (populateCount <= 0) {
                            showAlert("Enter a number greater than 0.", "Invalid Input");
                            return;
                        }

                        const btn = document.getElementById('do-populate-btn');
                        if (btn) {
                            btn.textContent = '⏳ Generating...';
                            (btn as HTMLButtonElement).disabled = true;
                        }

                        try {
                            const result = await populateRaceMutation({
                                raceId: parsedRaceId,
                                config: {
                                    count: populateCount,
                                    addRacerPhotos: !photosRefusedOnDemo && popAddRacerPhotos,
                                    addCarPhotos: !photosRefusedOnDemo && popAddCarPhotos,
                                    assignRacingGroups: popAssignRacingGroups,
                                    checkIn: popCheckIn
                                }
                            });
                            if (result.error) throw result.error;
                            refreshData();
                            setShowPopulateModal(false);
                        } catch (e) {
                            console.error("Failed to populate racers", e);
                            showAlert(errorText(e, "Failed to populate test racers"), "Error");
                        } finally {
                            if (btn) {
                                btn.textContent = 'Generate';
                                (btn as HTMLButtonElement).disabled = false;
                            }
                        }
                    }}
                    id="do-populate-btn"
                    style={{ backgroundColor: 'var(--scouting-blue)', color: 'var(--on-primary-color)', padding: '8px 16px', borderRadius: '4px', border: 'none', cursor: 'pointer' }}
                  >
                      Generate
                  </button>
                  <button
                    onClick={() => setShowPopulateModal(false)}
                    style={{ backgroundColor: 'var(--surface-strong-color)', color: 'var(--text-muted-color)', padding: '8px 16px', borderRadius: '4px', border: 'none', cursor: 'pointer' }}
                  >
                    Cancel
                  </button>
              </div>
          </div>
      </Modal>
    </div>
  );
}
