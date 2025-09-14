# app/config.py
import os
from dotenv import load_dotenv
load_dotenv()

def _env_bool(key: str, default: str = "false") -> bool:
    return (os.getenv(key, default) or "").strip().lower() in ("1","true","t","yes","y","on")

class Config:
    # Base de datos
    DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///noticias.db")

    # Scraper
    SCRAPER_USER_AGENT = os.getenv("SCRAPER_USER_AGENT", "NoticiasScraper/1.0")
    SCRAPER_TIMEOUT_SECONDS = int(os.getenv("SCRAPER_TIMEOUT_SECONDS", "20"))

    # Descubrimiento desde portada/RSS
    DISCOVERY_HOME_LIMIT = int(os.getenv("DISCOVERY_HOME_LIMIT", "15"))
    DISCOVERY_RSS_LIMIT  = int(os.getenv("DISCOVERY_RSS_LIMIT", "15"))

    # Tope por fuente (0 = sin límite)
    MAX_NEWS_PER_SOURCE = int(os.getenv("MAX_NEWS_PER_SOURCE", "0"))

    # Scheduler
    SCHEDULER_ENABLED        = _env_bool("SCHEDULER_ENABLED", "true")
    SCRAPE_INTERVAL_MINUTES  = int(os.getenv("SCRAPE_INTERVAL_MINUTES", "15"))

    # Imágenes
    IMAGE_FOLDER = os.path.abspath(os.getenv("IMAGE_FOLDER", "imagenes_noticias"))

    # Debug de geolocalización por URL/TEXTO (para ver [loc] en consola)
    DEBUG_LOCATION = _env_bool("DEBUG_LOCATION", "true")
