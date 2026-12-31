"""Base Tool class and doctor result values."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, ClassVar, Generic, TypeVar

from .tool_config import ToolConfig


class DoctorStatus(StrEnum):
    OK = "ok"
    WARN = "warn"
    FAIL = "fail"
    SKIP = "skip"


@dataclass(frozen=True, slots=True)
class DoctorResult:
    tool: str
    status: DoctorStatus
    code: str
    message: str
    details: Mapping[str, object] = field(default_factory=dict)


class ToolError(Exception):
    """Base class for errors raised by tools."""


class ToolUnavailable(ToolError):
    """The tool cannot be provided or initialized."""


class ToolContractError(ToolError):
    """Tool/ToolConfig contract violation."""


C = TypeVar("C", bound=ToolConfig)


class Tool(Generic[C]):
    """Base class for all tools."""

    name: ClassVar[str] = ""

    def __init__(self, config: C) -> None:
        if not isinstance(config, ToolConfig):
            raise ToolContractError(
                f"{type(self).__name__}: expected ToolConfig, "
                f"got {type(config).__name__}"
            )
        tool_name = type(self).name
        if not tool_name:
            raise ToolContractError(f"{type(self).__name__}: Tool.name is not set")
        if tool_name != config.NAME:
            raise ToolContractError(
                f"{type(self).__name__}: name {tool_name!r} "
                f"!= config.NAME {config.NAME!r}"
            )
        self.config: C = config

    def check(self, *, check_network: bool = False) -> list[DoctorResult]:
        return []

    def children(self) -> Iterable["Tool[Any]"]:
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
        except Exception as exc:
            results.append(self._error_result(exc, code="check_error"))

        try:
            children = tuple(self.children())
        except Exception as exc:
            results.append(self._error_result(exc, code="tool_error"))
            return results

        for child in children:
            try:
                results.extend(child.doctor(check_network=check_network))
            except Exception as exc:
                if isinstance(child, Tool):
                    results.append(child._error_result(exc, code="tool_error"))
                else:
                    results.append(self._error_result(exc, code="tool_error"))
        return results

    def close(self) -> None:
        """Release resources owned by this tool."""

    def __enter__(self) -> "Tool[C]":
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: object,
    ) -> None:
        self.close()


__all__ = [
    "DoctorResult",
    "DoctorStatus",
    "Tool",
    "ToolContractError",
    "ToolError",
    "ToolUnavailable",
]
