"""Grafo comercial TO-BE. Cada evento retoma una etapa persistida."""

from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from src.agents.d1_ventas.a1_interpretacion import A1Interpretacion
from src.agents.d1_ventas.a2_armado import A2Armado
from src.agents.d1_ventas.a3_cotizacion import A3Cotizacion
from src.agents.d2_tecnico.a4_compatibilidad import A4Compatibilidad
from src.agents.d3_inventario.a5_inventario import A5Inventario
from src.agents.d4_pedidos.a6_pagos import A6Pagos
from src.agents.d4_pedidos.a7_pedidos import A7Pedidos
from src.agents.d4_pedidos.a8_seguimiento import A8Seguimiento
from src.config import Configuracion
from src.schemas.agentes import (
    EntradaArmado,
    EntradaCotizacion,
    EntradaPago,
    EntradaPedido,
    EntradaSeguimiento,
    EntradaSeleccion,
)
from src.schemas.entradas import (
    ComparacionPagoRequest,
    ConsultaRequest,
    CotizacionRequest,
    PedidoDemoRequest,
)
from src.schemas.proceso import EventoProceso, ProcesoComercial
from src.schemas.resultados import ResultadoTecnico
from src.tools.hardware import validar_configuracion

PLAZO_PAGO_SEGUNDOS = 86400
MENSAJE_SOLICITUD = "Evaluar solicitud estructurada de cotización"


class TransicionInvalida(ValueError):
    """El evento no corresponde a la etapa o sus invariantes."""


class EstadoGrafo(TypedDict):
    proceso: ProcesoComercial
    evento: EventoProceso | None
    ruta: Literal["analizar", "compatibilidad", "stock", "cotizar", "pedido", "pago", "cerrar"]


def crear_grafo_proceso(tenant, catalogo, registro, alias, ahora):
    """Dependencias de un único tenant. El grafo nunca recibe credenciales ni comprobantes."""
    contexto = {"tenant_id": tenant}

    def agente(clase, accion=None):
        return clase(configuracion=Configuracion(usar_mock=True), respuestas=[
            {"accion": accion or clase.accion, "p": 1.0, "c": 1.0},
        ])

    def actualizar(state, ruta="cerrar", **cambios):
        return {"proceso": state["proceso"].model_copy(update=cambios), "ruta": ruta}

    def enrutar(state):
        evento = state["evento"]
        if evento is None:
            return {"ruta": "analizar"}
        accion = evento.accion
        if accion == "ajustar":
            return actualizar(
                state, "analizar", requerimiento=evento.requerimiento, cotizacion=None,
                alternativas={}, minimo_catalogo_centimos=None, motivos=[],
            )
        if accion == "abastecer":
            return {"ruta": "compatibilidad"}
        if accion == "aceptar":
            return {"ruta": "pedido"}
        if accion == "reportar_pago":
            return {"ruta": "pago"}
        if accion == "validar_pago_demo":
            return {"ruta": "compatibilidad"}
        return {"ruta": "cerrar"}

    def analizar(state):
        requisito = state["proceso"].requerimiento
        accion = "cotizar" if requisito.seleccion else "armar"
        plan = agente(A1Interpretacion, accion).run(
            ConsultaRequest(**contexto, mensaje=MENSAJE_SOLICITUD, canal="web"),
        ).plan
        if plan.accion != accion:
            raise TransicionInvalida("Intención incoherente")
        seleccion = requisito.seleccion
        if seleccion is None:
            armado = agente(A2Armado).run(
                EntradaArmado(**contexto, solicitud=requisito.rango), catalogo,
            ).resultado
            if armado.cotizacion is None:
                return actualizar(
                    state, estado="sin_cotizacion", seleccion=None,
                    motivos=["sin_configuracion_en_rango"],
                    minimo_catalogo_centimos=armado.minimo_catalogo_centimos,
                )
            seleccion = {item.sku: item.cantidad for item in armado.cotizacion.lineas}
        return actualizar(state, "compatibilidad", seleccion=seleccion)

    def compatibilidad(state):
        proceso, evento = state["proceso"], state["evento"]
        entrada = EntradaSeleccion(**contexto, seleccion=proceso.seleccion)
        tecnico = agente(A4Compatibilidad).run(entrada, catalogo).resultado
        if tecnico.sin_conflictos_datos:
            return {"ruta": "stock"}
        if evento and evento.accion == "validar_pago_demo":
            return actualizar(state, estado="rechazado", motivos=tecnico.conflictos)
        sugerencias = {}
        for sku, cantidad in entrada.seleccion.items():
            categoria = catalogo.obtener(sku)["categoria"]
            for producto in catalogo.listar(categoria):
                candidato = producto["sku"]
                if candidato in entrada.seleccion or producto["stock"] < cantidad:
                    continue
                seleccion = {k: v for k, v in entrada.seleccion.items() if k != sku}
                seleccion[candidato] = cantidad
                resultado = ResultadoTecnico.model_validate(
                    validar_configuracion(catalogo, seleccion),
                )
                if resultado.sin_conflictos_datos:
                    sugerencias.setdefault(sku, []).append(candidato)
                    if len(sugerencias[sku]) == 5:
                        break
        return actualizar(state, estado="alternativas", alternativas=sugerencias,
                          motivos=tecnico.conflictos)

    def stock(state):
        proceso, evento = state["proceso"], state["evento"]
        inventario = agente(A5Inventario).run(
            EntradaSeleccion(**contexto, seleccion=proceso.seleccion), catalogo,
        ).resultado
        validacion_final = evento and evento.accion == "validar_pago_demo"
        if not inventario.stock.disponible:
            return actualizar(
                state, estado="rechazado" if validacion_final else "abastecimiento",
                motivos=["stock_insuficiente"], alternativas=inventario.alternativas,
            )
        if validacion_final:
            return actualizar(state, estado="confirmado", motivos=[], alternativas={},
                              referencia_pago=evento.referencia_pago)
        return {"ruta": "cotizar"}

    def cotizar(state):
        proceso = state["proceso"]
        rango = proceso.requerimiento.rango
        propuesta = agente(A3Cotizacion).run(EntradaCotizacion(
            **contexto, solicitud=CotizacionRequest(
                seleccion=proceso.seleccion, maximo_centimos=rango.maximo_centimos,
            ),
        ), catalogo).resultado
        fuera_de_rango = (
            propuesta.sobre_presupuesto or propuesta.total_centimos < rango.minimo_centimos
        )
        sin_rtx = rango.solo_rtx and not any(sku.startswith("GPU-RTX") for sku in proceso.seleccion)
        if fuera_de_rango or sin_rtx:
            return actualizar(state, estado="sin_cotizacion",
                              motivos=["sin_configuracion_en_rango"])
        return actualizar(state, estado="cotizacion_enviada", cotizacion=propuesta,
                          motivos=[], alternativas={})

    def pedido(state):
        proceso = state["proceso"]
        borrador = agente(A7Pedidos).run(EntradaPedido(
            **contexto, confirmar_borrador=True, solicitud=PedidoDemoRequest(
                cliente=alias, seleccion=proceso.seleccion, canal="web",
            ),
        ), catalogo, registro).resultado.pedido
        lectura = agente(A8Seguimiento).run(
            EntradaSeguimiento(**contexto, clave=borrador.clave), registro,
        ).resultado
        if not lectura.encontrado:
            raise TransicionInvalida("Borrador no localizado")
        return actualizar(state, estado="pago_pendiente", pedido=borrador.clave,
                          vence_pago=ahora + PLAZO_PAGO_SEGUNDOS)

    def pago(state):
        proceso, evento = state["proceso"], state["evento"]
        comparacion = agente(A6Pagos).run(EntradaPago(
            **contexto, solicitud=ComparacionPagoRequest(
                total_centimos=proceso.cotizacion.total_centimos,
                pagado_centimos=evento.pagado_centimos,
            ),
        )).resultado
        return actualizar(state, estado="revision_pago", pago=comparacion,
                          pagado_centimos=evento.pagado_centimos, motivos=comparacion.motivos,
                          comprobante=evento.comprobante)

    def cerrar(state):
        evento, proceso = state["evento"], state["proceso"]
        if evento is None or state["ruta"] != "cerrar":
            return {}
        destinos = {
            "declinar": ("declinada", []),
            "sin_abastecimiento": ("sin_cotizacion", ["abastecimiento_no_viable"]),
            "observar_pago": ("pago_pendiente", ["regularizar_pago"]),
            "rechazar": ("rechazado", ["rechazo_manual"]),
        }
        if evento.accion not in destinos or proceso.estado in ("confirmado", "rechazado"):
            return {}
        estado, motivos = destinos[evento.accion]
        return actualizar(state, estado=estado, motivos=motivos)

    grafo = StateGraph(EstadoGrafo)
    nodos = {"analizar": analizar, "compatibilidad": compatibilidad, "stock": stock,
             "cotizar": cotizar, "pedido": pedido, "pago": pago, "cerrar": cerrar}
    grafo.add_node("enrutar", enrutar)
    grafo.add_edge(START, "enrutar")
    for nombre, funcion in nodos.items():
        grafo.add_node(nombre, funcion)
    grafo.add_conditional_edges("enrutar", lambda state: state["ruta"], list(nodos))
    for nombre, destinos in {
        "analizar": ["compatibilidad", "cerrar"], "compatibilidad": ["stock", "cerrar"],
        "stock": ["cotizar", "cerrar"],
    }.items():
        grafo.add_conditional_edges(nombre, lambda state: state["ruta"], destinos)
    for nombre in ("cotizar", "pedido", "pago"):
        grafo.add_edge(nombre, "cerrar")
    grafo.add_edge("cerrar", END)
    return grafo.compile()
