"""Operações de provedor e serviço para executar fora da main loop GTK."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from aster.contrato import ProvedorLeitura, SnapshotSistema
from aster.controle_contrato import EstadoControleVentoinhas, ProtocoloClienteControle
from aster.ui.modelo import construir_estado_painel, telemetria_termica_valida
from aster.ui.modelo_controle import construir_estado_controle


@dataclass(frozen=True)
class ResultadoColeta:
    snapshot: SnapshotSistema
    controle: EstadoControleVentoinhas | None
    erro_controle: Exception | None = None


def coletar_estado(
    provedor: ProvedorLeitura,
    cliente: ProtocoloClienteControle | None,
) -> ResultadoColeta:
    """Coleta telemetria e status em uma única tarefa serial, sem acessar widgets."""
    snapshot = provedor.coletar_snapshot()
    if cliente is None:
        return ResultadoColeta(snapshot=snapshot, controle=None)
    try:
        estado = cliente.obter_status()
    except Exception as exc:
        return ResultadoColeta(snapshot=snapshot, controle=None, erro_controle=exc)
    return ResultadoColeta(snapshot=snapshot, controle=estado)


def conectar_socket(
    provedor: ProvedorLeitura | None = None,
) -> tuple[SnapshotSistema | None, ProtocoloClienteControle | None, EstadoControleVentoinhas | None, Exception | None]:
    """Conecta ao socket sem bloquear GTK; qualquer status incerto é reportado."""
    from aster.controle import ClienteControleSocket

    snapshot = None
    if provedor is not None:
        snapshot = provedor.coletar_snapshot()
        estado = construir_estado_painel(snapshot)
        if not telemetria_termica_valida(estado):
            raise RuntimeError(
                "Inicialização bloqueada: é necessária uma temperatura real, válida e recente de CPU ou GPU."
            )

    cliente = ClienteControleSocket(timeout=0.25)
    try:
        if not cliente.disponivel():
            return snapshot, None, None, None
        return snapshot, cliente, cliente.obter_status(), None
    except Exception as exc:
        return snapshot, cliente, None, exc


def inicio_pos_autorizacao_permitido(
    autorizado: bool,
    telemetria_valida: bool,
    status: EstadoControleVentoinhas | None,
) -> bool:
    """Gate puro aplicado depois da autorização interativa e antes de StartUnit.

    `status=None` significa que o socket não está disponível (o serviço não
    confirmou atividade); quando existe status, ele precisa ser real e inativo.
    """
    return bool(
        autorizado
        and telemetria_valida
        and (status is None or (status.origem == "real" and not status.servico_ativo))
    )


def executar_acao_validada(
    provedor: ProvedorLeitura,
    cliente: ProtocoloClienteControle,
    estado_capturado,
    metodo: str,
    argumentos: tuple[Any, ...],
) -> tuple[SnapshotSistema, EstadoControleVentoinhas]:
    """Revalida telemetria e status imediatamente antes do comando.

    Esta função roda em worker. Recebe apenas referências aos provedores e valores
    imutáveis capturados na main loop; não lê nem modifica widgets ou estado GTK.
    """
    if getattr(cliente, "cenario", None) is not None:
        raise RuntimeError("Controle simulado: comandos físicos permanecem desabilitados.")
    if not telemetria_termica_valida(estado_capturado):
        raise RuntimeError("Ação bloqueada: a leitura capturada na interface expirou.")

    snapshot = provedor.coletar_snapshot()
    telemetria = construir_estado_painel(snapshot)
    if not telemetria_termica_valida(telemetria):
        raise RuntimeError(
            "Ação bloqueada: é necessária uma temperatura real, válida e recente de CPU ou GPU."
        )

    status = cliente.obter_status()
    status_ui = construir_estado_controle(status)
    if (
        status.origem != "real"
        or not status.servico_ativo
        or not status_ui.estado_confirmado
        or not status_ui.controles_habilitados
    ):
        raise RuntimeError("Ação bloqueada: o serviço real não confirmou um estado ativo.")

    resultado = getattr(cliente, metodo)(*argumentos)
    resultado_ui = construir_estado_controle(resultado)
    if (
        resultado.origem != "real"
        or not resultado.servico_ativo
        or not resultado_ui.estado_confirmado
        or not resultado_ui.controles_habilitados
    ):
        raise RuntimeError("O serviço não confirmou a ação; controles desabilitados.")
    return snapshot, resultado
