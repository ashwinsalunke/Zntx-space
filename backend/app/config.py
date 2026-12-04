from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from urllib.parse import urlsplit
from collections.abc import Mapping
import os
import re

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
LOOPBACK = {"localhost", "127.0.0.1", "::1"}
INTERNAL_TOKEN = re.compile(r"[A-Za-z0-9_-]{32,128}")


def settings_environment(root: Path) -> dict[str, str]:
    # The legacy server gives process variables precedence over .env and .env.local.
    env = dict(os.environ)
    for filename in (".env", ".env.local"):
        path = root / filename
        if path.is_file():
            for key, value in dotenv_values(path, interpolate=False).items():
                if value is not None:
                    env.setdefault(key, value)
    return env


def origin(value: str, *, private_hosts=(), public_https=False) -> str:
    if not value:
        return ""
    try:
        parsed = urlsplit(value.strip().rstrip("/"))
        if (not parsed.hostname or parsed.username is not None or parsed.password is not None
                or parsed.query or parsed.fragment or parsed.path or parsed.port == 0):
            raise ValueError
        if parsed.scheme not in {"http", "https"}:
            raise ValueError
        if parsed.hostname not in private_hosts and (not public_https or parsed.scheme != "https"):
            raise ValueError
    except ValueError as exc:
        raise ValueError("Backend configuration contains an invalid service origin.") from exc
    return parsed.geturl()


@dataclass(frozen=True, slots=True)
class Settings:
    root: Path
    values: Mapping[str, str] = field(repr=False)

    @classmethod
    def load(cls, values: Mapping[str, str] | None = None, root: Path = ROOT):
        return cls(root, MappingProxyType(settings_environment(root) if values is None else dict(values)))

    @property
    def production(self):
        return self.values.get("NODE_ENV") == "production"

    @property
    def app_origin(self):
        return self.values.get("APP_ORIGIN", "").strip().rstrip("/")

    @property
    def token(self):
        return self.values.get("SCRAPETX_INTERNAL_TOKEN", "")

    @property
    def legacy_origin(self):
        return origin(self.values.get("SCRAPETX_LEGACY_URL", ""), private_hosts=LOOPBACK | {"legacy"})

    @property
    def supabase(self):
        host = self.values.get("SUPABASE_URL", "").rstrip("/")
        key = self.values.get("SUPABASE_PUBLISHABLE_KEY", "")
        if host and key:
            origin(host, private_hosts=LOOPBACK | {"kong"}, public_https=True)
        return host, key

    @property
    def sqlite(self):
        return self.root / ".data" / "zntx.db"

    @property
    def dist(self):
        return self.root / "dist"

    @property
    def scientific_directory(self):
        override = self.values.get("SCIENTIFIC_DATA_DIR", "")
        return self.root / override if override else self.root / ".data" / "scientific"

    def validate(self):
        if (self.legacy_origin or self.token) and not INTERNAL_TOKEN.fullmatch(self.token):
            raise ValueError("Set a strong shared credential for the private compatibility service.")
        _ = self.supabase
