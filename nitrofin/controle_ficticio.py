"""Cliente fictício em memória para desenvolvimento paralelo da UI de controle.

Simula o serviço `nitrofind` (ativo, indisponível, permissão negada, piso térmico
e emergência) sem abrir sockets nem escrever no sistema real.
"""

from __future__ import annotations

from .controle_contrato import (
    CURVAS_PADRAO,
    TEMP_CRITICA_CPU_C,
    TEMP_CRITICA_GPU_C,
    AcessoNegadoControle,
    ComandoInvalidoControle,
    EstadoControleVentoinhas,
    ServicoIndisponivel,
    calcular_piso_seguranca,
    validar_percentual_ventoinha,
)

CENARIOS_CONTROLE_FICTICIO = (
    "ativo_auto",
    "servico_indisponivel",
    "acesso_negado",
    "carga_alta_piso",
    "emergencia_termica",
)


class ClienteControleFicticio:
    """Implementa `ProtocoloClienteControle` integralmente em memória."""

    def __init__(
        self,
        cenario: str = "ativo_auto",
        temp_cpu_c: float | None = None,
        temp_gpu_c: float | None = None,
    ) -> None:
        if cenario not in CENARIOS_CONTROLE_FICTICIO:
            raise ValueError(
                f"Cenário de controle desconhecido: {cenario!r}. "
                f"Use um de: {', '.join(CENARIOS_CONTROLE_FICTICIO)}"
            )
        self.cenario = cenario
        self._temp_cpu_c = (
            temp_cpu_c
            if temp_cpu_c is not None
            else (86.0 if cenario == "carga_alta_piso" else (96.0 if cenario == "emergencia_termica" else 64.0))
        )
        self._temp_gpu_c = (
            temp_gpu_c
            if temp_gpu_c is not None
            else (80.0 if cenario == "carga_alta_piso" else (91.0 if cenario == "emergencia_termica" else None))
        )

        if cenario == "emergencia_termica":
            self._estado = EstadoControleVentoinhas(
                servico_ativo=True,
                origem="simulado",
                modo="max",
                alvo_cpu_pct=100,
                alvo_gpu_pct=100,
                aplicado_cpu_pct=100,
                aplicado_gpu_pct=100,
                piso_seguranca_ativo=True,
                emergencia_termica=True,
                ultimo_evento="Emergência térmica simulada: ventoinhas elevadas para 100%.",
            )
        elif cenario == "servico_indisponivel":
            self._estado = EstadoControleVentoinhas(
                servico_ativo=False,
                origem="simulado",
                modo="auto",
                ultimo_evento="Serviço nitrofind não está ativo (somente monitoramento).",
            )
        else:
            self._estado = EstadoControleVentoinhas(
                servico_ativo=True,
                origem="simulado",
                modo="auto",
                ultimo_evento="Controle automático do firmware ativo (simulado).",
            )

    def _checar_disponibilidade(self) -> None:
        if self.cenario == "servico_indisponivel":
            raise ServicoIndisponivel("Serviço nitrofind indisponível na simulação.")

    def _checar_permissao(self) -> None:
        self._checar_disponibilidade()
        if self.cenario == "acesso_negado":
            raise AcessoNegadoControle(
                "Permissão negada: usuário fora do grupo autorizado para controle de ventoinhas."
            )

    def disponivel(self) -> bool:
        return self.cenario != "servico_indisponivel"

    def obter_status(self) -> EstadoControleVentoinhas:
        self._checar_disponibilidade()
        return self._estado

    def definir_automatico(self) -> EstadoControleVentoinhas:
        self._checar_permissao()
        self._estado = EstadoControleVentoinhas(
            servico_ativo=True,
            origem="simulado",
            modo="auto",
            ultimo_evento="Controle devolvido ao modo automático do firmware (simulado).",
        )
        return self._estado

    def restaurar_automatico(self) -> EstadoControleVentoinhas:
        return self.definir_automatico()

    def definir_maximo(self) -> EstadoControleVentoinhas:
        self._checar_permissao()
        self._estado = EstadoControleVentoinhas(
            servico_ativo=True,
            origem="simulado",
            modo="max",
            alvo_cpu_pct=100,
            alvo_gpu_pct=100,
            aplicado_cpu_pct=100,
            aplicado_gpu_pct=100,
            ultimo_evento="Ventoinhas em velocidade máxima (simulado).",
        )
        return self._estado

    def _em_emergencia(self) -> bool:
        return (
            self._estado.emergencia_termica
            or (self._temp_cpu_c is not None and self._temp_cpu_c >= TEMP_CRITICA_CPU_C)
            or (self._temp_gpu_c is not None and self._temp_gpu_c >= TEMP_CRITICA_GPU_C)
        )

    def _estado_emergencia(self, motivo: str) -> EstadoControleVentoinhas:
        self._estado = EstadoControleVentoinhas(
            servico_ativo=True,
            origem="simulado",
            modo="max",
            alvo_cpu_pct=100,
            alvo_gpu_pct=100,
            aplicado_cpu_pct=100,
            aplicado_gpu_pct=100,
            piso_seguranca_ativo=True,
            emergencia_termica=True,
            ultimo_evento=motivo,
        )
        return self._estado

    def definir_manual(self, cpu_pct: int, gpu_pct: int) -> EstadoControleVentoinhas:
        self._checar_permissao()
        try:
            cpu_req = validar_percentual_ventoinha(cpu_pct, "CPU")
            gpu_req = validar_percentual_ventoinha(gpu_pct, "GPU")
        except ValueError as exc:
            raise ComandoInvalidoControle(str(exc)) from exc

        if self._em_emergencia():
            return self._estado_emergencia(
                "Emergência térmica ativa: pedido manual bloqueado; ventoinhas mantidas em 100% (simulado)."
            )

        piso_cpu = calcular_piso_seguranca(self._temp_cpu_c)
        piso_gpu = calcular_piso_seguranca(self._temp_gpu_c)
        cpu_efetivo = max(cpu_req, piso_cpu)
        gpu_efetivo = max(gpu_req, piso_gpu)
        piso_ativo = (cpu_efetivo > cpu_req) or (gpu_efetivo > gpu_req)

        evento = (
            f"Piso térmico de segurança aplicado (CPU {cpu_efetivo}%, GPU {gpu_efetivo}%) na simulação."
            if piso_ativo
            else f"Modo manual aplicado (CPU {cpu_efetivo}%, GPU {gpu_efetivo}%) na simulação."
        )
        self._estado = EstadoControleVentoinhas(
            servico_ativo=True,
            origem="simulado",
            modo="manual",
            alvo_cpu_pct=cpu_req,
            alvo_gpu_pct=gpu_req,
            aplicado_cpu_pct=cpu_efetivo,
            aplicado_gpu_pct=gpu_efetivo,
            piso_seguranca_ativo=piso_ativo,
            ultimo_evento=evento,
        )
        return self._estado

    def definir_curva(self, preset: str) -> EstadoControleVentoinhas:
        self._checar_permissao()
        if preset not in CURVAS_PADRAO:
            raise ComandoInvalidoControle(
                f"Preset de curva desconhecido: {preset!r}. Use: {', '.join(CURVAS_PADRAO)}"
            )
        if self._em_emergencia():
            return self._estado_emergencia(
                f"Emergência térmica ativa: curva '{preset}' sobreposta; ventoinhas mantidas em 100% (simulado)."
            )
        piso_cpu = calcular_piso_seguranca(self._temp_cpu_c)
        piso_gpu = calcular_piso_seguranca(self._temp_gpu_c)
        base = {"silencioso": 35, "equilibrado": 50, "desempenho": 70}[preset]
        cpu_efetivo = max(base, piso_cpu)
        gpu_efetivo = max(base, piso_gpu)
        piso_ativo = (cpu_efetivo > base) or (gpu_efetivo > base)

        self._estado = EstadoControleVentoinhas(
            servico_ativo=True,
            origem="simulado",
            modo="curva",
            alvo_cpu_pct=base,
            alvo_gpu_pct=base,
            aplicado_cpu_pct=cpu_efetivo,
            aplicado_gpu_pct=gpu_efetivo,
            preset_curva=preset,
            piso_seguranca_ativo=piso_ativo,
            ultimo_evento=f"Curva '{preset}' ativada na simulação.",
        )
        return self._estado
