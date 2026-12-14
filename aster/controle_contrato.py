"""Contrato v2.0 para controle seguro de ventoinhas Aster.

Define tipos imutáveis, constantes de segurança térmica, curvas padrão e o
protocolo de cliente para comunicação com o serviço `asterd` via socket Unix.
Este módulo é 100% puro/somente leitura (não acessa arquivos nem sockets).

A matemática do piso térmico, histerese e curvas padrão segue o desenho de
thomasmartinoa/nitro-control (MIT License, Copyright (c) 2026 thomasmartinoa).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import math
from typing import Literal, Protocol, Sequence, runtime_checkable

from .contrato import agora_iso

VERSAO_CONTRATO_CONTROLE = "2.0"
SOCKET_PADRAO = "/run/aster/asterd.sock"
TAMANHO_MAX_MENSAGEM_BYTES = 4096

ModoControleVentoinha = Literal["auto", "max", "manual", "curva"]
MODOS_CONTROLE_VALIDOS: tuple[ModoControleVentoinha, ...] = ("auto", "max", "manual", "curva")

COMANDOS_SOCKET_PERMITIDOS: frozenset[str] = frozenset(
    {
        "ping",
        "status",
        "set_fan_auto",
        "set_fan_max",
        "set_fan_manual",
        "set_fan_curve",
        "set_thermal_profile",
        "restore_auto",
    }
)

# Piso térmico obrigatório: (temperatura_c, velocidade_minima_pct)
PISO_SEGURANCA: tuple[tuple[int, int], ...] = (
    (75, 40),
    (85, 70),
    (90, 100),
)

TEMP_CRITICA_CPU_C = 95.0
TEMP_CRITICA_GPU_C = 90.0
RESFRIAMENTO_EMERGENCIA_C = 10.0
HISTERESE_C = 3.0
RAMPA_DESCIDA_PCT_S = 4
LIMITE_FALHAS_SENSOR = 3

MIN_PONTOS_CURVA = 2
MAX_PONTOS_CURVA = 8
TEMP_MIN_CURVA_C = 20
TEMP_MAX_CURVA_C = 100

CURVAS_PADRAO: dict[str, tuple[tuple[int, int], ...]] = {
    "silencioso": ((45, 0), (55, 20), (65, 35), (75, 55), (83, 80), (90, 100)),
    "equilibrado": ((40, 15), (55, 30), (65, 45), (75, 65), (82, 85), (88, 100)),
    "desempenho": ((40, 30), (55, 45), (65, 60), (72, 80), (80, 100)),
}

ROTULOS_MODO_CONTROLE: dict[str, str] = {
    "auto": "Automático (Firmware)",
    "max": "Máximo (100%)",
    "manual": "Manual",
    "curva": "Curva térmica",
}

ROTULOS_PRESET_CURVA: dict[str, str] = {
    "silencioso": "Silencioso",
    "equilibrado": "Equilibrado",
    "desempenho": "Desempenho",
}


class ErroControle(Exception):
    """Erro base nas operações do controlador de ventoinhas."""


class ServicoIndisponivel(ErroControle):
    """Serviço asterd não está em execução ou acessível."""


class AcessoNegadoControle(ErroControle):
    """Usuário atual não tem permissão para enviar comandos de controle."""


class ComandoInvalidoControle(ErroControle):
    """Pedido rejeitado por validação de contrato ou segurança."""


def calcular_piso_seguranca(temp_c: float | None) -> int:
    """Retorna o percentual mínimo obrigatório para a temperatura informada.

    Valores não finitos (NaN/inf) falham de forma segura retornando 100%.
    """
    if temp_c is None:
        return 0
    if isinstance(temp_c, bool) or not isinstance(temp_c, (int, float)):
        raise ValueError(f"Temperatura inválida para piso térmico: {temp_c!r}")
    if not math.isfinite(temp_c):
        return 100
    piso = 0
    for limiar_c, pct_min in PISO_SEGURANCA:
        if temp_c >= limiar_c:
            piso = pct_min
    return piso


def validar_curva(pontos: Sequence[Sequence[float]]) -> tuple[tuple[int, int], ...]:
    """Valida e normaliza uma curva térmica monotônica crescente."""
    if not isinstance(pontos, (list, tuple)) or not (
        MIN_PONTOS_CURVA <= len(pontos) <= MAX_PONTOS_CURVA
    ):
        raise ValueError(
            f"A curva deve ter entre {MIN_PONTOS_CURVA} e {MAX_PONTOS_CURVA} pontos."
        )
    limpos: list[list[int]] = []
    for ponto in pontos:
        if not isinstance(ponto, (list, tuple)) or len(ponto) != 2:
            raise ValueError("Cada ponto da curva deve ser [temperatura_c, percentual].")
        bruto_t, bruto_p = ponto[0], ponto[1]
        if isinstance(bruto_t, bool) or isinstance(bruto_p, bool):
            raise ValueError("Pontos da curva não aceitam valores booleanos.")
        temp_c, pct = float(bruto_t), float(bruto_p)
        if not math.isfinite(temp_c) or not math.isfinite(pct):
            raise ValueError("Pontos da curva exigem números finitos.")
        if not (TEMP_MIN_CURVA_C <= temp_c <= TEMP_MAX_CURVA_C):
            raise ValueError(
                f"Temperatura {temp_c} °C fora da faixa permitida ({TEMP_MIN_CURVA_C}..{TEMP_MAX_CURVA_C} °C)."
            )
        if not (0.0 <= pct <= 100.0):
            raise ValueError(f"Percentual {pct}% fora da faixa permitida (0..100%).")
        limpos.append([int(round(temp_c)), int(round(pct))])

    limpos.sort(key=lambda item: item[0])
    for anterior, atual in zip(limpos, limpos[1:]):
        if anterior[0] == atual[0]:
            raise ValueError(f"Pontos duplicados na temperatura {anterior[0]} °C.")

    topo = 0
    for item in limpos:
        topo = max(topo, item[1])
        item[1] = topo
    return tuple((t, p) for t, p in limpos)


def validar_percentual_ventoinha(valor: int, nome: str = "ventoinha") -> int:
    """Valida percentual inteiro no intervalo 0..100."""
    if isinstance(valor, bool) or not isinstance(valor, int):
        raise ValueError(f"Percentual de {nome} deve ser inteiro.")
    if not (0 <= valor <= 100):
        raise ValueError(f"Percentual de {nome} ({valor}%) fora da faixa 0..100%.")
    return valor


@dataclass(frozen=True)
class EstadoControleVentoinhas:
    """Estado atual retornado pelo serviço asterd (ou cliente fictício)."""

    servico_ativo: bool = False
    origem: Literal["real", "simulado"] = "simulado"
    modo: ModoControleVentoinha = "auto"
    alvo_cpu_pct: int | None = None
    alvo_gpu_pct: int | None = None
    aplicado_cpu_pct: int | None = None
    aplicado_gpu_pct: int | None = None
    preset_curva: str | None = None
    piso_seguranca_ativo: bool = False
    emergencia_termica: bool = False
    falhas_sensor_consecutivas: int = 0
    ultimo_evento: str = "Controle automático do firmware ativo."
    atualizado_em: str = field(default_factory=agora_iso)
    versao_contrato: str = VERSAO_CONTRATO_CONTROLE

    def __post_init__(self) -> None:
        if self.origem not in ("real", "simulado"):
            raise ValueError(f"origem inválida: {self.origem!r}")
        if self.modo not in MODOS_CONTROLE_VALIDOS:
            raise ValueError(f"modo inválido: {self.modo!r}")
        for campo in ("alvo_cpu_pct", "alvo_gpu_pct", "aplicado_cpu_pct", "aplicado_gpu_pct"):
            val = getattr(self, campo)
            if val is not None:
                validar_percentual_ventoinha(val, campo)
        if isinstance(self.falhas_sensor_consecutivas, bool) or not isinstance(
            self.falhas_sensor_consecutivas, int
        ):
            raise ValueError("falhas_sensor_consecutivas deve ser inteiro.")
        if self.falhas_sensor_consecutivas < 0:
            raise ValueError("falhas_sensor_consecutivas não pode ser negativo.")
        if not self.servico_ativo:
            if self.modo != "auto":
                raise ValueError("Serviço inativo não pode declarar modo diferente de 'auto'.")
            if self.emergencia_termica or self.piso_seguranca_ativo:
                raise ValueError(
                    "Serviço inativo não pode sinalizar emergência térmica ou piso ativo."
                )
        if self.emergencia_termica:
            if self.modo != "max":
                raise ValueError("Emergência térmica exige modo 'max'.")
            if (self.aplicado_cpu_pct is not None and self.aplicado_cpu_pct != 100) or (
                self.aplicado_gpu_pct is not None and self.aplicado_gpu_pct != 100
            ):
                raise ValueError("Emergência térmica exige 100% nas ventoinhas aplicadas.")

    @property
    def rotulo_modo(self) -> str:
        return ROTULOS_MODO_CONTROLE.get(self.modo, self.modo)

    def to_dict(self) -> dict:
        dados = asdict(self)
        dados["rotulo_modo"] = self.rotulo_modo
        return dados

    @classmethod
    def from_dict(cls, dados: dict) -> EstadoControleVentoinhas:
        return cls(
            servico_ativo=bool(dados.get("servico_ativo", False)),
            origem=dados.get("origem", "simulado"),
            modo=dados.get("modo", "auto"),
            alvo_cpu_pct=dados.get("alvo_cpu_pct"),
            alvo_gpu_pct=dados.get("alvo_gpu_pct"),
            aplicado_cpu_pct=dados.get("aplicado_cpu_pct"),
            aplicado_gpu_pct=dados.get("aplicado_gpu_pct"),
            preset_curva=dados.get("preset_curva"),
            piso_seguranca_ativo=bool(dados.get("piso_seguranca_ativo", False)),
            emergencia_termica=bool(dados.get("emergencia_termica", False)),
            falhas_sensor_consecutivas=int(dados.get("falhas_sensor_consecutivas", 0)),
            ultimo_evento=str(dados.get("ultimo_evento", "")),
            atualizado_em=str(dados.get("atualizado_em", agora_iso())),
            versao_contrato=str(dados.get("versao_contrato", VERSAO_CONTRATO_CONTROLE)),
        )


@runtime_checkable
class ProtocoloClienteControle(Protocol):
    """Interface usada pela UI para consultar e comandar o serviço asterd."""

    def disponivel(self) -> bool:
        """Retorna True se o serviço responde ao ping."""
        ...

    def obter_status(self) -> EstadoControleVentoinhas:
        """Obtém o estado atual do controlador."""
        ...

    def definir_automatico(self) -> EstadoControleVentoinhas:
        """Restaura o controle automático do firmware."""
        ...

    def definir_maximo(self) -> EstadoControleVentoinhas:
        """Coloca ambas as ventoinhas em velocidade máxima."""
        ...

    def definir_manual(self, cpu_pct: int, gpu_pct: int) -> EstadoControleVentoinhas:
        """Aplica percentuais manuais sujeitos ao piso térmico de segurança."""
        ...

    def definir_curva(self, preset: str) -> EstadoControleVentoinhas:
        """Ativa um preset de curva térmica validado."""
        ...

    def restaurar_automatico(self) -> EstadoControleVentoinhas:
        """Atalho de recuperação imediata para o controle do firmware."""
        ...

    def definir_perfil_termico(self, perfil: str) -> EstadoControleVentoinhas:
        """Define um perfil Acer permitido pela interface platform-profile."""
        ...
