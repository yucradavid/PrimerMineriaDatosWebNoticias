# app/scripts/backfill_ubicaciones.py
import os, sys, re
from urllib.parse import urlparse

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

from app import create_app
from app import db
from sqlalchemy import func
from app.models import Noticia, Ubicacion

def _norm(s):
    if not s: return None
    s = re.sub(r"\s+", " ", s.strip())
    return s[:191]

def _slugify(*parts):
    def slug(s): return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")
    return "/".join([slug(p) for p in parts if p])

def extract_location_from_url(url: str) -> dict | None:
    try:
        u = urlparse(url)
        host = (u.hostname or "").replace("www.", "").lower()
        seg = [s for s in (u.path or "/").split("/") if s]
    except Exception:
        return None

    cc = region = provincia = ciudad = None

    # Perú (RPP / La República / El Comercio formatos comunes)
    if host.endswith(("rpp.pe", "larepublica.pe", "elcomercio.pe")):
        cc = "PE"
        # rpp.pe/peru/arequipa/... | larepublica.pe/arequipa/... | elcomercio.pe/lima/...
        if seg:
            # normaliza 'peru' o 'lima' como región
            if seg[0] in ("peru", "lima") and len(seg) >= 1:
                region = seg[0].replace("-", " ").title()
                if len(seg) >= 2:
                    provincia = seg[1].replace("-", " ").title()
                if len(seg) >= 3:
                    ciudad = seg[2].replace("-", " ").title()
            else:
                region = seg[0].replace("-", " ").title()
                if len(seg) >= 2:
                    provincia = seg[1].replace("-", " ").title()
                if len(seg) >= 3:
                    ciudad = seg[2].replace("-", " ").title()

    # Ecuador (Primicias)
    if host.endswith("primicias.ec"):
        cc = "EC"
        if seg:
            region = seg[0].replace("-", " ").title()
            if len(seg) >= 2:
                provincia = seg[1].replace("-", " ").title()

    if not (cc or region or provincia or ciudad):
        return None

    return {
        "country_code": _norm(cc),
        "region": _norm(region),
        "provincia": _norm(provincia),
        "ciudad": _norm(ciudad),
        "slug": _slugify(cc, region, provincia, ciudad)
    }

def get_or_create_ubicacion(session, loc: dict | None):
    if not loc or not loc.get("slug"):
        return None
    u = session.query(Ubicacion).filter_by(slug=loc["slug"]).one_or_none()
    if not u:
        u = Ubicacion(**loc)
        session.add(u)
        session.flush()
    return u

def main():
    app = create_app()
    with app.app_context():
        SessionLocal = db.SessionLocal
        added_links = 0
        created_ubis = 0

        with SessionLocal() as s:
            noticias = (s.query(Noticia)
                        .outerjoin(Noticia.ubicaciones)
                        .group_by(Noticia.id)
                        .having(func.count(Ubicacion.id) == 0)
                        .all())

            for n in noticias:
                loc = extract_location_from_url(n.url)
                u = get_or_create_ubicacion(s, loc)
                if u:
                    if u in (n.ubicaciones or []):
                        continue
                    n.ubicaciones.append(u)
                    added_links += 1
                    created_ubis += int(u.id is None)

            s.commit()

        print(f"[OK] backfill terminado. Links añadidos: {added_links}, ubicaciones nuevas: {created_ubis}")

if __name__ == "__main__":
    main()
