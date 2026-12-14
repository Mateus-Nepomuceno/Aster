"""Lógica pura de apresentação do controle de ventoinhas (Ciclo 2, sem GTK).

Transforma `EstadoControleVentoinhas` e exceções do contrato v2.0 em estados
imutáveis prontos para a interface GTK 4 / libadwaita e testáveis sem display.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from aster.controle_contrato import (
    ROTULOS_MODO_CONTROLE,
    ROTULOS_PRESET_CURVA,
    AcessoNegadoControle,
    EstadoControleVentoinhas,
    ModoControleVentoinha,
    ServicoIndisponivel,
)
from aster.ui.modelo import formatar_horario_local

TEXTO_SERVICO_INATIVO = (
    "Serviço asterd não está ativo. O painel opera em modo somente leitura "
    "enquanto o firmware mantém o controle automático das ventoinhas."
)


@dataclass(frozen=True)
class EstadoControleUI:
    cliente_configurado: bool
    servico_ativo: bool
    controles_habilitados: bool
    eh_simulado: bool
    origem_texto: str
    status_servico_texto: str
    modo: ModoControleVentoinha
    modo_texto: str
    preset_curva: str | None
    preset_curva_texto: str | None
    alvo_cpu_pct: int | None
    alvo_gpu_pct: int | None
    aplicado_cpu_pct: int | None
    aplicado_gpu_pct: int | None
    piso_seguranca_ativo: bool
    piso_resumo_texto: str | None
    emergencia_termica: bool
    emergencia_texto: str | None
    falhas_sensor_consecutivas: int
    ultimo_evento: str
    horario_texto: str
    acesso_negado: bool = False
    erro_controle: str | None = None
    mostrar_destaque_restaurar: bool = False
    estado_confirmado: bool = True


def _formatar_pct(valor: int | None) -> str:
    return f"{valor}%" if valor is not None else "Indisponível"


def _estado_sem_confirmacao(estado: EstadoControleUI) -> EstadoControleUI:
    """Remove o último status do serviço, que não confirma o estado físico atual."""
    return replace(
        estado,
        servico_ativo=False,
        controles_habilitados=False,
        estado_confirmado=False,
        modo="auto",
        modo_texto="Indisponível (estado não confirmado)",
        preset_curva=None,
        preset_curva_texto=None,
        alvo_cpu_pct=None,
        alvo_gpu_pct=None,
        aplicado_cpu_pct=None,
        aplicado_gpu_pct=None,
        piso_seguranca_ativo=False,
        piso_resumo_texto=None,
        emergencia_termica=False,
        emergencia_texto=None,
        falhas_sensor_consecutivas=0,
        ultimo_evento=(
            "O último status do serviço não confirma o estado atual das ventoinhas. "
            "Consulte a leitura do firmware."
        ),
        horario_texto="",
        mostrar_destaque_restaurar=False,
    )


def descrever_piso_seguranca(estado: EstadoControleVentoinhas) -> str | None:
    if not estado.piso_seguranca_ativo:
        return None
    if (
        estado.alvo_cpu_pct is not None
        or estado.alvo_gpu_pct is not None
        or estado.aplicado_cpu_pct is not None
        or estado.aplicado_gpu_pct is not None
    ):
        return (
            "Piso térmico de segurança elevou a rotação mínima: "
            f"pedido CPU {_formatar_pct(estado.alvo_cpu_pct)} / GPU {_formatar_pct(estado.alvo_gpu_pct)} "
            f"→ aplicado CPU {_formatar_pct(estado.aplicado_cpu_pct)} / GPU {_formatar_pct(estado.aplicado_gpu_pct)}."
        )
    return "Piso térmico de segurança ativo para proteger o equipamento sob carga térmica."


def construir_estado_controle_sem_servico() -> EstadoControleUI:
    """Retorna estado informativo quando não há cliente de controle configurado."""
    return EstadoControleUI(
        cliente_configurado=False,
        servico_ativo=False,
        controles_habilitados=False,
        eh_simulado=False,
        origem_texto="Sem serviço de controle",
        status_servico_texto="Serviço asterd inativo (somente monitoramento)",
        modo="auto",
        modo_texto=ROTULOS_MODO_CONTROLE["auto"],
        preset_curva=None,
        preset_curva_texto=None,
        alvo_cpu_pct=None,
        alvo_gpu_pct=None,
        aplicado_cpu_pct=None,
        aplicado_gpu_pct=None,
        piso_seguranca_ativo=False,
        piso_resumo_texto=None,
        emergencia_termica=False,
        emergencia_texto=None,
        falhas_sensor_consecutivas=0,
        ultimo_evento=TEXTO_SERVICO_INATIVO,
        horario_texto="",
        acesso_negado=False,
        erro_controle=None,
        mostrar_destaque_restaurar=False,
        estado_confirmado=False,
    )


def construir_estado_controle(estado: EstadoControleVentoinhas) -> EstadoControleUI:
    """Converte o estado retornado pelo serviço asterd (real ou simulado)."""
    eh_simulado = estado.origem == "simulado"
    origem_texto = "Controle simulado" if eh_simulado else "Controle real"
    status_texto = (
        "Serviço asterd ativo (simulado)"
        if estado.servico_ativo and eh_simulado
        else (
            "Serviço asterd ativo"
            if estado.servico_ativo
            else "Serviço asterd indisponível"
        )
    )
    preset_texto = (
        ROTULOS_PRESET_CURVA.get(estado.preset_curva, estado.preset_curva)
        if estado.preset_curva
        else None
    )
    emergencia_texto = (
        "Emergência térmica ativa: o serviço elevou as ventoinhas para 100% "
        "até a temperatura retornar a uma faixa segura."
        if estado.emergencia_termica
        else None
    )
    return EstadoControleUI(
        cliente_configurado=True,
        servico_ativo=estado.servico_ativo,
        controles_habilitados=estado.servico_ativo and not eh_simulado,
        eh_simulado=eh_simulado,
        origem_texto=origem_texto,
        status_servico_texto=status_texto,
        modo=estado.modo,
        modo_texto=estado.rotulo_modo,
        preset_curva=estado.preset_curva,
        preset_curva_texto=preset_texto,
        alvo_cpu_pct=estado.alvo_cpu_pct,
        alvo_gpu_pct=estado.alvo_gpu_pct,
        aplicado_cpu_pct=estado.aplicado_cpu_pct,
        aplicado_gpu_pct=estado.aplicado_gpu_pct,
        piso_seguranca_ativo=estado.piso_seguranca_ativo,
        piso_resumo_texto=descrever_piso_seguranca(estado),
        emergencia_termica=estado.emergencia_termica,
        emergencia_texto=emergencia_texto,
        falhas_sensor_consecutivas=estado.falhas_sensor_consecutivas,
        ultimo_evento=estado.ultimo_evento or "Sem eventos registrados.",
        horario_texto=formatar_horario_local(estado.atualizado_em),
        acesso_negado=False,
        erro_controle=None,
        mostrar_destaque_restaurar=estado.servico_ativo
        and (estado.modo != "auto" or estado.emergencia_termica),
    )


def marcar_erro_controle(
    estado_anterior: EstadoControleUI | None,
    erro: Exception | str,
    eh_simulado: bool = False,
) -> EstadoControleUI:
    """Reflete erro de serviço, permissão ou comando sem fingir aplicação."""
    detalhe = str(erro).strip() or "Erro desconhecido no serviço de controle."
    base = (
        estado_anterior
        if estado_anterior is not None and estado_anterior.cliente_configurado
        else None
    ) or EstadoControleUI(
        cliente_configurado=True,
        servico_ativo=False,
        controles_habilitados=False,
        eh_simulado=eh_simulado,
        origem_texto="Controle simulado" if eh_simulado else "Controle real",
        status_servico_texto="Serviço asterd indisponível",
        modo="auto",
        modo_texto=ROTULOS_MODO_CONTROLE["auto"],
        preset_curva=None,
        preset_curva_texto=None,
        alvo_cpu_pct=None,
        alvo_gpu_pct=None,
        aplicado_cpu_pct=None,
        aplicado_gpu_pct=None,
        piso_seguranca_ativo=False,
        piso_resumo_texto=None,
        emergencia_termica=False,
        emergencia_texto=None,
        falhas_sensor_consecutivas=0,
        ultimo_evento=TEXTO_SERVICO_INATIVO,
        horario_texto="",
    )

    if isinstance(erro, ServicoIndisponivel):
        return replace(
            _estado_sem_confirmacao(base),
            cliente_configurado=True,
            servico_ativo=False,
            controles_habilitados=False,
            status_servico_texto="Serviço asterd indisponível",
            acesso_negado=False,
            erro_controle=detalhe,
        )

    if isinstance(erro, AcessoNegadoControle):
        return replace(
            _estado_sem_confirmacao(base),
            cliente_configurado=True,
            servico_ativo=False,
            controles_habilitados=False,
            status_servico_texto="Permissão negada pelo serviço asterd",
            acesso_negado=True,
            erro_controle=detalhe,
        )

    return replace(
        _estado_sem_confirmacao(base),
        cliente_configurado=True,
        servico_ativo=False,
        controles_habilitados=False,
        status_servico_texto="Status do serviço não confirmado",
        erro_controle=detalhe,
    )
