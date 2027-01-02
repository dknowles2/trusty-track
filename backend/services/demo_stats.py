"""In-memory demo usage counter and periodic/shutdown flusher.

Runs only when ``TRUSTYTRACK_DEMO_MODE`` is enabled and
``TRUSTYTRACK_DEMO_STATS_URL`` is set. Flushes anonymous daily counters every
few minutes and once more on shutdown (before Cloud Run scales to zero).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx

from backend.domain import demo_stats as domain_demo_stats

logger = logging.getLogger(__name__)


def _utc_day() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


async def post_demo_batch(
    payload: dict[str, Any],
    *,
    url: str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> bool:
    """POST *payload* to the demo stats collector. Returns True on HTTP 2xx."""
    try:
        async with httpx.AsyncClient(
            timeout=domain_demo_stats.HTTP_TIMEOUT_SECONDS,
            transport=transport,
        ) as client:
            response = await client.post(
                url,
                json=payload,
                headers={"Content-Type": "application/json"},
            )
        if 200 <= response.status_code < 300:
            return True
        logger.debug("Demo stats collector returned HTTP %s.", response.status_code)
        return False
    except Exception as exc:
        logger.debug("Demo stats flush failed: %s", exc)
        return False


# Module-level hook replaced by `conftest.py`'s `no_real_demo_stats` fixture.
send_demo_batch = post_demo_batch


class DemoStatsCollector:
    """Thread-safe in-memory counter buffer with periodic and shutdown flush."""

    def __init__(
        self,
        *,
        flush_interval_seconds: float = (
            domain_demo_stats.DEFAULT_FLUSH_INTERVAL_SECONDS
        ),
        sender: Callable[..., Any] | None = None,
        day_fn: Callable[[], str] = _utc_day,
    ) -> None:
        self._lock = threading.Lock()
        self._actions: Counter[str] = Counter()
        self._views: Counter[str] = Counter()
        self._themes: Counter[str] = Counter()
        self._refused: Counter[str] = Counter()
        self._interval = flush_interval_seconds
        self._sender = sender
        self._day_fn = day_fn
        self._stop_event: asyncio.Event | None = None
        self._task: asyncio.Task[None] | None = None

    def record_action(self, name: str) -> None:
        if name in domain_demo_stats.ALLOWED_ACTIONS:
            with self._lock:
                self._actions[name] += 1

    def record_view(self, name: str) -> None:
        if name in domain_demo_stats.ALLOWED_VIEWS:
            with self._lock:
                self._views[name] += 1

    def record_theme(self, theme_key: str | None) -> None:
        if theme_key and theme_key in domain_demo_stats.ALLOWED_THEMES:
            with self._lock:
                self._themes[theme_key] += 1

    def record_refused(self, name: str) -> None:
        if domain_demo_stats.is_valid_refused_name(name):
            with self._lock:
                self._refused[name] += 1

    def clear(self) -> None:
        with self._lock:
            self._actions.clear()
            self._views.clear()
            self._themes.clear()
            self._refused.clear()

    def _remerge(self, payload: dict[str, Any]) -> None:
        """Restore drained counts after a failed periodic flush."""
        with self._lock:
            for k, v in payload.get("actions", {}).items():
                self._actions[k] += int(v)
            for k, v in payload.get("views", {}).items():
                self._views[k] += int(v)
            for k, v in payload.get("themes", {}).items():
                self._themes[k] += int(v)
            for k, v in payload.get("refused", {}).items():
                self._refused[k] += int(v)

    def drain(self) -> dict[str, Any] | None:
        """Atomically swap out accumulated counts, or return None if empty."""
        with self._lock:
            if not (self._actions or self._views or self._themes or self._refused):
                return None
            actions = dict(self._actions)
            views = dict(self._views)
            themes = dict(self._themes)
            refused = dict(self._refused)
            self._actions.clear()
            self._views.clear()
            self._themes.clear()
            self._refused.clear()

        payload = domain_demo_stats.build_batch_payload(
            day=self._day_fn(),
            actions=actions,
            views=views,
            themes=themes,
            refused=refused,
        )
        if not (
            payload["actions"]
            or payload["views"]
            or payload["themes"]
            or payload["refused"]
        ):
            return None
        return payload

    async def flush_once(self, *, requeue_on_failure: bool = True) -> bool:
        """Flush buffered counters once if demo stats are configured."""
        url = domain_demo_stats.endpoint_url()
        if not url:
            self.clear()
            return False
        payload = self.drain()
        if payload is None:
            return False
        sender_fn = self._sender if self._sender is not None else send_demo_batch
        try:
            sent = bool(await sender_fn(payload, url=url))
        except Exception as exc:
            logger.debug("Demo stats flush raised: %s", exc)
            sent = False
        if not sent and requeue_on_failure:
            self._remerge(payload)
        return sent

    def start(self) -> None:
        """Start the periodic flush task when demo stats are configured."""
        if not domain_demo_stats.endpoint_url():
            return
        if self._task is not None and not self._task.done():
            return
        self._stop_event = asyncio.Event()
        self._task = asyncio.create_task(self._loop(), name="demo-stats-flusher")

    async def stop(self) -> None:
        """Signal the loop to exit, wait for any in-flight flush, and flush once more.

        Bounded by ``HTTP_TIMEOUT_SECONDS`` so Cloud Run's SIGTERM grace window
        is never exceeded.
        """
        if self._stop_event is not None:
            self._stop_event.set()
        if self._task is not None:
            try:
                await asyncio.wait_for(
                    self._task, timeout=domain_demo_stats.HTTP_TIMEOUT_SECONDS
                )
            except TimeoutError:
                self._task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await self._task
            except asyncio.CancelledError:
                raise
            finally:
                self._task = None
                self._stop_event = None
        if domain_demo_stats.endpoint_url():
            with contextlib.suppress(TimeoutError, Exception):
                await asyncio.wait_for(
                    self.flush_once(requeue_on_failure=False),
                    timeout=domain_demo_stats.HTTP_TIMEOUT_SECONDS,
                )

    async def _loop(self) -> None:
        stop_event = self._stop_event
        assert stop_event is not None
        while not stop_event.is_set():
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop_event.wait(), timeout=self._interval)
            if stop_event.is_set():
                break
            await self.flush_once(requeue_on_failure=True)


collector = DemoStatsCollector()
