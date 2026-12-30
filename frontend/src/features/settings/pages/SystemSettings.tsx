import { Fragment, useEffect, useState, type ReactNode } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { useQuery, useMutation, gql } from 'urql';
import BackupPanel from '../components/BackupPanel';
import PinFieldRow from '../components/PinFieldRow';
import SettingsNav from '../components/SettingsNav';
import TelemetryPanel from '../components/TelemetryPanel';
import ThemePicker from '../components/ThemePicker';
import VehiclePicker from '../components/VehiclePicker';
import AppearancePreview from '../components/AppearancePreview';
import SoundSettingsSection from '../../audio/components/SoundSettingsSection';
import TrackCard, { type TimerModel, type TrackFields } from '../components/TrackCard';
import { blankPin, pinInput, pinToSend, type PinField } from '../pinFields';
import {
  firstProblem,
  isFormSection,
  isSectionId,
  sectionsFor,
  SECTIONS,
  FORM_SECTIONS,
  WIZARD_FORM_ORDER,
  type SectionId,
} from '../sections';
import { clearPin, writePin } from '../../../api/pin';
import { errorText } from '../../../utils/errors';
import { applyStoredAppTheme, readAppTheme, writeAppTheme } from '../../../theming/appTheme';
import type { SurfaceThemeSetting, ThemeKey } from '../../../theming/themes';
import { DEFAULT_TERMINOLOGY } from '../terminologyDefaults';
import {
  DEFAULT_ANSWERS,
  EVENT_KINDS,
  ORGANIZATION_KINDS,
  organizationKindFor,
  wordsFor,
  type SetupAnswers,
} from '../../../context/organizationKinds';
import DocsLink from '../../../components/ui/DocsLink';
import type { DocsKey } from '../../../docs/docsLink';

/**
 * Which guide each settings section's own `?` icon opens (#1194) — one per
 * `SectionId`, read by `SectionHeading` below. `access`/`advanced` fall back
 * to `access-and-network`, the guide about who may change what; `general`/
 * `tracks` fall back to `race-setup`, since neither has a reference page of
 * its own. The three with a better fit override the default.
 */
const SECTION_DOCS_KEY: Record<SectionId, DocsKey> = {
  general: 'settings-general',
  appearance: 'settings-appearance',
  access: 'settings-access',
  tracks: 'settings-tracks',
  advanced: 'settings-advanced',
  privacy: 'settings-privacy',
  backup: 'settings-backup',
};
import { NAME_DISPLAY_OPTIONS } from '../../core/displayName';
import BackLink from '../../core/components/BackLink';
import { NEEDS_OPERATOR_PIN_MESSAGE } from '../../core/roleMessage';
import { useAlert } from '../../../context/AlertContext';
import FieldHelp from '../../../components/ui/FieldHelp';
import type {
  CreateInitialConfigMutation,
  CreateInitialConfigMutationVariables,
  GetInitialConfigQuery,
  GetInitialConfigQueryVariables,
  GetTimerModelsQuery,
  GetTimerModelsQueryVariables,
  SetDebugModeMutation,
  SetDebugModeMutationVariables,
  SetThemesMutation,
  SetThemesMutationVariables,
  UpdateInitialConfigMutation,
  UpdateInitialConfigMutationVariables,
} from '../../../gql/operations';

const GET_INITIAL_CONFIG = gql`
  query GetInitialConfig {
    initialConfig {
      initialized
      version
      organizationName
      debugMode
      pinRequired
      checkinPinSet
      isOperator
      demoMode
      displayTheme
      printablesTheme
      racingGroupSingular
      racingGroupPlural
      organizationSingular
      organizationPlural
      vehicleSingular
      vehiclePlural
      vehicleArtworkKey
      nameDisplay
      keepReplays
      replayRetentionHeats
      replayRetentionMb
      telemetryEnabled
      telemetryLastSentAt
      telemetryEnvDisabled
      tracks {
        id
        name
        laneCount
        lengthFeet
        timerType
        serialPort
        timerProfile
        remoteStartInstalled
        reverseLanes
        scaleRatio
        showScaleSpeed
        laneColors
        laneOutages
        historicalRecords { id timeSeconds racerName carNumber raceName raceDate }
      }
    }
  }
`;

// The models a track can be set to. The frontend holds no copy of the
// profiles — the backend owns every piece of protocol state — so this is the
// list to show and the key to send back, nothing more.
const GET_TIMER_MODELS = gql`
  query GetTimerModels {
    timerModels {
      key
      name
      provenance
      detectable
      baudRate
      dataBits
      stopBits
      parity
    }
  }
`;

const CREATE_INITIAL_CONFIG = gql`
  mutation CreateInitialConfig($config: InitialConfigInput!) {
    createInitialConfig(config: $config) {
      initialized
      organizationName
      debugMode
      pinRequired
      checkinPinSet
      displayTheme
      printablesTheme
      racingGroupSingular
      racingGroupPlural
      organizationSingular
      organizationPlural
      vehicleSingular
      vehiclePlural
      vehicleArtworkKey
      nameDisplay
      telemetryEnabled
      telemetryLastSentAt
      telemetryEnvDisabled
      tracks {
        id
        name
      }
    }
  }
`;

const UPDATE_INITIAL_CONFIG = gql`
  mutation UpdateInitialConfig($config: InitialConfigInput!) {
    updateInitialConfig(config: $config) {
      initialized
      organizationName
      debugMode
      pinRequired
      checkinPinSet
      displayTheme
      printablesTheme
      racingGroupSingular
      racingGroupPlural
      organizationSingular
      organizationPlural
      vehicleSingular
      vehiclePlural
      vehicleArtworkKey
      nameDisplay
      keepReplays
      replayRetentionHeats
      replayRetentionMb
      telemetryEnabled
      telemetryLastSentAt
      telemetryEnvDisabled
    }
  }
`;

// One writer per field (#1079, #1080) — split out of `updateInitialConfig`'s
// bundle so the public demo can refuse the rest of this form (it also sets
// both PINs and reconfigures tracks) while still letting a visitor flip
// Debugging Mode and try the theme pickers, neither of which can harm the
// demo. `config` above no longer carries `debugMode`/`displayTheme`/
// `printablesTheme` at all — see the removed fields in the variables built
// below.
const SET_DEBUG_MODE = gql`
  mutation SetDebugMode($enabled: Boolean!) {
    setDebugMode(enabled: $enabled) {
      debugMode
    }
  }
`;

const SET_THEMES = gql`
  mutation SetThemes($displayTheme: String!, $printablesTheme: String!) {
    setThemes(displayTheme: $displayTheme, printablesTheme: $printablesTheme) {
      displayTheme
      printablesTheme
    }
  }
`;

// The length a track gets when nothing says otherwise. `lengthFeet` is
// nullable on the server and the submit handler already falls back to this,
// so the form has to show it rather than an empty required field — see where
// saved tracks are seeded below.
const DEFAULT_LENGTH_FEET = 40;

// Mirrors `domain.scale_speed.DEFAULT_SCALE` on the backend — the standard
// BSA Pinewood Derby ratio, and what `Track.scale_ratio` defaults to for a
// track this screen has not yet saved. `TrackCard.tsx` renders the "Show
// scale speed" checkbox and the ratio input (#610 stage 3); this constant
// is only the seed for a track that has never been saved.
const DEFAULT_SCALE_RATIO = 25;

const blankTrack = (name: string): TrackFields => ({
  name,
  laneCount: 3,
  lengthFeet: DEFAULT_LENGTH_FEET,
  timerType: 'FAKE',
  serialPort: '',
  timerProfile: '',
  remoteStartInstalled: false,
  reverseLanes: false,
  scaleRatio: DEFAULT_SCALE_RATIO,
  showScaleSpeed: true,
});

/**
 * A section's own heading, shown only when the sections are separated.
 *
 * On the wizard the headings would be labelling a form somebody is reading top
 * to bottom anyway, and the blurb under each would be three more sentences
 * telling a first-time operator what they are already looking at.
 */
function SectionHeading({ id, sectioned }: { id: SectionId; sectioned: boolean }) {
  const meta = SECTIONS.find((s) => s.id === id);
  if (!sectioned || !meta) return null;
  return (
    <>
      <h2 style={{ marginTop: 0, marginBottom: '0.25rem', display: 'flex', alignItems: 'center', gap: '8px' }}>
        {meta.label}
        <DocsLink docsKey={SECTION_DOCS_KEY[id]} />
      </h2>
      <p style={{ color: 'var(--text-muted-color)', fontSize: '0.9rem', marginTop: 0, marginBottom: '1.5rem' }}>
        {meta.blurb}
      </p>
    </>
  );
}

export default function SystemConfig() {
  const navigate = useNavigate();
  const { showToast } = useAlert();
  const [organizationName, setOrganizationName] = useState('');
  const [debugMode, setDebugMode] = useState(false);
  // Left empty on load and never seeded from the server — a PIN is stored
  // hashed and cannot be read back. Empty therefore means "leave whatever is
  // set alone", which is exactly what the server does with an absent value;
  // `pinRequired` is what tells the operator whether one exists.
  // A field is a value *and* whether removal was asked for, because blank
  // already means "keep the current one" — see `pinFields.ts` for why that
  // left no way at all to clear a PIN (#192).
  const [operatorPin, setOperatorPin] = useState<PinField>(blankPin);
  const [checkinPin, setCheckinPin] = useState<PinField>(blankPin);
  const [pinRequired, setPinRequired] = useState(false);
  const [checkinPinSet, setCheckinPinSet] = useState(false);

  // The three theme pickers (#498). The App theme is this device's own
  // `localStorage` — read once, lazily, never from the server, since it is
  // never part of `data.initialConfig` — and every picker defaults to Field
  // Uniform, so an operator who does not care never sees a decision to make.
  const [appTheme, setAppTheme] = useState<ThemeKey>(() => readAppTheme());
  const [displayTheme, setDisplayTheme] = useState<SurfaceThemeSetting>('MATCH_APP');
  const [printablesTheme, setPrintablesTheme] = useState<SurfaceThemeSetting>('MATCH_APP');

  // The install-wide terminology default (#496 stage 3; #551 adds the
  // vehicle term, and stage 4 of that issue adds which picture goes with
  // it) — what every screen and printout calls a racing group, the
  // organization itself, and a racer's vehicle: "Den", "Pack" and "Car"
  // until an operator renames them here. `customTerminology` is whether the
  // seven inputs are shown at all: off means every field is null, which is
  // what `clearTerminology` sends back on save.
  const [customTerminology, setCustomTerminology] = useState(false);
  const [racingGroupSingular, setRacingGroupSingular] = useState<string>(DEFAULT_TERMINOLOGY.racingGroupSingular);
  const [racingGroupPlural, setRacingGroupPlural] = useState<string>(DEFAULT_TERMINOLOGY.racingGroupPlural);
  const [organizationSingular, setOrganizationSingular] = useState<string>(DEFAULT_TERMINOLOGY.organizationSingular);
  const [organizationPlural, setOrganizationPlural] = useState<string>(DEFAULT_TERMINOLOGY.organizationPlural);
  const [vehicleSingular, setVehicleSingular] = useState<string>(DEFAULT_TERMINOLOGY.vehicleSingular);
  const [vehiclePlural, setVehiclePlural] = useState<string>(DEFAULT_TERMINOLOGY.vehiclePlural);
  const [vehicleArtworkKey, setVehicleArtworkKey] = useState<string>(DEFAULT_TERMINOLOGY.vehicleArtworkKey);

  // The two questions in front of the six word fields above (#928, part
  // 2) — the same ones `RaceSetupWizard` asks, reused here for the
  // install-wide default rather than one race, since this is the screen
  // `raceOverrideFor` treats as the thing worth getting right: a race
  // matching this default stores no override at all. Nothing here is
  // seeded from the saved configuration and nothing records which answer
  // was picked — picking one overwrites the six fields below exactly once,
  // and editing a field afterward is ordinary text editing that un-chooses
  // nothing. See `context/organizationKinds.ts`.
  const [presetAnswers, setPresetAnswers] = useState<SetupAnswers>(DEFAULT_ANSWERS);

  function choosePreset(next: SetupAnswers) {
    setPresetAnswers(next);
    const words = wordsFor(next);
    const isBuiltIn = (Object.keys(words) as (keyof typeof words)[]).every(
      (k) => words[k] === DEFAULT_TERMINOLOGY[k],
    );
    setCustomTerminology(!isBuiltIn);
    setRacingGroupSingular(words.racingGroupSingular);
    setRacingGroupPlural(words.racingGroupPlural);
    setOrganizationSingular(words.organizationSingular);
    setOrganizationPlural(words.organizationPlural);
    setVehicleSingular(words.vehicleSingular);
    setVehiclePlural(words.vehiclePlural);
    setVehicleArtworkKey(words.vehicleArtworkKey);
  }

  // The install-wide default for how much of a racer's name a public
  // screen may show (#552) — same shape as `displayTheme`/`printablesTheme`
  // above: `'FULL'` is itself the non-null "off" state (nobody's name is
  // shortened), so there is no separate on/off checkbox and no clear flag
  // to send, unlike the terminology words.
  const [nameDisplay, setNameDisplay] = useState<string>('FULL');

  // Stored replay clips (#177 stage 2) — off by default, same shape as
  // `debugMode` above except this one travels inside `updateInitialConfig`
  // rather than its own dedicated mutation: turning it on means a
  // caller-supplied file lands on disk on every future upload, which is
  // exactly the hazard that mutation's own wholesale demo refusal exists
  // to block, unlike Debugging Mode or a colour picker.
  const [keepReplays, setKeepReplays] = useState(false);
  // Held as strings, like every other optional-number field on this page —
  // an empty box is what "no bound" looks like while typing, and is sent
  // back as the explicit `clearReplayRetentionHeats`/`clearReplayRetentionMb`
  // flag on save (`weight_limit_oz`'s own `clearWeightLimit` shape).
  const [replayRetentionHeats, setReplayRetentionHeats] = useState('');
  const [replayRetentionMb, setReplayRetentionMb] = useState('');

  // Anonymous usage statistics (#1540) — enabled by default once setup is
  // saved, with an explicit opt-out shown before the first save.
  const [telemetryEnabled, setTelemetryEnabled] = useState(true);
  const [telemetryLastSentAt, setTelemetryLastSentAt] = useState<string | null>(null);
  const [telemetryEnvDisabled, setTelemetryEnvDisabled] = useState(false);

  const [tracks, setTracks] = useState<TrackFields[]>([blankTrack('Main Track')]);
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [isEditing, setIsEditing] = useState(false);
  // Which section is on screen. Only consulted once the install is
  // configured — the first run is a wizard and shows the lot. See
  // `sections.ts`.
  const [section, setSection] = useState<SectionId>('general');

  // `?section=backup` is how a restore's own reload lands back on the
  // Backup card instead of General (#1024) — `BackupPanel.tsx` sets it on
  // the URL right before reloading, since a plain reload has nothing else
  // to remember which section the operator was on. The same "adjust state
  // during render, compare against the previous render's own value of the
  // param" shape `RaceDetails.tsx` uses for its own `?section=` (#970):
  // an effect calling `setSection` unconditionally would fire on every
  // render the param is still present, including the one right after the
  // param-stripping effect below has not yet run.
  const [searchParams, setSearchParams] = useSearchParams();
  const sectionParam = searchParams.get('section');
  const [prevSectionParam, setPrevSectionParam] = useState<string | null>(null);
  if (sectionParam !== prevSectionParam) {
    setPrevSectionParam(sectionParam);
    if (isSectionId(sectionParam)) setSection(sectionParam);
  }
  // Stripping the param is a genuine effect — synchronizing the browser's
  // own address bar, not this component's state — so a reload of this tab,
  // or the Back button, does not land on Backup a second time uninvited.
  useEffect(() => {
    if (searchParams.get('section') === null) return;
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev);
      next.delete('section');
      return next;
    }, { replace: true });
  }, [searchParams, setSearchParams]);

  const [configResult] = useQuery<GetInitialConfigQuery, GetInitialConfigQueryVariables>({
    query: GET_INITIAL_CONFIG,
    requestPolicy: 'network-only',
  });
  const [modelsResult] = useQuery<GetTimerModelsQuery, GetTimerModelsQueryVariables>({
    query: GET_TIMER_MODELS,
  });
  const timerModels: TimerModel[] = modelsResult.data?.timerModels || [];
  const { data, fetching, error: queryError } = configResult;
  // #892: `createInitialConfig`/`updateInitialConfig` are operator-only
  // (backend/api/auth.py's OPERATOR_ONLY_MUTATIONS), and this page's own
  // query already asks for `isOperator` — read here rather than through
  // `useRole()`, which would fire the shared `INITIAL_CONFIG_QUERY`
  // document a second time (this page has its own, wider query rather than
  // reusing that one). `!== false` mirrors `Navigation.tsx`'s own default,
  // so the button does not flash disabled for the render before the first
  // response lands, and matches what an install with no PIN actually
  // resolves to for every caller.
  const isOperator = data?.initialConfig?.isOperator !== false;

  const [, createInitialConfig] = useMutation<
    CreateInitialConfigMutation,
    CreateInitialConfigMutationVariables
  >(CREATE_INITIAL_CONFIG);
  const [, updateInitialConfig] = useMutation<
    UpdateInitialConfigMutation,
    UpdateInitialConfigMutationVariables
  >(UPDATE_INITIAL_CONFIG);
  const [, setDebugModeMutation] = useMutation<SetDebugModeMutation, SetDebugModeMutationVariables>(
    SET_DEBUG_MODE,
  );
  const [, setThemesMutation] = useMutation<SetThemesMutation, SetThemesMutationVariables>(SET_THEMES);

  // Seeded from the saved configuration during render rather than in an
  // effect, so the form never paints empty and then fills in. `seededFrom`
  // starts at undefined rather than at the current data: a query already
  // resolved by the first render would otherwise look as though it had been
  // read, and the operator would be shown a blank setup screen for a system
  // that is configured.
  const [seededFrom, setSeededFrom] = useState<typeof data>(undefined);
  if (data && data !== seededFrom) {
    setSeededFrom(data);
    if (data.initialConfig) {
      const { initialized, organizationName: savedOrganizationName, debugMode: savedDebugMode, tracks: savedTracks } = data.initialConfig;
      setPinRequired(!!data.initialConfig.pinRequired);
      setCheckinPinSet(!!data.initialConfig.checkinPinSet);
      // Display/Printables, unlike the App theme, are seeded from the
      // server — they are install-wide, not this device's own (#498).
      setDisplayTheme((data.initialConfig.displayTheme || 'MATCH_APP') as SurfaceThemeSetting);
      setPrintablesTheme((data.initialConfig.printablesTheme || 'MATCH_APP') as SurfaceThemeSetting);
      setNameDisplay(data.initialConfig.nameDisplay || 'FULL');
      setKeepReplays(!!data.initialConfig.keepReplays);
      setReplayRetentionHeats(
        data.initialConfig.replayRetentionHeats != null ? String(data.initialConfig.replayRetentionHeats) : '',
      );
      setReplayRetentionMb(
        data.initialConfig.replayRetentionMb != null ? String(data.initialConfig.replayRetentionMb) : '',
      );
      setTelemetryEnabled(data.initialConfig.telemetryEnabled ?? true);
      setTelemetryLastSentAt(data.initialConfig.telemetryLastSentAt ?? null);
      setTelemetryEnvDisabled(!!data.initialConfig.telemetryEnvDisabled);
      // Seeded from the *raw* override fields, not the resolved `terminology`
      // — seeding from the resolved words would show "Den" as this
      // install's own custom word and offer no way to tell it apart from
      // never having set one.
      const {
        racingGroupSingular: savedRacingGroupSingular,
        racingGroupPlural: savedRacingGroupPlural,
        organizationSingular: savedOrganizationSingular,
        organizationPlural: savedOrganizationPlural,
        vehicleSingular: savedVehicleSingular,
        vehiclePlural: savedVehiclePlural,
        vehicleArtworkKey: savedVehicleArtworkKey,
      } = data.initialConfig;
      const hasCustomTerminology = !!(
        savedRacingGroupSingular || savedRacingGroupPlural ||
        savedOrganizationSingular || savedOrganizationPlural ||
        savedVehicleSingular || savedVehiclePlural || savedVehicleArtworkKey
      );
      setCustomTerminology(hasCustomTerminology);
      setRacingGroupSingular(savedRacingGroupSingular || DEFAULT_TERMINOLOGY.racingGroupSingular);
      setRacingGroupPlural(savedRacingGroupPlural || DEFAULT_TERMINOLOGY.racingGroupPlural);
      setOrganizationSingular(savedOrganizationSingular || DEFAULT_TERMINOLOGY.organizationSingular);
      setOrganizationPlural(savedOrganizationPlural || DEFAULT_TERMINOLOGY.organizationPlural);
      setVehicleSingular(savedVehicleSingular || DEFAULT_TERMINOLOGY.vehicleSingular);
      setVehiclePlural(savedVehiclePlural || DEFAULT_TERMINOLOGY.vehiclePlural);
      setVehicleArtworkKey(savedVehicleArtworkKey || DEFAULT_TERMINOLOGY.vehicleArtworkKey);
      if (initialized) {
        setIsEditing(true);
        setOrganizationName(savedOrganizationName || '');
        setDebugMode(!!savedDebugMode);
        if (savedTracks && savedTracks.length > 0) {
          setTracks(savedTracks.map((t) => ({
            id: t.id,
            name: t.name,
            laneCount: t.laneCount,
            // Null is legitimate — the column is nullable and `createTrack`
            // does not require a length — but the input is `required`, so a
            // null here renders an empty box that blocks the whole form from
            // submitting, with nothing on screen naming the track at fault.
            lengthFeet: t.lengthFeet ?? DEFAULT_LENGTH_FEET,
            timerType: t.timerType,
            serialPort: t.serialPort || '',
            timerProfile: t.timerProfile || '',
            remoteStartInstalled: !!t.remoteStartInstalled,
            reverseLanes: !!t.reverseLanes,
            // Both are `NOT NULL` on the server, so `t.scaleRatio` and
            // `t.showScaleSpeed` are always present in practice — the
            // fallback only covers a fixture or a build that predates them.
            scaleRatio: t.scaleRatio ?? DEFAULT_SCALE_RATIO,
            showScaleSpeed: t.showScaleSpeed ?? true,
            laneColors: t.laneColors ?? [],
            laneOutages: t.laneOutages ?? [],
            historicalRecords: t.historicalRecords ?? []
          })));
        }
      }
    }
  }

  const handleTrackChange = (index: number, field: string, value: string | number | boolean) => {
    const newTracks = [...tracks];
    newTracks[index] = { ...newTracks[index], [field]: value };
    setTracks(newTracks);
  };

  const addTrack = () => {
    setTracks([...tracks, blankTrack(`Track ${tracks.length + 1}`)]);
  };

  const removeTrack = (index: number) => {
    if (tracks.length > 1) {
      setTracks(tracks.filter((_, i) => i !== index));
    } else {
      setError('At least one track is required.');
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError('');

    // The browser's own validation only covers the fields that are on screen,
    // and with one section showing at a time most of them are not. So the
    // whole form is checked here, and a failure takes the operator to the
    // section holding it rather than reporting a problem they cannot see.
    const problem = firstProblem(
      organizationName,
      tracks,
      organizationSingular.trim() || DEFAULT_TERMINOLOGY.organizationSingular,
    );
    if (problem) {
      setError(problem.message);
      if (isEditing) setSection(problem.section);
      setSubmitting(false);
      return;
    }

    try {
      const variables = {
        config: {
          organizationName: organizationName,
          // Debugging Mode and the Display/Printables themes are no longer
          // sent here (#1079, #1080) — `setDebugMode`/`setThemes` below are
          // their own writers now, called independently of whether this
          // mutation succeeds, which is what lets a demo visitor change
          // either one even though the rest of this form stays refused.
          //
          // Absent, a value, or an explicit empty string to clear — the rule
          // is in `pinFields.ts`, because getting it wrong in either direction
          // is serious: an unconditional send unlocks the install whenever
          // anyone renames a track, and no way to send `''` locks an operator
          // out of their own event with no recovery.
          ...pinInput(operatorPin, checkinPin),
          // Same shape as the themes above (#552): `'FULL'` is itself the
          // non-null "off" state, so it is always sent as an ordinary
          // explicit value, never omitted and never needing a clear flag.
          nameDisplay,
          // Stored replay clips (#177 stage 2) — always sent as an ordinary
          // explicit boolean, like `nameDisplay` above, since `keepReplays`
          // has no bare-null ambiguity to resolve. The two bounds do: a
          // blank box means "no bound", which on the wire is the explicit
          // `clearReplayRetentionHeats`/`clearReplayRetentionMb` flag
          // (`weight_limit_oz`'s own `clearWeightLimit` shape) rather than
          // an omitted field, since omitted already means "leave alone".
          keepReplays,
          // When env flags force telemetry off, Initial Setup persists false
          // (matching the unchecked box the operator sees) while editing omits
          // the field so unrelated saves preserve the stored DB preference.
          ...(telemetryEnvDisabled
            ? isEditing
              ? {}
              : { telemetryEnabled: false }
            : { telemetryEnabled }),
          ...(replayRetentionHeats.trim() === ''
            ? { clearReplayRetentionHeats: true }
            : { replayRetentionHeats: Number(replayRetentionHeats) }),
          ...(replayRetentionMb.trim() === ''
            ? { clearReplayRetentionMb: true }
            : { replayRetentionMb: Number(replayRetentionMb) }),
          // Unlike the themes, there is no non-null "off" value here — the
          // built-in Scouting words *are* the null state — so turning the
          // customization off has to be said explicitly (#496 stage 3),
          // the same shape as `clearWeightLimit` (#205).
          ...(customTerminology
            ? {
                racingGroupSingular,
                racingGroupPlural,
                organizationSingular,
                organizationPlural,
                vehicleSingular,
                vehiclePlural,
                vehicleArtworkKey,
              }
            : { clearTerminology: true }),
          tracks: tracks.map(({ id, name, laneCount, lengthFeet, timerType, serialPort, timerProfile, remoteStartInstalled, reverseLanes, scaleRatio, showScaleSpeed, laneColors }) => ({
            // Absent for a track just added on this screen, which has no row
            // yet; present for a saved one, so the server matches it to its
            // database row by id rather than by its position in this list
            // (#318) — matching by position renamed and reconfigured
            // whichever track happened to follow one removed from the middle.
            id: id ?? null,
            name,
            laneCount,
            lengthFeet: lengthFeet || DEFAULT_LENGTH_FEET,
            timerType,
            serialPort: timerType === 'AUTO_DETECT_BACKEND' ? serialPort : null,
            // Empty means "work it out", which is what null is on the server.
            // A model is meaningless on the fake timer, so it does not travel
            // with one — otherwise a track switched to FAKE and back would
            // silently keep a model the operator had stopped seeing.
            timerProfile: timerType === 'FAKE' ? null : (timerProfile || null),
            remoteStartInstalled,
            reverseLanes,
            // The server refuses a non-positive ratio unconditionally, whether
            // or not "Show scale speed" is on (#773) — `firstProblem` only
            // checks this field while it is visible, so a zero left over from
            // before the flag was unticked must not reach the mutation at all.
            scaleRatio: scaleRatio > 0 ? scaleRatio : DEFAULT_SCALE_RATIO,
            showScaleSpeed,
            // Absent means an empty list on the server (`TrackInput`'s own
            // default), same as a track that has never had one set.
            laneColors: laneColors ?? []
          }))
        }
      };

      // This device's own App theme (#498) — never sent to the server at
      // all, so it is written and applied unconditionally, before either
      // mutation below is even asked, rather than only after a save
      // succeeds. Before this it sat behind `updateInitialConfig`'s own
      // success, so a demo's refusal of the rest of the form silently kept
      // the App picker from ever taking effect even though nothing about it
      // needs the network (#1080).
      writeAppTheme(appTheme);
      applyStoredAppTheme();

      // Computed up front: whether *this* save is setting a fresh operator
      // PIN decides how `setDebugMode`/`setThemes` below may safely be
      // sequenced against the rest of the form. urql's fetch exchange reads
      // this device's stored PIN fresh on every request (`pinHeaders()`),
      // so the instant a new hash lands server-side, a request still
      // carrying the *old* header (blank, on a install that had none) stops
      // resolving as OPERATOR — see the ordering note below.
      const operatorPinSent = pinToSend(operatorPin);

      let result;
      let sideEffectError: unknown = null;
      if (isEditing) {
        if (operatorPinSent) {
          // A fresh PIN is part of this very save. Firing `setDebugMode`/
          // `setThemes` at the same time as `updateInitialConfig` would send
          // them with whatever PIN this device is using *now* — which a
          // moment later is no longer the operator PIN, refusing both with
          // "needs the operator PIN" even on the device that just set it
          // (reachable on `screenshot-first-run.spec.ts`'s create-mode
          // twin, and here too on an already-configured install setting one
          // for the first time through Settings). Sequenced instead:
          // `updateInitialConfig`'s own success is what makes the new PIN
          // real, so it runs first, and the PIN is written to this device's
          // storage before the two split-out mutations use it. The
          // concurrency below only exists to survive `updateInitialConfig`
          // being refused for an unrelated reason (the demo) — setting a
          // PIN is *itself* refused there, so there is nothing to race.
          result = await updateInitialConfig(variables);
          if (result.error) {
            throw result.error;
          }
          writePin(operatorPinSent);
          const [debugResult, themesResult] = await Promise.all([
            setDebugModeMutation({ enabled: debugMode }),
            setThemesMutation({ displayTheme, printablesTheme }),
          ]);
          sideEffectError = debugResult?.error ?? themesResult?.error ?? null;
        } else {
          // No new PIN in this save, so this device's current header (a
          // real PIN, or none on an unsecured install) stays valid
          // throughout — safe to run alongside the rest of the form, which
          // is what lets a demo's refusal of the bundle below leave these
          // two harmless mutations unaffected.
          const [debugResult, themesResult, updateResult] = await Promise.all([
            setDebugModeMutation({ enabled: debugMode }),
            setThemesMutation({ displayTheme, printablesTheme }),
            updateInitialConfig(variables),
          ]);
          sideEffectError = debugResult?.error ?? themesResult?.error ?? null;
          result = updateResult;
        }
      } else {
        result = await createInitialConfig(variables);
      }

      if (result.error) {
        throw result.error;
      }

      if (!isEditing) {
        // The organization did not exist until the call just above created
        // it. A PIN set for the first time by the wizard has the identical
        // hazard the `isEditing` branch above guards against — the two
        // split-out mutations must not fire until this device's own stored
        // PIN matches what the server just started requiring.
        if (operatorPinSent) {
          writePin(operatorPinSent);
        }
        const [debugResult, themesResult] = await Promise.all([
          setDebugModeMutation({ enabled: debugMode }),
          setThemesMutation({ displayTheme, printablesTheme }),
        ]);
        sideEffectError = debugResult?.error ?? themesResult?.error ?? null;
      }

      if (sideEffectError) {
        throw sideEffectError;
      }

      // The device that set the operator PIN keeps it. Otherwise setting one
      // demotes the operator on their own laptop the instant they save, which
      // is the same lockout #192 was about approached from the other side.
      // Removing it drops the stored copy for the same reason. A fresh PIN
      // was already written above, before the two split-out mutations used
      // it; this call is then a harmless repeat of the same value.
      if (operatorPinSent) {
        writePin(operatorPinSent);
      } else if (operatorPinSent === '') {
        clearPin();
      }

      if (operatorPinSent !== undefined) {
        // A full load rather than a client-side navigation: the subscription
        // socket carries the PIN in its URL, so a changed PIN needs a new
        // socket. Same reasoning as entering one through the padlock.
        window.location.href = '/';
        return;
      }

      // The first-run wizard has nowhere else to go — Home is the point of
      // finishing it. Once the install is already configured this is an
      // ordinary settings page, and navigating away lost both the section
      // an operator was on and any confirmation the save actually took
      // (#1003) — changing a lane count under Tracks mid-event landed back
      // on the race list with nothing saying whether it stuck.
      if (isEditing) {
        showToast('Settings saved', 'success');
        return;
      }

      navigate('/');
    } catch (err: unknown) {
      setError(errorText(err, 'The settings could not be saved.'));
    } finally {
      setSubmitting(false);
    }
  };

  if (fetching && !data) return <div>Loading Settings...</div>;
  if (queryError) {
    return <div>{errorText(queryError, 'The settings could not be loaded.')}</div>;
  }

  const navSections = sectionsFor(isEditing);
  const sectioned = navSections.length > 0;
  /** On the wizard every section is on screen; otherwise only the chosen one. */
  const shows = (id: SectionId) => !sectioned || section === id;
  /**
   * The order the form sections render in (#851).
   *
   * The sectioned settings page has a nav down the left, so its own order
   * (`FORM_SECTIONS`) barely matters — an operator jumps straight to
   * whichever section they want. The wizard has no nav and shows every
   * section in a row, so it uses `WIZARD_FORM_ORDER` instead: the two
   * fields that change anything before a heat runs (the organization's
   * name, a track's lane count) come ahead of the two that do not (Access,
   * Appearance).
   */
  const sectionOrder: readonly SectionId[] = isEditing ? FORM_SECTIONS : WIZARD_FORM_ORDER;

  // The three theme pickers and the live preview — extracted so the wizard
  // can wrap them in a closed disclosure below (#851) without a second copy
  // of the markup. Nothing here changes on the sectioned settings page.
  const appearanceControls = (
    <>
      <ThemePicker
        id="app-theme"
        label="App theme"
        blurb="What your own screen looks like — Race Control, the roster, and this settings page. Saved on this device only."
        surface="app"
        value={appTheme}
        onChange={(value) => setAppTheme(value as ThemeKey)}
        includeMatchApp={false}
      />
      <ThemePicker
        id="display-theme"
        label="Display theme"
        blurb="What the wall display and the projector show — the same on every screen in the room, however many are connected."
        surface="display"
        value={displayTheme}
        onChange={(value) => setDisplayTheme(value as SurfaceThemeSetting)}
        includeMatchApp
      />
      <ThemePicker
        id="printables-theme"
        label="Printables theme"
        blurb="Pit passes, licenses, heat sheets and certificates — the same however many desks print them."
        surface="printables"
        value={printablesTheme}
        onChange={(value) => setPrintablesTheme(value as SurfaceThemeSetting)}
        includeMatchApp
      />
      <p style={{ fontWeight: 'bold', margin: '0 0 0.75rem' }}>Preview</p>
      <AppearancePreview
        appThemeKey={appTheme}
        displaySetting={displayTheme}
        printablesSetting={printablesTheme}
      />

      <div style={{ marginTop: '2rem' }}>
        <SoundSettingsSection />
      </div>
    </>
  );

  // Stored replay clips (#177 stage 2) — lives in Advanced, beside
  // Debugging Mode, where this block's own comment once said it had
  // considered living: a clip is storage on disk, not an audience-facing
  // look or sound, so it does not belong in the section that renamed
  // itself to describe exactly those two things (#1298). Off keeps stage
  // 1a's exact delete-after-next-heat behaviour byte-for-byte.
  const replayControls = (
    <div data-testid="replay-retention-fields" style={{ marginTop: '2rem' }}>
      <p style={{ fontWeight: 'bold', margin: '0 0 0.5rem', display: 'flex', alignItems: 'center', gap: '6px' }}>
        Replays
        <DocsLink docsKey="settings-replays" />
      </p>
      <label style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '0.5rem' }}>
        <input
          type="checkbox"
          id="keep_replays"
          data-testid="keep_replays"
          checked={keepReplays}
          onChange={(e) => setKeepReplays(e.target.checked)}
          style={{ width: '1.2rem', height: '1.2rem', cursor: 'pointer' }}
        />
        <span style={{ fontWeight: 'bold', cursor: 'pointer' }}>Keep replay clips</span>
      </label>
      <FieldHelp id="keep-replays-help" forceOpen={!sectioned}>
        Off (the default), a camera's clip is deleted the moment the next
        heat starts — it only ever exists long enough to play once. On, a
        clip is kept, and every heat with one gets a ▶ on the Schedule tab
        and in Race Control's Previous Heats list to play it back later.
        Stored clips are never included in a backup.
      </FieldHelp>
      {keepReplays && (
        <div style={{ display: 'flex', gap: '1.5rem', marginTop: '0.75rem', flexWrap: 'wrap' }}>
          <div>
            <label htmlFor="replay_retention_heats" style={{ display: 'block', marginBottom: '0.25rem' }}>
              Keep the last
            </label>
            <input
              type="number"
              id="replay_retention_heats"
              min="0"
              placeholder="no limit"
              value={replayRetentionHeats}
              onChange={(e) => setReplayRetentionHeats(e.target.value)}
              style={{ width: '8rem', padding: '0.4rem', borderRadius: '4px', border: '1px solid var(--input-border-color)' }}
            />
            <FieldHelp id="replay-retention-heats-help" forceOpen={!sectioned}>
              heats' clips. Leave blank to keep every heat's clips,
              unbounded.
            </FieldHelp>
          </div>
          <div>
            <label htmlFor="replay_retention_mb" style={{ display: 'block', marginBottom: '0.25rem' }}>
              Keep clips under
            </label>
            <input
              type="number"
              id="replay_retention_mb"
              min="0"
              placeholder="no limit"
              value={replayRetentionMb}
              onChange={(e) => setReplayRetentionMb(e.target.value)}
              style={{ width: '8rem', padding: '0.4rem', borderRadius: '4px', border: '1px solid var(--input-border-color)' }}
            />
            <FieldHelp id="replay-retention-mb-help" forceOpen={!sectioned}>
              MB total. Leave blank for no size limit.
            </FieldHelp>
          </div>
        </div>
      )}
    </div>
  );

  /**
   * The five form sections, keyed by id so `sectionOrder` can render them in
   * whichever order the page (wizard or sectioned) calls for (#851). Building
   * the element for a section that is not on screen right now costs nothing
   * real: `shows(id)` decides whether it is actually included in the
   * returned tree, and a React element that is never included is never
   * mounted — its own component functions never run.
   */
  const formSections: Record<'general' | 'appearance' | 'access' | 'tracks' | 'advanced' | 'privacy', ReactNode> = {
    general: (
      <section aria-labelledby="settings-general" data-testid="general-panel">
        <SectionHeading id="general" sectioned={sectioned} />
        <div style={{ marginBottom: '2rem' }}>
          <label htmlFor="group_name" style={{ display: 'block', marginBottom: '0.5rem', fontWeight: 'bold' }}>Organization Name</label>
          <input
            type="text"
            id="group_name"
            value={organizationName}
            onChange={(e) => setOrganizationName(e.target.value)}
            required
            placeholder="e.g. Pack 123"
            style={{ width: '100%', padding: '0.5rem', borderRadius: '4px', border: '1px solid var(--input-border-color)' }}
          />
        </div>

        {/* Picker plus the six boxes it fills, wrapped together
            (`terminology-picker-and-fields`) so a single screenshot can
            show cause and effect — an answer chosen above landing in the
            fields below — rather than needing two pictures or a crop that
            only shows one half (#989). The testid names the pair, not
            either piece alone; `terminology-fields` below still names the
            six boxes on their own for anything that only cares about
            them. */}
        <div data-testid="terminology-picker-and-fields">
        {/* What is being raced, and who is holding it (#928, part 2) — the
            same two questions `RaceSetupWizard` asks a race, offered here
            in front of the six word fields so the install-wide default gets
            the same help choosing its words that a single race already
            does. Always on screen, unlike the six fields themselves: this
            is the "advanced option" shape's *front* half, not behind the
            disclosure. Picking an answer overwrites the six fields below
            (`choosePreset`); nothing here is saved on its own; nothing is
            seeded from what is already configured, since no column
            remembers which answer was picked. */}
        <fieldset style={{ border: '1px solid var(--border-color)', borderRadius: '8px', padding: '0.75rem', marginBottom: '1.5rem' }}>
          <legend style={{ fontSize: '0.9rem', padding: '0 0.4rem', fontWeight: 'bold' }}>What is being raced, and who is holding it?</legend>
          <FieldHelp
            id="preset-kinds-help"
            as="small"
            style={{ color: 'var(--text-muted-color)', display: 'block', marginBottom: '0.75rem' }}
            forceOpen={!sectioned}
          >
            A starting point for the words below — answer nothing and this install stays Den/Pack/Car, exactly as it always has.
          </FieldHelp>
          {/* `auto-fit`/`minmax` rather than a fixed `1fr 1fr` (#1150): a
              phone-width column wraps every radio's helper text at under
              150px, so this collapses to one column below ~536px and stays
              two on a tablet or wider. */}
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: '1rem' }}>
            <div>
              <p style={{ fontWeight: 'bold', fontSize: '0.85rem', margin: '0 0 0.4rem' }}>What is being raced?</p>
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
                {EVENT_KINDS.map((kind) => (
                  <label key={kind.key} style={{ display: 'block', cursor: 'pointer' }}>
                    <input
                      type="radio"
                      name="preset-event-kind"
                      checked={presetAnswers.eventKind === kind.key}
                      onChange={() => choosePreset({ ...presetAnswers, eventKind: kind.key })}
                    />{' '}
                    {kind.label}
                    <FieldHelp
                      id={`preset-event-kind-${kind.key}-help`}
                      as="small"
                      style={{ color: 'var(--text-muted-color)', display: 'block', marginTop: '0.1rem', marginLeft: '1.4rem' }}
                      forceOpen={!sectioned}
                    >
                      {kind.description}
                    </FieldHelp>
                  </label>
                ))}
              </div>
            </div>
            <div>
              <p style={{ fontWeight: 'bold', fontSize: '0.85rem', margin: '0 0 0.4rem' }}>Who is holding it?</p>
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
                {ORGANIZATION_KINDS.map((kind) => (
                  <label key={kind.key} style={{ display: 'block', cursor: 'pointer' }}>
                    <input
                      type="radio"
                      name="preset-organization-kind"
                      checked={presetAnswers.organizationKind === kind.key}
                      onChange={() => choosePreset({ ...presetAnswers, organizationKind: kind.key, scale: 'own' })}
                    />{' '}
                    {kind.label}
                    <FieldHelp
                      id={`preset-organization-kind-${kind.key}-help`}
                      as="small"
                      style={{ color: 'var(--text-muted-color)', display: 'block', marginTop: '0.1rem', marginLeft: '1.4rem' }}
                      forceOpen={!sectioned}
                    >
                      {kind.description}
                    </FieldHelp>
                  </label>
                ))}
              </div>
              {organizationKindFor(presetAnswers.organizationKind).scales && (
                <div style={{ marginTop: '0.75rem' }}>
                  <p style={{ fontWeight: 'bold', fontSize: '0.85rem', margin: '0 0 0.4rem' }}>How big is it?</p>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
                    {organizationKindFor(presetAnswers.organizationKind).scales!.map((scale) => (
                      <label key={scale.key} style={{ display: 'block', cursor: 'pointer' }}>
                        <input
                          type="radio"
                          name="preset-scale"
                          checked={presetAnswers.scale === scale.key}
                          onChange={() => choosePreset({ ...presetAnswers, scale: scale.key })}
                        />{' '}
                        {scale.label}
                        <FieldHelp
                          id={`preset-scale-${scale.key}-help`}
                          as="small"
                          style={{ color: 'var(--text-muted-color)', display: 'block', marginTop: '0.1rem', marginLeft: '1.4rem' }}
                          forceOpen={!sectioned}
                        >
                          {scale.description}
                        </FieldHelp>
                      </label>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </div>
        </fieldset>

        {/* Custom terminology (#496 stage 3, consumed by stage 4's
            useTerminology(); #551 adds the vehicle pair). A
            checkbox as well as six inputs, the same shape as the
            weight limit above: "off" and "on but blank" have to
            be different answers, and an empty box cannot tell
            them apart. See
            docs/reference/race-settings.md#the-words-on-screen. */}
        <div data-testid="terminology-fields" style={{ marginBottom: '2rem' }}>
          <label style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '0.75rem' }}>
            <input
              type="checkbox"
              id="custom_terminology"
              checked={customTerminology}
              onChange={(e) => setCustomTerminology(e.target.checked)}
            />
            <span style={{ fontWeight: 'bold' }}>Use different words for &ldquo;Den&rdquo;, &ldquo;Pack&rdquo; and &ldquo;Car&rdquo;</span>
          </label>
          <FieldHelp
            id="custom-terminology-help"
            as="small"
            style={{ color: 'var(--text-muted-color)', display: 'block', marginBottom: customTerminology ? '0.75rem' : 0 }}
            forceOpen={!sectioned}
          >
            For a school, a club, a Space Derby, or anyone racing the same format under different words. A race can override this on its own settings too.
          </FieldHelp>
          {customTerminology && (
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: '1rem' }}>
              <div>
                <label htmlFor="racing_group_singular" style={{ display: 'block', marginBottom: '0.25rem', fontSize: '0.9rem' }}>One racing group (was &ldquo;Den&rdquo;)</label>
                <input
                  type="text"
                  id="racing_group_singular"
                  value={racingGroupSingular}
                  onChange={(e) => setRacingGroupSingular(e.target.value)}
                  required
                  style={{ width: '100%', padding: '0.5rem', borderRadius: '4px', border: '1px solid var(--input-border-color)' }}
                />
              </div>
              <div>
                <label htmlFor="racing_group_plural" style={{ display: 'block', marginBottom: '0.25rem', fontSize: '0.9rem' }}>More than one (was &ldquo;Dens&rdquo;)</label>
                <input
                  type="text"
                  id="racing_group_plural"
                  value={racingGroupPlural}
                  onChange={(e) => setRacingGroupPlural(e.target.value)}
                  required
                  style={{ width: '100%', padding: '0.5rem', borderRadius: '4px', border: '1px solid var(--input-border-color)' }}
                />
              </div>
              <div>
                <label htmlFor="organization_singular" style={{ display: 'block', marginBottom: '0.25rem', fontSize: '0.9rem' }}>The organization itself (was &ldquo;Pack&rdquo;)</label>
                <input
                  type="text"
                  id="organization_singular"
                  value={organizationSingular}
                  onChange={(e) => setOrganizationSingular(e.target.value)}
                  required
                  style={{ width: '100%', padding: '0.5rem', borderRadius: '4px', border: '1px solid var(--input-border-color)' }}
                />
              </div>
              <div>
                <label htmlFor="organization_plural" style={{ display: 'block', marginBottom: '0.25rem', fontSize: '0.9rem' }}>More than one (was &ldquo;Packs&rdquo;)</label>
                <input
                  type="text"
                  id="organization_plural"
                  value={organizationPlural}
                  onChange={(e) => setOrganizationPlural(e.target.value)}
                  required
                  style={{ width: '100%', padding: '0.5rem', borderRadius: '4px', border: '1px solid var(--input-border-color)' }}
                />
              </div>
              <div>
                <label htmlFor="vehicle_singular" style={{ display: 'block', marginBottom: '0.25rem', fontSize: '0.9rem' }}>One vehicle (was &ldquo;Car&rdquo;)</label>
                <input
                  type="text"
                  id="vehicle_singular"
                  value={vehicleSingular}
                  onChange={(e) => setVehicleSingular(e.target.value)}
                  required
                  style={{ width: '100%', padding: '0.5rem', borderRadius: '4px', border: '1px solid var(--input-border-color)' }}
                />
              </div>
              <div>
                <label htmlFor="vehicle_plural" style={{ display: 'block', marginBottom: '0.25rem', fontSize: '0.9rem' }}>More than one (was &ldquo;Cars&rdquo;)</label>
                <input
                  type="text"
                  id="vehicle_plural"
                  value={vehiclePlural}
                  onChange={(e) => setVehiclePlural(e.target.value)}
                  required
                  style={{ width: '100%', padding: '0.5rem', borderRadius: '4px', border: '1px solid var(--input-border-color)' }}
                />
              </div>
              <div>
                <VehiclePicker id="vehicle_artwork_key" value={vehicleArtworkKey} onChange={setVehicleArtworkKey} />
              </div>
            </div>
          )}
        </div>
        </div>

        {/* How much of a racer's name a public screen may show
            (#552) — the audience displays, the printables and the
            standings export; the roster, check-in and Race
            Control always show the full name regardless. Every
            option's description stays visible (#304), the same
            shape the race form's tiebreaker picker uses. A race
            can override this on its own settings too. */}
        <fieldset data-testid="name-display-fields" style={{ border: '1px solid var(--border-color)', borderRadius: '8px', padding: '0.75rem', marginBottom: '2rem' }}>
          <legend style={{ fontSize: '0.9rem', padding: '0 0.4rem', fontWeight: 'bold' }}>Names on public screens</legend>
          <FieldHelp
            id="name-display-help"
            as="small"
            style={{ color: 'var(--text-muted-color)', display: 'block', marginBottom: '0.75rem' }}
            forceOpen={!sectioned}
          >
            What the audience displays, the printables and the standings export show for a racer&apos;s name. The roster, check-in and Race Control always show the full name.
          </FieldHelp>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.6rem' }}>
            {NAME_DISPLAY_OPTIONS.map(option => (
              <label key={option.value} style={{ display: 'block', cursor: 'pointer' }}>
                <input
                  type="radio"
                  name="org-name-display"
                  id={`org_name_display_${option.value}`}
                  checked={nameDisplay === option.value}
                  onChange={() => setNameDisplay(option.value)}
                />{' '}
                {option.label}
                <FieldHelp
                  id={`org-name-display-${option.value}-help`}
                  as="small"
                  style={{ color: 'var(--text-muted-color)', display: 'block', marginTop: '0.15rem', marginLeft: '1.4rem' }}
                  forceOpen={!sectioned}
                >
                  {option.description}
                </FieldHelp>
              </label>
            ))}
          </div>
        </fieldset>
      </section>
    ),

    // Look & sound (#851, renamed by #1298): on the sectioned settings page
    // this is its own section, chosen from the nav — already as "open" as it
    // needs to be. On the wizard, where every section is on screen at once,
    // the twenty-three swatches and the live preview sit behind a closed
    // disclosure instead — still in the document (the wizard still "shows
    // the lot"), just not competing with the track question for a
    // first-timer's attention. Nothing inside is required, so this cannot
    // hide a value `firstProblem` needs the browser to validate.
    appearance: (
      <section aria-labelledby="settings-appearance" data-testid="appearance-panel">
        <SectionHeading id="appearance" sectioned={sectioned} />
        {isEditing ? (
          appearanceControls
        ) : (
          <details>
            <summary style={{ cursor: 'pointer', fontWeight: 'bold', marginBottom: '1rem' }}>
              Look & sound — pick a look, or a sound (optional, you can change this any time)
            </summary>
            <div style={{ marginTop: '1rem' }}>{appearanceControls}</div>
          </details>
        )}
      </section>
    ),

    access: (
      <section data-testid="access-panel">
        {sectioned ? <SectionHeading id="access" sectioned={sectioned} /> : <h2 style={{ marginBottom: '0.5rem' }}>Access</h2>}
        <p style={{ color: 'var(--text-muted-color)', fontSize: '0.9rem', marginTop: 0, marginBottom: '1rem' }}>
          {pinRequired
            ? 'A PIN is set. Screens without one can watch the race but cannot change anything.'
            : 'No PIN is set, so anyone on this network can change anything — including deleting the race. Set one to stop that.'}
        </p>

        <div style={{ display: 'flex', gap: '1rem', marginBottom: '2rem' }}>
          <PinFieldRow
            id="operator_pin"
            label="Operator PIN"
            isSet={pinRequired}
            placeholder={pinRequired ? 'Set — type to change' : 'e.g. 1234'}
            what="Runs the race."
            field={operatorPin}
            onChange={setOperatorPin}
          />
          <PinFieldRow
            id="checkin_pin"
            label="Check-in PIN"
            optional
            isSet={checkinPinSet}
            placeholder={checkinPinSet ? 'Set — type to change' : 'e.g. 5678'}
            what="Registration desk: racers and check-in only."
            field={checkinPin}
            onChange={setCheckinPin}
          />
        </div>

        {/* The hint the check-in PIN was missing (#210). The role has existed
            since #15 and is documented, but nothing on the screen said what it
            is *for* — so an operator setting PINs had no cue that running the
            desk on a second device is a supported way to work. One sentence,
            not a wizard. */}
        <p data-testid="checkin-pin-hint" style={{ color: 'var(--text-muted-color)', fontSize: '0.85rem', marginTop: '-1.25rem', marginBottom: '2rem' }}>
          Running check-in on a separate tablet? Set a check-in PIN and enter it
          on that device. It can add racers and check them in, and nothing else —
          so a tablet left on the registration table cannot delete a round.
        </p>
      </section>
    ),

    tracks: (
      <section data-testid="tracks-panel">
        {sectioned ? <SectionHeading id="tracks" sectioned={sectioned} /> : <h2 style={{ marginBottom: '1rem' }}>Tracks</h2>}
        {tracks.map((track, index) => (
          <TrackCard
            key={index}
            index={index}
            track={track}
            timerModels={timerModels}
            canRemove={tracks.length > 1}
            demoMode={!!data?.initialConfig?.demoMode}
            isOperator={isOperator}
            onChange={(field, value) => handleTrackChange(index, field, value)}
            onRemove={() => removeTrack(index)}
            onLaneOutages={(laneOutages) =>
              setTracks((current) =>
                current.map((t, i) => (i === index ? { ...t, laneOutages } : t)),
              )
            }
            onRecords={(historicalRecords) =>
              setTracks((current) =>
                current.map((t, i) => (i === index ? { ...t, historicalRecords } : t)),
              )
            }
            onLaneColors={(laneColors) =>
              setTracks((current) =>
                current.map((t, i) => (i === index ? { ...t, laneColors } : t)),
              )
            }
          />
        ))}

        <button
          type="button"
          onClick={addTrack}
          className="secondary-btn"
          style={{ marginBottom: '2rem', display: 'block', width: '100%' }}
        >
          + Add Another Track
        </button>
      </section>
    ),

    // Advanced (#659) — last of the form sections, and ordinary form state
    // rather than pulled out of the form the way Backup is: nothing here is
    // destructive, so there is no misclick to guard against, only clutter to
    // keep out of an operator's first look. Debugging Mode used to sit at the
    // foot of General, which put it near the *top* of the page once the page
    // was sectioned — this was the one control here, and the section existed
    // so a later troubleshooting control had somewhere to go that was not
    // General. The Replays block (#177 stage 2) is that later control
    // (#1298) — stored clips are disk storage, not a look or a sound, so it
    // moved out of the renamed Look & sound section to sit beside Debugging
    // Mode instead.
    advanced: (
      <section aria-labelledby="settings-advanced" data-testid="advanced-panel">
        {sectioned ? <SectionHeading id="advanced" sectioned={sectioned} /> : <h2 style={{ marginBottom: '0.5rem' }}>Advanced</h2>}
        <div style={{ marginBottom: '2rem', display: 'flex', alignItems: 'center', gap: '10px' }}>
          <input
            type="checkbox"
            id="debug_mode"
            checked={debugMode}
            onChange={(e) => setDebugMode(e.target.checked)}
            style={{ width: '1.2rem', height: '1.2rem', cursor: 'pointer' }}
          />
          <label htmlFor="debug_mode" style={{ fontWeight: 'bold', cursor: 'pointer' }}>Debugging Mode</label>
          <small style={{ color: 'var(--text-muted-color)', marginLeft: 'auto' }}>When enabled, additional timer controls and logs are shown during races.</small>
        </div>
        {isEditing ? (
          replayControls
        ) : (
          // On the wizard, Advanced renders inline with no nav — the same
          // "shows the lot" page Look & sound's own disclosure exists for
          // — but unlike a theme (every picker already defaults to the
          // app's usual look), an off-by-default *storage* option sitting
          // in plain view on a section whose own blurb says "not for a
          // first look" reads as a decision the wizard is asking for. A
          // closed `<details>`, the same shape Look & sound already uses,
          // keeps it in the document (a first-timer can still meet the
          // setting) without presenting it as one more thing to answer
          // before Save Settings. Debugging Mode stays outside it — an
          // ordinary boolean with no such hazard, same reasoning as
          // "Advanced is the last form section" above.
          <details>
            <summary style={{ cursor: 'pointer', fontWeight: 'bold', marginBottom: '1rem' }}>
              Replays — keep finish-line clips on this machine
            </summary>
            <div style={{ marginTop: '1rem' }}>{replayControls}</div>
          </details>
        )}
      </section>
    ),

    privacy: (
      <section aria-labelledby="settings-privacy" data-testid="privacy-panel">
        {sectioned ? (
          <SectionHeading id="privacy" sectioned={sectioned} />
        ) : (
          <h2 style={{ marginBottom: '0.5rem' }}>Anonymous Usage Statistics</h2>
        )}
        <TelemetryPanel
          enabled={telemetryEnabled}
          envDisabled={telemetryEnvDisabled}
          lastSentAt={telemetryLastSentAt}
          isEditing={isEditing}
          disabled={!isOperator}
          onChange={setTelemetryEnabled}
        />
      </section>
    ),
  };

  return (
    <div className="container">
      {/* #959: nothing when no race is remembered — Settings has no natural
          "back" target of its own, the same as before this existed. */}
      <BackLink />
      <h1>{isEditing ? 'System Settings' : 'Initial Setup'}</h1>
      <p>{isEditing ? 'Update your racing environment settings.' : "Welcome to Trusty Track! Let's set up your racing environment."}</p>

      {error && <div style={{ color: 'var(--error)', marginBottom: '1rem', padding: '0.5rem', border: '1px solid var(--error)', borderRadius: '4px' }}>{error}</div>}

      <div className={sectioned ? 'settings-layout' : undefined}>
        {sectioned && (
          <SettingsNav sections={navSections} current={section} onSelect={setSection}>
            {/* Two links out, as ordinary entries after the sections (#959)
                rather than a separately boxed footnote — the documentation
                sends people to them by this route — "Settings → Timer
                check", "Settings → Activity log" — and each is labelled
                after the page it goes to. */}
            <Link className="settings-nav-link" to="/timer-check">Timer check &rarr;</Link>
            {/* The activity log (#219) spans every race and answers a
                question nobody asks until something has already gone wrong,
                which is why it sits with the diagnostics rather than in the
                race navigation. */}
            <Link className="settings-nav-link" to="/activity">Activity log &rarr;</Link>
          </SettingsNav>
        )}

        <div className="settings-section">
          {/* Only the form sections live inside the form. Backup does not: a
              Restore button under a submit button that says "Save Settings"
              invites exactly one kind of mistake. */}
          {(!sectioned || isFormSection(section)) && (
            <form onSubmit={handleSubmit}>
              {sectionOrder.map((id) => (
                <Fragment key={id}>{shows(id) && formSections[id as keyof typeof formSections]}</Fragment>
              ))}

              {/* #892: on the first-run wizard `isOperator` is always true —
                  there is no PIN yet, so every caller resolves as OPERATOR
                  (backend/api/auth.py) — so this only ever disables on the
                  sectioned settings page, once an install already has one
                  set. */}
              <button
                type="submit"
                className="primary-btn"
                disabled={submitting || !isOperator}
                title={!isOperator ? NEEDS_OPERATOR_PIN_MESSAGE : undefined}
                style={{ width: '100%' }}
              >
                {submitting ? 'Saving...' : 'Save Settings'}
              </button>
            </form>
          )}

          {/*
            Only once there is something to back up. On the first run this screen is
            the setup wizard, and offering to restore before the install exists
            would be offering to replace nothing.
          */}
          {isEditing && shows('backup') && (
            <section>
              <SectionHeading id="backup" sectioned={sectioned} />
              <BackupPanel isOperator={isOperator} />
            </section>
          )}

          {/*
            The wizard has no nav to hang these off, so they stay where they
            were — outside the form, because checking the timer is something
            you do before an event and must not look like a step of saving
            settings. Once the install is configured they are in the nav.
          */}
          {!sectioned && (
            <p style={{ marginTop: '1.5rem', textAlign: 'center', fontSize: '0.9rem' }}>
              <Link to="/timer-check">Timer check &rarr;</Link>
              {' · '}
              <Link to="/activity">Activity log &rarr;</Link>
            </p>
          )}
        </div>
      </div>

      <div style={{ marginTop: '3rem', paddingTop: '1rem', borderTop: '1px solid var(--divider-color)', textAlign: 'center', fontSize: '0.85rem', color: 'var(--text-muted-color)' }}>
        <p>
          {/* Built from the git hash, so it changes on every commit. The
              documentation screenshots hide it by this test id, the same one
              the navigation bar's stamp carries. */}
          <span data-testid="app-version">Trusty Track v{data?.initialConfig?.version || '0.0.0'}</span> &bull;
          <a
            href="https://github.com/dknowles2/trusty-track"
            target="_blank"
            rel="noopener noreferrer"
            style={{ marginLeft: '0.5rem', color: 'var(--primary)', textDecoration: 'none' }}
          >
            GitHub
          </a>
        </p>
      </div>
    </div>
  );
}
