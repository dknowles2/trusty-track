"""Strawberry GraphQL extension recording anonymous public demo usage.

Synchronous ``resolve`` (matching ``AuditExtension``, ``DemoPolicyExtension``,
``RolePolicyExtension``, and ``RaceLockExtension``) so ``execute_sync`` keeps
working and ordinary installs pay zero coroutine allocation overhead.
"""

from __future__ import annotations

import inspect
from typing import Any

from strawberry.extensions import SchemaExtension

from backend.api.auth import PermissionDeniedError
from backend.api.demo_policy import REFUSED_MUTATIONS
from backend.domain import demo_stats as domain_demo_stats
from backend.services import demo_stats as demo_stats_service


def _record_mutation_success(field_name: str, kwargs: dict[str, Any]) -> None:
    demo_stats_service.collector.record_action(field_name)
    if field_name == "setThemes":
        # Strawberry passes camelCase wire names to SchemaExtension.resolve.
        display_theme = kwargs.get("displayTheme") or kwargs.get("display_theme")
        printables_theme = kwargs.get("printablesTheme") or kwargs.get(
            "printables_theme"
        )
        if isinstance(display_theme, str):
            demo_stats_service.collector.record_theme(display_theme)
        if isinstance(printables_theme, str):
            demo_stats_service.collector.record_theme(printables_theme)


class DemoStatsExtension(SchemaExtension):
    """Count allowlisted queries, mutations, themes, and demo refusals."""

    def resolve(
        self,
        _next: Any,
        root: Any,
        info: Any,
        *args: Any,
        **kwargs: Any,
    ) -> Any:
        parent_name = info.parent_type.name if info.parent_type else None
        if (
            parent_name not in ("Query", "Mutation")
            or not domain_demo_stats.endpoint_url()
        ):
            return _next(root, info, *args, **kwargs)

        field_name = info.field_name
        if parent_name == "Query":
            result = _next(root, info, *args, **kwargs)
            if inspect.isawaitable(result):
                return self._finish_query(result, field_name)
            demo_stats_service.collector.record_view(field_name)
            return result

        # Mutation
        try:
            result = _next(root, info, *args, **kwargs)
        except PermissionDeniedError:
            if field_name in REFUSED_MUTATIONS:
                demo_stats_service.collector.record_refused(field_name)
            raise

        if inspect.isawaitable(result):
            return self._finish_mutation(result, field_name, kwargs)

        _record_mutation_success(field_name, kwargs)
        return result

    @staticmethod
    async def _finish_query(awaitable: Any, field_name: str) -> Any:
        value = await awaitable
        demo_stats_service.collector.record_view(field_name)
        return value

    @staticmethod
    async def _finish_mutation(
        awaitable: Any, field_name: str, kwargs: dict[str, Any]
    ) -> Any:
        try:
            value = await awaitable
        except PermissionDeniedError:
            if field_name in REFUSED_MUTATIONS:
                demo_stats_service.collector.record_refused(field_name)
            raise
        _record_mutation_success(field_name, kwargs)
        return value
