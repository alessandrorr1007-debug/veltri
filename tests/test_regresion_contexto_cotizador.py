"""Regresiones del cotizador conversacional en los tres catálogos sembrados."""

import pytest

from src.config import Configuracion
from src.graph.conversacion import conversar
from src.plataforma import Plataforma
from src.schemas.conversacion import EstadoConversacion, Preferencias
from src.tools.armador import armar
from src.tools.asesoramiento import presupuesto_explicito
from src.tools.consulta_comercial import inferir_parametros_consulta

TENANTS = ("veltri", "andina", "pacifico")


class AlmacenVacio:
    """Aísla el enrutamiento de servicios externos sin sustituir el catálogo."""

    def buscar(self, tenant, mensaje, limite):
        assert tenant in TENANTS
        return []


@pytest.fixture(scope="module")
def plataforma(tmp_path_factory):
    p = Plataforma(tmp_path_factory.mktemp("cotizador") / "demo.db", AlmacenVacio())
    p.sembrar()
    return p


@pytest.fixture(params=TENANTS)
def escenario(plataforma, request):
    tenant = request.param
    catalogo = plataforma.catalogo(tenant)

    def turno(texto, memoria):
        def inesperado(*args):
            pytest.fail("La intención debía resolverse sin recurrir a una consulta genérica")

        return conversar(
            texto, memoria, catalogo, plataforma.almacen, tenant,
            Configuracion(usar_mock=True), inesperado,
        )

    return catalogo, turno


def memoria_de(resultado):
    return EstadoConversacion(
        preferencias=resultado["preferencias"],
        propuesta=resultado["respuesta"] if resultado["respuesta"].cotizacion else None,
        ultima_respuesta=resultado["respuesta"],
    )


def verificar_catalogo(catalogo, respuesta):
    assert respuesta.cotizacion is not None
    assert respuesta.hitl_requerido
    assert not respuesta.cotizacion.bloqueos
    for linea in respuesta.cotizacion.lineas:
        p = catalogo.obtener(linea.sku)
        assert p["stock"] >= linea.cantidad
        assert linea.precio_unitario_centimos == p["precio_centimos"]


def test_presupuesto_contextual(escenario):
    catalogo, turno = escenario
    inicial = turno("Quiero una PC gaming con presupuesto de 3500 soles", EstadoConversacion())
    resultado = turno("mejor de 4000 so", memoria_de(inicial))
    assert resultado["ruta"] == "recomendar"
    assert resultado["preferencias"].maximo_centimos == 400000
    assert resultado["preferencias"].usos == ["gaming"]
    respuesta = resultado["respuesta"]
    assert "¿Para qué" not in respuesta.mensaje
    esperado = armar(catalogo, 0, 400000)
    if esperado["cotizacion"] is not None:
        verificar_catalogo(catalogo, respuesta)
        assert respuesta.cotizacion.total_centimos <= 400000
    else:
        assert respuesta.hitl_requerido
        assert respuesta.cotizacion is None


@pytest.mark.parametrize("peticion", ["lo más barato", "la PC más económica"])
def test_minimo_abierto(escenario, peticion):
    catalogo, turno = escenario
    resultado = turno(peticion, EstadoConversacion())
    respuesta = resultado["respuesta"]
    assert resultado["ruta"] == "recomendar"
    assert resultado["preferencias"].maximo_centimos is None
    verificar_catalogo(catalogo, respuesta)
    esperado = armar(catalogo, elegir_menor=True)
    assert respuesta.cotizacion.total_centimos == esperado["minimo_catalogo_centimos"]
    assert respuesta.rango_propuesto.maximo_centimos is None
    assert respuesta.presupuesto_restante_centimos is None
    assert "¿Para qué" not in respuesta.mensaje
    assert "dentro de tu presupuesto" not in respuesta.mensaje.lower()


def test_mejorar_cotizacion_no_es_actualizar_pc(escenario):
    catalogo, turno = escenario
    inicial = turno("Recomiéndame una PC gaming", EstadoConversacion())
    memoria = memoria_de(inicial)
    verificar_catalogo(catalogo, inicial["respuesta"])
    resultado = turno("Quiero mejorar la cotización anterior", memoria)
    assert resultado["ruta"] == "recomendar"
    assert resultado["preferencias"].usos == ["gaming"]
    assert not resultado["preferencias"].asesorando_mejora
    assert "placa base o de tu equipo" not in resultado["respuesta"].mensaje
    mejora = turno("Quiero actualizar mi PC existente", memoria)
    assert mejora["ruta"] == "orientar"
    assert mejora["preferencias"].asesorando_mejora
    assert mejora["respuesta"].cotizacion is None


def test_minimo_ya_alcanzado(escenario):
    catalogo, turno = escenario
    inicial = turno("lo más barato", EstadoConversacion())
    resultado = turno("más barato", memoria_de(inicial))
    verificar_catalogo(catalogo, resultado["respuesta"])
    assert resultado["preferencias"].maximo_centimos is None
    assert resultado["respuesta"].cotizacion.total_centimos == (
        inicial["respuesta"].cotizacion.total_centimos
    )
    assert "ya era la opción de menor precio" in resultado["respuesta"].mensaje


def test_soles_coloquiales():
    assert presupuesto_explicito("mejor de 4000 so") == {"maximo_centimos": 400000}
    assert presupuesto_explicito("4000 so") == {"maximo_centimos": 400000}
    assert presupuesto_explicito("rtx 4060") == {}
    accion, parametros = inferir_parametros_consulta("la PC más económica")
    assert accion == "armar"
    assert parametros.solicitud.maximo_centimos is None


def test_presupuesto_reemplaza_rango_previo(escenario):
    _, turno = escenario
    memoria = EstadoConversacion(
        preferencias=Preferencias(usos=["gaming"], minimo_centimos=300000,
                                  maximo_centimos=350000),
    )
    resultado = turno("mejor de 4000 so", memoria)
    assert resultado["preferencias"].minimo_centimos == 0
    assert resultado["preferencias"].maximo_centimos == 400000
    assert resultado["preferencias"].usos == ["gaming"]
