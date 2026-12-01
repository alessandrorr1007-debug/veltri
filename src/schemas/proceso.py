"""Eventos y estados persistidos del proceso comercial sintético."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from src.schemas.base import SKU, Centimos, Contrato, HashPedido, Motivo, Seleccion
from src.schemas.entradas import ArmadoRequest
from src.schemas.resultados import ResultadoCotizacion, ResultadoPago

IdProceso = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
ReferenciaPago = Annotated[str, Field(pattern=r"^DEMO-[A-Z]{4,16}$")]
EstadoProceso = Literal[
    "alternativas", "abastecimiento", "sin_cotizacion", "cotizacion_enviada",
    "declinada", "pago_pendiente", "revision_pago", "confirmado", "rechazado",
]


class Requerimiento(Contrato):
    rango: ArmadoRequest = Field(default_factory=ArmadoRequest)
    seleccion: Seleccion | None = None


class EventoProceso(Contrato):
    accion: Literal[
        "ajustar", "aceptar", "declinar", "abastecer", "sin_abastecimiento",
        "reportar_pago", "validar_pago_demo", "observar_pago", "rechazar", "verificar_vencimiento",
    ]
    version: Annotated[int, Field(gt=0)]
    requerimiento: Requerimiento | None = None
    pagado_centimos: Centimos | None = None
    referencia_pago: ReferenciaPago | None = None
    comprobante: ReferenciaPago | None = None

    @model_validator(mode="after")
    def campos_por_accion(self):
        if (self.accion == "ajustar") != (self.requerimiento is not None):
            raise ValueError("La acción y el requerimiento deben corresponder")
        if (self.accion == "reportar_pago") != (self.pagado_centimos is not None):
            raise ValueError("La acción y el pago deben corresponder")
        if (self.accion == "validar_pago_demo") != (self.referencia_pago is not None):
            raise ValueError("Ventas debe indicar la referencia sintética verificada")
        if self.comprobante is not None and self.accion != "reportar_pago":
            raise ValueError("El comprobante corresponde al reporte de pago")
        return self


class ProcesoComercial(Contrato):
    id: IdProceso
    estado: EstadoProceso
    version: Annotated[int, Field(gt=0)]
    requerimiento: Requerimiento
    seleccion: Seleccion | None = None
    cotizacion: ResultadoCotizacion | None = None
    alternativas: dict[SKU, list[SKU]] = Field(default_factory=dict)
    minimo_catalogo_centimos: Centimos | None = None
    pedido: HashPedido | None = None
    pago: ResultadoPago | None = None
    pagado_centimos: Centimos | None = None
    vence_pago: Centimos | None = None
    motivos: list[Motivo] = Field(default_factory=list)
    referencia_pago: ReferenciaPago | None = None
    comprobante: ReferenciaPago | None = None


class VistaProceso(Contrato):
    proceso: ProcesoComercial
    propia: bool
    fecha: Centimos | None = None


class VistaProcesos(Contrato):
    procesos: list[VistaProceso]


class NotificacionProceso(Contrato):
    proceso: IdProceso
    version: Annotated[int, Field(gt=0)]
    estado: EstadoProceso
    fecha: Centimos


class VistaNotificaciones(Contrato):
    notificaciones: list[NotificacionProceso]
