# app/scraper/adapters/primicias.py
from bs4 import BeautifulSoup
from datetime import datetime
from ..registry import register

@register("primicias.ec")
def primicias_adapter(soup: BeautifulSoup, html: str, url: str) -> dict:
    # Ajusta selectores a la estructura real del medio
    titulo = (soup.select_one("h1") or soup.select_one("meta[property='og:title']"))
    titulo = (titulo.get_text(strip=True) if titulo and titulo.name != "meta" else (titulo.get("content") if titulo else None))

    cuerpo = soup.select_one("article") or soup.select_one("[role='main']")
    contenido = (cuerpo.get_text(" ", strip=True) if cuerpo else None)

    autor = None
    a = soup.select_one("[rel='author'], .author, .byline, meta[name='author']")
    if a:
        autor = a.get("content") if a.name == "meta" else a.get_text(strip=True)

    fecha = None
    f = soup.select_one("time[datetime], meta[property='article:published_time']")
    if f:
        fecha = f.get("datetime") or f.get("content")

    categoria = None
    cat = soup.select_one("meta[property='article:section']")
    if cat and cat.get("content"):
        categoria = cat.get("content").strip()

    imagen = None
    og = soup.select_one("meta[property='og:image']")
    if og and og.get("content"):
        imagen = og.get("content").strip()

    return {
        "titulo": titulo,
        "contenido": contenido,
        "autor": autor,
        "fecha_publicacion": fecha,  # let parse_datetime handle format
        "categoria": categoria,
        "imagen_url": imagen,
    }
