"""Typed configuration tree for MetaKiln tools.

The module provides the base :class:`ToolConfig` dataclass together with
loading/saving helpers, validation, temporary overrides and field inheritance.
"""

from __future__ import annotations

import copy
import os
import re
import stat
import sys
import tempfile
import tomllib
import types as types_mod
from annotationlib import Format, get_annotations
from collections.abc import Callable, Iterator, Mapping
from dataclasses import MISSING, dataclass, field, fields
from enum import StrEnum
from pathlib import Path
from typing import (
    ClassVar,
    Final,
    Self,
    cast,
    final,
    get_args,
    get_origin,
    get_type_hints,
    override,
)

import tomlkit
from tomlkit.exceptions import ParseError as TomlKitParseError

_NAME_RE = re.compile(r"^[a-z0-9_]+$")
_INTERNAL_FIELDS = frozenset(
    {
        "warnings",
        "_source_path",
        "_path",
        "_read_only",
        "_local_inherited",
    }
)
_MISSING = object()
_REMOVE = object()
_UNRESOLVED = object()


@final
class _UnsetType:
    """Singleton sentinel meaning "inherit from the nearest ancestor"."""

    __slots__ = ()

    @override
    def __repr__(self) -> str:
        return "UNSET"

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, memo: object) -> Self:
        return self


UNSET: Final[_UnsetType] = _UnsetType()


class ConfigError(Exception):
    """Base class for all configuration errors."""

    message: str
    path: str | None
    source: Path | None

    def __init__(
        self,
        message: str,
        *,
        path: str | None = None,
        source: Path | None = None,
    ) -> None:
        self.message = message
        self.path = path
        self.source = source
        super().__init__(self._format_message())

    def _format_message(self) -> str:
        context: list[str] = []
        if self.path:
            context.append(f"path={self.path}")
        if self.source is not None:
            context.append(f"file={self.source}")
        if not context:
            return self.message
        return f"{self.message} ({', '.join(context)})"

    def with_context(
        self,
        *,
        path: str | None = None,
        source: Path | None = None,
    ) -> Self:
        new_path = self.path if self.path is not None else path
        new_source = self.source if self.source is not None else source
        if new_path == self.path and new_source == self.source:
            return self
        return type(self)(self.message, path=new_path, source=new_source)


class ConfigParseError(ConfigError):
    """TOML file could not be parsed."""


class ConfigFileError(ConfigError):
    """A config or target file could not be read or written."""


class ConfigPathError(ConfigError):
    """Unknown or invalid public config path."""


class ConfigValueError(ConfigError):
    """A value does not match its field or failed validation."""


class ConfigNotLoaded(ConfigError):
    """Persistent operation requested for a config without a source path."""


class ConfigReadOnly(ConfigError):
    """Persistent operation requested for a read-only override copy."""


@dataclass(frozen=True, slots=True)
class ConfigWarning:
    path: str
    message: str
    source: Path | None = None


@dataclass(frozen=True, slots=True)
class _FieldType:
    kind: str  # str | int | float | bool | path | enum | tuple | list
    optional: bool = False
    enum_type: type[StrEnum] | None = None
    item: _FieldType | None = None


@dataclass(frozen=True, slots=True)
class _FieldSpec:
    name: str
    ft: _FieldType | None
    child_class: type[ToolConfig] | None
    default: object
    default_factory: Callable[[], object] | None
    inherit: bool


@dataclass(frozen=True, slots=True)
class _ConfigSchema:
    cls: type[ToolConfig]
    leaf_fields: tuple[_FieldSpec, ...]
    child_fields: tuple[_FieldSpec, ...]
    leaf_map: Mapping[str, _FieldSpec]
    inherited_fields: tuple[_FieldSpec, ...]


_schema_cache: dict[type[ToolConfig], _ConfigSchema] = {}


def _field_path(node: ToolConfig, field_name: str) -> str:
    base = node.path
    return f"{base}.{field_name}" if base else field_name


def _validate_name(
    name: object,
    *,
    path: str | None = None,
    source: Path | None = None,
) -> None:
    if not isinstance(name, str) or not _NAME_RE.fullmatch(name):
        raise ConfigValueError(
            f"invalid tool NAME {name!r}: expected [a-z0-9_]+",
            path=path,
            source=source,
        )


def _build_scalar_type(tp: object) -> _FieldType:
    if tp is str:
        return _FieldType("str")
    if tp is int:
        return _FieldType("int")
    if tp is float:
        return _FieldType("float")
    if tp is bool:
        return _FieldType("bool")
    if tp is Path:
        return _FieldType("path")
    if isinstance(tp, type) and issubclass(tp, StrEnum):
        return _FieldType("enum", enum_type=tp)
    raise TypeError(f"unsupported config field type: {tp!r}")


def _build_non_optional_type(tp: object) -> _FieldType:
    origin = get_origin(tp)
    if origin is tuple:
        args = cast(tuple[object, ...], get_args(tp))
        if len(args) != 2 or args[1] is not Ellipsis:
            raise TypeError(
                f"unsupported tuple type {tp!r}: only tuple[T, ...] is supported"
            )
        item = _build_scalar_type(args[0])
        return _FieldType("tuple", item=item)
    if origin is list:
        args = cast(tuple[object, ...], get_args(tp))
        if len(args) != 1:
            raise TypeError(f"unsupported list type {tp!r}")
        item = _build_scalar_type(args[0])
        return _FieldType("list", item=item)
    return _build_scalar_type(tp)


def _build_field_type(annotation: object) -> _FieldType:
    optional = False
    tp = annotation
    origin = get_origin(tp)
    if origin is types_mod.UnionType:
        args = cast(tuple[object, ...], get_args(tp))
        if len(args) != 2 or type(None) not in args:
            raise TypeError(f"unsupported union config type: {tp!r}")
        optional = True
        tp = args[0] if args[1] is type(None) else args[1]
        if get_origin(tp) is types_mod.UnionType:
            raise TypeError(f"nested optional config type is not supported: {tp!r}")
    base = _build_non_optional_type(tp)
    if optional:
        return _FieldType(
            kind=base.kind,
            optional=True,
            enum_type=base.enum_type,
            item=base.item,
        )
    return base


def _is_inheritable_type(ft: _FieldType) -> bool:
    if ft.kind in {"str", "int", "float", "bool", "enum", "path"} and not ft.optional:
        return True
    if ft.kind in {"str", "path"} and ft.optional:
        return True
    return bool(ft.kind in {"tuple", "list"} and not ft.optional)


def _is_optional_text(ft: _FieldType) -> bool:
    return ft.optional and ft.kind in {"str", "path"}


def _is_sequence(ft: _FieldType) -> bool:
    return ft.kind in {"tuple", "list"}


def _type_label(ft: _FieldType) -> str:
    if ft.kind == "enum":
        base = ft.enum_type.__name__ if ft.enum_type is not None else "enum"
    elif ft.kind in {"tuple", "list"}:
        item = _type_label(ft.item) if ft.item is not None else "?"
        base = f"{ft.kind}[{item}]"
    else:
        base = ft.kind
    return f"{base} | None" if ft.optional else base


def _default_value(spec: _FieldSpec) -> object:
    if spec.default is not MISSING:
        return copy.deepcopy(spec.default)
    if spec.default_factory is not None:
        return spec.default_factory()
    raise TypeError(f"config field {spec.name!r} has no default")


def _values_equal(left: object, right: object) -> bool:
    if type(left) is not type(right):
        if isinstance(left, (list, tuple)) and isinstance(right, (list, tuple)):
            left_items = cast(list[object] | tuple[object, ...], left)
            right_items = cast(list[object] | tuple[object, ...], right)
            return list(left_items) == list(right_items)
        return False
    return bool(left == right)


def _resolve_path(
    raw: object,
    *,
    base_dir: Path,
    path: str,
    source: Path | None,
) -> Path:
    if isinstance(raw, str):
        if raw == "":
            raise ConfigValueError("path must not be empty", path=path, source=source)
        candidate = Path(raw).expanduser()
    elif isinstance(raw, os.PathLike):
        fspath = os.fspath(raw)
        if not isinstance(fspath, str):
            raise ConfigValueError(
                f"expected path string, got {type(fspath).__name__}",
                path=path,
                source=source,
            )
        candidate = Path(fspath).expanduser()
    else:
        raise ConfigValueError(
            f"expected path string, got {type(raw).__name__}",
            path=path,
            source=source,
        )
    if not candidate.is_absolute():
        candidate = base_dir / candidate
    return candidate.resolve(strict=False)


def _parse_toml_value(
    ft: _FieldType,
    raw: object,
    *,
    path: str,
    source: Path | None,
    config_dir: Path,
    inherited: bool,
) -> object:
    if inherited and _is_optional_text(ft) and isinstance(raw, str) and raw == "":
        return None
    kind = ft.kind
    if kind == "str":
        if not isinstance(raw, str):
            raise ConfigValueError(
                f"expected str, got {type(raw).__name__}", path=path, source=source
            )
        return raw
    if kind == "int":
        if type(raw) is not int:
            raise ConfigValueError(
                f"expected int, got {type(raw).__name__}", path=path, source=source
            )
        return raw
    if kind == "float":
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise ConfigValueError(
                f"expected float, got {type(raw).__name__}", path=path, source=source
            )
        return float(raw)
    if kind == "bool":
        if type(raw) is not bool:
            raise ConfigValueError(
                f"expected bool, got {type(raw).__name__}", path=path, source=source
            )
        return raw
    if kind == "path":
        return _resolve_path(raw, base_dir=config_dir, path=path, source=source)
    if kind == "enum":
        if not isinstance(raw, str):
            raise ConfigValueError(
                f"expected {_type_label(ft)}, got {type(raw).__name__}",
                path=path,
                source=source,
            )
        assert ft.enum_type is not None
        try:
            return ft.enum_type(raw)
        except ValueError as exc:
            allowed = ", ".join(repr(member.value) for member in ft.enum_type)
            raise ConfigValueError(
                f"expected one of {allowed}, got invalid value",
                path=path,
                source=source,
            ) from exc
    if kind in {"tuple", "list"}:
        if not isinstance(raw, list):
            raise ConfigValueError(
                f"expected {kind}, got {type(raw).__name__}", path=path, source=source
            )
        assert ft.item is not None
        raw_items = cast(list[object], raw)
        parsed = [
            _parse_toml_value(
                ft.item,
                item,
                path=f"{path}[{index}]",
                source=source,
                config_dir=config_dir,
                inherited=False,
            )
            for index, item in enumerate(raw_items)
        ]
        return tuple(parsed) if kind == "tuple" else parsed
    raise ConfigValueError(f"unsupported field type {kind}", path=path, source=source)


def _check_effective_value(
    ft: _FieldType,
    value: object,
    *,
    path: str,
    source: Path | None,
) -> None:
    if value is None:
        if ft.optional:
            return
        raise ConfigValueError(
            f"expected {_type_label(ft)}, got None", path=path, source=source
        )
    kind = ft.kind
    if kind == "str":
        if not isinstance(value, str):
            raise ConfigValueError(
                f"expected str, got {type(value).__name__}", path=path, source=source
            )
    elif kind == "int":
        if type(value) is not int:
            raise ConfigValueError(
                f"expected int, got {type(value).__name__}", path=path, source=source
            )
    elif kind == "float":
        if type(value) not in (int, float):
            raise ConfigValueError(
                f"expected float, got {type(value).__name__}", path=path, source=source
            )
    elif kind == "bool":
        if type(value) is not bool:
            raise ConfigValueError(
                f"expected bool, got {type(value).__name__}", path=path, source=source
            )
    elif kind == "path":
        if not isinstance(value, Path):
            raise ConfigValueError(
                f"expected Path, got {type(value).__name__}", path=path, source=source
            )
    elif kind == "enum":
        assert ft.enum_type is not None
        if not isinstance(value, ft.enum_type):
            raise ConfigValueError(
                f"expected {_type_label(ft)}, got {type(value).__name__}",
                path=path,
                source=source,
            )
    elif kind in {"tuple", "list"}:
        expected = tuple if kind == "tuple" else list
        if not isinstance(value, expected):
            raise ConfigValueError(
                f"expected {kind}, got {type(value).__name__}", path=path, source=source
            )
        assert ft.item is not None
        items = cast(tuple[object, ...] | list[object], value)
        for index, item in enumerate(items):
            _check_effective_value(
                ft.item, item, path=f"{path}[{index}]", source=source
            )
    else:
        raise ConfigValueError(
            f"unsupported field type {kind}", path=path, source=source
        )


def _coerce_python_value(
    ft: _FieldType,
    value: object,
    *,
    path: str,
    source: Path | None,
    config_dir: Path,
    inherited: bool,
) -> object:
    if value is None:
        if ft.optional:
            return None
        raise ConfigValueError(
            f"expected {_type_label(ft)}, got None", path=path, source=source
        )
    if inherited and _is_optional_text(ft) and isinstance(value, str) and value == "":
        return None
    kind = ft.kind
    if kind == "str":
        if not isinstance(value, str):
            raise ConfigValueError(
                f"expected str, got {type(value).__name__}", path=path, source=source
            )
        return value
    if kind == "int":
        if type(value) is not int:
            raise ConfigValueError(
                f"expected int, got {type(value).__name__}", path=path, source=source
            )
        return value
    if kind == "float":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ConfigValueError(
                f"expected float, got {type(value).__name__}", path=path, source=source
            )
        return float(value)
    if kind == "bool":
        if type(value) is not bool:
            raise ConfigValueError(
                f"expected bool, got {type(value).__name__}", path=path, source=source
            )
        return value
    if kind == "path":
        return _resolve_path(value, base_dir=config_dir, path=path, source=source)
    if kind == "enum":
        assert ft.enum_type is not None
        if isinstance(value, ft.enum_type):
            return value
        if isinstance(value, str):
            try:
                return ft.enum_type(value)
            except ValueError as exc:
                allowed = ", ".join(repr(member.value) for member in ft.enum_type)
                raise ConfigValueError(
                    f"expected one of {allowed}, got invalid value",
                    path=path,
                    source=source,
                ) from exc
        raise ConfigValueError(
            f"expected {_type_label(ft)}, got {type(value).__name__}",
            path=path,
            source=source,
        )
    if kind in {"tuple", "list"}:
        if not isinstance(value, (list, tuple)):
            raise ConfigValueError(
                f"expected {kind}, got {type(value).__name__}", path=path, source=source
            )
        assert ft.item is not None
        items = cast(list[object] | tuple[object, ...], value)
        parsed = [
            _coerce_python_value(
                ft.item,
                item,
                path=f"{path}[{index}]",
                source=source,
                config_dir=config_dir,
                inherited=False,
            )
            for index, item in enumerate(items)
        ]
        return tuple(parsed) if kind == "tuple" else parsed
    raise ConfigValueError(f"unsupported field type {kind}", path=path, source=source)


def _to_toml_value(ft: _FieldType, value: object) -> object:
    if value is None:
        return None
    kind = ft.kind
    if kind == "path":
        assert isinstance(value, Path)
        return str(value)
    if kind == "enum":
        assert isinstance(value, StrEnum)
        return value.value
    if kind in {"tuple", "list"}:
        assert ft.item is not None
        values = cast(list[object] | tuple[object, ...], value)
        return [_to_toml_value(ft.item, item) for item in values]
    return value


def _resolve_hints(cls: type[ToolConfig]) -> dict[str, object]:
    try:
        return get_type_hints(cls)
    except NameError:
        pass
    module = sys.modules.get(cls.__module__)
    namespace: dict[str, object] = dict(vars(module)) if module is not None else {}
    namespace[cls.__name__] = cls
    hints: dict[str, object] = {}
    for base in reversed(cls.__mro__):
        annotations = get_annotations(base, format=Format.STRING, eval_str=False)
        for name, raw in annotations.items():
            try:
                hints[name] = eval(raw, namespace, namespace)
            except NameError, TypeError, AttributeError, SyntaxError:
                hints[name] = _UNRESOLVED
    return hints


def _build_schema(cls: type[ToolConfig]) -> _ConfigSchema:
    hints = _resolve_hints(cls)
    leaf_fields: list[_FieldSpec] = []
    child_fields: list[_FieldSpec] = []

    for dc_field in fields(cls):
        if dc_field.name in _INTERNAL_FIELDS:
            continue
        annotation = hints.get(dc_field.name, dc_field.type)
        raw_default = cast(object, dc_field.default)
        default = raw_default if raw_default is not MISSING else _MISSING
        factory: Callable[[], object] | None = None
        if dc_field.default_factory is not MISSING:
            factory = cast(Callable[[], object], dc_field.default_factory)
        if default is _MISSING and factory is None:
            raise TypeError(
                f"{cls.__name__}.{dc_field.name}: config field must have a default"
            )
        if annotation is _UNRESOLVED:
            if default is not _MISSING and isinstance(default, ToolConfig):
                annotation = type(default)
            elif isinstance(factory, type) and issubclass(factory, ToolConfig):
                annotation = factory
            else:
                raise TypeError(
                    f"{cls.__name__}.{dc_field.name}: cannot resolve annotation"
                )

        inherit_raw = cast(object, dc_field.metadata.get("inherit", False))
        if not isinstance(inherit_raw, bool):
            raise TypeError(
                f"{cls.__name__}.{dc_field.name}: metadata 'inherit' must be bool"
            )

        if isinstance(annotation, type) and issubclass(annotation, ToolConfig):
            if inherit_raw:
                raise TypeError(
                    f"{cls.__name__}.{dc_field.name}: child config cannot be inherited"
                )
            child_fields.append(
                _FieldSpec(
                    name=dc_field.name,
                    ft=None,
                    child_class=annotation,
                    default=default,
                    default_factory=factory,
                    inherit=False,
                )
            )
            continue
        if default is not _MISSING and isinstance(default, ToolConfig):
            raise TypeError(
                f"{cls.__name__}.{dc_field.name}: ToolConfig field must be annotated with a ToolConfig subclass"
            )

        annotation = cast(object, annotation)
        ft = _build_field_type(annotation)
        if inherit_raw:
            if factory is not None:
                raise TypeError(
                    f"{cls.__name__}.{dc_field.name}: inherited field cannot use default_factory"
                )
            if not _is_inheritable_type(ft):
                raise TypeError(
                    f"{cls.__name__}.{dc_field.name}: type {_type_label(ft)} cannot be marked as inherited"
                )

        leaf_fields.append(
            _FieldSpec(
                name=dc_field.name,
                ft=ft,
                child_class=None,
                default=default,
                default_factory=factory,
                inherit=inherit_raw,
            )
        )

    leaf_tuple = tuple(leaf_fields)
    return _ConfigSchema(
        cls=cls,
        leaf_fields=leaf_tuple,
        child_fields=tuple(child_fields),
        leaf_map={spec.name: spec for spec in leaf_tuple},
        inherited_fields=tuple(spec for spec in leaf_tuple if spec.inherit),
    )


def _get_schema(cls: type[ToolConfig]) -> _ConfigSchema:
    schema = _schema_cache.get(cls)
    if schema is None:
        schema = _build_schema(cls)
        _schema_cache[cls] = schema
    return schema


def _child_entries(node: ToolConfig) -> list[tuple[_FieldSpec, ToolConfig]]:
    schema = _get_schema(type(node))
    entries: list[tuple[_FieldSpec, ToolConfig]] = []
    seen: set[str] = set()
    source_path = node.source_path
    for spec in schema.child_fields:
        child = cast(object, getattr(node, spec.name))
        if not isinstance(child, ToolConfig):
            raise ConfigValueError(
                f"field {spec.name!r} must be a ToolConfig instance",
                path=_field_path(node, spec.name),
                source=source_path,
            )
        if spec.child_class is not None and not isinstance(child, spec.child_class):
            raise ConfigValueError(
                f"field {spec.name!r} must be {spec.child_class.__name__}",
                path=_field_path(node, spec.name),
                source=source_path,
            )
        if spec.name != child.NAME:
            raise ConfigValueError(
                f"child field {spec.name!r} must match child NAME {child.NAME!r}",
                path=_field_path(node, spec.name),
                source=source_path,
            )
        _validate_name(
            child.NAME,
            path=_field_path(node, spec.name),
            source=source_path,
        )
        if child.NAME in seen:
            raise ConfigValueError(
                f"duplicate child NAME {child.NAME!r}",
                path=_field_path(node, spec.name),
                source=source_path,
            )
        seen.add(child.NAME)
        entries.append((spec, child))
    return entries


def _config_dir(node: ToolConfig) -> Path:
    source_path = node.source_path
    if source_path is not None:
        return source_path.parent
    return Path.cwd()


def _read_toml(path: Path) -> dict[str, object]:
    if not path.is_file():
        raise ConfigFileError("config path is not a regular file", source=path)
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise ConfigParseError(f"invalid TOML: {exc}", source=path) from exc
    except OSError as exc:
        raise ConfigFileError(f"cannot read config file: {exc}", source=path) from exc
    return cast(dict[str, object], data)


def _atomic_write(path: Path, data: bytes, *, default_mode: int) -> None:
    temp_path: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        mode = default_mode
        if path.exists():
            if not path.is_file():
                raise ConfigFileError("target path is not a regular file", source=path)
            mode = stat.S_IMODE(path.stat().st_mode)
        fd, tmp_name = tempfile.mkstemp(
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
        )
        temp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as handle:
                _ = handle.write(data)
                handle.flush()
                _ = os.fsync(handle.fileno())
            os.chmod(temp_path, mode)
            os.replace(temp_path, path)
        except Exception:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise
    except ConfigError:
        raise
    except OSError as exc:
        raise ConfigFileError(f"cannot write file: {exc}", source=path) from exc


def _update_toml_file(path: Path, updates: Mapping[str, object]) -> None:
    existed = path.exists()
    if existed:
        if not path.is_file():
            raise ConfigFileError("config path is not a regular file", source=path)
        try:
            old_text = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise ConfigFileError(
                f"cannot read config file: {exc}", source=path
            ) from exc
        try:
            document = tomlkit.parse(old_text)
        except TomlKitParseError as exc:
            raise ConfigParseError(f"invalid TOML: {exc}", source=path) from exc
    else:
        old_text = None
        document = tomlkit.document()

    changed = False
    for name, value in updates.items():
        if value is _REMOVE:
            if name in document:
                _ = document.remove(name)
                changed = True
        else:
            document[name] = value
            changed = True

    if not changed:
        return
    new_text = document.as_string()
    if old_text is not None and new_text == old_text:
        return
    _atomic_write(path, new_text.encode("utf-8"), default_mode=0o644)


def _resolve_target(
    root: ToolConfig,
    path: str | tuple[str, ...],
) -> tuple[ToolConfig, _FieldSpec]:
    if isinstance(path, str):
        parts = tuple(path.split(".")) if path else ()
    else:
        parts = path
    display = ".".join(parts)
    if not parts or any(not part for part in parts):
        raise ConfigPathError("config path is empty or contains an empty segment")
    root_prefix = root.path
    if not root_prefix or parts[0] != root_prefix:
        raise ConfigPathError(
            f"config path must start with {root_prefix or root.NAME!r}",
            path=display,
        )
    if len(parts) < 2:
        raise ConfigPathError("config path must point to a leaf field", path=display)
    current = root
    for segment in parts[1:-1]:
        child_map = {
            child.NAME: (spec, child) for spec, child in _child_entries(current)
        }
        found = child_map.get(segment)
        if found is None:
            raise ConfigPathError(f"unknown config node {segment!r}", path=display)
        _spec, current = found
    field_name = parts[-1]
    schema = _get_schema(type(current))
    spec = schema.leaf_map.get(field_name)
    if spec is None:
        raise ConfigPathError(f"unknown config field {field_name!r}", path=display)
    return current, spec


@dataclass
class ToolConfig:
    """Base class for typed tool configurations."""

    NAME: ClassVar[str] = ""

    warnings: list[ConfigWarning] = field(
        default_factory=list,
        init=False,
        repr=False,
        compare=False,
    )
    _source_path: Path | None = field(
        default=None,
        init=False,
        repr=False,
        compare=False,
    )
    _path: str = field(
        default="",
        init=False,
        repr=False,
        compare=False,
    )
    _read_only: bool = field(
        default=False,
        init=False,
        repr=False,
        compare=False,
    )
    _local_inherited: dict[str, object] = field(
        default_factory=dict,
        init=False,
        repr=False,
        compare=False,
    )

    def __post_init__(self) -> None:
        schema = _get_schema(type(self))
        for spec in schema.inherited_fields:
            current = cast(object, getattr(self, spec.name))
            default = _default_value(spec)
            if current is UNSET or _values_equal(current, default):
                continue
            assert spec.ft is not None
            parsed = _coerce_python_value(
                spec.ft,
                current,
                path=_field_path(self, spec.name),
                source=self._source_path,
                config_dir=Path.cwd(),
                inherited=True,
            )
            setattr(self, spec.name, parsed)
            self._local_inherited[spec.name] = parsed

    def _field_toml_update(self, spec: _FieldSpec) -> object:
        assert spec.ft is not None
        if spec.inherit:
            local = self._local_inherited.get(spec.name, UNSET)
            if local is UNSET:
                return _REMOVE
            if local is None:
                return ""
            if (
                _is_sequence(spec.ft)
                and isinstance(local, (tuple, list))
                and len(cast(list[object] | tuple[object, ...], local)) == 0
            ):
                return []
            return _to_toml_value(spec.ft, cast(object, local))
        value = cast(object, getattr(self, spec.name))
        default = _default_value(spec)
        if value is None or _values_equal(value, default):
            return _REMOVE
        return _to_toml_value(spec.ft, value)

    def _node_full_updates(self) -> dict[str, object]:
        schema = _get_schema(type(self))
        return {spec.name: self._field_toml_update(spec) for spec in schema.leaf_fields}

    def _apply_field_value(
        self,
        node: ToolConfig,
        spec: _FieldSpec,
        value: object,
    ) -> None:
        assert spec.ft is not None
        field_path = _field_path(node, spec.name)
        source_path = node.source_path
        if spec.inherit:
            if value is UNSET:
                new_local: object = UNSET
            elif value is None:
                if not _is_optional_text(spec.ft):
                    raise ConfigValueError(
                        f"null is not allowed for inherited field of type {_type_label(spec.ft)}",
                        path=field_path,
                        source=source_path,
                    )
                new_local = None
            else:
                new_local = _coerce_python_value(
                    spec.ft,
                    value,
                    path=field_path,
                    source=source_path,
                    config_dir=_config_dir(node),
                    inherited=True,
                )
            old_local = node._local_inherited.get(spec.name, _MISSING)
            node._local_inherited[spec.name] = new_local
            try:
                self._resolve_inheritance(inherited={})
                self.validate()
            except Exception:
                if old_local is _MISSING:
                    _ = node._local_inherited.pop(spec.name, None)
                else:
                    node._local_inherited[spec.name] = old_local
                self._resolve_inheritance(inherited={})
                raise
            return

        if value is UNSET:
            raise ConfigValueError(
                "UNSET is only valid for inherited fields",
                path=field_path,
                source=source_path,
            )
        if value is None:
            new_value = _default_value(spec)
        else:
            new_value = _coerce_python_value(
                spec.ft,
                value,
                path=field_path,
                source=source_path,
                config_dir=_config_dir(node),
                inherited=False,
            )
        old_value = cast(object, getattr(node, spec.name))
        setattr(node, spec.name, new_value)
        try:
            self.validate()
        except Exception:
            setattr(node, spec.name, old_value)
            raise

    @classmethod
    def load_from_dir(cls, parent_dir: Path) -> Self:
        base_dir = Path(parent_dir).expanduser()
        if not base_dir.is_absolute():
            base_dir = base_dir.resolve(strict=False)
        config = cls()
        config._load_in_place(base_dir, parent_path="")
        config._resolve_inheritance(inherited={})
        config.validate()
        return config

    def _load_in_place(self, parent_dir: Path, parent_path: str) -> None:
        node_path = parent_path or None
        _validate_name(self.NAME, path=node_path)
        own_path = f"{parent_path}.{self.NAME}" if parent_path else self.NAME
        own_dir = parent_dir / self.NAME
        own_file = own_dir / f"{self.NAME}.toml"
        self._path = own_path
        self._source_path = own_file
        self._read_only = False
        self.warnings.clear()
        self._local_inherited.clear()

        if own_file.exists():
            if not own_file.is_file():
                raise ConfigFileError(
                    "config path is not a regular file",
                    path=own_path,
                    source=own_file,
                )
            try:
                raw = _read_toml(own_file)
            except ConfigError as exc:
                raise exc.with_context(path=own_path, source=own_file) from exc
            self._apply_toml(raw, own_path, own_file, own_dir)

        for _spec, child in _child_entries(self):
            child._load_in_place(own_dir, own_path)
            self.warnings.extend(child.warnings)

    def _apply_toml(
        self,
        data: Mapping[str, object],
        own_path: str,
        own_file: Path,
        own_dir: Path,
    ) -> None:
        schema = _get_schema(type(self))
        for key, raw in data.items():
            spec = schema.leaf_map.get(key)
            if spec is None:
                self.warnings.append(
                    ConfigWarning(
                        path=f"{own_path}.{key}",
                        message=f"unknown config key {key!r} ignored",
                        source=own_file,
                    )
                )
                continue
            assert spec.ft is not None
            field_path = f"{own_path}.{key}"
            parsed = _parse_toml_value(
                spec.ft,
                raw,
                path=field_path,
                source=own_file,
                config_dir=own_dir,
                inherited=spec.inherit,
            )
            if spec.inherit:
                self._local_inherited[spec.name] = parsed
            else:
                setattr(self, spec.name, parsed)

    def _resolve_inheritance(self, inherited: Mapping[str, object]) -> None:
        schema = _get_schema(type(self))
        context = dict(inherited)
        for spec in schema.inherited_fields:
            assert spec.ft is not None
            local = self._local_inherited.get(spec.name, UNSET)
            if local is UNSET:
                value = inherited.get(spec.name, _default_value(spec))
            else:
                value = local
            _check_effective_value(
                spec.ft,
                value,
                path=_field_path(self, spec.name),
                source=self._source_path,
            )
            setattr(self, spec.name, value)
            context[spec.name] = value
        for _spec, child in _child_entries(self):
            child._resolve_inheritance(context)

    def validate(self) -> None:
        self._validate_tree()

    def validate_self(self) -> None:
        """Hook for config-specific validation."""

    def _validate_tree(self) -> None:
        node_path = self.path or None
        if not (type(self) is ToolConfig and self.NAME == ""):
            _validate_name(self.NAME, path=node_path, source=self._source_path)
        schema = _get_schema(type(self))
        for spec in schema.leaf_fields:
            assert spec.ft is not None
            field_path = _field_path(self, spec.name)
            if spec.inherit and spec.name in self._local_inherited:
                local = self._local_inherited[spec.name]
                if local is not UNSET:
                    _check_effective_value(
                        spec.ft,
                        local,
                        path=field_path,
                        source=self._source_path,
                    )
            value = cast(object, getattr(self, spec.name))
            _check_effective_value(
                spec.ft,
                value,
                path=field_path,
                source=self._source_path,
            )
        entries = _child_entries(self)
        try:
            self.validate_self()
        except ConfigError as exc:
            raise exc.with_context(
                path=node_path,
                source=self._source_path,
            ) from exc
        for _spec, child in entries:
            child._validate_tree()

    def save(self) -> None:
        if self._read_only:
            raise ConfigReadOnly(
                "config is read-only",
                path=self.path or None,
                source=self._source_path,
            )
        nodes = list(self.walk())
        for node_path, node in nodes:
            if node._read_only:
                raise ConfigReadOnly(
                    "config is read-only",
                    path=node_path,
                    source=node._source_path,
                )
        for node_path, node in nodes:
            if node._source_path is None:
                raise ConfigNotLoaded(
                    "config is not bound to a file",
                    path=node_path,
                )
        self._resolve_inheritance(inherited={})
        self.validate()
        for node_path, node in nodes:
            assert node._source_path is not None
            try:
                _update_toml_file(node._source_path, node._node_full_updates())
            except ConfigError as exc:
                raise exc.with_context(path=node_path) from exc

    def save_to_dir(self, parent_dir: Path) -> None:
        if self._read_only:
            raise ConfigReadOnly(
                "config is read-only",
                path=self.path or None,
                source=self._source_path,
            )
        base_dir = Path(parent_dir).expanduser()
        if not base_dir.is_absolute():
            base_dir = base_dir.resolve(strict=False)
        self._bind_paths(base_dir, parent_path="")
        self._resolve_inheritance(inherited={})
        self.save()

    def _bind_paths(self, parent_dir: Path, parent_path: str) -> None:
        _validate_name(self.NAME, path=parent_path or None)
        own_path = f"{parent_path}.{self.NAME}" if parent_path else self.NAME
        own_dir = parent_dir / self.NAME
        self._path = own_path
        self._source_path = own_dir / f"{self.NAME}.toml"
        for _spec, child in _child_entries(self):
            child._bind_paths(own_dir, own_path)

    def save_field(self, path: str, value: object) -> None:
        if self._read_only:
            raise ConfigReadOnly(
                "config is read-only",
                path=self.path or None,
                source=self._source_path,
            )
        node, spec = _resolve_target(self, path)
        if node._read_only:
            raise ConfigReadOnly(
                "config is read-only",
                path=path,
                source=node._source_path,
            )
        if node._source_path is None:
            raise ConfigNotLoaded(
                "config is not bound to a file",
                path=path,
            )
        if spec.inherit:
            old = node._local_inherited.get(spec.name, _MISSING)
        else:
            old = cast(object, getattr(node, spec.name))

        def restore() -> None:
            if spec.inherit:
                if old is _MISSING:
                    _ = node._local_inherited.pop(spec.name, None)
                else:
                    node._local_inherited[spec.name] = old
                self._resolve_inheritance(inherited={})
            else:
                setattr(node, spec.name, old)

        self._apply_field_value(node, spec, value)
        update = node._field_toml_update(spec)
        try:
            _update_toml_file(
                node._source_path,
                {spec.name: update},
            )
        except ConfigError as exc:
            restore()
            raise exc.with_context(path=path) from exc
        except Exception:
            restore()
            raise

    def replace_file(self, path: str, data: bytes) -> None:
        if self._read_only:
            raise ConfigReadOnly(
                "config is read-only",
                path=self.path or None,
                source=self._source_path,
            )
        node, spec = _resolve_target(self, path)
        if node._read_only:
            raise ConfigReadOnly(
                "config is read-only",
                path=path,
                source=node._source_path,
            )
        assert spec.ft is not None
        if spec.ft.kind != "path":
            raise ConfigValueError(
                f"field {spec.name!r} is not a Path field",
                path=path,
                source=node._source_path,
            )
        value = cast(object, getattr(node, spec.name))
        if value is None:
            raise ConfigValueError(
                "path field is None",
                path=path,
                source=node._source_path,
            )
        if not isinstance(value, Path):
            raise ConfigValueError(
                f"expected Path, got {type(value).__name__}",
                path=path,
                source=node._source_path,
            )
        target = value
        if not target.is_absolute():
            if node._source_path is None:
                raise ConfigNotLoaded(
                    "cannot resolve relative target path without a config file",
                    path=path,
                )
            target = (node._source_path.parent / target).resolve(strict=False)
        _atomic_write(target, data, default_mode=0o600)

    def clone(self) -> Self:
        return copy.deepcopy(self)

    def with_overrides(self, values: Mapping[str, object]) -> Self:
        clone = self.clone()
        for path, value in values.items():
            node, spec = _resolve_target(clone, path)
            clone._apply_field_value(node, spec, value)
        clone._resolve_inheritance(inherited={})
        clone.validate()
        for _path, node in clone.walk():
            node._source_path = None
            node._read_only = True
        return clone

    def walk(self) -> Iterator[tuple[str, ToolConfig]]:
        base = self._path or self.NAME
        yield from self._walk_from(base)

    def _walk_from(self, prefix: str) -> Iterator[tuple[str, ToolConfig]]:
        yield prefix, self
        for _spec, child in _child_entries(self):
            child_prefix = f"{prefix}.{child.NAME}" if prefix else child.NAME
            yield from child._walk_from(child_prefix)

    @property
    def path(self) -> str:
        return self._path or self.NAME

    @property
    def source_path(self) -> Path | None:
        return self._source_path


__all__ = [
    "UNSET",
    "ConfigError",
    "ConfigFileError",
    "ConfigNotLoaded",
    "ConfigParseError",
    "ConfigPathError",
    "ConfigReadOnly",
    "ConfigValueError",
    "ConfigWarning",
    "ToolConfig",
]
