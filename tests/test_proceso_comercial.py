"""Rutas TO-BE a través de sesiones, SQLite, FastAPI y LangGraph reales."""

import pytest
from fastapi.testclient import TestClient

from src.api.main import crear_app
from src.knowledge.almacen import Almacen
from src.plataforma import Acceso, Plataforma
from src.proceso_comercial import ProcesosComerciales
from src.schemas.consulta import ConsultaResponse

RUTA = "/plataforma/procesos"
TENANT = {"X-Veltri-Tenant": "veltri"}
SELECCION = dict.fromkeys((
    "CPU-AMD-5600", "MB-A520-DDR4", "GPU-RX6600", "RAM-DDR4-8-2666",
    "SSD-NVME-500-G3", "PSU-450", "CASE-01", "COOL-02",
), 1)


@pytest.fixture
def entorno(tmp_path):
    almacen = Almacen(tmp_path / "rag")
    plataforma = Plataforma(tmp_path / "comercial.sqlite3", almacen)
    plataforma.sembrar()
    ventas = Acceso("ventas_demo", "veltri", "general")
    clave = "clave sintetica de pruebas"
    plataforma.crear_usuario(ventas.usuario, clave)
    for usuario in ("cliente_demo", "otro_demo"):
        plataforma.crear_usuario(usuario, clave, acceso=ventas)
    app = crear_app(plataforma=plataforma)
    clientes = [TestClient(app, headers=TENANT) for _ in range(3)]
    usuarios = ("cliente_demo", "ventas_demo", "otro_demo")
    for cliente, usuario in zip(clientes, usuarios, strict=True):
        respuesta = cliente.post("/plataforma/sesion", json={"usuario": usuario, "clave": clave})
        assert respuesta.status_code == 200
    return plataforma, *clientes


def solicitar(cliente, requisito=None):
    respuesta = cliente.post(RUTA, json=requisito if requisito is not None else {
        "seleccion": SELECCION,
    })
    assert respuesta.status_code == 201, respuesta.text
    return ConsultaResponse.model_validate(respuesta.json()).proceso.model_dump(mode="json")


def evento(cliente, proceso, accion, status=200, **campos):
    respuesta = cliente.post(f"{RUTA}/{proceso['id']}/eventos", json={
        "accion": accion, "version": proceso["version"], **campos,
    })
    assert respuesta.status_code == status, respuesta.text
    contrato = ConsultaResponse.model_validate(respuesta.json())
    return contrato.proceso.model_dump(mode="json") if contrato.proceso else None


def test_to_be_aceptacion_pago_regularizacion_y_autorizacion(entorno):
    plataforma, cliente, ventas, otro = entorno
    propuesta = solicitar(cliente)
    assert propuesta["estado"] == "cotizacion_enviada"
    assert propuesta["cotizacion"]["tecnico"]["sin_conflictos_datos"]
    total = propuesta["cotizacion"]["total_centimos"]

    assert otro.get(RUTA).json()["procesos"] == []
    evento(otro, propuesta, "aceptar", status=404)
    evento(ventas, propuesta, "aceptar", status=403)
    pendiente = evento(cliente, propuesta, "aceptar")
    assert pendiente["estado"] == "pago_pendiente"
    assert len(pendiente["pedido"]) == 64
    evento(cliente, propuesta, "aceptar", status=409)
    evento(cliente, solicitar(cliente), "aceptar", status=409)

    revision = evento(cliente, pendiente, "reportar_pago", pagado_centimos=total - 1)
    assert revision["estado"] == "revision_pago"
    assert revision["pago"]["diferencia_centimos"] == -1
    evidencia = {"referencia_pago": "DEMO-VERIFICADO"}
    evento(cliente, revision, "validar_pago_demo", status=403, **evidencia)
    evento(ventas, revision, "validar_pago_demo", status=409, **evidencia)
    contacto = evento(ventas, revision, "observar_pago")
    assert contacto["motivos"] == ["regularizar_pago"]
    igual = evento(cliente, contacto, "reportar_pago", pagado_centimos=total)
    assert igual["pago"]["estado"] == "no_conciliado"
    stock = plataforma.catalogo("veltri").obtener("CPU-AMD-5600")["stock"]
    confirmado = evento(ventas, igual, "validar_pago_demo", **evidencia)
    assert confirmado["estado"] == "confirmado"
    assert confirmado["referencia_pago"] == "DEMO-VERIFICADO"
    assert plataforma.catalogo("veltri").obtener("CPU-AMD-5600")["stock"] == stock - 1
    evento(ventas, igual, "validar_pago_demo", status=409, **evidencia)
    assert ventas.get(RUTA, headers={"X-Veltri-Tenant": "andina"}).json()["procesos"] == []

    reabierta = Plataforma(plataforma.ruta, plataforma.almacen)
    operaciones = ProcesosComerciales(reabierta, Acceso("cliente_demo", "veltri", "cliente"))
    assert any(fila.proceso.estado == "confirmado" for fila in operaciones.listar())
    with reabierta.db() as db:
        estados = db.execute(
            "SELECT accion FROM eventos_comerciales WHERE tenant=? AND proceso=? ORDER BY version",
            ("veltri", propuesta["id"]),
        ).fetchall()
    assert [estado[0] for estado in estados] == [
        "solicitar", "aceptar", "reportar_pago", "observar_pago", "reportar_pago",
        "validar_pago_demo",
    ]


def test_to_be_alternativas_ajustes_abastecimiento_y_declinacion(entorno):
    plataforma, cliente, ventas, _ = entorno
    incompatible = {**SELECCION, "CPU-INTEL-12600K": 1}
    del incompatible["CPU-AMD-5600"]
    revisar = solicitar(cliente, {"seleccion": incompatible})
    assert revisar["estado"] == "alternativas"
    assert "CPU-AMD-5600" in revisar["alternativas"]["CPU-INTEL-12600K"]
    agotado = {**SELECCION, "CPU-AMD-5500": 1}
    del agotado["CPU-AMD-5600"]
    espera = evento(cliente, revisar, "ajustar", requerimiento={"seleccion": agotado})
    assert espera["estado"] == "abastecimiento"
    assert "CPU-AMD-5600" in espera["alternativas"]["CPU-AMD-5500"]
    evento(cliente, espera, "abastecer", status=403)
    sin_stock = evento(ventas, espera, "abastecer")
    assert sin_stock["estado"] == "abastecimiento"
    sin_cotizacion = evento(ventas, sin_stock, "sin_abastecimiento")
    assert sin_cotizacion["estado"] == "sin_cotizacion"
    assert sin_cotizacion["motivos"] == ["abastecimiento_no_viable"]

    repuesta = evento(cliente, sin_cotizacion, "ajustar", requerimiento={"seleccion": agotado})
    producto = plataforma.catalogo("veltri").obtener("CPU-AMD-5500")
    del producto["sku"]
    assert ventas.put("/plataforma/productos/CPU-AMD-5500", json={
        **producto, "stock": 4,
    }).status_code == 200
    propuesta = evento(ventas, repuesta, "abastecer")
    assert propuesta["estado"] == "cotizacion_enviada"
    assert evento(cliente, propuesta, "declinar")["estado"] == "declinada"


def test_to_be_limite_pago_vencido_y_rechazo_manual(entorno):
    plataforma, cliente, ventas, _ = entorno
    imposible = solicitar(cliente, {"rango": {"maximo_centimos": 120000, "solo_rtx": True}})
    assert imposible["estado"] == "sin_cotizacion"
    assert imposible["minimo_catalogo_centimos"] == 343200
    ajustada = evento(cliente, imposible, "ajustar", requerimiento={"rango": {}})
    assert ajustada["estado"] == "cotizacion_enviada"
    pendiente = evento(cliente, ajustada, "aceptar")
    operaciones = ProcesosComerciales(
        plataforma, Acceso("cliente_demo", "veltri", "cliente"),
        reloj=lambda: pendiente["vence_pago"],
    )
    vigente = next(fila.proceso for fila in operaciones.listar()
                   if fila.proceso.id == pendiente["id"])
    assert vigente.estado == "rechazado"
    assert vigente.motivos == ["pago_vencido"]
    assert operaciones.listar()[0].proceso.version == vigente.version
    nuevo = evento(cliente, solicitar(cliente), "aceptar")
    assert evento(ventas, nuevo, "rechazar")["estado"] == "rechazado"


def test_to_be_stock_perdido_bloquea_autorizacion_y_no_descuenta_otros_sku(entorno):
    plataforma, cliente, ventas, _ = entorno
    propuesta = solicitar(cliente)
    pendiente = evento(cliente, propuesta, "aceptar")
    total = propuesta["cotizacion"]["total_centimos"]
    revision = evento(cliente, pendiente, "reportar_pago", pagado_centimos=total)
    producto = plataforma.catalogo("veltri").obtener("CPU-AMD-5600")
    del producto["sku"]
    assert ventas.put("/plataforma/productos/CPU-AMD-5600", json={
        **producto, "stock": 0,
    }).status_code == 200
    gpu = "GPU-RX6600"
    stock_gpu = plataforma.catalogo("veltri").obtener(gpu)["stock"]
    rechazado = evento(ventas, revision, "validar_pago_demo", referencia_pago="DEMO-VERIFICADO")
    assert rechazado["estado"] == "rechazado"
    assert rechazado["motivos"] == ["stock_insuficiente"]
    assert plataforma.catalogo("veltri").obtener(gpu)["stock"] == stock_gpu


def test_portales_sesiones_separadas_comprobante_y_notificacion(entorno):
    plataforma, *_ = entorno
    navegador = TestClient(crear_app(plataforma=plataforma, portales=True))
    cliente = {**TENANT, "Origin": "http://localhost:3000"}
    personal = {**TENANT, "Origin": "http://localhost:3001"}
    alta = {"usuario": "cliente_portal", "clave": "clave sintetica de pruebas"}
    ventas = {**alta, "usuario": "ventas_demo"}
    assert navegador.post("/plataforma/registro", json=alta, headers=personal).status_code == 403
    assert navegador.post("/plataforma/registro", json=alta, headers=cliente).status_code == 201
    preflight = navegador.options(RUTA, headers={
        **cliente, "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "Content-Type, X-Veltri-Tenant",
    })
    assert preflight.headers["access-control-allow-origin"] == cliente["Origin"]
    ajeno = navegador.get(RUTA, headers={**cliente, "Origin": "https://example.com"})
    assert ajeno.status_code == 403
    sesion = "/plataforma/sesion"
    assert navegador.post(sesion, json=alta, headers=personal).status_code == 403
    assert navegador.post(sesion, json=ventas, headers=cliente).status_code == 403
    assert navegador.post(sesion, json=alta, headers=cliente).status_code == 200
    assert navegador.post(sesion, json=ventas, headers=personal).status_code == 200
    assert {"veltri_cliente", "veltri_personal"} <= set(navegador.cookies.keys())
    assert navegador.get("/plataforma/miembros", headers=cliente).status_code == 403
    creado = navegador.post(RUTA, headers=cliente, json={"seleccion": SELECCION})
    assert creado.status_code == 201
    propuesta = creado.json()["proceso"]
    ruta_evento = f"{RUTA}/{propuesta['id']}/eventos"
    visible = navegador.get(RUTA, headers=personal).json()["procesos"]
    assert visible[0]["proceso"]["id"] == propuesta["id"]

    def actuar(cabeceras, proceso, accion, **campos):
        return navegador.post(ruta_evento, headers=cabeceras, json={
            "accion": accion, "version": proceso["version"], **campos,
        })

    pendiente = actuar(cliente, propuesta, "aceptar").json()["proceso"]
    total = propuesta["cotizacion"]["total_centimos"]
    assert actuar(cliente, pendiente, "reportar_pago", pagado_centimos=total).status_code == 422
    revision = actuar(cliente, pendiente, "reportar_pago", pagado_centimos=total,
                      comprobante="DEMO-RECIBO").json()["proceso"]
    assert actuar(personal, revision, "validar_pago_demo",
                  referencia_pago="DEMO-OTRO").status_code == 409
    assert actuar(personal, revision, "validar_pago_demo",
                  referencia_pago="DEMO-RECIBO").json()["proceso"]["estado"] == "confirmado"
    avisos = navegador.get("/plataforma/notificaciones", headers=cliente).json()["notificaciones"]
    assert avisos[0]["estado"] == "confirmado"
    avisos_personal = navegador.get("/plataforma/notificaciones", headers=personal).json()
    assert avisos_personal["notificaciones"] == []
    navegador.delete(sesion, headers=personal)
    assert navegador.get(RUTA, headers=personal).status_code == 401
    assert navegador.get(RUTA, headers=cliente).status_code == 200



def test_portales_demo_sin_credenciales_y_roles_aislados(entorno):
    plataforma, *_ = entorno
    app = crear_app(plataforma=plataforma, portales=True, demo_portales=True)
    navegador = TestClient(app, base_url="http://localhost:8765", client=("127.0.0.1", 12345))
    cliente = {**TENANT, "Origin": "http://localhost:3000"}
    personal = {**TENANT, "Origin": "http://localhost:3001"}
    ruta = "/plataforma/sesion-demo"
    assert navegador.post(ruta).status_code == 403
    assert navegador.post(ruta, headers={"Origin": "https://example.com"}).status_code == 403
    remoto = TestClient(app, base_url="http://localhost:8765", client=("192.0.2.1", 12345))
    assert remoto.post(ruta, headers=cliente).status_code == 403
    cerrado = TestClient(crear_app(plataforma=plataforma, portales=True),
                         base_url="http://localhost:8765", client=("127.0.0.1", 12345))
    assert cerrado.post(ruta, headers=cliente).status_code == 403
    assert navegador.get(RUTA, headers=cliente).status_code == 401
    assert navegador.post(ruta, headers=cliente).status_code == 200
    assert navegador.post(ruta, headers=personal).status_code == 200
    token_cliente = navegador.cookies["veltri_cliente"]
    token_personal = navegador.cookies["veltri_personal"]
    assert token_cliente != token_personal
    assert navegador.post(ruta, headers=cliente).status_code == 200
    assert navegador.cookies["veltri_cliente"] == token_cliente
    for cabeceras, rol in ((cliente, "cliente"), (personal, "administrador")):
        empresas = navegador.get("/plataforma/empresas", headers=cabeceras).json()
        assert not empresas["general"]
        assert {e["id"] for e in empresas["empresas"]} == {"veltri", "andina", "pacifico"}
        assert {e["rol"] for e in empresas["empresas"]} == {rol}
    assert navegador.get("/plataforma/miembros", headers=cliente).status_code == 403
    creado = navegador.post(RUTA, headers=cliente, json={"seleccion": SELECCION})
    assert creado.status_code == 201
    propuesta = creado.json()["proceso"]
    ruta_evento = f"{RUTA}/{propuesta['id']}/eventos"
    visible = navegador.get(RUTA, headers=personal).json()["procesos"]
    assert visible[0]["proceso"]["id"] == propuesta["id"]
    pendiente = navegador.post(ruta_evento, headers=cliente, json={
        "accion": "aceptar", "version": propuesta["version"],
    }).json()["proceso"]
    revision = navegador.post(ruta_evento, headers=cliente, json={
        "accion": "reportar_pago", "version": pendiente["version"],
        "pagado_centimos": propuesta["cotizacion"]["total_centimos"],
        "comprobante": "DEMO-RECIBO",
    }).json()["proceso"]
    confirmado = navegador.post(ruta_evento, headers=personal, json={
        "accion": "validar_pago_demo", "version": revision["version"],
        "referencia_pago": "DEMO-RECIBO",
    })
    assert confirmado.status_code == 200
    assert confirmado.json()["proceso"]["estado"] == "confirmado"
    avisos = navegador.get("/plataforma/notificaciones", headers=cliente).json()
    assert avisos["notificaciones"][0]["estado"] == "confirmado"
