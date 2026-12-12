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

AUSENTE = "indisponível"


def ler(arquivo):
    try:
        return arquivo.read_text(encoding="utf-8").strip() or AUSENTE
    except (OSError, UnicodeError):
        return AUSENTE


def numero(arquivo):
    try:
        return int(ler(arquivo))
    except ValueError:
        return None


def localizar(pasta, padrao, nome):
    try:
        return next((p for p in sorted(pasta.glob(padrao))
                     if ler(p / "name") == nome), None)
    except OSError:
        return None


def detectar(arquivos):
    try:
        return "detectado" if any(p.is_file() for p in arquivos) else "não detectado"
    except OSError:
        return AUSENTE


def diagnostico(base=Path("/sys")):
    classe = base / "class"
    modelo = ler(classe / "dmi/id/product_name")
    fabricante = ler(classe / "dmi/id/sys_vendor")
    linhas = ["Nitrofin • diagnóstico local em modo de leitura",
              f"Equipamento  {fabricante} {modelo}"]
    acer = localizar(classe / "hwmon", "hwmon*", "acer")
    if acer is None:
        linhas.append("Sensores Acer indisponíveis")
    else:
        for i, nome in enumerate(("CPU", "GPU", "Sistema"), start=1):
            valor = numero(acer / f"temp{i}_input")
            temp = (f"{valor / 1000:g} °C".replace(".", ",")
                    if valor is not None and 0 < valor < 150000 else AUSENTE)
            linha = f"{nome:<10}  Temperatura {temp}"
            if i < 3:
                rpm = numero(acer / f"fan{i}_input")
                giro = f"{rpm} rpm" if rpm is not None and rpm >= 0 else AUSENTE
                linha += f"  ·  Ventoinha {giro}"
            linhas.append(linha)

    perfil = localizar(classe / "platform-profile", "platform-profile-*", "acer-wmi")
    if perfil:
        fonte = "Acer"
        atual, opcoes = perfil / "profile", perfil / "choices"
    else:
        fonte = "ACPI do sistema"
        atual = base / "firmware/acpi/platform_profile"
        opcoes = atual.with_name("platform_profile_choices")
    linhas += [f"Perfil térmico ({fonte})  {ler(atual)}",
               "Perfis anunciados  " + " · ".join(ler(opcoes).split())]

    caminhos = (base / "devices/platform/acer-wmi",
                base / "module/linuwu_sense/drivers/platform:acer-wmi/acer-wmi")
    rgb = detectar(p / "four_zoned_kb" / nome for p in caminhos
                   for nome in ("per_zone_mode", "four_zone_mode"))
    limites = [p / tipo / "battery_limiter" for p in caminhos
               for tipo in ("nitro_sense", "predator_sense")]
    limites.extend(p / "charge_control_end_threshold"
                   for p in (classe / "power_supply").glob("*")
                   if ler(p / "type") == "Battery" and ler(p / "scope") != "Device")
    linhas += [f"RGB de quatro zonas (Linuwu)  {rgb}",
               f"Limite de carga  {detectar(limites)}",
               "Nenhum ajuste foi aplicado. A detecção não confirma o controle físico."]
    return "\n".join(linhas)


if __name__ == "__main__":
    print(diagnostico())
