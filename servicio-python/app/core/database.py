"""Conexion a la base de datos MySQL/MariaDB que comparte con Spring Boot."""
from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import configuracion

# pool_pre_ping revisa que la conexion siga viva antes de usarla (MariaDB cierra
# las conexiones inactivas despues de un tiempo).
motor = create_engine(configuracion.db_url, pool_pre_ping=True)
SesionLocal = sessionmaker(bind=motor, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    """Clase base de los modelos (tablas) propios del servicio Python."""


def obtener_sesion():
    """Dependencia de FastAPI: abre una sesion por peticion y siempre la cierra."""
    sesion = SesionLocal()
    try:
        yield sesion
    finally:
        sesion.close()


# Cambios de esquema despues de crear las tablas. create_all() no modifica tablas que
# ya existen, asi que se aplican aqui. Todos usan IF [NOT] EXISTS (MariaDB 10.4+), asi
# que se pueden ejecutar en cada arranque sin cambiar nada si ya estan hechos.
COLUMNAS_NUEVAS = [
    "ALTER TABLE ruta_envio ADD COLUMN IF NOT EXISTS PasosJson TEXT NULL",
    # Varias sedes por NIT: el numero de sede lo asigna el sistema (Sede 1, 2, 3...).
    # Las solicitudes que ya existian quedan como Sede 1 (antes el NIT era unico).
    "ALTER TABLE solicitud_restaurante ADD COLUMN IF NOT EXISTS NumeroSede INT NOT NULL DEFAULT 1 AFTER DigitoVerificacion",
    # Limpieza: una version de prueba de esta funcion creo NombreSede, que ya no se usa.
    "ALTER TABLE solicitud_restaurante DROP COLUMN IF EXISTS NombreSede",
    # Primero el indice nuevo (NIT + sede) y despues se quita el que exigia un NIT unico,
    # para que la tabla nunca quede sin control de duplicados.
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_solicitud_nit_sede ON solicitud_restaurante (Nit, NumeroSede)",
    "DROP INDEX IF EXISTS Nit ON solicitud_restaurante",
]


def agregar_columnas_nuevas() -> None:
    with motor.begin() as conexion:
        for sql in COLUMNAS_NUEVAS:
            conexion.execute(text(sql))


def probar_conexion() -> str:
    """Devuelve la version del servidor de base de datos; lanza excepcion si no conecta."""
    with motor.connect() as conexion:
        return conexion.execute(text("SELECT VERSION()")).scalar_one()
