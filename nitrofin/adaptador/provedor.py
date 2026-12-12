"""Provedor Linux somente leitura que implementa `ProvedorLeitura` do contrato v1.0.

Revalida dinamicamente os caminhos sysfs a cada coleta (sem fixar índices numéricos
de `hwmon` ou `platform-profile`), registra a última leitura válida e o tempo
decorrido, e nunca executa operações de escrita ou ativa serviços.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Callable

from ..contrato import OrigemDados, SnapshotSistema, agora_iso
from .sysfs import (
    ler_bateria,
    ler_estado_dgpu,
    ler_identificacao_equipamento,
    ler_perfil_termico,
    ler_recursos_opcionais,
    ler_sensores_temperatura,
    ler_ventoinhas,
    localizar_hwmon,
)
from .tuned import (
    LeitorEnergiaSistema,
    LeitorTuneD,
    combinar_conflito_energia,
)


class ProvedorAcerLinux:
    """Adaptador Linux somente leitura para o Acer Nitro AN515-58 (e sysfs simulado)."""

    def __init__(
        self,
        sys_root: Path | str = Path("/sys"),
        *,
        origem: OrigemDados | None = None,
        leitor_energia: LeitorEnergiaSistema | None = None,
        permitir_fallback_cpu: bool = True,
        kernel: str | None = None,
        relogio: Callable[[], float] | None = None,
    ) -> None:
        self.sys_root = Path(sys_root)
        if origem is not None:
            if origem not in ("real", "simulado"):
                raise ValueError(f"Origem de dados inválida: {origem!r}")
            self.origem: OrigemDados = origem
        else:
            self.origem = "real" if self.sys_root == Path("/sys") else "simulado"

        self._leitor_energia: LeitorEnergiaSistema = leitor_energia or LeitorTuneD()
        self._permitir_fallback_cpu = permitir_fallback_cpu
        self._kernel = kernel
        self._relogio = relogio or time.monotonic

        self._ultima_leitura_valida_iso: str | None = None
        self._ultima_leitura_valida_mono: float | None = None

    @property
    def ultima_leitura_valida_em(self) -> str | None:
        """Timestamp ISO-8601 UTC da última coleta com ao menos uma leitura válida."""
        return self._ultima_leitura_valida_iso

    def tempo_desde_ultima_valida_s(self) -> float | None:
        """Tempo decorrido em segundos desde a última coleta válida, ou None se não houver."""
        if self._ultima_leitura_valida_mono is None:
            return None
        decorrido = self._relogio() - self._ultima_leitura_valida_mono
        return round(max(0.0, decorrido), 3)

    def coletar_snapshot(self) -> SnapshotSistema:
        """Coleta um snapshot imutável e estritamente somente leitura do equipamento."""
        coletado_em = agora_iso()
        equipamento = ler_identificacao_equipamento(self.sys_root, kernel=self._kernel)
        dgpu_estado = ler_estado_dgpu(self.sys_root)

        res_sensores = ler_sensores_temperatura(
            self.sys_root,
            dgpu_estado=dgpu_estado,
            permitir_fallback_cpu=self._permitir_fallback_cpu,
        )
        ventoinhas = ler_ventoinhas(self.sys_root)
        perfil_termico = ler_perfil_termico(self.sys_root)
        energia_bruta = self._leitor_energia.ler_estado()
        energia_sistema = combinar_conflito_energia(energia_bruta, perfil_termico)
        bateria = ler_bateria(self.sys_root)
        recursos_opcionais = ler_recursos_opcionais(self.sys_root, bateria=bateria)

        tem_leitura_valida = any(s.disponivel for s in res_sensores.sensores) or any(
            v.disponivel for v in ventoinhas
        )
        if tem_leitura_valida:
            self._ultima_leitura_valida_iso = coletado_em
            self._ultima_leitura_valida_mono = self._relogio()

        avisos: list[str] = []
        if self.origem == "simulado":
            avisos.append("Leitura realizada em árvore sysfs simulada.")
        if res_sensores.cpu_usou_fallback and res_sensores.fonte_fallback_cpu:
            avisos.append(
                f"Temperatura do processador obtida via fallback ({res_sensores.fonte_fallback_cpu})."
            )
        if energia_sistema.conflito_potencial:
            avisos.append(
                "Divergência detectada entre perfil de energia do sistema e perfil térmico Acer."
            )
        if not equipamento.driver_acer_presente:
            avisos.append("Driver nativo acer_wmi não detectado neste ambiente.")
        avisos.append(
            "Modo somente leitura: o firmware mantém o controle automático das ventoinhas."
        )

        return SnapshotSistema(
            origem=self.origem,
            equipamento=equipamento,
            sensores=res_sensores.sensores,
            ventoinhas=ventoinhas,
            perfil_termico=perfil_termico,
            energia_sistema=energia_sistema,
            bateria=bateria,
            recursos_opcionais=recursos_opcionais,
            dgpu_estado=dgpu_estado,
            avisos=tuple(avisos),
            somente_leitura=True,
            coletado_em=coletado_em,
        )

    def capacidades(self) -> dict:
        """Descreve os recursos detectados dinamicamente sem realizar escritas."""
        snap = self.coletar_snapshot()
        hwmon_acer = localizar_hwmon(self.sys_root, "acer")
        return {
            "origem": snap.origem,
            "somente_leitura": True,
            "driver_acer": snap.equipamento.driver_acer_presente,
            "hwmon_acer": hwmon_acer.name if hwmon_acer is not None else None,
            "platform_profile_fonte": snap.perfil_termico.fonte,
            "sensores": [s.chave for s in snap.sensores if s.disponivel],
            "ventoinhas": [v.chave for v in snap.ventoinhas if v.disponivel],
            "perfil_termico": snap.perfil_termico.disponivel,
            "energia_sistema": snap.energia_sistema.disponivel,
            "servico_energia": snap.energia_sistema.servico,
            "bateria": snap.bateria.presente,
            "rgb_quatro_zonas": snap.recursos_opcionais.rgb_quatro_zonas_detectado,
            "limite_carga": snap.recursos_opcionais.limite_carga_detectado,
            "controle_fisico_autorizado": False,
            "ultima_leitura_valida_em": self.ultima_leitura_valida_em,
            "tempo_desde_ultima_valida_s": self.tempo_desde_ultima_valida_s(),
        }
