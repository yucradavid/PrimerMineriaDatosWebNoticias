# app/db.py
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

engine = None
SessionLocal = None

def init_db(app):
    global engine, SessionLocal
    engine = create_engine(app.config["DATABASE_URL"], future=True)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
