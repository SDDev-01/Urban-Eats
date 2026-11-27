"""Crea la aplicacion FastAPI y registra los modulos (routers) y el manejo de errores."""
from fastapi import FastAPI

from app.core.excepciones import registrar_manejadores
from app.routers import chat, documentos, reportes, rutas, salud, solicitudes

# Sin documentacion interactiva: el servicio solo lo consume Spring Boot.
app = FastAPI(title="Urban Eats – Servicio Python", version="1.0.0",
              docs_url=None, redoc_url=None, openapi_url=None)

registrar_manejadores(app)
app.include_router(salud.router)
app.include_router(solicitudes.router)
app.include_router(documentos.router)
app.include_router(reportes.router)
app.include_router(chat.router)
app.include_router(rutas.router)
