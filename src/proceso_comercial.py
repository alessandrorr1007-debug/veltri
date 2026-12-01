"""Persistencia transaccional del proceso de cotización y pedido sintéticos."""

import json
from secrets import token_hex
from time import time

from langsmith import tracing_context

from src.core.seguridad import validar_entrada_modelo
from src.graph.proceso import MENSAJE_SOLICITUD, TransicionInvalida, crear_grafo_proceso
from src.plataforma import Acceso, Operaciones, Plataforma
from src.schemas.proceso import (
    EventoProceso,
    NotificacionProceso,
    ProcesoComercial,
    Requerimiento,
    VistaProceso,
)
from src.tools.catalogo import Catalogo
from src.tools.inventario import existencias_tras_pedido
from src.tools.registro import RegistroPorTenant

ACCIONES_CLIENTE = {
    "ajustar": {"alternativas", "abastecimiento", "sin_cotizacion", "cotizacion_enviada"},
    "aceptar": {"cotizacion_enviada"},
    "declinar": {"alternativas", "abastecimiento", "sin_cotizacion", "cotizacion_enviada"},
    "reportar_pago": {"pago_pendiente"},
}
ACCIONES_VENTAS = {
    "abastecer": {"abastecimiento"},
    "sin_abastecimiento": {"abastecimiento"},
    "validar_pago_demo": {"revision_pago"},
    "observar_pago": {"revision_pago"},
    "rechazar": {"pago_pendiente", "revision_pago"},
}
ESTADOS_PAGO = {"pago_pendiente", "revision_pago"}


class ProcesosComerciales:
    def __init__(self, plataforma: Plataforma, acceso: Acceso, reloj=time):
        self.plataforma = plataforma
        self.acceso = acceso
        self.reloj = reloj

    def _ejecutar(self, db, proceso, evento, usuario, ahora):
        tenant = self.acceso.tenant
        catalogo = Catalogo(productos=self.plataforma._productos(db, tenant))
        registro = RegistroPorTenant()
        alias = Operaciones(self.plataforma, Acceso(usuario, tenant, "cliente")).alias
        if evento and evento.accion == "validar_pago_demo":
            disponibles = {producto["sku"] for producto in catalogo.listar()}
            if not proceso.seleccion.keys() <= disponibles:
                return proceso.model_copy(update={
                    "estado": "rechazado", "motivos": ["stock_insuficiente"],
                })
        grafo = crear_grafo_proceso(tenant, catalogo, registro, alias, ahora)
        if evento is None or evento.accion == "ajustar":
            validar_entrada_modelo(MENSAJE_SOLICITUD)
        with tracing_context(enabled=False):
            estado = grafo.invoke({"proceso": proceso, "evento": evento})
        resultado = ProcesoComercial.model_validate(estado["proceso"].model_dump())
        if proceso.pedido is None and resultado.pedido is not None:
            repetido = db.execute(
                "SELECT id FROM procesos_comerciales WHERE tenant=? AND pedido=?",
                (tenant, resultado.pedido),
            ).fetchone()
            if repetido:
                raise TransicionInvalida("La selección ya tiene un pedido para este cliente")
            borrador = registro.consultar(tenant, resultado.pedido)
            db.execute(
                "INSERT OR IGNORE INTO operaciones VALUES (?, 'pedido', ?, ?, ?)",
                (tenant, resultado.pedido, usuario, json.dumps(borrador)),
            )
        if resultado.estado == "confirmado":
            for producto in existencias_tras_pedido(catalogo, resultado.seleccion):
                db.execute("UPDATE productos SET datos=? WHERE tenant=? AND sku=?",
                           (json.dumps(producto), tenant, producto["sku"]))
            db.execute("UPDATE empresas SET revision=revision+1 WHERE id=?", (tenant,))
        return resultado

    def _evento(self, db, proceso, accion, ahora):
        db.execute("INSERT INTO eventos_comerciales VALUES (?, ?, ?, ?, ?, ?)", (
            self.acceso.tenant, proceso.id, proceso.version, accion, ahora,
            proceso.model_dump_json(),
        ))

    def _actualizar(self, db, proceso, accion, ahora):
        proceso = proceso.model_copy(update={"version": proceso.version + 1})
        db.execute(
            "UPDATE procesos_comerciales SET datos=?, pedido=? WHERE tenant=? AND id=?",
            (proceso.model_dump_json(), proceso.pedido, self.acceso.tenant, proceso.id),
        )
        self._evento(db, proceso, accion, ahora)
        return proceso

    def solicitar(self, requisito: Requerimiento, *, vincular=None):
        ahora = int(self.reloj())
        with self.plataforma.db(True) as db:
            self.plataforma.vigente(db, self.acceso)
            proceso = self._ejecutar(db, ProcesoComercial(
                id=token_hex(16), version=1, estado="sin_cotizacion", requerimiento=requisito,
            ), None, self.acceso.usuario, ahora)
            db.execute("INSERT INTO procesos_comerciales VALUES (?, ?, ?, NULL, ?)", (
                self.acceso.tenant, proceso.id, self.acceso.usuario, proceso.model_dump_json(),
            ))
            self._evento(db, proceso, "solicitar", ahora)
            if vincular is not None:
                vincular(db, proceso)
            return proceso

    def _vencer(self, db, proceso, ahora):
        if proceso.estado not in ESTADOS_PAGO or ahora < proceso.vence_pago:
            return proceso
        rechazo = proceso.model_copy(update={"estado": "rechazado", "motivos": ["pago_vencido"]})
        return self._actualizar(db, rechazo, "verificar_vencimiento", ahora)

    def listar(self):
        ahora = int(self.reloj())
        with self.plataforma.db(True) as db:
            self.plataforma.vigente(db, self.acceso)
            sql = """SELECT datos, usuario, (
                SELECT creado FROM eventos_comerciales e
                WHERE e.tenant=p.tenant AND e.proceso=p.id AND e.version=1
            ) AS fecha FROM procesos_comerciales p WHERE tenant=?"""
            params = (self.acceso.tenant,)
            if self.acceso.rol == "cliente":
                sql += " AND usuario=?"
                params += (self.acceso.usuario,)
            filas = db.execute(sql + " ORDER BY rowid DESC LIMIT 100", params).fetchall()
            return [VistaProceso(
                proceso=self._vencer(db, ProcesoComercial.model_validate_json(fila[0]), ahora),
                propia=fila["usuario"] == self.acceso.usuario, fecha=fila["fecha"],
            ) for fila in filas]

    def notificaciones(self):
        with self.plataforma.db() as db:
            self.plataforma.vigente(db, self.acceso)
            filas = db.execute("""
                SELECT e.proceso, e.version, e.creado, json_extract(e.datos, '$.estado')
                FROM eventos_comerciales AS e JOIN procesos_comerciales AS p
                    ON e.tenant=p.tenant AND e.proceso=p.id
                WHERE p.tenant=? AND p.usuario=?
                ORDER BY e.rowid DESC LIMIT 20
                """, (self.acceso.tenant, self.acceso.usuario)).fetchall()
            return [NotificacionProceso(proceso=f[0], version=f[1], fecha=f[2], estado=f[3])
                    for f in filas]

    def actuar(self, id_proceso: str, evento: EventoProceso, *, vincular=None):
        ahora = int(self.reloj())
        with self.plataforma.db(True) as db:
            self.plataforma.vigente(db, self.acceso)
            fila = db.execute(
                "SELECT usuario, datos FROM procesos_comerciales WHERE tenant=? AND id=?",
                (self.acceso.tenant, id_proceso),
            ).fetchone()
            if not fila or not (self.acceso.gestor or self.acceso.usuario == fila["usuario"]):
                raise LookupError("Solicitud no encontrada")
            proceso = ProcesoComercial.model_validate_json(fila["datos"])
            accion = evento.accion
            if accion in ACCIONES_CLIENTE and self.acceso.usuario != fila["usuario"]:
                raise PermissionError("La decisión corresponde al cliente")
            if accion in ACCIONES_VENTAS and not self.acceso.gestor:
                raise PermissionError("La revisión corresponde a ventas")
            if accion == "validar_pago_demo" and self.acceso.usuario == fila["usuario"]:
                raise PermissionError("El titular no puede validar su propio pago")
            if proceso.version != evento.version:
                raise TransicionInvalida("La versión del proceso cambió")
            vigente = self._vencer(db, proceso, ahora)
            if vigente != proceso:
                return vigente
            if accion == "verificar_vencimiento":
                return vigente
            permitidos = ACCIONES_CLIENTE | ACCIONES_VENTAS
            if proceso.estado not in permitidos[accion]:
                raise TransicionInvalida("El estado no admite esta acción")
            if accion == "validar_pago_demo" and not proceso.pago.montos_coinciden:
                raise TransicionInvalida("El importe debe coincidir antes de validar")
            if (accion == "validar_pago_demo" and proceso.comprobante is not None
                    and proceso.comprobante != evento.referencia_pago):
                raise TransicionInvalida("La referencia debe coincidir con el comprobante")
            resultado = self._ejecutar(db, proceso, evento, fila["usuario"], ahora)
            actualizado = self._actualizar(db, resultado, accion, ahora)
            if vincular is not None:
                vincular(db, actualizado)
            return actualizado
