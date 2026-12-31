"""Basic package smoke test."""

import importlib

import metakiln


def test_package_imports() -> None:
    assert metakiln.__version__ == "0.1.0"


def test_skeleton_modules_import() -> None:
    modules = (
        "metakiln.domain",
        "metakiln.metadata",
        "metakiln.tools",
        "metakiln.tools.tool",
        "metakiln.tools.tool_config",
        "metakiln.tools.metakiln",
        "metakiln.tools.metakiln.config",
        "metakiln.tools.metakiln.tool",
        "metakiln.tools.metakiln.search",
        "metakiln.tools.metakiln.acquire",
        "metakiln.tools.metakiln.analyze",
        "metakiln.tools.metakiln.merge",
        "metakiln.tools.metakiln.write",
        "metakiln.cli",
    )
    for name in modules:
        _ = importlib.import_module(name)
