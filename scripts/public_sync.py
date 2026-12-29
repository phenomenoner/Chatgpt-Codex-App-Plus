#!/usr/bin/env python3
"""Check the public tree and the exact Context Canvas plugin inventory."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import tempfile
from pathlib import Path
from typing import Any


PACKAGE = Path("plugins/context-canvas-codex")
SOURCES = Path("manifest/public-sources.json")
LOCK = Path("manifest/public-lock.json")
LOCK_SCHEMA = "context-canvas-package.v1"

FORBIDDEN_PARTS = {
    ".git",
    ".pytest_cache",
    "__pycache__",
    "attachments",
    "auth.json",
    "automations",
    "history.jsonl",
    "logs",
    "memories",
    "sessions",
}

FORBIDDEN_CONTENT = (
    (
        "personal Windows home path",
        re.compile(r"[A-Za-z]:" + r"\\Users\\(?!<)[^\\\s]+", re.IGNORECASE),
    ),
    (
        "private workspace path",
        re.compile(r"[A-Za-z]:" + r"\\Warehouse(?:\\|\b)", re.IGNORECASE),
    ),
    (
        "project-specific runtime marker",
        re.compile(r"\.agent-" + r"harness", re.IGNORECASE),
    ),
    (
        "private documentation marker",
        re.compile(r"docs[\\/]\.private", re.IGNORECASE),
    ),
    (
        "GitHub OAuth token",
        re.compile(r"gho_" + r"[A-Za-z0-9]{20,}"),
    ),
    (
        "GitHub personal access token",
        re.compile(r"github_pat_" + r"[A-Za-z0-9_]{20,}"),
    ),
    (
        "OpenAI-style secret key",
        re.compile(r"sk-" + r"[A-Za-z0-9_-]{20,}"),
    ),
    (
        "bearer credential",
        re.compile(r"Bearer\s+" + r"[A-Za-z0-9._~-]{16,}", re.IGNORECASE),
    ),
)

SECRET_ASSIGNMENT = re.compile(
    r"(?i)(?:token|secret|password|api[_-]?key|credential)\s*[:=]\s*"
    r"[\"']([^\"']{8,})[\"']"
)
SAFE_PLACEHOLDER_PREFIXES = (
    "${",
    "$env:",
    "<",
    "example",
    "replace-",
    "smoke-",
    "test-",
    "fixture-",
    "dummy-",
    "your_",
    "your-",
)


class SyncError(ValueError):
    """The public tree cannot be safely packaged."""


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _normalized_text_bytes(path: Path) -> bytes:
    raw = path.read_bytes()
    if b"\x00" in raw:
        raise SyncError(f"Binary input is not allowed in the public repository: {path}")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise SyncError(f"Input is not UTF-8 text: {path}") from exc
    return text.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")


def _scan_text(relative: str, text: str) -> list[str]:
    errors: list[str] = []
    for label, pattern in FORBIDDEN_CONTENT:
        if pattern.search(text):
            errors.append(f"{relative}: contains {label}")
    for match in SECRET_ASSIGNMENT.finditer(text):
        value = match.group(1).lower()
        if not value.startswith(SAFE_PLACEHOLDER_PREFIXES):
            errors.append(f"{relative}: contains a non-placeholder secret assignment")
            break
    return errors


def _scan_path(relative: Path) -> list[str]:
    lowered = {part.lower() for part in relative.parts}
    errors: list[str] = []
    forbidden = sorted(lowered & FORBIDDEN_PARTS)
    if forbidden:
        errors.append(
            f"{relative.as_posix()}: forbidden path component(s): {', '.join(forbidden)}"
        )
    if relative.suffix.lower() in {".bak", ".key", ".pem", ".pfx", ".pyc"}:
        errors.append(f"{relative.as_posix()}: forbidden public file type")
    if relative.name.lower() == ".env":
        errors.append(f"{relative.as_posix()}: raw .env files are forbidden")
    return errors


def _json_bytes(value: Any) -> bytes:
    return (
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary:
            temporary.write(data)
            temporary.flush()
            os.fsync(temporary.fileno())
            temporary_name = temporary.name
        os.replace(temporary_name, path)
        temporary_name = None
    finally:
        if temporary_name:
            try:
                Path(temporary_name).unlink()
            except FileNotFoundError:
                pass


def _is_link(path: Path) -> bool:
    attrs = getattr(path.lstat(), "st_file_attributes", 0)
    return path.is_symlink() or bool(attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _public_files(root: Path):
    """Reject linked directories before walking them, including Windows junctions."""
    for child in sorted(root.iterdir()):
        if _is_link(child):
            raise SyncError(f"Linked paths cannot be published: {child.name}")
        if child.is_dir():
            yield from _public_files(child)
        elif child.is_file():
            yield child
        else:
            raise SyncError(f"Unsupported file type: {child.name}")


def _inventory(root: Path) -> tuple[dict[str, Any], list[str]]:
    errors: list[str] = []
    members = []
    for top in sorted(root.iterdir()):
        if top.name == ".git":
            continue
        if _is_link(top):
            raise SyncError(f"Linked paths cannot be published: {top.name}")
        if top.name.casefold() == "skills":
            if not top.is_dir() or any(top.iterdir()):
                errors.append("Standalone skills do not belong in the plugin repository.")
        if top.name.casefold() == "plugins" and top.is_dir():
            if any(p.name != PACKAGE.name for p in top.iterdir()):
                errors.append("Only the Context Canvas plugin can be packaged.")
        for path in (_public_files(top) if top.is_dir() else (top,)):
            if not path.is_file():
                raise SyncError(f"Unsupported file type: {path.name}")
            relative = path.relative_to(root)
            errors.extend(_scan_path(relative))
            try:
                data = _normalized_text_bytes(path)
            except SyncError as exc:
                errors.append(str(exc))
                continue
            name = relative.as_posix()
            errors.extend(_scan_text(name, data.decode("utf-8")))
            if path.suffix.lower() == ".json":
                try:
                    json.loads(data)
                except json.JSONDecodeError as exc:
                    errors.append(f"{name}: invalid JSON at line {exc.lineno}")
            if relative.is_relative_to(PACKAGE):
                members.append({"path": name, "bytes": len(data), "sha256": _sha256(data)})
    paths = {item["path"] for item in members}
    for needed in (".codex-plugin/plugin.json", ".mcp.json", "hooks/hooks.json", "LICENSE", "NOTICE"):
        if (PACKAGE / needed).as_posix() not in paths:
            errors.append(f"Required plugin file missing: {needed}")
    members.sort(key=lambda item: item["path"])
    return {"schemaVersion": LOCK_SCHEMA, "files": members}, errors


def check(root: Path, *, refresh: bool = False) -> dict[str, Any]:
    """Never read a host configuration or copy files from outside this checkout."""
    inventory, errors = _inventory(root)
    if errors:
        return {"valid": False, "errors": errors}
    # Compare names only. Nothing in the source list is ever opened as a path.
    names = [Path(row["path"]).relative_to(PACKAGE).as_posix() for row in inventory["files"]]
    sources = root / SOURCES
    if not sources.is_file() or json.loads(_normalized_text_bytes(sources)) != {
        "plugin": PACKAGE.as_posix(),
        "files": names,
    }:
        return {"valid": False, "errors": ["Review the plugin file list in manifest/public-sources.json."]}
    lock = root / LOCK
    expected = _json_bytes(inventory)
    if refresh:
        _write_atomic(lock, expected)
    elif not lock.is_file() or _normalized_text_bytes(lock) != expected:
        errors.append("Plugin inventory mismatch. Review the package diff before refreshing the lock.")
    return {"valid": not errors, "files": len(inventory["files"]), "errors": errors}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("validate", "lock"),
                        help="Read-only validation or an explicit inventory refresh.")
    args = parser.parse_args()
    try:
        result = check(Path(__file__).resolve().parents[1], refresh=args.command == "lock")
    except (OSError, SyncError) as exc:
        result = {"valid": False, "errors": [str(exc)]}
    print(json.dumps(result, ensure_ascii=True))
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
