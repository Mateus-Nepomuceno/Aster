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
    *,
    exigir_telemetria: bool = True,
) -> tuple[SnapshotSistema | None, ProtocoloClienteControle | None, EstadoControleVentoinhas | None, Exception | None]:
    """Conecta ao socket sem bloquear GTK; qualquer status incerto é reportado."""
    from aster.controle import ClienteControleSocket

    snapshot = None
    if provedor is not None:
        try:
            snapshot = provedor.coletar_snapshot()
        except Exception:
            if exigir_telemetria:
                raise
        if snapshot is not None:
            estado = construir_estado_painel(snapshot)
            if exigir_telemetria and not telemetria_termica_valida(estado):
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


def controles_asterd_permitidos(
    telemetria_valida: bool,
    status: EstadoControleVentoinhas | None,
) -> bool:
    """Gate puro: somente telemetria fresca e status real ativo habilitam controle."""
    if not telemetria_valida or status is None or status.origem != "real" or not status.servico_ativo:
        return False
    estado_ui = construir_estado_controle(status)
    return bool(
        estado_ui.estado_confirmado and estado_ui.controles_habilitados
    )


class PerfilNaoConfirmado(RuntimeError):
    """Transporta a releitura efetiva sem tratar o pedido como sucesso."""

    def __init__(self, snapshot: SnapshotSistema):
        super().__init__("O firmware não confirmou o perfil solicitado na leitura posterior.")
        self.snapshot = snapshot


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

    if metodo == "definir_perfil_termico" and (
        status.modo != "auto" or not snapshot.perfil_termico.disponivel
        or argumentos[0] not in snapshot.perfil_termico.opcoes
        or not getattr(cliente, "suporta_perfil_termico", False)
    ):
        raise RuntimeError("Perfil indisponível ou controle fora do modo automático.")
    if not telemetria_termica_valida(telemetria):
        raise RuntimeError("A leitura expirou durante a consulta ao serviço.")
    resultado = getattr(cliente, metodo)(*argumentos)
    if metodo == "definir_perfil_termico":
        # O destaque só deve mudar depois de uma nova leitura do valor efetivo do driver.
        snapshot = provedor.coletar_snapshot()
        telemetria = construir_estado_painel(snapshot)
        if not telemetria_termica_valida(telemetria):
            raise RuntimeError(
                "Perfil enviado, mas a leitura térmica posterior não pôde ser confirmada."
            )
        if not snapshot.perfil_termico.disponivel or snapshot.perfil_termico.ativo != argumentos[0]:
            raise PerfilNaoConfirmado(snapshot)
    resultado_ui = construir_estado_controle(resultado)
    if (
        resultado.origem != "real"
        or not resultado.servico_ativo
        or not resultado_ui.estado_confirmado
        or not resultado_ui.controles_habilitados
    ):
        raise RuntimeError("O serviço não confirmou a ação; controles desabilitados.")
    return snapshot, resultado
