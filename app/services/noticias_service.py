# app/services/noticias_service.py
import datetime
from urllib.parse import urlparse
import re

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Noticia, Ubicacion
from app.scraper.extract import fetch_html, parse_html
from app.images import download_image
from app.firebase_sync import upsert_noticia_firestore


# ── Heurística simple por fuente/URL para ubicar región/provincia/ciudad ──────
def _norm(s: str | None) -> str | None:
    if not s: return None
    s = re.sub(r"\s+", " ", s.strip())
    return s[:191]

def _slugify(*parts):
    def slug(s): return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")
    return "/".join([slug(p) for p in parts if p])

def _extract_location_from_url(url: str) -> dict | None:
    try:
        u = urlparse(url)
        host = (u.hostname or "").replace("www.", "").lower()
        seg = [s for s in (u.path or "/").split("/") if s]
    except Exception:
        return None

    cc = region = provincia = ciudad = None

    # Perú (rpp.pe, larepublica.pe)
    if host.endswith("rpp.pe") or host.endswith("larepublica.pe"):
        cc = "PE"
        # rpp.pe/peru/arequipa/...  | larepublica.pe/arequipa/...
        if seg:
            if seg[0] == "peru" and len(seg) >= 2:
                region = seg[1].replace("-", " ").title()
                if len(seg) >= 3:
                    provincia = seg[2].replace("-", " ").title()
            else:
                region = seg[0].replace("-", " ").title()
                if len(seg) >= 2:
                    provincia = seg[1].replace("-", " ").title()

    # Ecuador (primicias.ec)
    elif host.endswith("primicias.ec"):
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


def _get_or_create_ubicacion(session: Session, loc: dict | None) -> Ubicacion | None:
    if not loc or not loc.get("slug"):
        return None
    u = session.query(Ubicacion).filter_by(slug=loc["slug"]).one_or_none()
    if not u:
        u = Ubicacion(**loc)
        session.add(u)
        session.flush()
    return u


def upsert_from_url(session, url: str, source: str, adapter, discovery: bool = False) -> Noticia | None:
    """
    Descarga el HTML desde una URL, lo parsea con el adaptador correspondiente,
    guarda la noticia en la base de datos local (con ubicación) y la sincroniza con Firebase.
    """
    html = fetch_html(url)
    if not html:
        return None

    data = parse_html(html, adapter, url)
    if not data or not data.get("titulo"):
        return None

    # si hay imagen, descargarla localmente
    local_image_path = None
    if data.get("imagen_url"):
        try:
            local_image_path = download_image(data["imagen_url"])
        except Exception as e:
            print(f"[warn] no se pudo descargar imagen {data['imagen_url']}: {e}")

    now = datetime.datetime.now(datetime.timezone.utc)
    fecha_pub = data.get("fecha_publicacion") or now

    noticia = Noticia(
        titulo=(data["titulo"] or "").strip(),
        url=url,
        source=source,
        contenido=data.get("contenido", ""),
        fecha_publicacion=fecha_pub,
        imagen_local=local_image_path,
        imagen_url=data.get("imagen_url"),
        categoria=data.get("categoria"),
        first_seen_at=now,
        last_seen_at=now,
        update_count=0,
    )

    try:
        session.add(noticia)
        session.commit()
    except IntegrityError:
        session.rollback()
        # noticia ya existe → actualizar 'last_seen_at' y retornar
        existente = session.query(Noticia).filter_by(url=url).first()
        if existente:
            existente.last_seen_at = now
            session.commit()
        # opcional: actualizar imagen/categoria/contenido si cambió
        return existente

    # Vincular ubicación (según URL/fuente)
    try:
        loc = _extract_location_from_url(url)
        u = _get_or_create_ubicacion(session, loc)
        if u:
            noticia.ubicaciones.append(u)
            session.commit()
    except Exception as e:
        print(f"[ubicacion] fallo extrayendo para {url}: {e}")

    # 🔥 Sincronizar con Firestore (opcional)
    try:
        upsert_noticia_firestore(noticia, imagen_local_path=local_image_path)
    except Exception as e:
        print(f"[firebase] error subiendo {noticia.id or noticia.url}: {e}")

    return noticia
