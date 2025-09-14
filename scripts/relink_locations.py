# app/scripts/backfill_locations.py
import os, sys
sys.path.append(os.path.dirname(os.path.dirname(__file__)))

from app import create_app
from app import db as _db
from app.models import Noticia
from app.services.news_service import (
    _extract_location_from_url,
    _extract_location_from_text,
    _get_or_create_ubicacion,
)
from urllib.parse import urlparse

def main():
    app = create_app()
    with app.app_context():
        SessionLocal = _db.SessionLocal
        ok = fail = skipped = 0
        with SessionLocal() as s:
            rows = s.query(Noticia).all()
            for n in rows:
                if n.ubicaciones and len(n.ubicaciones) > 0:
                    skipped += 1
                    continue
                try:
                    host = (urlparse(n.url).hostname or "").replace("www.","")
                    loc = _extract_location_from_url(n.url)
                    if not loc:
                        loc = _extract_location_from_text(host, n.titulo or "", n.contenido or "")
                    u = _get_or_create_ubicacion(s, loc)
                    if u:
                        n.ubicaciones.append(u)
                        ok += 1
                    else:
                        fail += 1
                except Exception:
                    fail += 1
            s.commit()
        print(f"[backfill] añadidas: {ok} | sin detectar: {fail} | ya tenían: {skipped}")

if __name__ == "__main__":
    main()
