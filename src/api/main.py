"""Punto de entrada de la API FastAPI: contrato ConsultaResponse y sin dependencias CDN."""

from pathlib import Path
from threading import RLock
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from src.api.asistente import interpretar
from src.api.conversaciones import rutas_conversaciones
from src.api.empresas import PORTALES, autorizar, portal, rutas_empresas
from src.config import Configuracion, cargar_configuracion
from src.core.seguridad import EntradaBloqueada, validar_entrada_modelo
from src.graph.workflow import Orquestador
from src.knowledge.almacen import Almacen
from src.knowledge.vectorizacion import tokens
from src.plataforma import Operaciones, Plataforma
from src.schemas.consulta import ConsultaResponse
from src.schemas.entradas import ArmadoRequest
from src.schemas.flujo import (
    ParametrosArmado,
    ParametrosCotizacion,
    ParametrosSeleccion,
    SolicitudAPI,
)
from src.tools.catalogo import Catalogo
from src.tools.consulta_comercial import atender_consulta_comercial, inferir_parametros_consulta
from src.tools.registro import RegistroPorTenant


def crear_app(
    orquestador: Orquestador | None = None,
    guiones: dict[str, list[dict[str, Any]]] | None = None,
    configuracion: Configuracion | None = None,
    almacen: Almacen | None = None,
    plataforma: Plataforma | None = None,
    portales: bool = False,
    demo_portales: bool = False,
) -> FastAPI:
    """Fábrica de la aplicación FastAPI sin dependencias externas de CDN ni texto libre."""
    config = configuracion or (
        Configuracion(usar_mock=True) if plataforma is not None else cargar_configuracion()
    )
    if plataforma is None and orquestador is None:
        orquestador = Orquestador(
            guiones=guiones or {},
            configuracion=config,
            catalogo=Catalogo(),
            registro=RegistroPorTenant(),
            almacen=almacen,
        )

    aplicacion = FastAPI(
        title="Veltri Tecnologic API",
        description="API del orquestador multiagente para cotización, compatibilidad y pedidos.",
        version="1.0-demo",
        docs_url=None,
        redoc_url=None,
    )

    if plataforma is None:
        aplicacion.state.orquestador = orquestador
        bloqueo_legado = RLock()
        aplicacion.add_middleware(
            CORSMiddleware,
            allow_origins=["*"],
            allow_credentials=False,
            allow_methods=["POST", "OPTIONS"],
            allow_headers=["*"],
        )
    else:
        aplicacion.state.plataforma = plataforma
        aplicacion.state.demo_portales = portales and demo_portales
        aplicacion.include_router(rutas_empresas(plataforma))
        origenes_portales = set(PORTALES) if portales else set()
        if origenes_portales:
            aplicacion.add_middleware(
                CORSMiddleware, allow_origins=sorted(origenes_portales), allow_credentials=True,
                allow_methods=["GET", "POST", "PUT", "DELETE"],
                allow_headers=["Content-Type", "X-Veltri-Tenant"],
            )

        @aplicacion.middleware("http")
        async def proteger_datos(request, call_next):
            origen = request.headers.get("origin")
            propio = f"{request.url.scheme}://{request.headers.get('host')}"
            if (origen is not None and origen != propio and origen not in origenes_portales
                    or request.headers.get("sec-fetch-site") == "cross-site"):
                return await http_error_handler(request, StarletteHTTPException(403))
            respuesta = await call_next(request)
            respuesta.headers["Cache-Control"] = "no-store"
            return respuesta

    @aplicacion.exception_handler(RequestValidationError)
    async def validador_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=ConsultaResponse(
                status="error",
                intencion="desconocida",
                mensaje="Revisa los campos de la solicitud; entrada inválida.",
                hitl_requerido=False,
                motivos=["entrada_invalida"],
            ).model_dump(mode="json"),
        )

    @aplicacion.exception_handler(StarletteHTTPException)
    async def http_error_handler(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        motivo = "ruta_no_encontrada" if exc.status_code == 404 else "error_http"
        return JSONResponse(
            status_code=exc.status_code,
            content=ConsultaResponse(
                status="error",
                intencion="desconocida",
                mensaje="No se pudo procesar la solicitud en esta ruta.",
                hitl_requerido=False,
                motivos=[motivo],
            ).model_dump(mode="json"),
        )

    @aplicacion.exception_handler(PermissionError)
    async def permiso_error_handler(request: Request, exc: PermissionError) -> JSONResponse:
        return await http_error_handler(request, StarletteHTTPException(403))

    @aplicacion.exception_handler(Exception)
    async def fallo_general_handler(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=500,
            content=ConsultaResponse(
                status="error",
                intencion="desconocida",
                mensaje="No se pudo procesar la solicitud; revisa los parámetros.",
                hitl_requerido=False,
                motivos=["fallo_interno"],
            ).model_dump(mode="json"),
        )

    @aplicacion.post(
        "/consulta",
        response_model=ConsultaResponse,
        summary="Procesar consulta de cliente",
        description="Enruta la consulta a través de seguridad y el orquestador multiagente.",
    )
    def consultar_endpoint(
        peticion: SolicitudAPI, request: Request,
    ) -> ConsultaResponse | JSONResponse:
        acceso = None
        if plataforma is not None:
            acceso = autorizar(request)
            tenant_anidado = peticion.consulta.tenant_id if peticion.consulta else None
            tenants = (peticion.tenant_id, tenant_anidado)
            if any(tenant is not None and tenant != acceso.tenant for tenant in tenants):
                raise HTTPException(403)
        try:
            empresa = None
            orq = orquestador
            es_asistente = acceso is not None and portal(request)[0] == "cliente"
            if acceso is not None:
                empresa, catalogo = plataforma.contexto(acceso.tenant)
                operaciones = Operaciones(plataforma, acceso)
                determinista = Configuracion(usar_mock=True) if es_asistente else config
                orq = Orquestador(guiones={}, configuracion=determinista, catalogo=catalogo,
                                  registro=operaciones,
                                  bandeja=None if es_asistente else operaciones,
                                  almacen=plataforma.almacen)
            if acceso is None:
                with bloqueo_legado:
                    return ejecutar_consulta(peticion, orq)
            respuesta = (ejecutar_asistente(peticion, orq, empresa, acceso.tenant)
                         if es_asistente else ejecutar_consulta(peticion, orq, empresa))
            if acceso is not None and respuesta.status not in ("error", "bloqueado"):
                plataforma.guardar_consulta(acceso, respuesta)
            return respuesta
        except PermissionError:
            raise HTTPException(403) from None
        except Exception:
            return JSONResponse(
                status_code=500,
                content=ConsultaResponse(
                    status="error", intencion="desconocida", hitl_requerido=False,
                    mensaje="No se pudo procesar la solicitud; revisa los parámetros.",
                    motivos=["fallo_interno"],
                ).model_dump(mode="json"),
            )

    def ejecutar_asistente(peticion, orq, empresa, tenant):
        consulta = peticion.a_solicitud_flujo().consulta
        try:
            validar_entrada_modelo(consulta.mensaje)
        except EntradaBloqueada:
            return ejecutar_consulta(peticion, orq, empresa)
        _, inferidos = inferir_parametros_consulta(consulta.mensaje, orq._servicios.catalogo)
        parametros = peticion.parametros or inferidos
        interpretacion = None
        proveedor = "local"
        if not config.usar_mock and config.proveedor == "groq" and peticion.parametros is None:
            texto = consulta.mensaje[:2000]
            citas = plataforma.almacen.buscar(tenant, texto, limite=4) if tokens(texto) else []
            interpretacion = interpretar(config, consulta.mensaje, sorted(
                {cita["fuente"] for cita in citas}
            ))
            proveedor = "groq" if interpretacion else "contingencia"
        if interpretacion and parametros is None and interpretacion.accion == "armar":
            _, parametros = inferir_parametros_consulta(
                f"armar PC {consulta.mensaje}", orq._servicios.catalogo,
            )
        if interpretacion and parametros is None and interpretacion.accion in (
            "stock", "compatibilidad",
        ):
            mencionados = tokens(consulta.mensaje)
            seleccion = {
                producto["sku"]: 1 for producto in orq._servicios.catalogo.listar()
                if producto["sku"].lower() in mencionados
            }
            if seleccion:
                parametros = ParametrosSeleccion(tipo=interpretacion.accion, seleccion=seleccion)
        if parametros is not None:
            peticion = peticion.model_copy(update={"parametros": parametros})
        elif interpretacion and interpretacion.accion == "catalogo" and interpretacion.familia:
            peticion = peticion.model_copy(update={"contexto": interpretacion.familia})
        respuesta = ejecutar_consulta(peticion, orq, empresa)
        if respuesta.status in ("error", "bloqueado"):
            return respuesta
        cambios = {"asistente_proveedor": proveedor}
        if respuesta.cotizacion is not None:
            if isinstance(parametros, ParametrosArmado):
                cambios["rango_propuesto"] = parametros.solicitud
            elif isinstance(parametros, ParametrosCotizacion):
                cambios["rango_propuesto"] = ArmadoRequest(
                    maximo_centimos=parametros.solicitud.maximo_centimos,
                )
        if interpretacion:
            cambios["mensaje"] = f"{interpretacion.frase} {respuesta.mensaje}"[:4000]
        return ConsultaResponse.model_validate({**respuesta.model_dump(), **cambios})

    def ejecutar_consulta(peticion, orq, empresa=None):
        mensaje = peticion.consulta.mensaje if peticion.consulta else peticion.mensaje
        if peticion.parametros is None and mensaje:
            _, params_inf = inferir_parametros_consulta(
                mensaje, orq._servicios.catalogo if empresa is not None else None,
            )
            if params_inf is not None:
                peticion = peticion.model_copy(update={"parametros": params_inf})

        if empresa is not None and peticion.parametros is None:
            consulta = peticion.a_solicitud_flujo().consulta
            return atender_consulta_comercial(
                catalogo=orq._servicios.catalogo, mensaje=consulta.mensaje,
                tenant_id=consulta.tenant_id, canal=consulta.canal, contexto=peticion.contexto,
                orquestador=orq, nombre_empresa=empresa.nombre, politicas=empresa.politicas,
            )

        if orq._servicios.configuracion.usar_mock:
            accion = "informacion"
            if peticion.parametros is not None:
                accion = peticion.parametros.tipo
            elif peticion.mensaje:
                msg = peticion.mensaje.lower()
                if "stock" in msg or "disponible" in msg:
                    accion = "stock"
                elif "pag" in msg or "transfer" in msg or "yape" in msg:
                    accion = "pago"
                elif "compatib" in msg or "socket" in msg:
                    accion = "compatibilidad"
                elif "cotiz" in msg or "armar" in msg or "precio" in msg:
                    accion = "armar"

            ids = {
                "armar": "A2",
                "cotizar": "A3",
                "compatibilidad": "A4",
                "stock": "A5",
                "pago": "A6",
                "pedido": "A7",
                "seguimiento": "A8",
            }
            guion_a1 = orq._servicios.guiones.get("A1")
            if not guion_a1 or guion_a1[0].get("accion") != accion:
                orq._servicios.guiones["A1"] = [{"accion": accion, "p": 1.0, "c": 1.0}]
            dom_id = ids.get(accion)
            if dom_id:
                guion_dom = orq._servicios.guiones.get(dom_id)
                if not guion_dom or guion_dom[0].get("accion") != accion:
                    orq._servicios.guiones[dom_id] = [{"accion": accion, "p": 1.0, "c": 1.0}]

        solicitud_flujo = peticion.a_solicitud_flujo()
        resultado = orq.consultar(solicitud_flujo)

        # Si faltan parámetros requeridos por ser consulta libre en chat,
        # resolvemos mediante el catálogo determinista y políticas de tienda.
        if (
            peticion.parametros is None
            and resultado.respuesta.status == "revision_humana"
            and resultado.respuesta.motivos == ["parametros_requeridos"]
        ):
            return atender_consulta_comercial(
                catalogo=orq._servicios.catalogo,
                mensaje=peticion.mensaje or "",
                tenant_id=peticion.tenant_id or "veltri",
                canal=peticion.canal or "web",
                contexto=peticion.contexto,
                orquestador=orq,
            )

        return resultado.respuesta

    # La consola sin sesión usa un catálogo sintético independiente de las empresas.
    if plataforma is not None:
        demo = Orquestador(
            guiones={}, configuracion=Configuracion(usar_mock=True), catalogo=Catalogo(),
        )
        bloqueo_demo = RLock()

        @aplicacion.post("/demo/consulta", response_model=ConsultaResponse)
        def consulta_demo(peticion: SolicitudAPI) -> ConsultaResponse:
            solicitud = peticion.a_solicitud_flujo()
            if solicitud.consulta.tenant_id != "veltri" or (
                peticion.tenant_id is not None and peticion.tenant_id != "veltri"
            ):
                raise HTTPException(403)
            if peticion.parametros and peticion.parametros.tipo in {
                "pago", "pedido", "seguimiento",
            }:
                raise HTTPException(403)
            with bloqueo_demo:
                return ejecutar_consulta(peticion, demo)

        @aplicacion.get("/demo/catalogo")
        def catalogo_demo() -> dict[str, Any]:
            return respuesta_catalogo(demo._servicios.catalogo)

    @aplicacion.get(
        "/catalogo",
        summary="Listar catálogo de componentes",
        description="Retorna productos de demostración clasificados por categoría y stock.",
    )
    def listar_catalogo(request: Request) -> dict[str, Any]:
        if plataforma is not None:
            catalogo = plataforma.catalogo(autorizar(request).tenant)
        else:
            catalogo = orquestador._servicios.catalogo
        return respuesta_catalogo(catalogo)

    def respuesta_catalogo(catalogo: Catalogo) -> dict[str, Any]:
        categorias = [
            "gpu",
            "cpu",
            "placa",
            "ram",
            "ssd",
            "fuente",
            "gabinete",
            "refrigeracion",
        ]
        resultado = {}
        for cat in categorias:
            prods = catalogo.listar(cat)
            prods.sort(key=lambda x: x["precio_centimos"])
            resultado[cat] = prods
        return {
            "moneda": "PEN",
            "categorias": resultado,
            "total_productos": sum(len(v) for v in resultado.values()),
        }

    if plataforma is not None:
        def consulta_local(mensaje, tenant, empresa, catalogo):
            orq = Orquestador(
                guiones={}, configuracion=Configuracion(usar_mock=True),
                catalogo=catalogo, almacen=plataforma.almacen,
            )
            return ejecutar_consulta(SolicitudAPI(
                mensaje=mensaje, canal="web", tenant_id=tenant,
            ), orq, empresa)

        aplicacion.include_router(rutas_conversaciones(plataforma, config, consulta_local))

    frontend_dir = Path(__file__).resolve().parent.parent.parent / "frontend"
    if (frontend_dir / "index.html").is_file():
        aplicacion.mount(
            "/",
            StaticFiles(directory=str(frontend_dir), html=True),
            name="frontend",
        )

    return aplicacion
