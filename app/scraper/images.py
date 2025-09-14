# app/scraper/images.py
import os
import hashlib
import mimetypes
import requests
from urllib.parse import urljoin
from flask import current_app

def sha256(txt: str) -> str:
    return hashlib.sha256((txt or "").encode("utf-8")).hexdigest()

def download_image(img_url: str, base_url: str | None = None) -> tuple[str | None, str | None]:
    """
    Descarga imagen y la guarda en IMAGE_FOLDER.
    Retorna (ruta_local, url_resuelta). Si falla, (None, None).
    """
    if not img_url:
        return None, None

    try:
        url = urljoin(base_url, img_url) if base_url else img_url
        timeout = int(current_app.config["SCRAPER_TIMEOUT_SECONDS"])
        headers = {"User-Agent": current_app.config["SCRAPER_USER_AGENT"]}

        r = requests.get(url, timeout=timeout, stream=True, headers=headers)
        r.raise_for_status()
        ctype = r.headers.get("Content-Type", "").split(";")[0]
        ext = mimetypes.guess_extension(ctype) or ".jpg"

        folder = current_app.config["IMAGE_FOLDER"]
        os.makedirs(folder, exist_ok=True)

        fname = sha256(url) + ext
        fpath = os.path.join(folder, fname)

        with open(fpath, "wb") as f:
            for chunk in r.itercontent(8192):
                f.write(chunk)
        return fpath, url
    except Exception:
        return None, None
