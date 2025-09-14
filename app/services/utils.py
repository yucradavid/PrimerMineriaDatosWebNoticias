import hashlib, urllib.parse, requests
from bs4 import BeautifulSoup
import trafilatura

def normalizar_url(raw: str) -> str:
    u = urllib.parse.urlsplit(raw)
    q = urllib.parse.parse_qsl(u.query, keep_blank_values=False)
    q = [(k, v) for (k, v) in q if not k.lower().startswith("utm_")]
    q.sort()
    return urllib.parse.urlunsplit((u.scheme, u.netloc, u.path, urllib.parse.urlencode(q), ""))

def extraer_articulo(url: str) -> str:
    html = requests.get(url, timeout=25).text
    texto = trafilatura.extract(html, include_comments=False, include_tables=False)
    if not texto:
        texto = BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
    return texto or ""

def hash_contenido(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()
