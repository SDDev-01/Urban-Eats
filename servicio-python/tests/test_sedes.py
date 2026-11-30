"""Varias sedes por NIT: numero automatico y reglas para no repetir sedes.

Usan una base SQLite en memoria (no tocan MariaDB): cada prueba arranca con las tablas vacias.
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models.externas  # noqa: F401  (registra usuario y restaurante para las llaves foraneas)
from app.core.database import Base
from app.core.excepciones import ReglaDeNegocio
from app.schemas.solicitud import SolicitudActualizar, SolicitudCrear
from app.services import solicitud_service
from app.utils.validadores import calcular_digito_verificacion

BASE = {
    "codigo_usuario": 20, "nombre_comercial": "Don Pollo", "razon_social": "Don Pollo S.A.S.",
    "tipo_persona": "Juridica", "nit": "900123456", "digito_verificacion": "8", "matricula_mercantil": "1001",
    "tipo_establecimiento": "Cocina oculta", "categoria": "Casera", "telefono": "3205550199",
    "correo": "sedes@urbaneats.test", "direccion": "Cl. 53 # 27-20", "localidad": "Teusaquillo",
    "hora_apertura": "21:00", "hora_cierre": "05:00", "autoriza_datos": True,
}


@pytest.fixture()
def sesion():
    motor = create_engine("sqlite://")
    Base.metadata.create_all(motor)
    with sessionmaker(bind=motor, expire_on_commit=False)() as s:
        yield s


def crear(sesion, **cambios):
    return solicitud_service.crear(sesion, SolicitudCrear(**{**BASE, **cambios}))


def test_las_sedes_de_un_nit_se_numeran_solas(sesion):
    primera = crear(sesion)
    segunda = crear(sesion, matricula_mercantil="1002", direccion="Cra. 15 # 93-40", localidad="Chapinero")
    tercera = crear(sesion, matricula_mercantil="1003", direccion="Av. Boyacá # 64-20", localidad="Engativá")
    assert [primera.numero_sede, segunda.numero_sede, tercera.numero_sede] == [1, 2, 3]


def test_otro_nit_empieza_en_la_sede_1(sesion):
    crear(sesion)
    nit = "800765432"
    otra = crear(sesion, nit=nit, digito_verificacion=str(calcular_digito_verificacion(nit)),
                 razon_social="Otra Empresa S.A.S.", matricula_mercantil="2001")
    assert otra.numero_sede == 1


def test_la_matricula_no_se_repite(sesion):
    crear(sesion)
    with pytest.raises(ReglaDeNegocio, match="matrícula mercantil 1001"):
        crear(sesion, direccion="Cra. 15 # 93-40", localidad="Chapinero")


def test_mismo_nit_con_otra_razon_social_se_rechaza(sesion):
    crear(sesion)
    with pytest.raises(ReglaDeNegocio, match="misma razón social"):
        crear(sesion, razon_social="Otra Cosa S.A.S.", matricula_mercantil="1002", direccion="Cra. 15 # 93-40")


def test_la_razon_social_se_compara_sin_puntos_ni_mayusculas(sesion):
    crear(sesion)
    segunda = crear(sesion, razon_social="DON POLLO SAS", matricula_mercantil="1002", direccion="Cra. 15 # 93-40")
    assert segunda.numero_sede == 2


def test_misma_direccion_del_mismo_nit_se_rechaza(sesion):
    crear(sesion)
    with pytest.raises(ReglaDeNegocio, match="ya tiene una sede"):
        crear(sesion, matricula_mercantil="1002", direccion="cl 53 #27-20")


def test_aviso_cuando_otra_sede_esta_en_la_misma_localidad(sesion):
    primera = crear(sesion)
    segunda = crear(sesion, matricula_mercantil="1002", direccion="Cl. 45 # 20-10")  # tambien en Teusaquillo
    sedes, aviso = solicitud_service.otras_sedes(sesion, segunda)
    assert [s.codigo_solicitud for s in sedes] == [primera.codigo_solicitud]
    assert aviso and "Teusaquillo" in aviso


def test_sin_aviso_si_las_sedes_estan_en_localidades_distintas(sesion):
    crear(sesion)
    segunda = crear(sesion, matricula_mercantil="1002", direccion="Cra. 15 # 93-40", localidad="Chapinero")
    sedes, aviso = solicitud_service.otras_sedes(sesion, segunda)
    assert len(sedes) == 1 and aviso is None


def test_una_sola_sede_no_tiene_otras(sesion):
    unica = crear(sesion)
    assert solicitud_service.otras_sedes(sesion, unica) == ([], None)


def test_corregir_datos_conserva_el_numero_de_sede(sesion):
    crear(sesion)
    segunda = crear(sesion, matricula_mercantil="1002", direccion="Cra. 15 # 93-40", enviar=False)
    datos = {k: v for k, v in BASE.items() if k not in ("codigo_usuario", "autoriza_datos")}
    corregida = solicitud_service.actualizar(
        sesion, segunda.codigo_solicitud,
        SolicitudActualizar(**{**datos, "matricula_mercantil": "1002", "direccion": "Cra. 15 # 93-50",
                               "enviar": False}), 20)
    assert corregida.numero_sede == 2 and corregida.direccion == "Cra. 15 # 93-50"


def test_cambiar_de_nit_le_da_el_numero_del_nit_nuevo(sesion):
    crear(sesion)
    borrador = crear(sesion, matricula_mercantil="1002", direccion="Cra. 15 # 93-40", enviar=False)
    nit = "800765432"
    datos = {k: v for k, v in BASE.items() if k not in ("codigo_usuario", "autoriza_datos")}
    movida = solicitud_service.actualizar(
        sesion, borrador.codigo_solicitud,
        SolicitudActualizar(**{**datos, "nit": nit, "digito_verificacion": str(calcular_digito_verificacion(nit)),
                               "razon_social": "Otra Empresa S.A.S.", "matricula_mercantil": "1002",
                               "direccion": "Cra. 15 # 93-40", "enviar": False}), 20)
    assert movida.numero_sede == 1


def test_nombre_de_la_cocina_segun_la_sede(sesion):
    primera = crear(sesion)
    segunda = crear(sesion, matricula_mercantil="1002", direccion="Cra. 15 # 93-40")
    tercera = crear(sesion, matricula_mercantil="1003", direccion="Cl. 80 # 30-10")
    assert solicitud_service._nombre_cocina(primera) == "Don Pollo"
    assert solicitud_service._nombre_cocina(segunda) == "Don Pollo – Sede 2"
    assert solicitud_service._nombre_cocina(tercera) == "Don Pollo – Sede 3"


def test_la_sede_no_se_puede_elegir_a_mano(sesion):
    """Aunque alguien mande un numero de sede, el sistema pone el suyo."""
    crear(sesion)
    segunda = crear(sesion, matricula_mercantil="1002", direccion="Cra. 15 # 93-40", numero_sede=7)
    assert segunda.numero_sede == 2


def test_corregir_sin_mapa_conserva_la_ubicacion_que_ya_tenia(sesion):
    """El formulario ya no tiene mapa: si no llega ubicacion, no se borra la anterior."""
    borrador = crear(sesion, latitud="4.6400000", longitud="-74.0800000", enviar=False)
    datos = {k: v for k, v in BASE.items() if k not in ("codigo_usuario", "autoriza_datos")}
    corregida = solicitud_service.actualizar(
        sesion, borrador.codigo_solicitud, SolicitudActualizar(**{**datos, "enviar": False}), 20)
    assert corregida.latitud is not None and corregida.longitud is not None
