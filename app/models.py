# app/models.py
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy import String, Text, DateTime, Integer, ForeignKey, Index, Boolean, Float, text
from datetime import datetime, timezone

# ── Longitudes pensadas para MySQL (utf8mb4) ───────────────────────────────────
LEN_URL = 500          # URL larga pero razonable para UNIQUE en MySQL 8+
LEN_SOURCE = 191       # 191 evita problemas en índices antiguos
LEN_AUTHOR = 191
LEN_CATEGORY = 191
LEN_IMG_PATH = 500
LEN_IMG_URL = 500
LEN_HASH = 64          # sha256 hex
LEN_CAMPO = 64
# ───────────────────────────────────────────────────────────────────────────────


class Base(DeclarativeBase):
    pass


class Noticia(Base):
    __tablename__ = "noticias"

    id: Mapped[int] = mapped_column(primary_key=True)

    # Clave única por URL (en MySQL VARCHAR requiere length)
    url: Mapped[str] = mapped_column(String(LEN_URL), unique=True, nullable=False)

    # Dominio/fuente (ej. "elcomercio.pe")
    source: Mapped[str | None] = mapped_column(String(LEN_SOURCE))

    # Contenido
    titulo: Mapped[str | None] = mapped_column(Text)
    contenido: Mapped[str | None] = mapped_column(Text)

    # Metadatos
    autor: Mapped[str | None] = mapped_column(String(LEN_AUTHOR))
    fecha_publicacion: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    categoria: Mapped[str | None] = mapped_column(String(LEN_CATEGORY))

    # Imágenes
    imagen_local: Mapped[str | None] = mapped_column(String(LEN_IMG_PATH))
    imagen_url: Mapped[str | None] = mapped_column(String(LEN_IMG_URL))

    # Dedupe por contenido
    content_hash: Mapped[str | None] = mapped_column(String(LEN_HASH))

    # Primicias (por fuente y global)
    is_primicia: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # Tiempos de observación/cambios
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    last_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    update_count: Mapped[int] = mapped_column(Integer, default=0)

    cambios: Mapped[list["CambioNoticia"]] = relationship(
        back_populates="noticia", cascade="all, delete-orphan"
    )

    # Relación many-to-many con ubicaciones
    ubicaciones: Mapped[list["Ubicacion"]] = relationship(
        secondary="noticia_ubicacion",
        back_populates="noticias",
        lazy="joined",
    )


# Índices útiles
Index("idx_noticias_hash", Noticia.content_hash)
Index("idx_noticias_pub", Noticia.fecha_publicacion)


class CambioNoticia(Base):
    __tablename__ = "cambios_noticia"

    id: Mapped[int] = mapped_column(primary_key=True)
    noticia_id: Mapped[int] = mapped_column(
        ForeignKey("noticias.id", ondelete="CASCADE"), nullable=False
    )

    campo: Mapped[str] = mapped_column(String(LEN_CAMPO), nullable=False)
    valor_anterior: Mapped[str | None] = mapped_column(Text)
    valor_nuevo: Mapped[str | None] = mapped_column(Text)

    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    noticia: Mapped["Noticia"] = relationship(back_populates="cambios")


# ── Ubicaciones ────────────────────────────────────────────────────────────────
class Ubicacion(Base):
    __tablename__ = "ubicaciones"
    id: Mapped[int] = mapped_column(primary_key=True)
    country_code: Mapped[str | None] = mapped_column(String(2))
    region: Mapped[str | None] = mapped_column(String(191))
    provincia: Mapped[str | None] = mapped_column(String(191))
    ciudad: Mapped[str | None] = mapped_column(String(191))
    slug: Mapped[str | None] = mapped_column(String(255), unique=True, index=True)
    lat: Mapped[float | None] = mapped_column(Float)
    lon: Mapped[float | None] = mapped_column(Float)

    noticias: Mapped[list["Noticia"]] = relationship(
        secondary="noticia_ubicacion",
        back_populates="ubicaciones",
    )

Index("idx_ubic_region", Ubicacion.country_code, Ubicacion.region, Ubicacion.provincia, Ubicacion.ciudad)


class NoticiaUbicacion(Base):
    __tablename__ = "noticia_ubicacion"
    noticia_id: Mapped[int] = mapped_column(
        ForeignKey("noticias.id", ondelete="CASCADE"), primary_key=True
    )
    ubicacion_id: Mapped[int] = mapped_column(
        ForeignKey("ubicaciones.id", ondelete="CASCADE"), primary_key=True
    )


class Fuente(Base):
    __tablename__ = "fuentes"

    id: Mapped[int] = mapped_column(primary_key=True)
    url: Mapped[str] = mapped_column(String(LEN_URL), unique=True, nullable=False)
    activo: Mapped[int] = mapped_column(Integer, default=1)
    last_scraped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


def ensure_schema(engine):
    """
    Crea tablas si no existen y aplica pequeños 'parches' de esquema
    (añadir columna is_primicia e índices) para MySQL/SQLite.
    """
    # 1) Crear todo lo que falte
    Base.metadata.create_all(bind=engine)

    # 2) Parches defensivos por dialecto
    dialect = (engine.dialect.name or "").lower()
    with engine.begin() as conn:
        if dialect == "mysql":
            # Añadir columna is_primicia si falta
            exists = conn.execute(text("""
                SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME='noticias' AND COLUMN_NAME='is_primicia'
            """)).scalar()
            if not exists:
                conn.execute(text("ALTER TABLE noticias ADD COLUMN is_primicia TINYINT(1) NOT NULL DEFAULT 0"))

            # Índice por fecha_publicacion (por si el Index ORM no se aplicó)
            idx = conn.execute(text("""
                SELECT COUNT(*) FROM INFORMATION_SCHEMA.STATISTICS
                WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME='noticias' AND INDEX_NAME='idx_noticias_pub'
            """)).scalar()
            if not idx:
                conn.execute(text("CREATE INDEX idx_noticias_pub ON noticias (fecha_publicacion)"))

            # Índice compuesto en ubicaciones (refuerzo)
            idx2 = conn.execute(text("""
                SELECT COUNT(*) FROM INFORMATION_SCHEMA.STATISTICS
                WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME='ubicaciones' AND INDEX_NAME='idx_ubic_region'
            """)).scalar()
            if not idx2:
                conn.execute(text("""
                    CREATE INDEX idx_ubic_region ON ubicaciones (country_code, region, provincia, ciudad)
                """))

        elif dialect == "sqlite":
            # Añadir columna is_primicia si falta
            cols = conn.execute(text("PRAGMA table_info('noticias')")).fetchall()
            names = {c[1] for c in cols}  # (cid, name, type, notnull, dflt_value, pk)
            if "is_primicia" not in names:
                conn.execute(text("ALTER TABLE noticias ADD COLUMN is_primicia INTEGER NOT NULL DEFAULT 0"))

            # Índices
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_noticias_pub ON noticias (fecha_publicacion)"))
            conn.execute(text("""
                CREATE INDEX IF NOT EXISTS idx_ubic_region
                ON ubicaciones (country_code, region, provincia, ciudad)
            """))
