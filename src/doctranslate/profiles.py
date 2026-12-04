"""Translation profiles: per-audience style instructions stored as data (profile_data/*.toml)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from importlib import resources


class UnknownProfileError(ValueError):
    pass


@dataclass(frozen=True)
class Profile:
    name: str
    instructions: str


def available_profiles() -> list[str]:
    folder = resources.files("doctranslate") / "profile_data"
    return sorted(p.name.removesuffix(".toml") for p in folder.iterdir() if p.name.endswith(".toml"))


def load_profile(name: str) -> Profile:
    res = resources.files("doctranslate") / "profile_data" / f"{name}.toml"
    if not res.is_file():
        raise UnknownProfileError(f"unknown profile {name!r}; available: {', '.join(available_profiles())}")
    data = tomllib.loads(res.read_text(encoding="utf-8"))
    return Profile(name=data["name"], instructions=data["instructions"].strip())
