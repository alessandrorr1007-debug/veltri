"""Filtros y presupuesto reproducibles para el asesor comercial."""

import re

from src.schemas.conversacion import Preferencias
from src.tools.armador import armar
from src.tools.catalogo import Catalogo

_MONTO = r"(?:[0-9]{1,3}(?:[., ][0-9]{3})+|[0-9]{3,6})(?:[.,][0-9]{2})?"
_PRESUPUESTO = re.compile(
    rf"(?:presupuesto(?:\s+(?:a|de|es|hasta))?\s*|(?:hasta|desde|aumenta a|baja a)\s+"
    rf"|s/\s*)({_MONTO})(?![0-9]|[.,][0-9])|\b({_MONTO})\s+soles\b"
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


def comparar(catalogo, texto, anterior):
    """Describe referencias al armado anterior y SKU exactos sin inferir rendimiento."""
    from src.tools.consulta_comercial import formatear_soles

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
