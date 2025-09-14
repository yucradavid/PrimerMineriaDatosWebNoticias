# app/firebase_sync.py
import os
import datetime
import hashlib
import mimetypes
from pathlib import Path

from google.cloud import firestore, storage
from google.oauth2 import service_account


# --------------------------
# Credenciales
# --------------------------
def _credentials():
    """
    Resuelve la ruta de GOOGLE_APPLICATION_CREDENTIALS desde .env.
    Si es relativa (./firebase-key.json), la interpreta desde la raíz del proyecto.
    """
    cred_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
    if not cred_path:
        raise FileNotFoundError("La variable de entorno GOOGLE_APPLICATION_CREDENTIALS no está definida.")

    p = Path(cred_path)

    # Si es ruta relativa → resolver contra la raíz del proyecto
    if not p.is_absolute():
        base = Path(__file__).resolve().parents[1]  # carpeta raíz del proyecto (sistemarosa/)
        p = (base / p).resolve()

    if not p.exists():
        raise FileNotFoundError(f"Archivo de credenciales no encontrado: {p}")

    return service_account.Credentials.from_service_account_file(str(p))


# --------------------------
# Clientes Firestore/Storage
# --------------------------
def _client_firestore():
    creds = _credentials()
    return firestore.Client(
        project=os.environ["FIREBASE_PROJECT_ID"],
        credentials=creds
    )


def _client_storage():
    creds = _credentials()
    return storage.Client(
        project=os.environ["FIREBASE_PROJECT_ID"],
        credentials=creds
    )


def _bucket():
    client = _client_storage()
    return client.bucket(os.environ["FIREBASE_BUCKET"])


# --------------------------
# Helpers
# --------------------------
def noticia_doc_id(noticia):
    # Usa el ID entero si lo tienes; si no, hash de la URL
    if getattr(noticia, "id", None) is not None:
        return str(noticia.id)
    h = hashlib.sha1(noticia.url.encode("utf-8")).hexdigest()
    return h


def upload_image_to_storage(local_path, destino_path):
    b = _bucket()
    blob = b.blob(destino_path)
    ctype, _ = mimetypes.guess_type(local_path)
    if ctype is None:
        ctype = "application/octet-stream"
    blob.upload_from_filename(local_path, content_type=ctype)
    # Haz el archivo públicamente legible (o usa URLs firmadas si prefieres)
    blob.make_public()
    return blob.public_url  # p.ej. https://storage.googleapis.com/...


# --------------------------
# Upsert Noticia
# --------------------------
def upsert_noticia_firestore(noticia, imagen_local_path=None):
    """
    Crea/actualiza una noticia en Firestore y opcionalmente sube imagen a Storage.
    """
    db = _client_firestore()
    doc_id = noticia_doc_id(noticia)
    doc_ref = db.collection("noticias").document(doc_id)

    img_url = getattr(noticia, "imagen_url", None)
    if imagen_local_path and os.path.exists(imagen_local_path):
        # sube a storage: images/<doc_id>.<ext>
        ext = os.path.splitext(imagen_local_path)[1] or ".jpg"
        destino = f"images/{doc_id}{ext}"
        img_url = upload_image_to_storage(imagen_local_path, destino)

    payload = {
        "titulo": noticia.titulo,
        "url": noticia.url,
        "source": noticia.source,
        "contenido": (noticia.contenido or "")[:950000],  # evita llegar a 1MiB
        "resumen": getattr(noticia, "resumen", None),
        "imagen_url": img_url,
        "fecha_publicacion": noticia.fecha_publicacion.isoformat()
            if getattr(noticia, "fecha_publicacion", None) else None,
        "created_at": datetime.datetime.utcnow().isoformat() + "Z",
        "updated_at": datetime.datetime.utcnow().isoformat() + "Z",
    }
    # Quita None para evitar ruido
    payload = {k: v for k, v in payload.items() if v is not None}

    # upsert
    doc_ref.set(payload, merge=True)
    return doc_id
