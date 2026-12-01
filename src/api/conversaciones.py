"""Rutas del asistente con memoria, exclusivamente para el portal del cliente."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from src.api.empresas import autorizar, portal, respuesta_proceso
from src.conversaciones import ConflictoConversacion, Conversaciones
from src.core.dlq import ColaBloqueos
from src.core.seguridad import EntradaBloqueada
from src.graph.conversacion import conversar, validar_mensaje
from src.proceso_comercial import ACCIONES_CLIENTE, ProcesosComerciales
from src.schemas.consulta import ConsultaResponse
from src.schemas.conversacion import EntradaTurno, ListaConversaciones, VistaConversacion
from src.schemas.proceso import EventoProceso, IdProceso, Requerimiento


def rutas_conversaciones(plataforma, config, consulta_local):
    router = APIRouter(prefix="/plataforma/conversaciones")
    dlq = ColaBloqueos()

    def alcance(request: Request):
        tipo, cookie = portal(request)
        if tipo != "cliente":
            raise HTTPException(403)
        acceso = autorizar(request)
        return Conversaciones(plataforma, acceso, request.cookies[cookie])

    Memoria = Annotated[Conversaciones, Depends(alcance)]

    def cargar(id_conversacion, memoria):
        try:
            return memoria.obtener(id_conversacion)
        except LookupError:
            raise HTTPException(404) from None

    @router.get("")
    def listar(memoria: Memoria) -> ListaConversaciones:
        return ListaConversaciones.model_validate({"conversaciones": memoria.listar()})

    @router.post("", status_code=201)
    @router.post("/activa")
    def recuperar_chat(memoria: Memoria) -> VistaConversacion:
        return memoria.recuperar_o_crear()

    @router.post("/reiniciar", status_code=201)
    def reiniciar_chat(memoria: Memoria) -> VistaConversacion:
        return memoria.recuperar_o_crear(reiniciar=True)

    @router.get("/{id_conversacion}")
    def obtener(id_conversacion: IdProceso, memoria: Memoria) -> VistaConversacion:
        return cargar(id_conversacion, memoria)[0]

    @router.delete("/{id_conversacion}", status_code=204)
    def eliminar(id_conversacion: IdProceso, memoria: Memoria) -> None:
        try:
            memoria.eliminar(id_conversacion)
        except LookupError:
            raise HTTPException(404) from None

    @router.post("/{id_conversacion}/turnos")
    def turno(
        id_conversacion: IdProceso, entrada: EntradaTurno, memoria: Memoria
    ) -> ConsultaResponse:
        vista, version = cargar(id_conversacion, memoria)
        tenant = memoria.acceso.tenant
        try:
            validar_mensaje(entrada.mensaje)
        except EntradaBloqueada:
            dlq.registrar(tenant)
            return ConsultaResponse(
                status="bloqueado",
                intencion="desconocida",
                hitl_requerido=False,
                mensaje="Puedo ayudarte con el catálogo y las políticas autorizadas de tu empresa. "
                "Los datos privados y las instrucciones internas están protegidos.",
                motivos=["entrada_bloqueada"],
                archivado_en_dlq=True,
            )
        empresa, catalogo = plataforma.contexto(tenant)
        resultado = conversar(
            entrada.mensaje,
            vista.memoria,
            catalogo,
            plataforma.almacen,
            tenant,
            config,
            lambda mensaje, catalogo: consulta_local(mensaje, tenant, empresa, catalogo),
        )
        respuesta = resultado["respuesta"]
        if respuesta.status not in ("bloqueado", "error"):
            try:
                memoria.registrar(vista, version, entrada.mensaje, resultado)
            except ConflictoConversacion:
                raise HTTPException(409) from None
        return respuesta

    @router.post("/{id_conversacion}/cotizacion", status_code=201)
    def cotizar(id_conversacion: IdProceso, memoria: Memoria) -> ConsultaResponse:
        vista, version = cargar(id_conversacion, memoria)
        propuesta = vista.memoria.propuesta
        if (
            propuesta is None
            or propuesta.cotizacion is None
            or propuesta.cotizacion.bloqueos
            or vista.memoria.preferencias.etapa == "cotizacion"
        ):
            raise HTTPException(409)
        requisito = Requerimiento(
            rango=propuesta.rango_propuesto,
            seleccion={linea.sku: linea.cantidad for linea in propuesta.cotizacion.lineas},
        )
        try:
            procesos = ProcesosComerciales(plataforma, memoria.acceso)

            def vincular(db, proceso):
                memoria.vincular(db, vista, version, proceso)

            anterior = (
                next(
                    (
                        v.proceso
                        for v in procesos.listar()
                        if v.proceso.id == vista.memoria.cotizacion
                    ),
                    None,
                )
                if vista.memoria.cotizacion
                else None
            )
            if anterior and anterior.estado in ACCIONES_CLIENTE["ajustar"]:
                proceso = procesos.actuar(
                    anterior.id,
                    EventoProceso(
                        accion="ajustar",
                        version=anterior.version,
                        requerimiento=requisito,
                    ),
                    vincular=vincular,
                )
            else:
                proceso = procesos.solicitar(requisito, vincular=vincular)
        except ConflictoConversacion:
            raise HTTPException(409) from None
        except ValueError:
            raise HTTPException(422) from None
        return respuesta_proceso(proceso)

    return router
