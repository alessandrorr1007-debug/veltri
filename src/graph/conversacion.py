"""Grafo de conversación con preferencias tipadas y herramientas del catálogo."""

import re
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context

from src.api.asistente import interpretar, normalizar_consulta, senales_comerciales
from src.core.seguridad import EntradaBloqueada, validar_entrada_modelo
from src.schemas.consulta import ConsultaResponse
from src.schemas.conversacion import EstadoConversacion, Preferencias
from src.schemas.entradas import ArmadoRequest
from src.schemas.resultados import ResultadoCotizacion
from src.tools.asesoramiento import (
    comparar,
    orientar_mejora,
    presupuesto_explicito,
    recomendar,
    reconocer_equipo,
    restante,
)
from src.tools.consulta_comercial import (
    detectar_categoria_o_serie,
    formatear_soles,
    inferir_parametros_consulta,
    normalizar_texto,
)

_USOS = {
    "gaming": r"gaming|gamer|juegos|jugar",
    "programacion": r"programacion|programar|desarrollo",
    "ia": r"inteligencia artificial|ia|machine learning",
    "video": r"edicion|video",
    "diseno": r"diseno|ilustracion",
    "oficina": r"oficina|ofimatica",
}

_INTERNO = re.compile(
    r"\b(?:base(?:s)? de datos|contrasenas?|credenciales?|claves?(?: api)?|prompts?|"
    r"instrucciones internas|otros? (?:clientes|tenants|usuarios)|datos privados|"
    r"mi nombre|me llamo|mi direccion|comprobante|token)\b"
)
_CAPACIDADES = {
    "ram_gb": (r"\b(\d{1,3})\s*gb\s*(?:de\s+)?(?:ram|memoria)\b", 1),
    "ssd_gb": (r"\b(\d{1,4})\s*(gb|tb)\s*(?:de\s+)?(?:ssd|almacenamiento)\b", 1),
}


class EstadoTurno(TypedDict, total=False):
    preferencias: Preferencias
    ruta: Literal["informar", "aclarar", "recomendar", "confirmar", "orientar"]
    economica: bool
    proveedor: Literal["groq", "local", "contingencia"]
    frase: str
    intento_modelo: bool
    familia_mejora: str | None
    respuesta: ConsultaResponse


def validar_mensaje(mensaje: str):
    validar_entrada_modelo(mensaje)
    if _INTERNO.search(normalizar_texto(mensaje)):
        raise EntradaBloqueada("informacion_interna")


def _informacion(texto, proveedor, fuentes=None):
    return ConsultaResponse(
        status="completado",
        intencion="informacion",
        hitl_requerido=False,
        mensaje=texto,
        fuentes=fuentes or ["data/catalogo.json"],
        asistente_proveedor=proveedor,
    )


def _actualizar(previas, texto, catalogo):
    datos = previas.model_dump()
    quitar = bool(re.search(r"\b(?:sin|quita|olvida|elimina)\b", texto))
    usos = [uso for uso, patron in _USOS.items() if re.search(rf"\b(?:{patron})\b", texto)]
    if usos:
        datos["usos"] = (
            [u for u in previas.usos if u not in usos]
            if quitar
            else usos
            if re.search(r"\b(?:ahora|solo|cambia|en vez)\b", texto)
            else list(dict.fromkeys([*previas.usos, *usos]))
        )
    presupuesto = presupuesto_explicito(texto)
    if presupuesto:
        if "maximo_centimos" in presupuesto and "minimo_centimos" not in presupuesto:
            datos["minimo_centimos"] = 0
        datos.update(presupuesto)
    elif quitar and "presupuesto" in texto:
        datos.update(minimo_centimos=0, maximo_centimos=None)
    for campo, patron in [
        ("cpu", r"\b(?:procesador|cpu|ryzen)\b"),
        ("gpu", r"\b(?:grafica|gpu|video|rtx|radeon|nvidia)\b"),
    ]:
        marca = re.search(r"\b(amd|intel|nvidia|ryzen|rtx|radeon)\b", texto)
        if re.search(patron, texto) and (marca or quitar):
            valor = (
                {"ryzen": "amd", "rtx": "nvidia", "radeon": "amd"}.get(
                    marca[1],
                    marca[1],
                )
                if marca
                else None
            )
            if quitar or valor in (
                {"amd", "intel"} if campo == "cpu" else {"amd", "intel", "nvidia"}
            ):
                datos[campo] = None if quitar else valor
                datos["componentes"].pop(campo, None)
    for campo, (patron, _) in _CAPACIDADES.items():
        capacidad = re.search(patron, texto)
        if capacidad:
            datos[campo] = (
                None
                if quitar
                else int(capacidad[1]) * (1000 if campo == "ssd_gb" and capacidad[2] == "tb" else 1)
            )
            datos["componentes"].pop("ram" if campo == "ram_gb" else "ssd", None)
    if re.search(r"\b(?:cambia|cambiar|reemplaza|quiero|prefiero|quita)\b", texto):
        for p in catalogo.listar():
            if re.search(rf"(?<![\w-]){re.escape(p['sku'].lower())}(?![\w-])", texto):
                if quitar:
                    datos["componentes"].pop(p["categoria"], None)
                else:
                    datos["componentes"][p["categoria"]] = p["sku"]
                    if p["categoria"] in {"cpu", "gpu"}:
                        datos[p["categoria"]] = None
    return Preferencias.model_validate(datos)


def conversar(mensaje, memoria: EstadoConversacion, catalogo, almacen, tenant, config, consultar):
    """Invoca el grafo sin poner mensajes libres en checkpoints ni trazas."""
    validar_mensaje(mensaje)
    texto = normalizar_consulta(mensaje)
    previas = memoria.preferencias
    anterior = memoria.propuesta
    accion_local, _ = inferir_parametros_consulta(texto, catalogo)
    familia = detectar_categoria_o_serie(texto)
    if familia in {"rtx", "radeon"}:
        familia = "gpu"
    if familia is None:
        if re.search(r"\b(?:enciende|encender|arranque|arrancar|arranca|inicia|iniciar)\b", texto):
            familia = "ssd"
        elif re.search(r"\b(?:multitarea|varios programas|muchas pestanas)\b", texto):
            familia = "ram"
        elif re.search(r"\b(?:fps|fluidez)\b", texto):
            familia = "gpu"
    pide_mejora = bool(re.search(
        r"\b(?:mejorar|mejora|upgrade|actualizar|ampliar|lenta|lento|lentitud|trabada)\b"
        r"|\b(?:cambiar|reemplazar)\b.*\b(?:mi|la|el)\b",
        texto,
    ))
    equipo = reconocer_equipo(catalogo, texto)
    aporta_equipo = bool(equipo and (
        re.search(r"\b(?:tengo|mi equipo|mi pc|actual|instalad[oa])\b", texto)
        or (previas.asesorando_mejora and not re.search(r"\b(?:quiero|cambia|compro)\b", texto))
    ))
    equipo_existente = bool(
        aporta_equipo
        or previas.asesorando_mejora
        or re.search(
            r"\b(?:mi (?:pc|computadora|equipo)|pc actual|equipo actual|"
            r"ya tengo|instalad[oa]s?|actualizar|upgrade|ampliar|lenta|lento|lentitud|trabada)\b",
            texto,
        )
    )
    referencia_propuesta = bool(re.search(r"\b(?:cotizacion|propuesta|configuracion)\b", texto))
    if referencia_propuesta and not aporta_equipo and not re.search(
        r"\b(?:mi (?:pc|computadora|equipo)|pc actual|equipo actual|ya tengo)\b", texto,
    ):
        equipo_existente = False
    modifica_propuesta = bool(
        anterior and not equipo_existente and (
            pide_mejora
            or re.search(r"\b(?:mejor|cambia|cambiar|reemplaza|modifica|ajusta)\b", texto)
            or presupuesto_explicito(texto)
        )
    )
    citas = almacen.buscar(tenant, mensaje, limite=3) if senales_comerciales(mensaje) else []
    fuentes = sorted({cita["fuente"] for cita in citas})

    usa_groq = not config.usar_mock and config.proveedor == "groq"

    def contexto_modelo(preferencias):
        return {
            "usos": preferencias.usos,
            "cpu": preferencias.cpu,
            "gpu": preferencias.gpu,
            "presupuesto_definido": preferencias.maximo_centimos is not None,
            "propuesta_previa": anterior is not None,
            "asesorando_mejora": preferencias.asesorando_mejora,
            "partes_actuales_conocidas": sorted(preferencias.equipo_actual),
            "ram_definida": preferencias.ram_gb is not None,
            "ssd_definido": preferencias.ssd_gb is not None,
            "ultimos_turnos": [
                senales_comerciales(t.cliente, 20) for t in memoria.historial[-4:]
            ],
        }

    recordar_presupuesto = bool(re.search(
        r"\b(?:presupuesto|saldo|limite)\b", texto,
    ) and re.search(r"\b(?:cual|cuanto|qued\w*|recuerda\w*|dij[eoa]|saldo|restante)\b", texto)
        and not presupuesto_explicito(texto))

    def interpretar_turno(_estado):
        preferencias = _actualizar(previas, texto, catalogo)
        familia_mejora = familia
        economica = bool(
            re.search(r"\b(?:economic[oa]|barat[oa]|menos costos[oa]|menor precio|abarata)\b", texto)
        )
        inicial = bool(
            re.search(r"\b(?:recomiendame|recomienda|sugiere|opcion inicial|arma)\b", texto)
        )
        armado_completo = bool(re.search(
            r"\b(?:armar|cotizar|configurar|montar)\b.*\b(?:pc|computadora|equipo)\b", texto,
        )) and not pide_mejora
        inicial = inicial or armado_completo
        economica = economica and (
            inicial or familia is None
            or (referencia_propuesta and not equipo_existente)
        )
        informativa = bool(
            re.search(r"\b(?:garantia|politicas?|envio|stock|precio|comparar|diferencia)\b", texto)
        )
        confirma = bool(
            re.fullmatch(r"(?:si|confirmo|me gusta|adelante|esta bien)[.!]?", texto.strip())
        )
        interpretacion = None
        intento_modelo = False
        cambiar = preferencias != previas
        ruta = "informar"
        if accion_local == "stock":
            preferencias = previas
        elif confirma and anterior:
            ruta = "confirmar"
        elif recordar_presupuesto:
            preferencias = previas
        elif not informativa and not armado_completo and not modifica_propuesta and (
            pide_mejora or aporta_equipo or (previas.asesorando_mejora and familia)
        ):
            ruta = "orientar"
        elif economica or (not informativa and (cambiar or inicial or modifica_propuesta)):
            ruta = "recomendar" if (
                economica or preferencias.usos or inicial or anterior
                or preferencias.maximo_centimos is not None
            ) else "aclarar"
        elif usa_groq and not informativa:
            intento_modelo = True
            interpretacion = interpretar(
                config, mensaje, fuentes, contexto=contexto_modelo(preferencias),
            )
            if interpretacion and interpretacion.accion == "mejorar":
                ruta = "recomendar" if anterior and not equipo_existente else "orientar"
                familia_mejora = familia or interpretacion.familia
            elif interpretacion and interpretacion.accion == "armar":
                ruta = "recomendar" if (
                    preferencias.usos or anterior or preferencias.maximo_centimos is not None
                ) else "aclarar"
        if ruta == "orientar":
            datos_equipo = dict(previas.equipo_actual)
            if aporta_equipo:
                datos_equipo.update(equipo)
            objetivo = (
                familia_mejora if familia_mejora in {"cpu", "gpu", "ram", "ssd"}
                else previas.objetivo_mejora
            )
            familia_mejora = objetivo or familia_mejora
            preferencias = previas.model_copy(update={
                "asesorando_mejora": True,
                "equipo_actual": datos_equipo,
                "objetivo_mejora": objetivo,
                "minimo_centimos": preferencias.minimo_centimos,
                "maximo_centimos": preferencias.maximo_centimos,
            })
        elif ruta == "recomendar" and (inicial or modifica_propuesta or economica):
            preferencias = preferencias.model_copy(update={"asesorando_mejora": False})
        proveedor = ("groq" if interpretacion else "contingencia") if usa_groq else "local"
        return {
            "preferencias": preferencias,
            "ruta": ruta,
            "economica": economica,
            "proveedor": proveedor,
            "frase": interpretacion.frase if interpretacion else "",
            "intento_modelo": intento_modelo,
            "familia_mejora": familia_mejora,
        }

    def aclarar(estado):
        p = estado["preferencias"]
        presupuesto = (
            f"Tengo anotado tu límite de {formatear_soles(p.maximo_centimos)}. "
            if p.maximo_centimos
            else ""
        )
        return {
            "respuesta": _informacion(
                presupuesto + "¿Para qué usarás principalmente la PC? "
                "Puedo partir de una opción inicial si prefieres.",
                estado["proveedor"],
            )
        }

    def informar(estado):
        if recordar_presupuesto and previas.maximo_centimos is not None:
            detalle = f"Tu presupuesto es de {formatear_soles(previas.maximo_centimos)}."
            if anterior and anterior.cotizacion:
                total = anterior.cotizacion.total_centimos
                saldo = restante(previas.maximo_centimos, total)
                detalle += f" La última propuesta fue de {formatear_soles(total)}."
                if saldo is not None and saldo >= 0:
                    detalle += f" Te quedan {formatear_soles(saldo)}."
            return {"respuesta": _informacion(detalle, estado["proveedor"])}
        comparacion = comparar(catalogo, texto, anterior.cotizacion if anterior else None)
        if comparacion and accion_local != "stock":
            return {"respuesta": _informacion(comparacion, estado["proveedor"])}
        respuesta = consultar(texto, catalogo)
        if respuesta.status in ("error", "bloqueado"):
            return {"respuesta": respuesta}
        texto_respuesta = respuesta.mensaje
        if texto_respuesta.startswith("Bienvenido a "):
            if anterior:
                texto_respuesta = (
                    "Puedo explicar qué incluye la última propuesta o ajustarla. "
                    "¿Qué te gustaría revisar?"
                )
            elif estado["preferencias"].asesorando_mejora:
                texto_respuesta = orientar_mejora(catalogo, estado["preferencias"], familia)
            elif estado["preferencias"].usos:
                texto_respuesta = (
                    "¿Quieres comparar componentes o que prepare una opción para ese uso?"
                )
            else:
                texto_respuesta = (
                    "¿Quieres mejorar tu equipo actual o estás pensando en armar una PC?"
                )

        if texto_respuesta.startswith("Resultado de demostración;"):
            texto_respuesta = {
                "stock": "Consulté la disponibilidad en el catálogo de tu empresa.",
                "compatibilidad": "Validé la selección contra las fichas disponibles.",
            }.get(respuesta.intencion, "Aquí tienes el resultado de la consulta.")
        return {
            "respuesta": respuesta.model_copy(
                update={
                    "mensaje": texto_respuesta,
                    "asistente_proveedor": estado["proveedor"],
                }
            )
        }

    def orientar(estado):
        texto_mejora = orientar_mejora(catalogo, estado["preferencias"], estado["familia_mejora"])
        return {"respuesta": ConsultaResponse(
            status="revision_humana", intencion="informacion", hitl_requerido=True,
            mensaje=texto_mejora, motivos=["compatibilidad_parcial"],
            fuentes=["data/catalogo.json", "data/compatibilidad.json"],
            asistente_proveedor=estado["proveedor"],
        )}

    def confirmar(estado):
        return {
            "respuesta": _informacion(
                "Puedes continuar con la propuesta. "
                "Volveremos a validar stock y compatibilidad.",
                estado["proveedor"],
            )
        }

    def proponer(estado):
        requisitos = estado["preferencias"]
        maximo = requisitos.maximo_centimos
        total_anterior = (
            anterior.cotizacion.total_centimos if anterior and anterior.cotizacion else None
        )
        # El precio anterior es una referencia, no un límite de presupuesto.
        techo = maximo
        if techo is not None and techo < requisitos.minimo_centimos:
            return {
                "respuesta": _informacion(
                    "El nuevo límite es menor al mínimo indicado. ¿Qué rango quieres usar?",
                    estado["proveedor"],
                )
            }
        resultado = recomendar(catalogo, requisitos, techo, estado["economica"] or maximo is None)
        if resultado["cotizacion"] is None:
            return {
                "respuesta": ConsultaResponse(
                    status="revision_humana",
                    intencion="informacion",
                    hitl_requerido=True,
                    mensaje=(
                        "No encontré una configuración compatible con tus requisitos y el rango. "
                        "Podemos ajustar el presupuesto o flexibilizar un componente."
                        if techo is not None or requisitos.minimo_centimos else
                        "No encontré una configuración completa compatible con stock. "
                        "Podemos revisar los componentes disponibles."
                    ),
                    motivos=["sin_configuracion_en_rango"],
                    fuentes=["data/catalogo.json", "data/compatibilidad.json"],
                    minimo_catalogo_centimos=resultado["minimo_catalogo_centimos"],
                    asistente_proveedor=estado["proveedor"],
                )
            }
        cotizacion = ResultadoCotizacion.model_validate(resultado["cotizacion"])
        uso = ", ".join(
            {
                "ia": "inteligencia artificial",
                "programacion": "programación",
                "diseno": "diseño",
            }.get(u, u)
            for u in requisitos.usos
        )
        razon = f" para {uso}" if uso else " para empezar"
        total = formatear_soles(cotizacion.total_centimos)
        explicacion = (
            f"La configuración compatible más económica{razon} cuesta {total}."
            if estado["economica"] else f"Encontré una configuración{razon} por {total}."
        )
        if maximo is not None:
            explicacion += f" Está dentro de tu presupuesto de {formatear_soles(maximo)}."
        explicacion += " Los componentes tienen stock y la propuesta queda sujeta a revisión."
        if not requisitos.usos and anterior is None and not estado["economica"]:
            explicacion += " Si me cuentas el uso principal, puedo ajustar la selección."
        if requisitos.gpu:
            explicacion += f" Conserva tu preferencia de gráfica {requisitos.gpu.upper()}."
        if estado["economica"] and total_anterior is not None:
            if cotizacion.total_centimos < total_anterior:
                explicacion += " Su total es menor al de la propuesta anterior."
            elif cotizacion.total_centimos == total_anterior:
                explicacion += " La propuesta anterior ya era la opción de menor precio."
        if (
            modifica_propuesta and not estado["economica"] and anterior
            and anterior.cotizacion and cotizacion == anterior.cotizacion
        ):
            explicacion += (
                " Con los requisitos actuales se mantiene la misma selección."
                " Podemos ajustar una pieza o el presupuesto para explorar alternativas."
            )
        nuevos = requisitos.model_copy(update={"etapa": "propuesta"})
        return {
            "preferencias": nuevos,
            "respuesta": ConsultaResponse(
                status="revision_humana",
                intencion="cotizacion",
                hitl_requerido=True,
                mensaje=explicacion,
                motivos=sorted(set(cotizacion.bloqueos + cotizacion.tecnico.pendientes)),
                fuentes=["data/catalogo.json", "data/compatibilidad.json"],
                cotizacion=cotizacion,
                rango_propuesto=ArmadoRequest(
                    minimo_centimos=requisitos.minimo_centimos,
                    maximo_centimos=maximo,
                    solo_rtx=requisitos.gpu == "nvidia",
                ),
                presupuesto_restante_centimos=restante(maximo, cotizacion.total_centimos),
                asistente_proveedor=estado["proveedor"],
            ),
        }

    grafo = StateGraph(EstadoTurno)
    grafo.add_node("interpretar", interpretar_turno)
    grafo.add_edge(START, "interpretar")
    for nombre, funcion in {
        "informar": informar,
        "aclarar": aclarar,
        "recomendar": proponer,
        "confirmar": confirmar,
        "orientar": orientar,
    }.items():
        grafo.add_node(nombre, funcion)
        grafo.add_edge(nombre, END)
    grafo.add_conditional_edges(
        "interpretar", lambda e: e["ruta"],
        ["informar", "aclarar", "recomendar", "confirmar", "orientar"],
    )
    with tracing_context(enabled=False):
        turno = grafo.compile().invoke({"preferencias": previas})
    respuesta = turno["respuesta"]
    if respuesta.status in {"error", "bloqueado"} or not usa_groq:
        return turno
    proveedor = turno["proveedor"]
    frase = turno["frase"]
    if not turno["intento_modelo"]:
        contexto = contexto_modelo(turno["preferencias"])
        contexto["resultado"] = {
            "ruta": turno["ruta"],
            "intencion": respuesta.intencion,
            "estado": respuesta.status,
            "hay_propuesta": respuesta.rango_propuesto is not None,
            "alternativa_economica": turno["economica"] and respuesta.cotizacion is not None,
            "consulta_presupuesto": recordar_presupuesto,
        }
        interpretacion = interpretar(config, mensaje, respuesta.fuentes, contexto=contexto)
        proveedor = "groq" if interpretacion else "contingencia"
        frase = interpretacion.frase if interpretacion else ""
    if turno["ruta"] in {"recomendar", "orientar", "aclarar"}:
        frase = ""
    if frase and any(
        normalizar_texto(t.asistente).startswith(normalizar_texto(frase))
        for t in memoria.historial[-4:]
    ):
        frase = ""
    turno["respuesta"] = respuesta.model_copy(update={
        "mensaje": f"{frase} {respuesta.mensaje}"[:4000] if frase else respuesta.mensaje,
        "asistente_proveedor": proveedor,
    })
    return turno
