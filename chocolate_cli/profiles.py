# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The chocolate-cli authors
"""Profile and backup storage manager (~/.config/chocolate-cli/)."""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

from .memory import config_to_toml, load_toml_file
from .models import ChocolateError, DeviceConfig, HardwareModel

VALID_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def default_config_dir() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return base / "chocolate-cli"


@dataclass(frozen=True)
class ProfileInfo:
    """Summary metadata for a saved profile."""

    name: str
    path: Path
    model_key: str
    description: str
    modified_ts: float


class ProfileStore:
    """Manages named TOML profiles and raw binary memory backups."""

    def __init__(self, root_dir: Path | None = None):
        self.root_dir = Path(root_dir) if root_dir is not None else default_config_dir()
        self.profiles_dir = self.root_dir / "profiles"
        self.backups_dir = self.root_dir / "backups"

    def ensure_dirs(self) -> None:
        self.profiles_dir.mkdir(parents=True, exist_ok=True)
        self.backups_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def validate_name(name: str) -> str:
        clean = name.strip()
        if clean.endswith(".toml"):
            clean = clean[:-5]
        if not VALID_NAME_RE.match(clean):
            raise ChocolateError(
                f"Invalid profile name '{name}'. Use 1-64 letters, digits, '.', '_', or '-'."
            )
        return clean

    def profile_path(self, name: str) -> Path:
        return self.profiles_dir / f"{self.validate_name(name)}.toml"

    def list_profiles(self) -> list[ProfileInfo]:
        if not self.profiles_dir.exists():
            return []
        items: list[ProfileInfo] = []
        for path in sorted(self.profiles_dir.glob("*.toml")):
            try:
                cfg = load_toml_file(path)
                items.append(
                    ProfileInfo(
                        name=path.stem,
                        path=path,
                        model_key=cfg.model_key,
                        description=cfg.description,
                        modified_ts=path.stat().st_mtime,
                    )
                )
            except ChocolateError:
                items.append(
                    ProfileInfo(
                        name=path.stem,
                        path=path,
                        model_key="invalid",
                        description="(parse error)",
                        modified_ts=path.stat().st_mtime,
                    )
                )
        return items

    def load_profile(
        self,
        name: str,
        expected_model: HardwareModel | None = None,
        base_config: DeviceConfig | None = None,
    ) -> DeviceConfig:
        path = self.profile_path(name)
        if not path.exists():
            raise ChocolateError(f"Profile '{name}' does not exist ({path})")
        return load_toml_file(path, expected_model=expected_model, base_config=base_config)

    def save_profile(self, name: str, config: DeviceConfig, overwrite: bool = True) -> Path:
        self.ensure_dirs()
        path = self.profile_path(name)
        if path.exists() and not overwrite:
            raise ChocolateError(f"Profile '{name}' already exists ({path})")
        path.write_text(config_to_toml(config), encoding="utf-8")
        return path

    def delete_profile(self, name: str) -> Path:
        path = self.profile_path(name)
        if not path.exists():
            raise ChocolateError(f"Profile '{name}' does not exist")
        path.unlink()
        return path

    def rename_profile(self, old_name: str, new_name: str) -> Path:
        src = self.profile_path(old_name)
        dst = self.profile_path(new_name)
        if not src.exists():
            raise ChocolateError(f"Profile '{old_name}' does not exist")
        if dst.exists():
            raise ChocolateError(f"Profile '{new_name}' already exists")
        src.rename(dst)
        return dst

    def save_backup(
        self, model: HardwareModel, mem: bytes | bytearray, path: str | Path | None = None
    ) -> Path:
        if path is None:
            self.ensure_dirs()
            ts = time.strftime("%Y%m%d-%H%M%S")
            out = self.backups_dir / f"{model.key}-{ts}.bin"
        else:
            out = Path(path)
            out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(bytes(mem))
        return out

    def list_backups(self) -> list[Path]:
        if not self.backups_dir.exists():
            return []
        return sorted(self.backups_dir.glob("*.bin"), key=lambda p: p.stat().st_mtime, reverse=True)
