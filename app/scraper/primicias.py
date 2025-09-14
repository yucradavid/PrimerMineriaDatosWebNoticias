# app/scraper/primicias.py
from bs4 import BeautifulSoup
import requests, urllib.parse


def scrape_list(url):
    html = requests.get(url, timeout=20).text
    soup = BeautifulSoup(html, "html.parser")
    anchors = []
    # portada principal (“hero”)
    anchors += [a for a in soup.select("article.hero a[href]")]
    # grillas y listados
    anchors += [a for a in soup.select("section.lista article a[href], .grid .card a[href], article.post a[href]")]

    items, seen = [], set()
    for a in anchors:
        link = urllib.parse.urljoin(url, a.get("href", ""))
        if not link or link in seen:
            continue
        seen.add(link)
        title_el = a if a.get_text(strip=True) else soup.select_one("h2, h3")
        titulo = (title_el.get_text(strip=True) if title_el else "").strip()
        items.append({"url": link, "titulo": titulo, "source": "Primicias"})
    return items
