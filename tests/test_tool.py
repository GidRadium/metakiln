from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar, override

import pytest

from metakiln.tools.tool import (
    DoctorResult,
    DoctorStatus,
    Tool,
    ToolContractError,
)
from metakiln.tools.tool_config import ToolConfig


@dataclass
class LeafConfig(ToolConfig):
    NAME: ClassVar[str] = "leaf"


@dataclass
class OtherLeafConfig(ToolConfig):
    NAME: ClassVar[str] = "other"


@dataclass
class RootConfig(ToolConfig):
    NAME: ClassVar[str] = "root"

    leaf: LeafConfig = field(default_factory=LeafConfig)
    other: OtherLeafConfig = field(default_factory=OtherLeafConfig)


class LeafTool(Tool[LeafConfig]):
    name: ClassVar[str] = "leaf"

    closed: int
    fail_check: bool
    seen_network: bool | None

    def __init__(self, config: LeafConfig) -> None:
        super().__init__(config)
        self.closed = 0
        self.fail_check = False
        self.seen_network = None

    @override
    def check(self, *, check_network: bool = False) -> list[DoctorResult]:
        self.seen_network = check_network
        if self.fail_check:
            raise RuntimeError("leaf check failed")
        return [
            DoctorResult(
                tool=self.config.path,
                status=DoctorStatus.OK,
                code="leaf_ok",
                message="ok",
                details={"network": check_network},
            )
        ]

    @override
    def close(self) -> None:
        self.closed += 1


class OtherLeafTool(Tool[OtherLeafConfig]):
    name: ClassVar[str] = "other"

    @override
    def check(self, *, check_network: bool = False) -> list[DoctorResult]:
        return [
            DoctorResult(
                tool=self.config.path,
                status=DoctorStatus.WARN,
                code="other_warn",
                message="warn",
            )
        ]


class RootTool(Tool[RootConfig]):
    name: ClassVar[str] = "root"

    closed: int
    children_error: bool

    def __init__(self, config: RootConfig) -> None:
        super().__init__(config)
        self._leaf: LeafTool | None = None
        self._other: OtherLeafTool | None = None
        self.closed = 0
        self.children_error = False

    @property
    def leaf(self) -> LeafTool:
        if self._leaf is None:
            self._leaf = LeafTool(self.config.leaf)
        return self._leaf

    @property
    def other(self) -> OtherLeafTool:
        if self._other is None:
            self._other = OtherLeafTool(self.config.other)
        return self._other

    @property
    def leaf_initialized(self) -> bool:
        return self._leaf is not None

    @property
    def other_initialized(self) -> bool:
        return self._other is not None

    def install_leaf(self, leaf: LeafTool) -> None:
        self._leaf = leaf

    @override
    def children(self) -> Iterable[Tool[Any]]:  # pyright: ignore[reportExplicitAny]
        if self.children_error:
            raise RuntimeError("children failed")
        return (self.leaf, self.other)

    @override
    def close(self) -> None:
        if self._leaf is not None:
            self._leaf.close()
        if self._other is not None:
            self._other.close()
        self.closed += 1


class BadNameTool(Tool[LeafConfig]):
    name: ClassVar[str] = "wrong"


class NoNameTool(Tool[LeafConfig]):
    name: ClassVar[str] = ""


class BareTool(Tool[LeafConfig]):
    name: ClassVar[str] = "leaf"


def test_constructor_checks_config_type_and_name() -> None:
    config = LeafConfig()
    bad_config: object = "not-a-config"
    with pytest.raises(ToolContractError):
        _ = LeafTool(bad_config)  # pyright: ignore[reportArgumentType]
    with pytest.raises(ToolContractError):
        _ = BadNameTool(config)
    with pytest.raises(ToolContractError):
        _ = NoNameTool(config)


def test_children_are_lazy() -> None:
    root = RootTool(RootConfig())
    assert not root.leaf_initialized
    assert not root.other_initialized
    leaf = root.leaf
    assert isinstance(leaf, LeafTool)
    assert root.leaf is leaf
    assert not root.other_initialized


def test_doctor_recurses_and_passes_network_flag(tmp_path: Path) -> None:
    root = RootTool(RootConfig.load_from_dir(tmp_path))
    results = root.doctor()
    assert [result.tool for result in results] == ["root.leaf", "root.other"]
    assert results[0].status is DoctorStatus.OK
    assert results[0].details == {"network": False}
    assert root.leaf.seen_network is False
    assert results[1].status is DoctorStatus.WARN

    results_network = root.doctor(check_network=True)
    assert results_network[0].details == {"network": True}
    assert root.leaf.seen_network is True


def test_doctor_converts_check_error_to_fail_result(tmp_path: Path) -> None:
    root = RootTool(RootConfig.load_from_dir(tmp_path))
    root.leaf.fail_check = True
    results = root.doctor()
    assert len(results) == 2
    assert results[0].tool == "root.leaf"
    assert results[0].status is DoctorStatus.FAIL
    assert results[0].code == "check_error"
    assert "leaf check failed" in results[0].message
    assert results[1].status is DoctorStatus.WARN


def test_doctor_converts_children_error() -> None:
    root = RootTool(RootConfig())
    root.children_error = True
    results = root.doctor()
    assert len(results) == 1
    assert results[0].tool == "root"
    assert results[0].status is DoctorStatus.FAIL
    assert results[0].code == "tool_error"


def test_doctor_continues_when_child_doctor_raises(tmp_path: Path) -> None:
    class BrokenDoctorLeaf(LeafTool):
        @override
        def doctor(self, *, check_network: bool = False) -> list[DoctorResult]:
            raise RuntimeError("boom")

    root = RootTool(RootConfig.load_from_dir(tmp_path))
    root.install_leaf(BrokenDoctorLeaf(root.config.leaf))
    results = root.doctor()
    assert len(results) == 2
    assert results[0].tool == "root.leaf"
    assert results[0].status is DoctorStatus.FAIL
    assert results[0].code == "tool_error"
    assert results[1].tool == "root.other"


def test_close_and_context_manager() -> None:
    config = RootConfig()
    root = RootTool(config)
    # Base close does not touch children until they are initialized.
    _ = root.leaf
    assert not root.other_initialized
    with root as same:
        assert same is root
    assert root.closed == 1
    assert root.leaf.closed == 1
    assert not root.other_initialized
    root.close()
    assert root.closed == 2


def test_base_tool_has_offline_empty_doctor() -> None:
    tool = BareTool(LeafConfig())
    assert tool.config.path == "leaf"
    assert tool.children() == ()
    assert tool.check(check_network=True) == []
