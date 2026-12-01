"""Sesiones locales y API de administración con autorización por solicitud."""

import sqlite3
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import Field

from src.plataforma import Acceso, Empresa, Identificador, Operaciones, Producto, Rol
from src.proceso_comercial import ProcesosComerciales, TransicionInvalida
from src.schemas.base import SKU, Contrato, HashPedido
from src.schemas.consulta import ConsultaResponse
from src.schemas.hitl import ResolucionRevision
from src.schemas.proceso import (
    EventoProceso,
    IdProceso,
    ProcesoComercial,
    Requerimiento,
    VistaNotificaciones,
    VistaProcesos,
)

COOKIE = "veltri_sesion"
PORTALES = {
    "http://localhost:3000": ("cliente", "veltri_cliente"),
    "http://localhost:3001": ("personal", "veltri_personal"),
}


def portal(request: Request) -> tuple[str, str]:
    return PORTALES.get(request.headers.get("origin"), ("integrado", COOKIE))


def rol_en_portal(tipo: str, rol: str) -> bool:
    return tipo == "integrado" or (rol == "cliente") == (tipo == "cliente")


class Credenciales(Contrato):
    usuario: Identificador
    clave: Annotated[str, Field(min_length=12, max_length=128, repr=False)]


class AltaUsuario(Credenciales):
    rol: Rol


class Permiso(Contrato):
    rol: Rol | None


def identificar(request: Request):
    tipo, cookie = portal(request)
    identidad = request.app.state.plataforma.identidad(request.cookies.get(cookie))
    if identidad is None:
        raise HTTPException(401)
    if tipo == "cliente" and identidad["general"]:
        raise HTTPException(403)
    return identidad


def autorizar(request: Request):
    # Un header selecciona ámbito; la sesión y la base de datos conceden autorización.
    plataforma = request.app.state.plataforma
    identidad = identificar(request)
    tenants = request.headers.getlist("X-Veltri-Tenant")
    acceso = plataforma.acceso(identidad, tenants[0]) if len(tenants) == 1 else None
    if acceso is None or not rol_en_portal(portal(request)[0], acceso.rol):
        raise HTTPException(403)
    return acceso


def gestionar(request: Request):
    acceso = autorizar(request)
    if not acceso.gestor:
        raise HTTPException(403)
    return acceso


def exigir_general(request: Request):
    if not identificar(request)["general"]:
        raise HTTPException(403)


class Resolver(Contrato):
    accion: Literal["aprobar_demo", "rechazar", "solicitar_correccion"]


def respuesta_proceso(proceso: ProcesoComercial) -> ConsultaResponse:
    pendientes = {
        "alternativas", "abastecimiento", "sin_cotizacion", "cotizacion_enviada",
        "pago_pendiente", "revision_pago",
    }
    requiere_revision = proceso.estado in pendientes
    return ConsultaResponse(
        status="revision_humana" if requiere_revision else "completado",
        intencion="informacion", hitl_requerido=requiere_revision,
        mensaje="Estado actualizado en el proceso comercial de demostración.",
        motivos=(proceso.motivos or ["proceso_en_curso"]) if requiere_revision else [],
        fuentes=["data/catalogo.json", "data/compatibilidad.json", "data/politicas.md"],
        proceso=proceso,
    )


def rutas_empresas(plataforma):
    router = APIRouter(prefix="/plataforma")

    @router.post("/registro", status_code=201)
    def registrar_cliente(credenciales: Credenciales, request: Request):
        if portal(request)[0] != "cliente":
            raise HTTPException(403)
        try:
            plataforma.registrar_cliente(credenciales.usuario, credenciales.clave)
        except sqlite3.IntegrityError:
            raise HTTPException(409) from None
        except BlockingIOError:
            raise HTTPException(429) from None
        return {"registrado": True}

    @router.get("/procesos")
    def procesos(acceso: Annotated[Acceso, Depends(autorizar)]) -> VistaProcesos:
        return VistaProcesos(procesos=ProcesosComerciales(plataforma, acceso).listar())

    @router.get("/notificaciones")
    def notificaciones(acceso: Annotated[Acceso, Depends(autorizar)]) -> VistaNotificaciones:
        return VistaNotificaciones(
            notificaciones=ProcesosComerciales(plataforma, acceso).notificaciones(),
        )

    @router.post("/procesos", status_code=201)
    def solicitar_proceso(
        requisito: Requerimiento, acceso: Annotated[Acceso, Depends(autorizar)],
    ) -> ConsultaResponse:
        try:
            return respuesta_proceso(ProcesosComerciales(plataforma, acceso).solicitar(requisito))
        except ValueError:
            raise HTTPException(422) from None

    @router.post("/procesos/{id_proceso}/eventos")
    def evento_proceso(
        id_proceso: IdProceso, evento: EventoProceso, acceso: Annotated[Acceso, Depends(autorizar)],
        request: Request,
    ) -> ConsultaResponse:
        if portal(request)[0] == "cliente" and (
            evento.accion == "reportar_pago" and evento.comprobante is None
        ):
            raise HTTPException(422)
        try:
            actualizado = ProcesosComerciales(plataforma, acceso).actuar(id_proceso, evento)
            return respuesta_proceso(actualizado)
        except LookupError:
            raise HTTPException(404) from None
        except TransicionInvalida:
            raise HTTPException(409) from None
        except ValueError:
            raise HTTPException(422) from None

    @router.post("/sesion-demo")
    def sesion_demo(request: Request, response: Response):
        origen = request.headers.get("origin")
        tipo, cookie = portal(request)
        if (not getattr(request.app.state, "demo_portales", False)
                or origen not in PORTALES or request.client is None
                or request.client.host not in ("127.0.0.1", "::1")
                or request.headers.get("host") != "localhost:8765"):
            raise HTTPException(403)
        token = plataforma.sesion_demo_portal(tipo, request.cookies.get(cookie))
        response.set_cookie(cookie, token, httponly=True, samesite="strict", max_age=8 * 3600)
        return {"autenticado": True}

    @router.post("/sesion")
    def sesion(credenciales: Credenciales, request: Request, response: Response):
        tipo, cookie = portal(request)
        try:
            token = plataforma.login(credenciales.usuario, credenciales.clave)
        except BlockingIOError:
            raise HTTPException(429) from None
        if token is None:
            raise HTTPException(401)
        if tipo != "integrado":
            identidad = plataforma.identidad(token)
            empresas_autorizadas = (
                plataforma.acceso(identidad, empresa["id"])
                for empresa in plataforma.empresas(identidad)
            )
            general_personal = tipo == "personal" and identidad["general"]
            if not general_personal and not any(
                a and rol_en_portal(tipo, a.rol) for a in empresas_autorizadas
            ):
                plataforma.logout(token)
                raise HTTPException(403)
        anterior = request.cookies.get(cookie)
        if anterior:
            plataforma.logout(anterior)
        response.set_cookie(cookie, token, httponly=True, samesite="strict", max_age=8 * 3600)
        return {"autenticado": True}

    @router.delete("/sesion")
    def salir(request: Request, response: Response):
        _, cookie = portal(request)
        token = request.cookies.get(cookie)
        if token:
            plataforma.logout(token)
        response.delete_cookie(cookie, httponly=True, samesite="strict")
        return {"autenticado": False}

    @router.get("/empresas")
    def empresas(request: Request, identidad: Annotated[sqlite3.Row, Depends(identificar)]):
        empresas = plataforma.empresas(identidad)
        for empresa in empresas:
            acceso = plataforma.acceso(identidad, empresa["id"])
            empresa["rol"] = acceso.rol if acceso else None
        tipo, _ = portal(request)
        if tipo != "integrado":
            empresas = [
                e for e in empresas
                if (tipo == "personal" and identidad["general"])
                or (e["rol"] and rol_en_portal(tipo, e["rol"]))
            ]
        return {"empresas": empresas, "general": bool(identidad["general"])}

    @router.post("/empresas/{tenant}", status_code=201, dependencies=[Depends(exigir_general)])
    def alta(tenant: Identificador, empresa: Empresa):
        try:
            plataforma.guardar_empresa(tenant, empresa, crear=True)
        except sqlite3.IntegrityError:
            raise HTTPException(409) from None
        except ValueError:
            raise HTTPException(422) from None
        return empresa

    @router.put("/empresas/{tenant}")
    def editar(tenant: Identificador, empresa: Empresa, request: Request):
        if portal(request)[0] == "cliente":
            raise HTTPException(403)
        identidad = identificar(request)
        actual = plataforma.acceso(identidad, tenant)
        if not identidad["general"] and (actual is None or not actual.gestor or not empresa.activa):
            raise HTTPException(403)
        try:
            plataforma.guardar_empresa(tenant, empresa, acceso=None if identidad["general"]
                                       else actual)
        except LookupError:
            raise HTTPException(404) from None
        except ValueError:
            raise HTTPException(422) from None
        return empresa

    @router.get("/miembros")
    def miembros(acceso: Annotated[Acceso, Depends(gestionar)]):
        return plataforma.miembros(acceso.tenant)

    @router.post("/miembros", status_code=201)
    def usuario(alta: AltaUsuario, acceso: Annotated[Acceso, Depends(gestionar)]):
        try:
            plataforma.crear_usuario(alta.usuario, alta.clave, acceso=acceso, rol=alta.rol)
        except sqlite3.IntegrityError:
            raise HTTPException(409) from None
        return {"usuario": alta.usuario, "rol": alta.rol}

    @router.put("/miembros/{usuario}")
    def permiso(
        usuario: Identificador, permiso: Permiso, acceso: Annotated[Acceso, Depends(gestionar)],
    ):
        if usuario == acceso.usuario:
            raise HTTPException(403)
        try:
            plataforma.membresia(acceso.tenant, usuario, permiso.rol, acceso)
        except sqlite3.IntegrityError:
            raise HTTPException(404) from None
        return {"usuario": usuario, "rol": permiso.rol}

    @router.put("/productos/{sku}")
    def producto(sku: SKU, producto: Producto, acceso: Annotated[Acceso, Depends(gestionar)]):
        try:
            plataforma.producto(acceso.tenant, sku, producto, acceso)
        except ValueError:
            raise HTTPException(422) from None
        return producto

    @router.delete("/productos/{sku}")
    def retirar_producto(sku: SKU, acceso: Annotated[Acceso, Depends(gestionar)]):
        plataforma.producto(acceso.tenant, sku, None, acceso)
        return {"retirado": True}

    @router.get("/historial")
    def historial(acceso: Annotated[Acceso, Depends(autorizar)]):
        return plataforma.historial(acceso)

    @router.post("/revisiones/{clave}")
    def resolver(
        clave: HashPedido, solicitud: Resolver, acceso: Annotated[Acceso, Depends(autorizar)],
    ):
        if acceso.rol == "cliente":
            raise HTTPException(403)
        operaciones = Operaciones(plataforma, acceso)
        motivos = {"aprobar_demo": "informacion_verificada", "rechazar": "revision_rechazada",
                   "solicitar_correccion": "requiere_correccion"}
        try:
            return operaciones.resolver(acceso.tenant, clave, ResolucionRevision(
                accion=solicitud.accion, motivo=motivos[solicitud.accion],
                revisor=operaciones.alias,
            ))
        except ValueError:
            raise HTTPException(409) from None

    return router
