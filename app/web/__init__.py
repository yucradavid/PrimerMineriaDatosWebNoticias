# app/web/__init__.py
from flask import Blueprint

# El Blueprint "web" usa las plantillas y estáticos del proyecto (carpetas en app/templates y app/static)
bp = Blueprint(
    "web",
    __name__,
    template_folder="../templates",
    static_folder="../static",
)

# Registra las rutas del paquete
from . import routes  # noqa: E402,F401
