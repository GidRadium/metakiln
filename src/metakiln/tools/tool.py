"""Base Tool class and doctor result values."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, ClassVar, Self

from .tool_config import ToolConfig


class DoctorStatus(StrEnum):
    OK = "ok"
    WARN = "warn"
    FAIL = "fail"
    SKIP = "skip"


def _empty_details() -> dict[str, object]:
    return {}


@dataclass(frozen=True, slots=True)
class DoctorResult:
    tool: str
    status: DoctorStatus
    code: str
    message: str
    details: Mapping[str, object] = field(default_factory=_empty_details)


class ToolError(Exception):
    """Base class for errors raised by tools."""


class ToolUnavailable(ToolError):
    """The tool cannot be provided or initialized."""


class ToolContractError(ToolError):
    """Tool/ToolConfig contract violation."""


def _ensure_tool_config(config: object) -> ToolConfig:
    if not isinstance(config, ToolConfig):
        raise ToolContractError(f"expected ToolConfig, got {type(config).__name__}")
    return config


class Tool[C: ToolConfig]:
    """Base class for all tools."""

    name: ClassVar[str] = ""

    def __init__(self, config: C) -> None:
        checked = _ensure_tool_config(config)
        tool_name = type(self).name
        if not tool_name:
            raise ToolContractError(f"{type(self).__name__}: Tool.name is not set")
        if tool_name != checked.NAME:
            raise ToolContractError(
                f"{type(self).__name__}: name {tool_name!r} != config.NAME {checked.NAME!r}"
            )
        self.config: C = config

    def check(self, *, check_network: bool = False) -> list[DoctorResult]:
        _ = check_network
        return []

    def children(self) -> Iterable[Tool[Any]]:  # pyright: ignore[reportExplicitAny]
        return ()

    def _error_result(self, exc: Exception, *, code: str) -> DoctorResult:
        message = str(exc) or type(exc).__name__
        return DoctorResult(
            tool=self.config.path or self.name,
            status=DoctorStatus.FAIL,
            code=code,
            message=message,
        )

    def doctor(self, *, check_network: bool = False) -> list[DoctorResult]:
        results: list[DoctorResult] = []
        try:
            results.extend(self.check(check_network=check_network))
        except Exception as exc:  # noqa: BLE001 - doctor isolates failures
            results.append(self._error_result(exc, code="check_error"))

        try:
            children = tuple(self.children())
        except Exception as exc:  # noqa: BLE001 - doctor isolates failures
            results.append(self._error_result(exc, code="tool_error"))
            return results

        for child in children:
            try:
                results.extend(child.doctor(check_network=check_network))
            except Exception as exc:  # noqa: BLE001 - doctor isolates failures
                try:
                    results.append(child._error_result(exc, code="tool_error"))
                except Exception:  # noqa: BLE001 - fall back to own path
                    results.append(self._error_result(exc, code="tool_error"))
        return results

    def close(self) -> None:
        """Release resources owned by this tool."""

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: object,
    ) -> None:
        _ = (exc_type, exc, tb)
        self.close()


__all__ = [
    "DoctorResult",
    "DoctorStatus",
    "Tool",
    "ToolContractError",
    "ToolError",
    "ToolUnavailable",
]
