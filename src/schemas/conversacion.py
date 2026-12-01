"""Contratos para conversaciones comerciales privadas de la sesión."""

from typing import Annotated, Literal

from pydantic import Field

from src.schemas.base import SKU, Centimos, Contrato, Positivo, Texto
from src.schemas.consulta import ConsultaResponse
from src.schemas.proceso import IdProceso

MAX_TURNOS = 100

Uso = Literal["gaming", "programacion", "ia", "video", "diseno", "oficina"]


class Preferencias(Contrato):
    minimo_centimos: Centimos = 0
    maximo_centimos: Centimos | None = None
    usos: list[Uso] = Field(default_factory=list)
    cpu: Literal["amd", "intel"] | None = None
    gpu: Literal["nvidia", "amd", "intel"] | None = None
    ram_gb: Positivo | None = None
    ssd_gb: Positivo | None = None
    componentes: dict[str, SKU] = Field(default_factory=dict)
    equipo_actual: dict[str, SKU] = Field(default_factory=dict)
    asesorando_mejora: bool = False
    objetivo_mejora: Literal["cpu", "gpu", "ram", "ssd"] | None = None
    etapa: Literal["necesidades", "propuesta", "cotizacion"] = "necesidades"


class Turno(Contrato):
    cliente: Texto = Field(repr=False)
    asistente: Texto = Field(repr=False)


class EstadoConversacion(Contrato):
    preferencias: Preferencias = Field(default_factory=Preferencias)
    historial: Annotated[list[Turno], Field(max_length=MAX_TURNOS)] = Field(
        default_factory=list,
        repr=False,
    )
    ultima_respuesta: ConsultaResponse | None = Field(default=None, repr=False)
    propuesta: ConsultaResponse | None = Field(default=None, repr=False)
    cotizacion: IdProceso | None = None


class ResumenConversacion(Contrato):
    id: IdProceso
    titulo: str
    actualizado: Centimos


class VistaConversacion(ResumenConversacion):
    memoria: EstadoConversacion = Field(repr=False)


class ListaConversaciones(Contrato):
    conversaciones: list[ResumenConversacion]


class EntradaTurno(Contrato):
    mensaje: Annotated[str, Field(min_length=1, max_length=1200, pattern=r"\S")] = Field(repr=False)
