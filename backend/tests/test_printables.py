"""Check-in codes: what they say, and how they reach a printer.

The payload is printed on paper and read back by a scanner that may be a
different version of this app, so the round trip is the thing to hold. The
endpoint matters because it is a GET, and the SPA catch-all is also a GET.
"""

import pytest

from backend.db import crud, schemas
from backend.domain import printables as domain_printables
from backend.services import printables as service_printables

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


@pytest.fixture
def race(db):
    group = crud.create_organization(db, schemas.OrganizationCreate(name="Pack"))
    track = crud.create_track(
        db, schemas.TrackCreate(name="Track", lane_count=4, timer_type="FAKE")
    )
    return crud.create_race(
        db,
        schemas.RaceCreate(
            name="Derby",
            organization_id=group.id,
            track_id=track.id,
            scoring_strategy="TIMED",
            car_numbering_strategy="MANUAL",
        ),
    )


@pytest.fixture
def racer(db, race):
    return crud.create_racer(
        db,
        schemas.RacerCreate(
            first_name="Alex",
            last_name="Rivera",
            race_id=race.id,
            car_passed_inspection=False,
        ),
    )


class TestPayload:
    def test_the_payload_is_the_shape_the_scanner_expects(self):
        """Pinned as a literal on both sides — `scanning.test.ts` asserts the
        same string — because the frontend decodes it with its own copy of the
        rule. A change here that is not made there stops every printed pass
        from scanning."""
        assert domain_printables.encode(3, 42) == "TT1:3:42"

    def test_a_code_reads_back_as_what_was_printed(self):
        assert domain_printables.decode(domain_printables.encode(3, 42)) == (
            domain_printables.CheckInCode(race_id=3, racer_id=42)
        )

    @pytest.mark.parametrize("race_id", [1, 999, 123456])
    @pytest.mark.parametrize("racer_id", [1, 7, 987654])
    def test_the_round_trip_holds_for_any_ids(self, race_id, racer_id):
        decoded = domain_printables.decode(domain_printables.encode(race_id, racer_id))

        assert decoded is not None
        assert (decoded.race_id, decoded.racer_id) == (race_id, racer_id)

    def test_a_code_names_the_race(self):
        """Two racers with the same id in different races must not collide.

        A code printed at last year's derby and left in a scout's box would
        otherwise resolve to whoever holds that id now.
        """
        assert domain_printables.encode(1, 42) != domain_printables.encode(2, 42)

    @pytest.mark.parametrize(
        "payload",
        [
            "",
            "42",
            "TT1:42",
            "TT1:1:2:3",
            "TT1:one:two",
            "TT0:1:2",
            "TT2:1:2",
            "https://example.com/coupon",
            "TT1::",
        ],
    )
    def test_anything_else_is_refused(self, payload):
        """Every kind of wrong gets the same answer, because the operator's next
        move is the same: search by name instead."""
        assert domain_printables.decode(payload) is None

    def test_surrounding_whitespace_is_tolerated(self):
        """Scanners append a newline; some append a carriage return too."""
        assert domain_printables.decode("  TT1:1:2\r\n  ") is not None

    def test_an_unknown_version_is_refused_rather_than_guessed(self):
        """The reason the version tag is there. A future format must not be read
        under today's rules by a copy of the app that predates it."""
        future = domain_printables.encode(1, 2).replace(
            domain_printables.VERSION, "TT9"
        )

        assert domain_printables.decode(future) is None


class TestRendering:
    def test_it_renders_a_png(self):
        image = service_printables.check_in_png(1, 2)

        assert image.startswith(PNG_MAGIC)

    def test_different_racers_get_different_codes(self):
        assert service_printables.check_in_png(1, 2) != service_printables.check_in_png(
            1, 3
        )

    def test_the_same_racer_always_gets_the_same_code(self):
        """Reprinting one pit pass must not produce a code that scans as
        something else, and the endpoint tells browsers to cache on this basis.
        """
        assert service_printables.check_in_png(1, 2) == service_printables.check_in_png(
            1, 2
        )


class TestEndpoint:
    def test_it_serves_a_png(self, client, racer):
        response = client.get(f"/api/printables/barcode/{racer.id}.png")

        assert response.status_code == 200
        assert response.headers["content-type"] == "image/png"
        assert response.content.startswith(PNG_MAGIC)

    def test_it_answers_without_the_api_prefix_too(self, client, racer):
        """The Vite dev proxy strips `/api` before forwarding, so the path the
        backend sees in development is not the one the page asked for. Only the
        prefixed form registered means the print page works in production and
        404s on the machine it is written on."""
        response = client.get(f"/printables/barcode/{racer.id}.png")

        assert response.status_code == 200
        assert response.content.startswith(PNG_MAGIC)

    def test_the_image_encodes_that_racer_in_that_race(self, client, racer):
        """Not just "a PNG came back" — the bytes have to be this racer's."""
        response = client.get(f"/api/printables/barcode/{racer.id}.png")

        assert response.content == service_printables.check_in_png(
            racer.race_id, racer.id
        )

    def test_an_unknown_racer_is_a_404(self, client):
        assert client.get("/api/printables/barcode/999999.png").status_code == 404

    def test_it_is_not_swallowed_by_the_spa_catch_all(self, client, racer):
        """The catch-all is a GET on `/{full_path:path}` and this is a GET, so
        registration order decides. Registered after it, the endpoint returns
        `index.html` in production and nothing catches it in development, where
        `frontend/dist` usually does not exist."""
        response = client.get(f"/api/printables/barcode/{racer.id}.png")

        assert "text/html" not in response.headers["content-type"]

    def test_the_response_is_cacheable(self, client, racer):
        """A roster sheet is sixty of these and gets reprinted more than once."""
        response = client.get(f"/api/printables/barcode/{racer.id}.png")

        assert "immutable" in response.headers.get("cache-control", "")


class TestVotingQrRendering:
    """`url_png`: a QR code that encodes an ordinary URL rather than an
    app-internal payload, for a phone that scans it and never opens Trusty
    Track at all (#414)."""

    def test_it_renders_a_png(self):
        assert service_printables.url_png(
            "http://192.168.1.42:8000/race/1/vote"
        ).startswith(PNG_MAGIC)

    def test_different_urls_get_different_codes(self):
        assert service_printables.url_png(
            "http://192.168.1.42:8000/race/1/vote"
        ) != service_printables.url_png("http://192.168.1.42:8000/race/2/vote")


class TestVotingQrEndpoint:
    @pytest.fixture(autouse=True)
    def _stub_lan_addresses(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "backend.services.network.lan_addresses",
            lambda: ["192.168.1.42"],
        )

    def test_it_serves_a_png(self, client, race):
        response = client.get(
            f"/api/printables/vote-qr/{race.id}.png",
            params={"url": f"http://192.168.1.42:8000/race/{race.id}/vote"},
        )

        assert response.status_code == 200
        assert response.headers["content-type"] == "image/png"
        assert response.content.startswith(PNG_MAGIC)

    def test_it_answers_without_the_api_prefix_too(self, client, race):
        response = client.get(
            f"/printables/vote-qr/{race.id}.png",
            params={"url": f"http://192.168.1.42:8000/race/{race.id}/vote"},
        )

        assert response.status_code == 200
        assert response.content.startswith(PNG_MAGIC)

    def test_the_image_encodes_the_given_url(self, client, race):
        url = f"http://192.168.1.42:8000/race/{race.id}/vote"
        response = client.get(
            f"/api/printables/vote-qr/{race.id}.png", params={"url": url}
        )

        assert response.content == service_printables.url_png(url)

    def test_an_unknown_race_is_a_404(self, client):
        response = client.get(
            "/api/printables/vote-qr/999999.png",
            params={"url": "http://192.168.1.42:8000/race/999999/vote"},
        )

        assert response.status_code == 404

    def test_a_url_for_a_different_race_is_refused(self, client, race):
        """Scoped to `race_id` to reject an obviously unrelated URL — this is
        not a general-purpose QR generator sitting behind no credential."""
        response = client.get(
            f"/api/printables/vote-qr/{race.id}.png",
            params={"url": "http://192.168.1.42:8000/race/999999/vote"},
        )

        assert response.status_code == 400

    def test_an_unrelated_url_is_refused(self, client, race):
        response = client.get(
            f"/api/printables/vote-qr/{race.id}.png",
            params={"url": "https://example.com/"},
        )

        assert response.status_code == 400

    def test_it_also_serves_the_observation_page(self, client, race):
        """Widened for #614's full-screen `QRCODE` display view, which points
        at this race's own audience display rather than the ballot — the
        endpoint is shared rather than duplicated (#414's original docstring
        called it "not a general-purpose QR generator", and it still is not:
        the set of allowed pages is closed, just no longer one page long)."""
        response = client.get(
            f"/api/printables/vote-qr/{race.id}.png",
            params={"url": f"http://192.168.1.42:8000/race/{race.id}/observation"},
        )

        assert response.status_code == 200
        assert response.content.startswith(PNG_MAGIC)

    def test_it_also_serves_the_camera_page(self, client, race):
        """Widened for #1254's "Connect a camera" block on the Displays
        panel: the camera address is an audience-device page on this
        instance, the same trust class as `/observation` (#1282 — the
        camera QR silently never rendered because this endpoint refused
        it)."""
        response = client.get(
            f"/api/printables/vote-qr/{race.id}.png",
            params={
                "url": (
                    f"http://192.168.1.42:8000/race/{race.id}/camera"
                    "?displayId=x&trackId=1"
                )
            },
        )

        assert response.status_code == 200
        assert response.content.startswith(PNG_MAGIC)

    def test_the_camera_page_is_served_with_no_query_string_too(self, client, race):
        response = client.get(
            f"/api/printables/vote-qr/{race.id}.png",
            params={"url": f"http://192.168.1.42:8000/race/{race.id}/camera"},
        )

        assert response.status_code == 200
        assert response.content.startswith(PNG_MAGIC)

    def test_an_off_instance_camera_url_is_refused(self, client, race):
        response = client.get(
            f"/api/printables/vote-qr/{race.id}.png",
            params={"url": f"https://evil.example/race/{race.id}/camera"},
        )

        assert response.status_code == 400

    def test_a_camera_url_for_a_different_race_is_refused(self, client, race):
        """Scoped to `race_id` exactly like `/vote` and `/observation`
        already are — a code for one race must not point a camera at
        another's."""
        response = client.get(
            f"/api/printables/vote-qr/{race.id}.png",
            params={"url": "http://192.168.1.42:8000/race/999999/camera"},
        )

        assert response.status_code == 400

    def test_an_unlisted_page_for_the_same_race_is_still_refused(self, client, race):
        """Widening the guard to a second page must not widen it to *every*
        page — the roster, say, which is not a page a display holding no PIN
        should be handed a code for."""
        response = client.get(
            f"/api/printables/vote-qr/{race.id}.png",
            params={"url": f"http://192.168.1.42:8000/race/{race.id}"},
        )

        assert response.status_code == 400

    def test_the_response_is_not_cached_as_immutable(self, client, race):
        """Unlike the check-in code, the encoded address depends on the
        machine's current network and can change between requests."""
        response = client.get(
            f"/api/printables/vote-qr/{race.id}.png",
            params={"url": f"http://192.168.1.42:8000/race/{race.id}/vote"},
        )

        assert "immutable" not in response.headers.get("cache-control", "")

    def test_phishing_host_is_refused(self, client, race) -> None:
        """External hostnames pointing to phishing sites must be rejected (#866)."""
        response = client.get(
            f"/api/printables/vote-qr/{race.id}.png",
            params={"url": f"https://evil.example/race/{race.id}/vote"},
        )
        assert response.status_code == 400
        assert (
            "does not match this trusty track server"
            in response.json()["detail"].lower()
        )

    def test_phishing_url_with_path_in_query_is_refused(self, client, race) -> None:
        """Raw substring matching must not accept paths hidden in query
        params (#866)."""
        response = client.get(
            f"/api/printables/vote-qr/{race.id}.png",
            params={"url": f"https://evil.example.com/phish?x=/race/{race.id}/vote"},
        )
        assert response.status_code == 400

    def test_invalid_scheme_is_refused(self, client, race) -> None:
        """Only http and https schemes are allowed for QR codes (#866)."""
        response = client.get(
            f"/api/printables/vote-qr/{race.id}.png",
            params={"url": f"ftp://localhost:8000/race/{race.id}/vote"},
        )
        assert response.status_code == 400
        assert "http:// or https://" in response.json()["detail"].lower()

    def test_mismatched_port_is_refused(self, client, race) -> None:
        """A port that does not match this server or standard ports is
        refused (#866)."""
        response = client.get(
            f"/api/printables/vote-qr/{race.id}.png",
            params={"url": f"http://localhost:8766/race/{race.id}/vote"},
        )
        assert response.status_code == 400
        assert "port" in response.json()["detail"].lower()

    def test_a_referer_port_matching_the_page_is_allowed(self, client, race) -> None:
        """The frontend builds `url` from `window.location.port` — the port
        the *page* was served on — but under a dev proxy (or the e2e/docs
        screenshot run) the request to this endpoint arrives with a
        different port on `request.url`, because the proxy rewrites the Host
        header it forwards (#944). The browser sets `Referer` to the page's
        own address for an ordinary same-origin `<img>` fetch, which is
        exactly the port `url` was built with, so a request carrying that
        header for a matching host is accepted rather than refused."""
        response = client.get(
            f"/api/printables/vote-qr/{race.id}.png",
            params={"url": f"http://localhost:5173/race/{race.id}/vote"},
            headers={"referer": f"http://localhost:5173/race/{race.id}/observation"},
        )
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/png"

    def test_a_referer_port_for_an_unrelated_host_is_still_refused(
        self, client, race
    ) -> None:
        """The `Referer` header only ever widens the allowed *port* for a
        host this request has already proven belongs to this instance
        (#866, #922) — it can never widen the allowed *host*. A phishing URL
        stays refused even when the caller forges a matching `Referer`."""
        response = client.get(
            f"/api/printables/vote-qr/{race.id}.png",
            params={"url": f"https://evil.example:5173/race/{race.id}/vote"},
            headers={"referer": f"https://evil.example:5173/race/{race.id}/vote"},
        )
        assert response.status_code == 400
        assert (
            "does not match this trusty track server"
            in response.json()["detail"].lower()
        )

    @pytest.mark.parametrize(
        "host",
        ["localhost", "127.0.0.1", "[::1]"],
    )
    def test_localhost_and_loopback_are_allowed(self, client, race, host: str) -> None:
        """Localhost and IPv4/IPv6 loopback addresses are recognized (#866)."""
        response = client.get(
            f"/api/printables/vote-qr/{race.id}.png",
            params={"url": f"http://{host}:8000/race/{race.id}/vote"},
        )
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/png"

    def test_lan_address_is_allowed(
        self, client, race, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Addresses found by network.lan_addresses() are allowed (#866)."""
        monkeypatch.setattr(
            "backend.services.network.lan_addresses",
            lambda: ["10.42.0.10"],
        )
        response = client.get(
            f"/api/printables/vote-qr/{race.id}.png",
            params={"url": f"http://10.42.0.10:8000/race/{race.id}/vote"},
        )
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/png"

    def test_mdns_hostname_is_allowed(
        self, client, race, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The discovery mDNS hostname is recognized as valid (#866)."""
        from backend.api import main
        from backend.services.discovery import MdnsResponder

        fake_responder = MdnsResponder(
            zeroconf=None,  # type: ignore[arg-type]
            infos=[],
            hostname="trustytrack-2.local",
        )
        monkeypatch.setattr(main, "MDNS_RESPONDER", fake_responder)

        response = client.get(
            f"/api/printables/vote-qr/{race.id}.png",
            params={"url": f"http://trustytrack-2.local:8000/race/{race.id}/vote"},
        )
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/png"

    def test_incoming_request_host_is_allowed(self, client, race) -> None:
        """Host matching request.url.hostname is allowed (#866)."""
        # TestClient uses "testserver" as hostname
        response = client.get(
            f"/api/printables/vote-qr/{race.id}.png",
            params={"url": f"http://testserver:8000/race/{race.id}/vote"},
        )
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/png"

    def test_missing_host_is_refused(self, client, race) -> None:
        """A URL with no host component must be rejected (#866)."""
        response = client.get(
            f"/api/printables/vote-qr/{race.id}.png",
            params={"url": f"http:///race/{race.id}/vote"},
        )
        assert response.status_code == 400
        assert "host" in response.json()["detail"].lower()

    def test_unlisted_ip_is_refused(
        self, client, race, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An IP address not belonging to this machine is refused (#866)."""
        monkeypatch.setattr(
            "backend.services.network.lan_addresses",
            lambda: ["192.168.1.10"],
        )
        response = client.get(
            f"/api/printables/vote-qr/{race.id}.png",
            params={"url": f"http://192.168.1.99:8000/race/{race.id}/vote"},
        )
        assert response.status_code == 400
        assert (
            "does not match this trusty track server"
            in response.json()["detail"].lower()
        )
