"""Filtros y presupuesto reproducibles para el asesor comercial."""

import re
from difflib import SequenceMatcher

from src.schemas.conversacion import Preferencias
from src.tools.armador import armar
from src.tools.catalogo import Catalogo
from src.tools.consulta_comercial import formatear_soles

_ALIAS = {"compu": "computadora", "ordenador": "computadora", "mother": "placa",
          "mobo": "placa", "nose": "desconozco", "qe": "que", "q": "que"}


def corregir_terminos(texto: str, vocabulario: frozenset[str]) -> str:
    """Corrige una palabra comercial solo con una coincidencia cercana e inequívoca."""
    def corregir(m: re.Match[str]) -> str:
        palabra = m[0]
        if palabra in _ALIAS:
            return _ALIAS[palabra]
        if palabra in vocabulario or len(palabra) < 5:
            return palabra
        candidatos = [
            (SequenceMatcher(None, palabra, termino).ratio(), termino)
            for termino in vocabulario
            if abs(len(termino) - len(palabra)) <= 1 and len(termino) >= 5
        ]
        mejores = sorted((p for p in candidatos if p[0] >= 0.86), reverse=True)
        if mejores and (len(mejores) == 1 or mejores[0][0] - mejores[1][0] >= 0.04):
            return mejores[0][1]
        return palabra

    return re.sub(r"(?<![\w-])[a-z]+(?![\w-])", corregir, texto)


_MONTO = r"(?:[0-9]{1,3}(?:[., ][0-9]{3})+|[0-9]{3,6})(?:[.,][0-9]{2})?"
_PRESUPUESTO = re.compile(
    rf"(?:presupuesto(?:\s+(?:a|de|es|hasta))?\s*|(?:hasta|desde|aumenta a|baja a)\s+"
    rf"|s/\s*|mejor\s+(?:de|a)\s+)({_MONTO})(?![0-9]|[.,][0-9])"
    rf"|\b({_MONTO})\s*(?:soles\b|so\b|s/(?!\w))"
)
_RANGO = re.compile(
    rf"\b(?:entre|de)\s+(?:s/\s*)?({_MONTO})\s+(?:y|a)\s+(?:s/\s*)?({_MONTO})"
    r"(?![0-9]|[.,][0-9])"
)


def _centimos(monto: str) -> int:
    decimal = re.search(r"[.,]([0-9]{2})$", monto)
    entero = monto[:decimal.start()] if decimal else monto
    return int(re.sub(r"[., ]", "", entero)) * 100 + (int(decimal[1]) if decimal else 0)


def presupuesto_explicito(texto: str) -> dict[str, int | None]:
    """Interpreta importes y rangos en soles, con separadores locales o internacionales."""
    rango = _RANGO.search(texto)
    if rango:
        return {"minimo_centimos": _centimos(rango[1]), "maximo_centimos": _centimos(rango[2])}
    importes = list(_PRESUPUESTO.finditer(texto))
    if not importes:
        return {}
    ultimo = importes[-1]
    minimo = re.search(r"\b(?:desde|minimo|a mas)\b", texto)
    campo = "minimo_centimos" if minimo else "maximo_centimos"
    return {campo: _centimos(ultimo[1] or ultimo[2])}


def recomendar(catalogo: Catalogo, requisitos: Preferencias, techo: int | None, economica: bool):
    """Filtra el catálogo autorizado y busca una combinación completa."""
    minima_ram, minimo_ssd = 0, 0
    if set(requisitos.usos) & {"ia", "video", "diseno", "programacion"}:
        minima_ram = 16
        minimo_ssd = 500

    def cumple(producto):
        categoria = producto["categoria"]
        sku, ficha = producto["sku"], producto["especificaciones"]
        esperado = requisitos.componentes.get(categoria)
        if esperado and esperado != sku:
            return False
        if categoria == "cpu" and requisitos.cpu:
            return sku.startswith(f"CPU-{requisitos.cpu.upper()}-")
        if categoria == "gpu" and requisitos.gpu:
            return sku.startswith(
                {"nvidia": "GPU-RTX", "amd": "GPU-RX", "intel": "GPU-ARC"}[requisitos.gpu]
            )
        if categoria == "ram":
            return ficha["capacidad_total_gb"] >= (requisitos.ram_gb or minima_ram)
        if categoria == "ssd":
            return ficha["capacidad_gb"] >= (requisitos.ssd_gb or minimo_ssd)
        return True

    filtrado = Catalogo(productos=[p for p in catalogo.listar() if cumple(p)])
    return armar(filtrado, requisitos.minimo_centimos, techo, elegir_menor=economica)


def limite_propuesta(maximo: int | None, anterior: int | None, economica: bool) -> int | None:
    if economica and anterior is not None:
        return min(maximo if maximo is not None else anterior, anterior - 1)
    return maximo


def restante(maximo: int | None, total: int) -> int | None:
    return None if maximo is None else maximo - total


def reconocer_equipo(catalogo: Catalogo, texto: str) -> dict[str, str]:
    """Vincula referencias inequívocas con fichas del tenant."""
    encontrados = {}
    for producto in catalogo.listar():
        sku = producto["sku"]
        referencia = re.escape(sku.lower()).replace(r"\-", r"[-\s]+")
        if re.search(rf"(?<![\w-]){referencia}(?![\w-])", texto):
            encontrados[producto["categoria"]] = sku
    return encontrados


def orientar_mejora(catalogo: Catalogo, preferencias: Preferencias, familia: str | None) -> str:
    """Orienta con fichas del tenant y explicita el alcance de las comprobaciones parciales."""
    actual = preferencias.equipo_actual
    placa = next((p for p in catalogo.listar("placa") if p["sku"] == actual.get("placa")), None)
    if familia == "gpu" and ("fuente" not in actual or "gabinete" not in actual):
        faltan = [n for n in ("fuente", "gabinete") if n not in actual]
        return (
            "Para una gráfica, conviene comprobar los conectores de alimentación "
            "y el espacio disponible. ¿Qué modelo de " + " y ".join(faltan) + " tienes?"
        )
    if familia in {"cpu", "ram", "ssd"} and placa:
        ficha = placa["especificaciones"]
        if familia == "cpu":
            def filtro(p):
                plataforma = catalogo.reglas["sockets"].get(p["socket"], {})
                return p["socket"] == ficha["socket"] and ficha["chipset"] in plataforma.get(
                    "chipsets", [],
                )
            revision = "Confirma la versión de BIOS y el soporte del fabricante."
        elif familia == "ram":
            def filtro(p):
                return (
                    p["ram_tipo"] == ficha["ram_tipo"]
                    and p["modulos"] <= ficha["ranuras_ram"]
                    and p["capacidad_total_gb"] <= ficha["ram_max_gb"]
                )
            revision = (
                "Verifica las ranuras libres y la capacidad instalada antes de combinar módulos."
            )
        else:
            def filtro(p):
                return p["interfaz"] in ficha["interfaces_ssd"]
            revision = "Confirma el formato físico y que haya una ranura libre."
        opciones = [
            p for p in catalogo.listar(familia)
            if p["stock"] > 0 and p["sku"] != actual.get(familia) and filtro(p["especificaciones"])
            and (
                preferencias.maximo_centimos is None
                or p["precio_centimos"] <= preferencias.maximo_centimos
            )
        ]
        if opciones:
            producto = min(opciones, key=lambda p: (p["precio_centimos"], p["sku"]))
            return (
                f"Para tu placa {placa['sku']}, el catálogo muestra {producto['sku']} "
                f"por {formatear_soles(producto['precio_centimos'])} como candidato con stock. "
                + revision
            )
        return (
            f"No encontré una opción de {familia.upper()} con stock que cumpla "
            f"las comprobaciones de la placa {placa['sku']} y el límite indicado. " + revision
        )
    if not placa:
        detalle = {
            "ssd": "Para evaluar si cambiar el almacenamiento ayudaría, revisemos sus interfaces.",
            "ram": "Para ampliar la memoria, revisemos el tipo y las ranuras libres.",
            "cpu": "Para actualizar el procesador, primero hay que revisar el socket y la BIOS.",
        }.get(familia, "La placa base permite acotar qué mejoras se pueden instalar.")
        return detalle + " ¿Cuál es el modelo exacto de tu placa base o de tu equipo?"
    if familia == "gpu":
        return (
            f"Ya tengo la placa {placa['sku']}, la fuente y el gabinete. "
            "Para elegir una gráfica hay que validar también consumo, conectores y espacio "
            "de la combinación completa. ¿Qué aplicación o juego quieres que funcione mejor?"
        )
    return (
        f"Con la placa {placa['sku']} puedo revisar memoria, procesador y almacenamiento. "
        "¿Dónde notas más la demora: al encender, al usar varios programas o al jugar?"
    )


def comparar(catalogo, texto, anterior):
    """Describe referencias al armado anterior y SKU exactos sin inferir rendimiento."""
    productos = catalogo.listar()
    seleccionados = {linea.sku for linea in anterior.lineas} if anterior else set()
    referencia = r"\b(?:anterior|recomendad[oa]|elegid[oa]|propuesta|incluia)\b"
    elegir_anterior = re.search(referencia, texto)
    familias = {
        "grafica": "gpu",
        "gpu": "gpu",
        "procesador": "cpu",
        "cpu": "cpu",
        "ram": "ram",
        "ssd": "ssd",
    }
    categorias = {
        categoria for nombre, categoria in familias.items() if re.search(rf"\b{nombre}\b", texto)
    }
    resultado = []
    for producto in productos:
        sku = producto["sku"]
        if re.search(rf"(?<![\w-]){re.escape(sku.lower())}(?![\w-])", texto) or (
            elegir_anterior
            and sku in seleccionados
            and (not categorias or producto["categoria"] in categorias)
        ):
            resultado.append(producto)
    if not resultado:
        return None
    detalles = [
        f"{p['sku']}: {formatear_soles(p['precio_centimos'])}, {p['stock']} en stock"
        for p in resultado[:8]
    ]
    seleccion = "El catálogo de tu empresa indica: " + "; ".join(detalles) + "."
    return seleccion + " Las fichas sintéticas no permiten estimar rendimiento real."
