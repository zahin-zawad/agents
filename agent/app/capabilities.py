"""Read channel capabilities from the same profiles the Rust adapter uses.

Capabilities are data (doc 11). The agent asks "can I show buttons?" from the
profile rather than assuming a platform.
"""

from __future__ import annotations

import functools
import os

import yaml

DEFAULT = {"buttons": True, "voice": True, "images": True, "max_text": 2000}


@functools.lru_cache(maxsize=32)
def get_capabilities(channel: str) -> dict:
    directory = os.environ.get("PROFILES_DIR") or "profiles"
    path = os.path.join(directory, f"{channel}.yaml")
    try:
        with open(path, encoding="utf-8") as handle:
            profile = yaml.safe_load(handle) or {}
    except FileNotFoundError:
        return dict(DEFAULT)

    capabilities = profile.get("capabilities") or {}
    return {**DEFAULT, **capabilities}
