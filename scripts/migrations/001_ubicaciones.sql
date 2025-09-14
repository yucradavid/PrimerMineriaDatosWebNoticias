CREATE TABLE IF NOT EXISTS ubicaciones (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  country_code TEXT,
  region TEXT,
  provincia TEXT,
  ciudad TEXT,
  slug TEXT UNIQUE,
  lat REAL,
  lon REAL
);

CREATE TABLE IF NOT EXISTS noticia_ubicacion (
  noticia_id INTEGER NOT NULL,
  ubicacion_id INTEGER NOT NULL,
  PRIMARY KEY (noticia_id, ubicacion_id),
  FOREIGN KEY(noticia_id) REFERENCES noticias(id) ON DELETE CASCADE,
  FOREIGN KEY(ubicacion_id) REFERENCES ubicaciones(id) ON DELETE CASCADE
);

ALTER TABLE noticias ADD COLUMN is_primicia INTEGER DEFAULT 0;

CREATE INDEX IF NOT EXISTS idx_ubicaciones_slug ON ubicaciones(slug);
CREATE INDEX IF NOT EXISTS idx_ubicaciones_region ON ubicaciones(country_code, region, provincia, ciudad);
CREATE INDEX IF NOT EXISTS idx_noticias_published ON noticias(published_at DESC);
