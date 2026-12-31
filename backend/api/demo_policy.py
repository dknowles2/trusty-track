"""Mutations the public demo refuses.

A denylist, not an allowlist, and that asymmetry with :mod:`backend.api.auth`
is deliberate. The role policy classifies every mutation and denies anything
absent from the table, because an unclassified mutation should fail closed —
you would otherwise find out at 9am on race day. Here the opposite is right: a
new mutation is ordinary demo behaviour, and failing closed would mean every
feature added after this file silently stops working on the demo with nothing
to say so.

So :func:`test_every_refused_mutation_exists` compares in one direction only.
See the note there; it reads as an oversight beside its neighbour otherwise.

Where this sits in the extension list
-------------------------------------
Registration order reads backwards — a *later* extension wraps an earlier one,
so execution runs from the end of the list towards the front. The list is::

    [RolePolicyExtension, DemoPolicyExtension, AuditExtension]

which runs ``AuditExtension`` outermost, then this, then the role policy. Two
things follow, and both are the point:

* listed **before** ``AuditExtension``, a demo refusal is raised inside its
  hook, so the activity log records it — the same reasoning that put the audit
  extension after the role policy (#219);
* listed **after** ``RolePolicyExtension``, this runs first, so a visitor is
  told the demo does not offer the mutation rather than being told their role
  is wrong. On a demo with no PIN set every caller is ``OPERATOR``, so the role
  policy would have allowed it and the message would have been misleading.
"""

from typing import Any

from strawberry.extensions import SchemaExtension

from backend import demo_mode
from backend.api.auth import PermissionDeniedError

#: Mutations the demo does not offer.
#:
#: Deliberately short. Deleting a race, a round or a heat stays *allowed* —
#: destroying things is part of what a demo is for, and the reset undoes it.
#: What is here is the set a visitor could use to end the demo for everybody
#: else, or to put something on the disk that should not be there.
REFUSED_MUTATIONS = frozenset(
    {
        # Sets the operator and check-in PINs. With no PIN set every caller is
        # OPERATOR, so any visitor can set one and lock out everyone after
        # them — the demo's single most reachable way to break. It also
        # reconfigures tracks, including the timer type, which is the way back
        # in to the serial probing that `initialize_timer_managers` skips.
        #
        # `updateInitialConfig` is also where `keepReplays` (#177 stage 2)
        # lives — deliberately, rather than in a `setDebugMode`/`setThemes`
        # -style dedicated mutation (#1079, #1080). Those two were split out
        # of this bundle precisely so the demo *could* offer them despite
        # this refusal; `keepReplays` needs the opposite, since turning it
        # on means a caller-supplied file lands on disk on every future
        # upload, so staying inside the already-wholesale-refused bundle is
        # what keeps it refused. No separate entry needed here for it.
        "createInitialConfig",
        "updateInitialConfig",
        # Same door, opened directly: both can set `timerType` /
        # `serialPort` on a track, which reaches `_start_backend_direct` /
        # `autodetect()` and probes real USB serial ports with a
        # caller-supplied device path. `initialize_timer_managers`'s
        # boot-time coercion to FAKE only covers what a seed archive was
        # built with — it does not run again for a runtime mutation, so
        # without this a visitor can still walk the serial ports (and break
        # the seeded fake timer for everyone else) after boot.
        "createTrack",
        "updateTrack",
        # Writes a caller-supplied image to the disk. The demo exists partly to
        # avoid holding a photograph of somebody's child; this is the route by
        # which one would arrive. Its REST twin `POST /upload/` is refused in
        # `api/main.py`, which the GraphQL policy cannot see.
        "uploadImage",
        # Same reasoning as `uploadImage` above (#746): `RacerUpdate`'s own
        # validator now refuses a URL this app's own upload endpoint did not
        # produce, but this mutation writes straight onto a racer's public,
        # unauthenticated audience surface with no photograph of its own to
        # inspect — refused here too, belt and braces, the same as every
        # other route to the disk or to somebody else's screen.
        "bulkAssignPhotos",
        # `populateRace` moved off this list (#1092). "Unbounded" was the
        # stated reason, but `count` is a caller-supplied parameter, not an
        # unbounded loop — `Mutation.populate_race` now caps it at
        # `DEMO_POPULATE_MAX_COUNT` and refuses the photo flags outright
        # (still a disk write with no credential, same reasoning as
        # `uploadImage` below), which is the actual risk this entry was
        # guarding against. Filling a race with test racers is the single
        # most natural thing for a demo visitor to try, and creating their
        # own race (allowed) used to leave them with no way to fill it: CSV
        # import, GPRM/DerbyNet import and this were all refused.
        #
        # `createPracticeRace` stays refused — a separate call, not swept up
        # in the same reopening. It creates a whole race (roster, check-ins,
        # a raced preliminary round, a championship) in one mutation with no
        # parameter a demo-specific cap could bind, unlike `populateRace`'s
        # `count`, and a visitor curious what a rehearsal looks like can
        # already build the same shape by hand: create a race, then
        # `populateRace` up to the cap.
        "createPracticeRace",
        # Bulk row creation from caller-supplied text. One visitor importing
        # ten thousand racers ruins the demo for everyone else until the reset.
        "importRacers",
        # Same reasoning, same shape (#618): a GPRM database can carry years
        # of a real pack's roster, and writing it is exactly the bulk
        # creation `importRacers` is refused for. `previewGprmImport` is
        # deliberately *not* here — it writes nothing (the decoded upload
        # goes to a temporary file removed before the request returns), so a
        # visitor exploring the preview screen costs the demo nothing an
        # ordinary read does not.
        "confirmGprmImport",
        # Same reasoning again, same shape (#661): a DerbyNet database can
        # carry years of a real pack's roster too. `previewDerbynetImport`
        # is deliberately *not* here, for the identical reason
        # `previewGprmImport` is absent above.
        "confirmDerbynetImport",
    }
)


#: Plain-English labels for each refused mutation so demo refusals read as
#: normal sentences rather than raw GraphQL field names.
_REFUSAL_LABELS: dict[str, str] = {
    "createInitialConfig": "Setting up the system",
    "updateInitialConfig": "Changing system settings",
    "createTrack": "Adding a track",
    "updateTrack": "Changing track settings",
    "uploadImage": "Uploading photos",
    "bulkAssignPhotos": "Assigning photos",
    "createPracticeRace": "Creating a practice race",
    "importRacers": "Importing racers",
    "confirmGprmImport": "Importing from GrandPrix Race Manager",
    "confirmDerbynetImport": "Importing from DerbyNet",
}


class DemoPolicyExtension(SchemaExtension):
    """Refuse a mutation the public demo does not offer.

    Inert unless :func:`backend.demo_mode.enabled`, so an ordinary install pays
    one boolean per mutation and nothing else. Scoped to fields whose parent is
    ``Mutation``, like the two extensions either side of it — a query or a
    subscription costs one string compare.

    ``resolve`` and not ``on_execute``: raising from ``on_execute`` is silently
    swallowed and the mutation completes, which is a guard that passes its own
    test while permitting everything. The tests here assert the mutation was
    *refused* — that the row is absent — never that the check ran.

    ``PermissionDeniedError`` is reused rather than subclassed so that
    ``AuditExtension`` records the refusal without knowing this module exists.
    """

    def resolve(
        self, _next: Any, root: Any, info: Any, *args: Any, **kwargs: Any
    ) -> Any:
        if (
            info.parent_type.name == "Mutation"
            and info.field_name in REFUSED_MUTATIONS
            and demo_mode.enabled()
        ):
            label = _REFUSAL_LABELS.get(info.field_name)
            message = (
                f"{label} is not available in the demo."
                if label
                else "That action is not available in the demo."
            )
            raise PermissionDeniedError(message)
        return _next(root, info, *args, **kwargs)
