"""Persistencia SQLite de turnos y estado de LangGraph por sesión y tenant."""

from secrets import token_hex
from time import time

from src.schemas.conversacion import MAX_TURNOS, EstadoConversacion, Turno, VistaConversacion


class ConflictoConversacion(ValueError):
    """Otro turno cambió el estado."""


class Conversaciones:
    def __init__(self, plataforma, acceso, token):
        self.plataforma = plataforma
        self.acceso = acceso
        self.sesion = plataforma._hash(token)
        self.ambito = (acceso.tenant, self.sesion)

    def _validar(self, db):
        self.plataforma.vigente(db, self.acceso)
        fila = db.execute(
            "SELECT 1 FROM sesiones WHERE token=? AND usuario=? AND caduca>?",
            (self.sesion, self.acceso.usuario, time()),
        ).fetchone()
        if not fila:
            raise PermissionError("Sesión vencida")

    def listar(self):
        with self.plataforma.db() as db:
            self._validar(db)
            return [
                dict(fila)
                for fila in db.execute(
                    "SELECT id, titulo, actualizado FROM conversaciones "
                    "WHERE tenant=? AND sesion=? ORDER BY actualizado DESC, rowid DESC",
                    self.ambito,
                )
            ]

    def recuperar_o_crear(self, *, reiniciar=False):
        with self.plataforma.db(True) as db:
            self._validar(db)
            if reiniciar:
                # Solo se descarta la memoria de esta sesión y empresa.
                db.execute(
                    "DELETE FROM conversaciones WHERE tenant=? AND sesion=?",
                    self.ambito,
                )
            fila = db.execute(
                "SELECT id, titulo, actualizado, estado FROM conversaciones "
                "WHERE tenant=? AND sesion=? ORDER BY rowid DESC LIMIT 1",
                self.ambito,
            ).fetchone()
            if fila is not None:
                return VistaConversacion(
                    id=fila["id"], titulo=fila["titulo"], actualizado=fila["actualizado"],
                    memoria=EstadoConversacion.model_validate_json(fila["estado"]),
                )
            id_consulta = token_hex(16)
            estado = EstadoConversacion()
            instante = int(time())
            db.execute(
                "INSERT INTO conversaciones VALUES (?, ?, ?, ?, ?, 0, ?)",
                (
                    *self.ambito,
                    id_consulta,
                    "Nueva conversación",
                    instante,
                    estado.model_dump_json(),
                ),
            )
            return VistaConversacion(
                id=id_consulta,
                titulo="Nueva conversación",
                actualizado=instante,
                memoria=estado,
            )

    def obtener(self, identificador):
        with self.plataforma.db() as db:
            self._validar(db)
            fila = db.execute(
                "SELECT titulo, actualizado, version, estado FROM conversaciones "
                "WHERE tenant=? AND sesion=? AND id=?",
                (*self.ambito, identificador),
            ).fetchone()
        if fila is None:
            raise LookupError("Conversación no encontrada")
        vista = VistaConversacion(
            id=identificador,
            titulo=fila["titulo"],
            actualizado=fila["actualizado"],
            memoria=EstadoConversacion.model_validate_json(fila["estado"]),
        )
        return vista, fila["version"]

    def eliminar(self, identificador):
        with self.plataforma.db(True) as db:
            self._validar(db)
            resultado = db.execute(
                "DELETE FROM conversaciones WHERE tenant=? AND sesion=? AND id=?",
                (*self.ambito, identificador),
            )
            if not resultado.rowcount:
                raise LookupError("Conversación no encontrada")

    def _guardar(self, db, identificador, version, titulo, estado):
        self._validar(db)
        actualizado = db.execute(
            "UPDATE conversaciones SET estado=?, titulo=?, actualizado=?, version=version+1 "
            "WHERE tenant=? AND sesion=? AND id=? AND version=?",
            (estado.model_dump_json(), titulo, int(time()), *self.ambito, identificador, version),
        )
        if not actualizado.rowcount:
            raise ConflictoConversacion("La conversación cambió. Vuelve a cargarla.")

    def registrar(self, vista, version, mensaje, turno):
        respuesta = turno["respuesta"]
        actual = vista.memoria
        preferencias = turno["preferencias"]
        cambio = any(
            getattr(preferencias, campo) != getattr(actual.preferencias, campo)
            for campo in type(preferencias).model_fields
            if campo not in {"etapa", "equipo_actual", "asesorando_mejora", "objetivo_mejora"}
        )
        propuesta = respuesta if respuesta.cotizacion else None if cambio else actual.propuesta
        if propuesta is None and preferencias.etapa != "necesidades" and cambio:
            preferencias = preferencias.model_copy(update={"etapa": "necesidades"})
        titulo = vista.titulo
        if preferencias.usos:
            titulo = "PC para " + " y ".join(preferencias.usos[:2])
        elif cambio and preferencias.maximo_centimos is not None:
            titulo = "PC con presupuesto definido"
        elif not actual.historial:
            titulo = "Asesoría de hardware"
        historial = [*actual.historial, Turno(cliente=mensaje, asistente=respuesta.mensaje)]
        estado = EstadoConversacion(
            preferencias=preferencias,
            historial=historial[-MAX_TURNOS:],
            ultima_respuesta=respuesta,
            propuesta=propuesta,
            cotizacion=actual.cotizacion,
        )
        with self.plataforma.db(True) as db:
            self._guardar(db, vista.id, version, titulo, estado)

    def vincular(self, db, vista, version, proceso):
        memoria = vista.memoria
        preferencias = memoria.preferencias.model_copy(update={"etapa": "cotizacion"})
        estado = memoria.model_copy(update={"cotizacion": proceso.id, "preferencias": preferencias})
        self._guardar(db, vista.id, version, vista.titulo, estado)
