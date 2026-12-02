"""Shop setup from one configuration file (F25, Phase 1 simple setup).

The owner (with the implementer) keeps the shop's identity, style profile and
business switches in `shop.yaml`. The file is applied on agent start and by the
seed script. It never contains secrets: channel tokens live behind `secret://`
references in the channel profile.
"""

from __future__ import annotations

import logging
import os
from typing import Any

import yaml
from sqlalchemy.orm import Session

from .config import settings
from .models import Shop
from .style import resolve_style

log = logging.getLogger(__name__)

DEFAULT_PATH = "/srv/shop.yaml"


def config_path() -> str:
    return settings.shop_config_file or os.environ.get("SHOP_CONFIG_FILE", "") or DEFAULT_PATH


def load_config(path: str | None = None) -> dict[str, Any] | None:
    target = path or config_path()
    if not target or not os.path.exists(target):
        return None
    with open(target, "r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{target}: expected a mapping at the top level")
    return data


def apply_config(session: Session, config: dict[str, Any]) -> Shop:
    shop_id = str(config.get("shop_id") or settings.default_shop_id)
    shop = session.get(Shop, shop_id)
    if shop is None:
        shop = Shop(id=shop_id, name=str(config.get("name") or shop_id), settings={}, style={})
        session.add(shop)
        session.flush()

    if config.get("name"):
        shop.name = str(config["name"])

    merged_settings = dict(shop.settings or {})
    merged_settings.update(config.get("settings") or {})
    shop.settings = merged_settings

    merged_style = dict(shop.style or {})
    merged_style.update(config.get("style") or {})
    # Re-resolve from the configuration so a preset change also updates the
    # derived length/tone/emoji values instead of keeping stale defaults.
    base_style = config.get("style") if "style" in config else merged_style
    shop.style = resolve_style(base_style or {}, shop.name or "our shop")
    session.flush()
    return shop


def apply_from_file(path: str | None = None, session: Session | None = None) -> bool:
    """Apply the file if it exists. Returns True when a shop was updated."""
    try:
        config = load_config(path)
    except Exception as error:  # noqa: BLE001 - bad config must not stop the agent
        log.error("shop configuration could not be read: %s", error)
        return False
    if config is None:
        return False

    own_session = session is None
    db = session
    try:
        if db is None:
            from .db import SessionLocal

            db = SessionLocal()
        shop = apply_config(db, config)
        db.commit()
        log.info("shop configuration applied: %s (%s)", shop.id, shop.name)
        return True
    except Exception:  # noqa: BLE001
        if db is not None:
            db.rollback()
        log.exception("shop configuration could not be applied")
        return False
    finally:
        if own_session and db is not None:
            db.close()
