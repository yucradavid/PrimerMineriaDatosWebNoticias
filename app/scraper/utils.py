# app/scraper/utils.py
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional, Any

try:
    from dateutil import parser as dtp  # python-dateutil
except Exception:  # pragma: no cover
    dtp = None


def pick_meta(soup, prop_or_name: str) -> Optional[str]:
    """
    Busca en <meta property="..."> o <meta name="..."> y retorna el content.
    """
    tag = soup.find("meta", property=prop_or_name) or soup.find("meta", attrs={"name": prop_or_name})
    return (tag.get("content") or "").strip() if tag and tag.has_attr("content") else None


def _to_aware_utc(dt: datetime) -> datetime:
    """
    Asegura datetime timezone-aware en UTC.
    Si viene naive, asumimos UTC para evitar errores en SQLAlchemy (timezone=True).
    """
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def parse_datetime(val: Any) -> Optional[datetime]:
    """
    Parsea fechas robustamente y retorna datetime timezone-aware en UTC.
    Acepta: datetime, str (ISO u otras), epoch (int/float), None.
    En error: None.
    """
    if val is None or val == "":
        return None

    # Ya es datetime
    if isinstance(val, datetime):
        try:
            return _to_aware_utc(val)
        except Exception:
            return None

    # Epoch
    if isinstance(val, (int, float)):
        try:
            return datetime.fromtimestamp(val, tz=timezone.utc)
        except Exception:
            return None

    # Strings
    s = str(val).strip()
    if not s:
        return None

    # Si no hay dateutil, intento con fromisoformat
    if dtp is None:
        try:
            # Soporta 'Z'
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            return _to_aware_utc(dt)
        except Exception:
            return None

    try:
        dt = dtp.parse(s)
        return _to_aware_utc(dt)
    except Exception:
        return None


def looks_like_homepage(url: str, path_html_title: str | None) -> bool:
    """
    Heurística simple: URL sin path o con '/', o título muy genérico.
    """
    from urllib.parse import urlparse

    try:
        u = urlparse(url)
        if (u.path in ("", "/")):
            return True
    except Exception:
        pass

    if path_html_title:
        t = path_html_title.lower()
        if any(k in t for k in ("inicio", "home", "portada")):
            return True
    return False
