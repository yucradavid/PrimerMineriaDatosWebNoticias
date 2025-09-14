# app/scraper/location_extractors.py
import re
from urllib.parse import urlparse

def _slug(*parts):
    norm = lambda s: re.sub(r"[^a-z0-9]+", "-", (s or "").strip().lower()).strip("-")
    pieces = [norm(p) for p in parts if p]
    return "/".join(pieces)

def guess_from_path(path, country_hint=None):
    seg = [s for s in (path or "/").split("/") if s]
    region = provincia = ciudad = None
    if len(seg) >= 1:
        if seg[0] in ("peru", "lima", "arequipa", "la-libertad", "piura"):
            country_hint = country_hint or "PE"
            region = (seg[1] if seg[0]=="peru" and len(seg)>=2 else seg[0]).replace("-", " ").title()
            if len(seg) >= 3: provincia = seg[2].replace("-", " ").title()
        elif seg[0] in ("guayas", "pichincha", "azuay", "manabi", "loja"):
            country_hint = country_hint or "EC"
            region = seg[0].replace("-", " ").title()
            if len(seg) >= 2: provincia = seg[1].replace("-", " ").title()
    return country_hint, region, provincia, ciudad

def extract_location(url, source_domain):
    u = urlparse(url)
    host = (u.hostname or "").replace("www.", "")
    path = u.path or "/"

    if "rpp.pe" in host:
        cc, region, provincia, ciudad = guess_from_path(path, "PE")
    elif "larepublica.pe" in host:
        cc, region, provincia, ciudad = guess_from_path(path, "PE")
    elif "primicias.ec" in host:
        cc, region, provincia, ciudad = guess_from_path(path, "EC")
    else:
        cc, region, provincia, ciudad = guess_from_path(path, None)

    slug = _slug(cc, region, provincia, ciudad) if (cc or region or provincia or ciudad) else None
    return dict(country_code=cc, region=region, provincia=provincia, ciudad=ciudad, slug=slug)
