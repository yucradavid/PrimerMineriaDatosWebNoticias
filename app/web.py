# app/web.py
from flask import Blueprint, render_template, request, abort, url_for, redirect
from sqlalchemy import or_, func
from math import ceil
from urllib.parse import quote, unquote
import time

from . import db
from .models import Noticia, CambioNoticia, Fuente, Ubicacion

bp = Blueprint("web", __name__, template_folder="templates", static_folder="static")

def _session():
    return db.SessionLocal()

def _slugify_source(src: str) -> str:
    return quote((src or "").strip(), safe="")

def _unslugify_source(slug: str) -> str:
    return unquote(slug)

@bp.app_context_processor
def inject_sources_nav():
    """Inyecta lista de fuentes para menú 'Por fuente' en base.html."""
    with _session() as s:
        rows = (
            s.query(Noticia.source, func.count(Noticia.id))
             .group_by(Noticia.source)
             .order_by(func.count(Noticia.id).desc())
             .all()
        )
    fuentes = [{"name": r[0] or "—", "count": r[1], "slug": _slugify_source(r[0] or "—")} for r in rows]
    return {"_fuentes_nav": fuentes}

def _apply_text_query(qs, qtext):
    if not qtext: return qs
    like = f"%{qtext}%"
    return qs.filter(or_(
        Noticia.titulo.ilike(like),
        Noticia.contenido.ilike(like),
        Noticia.source.ilike(like),
        Noticia.categoria.ilike(like),
    ))

def _apply_location_filters(qs, region=None, provincia=None, ciudad=None):
    if not (region or provincia or ciudad):
        return qs
    qs = qs.join(Noticia.ubicaciones)
    if region: qs = qs.filter(Ubicacion.region == region)
    if provincia: qs = qs.filter(Ubicacion.provincia == provincia)
    if ciudad: qs = qs.filter(Ubicacion.ciudad == ciudad)
    return qs

def _facetas(s, fuente=None, region=None, provincia=None):
    """Devuelve listas únicas para selects dependientes."""
    base = s.query(Ubicacion)
    if fuente:
        base = base.join(Ubicacion.noticias).filter(Noticia.source == fuente)
    if region:
        base = base.filter(Ubicacion.region == region)
    regions = (s.query(Ubicacion.region, func.count(Ubicacion.region))
               .join(Ubicacion.noticias)
               .filter(Noticia.source == fuente) if fuente else
               s.query(Ubicacion.region, func.count(Ubicacion.region)).join(Ubicacion.noticias)
               ).group_by(Ubicacion.region).order_by(func.count(Ubicacion.region).desc()).all()
    provincias = (s.query(Ubicacion.provincia, func.count(Ubicacion.provincia))
                  .join(Ubicacion.noticias)
                  .filter(Noticia.source == fuente) if fuente else
                  s.query(Ubicacion.provincia, func.count(Ubicacion.provincia)).join(Ubicacion.noticias)
                  ).group_by(Ubicacion.provincia).order_by(func.count(Ubicacion.provincia).desc()).all()
    if region:
        provincias = [p for p in provincias if p[0] and s.query(Ubicacion).filter(Ubicacion.provincia==p[0], Ubicacion.region==region).first()]
    ciudades = []
    if provincia:
        ciudades = (s.query(Ubicacion.ciudad, func.count(Ubicacion.ciudad))
                    .join(Ubicacion.noticias)
                    .filter(Ubicacion.provincia==provincia)
                    .group_by(Ubicacion.ciudad)
                    .order_by(func.count(Ubicacion.ciudad).desc()).all())
    return {
        "regions": [r for r in regions if r[0]],
        "provincias": [p for p in provincias if p[0]],
        "ciudades": [c for c in ciudades if c and c[0]],
    }

def _query_feed(s, fuente=None, qtext=None, region=None, provincia=None, ciudad=None, primicia=None):
    qs = s.query(Noticia)
    if fuente: qs = qs.filter(Noticia.source == fuente)
    qs = _apply_text_query(qs, qtext)
    qs = _apply_location_filters(qs, region, provincia, ciudad)
    if primicia in ("1", "true", "True"):
        qs = qs.filter(Noticia.is_primicia == True)
    qs = qs.order_by(
        Noticia.fecha_publicacion.desc().nullslast(),
        Noticia.id.desc()
    )
    return qs

@bp.get("/")
def home():
    """Lista de noticias con búsqueda + filtros + paginado + primicias globales."""
    q = (request.args.get("q") or "").strip()
    size = max(1, min(int(request.args.get("size", 20) or 20), 100))
    page = max(1, int(request.args.get("page", 1) or 1))
    region = (request.args.get("region") or "").strip() or None
    provincia = (request.args.get("provincia") or "").strip() or None
    ciudad = (request.args.get("ciudad") or "").strip() or None
    primicia = request.args.get("primicia")
    new_secs = int(request.args.get("new_secs", 24*3600))
    offset = (page - 1) * size

    with _session() as s:
        feed_q = _query_feed(s, qtext=q, region=region, provincia=provincia, ciudad=ciudad, primicia=primicia)
        total = feed_q.count()
        rows = feed_q.offset(offset).limit(size).all()
        pages = max(1, ceil(total / size)) if total else 1

        # primicias globales (top 12)
        primicias = (s.query(Noticia)
                     .filter(Noticia.is_primicia == True)
                     .order_by(Noticia.fecha_publicacion.desc().nullslast(), Noticia.id.desc())
                     .limit(12).all())

        facets = _facetas(s, None, region, provincia)

    return render_template(
        "index.html",
        q=q, page=page, size=size, pages=pages,
        total=total, items=rows, source_filter=None,
        now_ts=int(time.time()), new_secs=new_secs,
        filtros={"region": region, "provincia": provincia, "ciudad": ciudad, "primicia": primicia},
        facets=facets, primicias=primicias
    )

@bp.get("/fuente/<path:source_slug>")
def por_fuente(source_slug: str):
    """Listado filtrado por Noticia.source (con búsqueda + paginado + primicias por fuente)."""
    source = _unslugify_source(source_slug)
    q = (request.args.get("q") or "").strip()
    size = max(1, min(int(request.args.get("size", 20) or 20), 100))
    page = max(1, int(request.args.get("page", 1) or 1))
    region = (request.args.get("region") or "").strip() or None
    provincia = (request.args.get("provincia") or "").strip() or None
    ciudad = (request.args.get("ciudad") or "").strip() or None
    primicia = request.args.get("primicia")
    new_secs = int(request.args.get("new_secs", 24*3600))
    offset = (page - 1) * size

    with _session() as s:
        exists = s.query(func.count(Noticia.id)).filter(Noticia.source == source).scalar() or 0
        if not exists:
            abort(404)

        feed_q = _query_feed(s, fuente=source, qtext=q, region=region, provincia=provincia, ciudad=ciudad, primicia=primicia)
        total = feed_q.count()
        rows = feed_q.offset(offset).limit(size).all()
        pages = max(1, ceil(total / size)) if total else 1

        primicias = (s.query(Noticia)
                     .filter(Noticia.source == source, Noticia.is_primicia == True)
                     .order_by(Noticia.fecha_publicacion.desc().nullslast(), Noticia.id.desc())
                     .limit(12).all())

        facets = _facetas(s, fuente=source, region=region, provincia=provincia)

    return render_template(
        "index.html",
        q=q, page=page, size=size, pages=pages,
        total=total, items=rows,
        source_filter={"name": source, "slug": source_slug},
        now_ts=int(time.time()), new_secs=new_secs,
        filtros={"region": region, "provincia": provincia, "ciudad": ciudad, "primicia": primicia},
        facets=facets, primicias=primicias
    )

@bp.get("/detalle/<int:nid>")
def detalle(nid: int):
    """Detalle de una noticia + historial de cambios."""
    with _session() as s:
        n = s.get(Noticia, nid)
        cambios = []
        if n:
            cambios = (
                s.query(CambioNoticia)
                 .filter(CambioNoticia.noticia_id == nid)
                 .order_by(CambioNoticia.changed_at.desc())
                 .all()
            )
    return render_template("detalle.html", n=n, cambios=cambios)

@bp.get("/estadisticas")
def stats_view():
    """Vista simple de estadísticas."""
    with _session() as s:
        total = s.query(func.count(Noticia.id)).scalar() or 0
        actualizadas = (s.query(func.count(Noticia.id))
                        .filter(Noticia.update_count > 0)
                        .scalar()) or 0
        from datetime import datetime, timezone, timedelta
        since = datetime.now(timezone.utc) - timedelta(hours=24)
        cambios_24h = (s.query(func.count(CambioNoticia.id))
                       .filter(CambioNoticia.changed_at >= since)
                       .scalar()) or 0
        data = {"total": total, "actualizadas": actualizadas, "cambios_24h": cambios_24h}
    return render_template("stats.html", data=data)

@bp.get("/fuentes")
def fuentes_view():
    """Listado editable de fuentes (la parte JS llama a la API)."""
    with _session() as s:
        fuentes = s.query(Fuente).order_by(Fuente.id.asc()).all()
    return render_template("fuentes.html", fuentes=fuentes)
