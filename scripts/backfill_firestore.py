# app/scripts/backfill_firestore.py
import os
import sys
import importlib

# 1) Asegura imports relativos al proyecto
sys.path.append(os.path.dirname(os.path.dirname(__file__)))

# 2) Carga .env (si lo tienes)
try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

# 3) Desactiva el scheduler para este script
os.environ["SCHEDULER_ENABLED"] = "false"

# 4) Importa fábrica Flask y módulos del proyecto
from app import create_app
db = importlib.import_module("app.db")  # <- módulo, no la variable
from app.models import Noticia
from app.firebase_sync import upsert_noticia_firestore


def main():
    # 5) Crea la app e inicializa DB dentro del factory (app/__init__.py ya llama db.init_db)
    flask_app = create_app()

    with flask_app.app_context():
        # 6) Usa SessionLocal desde el módulo db (ya inicializado por create_app)
        SessionLocal = db.SessionLocal
        if SessionLocal is None:
            raise RuntimeError("SessionLocal no está inicializado. Revisa init_db en app/__init__.py")

        # (Opcional) Validación de variables Firebase
        required_envs = ["FIREBASE_PROJECT_ID", "FIREBASE_BUCKET", "GOOGLE_APPLICATION_CREDENTIALS"]
        missing = [k for k in required_envs if not os.getenv(k)]
        if missing:
            print(f"[WARN] Faltan variables de entorno: {', '.join(missing)}")

        total = 0
        with SessionLocal() as s:
            for n in s.query(Noticia).order_by(Noticia.id.asc()).all():
                imagen_local = getattr(n, "imagen_local", None)  # ← corregido (imagen_path → imagen_local)
                try:
                    upsert_noticia_firestore(n, imagen_local_path=imagen_local)
                    total += 1
                    print(f"[OK] Subida noticia {n.id}: {str(n.titulo or '')[:80]}")
                except Exception as e:
                    print(f"[ERR] No se subió noticia {getattr(n, 'id', '??')}: {e}")

        print(f"\n¡Listo! Noticias subidas: {total}")


if __name__ == "__main__":
    main()
