#!/usr/bin/env python3
"""Nitrofin • diagnóstico local para o Acer Nitro AN515-58.

Execute com python3 -B nitrofin.py, como usuário comum.
As leituras e os nomes dos canais seguem o detector de thomasmartinoa.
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

from pathlib import Path
import os

AUSENTE = "indisponível"
MAX_BYTES_LEITURA = 4096
MAX_RPM_PLAUSIVEL = 20000


def _dentro_da_base(arquivo: Path, base: Path) -> bool:
    try:
        raiz = os.path.realpath(base)
        alvo = os.path.realpath(arquivo)
        return alvo == raiz or alvo.startswith(raiz + os.sep)
    except OSError:
        return False


def ler(arquivo, base=None):
    try:
        if base is not None and not _dentro_da_base(arquivo, base):
            return AUSENTE
        tamanho = arquivo.stat().st_size
        if tamanho > MAX_BYTES_LEITURA * 16:
            return AUSENTE
        return arquivo.read_text(encoding="utf-8")[:MAX_BYTES_LEITURA].strip() or AUSENTE
    except (OSError, UnicodeError):
        return AUSENTE


def numero(arquivo, base=None):
    try:
        return int(ler(arquivo, base=base))
    except ValueError:
        return None


def localizar(pasta, padrao, nome, base=None):
    try:
        return next((p for p in sorted(pasta.glob(padrao))
                     if ler(p / "name", base=base) == nome), None)
    except OSError:
        return None


def detectar(arquivos, base=None):
    try:
        return (
            "detectado"
            if any(
                p.is_file() and (base is None or _dentro_da_base(p, base))
                for p in arquivos
            )
            else "não detectado"
        )
    except OSError:
        return AUSENTE


def diagnostico(base=Path("/sys")):
    classe = base / "class"
    modelo = ler(classe / "dmi/id/product_name", base=base)
    fabricante = ler(classe / "dmi/id/sys_vendor", base=base)
    linhas = ["Nitrofin • diagnóstico local em modo de leitura",
              f"Equipamento  {fabricante} {modelo}"]
    acer = localizar(classe / "hwmon", "hwmon*", "acer", base=base)
    if acer is None:
        linhas.append("Sensores Acer indisponíveis")
    else:
        for i, nome in enumerate(("CPU", "GPU", "Sistema"), start=1):
            valor = numero(acer / f"temp{i}_input", base=base)
            temp = (f"{valor / 1000:g} °C".replace(".", ",")
                    if valor is not None and 0 < valor < 150000 else AUSENTE)
            linha = f"{nome:<10}  Temperatura {temp}"
            if i < 3:
                rpm = numero(acer / f"fan{i}_input", base=base)
                giro = (f"{rpm} rpm"
                        if rpm is not None and 0 <= rpm <= MAX_RPM_PLAUSIVEL
                        else AUSENTE)
                linha += f"  ·  Ventoinha {giro}"
            linhas.append(linha)

    perfil = localizar(classe / "platform-profile", "platform-profile-*", "acer-wmi", base=base)
    if perfil:
        fonte = "Acer"
        atual, opcoes = perfil / "profile", perfil / "choices"
    else:
        fonte = "ACPI do sistema"
        atual = base / "firmware/acpi/platform_profile"
        opcoes = atual.with_name("platform_profile_choices")
    linhas += [f"Perfil térmico ({fonte})  {ler(atual, base=base)}",
               "Perfis anunciados  " + " · ".join(ler(opcoes, base=base).split())]

    caminhos = (base / "devices/platform/acer-wmi",
                base / "module/linuwu_sense/drivers/platform:acer-wmi/acer-wmi")
    rgb = detectar((p / "four_zoned_kb" / nome for p in caminhos
                    for nome in ("per_zone_mode", "four_zone_mode")), base=base)
    limites = [p / tipo / "battery_limiter" for p in caminhos
               for tipo in ("nitro_sense", "predator_sense")]
    try:
        fontes_energia = sorted((classe / "power_supply").glob("*"))
    except OSError:
        fontes_energia = []
    limites.extend(p / "charge_control_end_threshold"
                   for p in fontes_energia
                   if ler(p / "type", base=base) == "Battery"
                   and ler(p / "scope", base=base) != "Device")
    linhas += [f"RGB de quatro zonas (Linuwu)  {rgb}",
               f"Limite de carga  {detectar(limites, base=base)}",
               "Nenhum ajuste foi aplicado. A detecção não confirma o controle físico."]
    return "\n".join(linhas)


def main() -> int:
    print(diagnostico())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
