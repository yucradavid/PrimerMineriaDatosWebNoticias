# app/scheduler.py
from apscheduler.schedulers.background import BackgroundScheduler
from flask import current_app
from datetime import datetime, timezone, timedelta
from sqlalchemy import func

from .db import SessionLocal
from .services.news_service import scrape_all_sources  # si tu módulo real es noticias_service, ajusta este import
from .models import Noticia, Fuente

_scheduler = None

def _recalcular_primicias(session, horas=24, top_n=3):
    """Marca primicias por fuente (top N últimas X horas) + heurística por keywords."""
    limite = datetime.now(timezone.utc) - timedelta(hours=horas)

    # reset
    session.query(Noticia).update({Noticia.is_primicia: False})
    session.flush()

    # por fuente
    fuentes = session.query(Fuente).all()
    for f in fuentes:
        dominio = (f.url or "").split("//")[-1].replace("www.", "")
        top = (session.query(Noticia)
               .filter(Noticia.source == dominio, Noticia.fecha_publicacion >= limite)
               .order_by(Noticia.fecha_publicacion.desc().nullslast(), Noticia.id.desc())
               .limit(top_n)
               .all())
        for n in top:
            n.is_primicia = True

    # keywords
    KW = ("exclusivo", "urgente", "en vivo", "último", "última hora", "primicia")
    for kw in KW:
        q = session.query(Noticia).filter(func.lower(Noticia.titulo).like(f"%{kw}%"))
        for n in q:
            n.is_primicia = True

    session.commit()


def _job():
    # Lee configuración en cada tick por si cambian .env y reinicias app
    user_agent = current_app.config.get("SCRAPER_USER_AGENT")
    with SessionLocal() as db:
        # 1) Scrapeo
        scrape_all_sources(db, user_agent=user_agent, discover=True)
        # 2) Recalcular primicias
        try:
            horas = int(current_app.config.get("PRIMICIAS_HORAS", 24))
            top_n = int(current_app.config.get("PRIMICIAS_TOP_N", 3))
        except Exception:
            horas, top_n = 24, 3
        _recalcular_primicias(db, horas=horas, top_n=top_n)


def maybe_start_scheduler(app):
    global _scheduler
    if _scheduler:
        return
    if not app.config.get("SCHEDULER_ENABLED", True):
        app.logger.info("Scheduler deshabilitado por configuración.")
        return
    minutes = int(app.config.get("SCRAPE_INTERVAL_MINUTES", 15))
    _scheduler = BackgroundScheduler()
    _scheduler.add_job(_job, "interval", minutes=minutes, id="scraper")
    _scheduler.start()
    app.logger.info(f"Scheduler iniciado: cada {minutes} min")
