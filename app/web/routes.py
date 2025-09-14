# app/web/routes.py
from datetime import datetime, timezone
from math import ceil
from urllib.parse import quote, unquote

from flask import render_template, request, redirect, url_for, abort, current_app, jsonify
from sqlalchemy import or_, func, case

from . import bp
from .. import db
from ..models import Noticia, CambioNoticia, Fuente, Ubicacion  # Ubicacion para filtros/Facetas

# Config de UI
PAGE_SIZE_DEFAULT = 12
NEW_BADGE_HOURS = 6  # ventana "nuevo" (horas)


# -------------------- Utilidades --------------------

def _paginate(query, page: int, size: int):
    total = query.count()
    pages = max(1, ceil(total / size)) if total else 1
    page = max(1, min(page, pages))
    rows = query.offset((page - 1) * size).limit(size).all()
    return rows, total, page, pages


def _slugify_source(src: str) -> str:
    return quote((src or "").strip(), safe="")


def _unslugify_source(slug: str) -> str:
    return unquote(slug)


def _order_news(q):
    """Orden principal: publicación desc (NULLS LAST), luego últimos cambios y id desc."""
    return q.order_by(
        case((Noticia.fecha_publicacion.is_(None), 1), else_=0),
        Noticia.fecha_publicacion.desc(),
        case((Noticia.last_changed_at.is_(None), 1), else_=0),
        Noticia.last_changed_at.desc(),
        Noticia.id.desc(),
    )


def _apply_text_query(qs, qtext: str | None):
    if not qtext:
        return qs
    like = f"%{qtext}%"
    return qs.filter(or_(
        Noticia.titulo.ilike(like),
        Noticia.contenido.ilike(like),
        Noticia.source.ilike(like),
        Noticia.categoria.ilike(like),
        Noticia.autor.ilike(like),
    ))


def _apply_location_filters(qs, region=None, provincia=None, ciudad=None):
    """Une con Ubicacion sólo si hay filtros de ubicación."""
    if not (region or provincia or ciudad):
        return qs
    qs = qs.join(Noticia.ubicaciones)
    if region:
        qs = qs.filter(Ubicacion.region == region)
    if provincia:
        qs = qs.filter(Ubicacion.provincia == provincia)
    if ciudad:
        qs = qs.filter(Ubicacion.ciudad == ciudad)
    return qs


def _facetas(session, fuente=None, region=None, provincia=None):
    """
    Construye facetas (contadores) para selects dependientes.
    - regions: todas las regiones con conteo
    - provincias: todas (y si region está seleccionada, se depuran a las que pertenecen a esa region)
    - ciudades: si hay provincia seleccionada
    """
    # Regiones
    q_regions = (session.query(Ubicacion.region, func.count(Ubicacion.region))
                 .join(Ubicacion.noticias))
    if fuente:
        q_regions = q_regions.filter(Noticia.source == fuente)
    regions = (q_regions.group_by(Ubicacion.region)
               .order_by(func.count(Ubicacion.region).desc()).all())

    # Provincias
    q_prov = (session.query(Ubicacion.provincia, func.count(Ubicacion.provincia))
              .join(Ubicacion.noticias))
    if fuente:
        q_prov = q_prov.filter(Noticia.source == fuente)
    if region:
        q_prov = q_prov.filter(Ubicacion.region == region)
    provincias = (q_prov.group_by(Ubicacion.provincia)
                  .order_by(func.count(Ubicacion.provincia).desc()).all())

    # Ciudades
    ciudades = []
    if provincia:
        q_city = (session.query(Ubicacion.ciudad, func.count(Ubicacion.ciudad))
                  .join(Ubicacion.noticias)
                  .filter(Ubicacion.provincia == provincia))
        if fuente:
            q_city = q_city.filter(Noticia.source == fuente)
        ciudades = (q_city.group_by(Ubicacion.ciudad)
                    .order_by(func.count(Ubicacion.ciudad).desc()).all())

    return {
        "regions": [r for r in regions if r[0]],
        "provincias": [p for p in provincias if p[0]],
        "ciudades": [c for c in ciudades if c and c[0]],
    }


def _query_feed(session, *, fuente=None, qtext=None, region=None, provincia=None, ciudad=None, primicia=None):
    qs = session.query(Noticia)
    if fuente:
        qs = qs.filter(Noticia.source == fuente)
    qs = _apply_text_query(qs, qtext)
    qs = _apply_location_filters(qs, region, provincia, ciudad)
    if primicia in ("1", "true", "True"):
        qs = qs.filter(Noticia.is_primicia == True)  # noqa: E712
    return _order_news(qs)


def _compile_sql(query, session):
    """Devuelve el SQL con binds literales (para logging)."""
    try:
        return str(
            query.statement.compile(
                dialect=session.bind.dialect,
                compile_kwargs={"literal_binds": True}
            )
        )
    except Exception:
        return str(query.statement)


# -------------------- Contexto global (navbar) --------------------

@bp.app_context_processor
def inject_sources_nav():
    """Fuentes agrupadas para menús (navbar)."""
    with db.SessionLocal() as s:
        rows = (
            s.query(Noticia.source, func.count(Noticia.id))
             .group_by(Noticia.source)
             .order_by(func.count(Noticia.id).desc())
             .all()
        )
    fuentes = [{"name": r[0] or "—", "count": r[1], "slug": _slugify_source(r[0] or "—")} for r in rows]
    return {"_fuentes_nav": fuentes}


# -------------------- Endpoints de depuración --------------------

@bp.get("/_debug/facetas")
def debug_facetas():
    """Devuelve JSON con filtros y facetas calculadas. Útil para confirmar que hay datos."""
    fuente = request.args.get("fuente") or None
    region = (request.args.get("region") or "").strip() or None
    provincia = (request.args.get("provincia") or "").strip() or None
    with db.SessionLocal() as s:
        facts = _facetas(s, fuente=fuente, region=region, provincia=provincia)
    return jsonify({
        "filtros": {"fuente": fuente, "region": region, "provincia": provincia},
        "facets": facts
    })


# -------------------- Rutas web --------------------

@bp.get("/")
def home():
    q = request.args.get("q", "").strip()
    size = max(1, min(int(request.args.get("size", PAGE_SIZE_DEFAULT) or PAGE_SIZE_DEFAULT), 100))
    page = max(1, int(request.args.get("page", 1) or 1))
    debug_flag = request.args.get("debug") in ("1", "true", "True")

    # Filtros de ubicación y primicia
    region = (request.args.get("region") or "").strip() or None
    provincia = (request.args.get("provincia") or "").strip() or None
    ciudad = (request.args.get("ciudad") or "").strip() or None
    primicia = request.args.get("primicia")

    with db.SessionLocal() as session:
        feed_q = _query_feed(session,
                             qtext=q,
                             region=region, provincia=provincia, ciudad=ciudad,
                             primicia=primicia)
        items, total, page, pages = _paginate(feed_q, page, size)

        # Primicias globales (arriba de la home)
        primicias = (session.query(Noticia)
                     .filter(Noticia.is_primicia == True)  # noqa: E712
                     .order_by(
                         case((Noticia.fecha_publicacion.is_(None), 1), else_=0),
                         Noticia.fecha_publicacion.desc(),
                         Noticia.id.desc(),
                     )
                     .limit(12).all())

        # Facetas para selects
        facets = _facetas(session, fuente=None, region=region, provincia=provincia)

        # ---- LOG DEBUG (servidor) ----
        if debug_flag:
            filtros = {"region": region, "provincia": provincia, "ciudad": ciudad, "primicia": primicia}
            peek = [{
                "id": n.id,
                "source": n.source,
                "titulo": (n.titulo or "")[:80],
                "ubicaciones": [{"region": u.region, "provincia": u.provincia, "ciudad": u.ciudad} for u in n.ubicaciones]
            } for n in items[:10]]
            current_app.logger.debug("HOME DEBUG filtros=%s total=%s size=%s page=%s", filtros, total, size, page)
            current_app.logger.debug("HOME DEBUG facets.regions=%s, provincias=%s, ciudades=%s",
                                     len(facets.get("regions", [])), len(facets.get("provincias", [])), len(facets.get("ciudades", [])))
            current_app.logger.debug("HOME DEBUG sql=%s", _compile_sql(feed_q, session))
        else:
            peek = []

    return render_template(
        "index.html",
        items=items, total=total, page=page, pages=pages,
        size=size, q=q, source_filter=None,
        filtros={"region": region, "provincia": provincia, "ciudad": ciudad, "primicia": primicia},
        facets=facets,
        primicias=primicias,
        now_ts=datetime.now(timezone.utc).timestamp(),
        new_secs=NEW_BADGE_HOURS * 3600,
        debug=debug_flag,
        debug_data={"peek": peek} if debug_flag else None
    )


@bp.get("/fuente/<path:source_slug>")
def por_fuente(source_slug: str):
    """Listado filtrado por Noticia.source (incluye búsqueda, filtros y paginado)."""
    source = _unslugify_source(source_slug)
    q = request.args.get("q", "").strip()
    size = max(1, min(int(request.args.get("size", PAGE_SIZE_DEFAULT) or PAGE_SIZE_DEFAULT), 100))
    page = max(1, int(request.args.get("page", 1) or 1))
    debug_flag = request.args.get("debug") in ("1", "true", "True")

    # Filtros de ubicación y primicia
    region = (request.args.get("region") or "").strip() or None
    provincia = (request.args.get("provincia") or "").strip() or None
    ciudad = (request.args.get("ciudad") or "").strip() or None
    primicia = request.args.get("primicia")

    with db.SessionLocal() as session:
        exists = session.query(func.count(Noticia.id)).filter(Noticia.source == source).scalar() or 0
        if not exists:
            abort(404)

        feed_q = _query_feed(session,
                             fuente=source,
                             qtext=q,
                             region=region, provincia=provincia, ciudad=ciudad,
                             primicia=primicia)
        items, total, page, pages = _paginate(feed_q, page, size)

        # Primicias por esta fuente
        primicias = (session.query(Noticia)
                     .filter(Noticia.source == source, Noticia.is_primicia == True)  # noqa: E712
                     .order_by(
                         case((Noticia.fecha_publicacion.is_(None), 1), else_=0),
                         Noticia.fecha_publicacion.desc(),
                         Noticia.id.desc(),
                     )
                     .limit(12).all())

        # Facetas para selects (acotadas a esta fuente)
        facets = _facetas(session, fuente=source, region=region, provincia=provincia)

        # ---- LOG DEBUG (servidor) ----
        if debug_flag:
            filtros = {"region": region, "provincia": provincia, "ciudad": ciudad, "primicia": primicia}
            peek = [{
                "id": n.id,
                "source": n.source,
                "titulo": (n.titulo or "")[:80],
                "ubicaciones": [{"region": u.region, "provincia": u.provincia, "ciudad": u.ciudad} for u in n.ubicaciones]
            } for n in items[:10]]
            current_app.logger.debug("FUENTE DEBUG source=%s filtros=%s total=%s size=%s page=%s", source, filtros, total, size, page)
            current_app.logger.debug("FUENTE DEBUG facets.regions=%s, provincias=%s, ciudades=%s",
                                     len(facets.get("regions", [])), len(facets.get("provincias", [])), len(facets.get("ciudades", [])))
            current_app.logger.debug("FUENTE DEBUG sql=%s", _compile_sql(feed_q, session))
        else:
            peek = []

    return render_template(
        "index.html",
        items=items, total=total, page=page, pages=pages,
        size=size, q=q, source_filter={"name": source, "slug": source_slug},
        filtros={"region": region, "provincia": provincia, "ciudad": ciudad, "primicia": primicia},
        facets=facets,
        primicias=primicias,
        now_ts=datetime.now(timezone.utc).timestamp(),
        new_secs=NEW_BADGE_HOURS * 3600,
        debug=debug_flag,
        debug_data={"peek": peek} if debug_flag else None
    )


@bp.get("/noticia/<int:nid>")
def detalle(nid: int):
    with db.SessionLocal() as session:
        n = session.get(Noticia, nid)
        if not n:
            return render_template("detalle.html", n=None), 404
        cambios = (session.query(CambioNoticia)
                   .filter(CambioNoticia.noticia_id == n.id)
                   .order_by(CambioNoticia.changed_at.desc())
                   .all())
    return render_template("detalle.html", n=n, cambios=cambios)


@bp.get("/stats")
def stats_view():
    # Reutiliza la lógica del endpoint API (si existe)
    try:
        from ..routes import stats as stats_api
        res = stats_api()
        data = res if isinstance(res, dict) else getattr(res, "json", lambda: {})()
    except Exception:
        # Fallback directo si no está disponible el import
        with db.SessionLocal() as session:
            total = session.query(func.count(Noticia.id)).scalar() or 0
            actualizadas = (session.query(func.count(Noticia.id))
                            .filter(Noticia.update_count > 0).scalar()) or 0
            data = {"total": total, "actualizadas": actualizadas, "cambios_24h": None}
    return render_template("stats.html", data=data)


@bp.get("/export")
def export_links():
    return redirect(url_for("api.export_csv"))


@bp.get("/fuentes")
def fuentes_view():
    with db.SessionLocal() as session:
        fuentes = session.query(Fuente).order_by(Fuente.id.desc()).all()
    return render_template("fuentes.html", fuentes=fuentes)
