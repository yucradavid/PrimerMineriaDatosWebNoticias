# app/services/news_service.py
from sqlalchemy import select
from sqlalchemy.orm import Session
from datetime import datetime, timezone
from urllib.parse import urlparse, urljoin, urlsplit, urlunsplit, parse_qsl, urlencode
import re
import unicodedata

from bs4 import BeautifulSoup  # requiere beautifulsoup4
import requests

from ..models import Noticia, CambioNoticia, Fuente, Ubicacion
from ..scraper.extract import extract_article
from ..scraper.images import download_image, sha256
from ..config import Config


# =====================================================================
# Utilidades de URL, fechas y hashing
# =====================================================================

def _normalize_url(raw: str) -> str:
    """Normaliza URL (quita utm_*, ordena query) para reducir falsos duplicados."""
    u = urlsplit(raw.strip())
    q = [(k, v) for (k, v) in parse_qsl(u.query, keep_blank_values=False) if not k.lower().startswith("utm_")]
    q.sort()
    return urlunsplit((u.scheme, u.netloc, u.path, urlencode(q), ""))


def _hash_content(titulo: str | None, contenido: str | None) -> str:
    base = ((titulo or "").strip() + "\n" + (contenido or "").strip())
    return sha256(base)


def _looks_like_homepage(url: str) -> bool:
    u = urlparse(url)
    return (u.path in ("", "/"))


def _looks_like_rss(url: str) -> bool:
    u = urlparse(url.lower())
    return u.path.endswith(".xml") or "rss" in u.path or "rss" in u.query


def _ensure_aware_utc(dt_val):
    """Normaliza datetime a aware UTC; ignora valores no parseables."""
    if dt_val is None:
        return None
    if isinstance(dt_val, datetime):
        return dt_val if dt_val.tzinfo else dt_val.replace(tzinfo=timezone.utc)
    try:
        from ..scraper.utils import parse_datetime
        return parse_datetime(dt_val)
    except Exception:
        return None


# =====================================================================
# HTTP base
# =====================================================================

def _fetch_html(url: str, user_agent: str, timeout: int = 20) -> str:
    headers = {"User-Agent": user_agent}
    r = requests.get(url, headers=headers, timeout=timeout, allow_redirects=True)
    r.raise_for_status()
    return r.text


# =====================================================================
# Descubridor de artículos
# =====================================================================

def discover_articles_from_home(url: str, user_agent: str, limit: int = 15) -> list[str]:
    """
    Desde una portada descubre links de artículos con heurística amplia.
    Evita login/suscripción/búsqueda, tags, autores, etc.
    """
    try:
        html = _fetch_html(url, user_agent, timeout=Config.SCRAPER_TIMEOUT_SECONDS)
    except Exception:
        return []

    soup = BeautifulSoup(html, "html.parser")
    parsed = urlparse(url)
    base = f"{parsed.scheme}://{parsed.netloc}"

    good_kw = (
        "politica", "sociedad", "mundo", "economia", "deportes", "espectaculos",
        "tecnologia", "ciencia", "tendencias", "cultura", "opinion", "salud",
        "actualidad", "peru", "internacional"
    )
    bad_kw = (
        "login", "ingresar", "suscripcion", "subscribe", "busqueda", "search",
        "tag", "tags", "etiqueta", "categoria", "seccion", "author", "autores",
        "podcast", "video", "videos", "fotogaleria", "galeria"
    )

    date_patterns = [
        re.compile(r"/20\d{2}/\d{2}/\d{2}/"),  # /2025/09/09/
        re.compile(r"/\d{4}-\d{2}-\d{2}/"),    # /2025-09-09/
        re.compile(r"/\d{8}/"),                # /20250909/
    ]

    def looks_like_article(u: str) -> bool:
        path = urlparse(u).path
        if path in ("", "/"):
            return False
        low = u.lower()
        if any(b in low for b in bad_kw):
            return False
        if any(p.search(path) for p in date_patterns):
            return True
        if any(g in low for g in good_kw):
            tail = path.rstrip("/").split("/")[-1]
            if "-" in tail or len(re.findall(r"\d", tail)) >= 6:
                return True
        return False

    candidates = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.startswith("#"):
            continue
        abs_url = urljoin(base, href)
        if not abs_url.startswith(base):
            continue
        if looks_like_article(abs_url):
            candidates.append(_normalize_url(abs_url))
        if len(candidates) >= limit:
            break

    # deduplicar conservando orden
    seen, out = set(), []
    for u in candidates:
        if u not in seen:
            seen.add(u)
            out.append(u)

    # Fallback: captura tarjetas comunes
    if len(out) < max(3, limit // 3):
        card_selectors = [
            "article a[href]",
            ".post a[href]",
            ".card a[href]",
            ".nota a[href]",
            ".headline a[href]",
            "h2 a[href]",
            "h3 a[href]",
        ]
        seen = set(out)
        for sel in card_selectors:
            for a in soup.select(sel):
                href = (a.get("href") or "").strip()
                if not href or href.startswith("#"):
                    continue
                abs_url = urljoin(base, href)
                if not abs_url.startswith(base):
                    continue
                abs_url = _normalize_url(abs_url)
                if abs_url in seen:
                    continue
                seen.add(abs_url)
                out.append(abs_url)
                if len(out) >= limit:
                    break
            if len(out) >= limit:
                break

    return out


def discover_articles_from_rss(url: str, limit: int = 15) -> list[str]:
    """Desde un RSS/Atom, retorna los links de los ítems (requiere feedparser)."""
    try:
        import feedparser
    except Exception:
        return []
    feed = feedparser.parse(url)
    links = []
    for e in feed.entries[:limit]:
        link = getattr(e, "link", None)
        if link:
            links.append(_normalize_url(link))
    return links


# =====================================================================
# Ubicaciones (heurística por URL + fallback por texto)
# =====================================================================

# Categorías NO geográficas (para no confundir con regiones/provincias)
PE_CATEGORIES = {
    "deportes", "futbol", "fútbol", "futbol-peruano", "politica", "política",
    "economia", "economía", "sociedad", "mundo", "internacional", "espectaculos",
    "tecnologia", "ciencia", "opinion", "salud", "tendencias", "streamers",
    "mercados", "tenis", "futbol-internacional", "horoscopo", "horóscopo",
    "noticias", "autor", "opinion", "opinión", "vida-animal", "redes-sociales",
    "el-otorongo", "ultimas-noticias", "últimas-noticias",
}

# Topónimos (normalizados) más frecuentes en Perú
PE_GEO = {
    # regiones
    "lima", "callao", "arequipa", "cusco", "piura", "tacna", "puno", "ica",
    "ayacucho", "junin", "junín", "ancash", "áncash", "la-libertad", "lambayeque",
    "loreto", "san-martin", "san-martín", "madre-de-dios", "apurimac", "apúrimac",
    "moquegua", "huanuco", "huánuco", "huancavelica", "pasco", "tumbes", "ucayali",
    "amazonas", "cajamarca",
    # ciudades/distritos comunes (Lima y otras)
    "san-borja", "miraflores", "surco", "san-isidro", "sjl", "san-juan-de-lurigancho",
    "la-victoria", "chorrillos", "san-miguel", "ate", "lince", "jesus-maria", "jesús-maría",
    "trujillo", "chiclayo", "chimbote", "huaraz", "jaen", "jaén", "sullana",
    "pucallpa", "tarapoto", "iquitos", "huancayo", "sicuani", "arequipa", "chosica",
}

EC_GEO = {
    "quito", "guayaquil", "cuenca", "ambato", "manta", "machala", "riobamba",
    "loja", "esmeraldas", "santo-domingo", "ibarra", "pichincha", "azuay", "manabi", "manabí"
}

# Mapa mínimo de tokens -> (region, provincia, ciudad) para Perú/Ecuador
PE_MAP = {
    "san-borja": ("Lima", "Lima", "San Borja"),
    "miraflores": ("Lima", "Lima", "Miraflores"),
    "surco": ("Lima", "Lima", "Santiago de Surco"),
    "san-isidro": ("Lima", "Lima", "San Isidro"),
    "la-victoria": ("Lima", "Lima", "La Victoria"),
    "chorrillos": ("Lima", "Lima", "Chorrillos"),
    "san-miguel": ("Lima", "Lima", "San Miguel"),
    "ate": ("Lima", "Lima", "Ate"),
    "lince": ("Lima", "Lima", "Lince"),
    "jesus-maria": ("Lima", "Lima", "Jesús María"),
    "jesús-maría": ("Lima", "Lima", "Jesús María"),
    "chosica": ("Lima", "Lima", "Chosica"),

    "lima": ("Lima", "Lima", "Lima"),
    "callao": ("Callao", "Callao", "Callao"),
    "arequipa": ("Arequipa", "Arequipa", "Arequipa"),
    "cusco": ("Cusco", "Cusco", "Cusco"),
    "trujillo": ("La Libertad", "Trujillo", "Trujillo"),
    "chiclayo": ("Lambayeque", "Chiclayo", "Chiclayo"),
    "piura": ("Piura", "Piura", "Piura"),
    "tacna": ("Tacna", "Tacna", "Tacna"),
    "puno": ("Puno", "Puno", "Puno"),
}

EC_MAP = {
    "quito": ("Pichincha", "Quito", "Quito"),
    "guayaquil": ("Guayas", "Guayaquil", "Guayaquil"),
    "cuenca": ("Azuay", "Cuenca", "Cuenca"),
}


def _strip_accents(s: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFD", s) if unicodedata.category(ch) != "Mn")


def _norm_token(s: str) -> str:
    s = _strip_accents(s.lower().strip())
    s = re.sub(r"\s+", "-", s)
    s = re.sub(r"[^a-z0-9\-]+", "", s)
    return s


def _tokenize_path(u):
    segs = [s for s in (u.path or "/").split("/") if s]
    norm = [_norm_token(s) for s in segs]
    return norm


def _explode_subtokens(tokens: list[str]) -> list[str]:
    """Divide también por guiones: 'tren-lima-chosica' -> ['tren','lima','chosica']"""
    out = []
    for t in tokens:
        parts = [p for p in t.split("-") if p]
        out.extend(parts if parts else [t])
    return out


def _titlecase_token(token: str | None) -> str | None:
    if not token:
        return None
    return token.replace("-", " ").title()


def _extract_location_from_url(url: str) -> dict | None:
    """
    Acepta ubicación solo si el token es claramente geográfico:
    - rpp/larepublica/elcomercio/peru21: usar '/peru/<region>/<provincia>/<ciudad?>'
      o tokens geográficos en cualquier segmento (incluyendo subtokens separados por '-'),
      evitando categorías.
    - primicias.ec: tokens en EC_GEO.
    """
    try:
        u = urlparse(url)
        host = (u.hostname or "").replace("www.", "").lower()
        seg = _tokenize_path(u)
    except Exception:
        return None

    if Config.DEBUG_LOCATION:
        print(f"[loc] URL host={host} seg={seg}")

    # --- Perú ---
    if host.endswith(("rpp.pe", "larepublica.pe", "elcomercio.pe", "peru21.pe")):
        if not seg:
            return None

        # patrón /peru/<region>/<provincia>/<ciudad?>
        if seg[0] == "peru":
            region = provincia = ciudad = None
            if len(seg) >= 2 and seg[1] not in PE_CATEGORIES:
                t = seg[1]
                region = t if t in PE_GEO else None
            if len(seg) >= 3 and seg[2] not in PE_CATEGORIES:
                t = seg[2]
                provincia = t if t in PE_GEO else None
            if len(seg) >= 4 and seg[3] not in PE_CATEGORIES:
                t = seg[3]
                ciudad = t if t in PE_GEO else None

            if not (region or provincia or ciudad):
                return None

            return {
                "country_code": "PE",
                "region": _titlecase_token(region),
                "provincia": _titlecase_token(provincia),
                "ciudad": _titlecase_token(ciudad),
                "slug": _slugify("PE", region, provincia, ciudad),
            }

        # Caso libre: buscar subtokens geográficos en cualquier segmento (evitar categorías)
        # p.ej. '/noticias/tren-lima-chosica' => subtokens ['tren','lima','chosica']
        seg_no_cat = [s for s in seg if s not in PE_CATEGORIES]
        sub = _explode_subtokens(seg_no_cat)
        geo_sub = [s for s in sub if s in PE_GEO]

        if Config.DEBUG_LOCATION:
            print(f"[loc] URL subtokens={sub} geo_sub={geo_sub}")

        if geo_sub:
            t = geo_sub[0]
            r, p, c = PE_MAP.get(t, (None, None, _titlecase_token(t)))
            return {
                "country_code": "PE",
                "region": r,
                "provincia": p,
                "ciudad": c,
                "slug": _slugify("PE", _norm_token(r or ""), _norm_token(p or ""), _norm_token(c or "")),
            }
        return None

    # --- Ecuador (Primicias) ---
    if host.endswith("primicias.ec"):
        seg = [s for s in seg if s not in {"categoria", "seccion"}]
        sub = _explode_subtokens(seg)
        geo_sub = [s for s in sub if s in EC_GEO]
        if Config.DEBUG_LOCATION:
            print(f"[loc] URL EC subtokens={sub} geo_sub={geo_sub}")
        if geo_sub:
            t = geo_sub[0]
            r, p, c = EC_MAP.get(t, (None, None, _titlecase_token(t)))
            return {
                "country_code": "EC",
                "region": r,
                "provincia": p,
                "ciudad": c,
                "slug": _slugify("EC", _norm_token(r or ""), _norm_token(p or ""), _norm_token(c or "")),
            }
        return None

    return None


def _extract_location_from_text(host: str | None, titulo: str, contenido: str | None) -> dict | None:
    """
    Fallback: busca topónimos en título/contenido usando un set de tokens.
    Ahora los guiones cuentan como separadores (soluciona 'tren-lima-chosica').
    """
    cc = None
    h = (host or "").lower()
    if h.endswith(".pe") or any(h.endswith(d) for d in ("rpp.pe", "larepublica.pe", "elcomercio.pe", "peru21.pe")):
        cc = "PE"
    elif h.endswith("primicias.ec") or h.endswith(".ec"):
        cc = "EC"

    text = (titulo or "") + " " + (contenido or "")
    # normaliza y tokeniza; guiones son separadores
    text_norm = _norm_token(_strip_accents(text))
    tokens = set(t for t in re.split(r"[^a-z0-9]+", text_norm) if t) | set(text_norm.split("-"))

    if Config.DEBUG_LOCATION:
        print(f"[loc] TEXT cc={cc} tokens~{len(tokens)}")

    def pick_from(keys: set[str]) -> str | None:
        # preferir el token más largo (más específico) si hay varios
        for k in sorted(keys, key=len, reverse=True):
            if k in tokens:
                return k
        return None

    if cc == "PE":
        k = pick_from(set(PE_MAP.keys()) | PE_GEO)
        if not k:
            return None
        r, p, c = PE_MAP.get(k, (None, None, _titlecase_token(k)))
        return {
            "country_code": "PE",
            "region": r,
            "provincia": p,
            "ciudad": c,
            "slug": _slugify("PE", _norm_token(r or ""), _norm_token(p or ""), _norm_token(c or "")),
        }

    if cc == "EC":
        k = pick_from(set(EC_MAP.keys()) | EC_GEO)
        if not k:
            return None
        r, p, c = EC_MAP.get(k, (None, None, _titlecase_token(k)))
        return {
            "country_code": "EC",
            "region": r,
            "provincia": p,
            "ciudad": c,
            "slug": _slugify("EC", _norm_token(r or ""), _norm_token(p or ""), _norm_token(c or "")),
        }

    return None


def _slugify(*parts) -> str:
    def slug(s): return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")
    return "/".join([slug(p) for p in parts if p])


def _get_or_create_ubicacion(db: Session, loc: dict | None) -> Ubicacion | None:
    if not loc or not loc.get("slug"):
        return None
    u = db.scalar(select(Ubicacion).where(Ubicacion.slug == loc["slug"]))
    if not u:
        u = Ubicacion(**loc)
        db.add(u)
        db.flush()
    return u


# =====================================================================
# Upsert + control de cambios (con ubicación)
# =====================================================================

def upsert_from_url(db: Session, url: str, *, user_agent: str | None = None) -> dict:
    """
    Extrae la noticia desde 'url' y hace upsert con control de cambios.
    Además, **liga una Ubicacion** inferida por URL o por TEXTO si aplica.
    """
    url_norm = _normalize_url(url)
    data = extract_article(url_norm)
    titulo = (data.get("titulo") or "").strip()
    contenido = (data.get("contenido") or "").strip()

    # Si no hay nada, devolvemos 'empty' (y descubrimos artículos si es portada o RSS)
    if not (titulo or contenido):
        discovered: list[str] = []
        if user_agent and _looks_like_homepage(url_norm):
            discovered = discover_articles_from_home(
                url_norm,
                user_agent,
                limit=Config.DISCOVERY_HOME_LIMIT,
            )
        elif _looks_like_rss(url_norm):
            discovered = discover_articles_from_rss(
                url_norm,
                limit=Config.DISCOVERY_RSS_LIMIT,
            )
        return {
            "status": "empty",
            "reason": "No se pudo extraer contenido (probable portada o requiere JS).",
            "discovered": discovered,
        }

    now = datetime.now(timezone.utc)

    # Descargar imagen (si hay)
    img_local = None
    if data.get("imagen_url"):
        try:
            img_local, _ = download_image(data["imagen_url"], base_url=data.get("html_base"))
        except Exception:
            img_local = None

    content_hash = _hash_content(titulo, contenido)

    # Normaliza fecha (defensivo)
    fecha_pub = _ensure_aware_utc(data.get("fecha_publicacion"))

    # Derivar source del dominio si el adapter no lo envía
    try:
        host = urlparse(url_norm).hostname or ""
        source_domain = host.replace("www.", "")
    except Exception:
        source_domain = None
    source = data.get("source") or source_domain

    # Dedupe por URL normalizada
    existing = db.scalar(select(Noticia).where(Noticia.url == url_norm))
    # Dedupe por hash (evita duplicados con distinta URL)
    if not existing:
        dup_by_hash = db.scalar(select(Noticia).where(Noticia.content_hash == content_hash))
        if dup_by_hash:
            existing = dup_by_hash  # trataremos como update del duplicado

    # ---------- INSERT ----------
    if not existing:
        n = Noticia(
            url=url_norm,
            source=source,
            titulo=titulo,
            contenido=contenido,
            autor=data.get("autor"),
            fecha_publicacion=fecha_pub,
            categoria=data.get("categoria"),
            imagen_local=img_local,
            imagen_url=data.get("imagen_url"),
            content_hash=content_hash,
            first_seen_at=now,
            last_seen_at=now,
            last_changed_at=now,
            update_count=0,
        )
        db.add(n)
        db.flush()  # para tener n.id

        # Ubicación (nueva noticia): URL -> si no, TEXTO
        try:
            loc = _extract_location_from_url(url_norm)
            if not loc:
                loc = _extract_location_from_text(source_domain, titulo, contenido)
            u = _get_or_create_ubicacion(db, loc)
            if u:
                n.ubicaciones.append(u)
                if Config.DEBUG_LOCATION:
                    print(f"[loc] INSERT n#{n.id} -> {u.country_code}/{u.region}/{u.provincia}/{u.ciudad}")
            else:
                if Config.DEBUG_LOCATION:
                    print(f"[loc] INSERT n#{n.id} -> sin ubicación")
        except Exception:
            if Config.DEBUG_LOCATION:
                print(f"[loc] INSERT n#{n.id} -> sin ubicación (excepción)")
            pass

        db.commit()
        return {"status": "inserted", "id": n.id}

    # ---------- UPDATE ----------
    cambios: list[tuple[str, object, object]] = []
    campos = ["titulo", "contenido", "autor", "fecha_publicacion", "categoria", "imagen_url"]
    for c in campos:
        old = getattr(existing, c)
        new_raw = (data.get(c) or "") if c in ("titulo", "contenido") else (fecha_pub if c == "fecha_publicacion" else data.get(c))
        if str(old or "") != str(new_raw or ""):
            cambios.append((c, old, new_raw))

    # Si no tiene 'source' previo y pudimos inferirlo, setéalo
    if not existing.source and source:
        cambios.append(("source", existing.source, source))

    # Si no tiene ubicaciones, intenta ligarlas ahora (URL -> TEXTO)
    try:
        if not (existing.ubicaciones and len(existing.ubicaciones) > 0):
            loc = _extract_location_from_url(url_norm)
            if not loc:
                loc = _extract_location_from_text(source_domain, titulo, contenido)
            u = _get_or_create_ubicacion(db, loc)
            if u:
                existing.ubicaciones.append(u)
                if Config.DEBUG_LOCATION:
                    print(f"[loc] UPDATE n#{existing.id} -> {u.country_code}/{u.region}/{u.provincia}/{u.ciudad}")
    except Exception:
        if Config.DEBUG_LOCATION:
            print(f"[loc] UPDATE n#{existing.id} -> sin ubicación (excepción)")
        pass

    if cambios or (existing.imagen_local is None and img_local):
        existing.url = url_norm  # asegura normalización si venía previo
        existing.source = existing.source or source
        existing.titulo = titulo
        existing.contenido = contenido
        existing.autor = data.get("autor")
        existing.fecha_publicacion = fecha_pub
        existing.categoria = data.get("categoria")
        existing.imagen_url = data.get("imagen_url")
        if img_local:
            existing.imagen_local = img_local
        existing.content_hash = content_hash
        existing.last_seen_at = now
        existing.last_changed_at = now
        existing.update_count = (existing.update_count or 0) + (1 if cambios else 0)

        for campo, old, new in cambios:
            db.add(CambioNoticia(
                noticia_id=existing.id,
                campo=campo,
                valor_anterior=str(old) if old is not None else None,
                valor_nuevo=str(new) if new is not None else None,
                changed_at=now
            ))
        db.commit()
        return {"status": "updated", "id": existing.id, "changes": len(cambios)}

    existing.last_seen_at = now
    db.commit()
    return {"status": "no_change", "id": existing.id}


# =====================================================================
# Orquestación: scrape directo / discovery / todas las fuentes
# =====================================================================

def scrape_or_discover(db: Session, url: str, user_agent: str | None) -> dict:
    """
    Intenta upsert. Si queda 'empty' y la URL es portada/RSS,
    descubre artículos y los procesa (scrapea todos).
    """
    res = upsert_from_url(db, url, user_agent=user_agent)
    if res.get("status") != "empty":
        return res

    discovered: list[str] = res.get("discovered") or []
    if not discovered:
        return res

    inserted = 0
    scraped = []
    cap = Config.MAX_NEWS_PER_SOURCE
    for i, u in enumerate(discovered):
        if cap and i >= cap:
            break
        sr = upsert_from_url(db, u, user_agent=user_agent)
        if sr.get("status") == "inserted":
            inserted += 1
        scraped.append({"url": u, "status": sr.get("status"), "id": sr.get("id")})

    return {**res, "inserted_articles": inserted, "scraped_from_discovery": scraped}


def scrape_all_sources(db: Session, *, user_agent: str | None = None, discover: bool = True) -> dict:
    """
    Recorre todas las fuentes activas y las procesa.
    - Si discover=True: usa scrape_or_discover (portadas/RSS generan artículos).
    - Si discover=False: usa upsert_from_url directo.
    """
    fuentes = db.scalars(select(Fuente).where(Fuente.activo == 1)).all()
    results = []
    for f in fuentes:
        try:
            if discover:
                res = scrape_or_discover(db, f.url, user_agent=user_agent)
            else:
                res = upsert_from_url(db, f.url, user_agent=user_agent)
            f.last_scraped_at = datetime.now(timezone.utc)
            db.commit()
            results.append({"url": f.url, **res})
        except Exception as e:
            results.append({"url": f.url, "status": "error", "error": str(e)})
            db.rollback()
    return {"count": len(results), "results": results}
