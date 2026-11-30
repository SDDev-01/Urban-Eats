"""Logica de negocio de las solicitudes de vinculacion de cocinas (CRUD + reglas).

Flujo:
  Borrador -> Enviada -> En revision -> Aprobada  (se crea la cocina en `restaurante`)
                                     -> Requiere ajustes -> (la cocina corrige) -> Enviada
                                     -> Rechazada
Regla de realismo: no se aprueba ninguna cocina sin sus documentos vigentes
(RUT, Camara de Comercio reciente, concepto sanitario favorable, manipuladores
con curso de 10 horas o mas y certificado medico) - Resolucion 2674 de 2013.
"""
import unicodedata
from datetime import date, timedelta

from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.excepciones import RecursoNoEncontrado, ReglaDeNegocio, TransicionNoPermitida
from app.models import solicitud as m
from app.models.solicitud import DocumentoSolicitud, HistorialSolicitud, SolicitudRestaurante
from app.schemas.solicitud import (CambioEstado, Cumplimiento, ItemCumplimiento, SolicitudActualizar,
                                   SolicitudCrear)

CODIGO_CIUDAD_BOGOTA = 1
DIAS_VIGENCIA_CAMARA = 30        # politica de la plataforma: certificado reciente
DIAS_VIGENCIA_ANUAL = 365        # curso de manipulacion y certificado medico
HORAS_MINIMAS_MANIPULACION = 10

# Desde cada estado, a cuales puede pasar el tecnico.
TRANSICIONES_TECNICO = {
    m.ENVIADA: {m.EN_REVISION, m.REQUIERE_AJUSTES, m.APROBADA, m.RECHAZADA},
    m.EN_REVISION: {m.REQUIERE_AJUSTES, m.APROBADA, m.RECHAZADA},
}
# Estados en los que el solicitante todavia puede editar sus datos.
EDITABLES = {m.BORRADOR, m.REQUIERE_AJUSTES}
# Estados en los que se puede borrar la solicitud.
ELIMINABLES = {m.BORRADOR, m.RECHAZADA}

ORDENES = {
    "fecha_desc": SolicitudRestaurante.fecha_creacion.desc(),
    "fecha_asc": SolicitudRestaurante.fecha_creacion.asc(),
    "nombre_asc": SolicitudRestaurante.nombre_comercial.asc(),
    "nombre_desc": SolicitudRestaurante.nombre_comercial.desc(),
    "estado_asc": SolicitudRestaurante.estado.asc(),
}


# ============================== CRUD ==============================

def crear(sesion: Session, datos: SolicitudCrear, es_demo: bool = False) -> SolicitudRestaurante:
    """Create: registra una solicitud nueva (Enviada o Borrador).

    Cada solicitud es una sede. Si el NIT ya tiene sedes, la nueva recibe el siguiente
    numero (Sede 2, 3...). El numero lo pone el sistema, no el usuario.
    """
    numero_sede = _validar_sede(sesion, datos)

    campos = datos.model_dump(exclude={"enviar"})
    solicitud = SolicitudRestaurante(**campos, numero_sede=numero_sede,
                                     estado=m.ENVIADA if datos.enviar else m.BORRADOR, es_demo=es_demo)
    sesion.add(solicitud)
    try:
        sesion.flush()  # aqui la base asigna el codigo; el indice (NIT, sede) evita sedes repetidas
    except IntegrityError:
        sesion.rollback()
        raise ReglaDeNegocio(f"Otra sede del NIT {datos.nit} se registró al mismo tiempo. Intenta de nuevo.")
    comentario = "Solicitud creada" if numero_sede == 1 else f"Solicitud creada (sede {numero_sede} del NIT {datos.nit})"
    _registrar_historial(sesion, solicitud, None, solicitud.estado, datos.codigo_usuario, comentario)
    sesion.commit()
    return solicitud


def listar(sesion: Session, estado: str | None = None, localidad: str | None = None,
           tipo: str | None = None, texto: str | None = None, codigo_usuario: int | None = None,
           orden: str = "fecha_desc", pagina: int = 1, tamano: int = 20,
           incluir_borradores: bool = True) -> tuple[int, list[SolicitudRestaurante]]:
    """Read (lista): filtros combinables, ordenamiento y paginacion.

    El panel del tecnico pide incluir_borradores=False: un borrador todavia no se ha enviado.
    """
    consulta = select(SolicitudRestaurante)
    if not incluir_borradores:
        consulta = consulta.where(SolicitudRestaurante.estado != m.BORRADOR)
    if estado:
        consulta = consulta.where(SolicitudRestaurante.estado == estado)
    if localidad:
        consulta = consulta.where(SolicitudRestaurante.localidad == localidad)
    if tipo:
        consulta = consulta.where(SolicitudRestaurante.tipo_establecimiento == tipo)
    if codigo_usuario:
        consulta = consulta.where(SolicitudRestaurante.codigo_usuario == codigo_usuario)
    if texto:
        patron = f"%{texto.strip()}%"
        consulta = consulta.where(or_(SolicitudRestaurante.nombre_comercial.ilike(patron),
                                      SolicitudRestaurante.razon_social.ilike(patron),
                                      SolicitudRestaurante.nombre_sede.ilike(patron),
                                      SolicitudRestaurante.nit.like(patron)))

    total = sesion.scalar(select(func.count()).select_from(consulta.subquery()))
    consulta = consulta.order_by(ORDENES.get(orden, ORDENES["fecha_desc"]))
    consulta = consulta.offset((pagina - 1) * tamano).limit(tamano)
    return total, list(sesion.scalars(consulta))


def obtener(sesion: Session, codigo: int) -> SolicitudRestaurante:
    """Read (una): con sus documentos e historial."""
    solicitud = sesion.scalar(
        select(SolicitudRestaurante)
        .options(selectinload(SolicitudRestaurante.documentos), selectinload(SolicitudRestaurante.historial))
        .where(SolicitudRestaurante.codigo_solicitud == codigo))
    if solicitud is None:
        raise RecursoNoEncontrado(f"No existe la solicitud {codigo}.")
    return solicitud


def actualizar(sesion: Session, codigo: int, datos: SolicitudActualizar, codigo_usuario: int) -> SolicitudRestaurante:
    """Update: el solicitante corrige sus datos (solo en Borrador o Requiere ajustes)."""
    solicitud = obtener(sesion, codigo)
    if solicitud.codigo_usuario != codigo_usuario:
        raise ReglaDeNegocio("Solo quien hizo la solicitud puede modificarla.")
    if solicitud.estado not in EDITABLES:
        raise TransicionNoPermitida(f"La solicitud está \"{solicitud.estado}\" y ya no se puede modificar.")
    numero_sede = _validar_sede(sesion, datos, actual=solicitud)

    for campo, valor in datos.model_dump(exclude={"enviar"}).items():
        setattr(solicitud, campo, valor)
    solicitud.numero_sede = numero_sede

    anterior = solicitud.estado
    if datos.enviar:
        solicitud.estado = m.ENVIADA
    if not datos.enviar:
        comentario = "Datos actualizados"
    elif anterior == m.BORRADOR:
        comentario = "Solicitud enviada para revisión"
    else:
        comentario = "Datos corregidos y reenviados"
    _registrar_historial(sesion, solicitud, anterior, solicitud.estado, codigo_usuario, comentario)
    sesion.commit()
    return solicitud


def eliminar(sesion: Session, codigo: int, codigo_usuario: int | None = None) -> None:
    """Delete: solo borradores o rechazadas (una aprobada ya creo una cocina)."""
    solicitud = obtener(sesion, codigo)
    if codigo_usuario is not None and solicitud.codigo_usuario != codigo_usuario:
        raise ReglaDeNegocio("Solo quien hizo la solicitud puede eliminarla.")
    if solicitud.estado not in ELIMINABLES:
        raise TransicionNoPermitida(f"Una solicitud \"{solicitud.estado}\" no se puede eliminar; "
                                    "solo borradores o rechazadas.")
    sesion.delete(solicitud)
    sesion.commit()


# ============================== DECISION DEL TECNICO ==============================

def cambiar_estado(sesion: Session, codigo: int, cambio: CambioEstado) -> SolicitudRestaurante:
    """El tecnico revisa, pide ajustes, aprueba o rechaza."""
    solicitud = obtener(sesion, codigo)
    permitidos = TRANSICIONES_TECNICO.get(solicitud.estado, set())
    if cambio.estado not in permitidos:
        raise TransicionNoPermitida(f"No se puede pasar de \"{solicitud.estado}\" a \"{cambio.estado}\".")

    if cambio.estado == m.APROBADA:
        revision = evaluar_cumplimiento(solicitud)
        if not revision.puede_aprobarse:
            faltantes = "; ".join(item.detalle for item in revision.items if not item.cumple)
            raise ReglaDeNegocio(f"No se puede aprobar: {faltantes}")
        solicitud.codigo_restaurante = _crear_cocina(sesion, solicitud)

    anterior = solicitud.estado
    solicitud.estado = cambio.estado
    solicitud.observaciones = cambio.observaciones
    solicitud.codigo_revisor = cambio.codigo_revisor
    _registrar_historial(sesion, solicitud, anterior, cambio.estado, cambio.codigo_revisor,
                         cambio.observaciones or f"Cambio a {cambio.estado}")
    sesion.commit()  # todo o nada: si algo fallo antes, no queda ni la cocina ni el cambio
    return solicitud


def evaluar_cumplimiento(solicitud: SolicitudRestaurante, hoy: date | None = None) -> Cumplimiento:
    """Checklist automatico de documentos. No modifica nada."""
    hoy = hoy or date.today()
    documentos = [doc for doc in solicitud.documentos if doc.estado_revision != "Rechazado"]

    def de_tipo(tipo):
        return [doc for doc in documentos if doc.tipo_documento == tipo]

    def vigente(doc, dias_maximos):
        if doc.fecha_vencimiento:
            return doc.fecha_vencimiento >= hoy
        return doc.fecha_expedicion >= hoy - timedelta(days=dias_maximos)

    items = []

    rut = de_tipo(m.RUT)
    items.append(ItemCumplimiento(requisito="RUT", cumple=bool(rut),
                                  detalle="RUT cargado" if rut else "Falta el RUT"))

    camaras = de_tipo(m.CAMARA_COMERCIO)
    if solicitud.tipo_persona == "Juridica" or camaras:
        reciente = any(doc.fecha_expedicion >= hoy - timedelta(days=DIAS_VIGENCIA_CAMARA) for doc in camaras)
        items.append(ItemCumplimiento(
            requisito="Cámara de Comercio", cumple=reciente,
            detalle=("Certificado de Cámara de Comercio reciente" if reciente else
                     f"Falta el certificado de Cámara de Comercio expedido hace {DIAS_VIGENCIA_CAMARA} días o menos")))

    conceptos = [doc for doc in de_tipo(m.CONCEPTO_SANITARIO) if vigente(doc, DIAS_VIGENCIA_ANUAL)]
    favorable = any(doc.resultado == "Favorable" for doc in conceptos)
    if favorable:
        detalle = "Concepto sanitario favorable y vigente"
    elif conceptos:
        detalle = "El concepto sanitario no es Favorable (tiene requerimientos o es desfavorable)"
    else:
        detalle = "Falta el concepto sanitario vigente de la Secretaría Distrital de Salud"
    items.append(ItemCumplimiento(requisito="Concepto sanitario", cumple=favorable, detalle=detalle))

    cursos = [doc for doc in de_tipo(m.CERT_MANIPULACION)
              if vigente(doc, DIAS_VIGENCIA_ANUAL) and (doc.horas_capacitacion or 0) >= HORAS_MINIMAS_MANIPULACION]
    items.append(ItemCumplimiento(
        requisito="Manipulación de alimentos", cumple=bool(cursos),
        detalle=(f"{len(cursos)} manipulador(es) con curso vigente" if cursos else
                 f"Falta al menos un certificado de manipulación vigente de {HORAS_MINIMAS_MANIPULACION} horas o más")))

    medicos = [doc for doc in de_tipo(m.CERT_MEDICO) if vigente(doc, DIAS_VIGENCIA_ANUAL)]
    items.append(ItemCumplimiento(
        requisito="Certificado médico", cumple=bool(medicos),
        detalle="Certificado médico vigente" if medicos else "Falta el certificado médico vigente del manipulador"))

    return Cumplimiento(codigo_solicitud=solicitud.codigo_solicitud,
                        puede_aprobarse=all(item.cumple for item in items), items=items)


# ============================== AUXILIARES ==============================

def _normalizar(texto: str | None) -> str:
    """Para comparar: sin tildes, mayusculas, espacios ni puntuacion ("S.A.S." == "sas")."""
    sin_tildes = unicodedata.normalize("NFD", texto or "").encode("ascii", "ignore").decode()
    return "".join(c for c in sin_tildes.lower() if c.isalnum())


def _validar_sede(sesion: Session, datos, actual: SolicitudRestaurante | None = None) -> int:
    """Revisa que la sede nueva (o corregida) no repita a otra y devuelve su numero de sede.

    Reglas (una empresa = un NIT, cada sede = un establecimiento de comercio):
      - Las sedes de un mismo NIT deben tener la misma razon social.
      - Cada sede tiene su propia matricula mercantil: no se repite en ninguna solicitud.
      - Un NIT no puede tener dos sedes en la misma direccion, ni dos con el mismo nombre de sede.
    Si la solicitud ya existe y su NIT no cambia, conserva su numero; si es nueva o cambia
    de NIT, recibe el siguiente numero libre de ese NIT.
    """
    codigo_actual = actual.codigo_solicitud if actual else None
    hermanas = [s for s in sesion.scalars(select(SolicitudRestaurante).where(SolicitudRestaurante.nit == datos.nit))
                if s.codigo_solicitud != codigo_actual]

    if hermanas and _normalizar(hermanas[0].razon_social) != _normalizar(datos.razon_social):
        raise ReglaDeNegocio(f"El NIT {datos.nit} ya está registrado a nombre de \"{hermanas[0].razon_social}\". "
                             "Las sedes de una misma empresa deben usar la misma razón social del RUT.")

    def referencia(otra: SolicitudRestaurante) -> str:
        return f"la solicitud #{otra.codigo_solicitud} (sede {otra.numero_sede}, estado {otra.estado})"

    direccion = _normalizar(datos.direccion)
    for otra in hermanas:
        if _normalizar(otra.direccion) == direccion and otra.localidad == datos.localidad:
            raise ReglaDeNegocio(f"El NIT {datos.nit} ya tiene una sede en {otra.direccion}, {otra.localidad}: "
                                 f"{referencia(otra)}. Si fue rechazada, elimínala antes de registrarla de nuevo.")
        if datos.nombre_sede and _normalizar(otra.nombre_sede) == _normalizar(datos.nombre_sede):
            raise ReglaDeNegocio(f"Ya hay una sede llamada \"{otra.nombre_sede}\" con el NIT {datos.nit}: "
                                 f"{referencia(otra)}. Usa otro nombre para esta sede.")

    if datos.matricula_mercantil:
        misma_matricula = sesion.scalar(select(SolicitudRestaurante).where(
            SolicitudRestaurante.matricula_mercantil == datos.matricula_mercantil,
            SolicitudRestaurante.codigo_solicitud != (codigo_actual or 0)).limit(1))
        if misma_matricula:
            raise ReglaDeNegocio(f"La matrícula mercantil {datos.matricula_mercantil} ya está en "
                                 f"{referencia(misma_matricula)}. Cada sede tiene su propia matrícula "
                                 "(aparece en el certificado de Cámara de Comercio del establecimiento).")

    if actual is not None and actual.nit == datos.nit:
        return actual.numero_sede
    return max((s.numero_sede for s in hermanas), default=0) + 1


def otras_sedes(sesion: Session, solicitud: SolicitudRestaurante) -> tuple[list[SolicitudRestaurante], str | None]:
    """Las demas sedes del mismo NIT y, si alguna esta en la misma localidad, un aviso para el tecnico."""
    sedes = list(sesion.scalars(
        select(SolicitudRestaurante)
        .where(SolicitudRestaurante.nit == solicitud.nit,
               SolicitudRestaurante.codigo_solicitud != solicitud.codigo_solicitud)
        .order_by(SolicitudRestaurante.numero_sede)))
    misma_localidad = [s for s in sedes if s.localidad == solicitud.localidad]
    aviso = None
    if misma_localidad:
        numeros = ", ".join(str(s.numero_sede) for s in misma_localidad)
        aviso = (f"Esta empresa ya tiene otra sede en {solicitud.localidad} (sede {numeros}). "
                 "Confirma que la dirección y la matrícula mercantil sean distintas antes de aprobar.")
    return sedes, aviso


def _registrar_historial(sesion, solicitud, anterior, nuevo, codigo_usuario, comentario):
    sesion.add(HistorialSolicitud(solicitud=solicitud, estado_anterior=anterior, estado_nuevo=nuevo,
                                  codigo_usuario=codigo_usuario, comentario=comentario))


def _formato_hora(hora) -> str:
    """09:00 -> '9:00 a. m.' (formato colombiano para mostrar el horario)."""
    sufijo = "a. m." if hora.hour < 12 else "p. m."
    hora12 = hora.hour % 12 or 12
    return f"{hora12}:{hora.minute:02d} {sufijo}"


def _nombre_cocina(solicitud: SolicitudRestaurante) -> str:
    """Nombre que vera el cliente. Desde la sede 2 (o si tiene nombre de sede) se agrega la sede
    para distinguirlas: "Don Pollo" y "Don Pollo – Sede Chapinero"."""
    if solicitud.nombre_sede:
        return f"{solicitud.nombre_comercial} – {solicitud.nombre_sede}"[:150]
    if solicitud.numero_sede > 1:
        return f"{solicitud.nombre_comercial} – Sede {solicitud.numero_sede}"[:150]
    return solicitud.nombre_comercial


def _crear_cocina(sesion: Session, solicitud: SolicitudRestaurante) -> int:
    """Al aprobar: crea (o reutiliza) el gerente, la cocina y el rol Gerente.

    Se usa SQL explicito porque estas tablas pertenecen a Spring Boot.
    Todo ocurre en la misma transaccion que el cambio de estado.
    """
    codigo_usuario = solicitud.codigo_usuario

    codigo_gerente = sesion.execute(
        text("SELECT CodigoGerente FROM gerente WHERE CodigoUsuario = :u ORDER BY CodigoGerente LIMIT 1"),
        {"u": codigo_usuario}).scalar()
    if codigo_gerente is None:
        codigo_gerente = sesion.execute(
            text("INSERT INTO gerente (CodigoUsuario) VALUES (:u)"), {"u": codigo_usuario}).lastrowid

    horario = f"{_formato_hora(solicitud.hora_apertura)} – {_formato_hora(solicitud.hora_cierre)}"
    codigo_restaurante = sesion.execute(text("""
        INSERT INTO restaurante (CodigoCiudad, CodigoGerente, Nombre, Direccion, Horario, Latitud, Longitud,
                                 HoraApertura, HoraCierre, Categoria, AceptaPedidos, Activo)
        VALUES (:ciudad, :gerente, :nombre, :direccion, :horario, :lat, :lng, :abre, :cierra, :categoria, 1, 1)
    """), {
        "ciudad": CODIGO_CIUDAD_BOGOTA, "gerente": codigo_gerente, "nombre": _nombre_cocina(solicitud),
        "direccion": f"{solicitud.direccion}, {solicitud.localidad}", "horario": horario,
        "lat": solicitud.latitud, "lng": solicitud.longitud, "abre": solicitud.hora_apertura,
        "cierra": solicitud.hora_cierre, "categoria": solicitud.categoria,
    }).lastrowid

    # Un menu inicial para que la cocina pueda empezar a cargar platos.
    sesion.execute(text("INSERT INTO menu (Categoria, CodigoRestaurante) VALUES ('Platos principales', :r)"),
                   {"r": codigo_restaurante})

    sesion.execute(text("""
        INSERT INTO rol_usuario (CodigoUsuario, CodigoRol)
        SELECT :u, r.CodigoRol FROM rol r
        WHERE r.NombreRol = 'Gerente'
          AND NOT EXISTS (SELECT 1 FROM rol_usuario ru WHERE ru.CodigoUsuario = :u AND ru.CodigoRol = r.CodigoRol)
    """), {"u": codigo_usuario})
    return codigo_restaurante
