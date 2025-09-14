# app/routes.py
from flask import Blueprint, request, current_app, send_file, jsonify
from sqlalchemy import func, case
from datetime import datetime, timezone, timedelta
import csv, io, os
from urllib.parse import urlparse

from . import db
from .models import Noticia, CambioNoticia, Fuente, Ubicacion, NoticiaUbicacion
from .services.news_service import (  # si usas noticias_service, ajusta este import
    upsert_from_url,
    scrape_all_sources,
    scrape_or_discover,
)

bp = Blueprint("api", __name__)

def _session():
    return db.SessionLocal()

# ---------- Fuentes CRUD ----------

@bp.post("/fuentes")
def add_fuente():
    data = request.get_json(force=True)
    url = data.get("url")
    if not url:
        return {"error": "Falta url"}, 400
    with _session() as session:
        f = Fuente(url=url, activo=1)
        session.add(f)
        session.commit()
        return {"id": f.id, "url": f.url}, 201

@bp.get("/fuentes")
def list_fuentes():
    with _session() as session:
        rows = session.query(Fuente).all()
        return jsonify([
            {"id": r.id, "url": r.url, "activo": bool(r.activo), "last_scraped_at": r.last_scraped_at}
            for r in rows
        ])

@bp.patch("/fuentes/<int:fid>")
def update_fuente(fid: int):
    data = request.get_json(force=True)
    with _session() as session:
        f = session.get(Fuente, fid)
        if not f:
            return {"error": "No encontrada"}, 404
        if "url" in data and data["url"]:
            f.url = data["url"].strip()
        if "activo" in data:
            f.activo = 1 if bool(data["activo"]) else 0
        session.commit()
        return {"id": f.id, "url": f.url, "activo": bool(f.activo), "last_scraped_at": f.last_scraped_at}

@bp.delete("/fuentes/<int:fid>")
def delete_fuente(fid: int):
    """
    Elimina la fila de 'fuentes'.
    Si ?purge=1, además borra todas las noticias cuyo Noticia.source coincida con el dominio de la URL de la fuente.
    """
    purge = (request.args.get("purge") == "1")
    with _session() as session:
        f = session.get(Fuente, fid)
        if not f:
            return {"error": "No encontrada"}, 404

        domain = None
        try:
            u = urlparse(f.url)
            domain = (u.netloc or "").lower()
        except Exception:
            domain = None

        # 1) Borrar la fuente
        session.delete(f)
        session.commit()

        purged = 0
        if purge and domain:
            purged = (session.query(Noticia)
                      .filter(Noticia.source.ilike(domain))
                      .delete(synchronize_session=False))
            session.commit()

        return {"ok": True, "purged_noticias": purged}


@bp.post("/fuentes/<int:fid>/scrape")
def scrape_fuente_now(fid: int):
    user_agent = current_app.config.get("SCRAPER_USER_AGENT")
    with _session() as session:
        f = session.get(Fuente, fid)
        if not f:
            return {"error": "No encontrada"}, 404
        res = scrape_or_discover(session, f.url, user_agent=user_agent)
        f.last_scraped_at = datetime.now(timezone.utc)
        session.commit()
        return {"fuente_id": f.id, **res}

# ---------- Scraping ----------

@bp.post("/scrape")
def scrape_now():
    user_agent = current_app.config.get("SCRAPER_USER_AGENT")
    with _session() as session:
        res = scrape_all_sources(session, user_agent=user_agent, discover=True)
        return res

@bp.post("/scrape/url")
def scrape_single():
    data = request.get_json(force=True)
    url = data.get("url")
    if not url:
        return {"error": "Falta url"}, 400
    user_agent = current_app.config.get("SCRAPER_USER_AGENT")
    with _session() as session:
        # Ajusta la firma real de tu función upsert_from_url
        res = upsert_from_url(session, url, user_agent=user_agent)
        return res

# ---------- Noticias (con filtros: fuente/ubicacion/primicia) ----------

@bp.get("/noticias")
def list_noticias():
    page = int(request.args.get("page", 1))
    size = min(int(request.args.get("size", 20)), 100)
    offset = (page - 1) * size

    fuente = (request.args.get("fuente") or "").strip() or None
    region = (request.args.get("region") or "").strip() or None
    provincia = (request.args.get("provincia") or "").strip() or None
    ciudad = (request.args.get("ciudad") or "").strip() or None
    primicia = request.args.get("primicia")

    with _session() as session:
        q = session.query(Noticia)

        if primicia in ("1", "true", "True"):
            q = q.filter(Noticia.is_primicia == True)

        if fuente:
            q = q.filter(Noticia.source == fuente)

        if region or provincia or ciudad:
            q = (q.join(Noticia.ubicaciones))
            if region:
                q = q.filter(Ubicacion.region == region)
            if provincia:
                q = q.filter(Ubicacion.provincia == provincia)
            if ciudad:
                q = q.filter(Ubicacion.ciudad == ciudad)

        q = q.order_by(
            case((Noticia.fecha_publicacion.is_(None), 1), else_=0),
            Noticia.fecha_publicacion.desc(),
            Noticia.id.desc()
        )

        total = q.count()
        rows = q.offset(offset).limit(size).all()

        data = [{
            "id": n.id,
            "url": n.url,
            "source": n.source,
            "titulo": n.titulo,
            "fecha_publicacion": n.fecha_publicacion,
            "last_changed_at": n.last_changed_at,
            "update_count": n.update_count,
            "is_primicia": bool(n.is_primicia),
            "ubicaciones": [{
                "country_code": u.country_code, "region": u.region,
                "provincia": u.provincia, "ciudad": u.ciudad, "slug": u.slug
            } for u in n.ubicaciones]
        } for n in rows]

        return {"total": total, "page": page, "size": size, "items": data}

@bp.get("/noticias/<int:nid>")
def get_noticia(nid: int):
    with _session() as session:
        n = session.get(Noticia, nid)
        if not n:
            return {"error": "No encontrada"}, 404
        cambios = (session.query(CambioNoticia)
                   .filter(CambioNoticia.noticia_id == nid)
                   .order_by(CambioNoticia.changed_at.desc())
                   .all())
        return {
            "id": n.id,
            "url": n.url,
            "source": n.source,
            "titulo": n.titulo,
            "contenido": n.contenido,
            "autor": n.autor,
            "fecha_publicacion": n.fecha_publicacion,
            "categoria": n.categoria,
            "imagen_local": n.imagen_local,
            "imagen_url": n.imagen_url,
            "first_seen_at": n.first_seen_at,
            "last_seen_at": n.last_seen_at,
            "last_changed_at": n.last_changed_at,
            "update_count": n.update_count,
            "is_primicia": bool(n.is_primicia),
            "ubicaciones": [{
                "country_code": u.country_code, "region": u.region,
                "provincia": u.provincia, "ciudad": u.ciudad, "slug": u.slug
            } for u in n.ubicaciones],
            "cambios": [{
                "campo": c.campo,
                "valor_anterior": c.valor_anterior,
                "valor_nuevo": c.valor_nuevo,
                "changed_at": c.changed_at
            } for c in cambios]
        }

# ---------- Stats ----------

@bp.get("/stats")
def stats():
    with _session() as session:
        total = session.query(func.count(Noticia.id)).scalar()
        actualizadas = session.query(func.count(Noticia.id)).filter((Noticia.update_count > 0)).scalar()
        since = datetime.now(timezone.utc) - timedelta(hours=24)
        cambios24 = session.query(func.count(CambioNoticia.id)).filter(CambioNoticia.changed_at >= since).scalar()
        return {"total": total or 0, "actualizadas": actualizadas or 0, "cambios_24h": cambios24 or 0}

# ---------- Export ----------

@bp.get("/export.csv")
def export_csv():
    with _session() as session:
        rows = session.query(Noticia).all()
        if not rows:
            return send_file(io.BytesIO(b""), mimetype="text/csv",
                             as_attachment=True, download_name="noticias.csv")
        out = io.StringIO()
        writer = csv.DictWriter(out, fieldnames=[
            "id","url","source","titulo","contenido","autor","fecha_publicacion","categoria",
            "imagen_local","imagen_url","first_seen_at","last_seen_at","last_changed_at","update_count","is_primicia"
        ])
        writer.writeheader()
        for n in rows:
            writer.writerow({
                "id": n.id, "url": n.url, "source": n.source, "titulo": n.titulo, "contenido": n.contenido,
                "autor": n.autor, "fecha_publicacion": n.fecha_publicacion, "categoria": n.categoria,
                "imagen_local": n.imagen_local, "imagen_url": n.imagen_url,
                "first_seen_at": n.first_seen_at, "last_seen_at": n.last_seen_at,
                "last_changed_at": n.last_changed_at, "update_count": n.update_count, "is_primicia": int(bool(n.is_primicia))
            })
        data = out.getvalue().encode("utf-8")
        return send_file(io.BytesIO(data), mimetype="text/csv",
                         as_attachment=True, download_name="noticias.csv")

@bp.get("/export.json")
def export_json():
    with _session() as session:
        rows = session.query(Noticia).all()
        payload = [{
            "id": n.id, "url": n.url, "source": n.source, "titulo": n.titulo, "contenido": n.contenido,
            "autor": n.autor, "fecha_publicacion": n.fecha_publicacion, "categoria": n.categoria,
            "imagen_local": n.imagen_local, "imagen_url": n.imagen_url,
            "first_seen_at": n.first_seen_at, "last_seen_at": n.last_seen_at,
            "last_changed_at": n.last_changed_at, "update_count": n.update_count, "is_primicia": bool(n.is_primicia)
        } for n in rows]
        return jsonify(payload)

# ---------- Imágenes ----------

@bp.get("/imagenes/<path:filename>")
def get_image(filename):
    folder = current_app.config["IMAGE_FOLDER"]
    # Harden contra path traversal
    path = os.path.normpath(os.path.join(folder, filename))
    if not path.startswith(os.path.abspath(folder) + os.sep):
        return {"error": "Ruta inválida"}, 400
    if not os.path.isfile(path):
        return {"error": "Imagen no encontrada"}, 404
    return send_file(path)
