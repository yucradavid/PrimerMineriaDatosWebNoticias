# app/scraper/registry.py
from urllib.parse import urlparse

# Mapa de dominio -> función adaptadora (soup, html, url) -> dict | None
ADAPTERS = {}

def register(domain_or_list):
    """
    @register("dominio.com") o @register(["sub.dominio.com","dominio.com"])
    """
    domains = domain_or_list if isinstance(domain_or_list, (list, tuple, set)) else [domain_or_list]
    domains = [str(d).lower().strip() for d in domains if d]
    def deco(fn):
        for d in domains:
            ADAPTERS[d] = fn
        return fn
    return deco

def _match_registry(netloc: str):
    netloc = (netloc or "").lower()
    if netloc in ADAPTERS:
        return ADAPTERS[netloc]
    parts = netloc.split(".")
    # probar sufijos (ej: noticias.elcomercio.pe -> elcomercio.pe -> pe)
    for i in range(1, len(parts)-1):
        cand = ".".join(parts[i:])
        if cand in ADAPTERS:
            return ADAPTERS[cand]
    return None

def get_adapter(url: str):
    netloc = urlparse(url).netloc.lower()
    return _match_registry(netloc)
