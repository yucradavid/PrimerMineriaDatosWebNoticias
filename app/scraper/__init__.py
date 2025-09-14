# app/scraper/__init__.py
"""
Inicialización del paquete scraper.

- Expone utilidades compartidas.
- Importa los adaptadores por dominio para registrarlos en el registry.
"""

# Utilidades comunes (si existen)
try:
    from .utils import pick_meta, parse_datetime  # noqa: F401
except Exception:
    pass

# Registro
from .registry import get_adapter  # noqa: F401

# ⚠️ Importa tus adapters para que se registren en ADAPTERS.
# Crea el paquete 'app/scraper/adapters' y coloca tus módulos ahí.
try:
    from .adapters import *  # noqa: F401,F403
except Exception:
    # Si aún no tienes adapters, no es error.
    pass
