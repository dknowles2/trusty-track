/**
 * The awards a race hands out, and who has won them (#170).
 *
 * Listed in presentation order, because that is the order they get announced
 * in and reordering them is most of what an operator does here after the first
 * time. A speed award shows its rule and its current holder side by side, which
 * is the reassurance that matters: "Fastest Wolf — Ada Lovelace" is how you
 * know the standings agree with the trophy you are about to hand over.
 */

import { useEffect, useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useMutation, useQuery } from 'urql';
import { Icon } from '@mdi/react';
import {
  mdiArrowDown,
  mdiArrowUp,
  mdiDotsHorizontal,
  mdiOpenInNew,
  mdiPencil,
  mdiTrashCan,
  mdiTrophyOutline,
} from '@mdi/js';
import { useNarrowViewport } from '../../core/hooks/useNarrowViewport';
import Modal from '../../../components/ui/Modal';
import StatusBanner from '../../../components/ui/StatusBanner';
import { useAlert } from '../../../context/AlertContext';
import { useRunMutation } from '../../../context/runMutation';
import { useTerminology } from '../../../context/TerminologyContext';
import { errorText } from '../../../utils/errors';
import AwardArtwork from '../artwork';
import { carLabel, describeSpeedAward, duplicateOfNote, racerLabel, rollDownNote } from '../awardText';
import AwardForm, { AwardDraft } from '../components/AwardForm';
import BallotShare from '../components/BallotShare';
import {
  CREATE_AWARD_MUTATION,
  DELETE_AWARD_MUTATION,
  RACE_AWARDS_QUERY,
  REORDER_AWARDS_MUTATION,
  SEED_CHAMPIONSHIP_AWARDS_MUTATION,
  UPDATE_AWARD_MUTATION,
  UPDATE_RACE_VOTING_MUTATION,
} from '../graphql/queries';
import type {
  CreateAwardMutation,
  CreateAwardMutationVariables,
  DeleteAwardMutation,
  DeleteAwardMutationVariables,
  RaceAwardsQuery,
  RaceAwardsQueryVariables,
  ReorderAwardsMutation,
  ReorderAwardsMutationVariables,
  SeedChampionshipAwardsMutation,
  SeedChampionshipAwardsMutationVariables,
  UpdateAwardMutation,
  UpdateAwardMutationVariables,
  UpdateRaceVotingMutation,
  UpdateRaceVotingMutationVariables,
} from '../../../gql/operations';
import { readAppTheme } from '../../../theming/appTheme';
import { themeByKey } from '../../../theming/themes';
import DocsLink from '../../../components/ui/DocsLink';
import RaceViewHeading from '../../core/components/RaceViewHeading';
import { RACE_LOCKED_MESSAGE } from '../../core/raceLockMessage';
import { useRole } from '../../core/hooks/useRole';
import { NEEDS_OPERATOR_PIN_MESSAGE } from '../../core/roleMessage';

type VoteTallyRow = {
  racerId: number;
  voteCount: number;
  racer?: { id: number; carNumber?: number | null; carName?: string | null } | null;
};

type AwardRow = {
  id: number;
  name: string;
  kind: string;
  source?: string | null;
  place?: number | null;
  racingGroupId?: number | null;
  fromBottom?: boolean | null;
  artworkKey?: string | null;
  votable?: boolean | null;
  /** A `SPEED` award whose place is a tie the tiebreak chain did not settle
   * (#540) — always false for `SPECIAL`, which has no place to contest. */
  placeContested?: boolean | null;
  voteTally?: VoteTallyRow[] | null;
  recipient?: {
    id: number;
    firstName: string;
    lastName: string;
    carNumber?: number | null;
    racerImageUrl?: string | null;
  } | null;
  /** The roll-down's own provenance (#615) — see `awardText.rollDownNote`
   * and `duplicateOfNote`. All three are the isolated per-award answer
   * (no explanation) whenever `Race.oneTrophyPerRacer` is off. */
  position?: number | null;
  passedOver?: {
    racer?: { firstName: string; lastName: string; carNumber?: number | null } | null;
    award?: { name: string } | null;
  }[] | null;
  duplicateOf?: { id: number; name: string } | null;
};

export default function Awards() {
  const { raceId } = useParams<{ raceId: string }>();
  const id = parseInt(raceId || '0');
  const { showConfirm } = useAlert();
  const runMutation = useRunMutation();
  const { groupLower, orgLower, vehicleLower, vehiclesLower } = useTerminology();

  // The App surface's own theme (#498), read once per render — this device's
  // `localStorage`, never the server. Under the Lights is the only one of
  // the seven where this matters: its Awards list sits on a dark
  // background, and without this every trophy's outline was drawn in the
  // App's blue against a background nearly the same colour (the exact bug
  // `variant` exists to prevent, just relocated from a hardcoded literal to
  // a hardcoded assumption about which theme was active).
  const appIsDark = themeByKey(readAppTheme()).app.isDark;

  const [result, refetch] = useQuery<RaceAwardsQuery, RaceAwardsQueryVariables>({
    query: RACE_AWARDS_QUERY,
    variables: { raceId: id },
    pause: !id || isNaN(id),
  });
  const [, createAward] = useMutation<CreateAwardMutation, CreateAwardMutationVariables>(CREATE_AWARD_MUTATION);
  const [, updateAward] = useMutation<UpdateAwardMutation, UpdateAwardMutationVariables>(UPDATE_AWARD_MUTATION);
  const [, deleteAward] = useMutation<DeleteAwardMutation, DeleteAwardMutationVariables>(DELETE_AWARD_MUTATION);
  const [, reorderAwards] = useMutation<ReorderAwardsMutation, ReorderAwardsMutationVariables>(REORDER_AWARDS_MUTATION);
  const [, updateRaceVoting] = useMutation<UpdateRaceVotingMutation, UpdateRaceVotingMutationVariables>(
    UPDATE_RACE_VOTING_MUTATION,
  );
  const [, seedChampionshipAwards] = useMutation<
    SeedChampionshipAwardsMutation,
    SeedChampionshipAwardsMutationVariables
  >(SEED_CHAMPIONSHIP_AWARDS_MUTATION);

  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<AwardRow | null>(null);
  // #1148: under 768px the bottom tab bar already names this page, so the
  // "Awards" heading is dropped, and Present/Print certificates — used far
  // less often than Add an award — move into a small overflow so the row
  // is one compact line rather than three buttons wrapping onto their own.
  const mobileChrome = useNarrowViewport(768);
  const [awardsMenuOpen, setAwardsMenuOpen] = useState(false);

  useEffect(() => {
    if (!awardsMenuOpen) return;
    const handleClickOutside = (event: MouseEvent) => {
      const target = event.target as Element;
      if (target.closest('.dropdown')) return;
      setAwardsMenuOpen(false);
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, [awardsMenuOpen]);

  const race = result.data?.race;
  const awards: AwardRow[] = useMemo(() => race?.awards ?? [], [race]);
  const rounds = race?.rounds ?? [];
  const racingGroups = race?.racingGroups ?? [];
  const racers = race?.racers ?? [];
  const votingOpen = race?.votingOpen ?? false;
  const raceLocked = race?.isLocked ?? false;
  // The empty-state seeding button (#1082): shown once a championship round
  // exists to seed from and the race has no SPEED award yet — the same
  // guard `seed_championship_awards` itself checks, so a judged-only race
  // (Best Paint added before the wizard ran) still offers it, not only a
  // race with no awards at all.
  const hasSpeedAward = awards.some((award) => award.kind === 'SPEED');
  const hasChampionshipRound = rounds.some((round: { advancementSource?: string | null }) =>
    Boolean(round.advancementSource),
  );
  const canSeedChampionshipAwards = !hasSpeedAward && hasChampionshipRound;
  const championshipTrophies = race?.championshipTrophies ?? 0;
  const lockedTitle = RACE_LOCKED_MESSAGE;
  // #892: every mutation this page runs — createAward, updateAward,
  // deleteAward, reorderAwards, updateRaceVoting (via updateRace) — is
  // operator-only (backend/api/auth.py's OPERATOR_ONLY_MUTATIONS). A
  // check-in tablet or an unauthenticated display used to see Add an
  // award, Edit, Delete, reorder and Open/Close voting fully enabled and
  // find out only from a refused mutation. `castVote` on the voting ballot
  // itself (VotingBallot.tsx) is the deliberate exception — that page is
  // the one a VIEWER is meant to reach with no PIN, and stays untouched.
  const { isOperator } = useRole();
  const operatorTitle = raceLocked ? lockedTitle : !isOperator ? NEEDS_OPERATOR_PIN_MESSAGE : undefined;
  const operatorDisabled = raceLocked || !isOperator;
  // Opening voting with nothing votable hands out a ballot with nothing on
  // it — the operator finds out from an empty screen a parent is looking at,
  // rather than here (#947). Closing is never gated on this: voting may
  // already be open from when an award *was* votable, and turning every
  // award judged-only again must not strand the toggle stuck on.
  const anyVotable = awards.some((award) => award.votable);
  const votingBlockedTitle =
    'No award is open to votes — turn on "Let people vote for this" on a judged award first.';
  const votingDisabled = operatorDisabled || (!votingOpen && !anyVotable);
  const votingTitle = operatorTitle ?? (!votingOpen && !anyVotable ? votingBlockedTitle : undefined);
  // The ballot shows every car's photo (or a gray placeholder where there is
  // none) beside a name and number — for an award about the car's looks, a
  // room of placeholders is worse than no ballot at all (#419). The operator
  // sees this before opening voting, not after a parent notices.
  const missingPhotoCount = racers.filter(
    (racer: { carImageUrl?: string | null }) => !racer.carImageUrl,
  ).length;

  if (!raceId || isNaN(id)) return <div>Race not found.</div>;

  const asInput = (draft: AwardDraft) => ({
    name: draft.name,
    kind: draft.kind,
    source: draft.kind === 'SPEED' ? draft.source : null,
    place: draft.kind === 'SPEED' ? draft.place : null,
    fromBottom: draft.kind === 'SPEED' ? draft.fromBottom : false,
    racingGroupId: draft.kind === 'SPEED' ? draft.racingGroupId : null,
    racerId: draft.kind === 'SPECIAL' ? draft.racerId : null,
    // A SPEED award's key comes from its rule server-side (crud
    // ._set_speed_artwork_key) regardless of what is sent — this is only
    // meaningful for SPECIAL, same as racerId above.
    artworkKey: draft.kind === 'SPECIAL' ? draft.artworkKey : null,
    // Forced false server-side for SPEED regardless of what is sent
    // (crud._clear_fields_of_other_kind) — same shape as artworkKey above.
    votable: draft.kind === 'SPECIAL' ? draft.votable : false,
  });

  const toggleVoting = async () => {
    const response = await runMutation(
      updateRaceVoting,
      { id, race: { votingOpen: !votingOpen } },
      'Voting could not be changed.',
    );
    if (!response) return;
    refetch({ requestPolicy: 'network-only' });
  };

  const applyTallyWinner = async (award: AwardRow, racerId: number) => {
    const response = await runMutation(
      updateAward,
      {
        id: award.id,
        award: {
          name: award.name,
          kind: 'SPECIAL',
          racerId,
          artworkKey: award.artworkKey ?? null,
          votable: award.votable ?? false,
        },
      },
      'The winner could not be set.',
    );
    if (!response) return;
    refetch({ requestPolicy: 'network-only' });
  };

  const handleSeedChampionshipAwards = async () => {
    const response = await runMutation(
      seedChampionshipAwards,
      { raceId: id },
      'The championship trophies could not be added.',
    );
    if (!response) return;
    refetch({ requestPolicy: 'network-only' });
  };

  const handleCreate = async (draft: AwardDraft) => {
    const response = await runMutation(
      createAward,
      { raceId: id, award: asInput(draft) },
      'The award could not be added.',
    );
    if (!response) return;
    setAdding(false);
    refetch({ requestPolicy: 'network-only' });
  };

  const handleUpdate = async (draft: AwardDraft) => {
    if (!editing) return;
    const response = await runMutation(
      updateAward,
      { id: editing.id, award: asInput(draft) },
      'The award could not be saved.',
    );
    if (!response) return;
    setEditing(null);
    refetch({ requestPolicy: 'network-only' });
  };

  const handleDelete = async (award: AwardRow) => {
    const confirmed = await showConfirm(
      `Remove “${award.name}” from this race's awards?`,
      'Delete award',
      'Delete',
      'danger',
    );
    if (!confirmed) return;
    const response = await runMutation(
      deleteAward,
      { id: award.id },
      'The award could not be removed.',
    );
    if (!response) return;
    refetch({ requestPolicy: 'network-only' });
  };

  const move = async (index: number, direction: -1 | 1) => {
    const target = index + direction;
    if (target < 0 || target >= awards.length) return;
    const order = awards.map((a) => a.id);
    [order[index], order[target]] = [order[target], order[index]];
    const response = await runMutation(
      reorderAwards,
      { raceId: id, awardIds: order },
      'The awards could not be reordered.',
    );
    if (!response) return;
    refetch({ requestPolicy: 'network-only' });
  };

  // Present and Print certificates, shared by the desktop row below and the
  // mobile overflow (#1148) — both disabled with the identical reason on a
  // race with no awards yet, rather than offered to disappoint (#790).
  const presentAction = awards.length > 0 ? (
    <button
      type="button"
      className="secondary-btn"
      onClick={() => {
        setAwardsMenuOpen(false);
        window.open(`/race/${id}/awards/present`, '_blank', 'noopener');
      }}
      style={{ display: 'flex', alignItems: 'center', gap: '0.3rem' }}
    >
      Present
      <Icon path={mdiOpenInNew} size={0.6} />
    </button>
  ) : (
    <button
      type="button"
      className="secondary-btn"
      disabled
      title="Add an award first."
    >
      Present
    </button>
  );
  const printCertificatesAction = awards.length > 0 ? (
    <Link
      to={`/race/${id}/print/certificates`}
      className="secondary-btn"
      onClick={() => setAwardsMenuOpen(false)}
    >
      Print certificates
    </Link>
  ) : (
    <button
      type="button"
      className="secondary-btn"
      disabled
      title="Add an award first."
    >
      Print certificates
    </button>
  );

  return (
    <div className="container" style={{ padding: '2rem' }}>
      <div style={{ borderBottom: '1px solid var(--divider-color)', paddingBottom: '1rem', marginBottom: mobileChrome ? '1rem' : '2rem' }}>
        {/* #1296/#1297: the heading — title, Locked badge, docs link — is
            `RaceViewHeading`'s own job now, hidden under 768px same as every
            other race view; `docsInOverflow` is what keeps it from also
            drawing a second `?` at this width, since "Awards guide" already
            lives in `awards-more-menu` below. Present/Print certificates —
            reached for far less often than Add an award — still move into
            that same small overflow so the row stays one compact line
            rather than three buttons, two of which wrapped their labels. */}
        <RaceViewHeading
          title="Awards"
          locked={raceLocked}
          docsKey="awards"
          docsInOverflow
          testId="awards-heading"
          actions={
            mobileChrome ? (
              <>
                <div className="dropdown" style={{ position: 'relative' }}>
                  <button
                    type="button"
                    className="secondary-btn"
                    onClick={() => setAwardsMenuOpen(o => !o)}
                    aria-label="More award actions"
                    aria-expanded={awardsMenuOpen}
                    data-testid="awards-more-menu"
                    style={{ display: 'flex', alignItems: 'center', padding: '6px 10px' }}
                  >
                    <Icon path={mdiDotsHorizontal} size={0.8} />
                  </button>
                  {awardsMenuOpen && (
                    <div className="dropdown-content" style={{ display: 'block' }}>
                      {presentAction}
                      {printCertificatesAction}
                      <DocsLink docsKey="awards" label="Awards guide" />
                    </div>
                  )}
                </div>
                <button
                  type="button"
                  className="primary-btn"
                  onClick={() => setAdding(true)}
                  disabled={operatorDisabled}
                  title={operatorTitle}
                >
                  Add an award
                </button>
              </>
            ) : (
              <>
                {/* Opens the ceremony in a new tab, the same way Launch Projector
                    Mode does — the docs already tell the operator to run the
                    ceremony on the projector machine, and the chrome-hiding route
                    had no way back from an operator's own tab except the browser's
                    Back button, which a kiosk or a full-screen tablet may not have
                    (#955). It is still an ordinary route underneath, so it is also
                    the address to point a projector at directly. */}
                {presentAction}
                {/* The certificate print page, next to the ceremony route it pairs
                    with — one is for the room, the other for the wall afterward. */}
                {printCertificatesAction}
                <button
                  type="button"
                  className="primary-btn"
                  onClick={() => setAdding(true)}
                  disabled={operatorDisabled}
                  title={operatorTitle}
                >
                  Add an award
                </button>
              </>
            )
          }
        />
      </div>

      {raceLocked && (
        <StatusBanner tone="neutral" style={{ marginBottom: '1.5rem' }}>
          {lockedTitle}
        </StatusBanner>
      )}

      {canSeedChampionshipAwards && (
        <StatusBanner tone="neutral" style={{ marginBottom: '1.5rem' }}>
          <span>This race has a championship round, but no speed award yet.</span>
          <button
            type="button"
            className="primary-btn"
            onClick={handleSeedChampionshipAwards}
            disabled={operatorDisabled}
            title={operatorTitle}
          >
            Add the {championshipTrophies} championship{' '}
            {championshipTrophies === 1 ? 'trophy' : 'trophies'}
          </button>
        </StatusBanner>
      )}

      {awards.length > 0 && (
        <StatusBanner tone={votingOpen ? 'active' : 'neutral'} style={{ marginBottom: '1.5rem' }}>
          <button
            type="button"
            className={votingOpen ? 'secondary-btn' : 'primary-btn'}
            onClick={toggleVoting}
            disabled={votingDisabled}
            title={votingTitle}
          >
            {votingOpen ? 'Close voting' : 'Open voting'}
          </button>
          <strong>Voting is {votingOpen ? 'open' : 'closed'}</strong>
          {votingOpen && <BallotShare raceId={id} />}
          {missingPhotoCount > 0 && (
            <span style={{ flexBasis: '100%', color: 'var(--warning-alt-color)' }}>
              {missingPhotoCount} of {racers.length} {vehiclesLower} have no photo — voters
              will see the {vehicleLower}'s number instead. <Link to={`/race/${id}`}>Upload photos</Link> from
              the roster.
            </span>
          )}
        </StatusBanner>
      )}

      {result.fetching && awards.length === 0 && <p>Loading…</p>}
      {result.error && (
        <p style={{ color: 'var(--error)' }}>
          {errorText(result.error, 'The awards could not be loaded.')}
        </p>
      )}

      {!result.fetching && awards.length === 0 && (
        <div
          data-testid="awards-empty"
          style={{ textAlign: 'center', padding: '3rem 1rem', color: 'var(--text-muted-color)' }}
        >
          <Icon path={mdiTrophyOutline} size={2} color="var(--input-border-color)" />
          <p style={{ marginTop: '1rem' }}>
            No awards yet. Add the ones your {orgLower} hands out — Best Paint and Most
            Original as well as the fast ones.
          </p>
          {/* The corner button above is the only way forward otherwise —
              away from the text telling you to use it (#790). Same
              accessible name as that corner button, on purpose
              (Awards.test.tsx pins there being two "Add an award" buttons
              here) — `awards-empty` is how a caller (an e2e spec, say)
              tells the two apart without relying on DOM order (#1334). */}
          <button
            type="button"
            className="primary-btn"
            onClick={() => setAdding(true)}
            disabled={operatorDisabled}
            title={operatorTitle}
          >
            Add an award
          </button>
        </div>
      )}

      <ol
        data-testid="awards-list"
        style={{ listStyle: 'none', padding: 0, margin: 0, display: 'grid', gap: '0.75rem' }}
      >
        {awards.map((award, index) => (
          <li
            key={award.id}
            style={{
              display: 'flex',
              flexDirection: 'column',
              gap: '0.6rem',
              padding: '0.85rem 1rem',
              border: '1px solid var(--border-color)',
              borderRadius: '12px',
              background: 'var(--surface-color)',
            }}
          >
          {/* No `flexWrap` here — reorder arrows, artwork, name, recipient,
              edit and delete in one unwrapped row let `minWidth: 0` on the
              name block shrink to nothing at phone width, wrapping every
              word of a long name onto its own line while Edit/Delete were
              pushed past the viewport edge (#950). `.award-row-main`'s
              media rule in index.css turns wrapping on below 768px, where
              it is needed; nothing here changes at desktop widths.

              Below 600px the row stacks onto four lines instead (#996):
              name + artwork, description, recipient, controls. That needs
              the name and its description to become independent flex
              items — `.award-row-name` switches to `display: contents` at
              that width so its two children (`.award-row-name-text`,
              `.award-row-desc`) join the row directly, each pinned to its
              own line with `flex-basis: 100%` — while staying nested,
              inert wrapper divs at every wider width, which is what keeps
              desktop pixel-identical to before. See index.css. */}
          <div className="award-row-main" style={{ display: 'flex', alignItems: 'center', gap: '1rem' }}>
            <div className="award-row-arrows" style={{ display: 'flex', flexDirection: 'column' }}>
              <button
                type="button"
                className="secondary-btn"
                aria-label={`Move ${award.name} earlier`}
                disabled={index === 0 || operatorDisabled}
                onClick={() => move(index, -1)}
                style={{ padding: '2px 6px' }}
              >
                <Icon path={mdiArrowUp} size={0.7} />
              </button>
              <button
                type="button"
                className="secondary-btn"
                aria-label={`Move ${award.name} later`}
                disabled={index === awards.length - 1 || operatorDisabled}
                onClick={() => move(index, 1)}
                style={{ padding: '2px 6px' }}
              >
                <Icon path={mdiArrowDown} size={0.7} />
              </button>
            </div>

            {award.artworkKey && (
              <div className="award-row-artwork">
                <AwardArtwork
                  artworkKey={award.artworkKey}
                  size={32}
                  variant={appIsDark ? 'dark' : 'light'}
                />
              </div>
            )}

            <div className="award-row-name" style={{ flex: 1, minWidth: 0 }}>
              <div className="award-row-name-text">
                <strong>{award.name}</strong>
              </div>
              <div className="award-row-desc">
                <div style={{ color: 'var(--text-muted-color)', fontSize: '0.9rem' }}>
                  {award.kind === 'SPEED'
                    ? describeSpeedAward(award, rounds, racingGroups, groupLower)
                    : 'Chosen by the judges'}
                </div>
                {/* The roll-down's own explanation (#615) — a trophy that
                    did not go to the standings' own Nth place, or a judged
                    pick that collides with a speed trophy the same racer
                    already holds. Neither fires while
                    `Race.oneTrophyPerRacer` is off. */}
                {(() => {
                  const note =
                    award.kind === 'SPEED'
                      ? rollDownNote(award, award.position, award.passedOver ?? [])
                      : duplicateOfNote(award.duplicateOf);
                  return note ? (
                    <div style={{ color: 'var(--warning-soft-color)', fontSize: '0.8rem', marginTop: '0.15rem' }}>
                      {note}
                    </div>
                  ) : null;
                })()}
              </div>
            </div>

            <div
              className="award-row-recipient"
              style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', minWidth: 0 }}
            >
              {award.recipient ? (
                <>
                  {award.recipient.racerImageUrl && (
                    <img
                      src={award.recipient.racerImageUrl}
                      alt=""
                      style={{
                        width: '36px',
                        height: '36px',
                        borderRadius: '50%',
                        objectFit: 'cover',
                      }}
                    />
                  )}
                  <span>{racerLabel(award.recipient)}</span>
                  {award.kind === 'SPEED' && award.placeContested && (
                    // The place is a tie the tiebreak chain did not settle
                    // (#540) — the operator is choosing trophies, and "this
                    // could go either way" is what they need to know before
                    // it is engraved.
                    <span
                      title="This place is a tie your tiebreaker setting could not settle. The recipient shown is a provisional pick — settle it yourself, or change the tiebreaker in the race's settings."
                      style={{
                        fontSize: '0.75rem',
                        fontWeight: 600,
                        color: 'var(--warning-soft-color)',
                        background: 'var(--warning-soft-bg-color)',
                        border: '1px solid var(--warning-soft-border-color)',
                        borderRadius: '10px',
                        padding: '1px 8px',
                        whiteSpace: 'nowrap',
                      }}
                    >
                      Tied
                    </span>
                  )}
                </>
              ) : (
                <em style={{ color: 'var(--text-faint-color)' }}>
                  {award.kind === 'SPEED' ? 'Not decided by the racing yet' : 'Nobody yet'}
                </em>
              )}
            </div>

            <button
              type="button"
              className="secondary-btn award-row-edit"
              aria-label={`Edit ${award.name}`}
              onClick={() => setEditing(award)}
              disabled={operatorDisabled}
              title={operatorTitle}
            >
              <Icon path={mdiPencil} size={0.8} />
            </button>
            <button
              type="button"
              className="secondary-btn award-row-delete"
              aria-label={`Delete ${award.name}`}
              onClick={() => handleDelete(award)}
              disabled={operatorDisabled}
              title={operatorTitle}
            >
              <Icon path={mdiTrashCan} size={0.8} />
            </button>
          </div>

          {award.votable && award.voteTally && award.voteTally.length > 0 && (
            <div
              style={{
                borderTop: '1px solid var(--divider-color)',
                paddingTop: '0.6rem',
                display: 'flex',
                flexWrap: 'wrap',
                alignItems: 'center',
                gap: '0.6rem 1rem',
              }}
            >
              <strong style={{ fontSize: '0.85rem', color: 'var(--text-muted-color)' }}>Votes:</strong>
              {award.voteTally.map((row) => (
                <span key={row.racerId} style={{ fontSize: '0.9rem' }}>
                  {carLabel(row.racer)} — {row.voteCount}
                  {row.racer && (
                    <button
                      type="button"
                      className="secondary-btn"
                      style={{ marginLeft: '0.4rem', padding: '0.1rem 0.4rem' }}
                      onClick={() => applyTallyWinner(award, row.racerId)}
                      disabled={operatorDisabled}
                      title={operatorTitle}
                    >
                      Use this result
                    </button>
                  )}
                </span>
              ))}
            </div>
          )}
          </li>
        ))}
      </ol>

      <Modal isOpen={adding} onClose={() => setAdding(false)} title="Add an award">
        <AwardForm
          rounds={rounds}
          racingGroups={racingGroups}
          racers={racers}
          awards={awards}
          submitLabel="Add award"
          onSubmit={handleCreate}
          onCancel={() => setAdding(false)}
        />
      </Modal>

      <Modal isOpen={editing !== null} onClose={() => setEditing(null)} title="Edit award">
        {editing && (
          <AwardForm
            initial={{
              name: editing.name,
              kind: editing.kind === 'SPEED' ? 'SPEED' : 'SPECIAL',
              source: editing.source ?? null,
              place: editing.place ?? null,
              fromBottom: editing.fromBottom ?? false,
              racingGroupId: editing.racingGroupId ?? null,
              // Only for a special award. A speed award's recipient is
              // computed, and seeding it here would turn "switch this to a
              // judged award" into "give it permanently to whoever happens to
              // be fastest right now".
              racerId: editing.kind === 'SPECIAL' ? (editing.recipient?.id ?? null) : null,
              artworkKey: editing.artworkKey ?? null,
              votable: editing.votable ?? false,
            }}
            rounds={rounds}
            racingGroups={racingGroups}
            racers={racers}
            awards={awards}
            excludeAwardId={editing.id}
            submitLabel="Save changes"
            onSubmit={handleUpdate}
            onCancel={() => setEditing(null)}
          />
        )}
      </Modal>
    </div>
  );
}
