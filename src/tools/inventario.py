"""Stock, alternativas y cálculo de saldos de inventario sintético."""

from typing import Any

from src.tools.catalogo import Catalogo


def comprobar_stock(catalogo: Catalogo, cantidades: dict[str, int]) -> dict[str, Any]:
    """Agrega faltantes por SKU y cantidad; stock cero siempre bloquea."""
    lineas = catalogo.lineas(cantidades)
    faltantes = [{"sku": linea["sku"], "solicitado": linea["cantidad"],
                  "disponible": catalogo.obtener(linea["sku"])["stock"],
                  "motivo": "stock_insuficiente"}
                 for linea in lineas
                 if catalogo.obtener(linea["sku"])["stock"] < linea["cantidad"]]
    return {"disponible": not faltantes, "hitl_requerido": bool(faltantes),
            "faltantes": faltantes, "fuente": "data/catalogo.json"}


def alternativas(catalogo: Catalogo, sku: str) -> list[str]:
    """Sugiere misma categoría y socket/RAM; no aprueba una sustitución."""
    original = catalogo.obtener(sku)
    spec = original["especificaciones"]
    return [p["sku"] for p in catalogo.listar(original["categoria"])
            if p["sku"] != sku and p["stock"] > 0
            and all(p["especificaciones"].get(k) == spec[k]
                    for k in ("socket", "ram_tipo") if k in spec)]


def existencias_tras_pedido(catalogo: Catalogo, cantidades: dict[str, int]) -> list[dict[str, Any]]:
    """Devuelve fichas nuevas con el saldo. La transacción pertenece al almacén."""
    if not comprobar_stock(catalogo, cantidades)["disponible"]:
        raise ValueError("Stock insuficiente")
    productos = []
    for sku, cantidad in cantidades.items():
        producto = catalogo.obtener(sku)
        producto["stock"] -= cantidad
        productos.append(producto)
    return productos
