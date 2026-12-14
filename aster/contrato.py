"""Contrato de dados compartilhado (v1.0) entre adaptador Linux, painel GNOME e testes.

Todo o Ciclo 1 opera estritamente em modo somente leitura: nenhum provedor
deste contrato escreve em sysfs, altera perfis térmicos/energia ou controla ventoinhas.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Literal, Protocol, runtime_checkable

from . import VERSAO_CONTRATO

OrigemDados = Literal["real", "simulado"]
ModoVentoinha = Literal["auto", "max", "custom"]

ROTULOS_PERFIL_TERMICO: dict[str, str] = {
    "low-power": "Economia",
    "cool": "Frio",
    "quiet": "Silencioso",
    "balanced": "Equilibrado",
    "balanced-performance": "Equilibrado +",
    "performance": "Desempenho",
    "custom": "Personalizado",
}

ROTULOS_PERFIL_ENERGIA: dict[str, str] = {
    "power-saver": "Economia de energia",
    "balanced": "Equilibrado",
    "performance": "Alto desempenho",
}


def agora_iso() -> str:
    """Retorna timestamp atual em UTC ISO-8601."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def rotulo_perfil_termico(perfil: str | None) -> str:
    if not perfil:
        return "Indisponível"
    return ROTULOS_PERFIL_TERMICO.get(perfil, perfil)


def rotulo_perfil_energia(perfil: str | None) -> str:
    if not perfil:
        return "Indisponível"
    return ROTULOS_PERFIL_ENERGIA.get(perfil, perfil)


def formatar_temperatura_pt(temp_c: float | None) -> str:
    if temp_c is None:
        return "Indisponível"
    texto = f"{temp_c:.1f}".rstrip("0").rstrip(".")
    return f"{texto.replace('.', ',')} °C"


def formatar_rpm_pt(rpm: int | None) -> str:
    if rpm is None:
        return "Indisponível"
    return f"{rpm:,} rpm".replace(",", ".")


@dataclass(frozen=True)
class IdentificacaoEquipamento:
    """Identificação não sensível do notebook (nunca incluir serial ou UUID)."""

    fabricante: str | None = None
    modelo: str | None = None
    bios: str | None = None
    kernel: str | None = None
    driver_acer_presente: bool = False
    secure_boot_ativo: bool | None = None


@dataclass(frozen=True)
class LeituraSensor:
    chave: str
    rotulo: str
    temperatura_c: float | None
    disponivel: bool
    motivo_indisponivel: str | None = None

    def __post_init__(self) -> None:
        if self.disponivel:
            if self.temperatura_c is None:
                raise ValueError("LeituraSensor disponível exige temperatura_c numérica.")
            if not (0.0 < self.temperatura_c < 150.0):
                raise ValueError("temperatura_c fora da faixa plausível (0 < t < 150 °C).")


@dataclass(frozen=True)
class LeituraVentoinha:
    chave: str
    rotulo: str
    rpm: int | None
    modo_firmware: ModoVentoinha | None
    disponivel: bool
    motivo_indisponivel: str | None = None

    def __post_init__(self) -> None:
        if self.disponivel:
            if self.rpm is None:
                raise ValueError("LeituraVentoinha disponível exige rpm numérico.")
            if not (0 <= self.rpm <= 20000):
                raise ValueError("rpm fora da faixa plausível (0 <= rpm <= 20000).")


@dataclass(frozen=True)
class EstadoPerfilTermico:
    fonte: str | None = None
    ativo: str | None = None
    opcoes: tuple[str, ...] = ()
    disponivel: bool = False
    motivo_indisponivel: str | None = None

    @property
    def rotulo_ativo(self) -> str:
        return rotulo_perfil_termico(self.ativo)


@dataclass(frozen=True)
class EstadoEnergiaSistema:
    servico: str | None = None
    perfil_ativo: str | None = None
    opcoes: tuple[str, ...] = ()
    disponivel: bool = False
    conflito_potencial: str | None = None
    motivo_indisponivel: str | None = None

    @property
    def rotulo_ativo(self) -> str:
        return rotulo_perfil_energia(self.perfil_ativo)


@dataclass(frozen=True)
class EstadoBateria:
    presente: bool = False
    carga_pct: int | None = None
    status: str | None = None
    energia_ac: bool | None = None
    saude_pct: float | None = None
    potencia_w: float | None = None
    limite_carga_suportado: bool = False
    limite_carga_pct: int | None = None


@dataclass(frozen=True)
class EstadoRecursosOpcionais:
    rgb_quatro_zonas_detectado: bool = False
    rgb_driver: str | None = None
    limite_carga_detectado: bool = False
    controle_fisico_autorizado: bool = False


@dataclass(frozen=True)
class SnapshotSistema:
    """Foto imutável e somente leitura do estado atual do notebook."""

    origem: OrigemDados
    equipamento: IdentificacaoEquipamento
    sensores: tuple[LeituraSensor, ...] = ()
    ventoinhas: tuple[LeituraVentoinha, ...] = ()
    perfil_termico: EstadoPerfilTermico = field(default_factory=EstadoPerfilTermico)
    energia_sistema: EstadoEnergiaSistema = field(default_factory=EstadoEnergiaSistema)
    bateria: EstadoBateria = field(default_factory=EstadoBateria)
    recursos_opcionais: EstadoRecursosOpcionais = field(default_factory=EstadoRecursosOpcionais)
    dgpu_estado: str | None = None
    avisos: tuple[str, ...] = ()
    somente_leitura: bool = True
    versao_contrato: str = VERSAO_CONTRATO
    coletado_em: str = field(default_factory=agora_iso)

    def __post_init__(self) -> None:
        if self.origem not in ("real", "simulado"):
            raise ValueError(f"origem inválida: {self.origem!r}")
        if self.somente_leitura and self.recursos_opcionais.controle_fisico_autorizado:
            raise ValueError(
                "Snapshot em modo somente leitura não pode marcar controle_fisico_autorizado=True."
            )

    def to_dict(self) -> dict:
        dados = asdict(self)
        dados["perfil_termico"]["rotulo_ativo"] = self.perfil_termico.rotulo_ativo
        dados["energia_sistema"]["rotulo_ativo"] = self.energia_sistema.rotulo_ativo
        return dados


@runtime_checkable
class ProvedorLeitura(Protocol):
    """Interface implementada tanto pelo adaptador real quanto pelo provedor fictício."""

    def coletar_snapshot(self) -> SnapshotSistema:
        """Retorna um snapshot consistente sem realizar operações de escrita."""
        ...

    def capacidades(self) -> dict:
        """Descreve quais recursos foram detectados no ambiente atual."""
        ...
