# app/scraper/extract.py
import json
import requests
import trafilatura
from bs4 import BeautifulSoup
from urllib.parse import urlparse
from flask import current_app

# ---- Imports opcionales con fallback (por si no existen esos módulos) ----
try:
    from .registry import get_adapter  # adapta por dominio (opcional)
except Exception:  # pragma: no cover
    def get_adapter(_url):  # fallback
        return None

try:
    from .utils import pick_meta, parse_datetime, looks_like_homepage
except Exception:  # pragma: no cover
    # Fallbacks mínimos para que no reviente si no tienes utils.py
    def pick_meta(soup: BeautifulSoup, prop: str):
        m = soup.select_one(f"meta[property='{prop}'], meta[name='{prop}']")
        return m.get("content").strip() if m and m.get("content") else None

    def parse_datetime(val):
        return None  # sin utils robusto, mejor devolver None para no romper

    def looks_like_homepage(url: str, title: str | None = None):
        try:
            p = urlparse(url)
            return (p.path in ("", "/"))
        except Exception:
            return False
# -------------------------------------------------------------------------


def fetch_html(url: str) -> bytes:
    headers = {"User-Agent": current_app.config["SCRAPER_USER_AGENT"]}
    timeout = int(current_app.config["SCRAPER_TIMEOUT_SECONDS"])
    r = requests.get(url, timeout=timeout, headers=headers, allow_redirects=True)
    r.raise_for_status()
    return r.content


def extract_jsonld(soup: BeautifulSoup):
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "{}")
        except Exception:
            continue
        items = data if isinstance(data, list) else [data]
        for x in items:
            t = (x.get("@type") or x.get("type") or "")
            t = [t] if isinstance(t, str) else t
            t = [s.lower() for s in t]
            if any(tt in ("newsarticle", "article") for tt in t):
                titulo = x.get("headline") or x.get("name")
                body = x.get("articleBody")

                autor = None
                a = x.get("author")
                if isinstance(a, dict):
                    autor = a.get("name")
                elif isinstance(a, list) and a and isinstance(a[0], dict):
                    autor = a[0].get("name")

                # Fechas en orden de preferencia
                fecha = (
                    parse_datetime(x.get("datePublished")) or
                    parse_datetime(x.get("dateCreated")) or
                    parse_datetime(x.get("dateModified"))
                )

                img = None
                imgdata = x.get("image")
                if isinstance(imgdata, str):
                    img = imgdata
                elif isinstance(imgdata, dict):
                    img = imgdata.get("url")
                elif isinstance(imgdata, list) and imgdata:
                    img = imgdata[0].get("url") if isinstance(imgdata[0], dict) else imgdata[0]

                seccion = x.get("articleSection")
                return {
                    "titulo": (titulo or "").strip(),
                    "contenido": (body or "").strip() if body else None,
                    "autor": autor,
                    "fecha_publicacion": fecha,  # datetime aware | None
                    "categoria": seccion,
                    "imagen_url": img,
                }
    return None


def extract_article(url: str) -> dict:
    raw = fetch_html(url)
    html = raw.decode("utf-8", errors="ignore")
    soup = BeautifulSoup(html, "html.parser")
    netloc = urlparse(url).netloc

    # 0) Home: NO extraemos contenido; devolvemos vacío para activar discover en news_service
    if looks_like_homepage(url, soup.title.string if soup.title else None):
        return {}

    # 1) Adaptador por dominio (si existe)
    adapter = get_adapter(url)
    if adapter:
        data = adapter(soup, html, url)
        if data and ((data.get("titulo") or data.get("contenido"))):
            return {
                "titulo": (data.get("titulo") or "").strip(),
                "contenido": (data.get("contenido") or "") .strip(),
                "autor": data.get("autor"),
                "fecha_publicacion": parse_datetime(data.get("fecha_publicacion")),  # normalizado
                "categoria": data.get("categoria"),
                "imagen_url": data.get("imagen_url"),
                "html_base": url,
                "source": netloc,
            }

    # 2) JSON-LD
    jd = extract_jsonld(soup)
    if jd and (jd.get("titulo") or jd.get("contenido")):
        return {
            **jd,
            "titulo": (jd.get("titulo") or "").strip(),
            "contenido": (jd.get("contenido") or "").strip(),
            "html_base": url,
            "source": netloc,
        }

    # 3) OpenGraph + Trafilatura (texto)
    title = pick_meta(soup, "og:title") or (soup.title.string if soup.title else None)
    img = pick_meta(soup, "og:image")
    author = pick_meta(soup, "author")
    # published_time puede venir en varios props
    pub = (
        pick_meta(soup, "article:published_time") or
        pick_meta(soup, "og:article:published_time") or
        pick_meta(soup, "pubdate") or
        pick_meta(soup, "date") or
        pick_meta(soup, "dc.date")
    )
    category = pick_meta(soup, "article:section")

    text = trafilatura.extract(raw, include_comments=False) or ""
    return {
        "titulo": (title or "").strip(),
        "contenido": text.strip(),
        "autor": author,
        "fecha_publicacion": parse_datetime(pub),  # datetime aware | None
        "categoria": category,
        "imagen_url": img,
        "html_base": url,
        "source": netloc,
    }
