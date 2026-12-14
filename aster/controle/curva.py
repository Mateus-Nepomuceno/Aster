"""Motor de curvas térmicas, histerese, rampa de descida, piso de segurança e emergência.

Módulo 100% puro (sem escrita em arquivos nem sockets). A matemática de
interpolação linear, histerese, rampa de descida, piso térmico obrigatório e
emergência segue o desenho de thomasmartinoa/nitro-control (licença MIT abaixo).
https://github.com/thomasmartinoa/nitro-control/blob/373b745895cf58c16dd424c133eaa3bf9d99843d/nitrocontrol/fancurve.py

MIT License

Copyright (c) 2026 thomasmartinoa

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from ..controle_contrato import (
    HISTERESE_C,
    RAMPA_DESCIDA_PCT_S,
    RESFRIAMENTO_EMERGENCIA_C,
    TEMP_CRITICA_CPU_C,
    TEMP_CRITICA_GPU_C,
    calcular_piso_seguranca,
    validar_curva,
    validar_percentual_ventoinha,
)


@dataclass(frozen=True)
class DecisaoTermica:
    """Decisão calculada para CPU e GPU após aplicar curva/manual, piso e emergência."""

    alvo_cpu_pct: int
    alvo_gpu_pct: int
    aplicado_cpu_pct: int
    aplicado_gpu_pct: int
    piso_seguranca_ativo: bool
    emergencia_termica: bool
    motivo: str


def interpolar_curva(pontos: Sequence[tuple[int, int]], temp_c: float) -> int:
    """Interpola linearmente o percentual da ventoinha para uma curva monotônica."""
    if not pontos:
        raise ValueError("A curva não pode estar vazia.")

    if temp_c <= pontos[0][0]:
        return int(pontos[0][1])
    if temp_c >= pontos[-1][0]:
        return int(pontos[-1][1])

    for (t0, p0), (t1, p1) in zip(pontos, pontos[1:]):
        if t0 <= temp_c <= t1:
            if t1 == t0:
                return int(p1)
            frac = (temp_c - t0) / (t1 - t0)
            pct = p0 + frac * (p1 - p0)
            return max(0, min(100, int(round(pct))))

    return int(pontos[-1][1])


class AvaliadorCanalCurva:
    """Avalia um canal (CPU ou GPU) com histerese, rampa de descida e piso térmico."""

    def __init__(
        self,
        *,
        histerese_c: float = HISTERESE_C,
        rampa_descida_pct_s: float = RAMPA_DESCIDA_PCT_S,
    ) -> None:
        self.histerese_c = float(histerese_c)
        self.rampa_descida_pct_s = float(rampa_descida_pct_s)
        self.ultima_temp_ref: float | None = None
        self.ultimo_pct: float | None = None
        self.ultimo_instante: float | None = None

    def resetar(self) -> None:
        self.ultima_temp_ref = None
        self.ultimo_pct = None
        self.ultimo_instante = None

    def fixar_patamar(self, pct: float, instante_s: float) -> None:
        """Sincroniza o estado interno (ex.: após saída de emergência térmica em 100%)."""
        self.ultimo_pct = max(0.0, min(100.0, float(pct)))
        self.ultimo_instante = float(instante_s)

    def avaliar(
        self,
        pontos: Sequence[tuple[int, int]],
        temp_c: float | None,
        instante_s: float,
    ) -> tuple[int, int, bool]:
        """Retorna `(alvo_curva_pct, aplicado_pct, piso_ativo)` para o canal."""
        if temp_c is None:
            # Canal sem temperatura (ex.: GPU suspensa em D3cold): retorna suavemente à base da curva.
            alvo_curva = int(pontos[0][1])
            piso = 0
        else:
            piso = calcular_piso_seguranca(temp_c)
            if self.ultima_temp_ref is None or temp_c >= self.ultima_temp_ref:
                self.ultima_temp_ref = temp_c
            elif (self.ultima_temp_ref - temp_c) >= self.histerese_c:
                self.ultima_temp_ref = temp_c

            alvo_curva = interpolar_curva(pontos, self.ultima_temp_ref)

        # Subida é imediata; descida respeita rampa máxima (4%/s por padrão).
        if self.ultimo_pct is None or alvo_curva >= self.ultimo_pct:
            pos_rampa = float(alvo_curva)
        else:
            dt_s = (
                max(0.0, instante_s - self.ultimo_instante)
                if self.ultimo_instante is not None
                else 0.0
            )
            queda_max = self.rampa_descida_pct_s * dt_s
            pos_rampa = max(float(alvo_curva), self.ultimo_pct - queda_max)

        aplicado_float = max(pos_rampa, float(piso))
        aplicado_int = max(piso, min(100, int(round(aplicado_float))))
        piso_ativo = piso > 0 and aplicado_int > int(round(pos_rampa))

        self.ultimo_pct = max(aplicado_float, float(aplicado_int)) if piso_ativo else aplicado_float
        self.ultimo_instante = float(instante_s)
        return alvo_curva, aplicado_int, piso_ativo


class MotorCurvaTermica:
    """Coordena emergência térmica crítica, piso obrigatório e curvas CPU/GPU."""

    def __init__(
        self,
        *,
        histerese_c: float = HISTERESE_C,
        rampa_descida_pct_s: float = RAMPA_DESCIDA_PCT_S,
        temp_critica_cpu_c: float = TEMP_CRITICA_CPU_C,
        temp_critica_gpu_c: float = TEMP_CRITICA_GPU_C,
        resfriamento_emergencia_c: float = RESFRIAMENTO_EMERGENCIA_C,
    ) -> None:
        self.temp_critica_cpu_c = float(temp_critica_cpu_c)
        self.temp_critica_gpu_c = float(temp_critica_gpu_c)
        self.resfriamento_emergencia_c = float(resfriamento_emergencia_c)
        self.emergencia_termica: bool = False
        self.canal_cpu = AvaliadorCanalCurva(
            histerese_c=histerese_c,
            rampa_descida_pct_s=rampa_descida_pct_s,
        )
        self.canal_gpu = AvaliadorCanalCurva(
            histerese_c=histerese_c,
            rampa_descida_pct_s=rampa_descida_pct_s,
        )

    def resetar(self) -> None:
        """Limpa histerese, rampa e estado de emergência térmica."""
        self.emergencia_termica = False
        self.canal_cpu.resetar()
        self.canal_gpu.resetar()

    def atualizar_emergencia(
        self,
        temp_cpu_c: float | None,
        temp_gpu_c: float | None,
    ) -> bool:
        """Avalia disparo e liberação de emergência térmica (com margem de resfriamento de 10 °C)."""
        cpu_critico = temp_cpu_c is not None and temp_cpu_c >= self.temp_critica_cpu_c
        gpu_critico = temp_gpu_c is not None and temp_gpu_c >= self.temp_critica_gpu_c
        if cpu_critico or gpu_critico:
            self.emergencia_termica = True
            return True

        if self.emergencia_termica:
            limiar_cpu_ok = self.temp_critica_cpu_c - self.resfriamento_emergencia_c
            limiar_gpu_ok = self.temp_critica_gpu_c - self.resfriamento_emergencia_c
            tem_leitura = temp_cpu_c is not None or temp_gpu_c is not None
            cpu_resfriou = temp_cpu_c is None or temp_cpu_c <= limiar_cpu_ok
            gpu_resfriou = temp_gpu_c is None or temp_gpu_c <= limiar_gpu_ok
            if tem_leitura and cpu_resfriou and gpu_resfriou:
                self.emergencia_termica = False

        return self.emergencia_termica

    def avaliar_manual(
        self,
        cpu_pct: int,
        gpu_pct: int,
        temp_cpu_c: float | None,
        temp_gpu_c: float | None,
        *,
        instante_s: float = 0.0,
    ) -> DecisaoTermica:
        """Aplica piso de segurança e emergência térmica sobre um pedido manual."""
        cpu_req = validar_percentual_ventoinha(cpu_pct, "CPU")
        gpu_req = validar_percentual_ventoinha(gpu_pct, "GPU")

        if self.atualizar_emergencia(temp_cpu_c, temp_gpu_c):
            self.canal_cpu.fixar_patamar(100.0, instante_s)
            self.canal_gpu.fixar_patamar(100.0, instante_s)
            return DecisaoTermica(
                alvo_cpu_pct=cpu_req,
                alvo_gpu_pct=gpu_req,
                aplicado_cpu_pct=100,
                aplicado_gpu_pct=100,
                piso_seguranca_ativo=True,
                emergencia_termica=True,
                motivo="Emergência térmica crítica: ventoinhas forçadas a 100% (máximo).",
            )

        piso_cpu = calcular_piso_seguranca(temp_cpu_c)
        piso_gpu = calcular_piso_seguranca(temp_gpu_c)
        cpu_efetivo = max(cpu_req, piso_cpu)
        gpu_efetivo = max(gpu_req, piso_gpu)
        piso_ativo = (cpu_efetivo > cpu_req) or (gpu_efetivo > gpu_req)

        motivo = (
            f"Piso térmico de segurança aplicado (CPU {cpu_efetivo}%, GPU {gpu_efetivo}%)."
            if piso_ativo
            else f"Modo manual aplicado (CPU {cpu_efetivo}%, GPU {gpu_efetivo}%)."
        )
        return DecisaoTermica(
            alvo_cpu_pct=cpu_req,
            alvo_gpu_pct=gpu_req,
            aplicado_cpu_pct=cpu_efetivo,
            aplicado_gpu_pct=gpu_efetivo,
            piso_seguranca_ativo=piso_ativo,
            emergencia_termica=False,
            motivo=motivo,
        )

    def avaliar_curva(
        self,
        curva_cpu: Sequence[tuple[int, int]],
        curva_gpu: Sequence[tuple[int, int]],
        temp_cpu_c: float | None,
        temp_gpu_c: float | None,
        *,
        instante_s: float,
    ) -> DecisaoTermica:
        """Avalia as curvas CPU/GPU aplicando histerese, rampa, piso térmico e emergência."""
        pontos_cpu = validar_curva(curva_cpu)
        pontos_gpu = validar_curva(curva_gpu)

        if self.atualizar_emergencia(temp_cpu_c, temp_gpu_c):
            self.canal_cpu.fixar_patamar(100.0, instante_s)
            self.canal_gpu.fixar_patamar(100.0, instante_s)
            if temp_cpu_c is not None:
                self.canal_cpu.ultima_temp_ref = temp_cpu_c
            if temp_gpu_c is not None:
                self.canal_gpu.ultima_temp_ref = temp_gpu_c
            return DecisaoTermica(
                alvo_cpu_pct=100,
                alvo_gpu_pct=100,
                aplicado_cpu_pct=100,
                aplicado_gpu_pct=100,
                piso_seguranca_ativo=True,
                emergencia_termica=True,
                motivo="Emergência térmica crítica: ventoinhas forçadas a 100% (máximo).",
            )

        alvo_cpu, aplic_cpu, piso_cpu = self.canal_cpu.avaliar(pontos_cpu, temp_cpu_c, instante_s)
        alvo_gpu, aplic_gpu, piso_gpu = self.canal_gpu.avaliar(pontos_gpu, temp_gpu_c, instante_s)
        piso_ativo = piso_cpu or piso_gpu

        motivo = (
            f"Curva térmica com piso de segurança ativo (CPU {aplic_cpu}%, GPU {aplic_gpu}%)."
            if piso_ativo
            else f"Curva térmica aplicada (CPU {aplic_cpu}%, GPU {aplic_gpu}%)."
        )
        return DecisaoTermica(
            alvo_cpu_pct=alvo_cpu,
            alvo_gpu_pct=alvo_gpu,
            aplicado_cpu_pct=aplic_cpu,
            aplicado_gpu_pct=aplic_gpu,
            piso_seguranca_ativo=piso_ativo,
            emergencia_termica=False,
            motivo=motivo,
        )
