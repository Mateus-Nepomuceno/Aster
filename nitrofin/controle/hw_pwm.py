"""Controlador PWM segregado para escrita exclusiva nos 4 arquivos `pwm*` do `acer_wmi`.

Este é o ÚNICO módulo do Nitrofin autorizado a escrever em atributos PWM do
driver nativo `acer_wmi` (`pwm1`, `pwm2`, `pwm1_enable`, `pwm2_enable`), sempre
com descoberta dinâmica do `hwmon` de nome `acer`, contenção estrita via
`os.path.realpath` dentro de `sys_root` e validação de arquivo regular (`S_ISREG`).

A lógica de pré-carga de `pwmN` antes de `pwmN_enable = 1` e os códigos de modo
do driver `acer_wmi` (`0 = max`, `1 = manual`, `2 = auto`) seguem o detector de
thomasmartinoa/nitro-control, preservando a licença MIT abaixo.
https://github.com/thomasmartinoa/nitro-control/blob/373b745895cf58c16dd424c133eaa3bf9d99843d/nitrocontrol/hw.py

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

import os
import stat
from dataclasses import dataclass
from pathlib import Path

from ..adaptador.sysfs import (
    _dentro_da_base,
    ler_inteiro_sysfs,
    localizar_hwmon,
)
from ..controle_contrato import (
    ComandoInvalidoControle,
    ErroControle,
    validar_percentual_ventoinha,
)

# Lista fechada e imutável dos únicos arquivos sysfs autorizados para escrita.
ARQUIVOS_PWM_AUTORIZADOS: frozenset[str] = frozenset(
    {"pwm1", "pwm2", "pwm1_enable", "pwm2_enable"}
)

PWM_MIN = 0
PWM_MAX = 255

PWM_ENABLE_MAX = 0
PWM_ENABLE_MANUAL = 1
PWM_ENABLE_AUTO = 2
PWM_ENABLES_VALIDOS: frozenset[int] = frozenset(
    {PWM_ENABLE_MAX, PWM_ENABLE_MANUAL, PWM_ENABLE_AUTO}
)


@dataclass(frozen=True)
class EstadoBrutoPwm:
    """Leitura bruta atual dos canais PWM do hwmon Acer."""

    hwmon_acer: str
    pwm1: int | None
    pwm2: int | None
    pwm1_enable: int | None
    pwm2_enable: int | None


@dataclass(frozen=True)
class ResultadoEscritaPwm:
    """Diferencia comando aceito, valor escrito e leitura de retorno no sysfs."""

    hwmon_acer: str
    modo_solicitado: str
    pwm1_enable_escrito: int
    pwm2_enable_escrito: int
    pwm1_escrito: int | None = None
    pwm2_escrito: int | None = None
    pwm1_enable_lido: int | None = None
    pwm2_enable_lido: int | None = None
    pwm1_lido: int | None = None
    pwm2_lido: int | None = None
    retorno_confirmado: bool = False


def percentual_para_pwm(percentual: int, nome: str = "ventoinha") -> int:
    """Converte percentual validado (0..100%) para ciclo PWM (0..255)."""
    pct = validar_percentual_ventoinha(percentual, nome)
    return int(round((pct * PWM_MAX) / 100.0))


def pwm_para_percentual(pwm: int) -> int:
    """Converte ciclo PWM (0..255) para percentual inteiro (0..100%)."""
    if isinstance(pwm, bool) or not isinstance(pwm, int) or not (PWM_MIN <= pwm <= PWM_MAX):
        raise ValueError(f"Valor PWM fora da faixa 0..255: {pwm!r}")
    return int(round((pwm * 100.0) / PWM_MAX))


class ControladorPwmAcer:
    """Realiza leitura e escrita segura exclusivamente nos 4 arquivos PWM do `hwmon` `acer`."""

    def __init__(self, sys_root: Path | str = Path("/sys")) -> None:
        self.sys_root = Path(sys_root)

    def _localizar_pasta_acer(self) -> Path:
        """Descobre dinamicamente o `hwmon*` de nome `acer` dentro de `sys_root`."""
        pasta = localizar_hwmon(self.sys_root, "acer")
        if pasta is None:
            raise ErroControle("Dispositivo hwmon 'acer' não encontrado sob sys_root.")
        if not _dentro_da_base(pasta, self.sys_root):
            raise ErroControle("Caminho do hwmon 'acer' escapou de sys_root.")
        return pasta

    def _validar_alvo_escrita(self, pasta_acer: Path, nome_arquivo: str) -> Path:
        """Valida whitelist, ausência de traversal e contenção em `sys_root` e no `hwmon` `acer`.

        Retorna o caminho canônico do arquivo folha dentro do diretório `hwmon`
        resolvido para abertura posterior sem `O_CREAT` e com `O_NOFOLLOW`.
        """
        if (
            not isinstance(nome_arquivo, str)
            or nome_arquivo not in ARQUIVOS_PWM_AUTORIZADOS
            or "/" in nome_arquivo
            or "\\" in nome_arquivo
            or ".." in nome_arquivo
        ):
            raise ComandoInvalidoControle(
                f"Arquivo não autorizado para escrita PWM: {nome_arquivo!r}"
            )

        if not _dentro_da_base(pasta_acer, self.sys_root):
            raise ErroControle("Caminho do hwmon 'acer' escapou de sys_root.")

        raiz_hwmon = Path(os.path.realpath(pasta_acer))
        if not _dentro_da_base(raiz_hwmon, self.sys_root):
            raise ErroControle("Diretório real do hwmon 'acer' escapou de sys_root.")

        alvo_folha = raiz_hwmon / nome_arquivo
        if not _dentro_da_base(alvo_folha, self.sys_root):
            raise ErroControle(
                f"Symlink ou caminho fora de sys_root rejeitado para {nome_arquivo!r}."
            )

        raiz_str = os.path.realpath(raiz_hwmon)
        alvo_real = os.path.realpath(alvo_folha)
        prefixo_hwmon = raiz_str if raiz_str.endswith(os.sep) else raiz_str + os.sep
        if not alvo_real.startswith(prefixo_hwmon):
            raise ErroControle(
                f"Arquivo {nome_arquivo!r} escapou do diretório hwmon 'acer'."
            )

        return alvo_folha

    def _escrever_inteiro(
        self,
        pasta_acer: Path,
        nome_arquivo: str,
        valor: int,
        *,
        minimo: int,
        maximo: int,
    ) -> int | None:
        """Escreve um inteiro validado usando `O_WRONLY | O_NOFOLLOW` + `os.fstat(fd)` (sem `O_CREAT`)."""
        if isinstance(valor, bool) or not isinstance(valor, int) or not (minimo <= valor <= maximo):
            raise ComandoInvalidoControle(
                f"Valor {valor!r} fora da faixa permitida ({minimo}..{maximo}) para {nome_arquivo}."
            )

        alvo = self._validar_alvo_escrita(pasta_acer, nome_arquivo)
        flags = os.O_WRONLY | os.O_NOFOLLOW
        try:
            fd = os.open(alvo, flags)
        except FileNotFoundError as exc:
            raise ErroControle(f"Atributo PWM ausente: {nome_arquivo}.") from exc
        except OSError as exc:
            raise ErroControle(f"Falha ao abrir {nome_arquivo} sem seguir symlink: {exc}") from exc

        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise ErroControle(f"Atributo {nome_arquivo!r} não é arquivo regular.")
            try:
                os.ftruncate(fd, 0)
            except OSError:
                # Em atributos virtuais kernfs/sysfs reais, ftruncate pode ser no-op ou EINVAL.
                pass
            payload = f"{valor}\n".encode("ascii")
            escrito = os.write(fd, payload)
            if escrito != len(payload):
                raise ErroControle(f"Escrita incompleta em {nome_arquivo}.")
        except ErroControle:
            raise
        except OSError as exc:
            raise ErroControle(f"Falha ao escrever {valor} em {nome_arquivo}: {exc}") from exc
        finally:
            os.close(fd)

        lido, _ = ler_inteiro_sysfs(alvo, sys_root=self.sys_root)
        return lido

    def ler_estado_bruto(self) -> EstadoBrutoPwm:
        """Lê `pwm1`, `pwm2`, `pwm1_enable` e `pwm2_enable` sem gravar nada."""
        pasta = self._localizar_pasta_acer()
        pwm1, _ = ler_inteiro_sysfs(pasta / "pwm1", sys_root=self.sys_root)
        pwm2, _ = ler_inteiro_sysfs(pasta / "pwm2", sys_root=self.sys_root)
        en1, _ = ler_inteiro_sysfs(pasta / "pwm1_enable", sys_root=self.sys_root)
        en2, _ = ler_inteiro_sysfs(pasta / "pwm2_enable", sys_root=self.sys_root)
        return EstadoBrutoPwm(
            hwmon_acer=pasta.name,
            pwm1=pwm1,
            pwm2=pwm2,
            pwm1_enable=en1,
            pwm2_enable=en2,
        )

    def aplicar_automatico(self) -> ResultadoEscritaPwm:
        """Restaura ambas as ventoinhas ao controle automático do firmware (`pwmN_enable = 2`).

        Mesmo diante de erro em um canal, tenta restaurar o segundo canal antes de reportar falha.
        """
        pasta = self._localizar_pasta_acer()
        erros: list[str] = []
        lido_en1: int | None = None
        lido_en2: int | None = None

        try:
            lido_en1 = self._escrever_inteiro(
                pasta, "pwm1_enable", PWM_ENABLE_AUTO, minimo=0, maximo=2
            )
        except ErroControle as exc:
            erros.append(f"pwm1_enable: {exc}")

        try:
            lido_en2 = self._escrever_inteiro(
                pasta, "pwm2_enable", PWM_ENABLE_AUTO, minimo=0, maximo=2
            )
        except ErroControle as exc:
            erros.append(f"pwm2_enable: {exc}")

        if erros:
            raise ErroControle("Falha parcial ao restaurar modo automático: " + "; ".join(erros))

        confirmado = lido_en1 == PWM_ENABLE_AUTO and lido_en2 == PWM_ENABLE_AUTO
        return ResultadoEscritaPwm(
            hwmon_acer=pasta.name,
            modo_solicitado="auto",
            pwm1_enable_escrito=PWM_ENABLE_AUTO,
            pwm2_enable_escrito=PWM_ENABLE_AUTO,
            pwm1_enable_lido=lido_en1,
            pwm2_enable_lido=lido_en2,
            retorno_confirmado=confirmado,
        )

    def aplicar_maximo(self) -> ResultadoEscritaPwm:
        """Aciona rotação máxima do firmware em ambas as ventoinhas (`pwmN_enable = 0`)."""
        pasta = self._localizar_pasta_acer()
        lido_en1 = self._escrever_inteiro(
            pasta, "pwm1_enable", PWM_ENABLE_MAX, minimo=0, maximo=2
        )
        lido_en2 = self._escrever_inteiro(
            pasta, "pwm2_enable", PWM_ENABLE_MAX, minimo=0, maximo=2
        )
        confirmado = lido_en1 == PWM_ENABLE_MAX and lido_en2 == PWM_ENABLE_MAX
        return ResultadoEscritaPwm(
            hwmon_acer=pasta.name,
            modo_solicitado="max",
            pwm1_enable_escrito=PWM_ENABLE_MAX,
            pwm2_enable_escrito=PWM_ENABLE_MAX,
            pwm1_enable_lido=lido_en1,
            pwm2_enable_lido=lido_en2,
            retorno_confirmado=confirmado,
        )

    def aplicar_manual(self, cpu_pct: int, gpu_pct: int) -> ResultadoEscritaPwm:
        """Pré-carrega `pwm1`/`pwm2` e habilita controle manual (`pwmN_enable = 1`)."""
        try:
            pwm1_val = percentual_para_pwm(cpu_pct, "CPU")
            pwm2_val = percentual_para_pwm(gpu_pct, "GPU")
        except ValueError as exc:
            raise ComandoInvalidoControle(str(exc)) from exc

        pasta = self._localizar_pasta_acer()

        # Pré-carga de pwm1/pwm2 antes de habilitar pwmN_enable=1 evita transiente indesejado.
        lido_pwm1 = self._escrever_inteiro(pasta, "pwm1", pwm1_val, minimo=PWM_MIN, maximo=PWM_MAX)
        lido_pwm2 = self._escrever_inteiro(pasta, "pwm2", pwm2_val, minimo=PWM_MIN, maximo=PWM_MAX)
        lido_en1 = self._escrever_inteiro(
            pasta, "pwm1_enable", PWM_ENABLE_MANUAL, minimo=0, maximo=2
        )
        lido_en2 = self._escrever_inteiro(
            pasta, "pwm2_enable", PWM_ENABLE_MANUAL, minimo=0, maximo=2
        )

        # Se o driver sobrescreveu pwmN ao trocar o modo, reaplica uma vez após enable=1.
        if lido_pwm1 != pwm1_val:
            lido_pwm1 = self._escrever_inteiro(
                pasta, "pwm1", pwm1_val, minimo=PWM_MIN, maximo=PWM_MAX
            )
        if lido_pwm2 != pwm2_val:
            lido_pwm2 = self._escrever_inteiro(
                pasta, "pwm2", pwm2_val, minimo=PWM_MIN, maximo=PWM_MAX
            )

        confirmado = (
            lido_en1 == PWM_ENABLE_MANUAL
            and lido_en2 == PWM_ENABLE_MANUAL
            and lido_pwm1 == pwm1_val
            and lido_pwm2 == pwm2_val
        )
        return ResultadoEscritaPwm(
            hwmon_acer=pasta.name,
            modo_solicitado="manual",
            pwm1_enable_escrito=PWM_ENABLE_MANUAL,
            pwm2_enable_escrito=PWM_ENABLE_MANUAL,
            pwm1_escrito=pwm1_val,
            pwm2_escrito=pwm2_val,
            pwm1_enable_lido=lido_en1,
            pwm2_enable_lido=lido_en2,
            pwm1_lido=lido_pwm1,
            pwm2_lido=lido_pwm2,
            retorno_confirmado=confirmado,
        )
