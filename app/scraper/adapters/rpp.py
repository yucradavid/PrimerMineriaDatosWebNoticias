from bs4 import BeautifulSoup
from ..utils import pick_meta, parse_datetime

def extract_rpp(soup: BeautifulSoup, html: str, url: str):
    # Muchos artículos de RPP traen buen OpenGraph/JSON-LD
    titulo = pick_meta(soup, "og:title") or (soup.title.string if soup.title else None)
    img = pick_meta(soup, "og:image")
    autor = soup.find("meta", attrs={"name": "author"})
    autor = autor.get("content") if autor else None
    fecha = parse_datetime(pick_meta(soup, "article:published_time"))
    seccion = pick_meta(soup, "article:section")

    # Cuerpo (si hay article)
    art = soup.find("article")
    if art:
        paras = [p.get_text(" ", strip=True) for p in art.find_all("p")]
        contenido = "\n".join([p for p in paras if p])
    else:
        contenido = None

    return {
        "titulo": (titulo or "").strip(),
        "contenido": (contenido or "").strip() if contenido else None,
        "autor": autor,
        "fecha_publicacion": fecha,
        "categoria": seccion,
        "imagen_url": img,
        "html_base": url,
        "source": "rpp.pe",
    }
