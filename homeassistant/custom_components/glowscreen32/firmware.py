"""Le binaire proposé aux écrans. Il reste sur cette installation : il contient les valeurs d'usine de src/secrets.h."""

from __future__ import annotations

import hashlib
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from awesomeversion import AwesomeVersion, AwesomeVersionException

from .const import FIRMWARE_MARKER, FIRMWARE_MAX


class FirmwareError(ValueError):
    """Fichier refusé, avec un code traduisible."""


@dataclass(frozen=True)
class Firmware:
    """Un binaire contrôlé."""

    path: Path
    version: str
    sha256: str
    size: int


def read_firmware(path: Path) -> Firmware:
    """Contrôle un fichier. La version vient du marqueur gravé, jamais du nom ni de l'en-tête Arduino."""
    if not 0 < path.stat().st_size <= FIRMWARE_MAX:
        raise FirmwareError("firmware_size")
    content = path.read_bytes()
    if content[0] != 0xE9:
        raise FirmwareError("firmware_format")
    match = re.search(re.escape(FIRMWARE_MARKER) + rb"([0-9A-Za-z._+-]{1,31})\0", content)
    if match is None:
        raise FirmwareError("firmware_marker")
    return Firmware(path, match[1].decode(), hashlib.sha256(content).hexdigest(), len(content))


def load(folder: Path) -> Firmware | None:
    """Le binaire en place, s'il y en a un de valable."""
    try:
        return read_firmware(folder / "firmware.bin")
    except OSError, FirmwareError:
        return None


def publish(source: Path, folder: Path) -> Firmware:
    """Remplace le binaire d'un seul coup : une carte ne lit jamais un fichier à moitié écrit."""
    read_firmware(source)
    folder.mkdir(parents=True, exist_ok=True)
    partial = folder / "firmware.part"
    shutil.copyfile(source, partial)
    partial.replace(folder / "firmware.bin")
    return read_firmware(folder / "firmware.bin")


def is_newer(candidate: str, current: str | None) -> bool:
    """1.10.0 est plus récent que 1.9.0."""
    if not current:
        return False
    try:
        return AwesomeVersion(candidate) > AwesomeVersion(current)
    except AwesomeVersionException:
        return False
