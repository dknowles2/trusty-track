"""Custom terminology storage and resolution (#496, stage 3).

The layering rule itself is `domain/terminology.py`, pinned by
`test_domain_terminology.py` with no database involved. This file is the
GraphQL wiring: the columns, the `Terminology` type, and the
`clearTerminology` flag on both scopes.
"""

from backend.db import crud, models, schemas


def _race(db, name: str) -> models.Race:
    organization = crud.create_organization(
        db, schemas.OrganizationCreate(name=f"{name} Organization")
    )
    track = crud.create_track(
        db, schemas.TrackCreate(name=f"{name} Track", lane_count=4)
    )
    return crud.create_race(
        db,
        schemas.RaceCreate(
            name=name, organization_id=organization.id, track_id=track.id
        ),
    )


TERMINOLOGY_FIELDS = """
    racingGroupSingular
    racingGroupPlural
    organizationSingular
    organizationPlural
    vehicleSingular
    vehiclePlural
"""


class TestBuiltInDefault:
    def test_a_race_with_no_overrides_anywhere_resolves_to_den_and_pack(
        self, client, db
    ):
        race = _race(db, "Default Terminology Race")

        response = client.post(
            "/graphql",
            json={
                "query": f"""
                {{ race(raceId: {race.id}) {{
                    terminology {{ {TERMINOLOGY_FIELDS} }}
                }} }}
                """
            },
        )

        assert response.json()["data"]["race"]["terminology"] == {
            "racingGroupSingular": "Den",
            "racingGroupPlural": "Dens",
            "organizationSingular": "Pack",
            "organizationPlural": "Packs",
            "vehicleSingular": "Car",
            "vehiclePlural": "Cars",
        }

    def test_the_raw_override_fields_are_null_until_something_is_set(self, client, db):
        race = _race(db, "Null Overrides Race")

        response = client.post(
            "/graphql",
            json={"query": f"{{ race(raceId: {race.id}) {{ {TERMINOLOGY_FIELDS} }} }}"},
        )

        data = response.json()["data"]["race"]
        assert data == {
            "racingGroupSingular": None,
            "racingGroupPlural": None,
            "organizationSingular": None,
            "organizationPlural": None,
            "vehicleSingular": None,
            "vehiclePlural": None,
        }


class TestOrganizationDefault:
    def test_the_organization_can_set_an_install_wide_default(self, client, db):
        db.query(models.Track).delete()
        db.query(models.Organization).delete()
        db.commit()

        mutation = """
        mutation($config: InitialConfigInput!) {
            createInitialConfig(config: $config) {
                terminology { racingGroupSingular racingGroupPlural
                              organizationSingular organizationPlural }
            }
        }
        """
        variables = {
            "config": {
                "organizationName": "Custom Terms Pack",
                "racingGroupSingular": "Class",
                "racingGroupPlural": "Classes",
                "tracks": [{"name": "Main Track", "laneCount": 4, "timerType": "FAKE"}],
            }
        }
        response = client.post(
            "/graphql", json={"query": mutation, "variables": variables}
        )
        res = response.json()
        assert "errors" not in res, res
        assert res["data"]["createInitialConfig"]["terminology"] == {
            "racingGroupSingular": "Class",
            "racingGroupPlural": "Classes",
            # Not overridden — falls through to the built-in word.
            "organizationSingular": "Pack",
            "organizationPlural": "Packs",
        }

    def test_a_race_inherits_the_organizations_default(self, client, db):
        organization = crud.create_organization(
            db, schemas.OrganizationCreate(name="Inheriting Organization")
        )
        organization.racing_group_singular = "Class"
        organization.racing_group_plural = "Classes"
        db.commit()
        track = crud.create_track(
            db, schemas.TrackCreate(name="Inheriting Track", lane_count=4)
        )
        race = crud.create_race(
            db,
            schemas.RaceCreate(
                name="Inheriting Race",
                organization_id=organization.id,
                track_id=track.id,
            ),
        )

        response = client.post(
            "/graphql",
            json={
                "query": f"""
                {{ race(raceId: {race.id}) {{
                    terminology {{ {TERMINOLOGY_FIELDS} }}
                }} }}
                """
            },
        )

        assert response.json()["data"]["race"]["terminology"][
            "racingGroupSingular"
        ] == ("Class")
        assert response.json()["data"]["race"]["terminology"]["racingGroupPlural"] == (
            "Classes"
        )

    def test_the_organization_default_can_be_cleared_back_to_null(self, client, db):
        db.query(models.Track).delete()
        db.query(models.Organization).delete()
        db.commit()

        client.post(
            "/graphql",
            json={
                "query": """
                mutation($config: InitialConfigInput!) {
                    createInitialConfig(config: $config) { id: organizationName }
                }
                """,
                "variables": {
                    "config": {
                        "organizationName": "Clear Me Pack",
                        "racingGroupSingular": "Class",
                        "tracks": [
                            {"name": "Main Track", "laneCount": 4, "timerType": "FAKE"}
                        ],
                    }
                },
            },
        )

        response = client.post(
            "/graphql",
            json={
                "query": """
                mutation($config: InitialConfigInput!) {
                    updateInitialConfig(config: $config) {
                        racingGroupSingular
                        terminology { racingGroupSingular }
                    }
                }
                """,
                "variables": {
                    "config": {
                        "organizationName": "Clear Me Pack",
                        "clearTerminology": True,
                        "tracks": [],
                    }
                },
            },
        )
        res = response.json()
        assert "errors" not in res, res
        data = res["data"]["updateInitialConfig"]
        assert data["racingGroupSingular"] is None
        assert data["terminology"]["racingGroupSingular"] == "Den"


class TestRaceOverride:
    def test_a_race_override_beats_the_organizations_default(self, client, db):
        organization = crud.create_organization(
            db, schemas.OrganizationCreate(name="Overridden Organization")
        )
        organization.racing_group_singular = "Class"
        db.commit()
        track = crud.create_track(
            db, schemas.TrackCreate(name="Overridden Track", lane_count=4)
        )
        race = crud.create_race(
            db,
            schemas.RaceCreate(
                name="Overridden Race",
                organization_id=organization.id,
                track_id=track.id,
            ),
        )

        client.post(
            "/graphql",
            json={
                "query": f"""
                mutation {{
                    updateRace(id: {race.id}, race: {{
                        racingGroupSingular: "Team", racingGroupPlural: "Teams"
                    }}) {{ id }}
                }}
                """
            },
        )

        response = client.post(
            "/graphql",
            json={
                "query": f"""
                {{ race(raceId: {race.id}) {{
                    terminology {{ {TERMINOLOGY_FIELDS} }}
                }} }}
                """
            },
        )
        assert response.json()["data"]["race"]["terminology"] == {
            "racingGroupSingular": "Team",
            "racingGroupPlural": "Teams",
            # Untouched at the race level, so still falls through to the
            # organization's own override.
            "organizationSingular": "Pack",
            "organizationPlural": "Packs",
            # Untouched anywhere, so the built-in word.
            "vehicleSingular": "Car",
            "vehiclePlural": "Cars",
        }

    def test_an_absent_override_leaves_the_stored_one_alone(self, client, db):
        """The behaviour `clearTerminology` exists to override on purpose —
        the same shape as `test_an_absent_limit_leaves_the_stored_one_alone`
        in `test_weight_limit.py`."""
        race = _race(db, "Untouched Terminology Race")
        client.post(
            "/graphql",
            json={
                "query": f"""
                mutation {{
                    updateRace(id: {race.id}, race: {{
                        racingGroupSingular: "Team"
                    }}) {{ id }}
                }}
                """
            },
        )

        response = client.post(
            "/graphql",
            json={
                "query": f"""
                mutation {{
                    updateRace(id: {race.id}, race: {{location: "The gym"}}) {{
                        racingGroupSingular
                    }}
                }}
                """
            },
        )

        assert response.json()["data"]["updateRace"]["racingGroupSingular"] == "Team"

    def test_the_override_can_be_cleared_back_to_inheriting(self, client, db):
        race = _race(db, "Cleared Terminology Race")
        client.post(
            "/graphql",
            json={
                "query": f"""
                mutation {{
                    updateRace(id: {race.id}, race: {{
                        racingGroupSingular: "Team"
                    }}) {{ id }}
                }}
                """
            },
        )

        response = client.post(
            "/graphql",
            json={
                "query": f"""
                mutation {{
                    updateRace(id: {race.id}, race: {{clearTerminology: true}}) {{
                        racingGroupSingular
                        terminology {{ racingGroupSingular }}
                    }}
                }}
                """
            },
        )

        data = response.json()["data"]["updateRace"]
        assert data["racingGroupSingular"] is None
        assert data["terminology"]["racingGroupSingular"] == "Den"


class TestBlankWordIsRefused:
    """#704: a blank custom word is refused server-side, not merely by the
    form. `RaceSettingsSections.tsx`'s `firstProblem` (#703) already closes
    the realistic path — an operator using the form — but `updateRace`,
    `createInitialConfig` and `updateInitialConfig` all accept a caller with
    no form in front of it, and a blank word renders as nothing everywhere
    it reaches. Null must stay valid throughout: it means "inherit", and
    `clearTerminology` is the deliberate route back to it (#496) —
    `test_the_override_can_be_cleared_back_to_inheriting` and
    `test_the_organization_default_can_be_cleared_back_to_null` above are
    the regression tests for that half.
    """

    def test_updaterace_refuses_a_blank_override(self, client, db):
        race = _race(db, "Blank Override Race")

        response = client.post(
            "/graphql",
            json={
                "query": f"""
                mutation {{
                    updateRace(id: {race.id}, race: {{racingGroupSingular: ""}}) {{
                        id
                    }}
                }}
                """
            },
        )

        res = response.json()
        assert "errors" in res
        assert "Racing group name (singular) cannot be blank." in str(res["errors"])
        db.refresh(race)
        assert race.racing_group_singular is None

    def test_createrace_refuses_a_blank_override(self, client, db):
        """`createRace` takes the seven override fields since #662 — a write
        path that did not exist when #704 was closed, and one that would
        otherwise let a race be *created* with a blank word on day one."""
        organization = crud.create_organization(
            db, schemas.OrganizationCreate(name="Blank Create Organization")
        )
        track = crud.create_track(
            db, schemas.TrackCreate(name="Blank Create Track", lane_count=4)
        )

        response = client.post(
            "/graphql",
            json={
                "query": """
                mutation Create($race: RaceInput!) {
                    createRace(race: $race) { id }
                }
                """,
                "variables": {
                    "race": {
                        "name": "Blank Create Race",
                        "organizationId": organization.id,
                        "trackId": track.id,
                        "racingGroupSingular": "   ",
                    }
                },
            },
        )

        res = response.json()
        assert "errors" in res
        assert "Racing group name (singular) cannot be blank." in str(res["errors"])
        # Refused whole: no race was written, not a race with a blank word.
        assert (
            db.query(models.Race)
            .filter(models.Race.name == "Blank Create Race")
            .first()
            is None
        )

    def test_createrace_still_takes_null_as_inherit_and_a_blank_artwork_key(
        self, client, db
    ):
        """Null stays valid on the create path for the reason it does
        everywhere else — it means inherit — and `vehicle_artwork_key` is
        outside `TERMINOLOGY_WORD_FIELDS` on purpose: it names a picture,
        and an unrecognised key renders nothing rather than crashing."""
        organization = crud.create_organization(
            db, schemas.OrganizationCreate(name="Null Create Organization")
        )
        track = crud.create_track(
            db, schemas.TrackCreate(name="Null Create Track", lane_count=4)
        )

        response = client.post(
            "/graphql",
            json={
                "query": """
                mutation Create($race: RaceInput!) {
                    createRace(race: $race) {
                        id
                        terminology { racingGroupSingular vehicleSingular }
                    }
                }
                """,
                "variables": {
                    "race": {
                        "name": "Null Create Race",
                        "organizationId": organization.id,
                        "trackId": track.id,
                        "racingGroupSingular": None,
                        "vehicleSingular": "Rocket",
                        "vehiclePlural": "Rockets",
                        "vehicleArtworkKey": "",
                    }
                },
            },
        )

        res = response.json()
        assert "errors" not in res, res
        assert res["data"]["createRace"]["terminology"] == {
            "racingGroupSingular": "Den",
            "vehicleSingular": "Rocket",
        }

    def test_updaterace_refuses_a_whitespace_only_override(self, client, db):
        race = _race(db, "Whitespace Override Race")

        response = client.post(
            "/graphql",
            json={
                "query": f"""
                mutation {{
                    updateRace(id: {race.id}, race: {{vehicleSingular: "   "}}) {{
                        id
                    }}
                }}
                """
            },
        )

        res = response.json()
        assert "errors" in res
        db.refresh(race)
        assert race.vehicle_singular is None

    def test_createinitialconfig_refuses_a_blank_organization_default(self, client, db):
        db.query(models.Track).delete()
        db.query(models.Organization).delete()
        db.commit()

        response = client.post(
            "/graphql",
            json={
                "query": """
                mutation($config: InitialConfigInput!) {
                    createInitialConfig(config: $config) { organizationName }
                }
                """,
                "variables": {
                    "config": {
                        "organizationName": "Blank Terms Pack",
                        "organizationSingular": "",
                        "tracks": [
                            {"name": "Main Track", "laneCount": 4, "timerType": "FAKE"}
                        ],
                    }
                },
            },
        )

        res = response.json()
        assert "errors" in res
        # #1023: the sentence `schemas.InitialConfigCreate`'s validator
        # wrote — the exact wrapper this mutation used to leak on the very
        # first screen an operator ever sees, since `createInitialConfig`
        # builds an `InitialConfigCreate` the same way every other resolver
        # this issue touched builds its own schema object.
        message = res["errors"][0]["message"]
        assert message == "Organization name (singular) cannot be blank."
        assert "validation error for" not in message
        assert "type=value_error" not in message
        # Refused before anything was written — no organization exists to
        # have picked up the blank word.
        assert crud.get_tracks(db) == []

    def test_createinitialconfig_refuses_a_whitespace_word_too(self, client, db):
        """A single space, not just `""` — the `<input required>` gap #905
        found on `updateInitialConfig` exists on this mutation too, since it
        goes through the identical validator on `InitialConfigCreate`.
        """
        db.query(models.Track).delete()
        db.query(models.Organization).delete()
        db.commit()

        response = client.post(
            "/graphql",
            json={
                "query": """
                mutation($config: InitialConfigInput!) {
                    createInitialConfig(config: $config) { organizationName }
                }
                """,
                "variables": {
                    "config": {
                        "organizationName": "Whitespace Word Pack",
                        "racingGroupSingular": "   ",
                        "tracks": [
                            {"name": "Main Track", "laneCount": 4, "timerType": "FAKE"}
                        ],
                    }
                },
            },
        )

        res = response.json()
        assert "errors" in res
        message = res["errors"][0]["message"]
        assert message == "Racing group name (singular) cannot be blank."
        assert crud.get_tracks(db) == []
        assert db.query(models.Organization).count() == 0

    def test_updateinitialconfig_refuses_a_blank_organization_default(self, client, db):
        """The hole #704 was actually filed for: `updateInitialConfig` never
        builds a pydantic model for the terminology fields at all —
        `_apply_terminology` reads straight off the raw `InitialConfigInput`
        and used to `setattr` whatever it found with no check in between."""
        organization = crud.create_organization(
            db, schemas.OrganizationCreate(name="Update Blank Pack")
        )

        response = client.post(
            "/graphql",
            json={
                "query": """
                mutation($config: InitialConfigInput!) {
                    updateInitialConfig(config: $config) { organizationName }
                }
                """,
                "variables": {
                    "config": {
                        "organizationName": "Update Blank Pack",
                        "racingGroupPlural": "",
                        "tracks": [],
                    }
                },
            },
        )

        res = response.json()
        assert "errors" in res
        assert "Racing group name (plural) cannot be blank." in str(res["errors"])
        db.refresh(organization)
        assert organization.racing_group_plural is None

    def test_updateinitialconfig_refuses_a_blank_word_even_when_a_later_one_is_fine(
        self, client, db
    ):
        """The check runs over every word before any is written, so a blank
        later field does not leave an earlier one applied to an
        `organization` the caller is about to fail on."""
        organization = crud.create_organization(
            db, schemas.OrganizationCreate(name="Partial Blank Pack")
        )

        response = client.post(
            "/graphql",
            json={
                "query": """
                mutation($config: InitialConfigInput!) {
                    updateInitialConfig(config: $config) { organizationName }
                }
                """,
                "variables": {
                    "config": {
                        "organizationName": "Partial Blank Pack",
                        "racingGroupSingular": "Class",
                        "vehiclePlural": "",
                        "tracks": [],
                    }
                },
            },
        )

        res = response.json()
        assert "errors" in res
        db.refresh(organization)
        assert organization.racing_group_singular is None
        assert organization.vehicle_plural is None


class TestVehicleTerm:
    """The third configurable term (#551) — a racer's vehicle, "Car" by
    default and wrong for a Space Derby (rockets) or a Raingutter Regatta
    (boats). Layers exactly like the other two, so this pins the GraphQL
    wiring specific to it rather than repeating every case above."""

    def test_the_organization_can_set_an_install_wide_default(self, client, db):
        db.query(models.Track).delete()
        db.query(models.Organization).delete()
        db.commit()

        mutation = """
        mutation($config: InitialConfigInput!) {
            createInitialConfig(config: $config) {
                terminology { vehicleSingular vehiclePlural }
            }
        }
        """
        variables = {
            "config": {
                "organizationName": "Rocket Pack",
                "vehicleSingular": "Rocket",
                "vehiclePlural": "Rockets",
                "tracks": [{"name": "Main Track", "laneCount": 4, "timerType": "FAKE"}],
            }
        }
        response = client.post(
            "/graphql", json={"query": mutation, "variables": variables}
        )
        res = response.json()
        assert "errors" not in res, res
        assert res["data"]["createInitialConfig"]["terminology"] == {
            "vehicleSingular": "Rocket",
            "vehiclePlural": "Rockets",
        }

    def test_a_race_override_beats_the_organizations_default(self, client, db):
        organization = crud.create_organization(
            db, schemas.OrganizationCreate(name="Boat Organization")
        )
        organization.vehicle_singular = "Rocket"
        organization.vehicle_plural = "Rockets"
        db.commit()
        track = crud.create_track(
            db, schemas.TrackCreate(name="Boat Track", lane_count=4)
        )
        race = crud.create_race(
            db,
            schemas.RaceCreate(
                name="Boat Race", organization_id=organization.id, track_id=track.id
            ),
        )

        client.post(
            "/graphql",
            json={
                "query": f"""
                mutation {{
                    updateRace(id: {race.id}, race: {{
                        vehicleSingular: "Boat", vehiclePlural: "Boats"
                    }}) {{ id }}
                }}
                """
            },
        )

        response = client.post(
            "/graphql",
            json={
                "query": f"""
                {{ race(raceId: {race.id}) {{
                    terminology {{ vehicleSingular vehiclePlural }}
                }} }}
                """
            },
        )
        assert response.json()["data"]["race"]["terminology"] == {
            "vehicleSingular": "Boat",
            "vehiclePlural": "Boats",
        }

    def test_the_override_can_be_cleared_back_to_inheriting(self, client, db):
        race = _race(db, "Cleared Vehicle Race")
        client.post(
            "/graphql",
            json={
                "query": f"""
                mutation {{
                    updateRace(id: {race.id}, race: {{
                        vehicleSingular: "Rocket"
                    }}) {{ id }}
                }}
                """
            },
        )

        response = client.post(
            "/graphql",
            json={
                "query": f"""
                mutation {{
                    updateRace(id: {race.id}, race: {{clearTerminology: true}}) {{
                        vehicleSingular
                        terminology {{ vehicleSingular }}
                    }}
                }}
                """
            },
        )

        data = response.json()["data"]["updateRace"]
        assert data["vehicleSingular"] is None
        assert data["terminology"]["vehicleSingular"] == "Car"


class TestVehicleArtworkKey:
    """The vehicle artwork key (#551, stage 4) — layers and clears exactly
    like every other terminology field, and `clearTerminology` already
    reaches it because `_apply_terminology` and `update_race`'s clear loop
    are both generic over `_TERMINOLOGY_FIELDS`."""

    def test_the_built_in_key_is_car(self, client, db):
        race = _race(db, "Default Artwork Race")

        response = client.post(
            "/graphql",
            json={
                "query": f"""
                {{ race(raceId: {race.id}) {{
                    terminology {{ vehicleArtworkKey }}
                }} }}
                """
            },
        )

        assert response.json()["data"]["race"]["terminology"] == {
            "vehicleArtworkKey": "car"
        }

    def test_the_organization_can_set_an_install_wide_default(self, client, db):
        db.query(models.Track).delete()
        db.query(models.Organization).delete()
        db.commit()

        mutation = """
        mutation($config: InitialConfigInput!) {
            createInitialConfig(config: $config) {
                terminology { vehicleArtworkKey }
            }
        }
        """
        variables = {
            "config": {
                "organizationName": "Rocket Pack",
                "vehicleArtworkKey": "rocket",
                "tracks": [{"name": "Main Track", "laneCount": 4, "timerType": "FAKE"}],
            }
        }
        response = client.post(
            "/graphql", json={"query": mutation, "variables": variables}
        )
        res = response.json()
        assert "errors" not in res, res
        assert res["data"]["createInitialConfig"]["terminology"] == {
            "vehicleArtworkKey": "rocket"
        }

    def test_a_race_override_beats_the_organizations_default(self, client, db):
        organization = crud.create_organization(
            db, schemas.OrganizationCreate(name="Boat Artwork Organization")
        )
        organization.vehicle_artwork_key = "rocket"
        db.commit()
        track = crud.create_track(
            db, schemas.TrackCreate(name="Boat Artwork Track", lane_count=4)
        )
        race = crud.create_race(
            db,
            schemas.RaceCreate(
                name="Boat Artwork Race",
                organization_id=organization.id,
                track_id=track.id,
            ),
        )

        client.post(
            "/graphql",
            json={
                "query": f"""
                mutation {{
                    updateRace(id: {race.id}, race: {{
                        vehicleArtworkKey: "boat"
                    }}) {{ id }}
                }}
                """
            },
        )

        response = client.post(
            "/graphql",
            json={
                "query": f"""
                {{ race(raceId: {race.id}) {{
                    terminology {{ vehicleArtworkKey }}
                }} }}
                """
            },
        )
        assert response.json()["data"]["race"]["terminology"] == {
            "vehicleArtworkKey": "boat"
        }

    def test_the_override_can_be_cleared_back_to_inheriting(self, client, db):
        race = _race(db, "Cleared Artwork Race")
        client.post(
            "/graphql",
            json={
                "query": f"""
                mutation {{
                    updateRace(id: {race.id}, race: {{
                        vehicleArtworkKey: "rocket"
                    }}) {{ id }}
                }}
                """
            },
        )

        response = client.post(
            "/graphql",
            json={
                "query": f"""
                mutation {{
                    updateRace(id: {race.id}, race: {{clearTerminology: true}}) {{
                        vehicleArtworkKey
                        terminology {{ vehicleArtworkKey }}
                    }}
                }}
                """
            },
        )

        data = response.json()["data"]["updateRace"]
        assert data["vehicleArtworkKey"] is None
        assert data["terminology"]["vehicleArtworkKey"] == "car"

    def test_the_word_and_the_artwork_are_independent_columns(self, client, db):
        """An operator can rename the word without touching the picture, or
        pick the picture without touching the word — #551 stage 4's own
        decision over deriving one from the other."""
        race = _race(db, "Independent Fields Race")
        client.post(
            "/graphql",
            json={
                "query": f"""
                mutation {{
                    updateRace(id: {race.id}, race: {{
                        vehicleSingular: "Speedster", vehicleArtworkKey: "rocket"
                    }}) {{ id }}
                }}
                """
            },
        )

        response = client.post(
            "/graphql",
            json={
                "query": f"""
                {{ race(raceId: {race.id}) {{
                    terminology {{ vehicleSingular vehicleArtworkKey }}
                }} }}
                """
            },
        )
        assert response.json()["data"]["race"]["terminology"] == {
            "vehicleSingular": "Speedster",
            "vehicleArtworkKey": "rocket",
        }

    def test_a_blank_artwork_key_is_not_refused_by_704s_check(self, client, db):
        """`vehicle_artwork_key` is deliberately excluded from
        `TERMINOLOGY_WORD_FIELDS` (#704) — it names a *picture*, not a word
        that renders as text, and an unrecognised key already renders
        nothing rather than crashing, the same print-blank-rather-than-crash
        rule `AwardArtwork` follows (see `domain.terminology`'s module
        docstring and `PrintDecor.tsx`). An empty string behaves exactly
        like any other key `PrintDecor.tsx` does not recognise, so there is
        nothing here worth refusing."""
        race = _race(db, "Blank Artwork Race")

        response = client.post(
            "/graphql",
            json={
                "query": f"""
                mutation {{
                    updateRace(id: {race.id}, race: {{vehicleArtworkKey: ""}}) {{
                        vehicleArtworkKey
                    }}
                }}
                """
            },
        )

        res = response.json()
        assert "errors" not in res, res
        assert res["data"]["updateRace"]["vehicleArtworkKey"] == ""


class TestDefaultGeneralRoundName:
    """A general round's default name is derived from the resolved
    terminology at creation time (#533), not the literal ``"All Pack"`` that
    used to be hardcoded at three call sites — `crud.create_practice_race`,
    `createRoundWizard`, and `createRound`."""

    def test_default_install_still_yields_all_pack(self, db):
        race = _race(db, "Default Naming Race")
        assert crud.default_general_round_name(db, race) == "All Pack"

    def test_an_organization_rename_changes_the_default(self, db):
        organization = crud.create_organization(
            db, schemas.OrganizationCreate(name="Troop Organization")
        )
        organization.organization_singular = "Troop"
        organization.organization_plural = "Troops"
        db.commit()
        track = crud.create_track(
            db, schemas.TrackCreate(name="Troop Track", lane_count=4)
        )
        race = crud.create_race(
            db,
            schemas.RaceCreate(
                name="Troop Race", organization_id=organization.id, track_id=track.id
            ),
        )

        assert crud.default_general_round_name(db, race) == "All Troop"

    def test_a_race_level_override_beats_the_organizations_own_word(self, db):
        race = _race(db, "School Naming Race")
        race.organization_singular = "School"
        db.commit()

        assert crud.default_general_round_name(db, race) == "All School"

    def test_created_round_uses_the_resolved_default_name(self, client, db):
        """End to end through ``createRound`` — before #533 this mutation
        hardcoded the literal "All Pack" regardless of terminology, so this
        fails without the fix even though the race has renamed "Pack" to
        "Troop"."""
        organization = crud.create_organization(
            db, schemas.OrganizationCreate(name="Renamed Organization")
        )
        organization.organization_singular = "Troop"
        db.commit()
        track = crud.create_track(
            db, schemas.TrackCreate(name="Renamed Track", lane_count=4)
        )
        race = crud.create_race(
            db,
            schemas.RaceCreate(
                name="Renamed Race",
                organization_id=organization.id,
                track_id=track.id,
            ),
        )
        for i in range(2):
            crud.create_racer(
                db,
                schemas.RacerCreate(
                    first_name="Racer",
                    last_name=str(i),
                    race_id=race.id,
                    car_passed_inspection=True,
                ),
            )

        response = client.post(
            "/graphql",
            json={
                "query": f"""
                mutation {{
                    createRound(raceId: {race.id}, roundData: {{
                        schedulingStrategy: "GENERAL", runsPerLane: 1
                    }}) {{ name }}
                }}
                """
            },
        )

        data = response.json()["data"]["createRound"]
        assert data[0]["name"] == "All Troop"
