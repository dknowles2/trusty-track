import { gql } from 'urql';

export const LeaderboardSubscription = gql`
  subscription LeaderboardSubscription($raceId: Int!) {
    leaderboard(raceId: $raceId) {
      racerId
      firstName
      lastName
      carNumber
      racingGroupId
      racingGroupName
      racingGroupDivision
      # A racer's own unit — "Pack 12" (#1076, stage 1). Absent on every
      # racer at an ordinary single-pack race.
      homeUnit
      score
      heatsCompleted
      # How many of heatsCompleted were an actual DNF rather than a genuine
      # slow finish (#898) — see scoringStrategyText.ts's dnfAnnotation.
      dnfCount
      racerImageUrl
      rank
      resolvedBy
      dropWorstRunsApplied
    }
  }
`;

export const OnDeckSubscription = gql`
  subscription OnDeckSubscription($raceId: Int!) {
    onDeck(raceId: $raceId) {
      id
      heatNumber
      globalHeatNumber
      roundNumber
      roundName
      # Non-null only for a run-off heat whose tie is still live (#550) —
      # both "is this a run-off" and "what to announce" in one field, see
      # runOff.ts's runOffAnnouncement.
      runOffPlacement
      lanes {
        lane
        racerId
        placeholderSlot
      }
    }
  }
`;

export const CurrentlyRacingSubscription = gql`
  subscription CurrentlyRacingSubscription($raceId: Int!) {
    currentlyRacing(raceId: $raceId) {
      id
      heatNumber
      globalHeatNumber
      roundNumber
      roundName
      runOffPlacement
      lanes {
        lane
        racerId
        placeholderSlot
      }
    }
  }
`;

export const TimingStatsSubscription = gql`
  subscription TimingStatsSubscription($raceId: Int!) {
    timingStats(raceId: $raceId) {
      heatId
      recordedAt
      roundName
      heatNumber
      globalHeatNumber
      lanes {
        laneNumber
        racerName
        carName
        time
        place
        racerImageUrl
        carImageUrl
        scaleMph
      }
      recordBreak {
        newSeconds
        newHolder
        previousSeconds
        previousHolder
        previousRaceName
      }
    }
  }
`;

export const ActiveFreeRaceHeatSubscription = gql`
  subscription ActiveFreeRaceHeatSubscription($raceId: Int!) {
    activeFreeRaceHeat(raceId: $raceId) {
      id
      createdAt
      lanes {
        lane
        racerId
      }
    }
  }
`;

/**
 * What this screen should show (#174).
 *
 * Subscribing is also how the display registers: it holds no PIN and is a
 * VIEWER, so it can make no mutation — and the display is the thing being
 * told, not the thing asking.
 */
export const DisplayAssignmentSubscription = gql`
  subscription DisplayAssignment($displayId: String!, $raceId: Int!, $role: DisplayRole) {
    displayAssignment(displayId: $displayId, raceId: $raceId, role: $role) {
      displayId
      name
      view
      cycleSeconds
      scrollBehavior
      showCheckedIn
      qrTarget
      showStandingsTicker
      # Whether this screen plays a heat's replay clip after its results
      # overlay (#177 stage 1b) — the per-display rider assignDisplay's
      # own replays argument sets.
      replays
      # A camera is a display with a role (#177 stage 1a) — the /camera
      # page opens this exact subscription with role: CAMERA, so it needs
      # the same three camera-only fields an ordinary screen never reads.
      role
      trackId
      lastClipAt
      # A camera's own place among several (#177 stage 4) — read here too,
      # even though only the operator's Displays panel edits it, so an
      # already-open camera page's own subscription reflects a reorder made
      # from another tab without needing a reconnect.
      cameraOrder
      description
      pacedByAPerson
      connected
      assigned
      raceId
      slideSeq
      slideDelta
      identifySeq
      displayThemeSetting
    }
  }
`;

/** The operator's list of screens, updating as they come and go. */
export const DisplaysSubscription = gql`
  subscription Displays($raceId: Int!) {
    displays(raceId: $raceId) {
      displayId
      name
      view
      cycleSeconds
      scrollBehavior
      showCheckedIn
      qrTarget
      showStandingsTicker
      replays
      role
      trackId
      lastClipAt
      cameraOrder
      description
      pacedByAPerson
      connected
      assigned
      raceId
      slideSeq
      slideDelta
      identifySeq
    }
  }
`;

export const DISPLAYS_QUERY = gql`
  query GetDisplays($raceId: Int!) {
    displays(raceId: $raceId) {
      displayId
      name
      view
      cycleSeconds
      scrollBehavior
      showCheckedIn
      qrTarget
      showStandingsTicker
      replays
      role
      trackId
      lastClipAt
      cameraOrder
      description
      pacedByAPerson
      connected
      assigned
      raceId
      slideSeq
      slideDelta
      identifySeq
    }
  }
`;

/**
 * This machine's own LAN address(es), for the `QRCODE` display view (#614)
 * and for the Displays panel's own "connect a screen" step (#723) — the
 * same query the Awards page's ballot share step already asks, under a
 * distinct operation name since every document in the app needs one.
 * `window.location.origin` is `localhost` on the machine running Trusty
 * Track, which no phone in the room can open; `mdnsHostname` (#723) rides
 * alongside it — see `features/core/shareAddress.ts`.
 */
export const NETWORK_ADDRESSES_QUERY = gql`
  query ObservationNetworkAddresses {
    networkAddresses
    mdnsHostname
  }
`;

/**
 * Whether this race has any awards, for the operator's list of screens.
 *
 * Only the count matters — the ceremony is offered as a view for a screen
 * once there is something to announce. Asked for separately rather than
 * added to the Race Control query it sits inside: the panel is the only
 * thing that wants it, and it is re-read every time that tab is opened,
 * which is what makes an award added a minute ago show up here.
 */
/**
 * Also carries `hasRecordedTimes` (#1329) — the Displays picker's own
 * signpost for `TIMING`/`CYCLE` (`viewOptionsFor`), the sibling of the
 * ceremony's `awards.length > 0` gate just above it. This panel does not
 * query `raceStats` at all, so this is where it reads the same
 * server-computed fact that query's own `hasRecordedTimes` field carries,
 * rather than a second round trip for one boolean.
 */
export const RACE_AWARD_COUNT_QUERY = gql`
  query RaceAwardCount($raceId: Int!) {
    race(raceId: $raceId) {
      id
      hasRecordedTimes
      awards {
        id
      }
    }
  }
`;

/**
 * The race's own track (#1254) — the Displays panel's "Connect a camera"
 * block defaults its track preset to this one, when it names a track this
 * race's tracks list still holds, before falling back to the first. Asked
 * for separately, the same reasoning `RACE_AWARD_COUNT_QUERY` gives: the
 * panel is the only thing that wants it.
 */
export const RACE_TRACK_QUERY = gql`
  query RaceTrackForCameraPreset($raceId: Int!) {
    race(raceId: $raceId) {
      id
      trackId
    }
  }
`;

/**
 * A rerolled name suggestion for one display's rename form (#521).
 *
 * Goes through the server's `whimsical_name` walk against the race's other
 * display names, rather than a second, hand-copied word list on the
 * frontend that cannot see them — which is how the reroll used to be able
 * to hand back a name a second screen was already using. `avoid` is the
 * draft currently sitting in the input, so pressing the die again does not
 * return the same word twice.
 */
export const SUGGEST_DISPLAY_NAME = gql`
  query SuggestDisplayName($displayId: String!, $avoid: String) {
    suggestDisplayName(displayId: $displayId, avoid: $avoid)
  }
`;

export const ASSIGN_DISPLAY = gql`
  mutation AssignDisplay(
    $displayId: String!
    $view: DisplayView!
    $cycleSeconds: Int
    $scrollBehavior: ScrollBehavior
    $showCheckedIn: Boolean
    $qrTarget: QRTarget
    $showStandingsTicker: Boolean
    $replays: Boolean
  ) {
    assignDisplay(
      displayId: $displayId
      view: $view
      cycleSeconds: $cycleSeconds
      scrollBehavior: $scrollBehavior
      showCheckedIn: $showCheckedIn
      qrTarget: $qrTarget
      showStandingsTicker: $showStandingsTicker
      replays: $replays
    ) {
      displayId
      view
      cycleSeconds
      scrollBehavior
      showCheckedIn
      qrTarget
      showStandingsTicker
      replays
      description
      pacedByAPerson
      connected
      name
      raceId
    }
  }
`;

/**
 * Tell a camera which track's timer it should listen to (#177 stage 1a/1b).
 *
 * Operator-only, the same bucket as every other display mutation — a camera
 * holds no PIN and makes no GraphQL call of its own, so this travels the
 * Displays panel's own per-row track picker rather than the camera page
 * choosing for itself.
 */
export const SET_CAMERA_TRACK = gql`
  mutation SetCameraTrack($displayId: String!, $trackId: Int!) {
    setCameraTrack(displayId: $displayId, trackId: $trackId) {
      displayId
      trackId
    }
  }
`;

/**
 * Tell a camera where its clip plays among several (#177 stage 4) —
 * replacing stage 1's client-only alphabetical `orderClipsByCameraId`
 * with an operator-controllable order the server itself sorts by
 * (`heatReplay`/`Heat.replays`, `_order_replay_clips`). The Displays
 * panel's own ↑/↓ per camera row is the only caller.
 */
export const SET_CAMERA_ORDER = gql`
  mutation SetCameraOrder($displayId: String!, $order: Int!) {
    setCameraOrder(displayId: $displayId, order: $order) {
      displayId
      cameraOrder
    }
  }
`;

/**
 * The current heat's replay clips, as cameras upload them (#177 stage 1b).
 *
 * A snapshot channel, not a delta — see `.claude/rules/displays.md`'s "A
 * camera is a display with a role" for why the default bounded pub/sub
 * queue is safe here. `Observation.tsx` keys a payload by `heatId` +
 * `recordedAt` through the same `observeHeatResult` edge-detector the
 * results overlay already uses (`resultsOverlay.ts`), rather than trusting
 * the subscription's own opening payload.
 */
export const HeatReplaySubscription = gql`
  subscription HeatReplay($raceId: Int!) {
    heatReplay(raceId: $raceId) {
      heatId
      recordedAt
      clips {
        cameraId
        url
        durationMs
        t0OffsetMs
      }
    }
  }
`;

export const ADVANCE_DISPLAY = gql`
  mutation AdvanceDisplay($displayId: String!, $delta: Int!) {
    advanceDisplay(displayId: $displayId, delta: $delta) {
      displayId
      slideSeq
      slideDelta
    }
  }
`;

/**
 * Ask a display to flash its own name (#495) — the operator's row-level
 * "which screen is this" button. A step, not a state: `identifySeq` is what
 * the screen compares itself against, the same shape as `ADVANCE_DISPLAY`.
 */
export const IDENTIFY_DISPLAY = gql`
  mutation IdentifyDisplay($displayId: String!) {
    identifyDisplay(displayId: $displayId) {
      displayId
      identifySeq
    }
  }
`;

export const RENAME_DISPLAY = gql`
  mutation RenameDisplay($displayId: String!, $name: String!) {
    renameDisplay(displayId: $displayId, name: $name) {
      displayId
      name
      view
      cycleSeconds
      scrollBehavior
      showCheckedIn
      qrTarget
      showStandingsTicker
      description
      pacedByAPerson
      connected
      assigned
      raceId
      slideSeq
      slideDelta
      identifySeq
    }
  }
`;

export const FORGET_DISPLAY = gql`
  mutation ForgetDisplay($displayId: String!) {
    forgetDisplay(displayId: $displayId)
  }
`;

/**
 * Display scenes (#613) — one name that reconfigures every screen in the
 * room at once. See `.claude/rules/displays.md`'s "Scenes" section. Each
 * document spells out `SceneDisplayAssignment`'s fields in full rather than
 * sharing a fragment string — codegen's document loader parses these
 * statically, not by running the module, so a `${...}` interpolation reads
 * as literal (invalid) GraphQL text rather than the field list it names at
 * runtime.
 */
export const SCENES_QUERY = gql`
  query GetScenes($raceId: Int!) {
    scenes(raceId: $raceId) {
      id
      raceId
      name
      assignments {
        displayId
        displayName
        view
        cycleSeconds
        scrollBehavior
        showCheckedIn
        qrTarget
        showStandingsTicker
      }
    }
  }
`;

export const SCENE_PRESETS_QUERY = gql`
  query GetScenePresets {
    scenePresets {
      key
      label
    }
  }
`;

export const CREATE_SCENE = gql`
  mutation CreateScene($raceId: Int!, $name: String!) {
    createScene(raceId: $raceId, name: $name) {
      id
      raceId
      name
      assignments {
        displayId
        displayName
        view
        cycleSeconds
        scrollBehavior
        showCheckedIn
        qrTarget
        showStandingsTicker
      }
    }
  }
`;

export const RENAME_SCENE = gql`
  mutation RenameScene($id: Int!, $name: String!) {
    renameScene(id: $id, name: $name) {
      id
      name
    }
  }
`;

export const DELETE_SCENE = gql`
  mutation DeleteScene($id: Int!) {
    deleteScene(id: $id)
  }
`;

export const UPDATE_SCENE_DISPLAY = gql`
  mutation UpdateSceneDisplay(
    $sceneId: Int!
    $displayId: String!
    $displayName: String!
    $view: DisplayView!
    $cycleSeconds: Int
    $scrollBehavior: ScrollBehavior
    $showCheckedIn: Boolean
    $qrTarget: QRTarget
    $showStandingsTicker: Boolean
  ) {
    updateSceneDisplay(
      sceneId: $sceneId
      displayId: $displayId
      displayName: $displayName
      view: $view
      cycleSeconds: $cycleSeconds
      scrollBehavior: $scrollBehavior
      showCheckedIn: $showCheckedIn
      qrTarget: $qrTarget
      showStandingsTicker: $showStandingsTicker
    ) {
      id
      name
      assignments {
        displayId
        displayName
        view
        cycleSeconds
        scrollBehavior
        showCheckedIn
        qrTarget
        showStandingsTicker
      }
    }
  }
`;

export const REMOVE_SCENE_DISPLAY = gql`
  mutation RemoveSceneDisplay($sceneId: Int!, $displayId: String!) {
    removeSceneDisplay(sceneId: $sceneId, displayId: $displayId) {
      id
      name
      assignments {
        displayId
        displayName
        view
        cycleSeconds
        scrollBehavior
        showCheckedIn
        qrTarget
        showStandingsTicker
      }
    }
  }
`;

export const APPLY_SCENE = gql`
  mutation ApplyScene($sceneId: Int!) {
    applyScene(sceneId: $sceneId) {
      sceneId
      appliedCount
      skippedCount
      outcomes {
        displayId
        displayName
        applied
      }
    }
  }
`;

export const APPLY_SCENE_PRESET = gql`
  mutation ApplyScenePreset($raceId: Int!, $preset: ScenePreset!) {
    applyScenePreset(raceId: $raceId, preset: $preset) {
      sceneId
      appliedCount
      skippedCount
      outcomes {
        displayId
        displayName
        applied
      }
    }
  }
`;
