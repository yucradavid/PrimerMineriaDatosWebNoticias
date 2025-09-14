from bs4 import BeautifulSoup
from ..utils import pick_meta, parse_datetime

def extract_larepublica(soup: BeautifulSoup, html: str, url: str):
    # Intenta JSON-LD primero
    ld = soup.find_all("script", type="application/ld+json")
    if ld:
        import json
        for tag in ld:
            try:
                data = json.loads(tag.string or "{}")
                if isinstance(data, dict):
                    items = [data]
                else:
                    items = data
                for x in items if isinstance(items, list) else [items]:
                    t = (x.get("@type") or x.get("type") or "").lower()
                    if "newsarticle" in t or "article" in t:
                        titulo = x.get("headline") or x.get("name")
                        autor = None
                        a = x.get("author")
                        if isinstance(a, dict): autor = a.get("name")
                        elif isinstance(a, list) and a and isinstance(a[0], dict): autor = a[0].get("name")
                        fecha = parse_datetime(x.get("datePublished") or x.get("dateCreated"))
                        img = None
                        imgdata = x.get("image")
                        if isinstance(imgdata, str): img = imgdata
                        elif isinstance(imgdata, dict): img = imgdata.get("url")
                        elif isinstance(imgdata, list) and imgdata: 
                            if isinstance(imgdata[0], dict): img = imgdata[0].get("url")
                            else: img = imgdata[0]
                        body = x.get("articleBody")
                        seccion = x.get("articleSection")
                        return {
                            "titulo": (titulo or "").strip(),
                            "contenido": (body or "").strip(),
                            "autor": autor,
                            "fecha_publicacion": fecha,
                            "categoria": seccion,
                            "imagen_url": img,
                            "html_base": url,
                            "source": "larepublica.pe",
                        }
            except Exception:
                pass
    # Fallback por selectores típicos de artículo en La República
    art = soup.find("article")
    if art:
        titulo = (art.find("h1") or {}).get_text(strip=True) if art.find("h1") else None
        body_el = art.find(attrs={"class": lambda v: v and "article-body" in v}) or art
        paras = [p.get_text(" ", strip=True) for p in body_el.find_all("p")]
        contenido = "\n".join([p for p in paras if p])
        img = pick_meta(soup, "og:image")
        autor = pick_meta(soup, "author")
        fecha = parse_datetime(pick_meta(soup, "article:published_time"))
        seccion = pick_meta(soup, "article:section")
        return {
            "titulo": (titulo or "").strip(),
            "contenido": (contenido or "").strip(),
            "autor": autor,
            "fecha_publicacion": fecha,
            "categoria": seccion,
            "imagen_url": img,
            "html_base": url,
            "source": "larepublica.pe",
        }
    return None
