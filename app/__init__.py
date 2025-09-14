# app/__init__.py
from flask import Flask
import os

from .config import Config
from . import db
from .models import ensure_schema
from .routes import bp as api_bp
# Usa SÓLO el blueprint web que contiene los filtros/facetas:
from .web.routes import bp as web_bp
from .scheduler import maybe_start_scheduler


def _as_bool(val, default=True):
    """
    Convierte valores tipo string/bool/int a booleano.
    Acepta: true/false, 1/0, yes/no, on/off.
    """
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    s = str(val).strip().lower()
    if s in ("1", "true", "yes", "y", "on"):
        return True
    if s in ("0", "false", "no", "n", "off"):
        return False
    return default


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    # --- DB + esquema ---
    db.init_db(app)              # prepara engine y SessionLocal
    ensure_schema(db.engine)     # crea tablas y aplica parches (is_primicia/índices)

    # --- Carpeta de imágenes ---
    img_folder = app.config.get("IMAGE_FOLDER")
    if not img_folder:
        # Fallback si no está definida en Config
        img_folder = os.path.join(app.instance_path, "images")
        app.config["IMAGE_FOLDER"] = img_folder
    os.makedirs(img_folder, exist_ok=True)

    # --- Blueprints (API + Web) ---
    app.register_blueprint(api_bp, url_prefix="/api")
    app.register_blueprint(web_bp)

    # --- Scheduler (opcional) ---
    # Soporta desactivar con env SCHEDULER_ENABLED="false" / "0"
    sched_enabled = _as_bool(app.config.get("SCHEDULER_ENABLED", True), True)
    if sched_enabled:
        # Asegura contexto de app para leer config dentro del job
        with app.app_context():
            maybe_start_scheduler(app)

    # --- Healthcheck simple ---
    @app.get("/health")
    def health():
        return {"status": "ok"}

    return app
