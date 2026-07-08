"""Inicializacion perezosa de Firebase Admin + cliente Firestore."""
import os
import certifi

# Forzar que toda conexion SSL (incluida la de google-auth) use el bundle de certifi.
os.environ["SSL_CERT_FILE"] = certifi.where()
os.environ["REQUESTS_CA_BUNDLE"] = certifi.where()
os.environ["GRPC_DEFAULT_SSL_ROOTS_FILE_PATH"] = certifi.where()

import firebase_admin
from firebase_admin import credentials, firestore

from .config import settings

_db = None


def get_db():
    """Devuelve el cliente Firestore, inicializando Firebase solo la primera vez."""
    global _db
    if _db is None:
        if not firebase_admin._apps:
            cred = credentials.Certificate(settings.firebase_cred_path)
            firebase_admin.initialize_app(cred)
        _db = firestore.client()
    return _db
