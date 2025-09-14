# app/backup.py
from sqlalchemy import create_engine, MetaData
from sqlalchemy.orm import sessionmaker
import shutil
import os

from .config import Config

def backup_to_sqlite():
    # Base principal (MySQL)
    mysql_engine = create_engine(Config.DATABASE_URL)

    # Ruta de backup SQLite
    sqlite_path = os.path.join(os.getcwd(), "noticias_backup.db")
    sqlite_engine = create_engine(f"sqlite:///{sqlite_path}")

    # Copiar esquema
    meta = MetaData()
    meta.reflect(bind=mysql_engine)
    meta.create_all(bind=sqlite_engine)

    # Copiar datos
    mysql_sess = sessionmaker(bind=mysql_engine)()
    sqlite_sess = sessionmaker(bind=sqlite_engine)()

    for table in meta.sorted_tables:
        rows = list(mysql_sess.execute(table.select()))
        if rows:
            sqlite_sess.execute(table.insert(), [dict(r) for r in rows])
    sqlite_sess.commit()
    mysql_sess.close()
    sqlite_sess.close()

    print(f"✅ Backup creado en {sqlite_path}")
