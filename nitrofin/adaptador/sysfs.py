"""Leitura somente leitura de sysfs para sensores Acer, perfil térmico, dGPU e bateria.

A descoberta dinâmica de canais hwmon (`acer`), `platform-profile` (`acer-wmi`),
dGPU PCI (`power/runtime_status`) e bateria segue a lógica do detector de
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

import errno
import platform
from dataclasses import dataclass
from pathlib import Path

from ..contrato import (
    EstadoBateria,
    EstadoPerfilTermico,
    EstadoRecursosOpcionais,
    IdentificacaoEquipamento,
    LeituraSensor,
    LeituraVentoinha,
    ModoVentoinha,
)

# Faixa válida de temperatura em miligraus Celsius (0 < valor < 150000 m°C).
TEMP_MIN_MC = 0
TEMP_MAX_MC = 150_000

# Mapeamento dos canais do driver acer_wmi no AN515-58 (nunca sobrescrever rótulos).
CANAIS_TEMPERATURA_ACER: tuple[tuple[int, str, str], ...] = (
    (1, "cpu", "Processador"),
    (2, "gpu", "GPU dedicada"),
    (3, "sistema", "Sistema"),
)

CANAIS_VENTOINHA_ACER: tuple[tuple[int, str, str], ...] = (
    (1, "cpu", "Ventoinha CPU"),
    (2, "gpu", "Ventoinha GPU"),
)

STATUS_BATERIA_PT: dict[str, str] = {
    "Charging": "Carregando",
    "Discharging": "Descarregando",
    "Full": "Carregada",
    "Not charging": "Sem carregar",
    "Unknown": "Desconhecido",
}

VENDORS_DGPU_PREFERIDOS = ("0x10de", "0x1002")  # NVIDIA, AMD
VENDOR_INTEL = "0x8086"


@dataclass(frozen=True)
class ResultadoLeituraArquivo:
    """Resultado tipado de uma tentativa de leitura em sysfs, distinguindo ausência e erro."""

    existe: bool
    texto: str | None = None
    erro_errno: int | None = None
    motivo_erro: str | None = None


@dataclass(frozen=True)
class ResultadoSensores:
    """Agrupa leituras térmicas, origem do hwmon Acer e eventuais avisos de fallback."""

    sensores: tuple[LeituraSensor, ...]
    hwmon_acer: str | None
    cpu_usou_fallback: bool = False
    fonte_fallback_cpu: str | None = None


def ler_arquivo_sysfs(caminho: Path) -> ResultadoLeituraArquivo:
    """Lê um arquivo de texto em sysfs em modo estritamente somente leitura."""
    try:
        conteudo = caminho.read_text(encoding="utf-8").strip()
        return ResultadoLeituraArquivo(existe=True, texto=conteudo)
    except FileNotFoundError:
        return ResultadoLeituraArquivo(
            existe=False,
            erro_errno=errno.ENOENT,
            motivo_erro="Arquivo não encontrado",
        )
    except PermissionError as exc:
        return ResultadoLeituraArquivo(
            existe=True,
            erro_errno=exc.errno or errno.EACCES,
            motivo_erro="Sem permissão de leitura",
        )
    except OSError as exc:
        return ResultadoLeituraArquivo(
            existe=exc.errno != errno.ENOENT,
            erro_errno=exc.errno,
            motivo_erro=f"Erro de leitura no kernel (errno {exc.errno})" if exc.errno else "Erro de leitura",
        )
    except UnicodeError:
        return ResultadoLeituraArquivo(
            existe=True,
            motivo_erro="Conteúdo não decodificável",
        )


def ler_texto_opcional(caminho: Path) -> str | None:
    """Retorna texto não vazio ou None quando ausente/ilegível."""
    res = ler_arquivo_sysfs(caminho)
    if res.texto:
        return res.texto
    return None


def ler_inteiro_sysfs(caminho: Path) -> tuple[int | None, ResultadoLeituraArquivo]:
    """Lê um inteiro de sysfs preservando o diagnóstico do arquivo."""
    res = ler_arquivo_sysfs(caminho)
    if res.texto is None:
        return None, res
    if res.texto == "":
        return None, ResultadoLeituraArquivo(existe=True, texto="", motivo_erro="Valor vazio")
    try:
        return int(res.texto), res
    except ValueError:
        return None, ResultadoLeituraArquivo(
            existe=True,
            texto=res.texto,
            motivo_erro="Valor não numérico descartado",
        )


def localizar_hwmon(sys_root: Path, nome: str) -> Path | None:
    """Descobre dinamicamente /sys/class/hwmon/hwmon* pelo conteúdo do arquivo `name`."""
    pasta_hwmon = sys_root / "class" / "hwmon"
    try:
        candidatos = sorted(pasta_hwmon.glob("hwmon*"))
    except OSError:
        return None
    for candidato in candidatos:
        if ler_texto_opcional(candidato / "name") == nome:
            return candidato
    return None


def localizar_platform_profile(sys_root: Path, nome: str = "acer-wmi") -> Path | None:
    """Descobre dinamicamente /sys/class/platform-profile/platform-profile-* pelo `name`."""
    pasta = sys_root / "class" / "platform-profile"
    try:
        candidatos = sorted(pasta.glob("platform-profile-*"))
    except OSError:
        return None
    for candidato in candidatos:
        if ler_texto_opcional(candidato / "name") == nome:
            return candidato
    return None


def detectar_secure_boot(sys_root: Path) -> bool | None:
    """Lê a variável EFI SecureBoot-* sem chamar utilitários externos."""
    pasta_efi = sys_root / "firmware" / "efi" / "efivars"
    try:
        arquivos = sorted(pasta_efi.glob("SecureBoot-*"))
    except OSError:
        return None
    for arquivo in arquivos:
        try:
            dados = arquivo.read_bytes()
        except OSError:
            continue
        if len(dados) >= 5:
            ultimo = dados[-1]
            if ultimo == 1:
                return True
            if ultimo == 0:
                return False
    return None


def detectar_driver_acer(sys_root: Path) -> bool:
    """Verifica presença do driver nativo `acer_wmi` sem carregar módulos."""
    try:
        if (sys_root / "module" / "acer_wmi").exists():
            return True
        if (sys_root / "devices" / "platform" / "acer-wmi").exists():
            return True
    except OSError:
        pass
    return (
        localizar_hwmon(sys_root, "acer") is not None
        or localizar_platform_profile(sys_root, "acer-wmi") is not None
    )


def ler_identificacao_equipamento(
    sys_root: Path,
    *,
    kernel: str | None = None,
) -> IdentificacaoEquipamento:
    """Lê apenas campos DMI não sensíveis (nunca lê seriais, UUIDs ou identificadores pessoais)."""
    dmi = sys_root / "class" / "dmi" / "id"
    return IdentificacaoEquipamento(
        fabricante=ler_texto_opcional(dmi / "sys_vendor"),
        modelo=ler_texto_opcional(dmi / "product_name"),
        bios=ler_texto_opcional(dmi / "bios_version"),
        kernel=kernel if kernel is not None else platform.release(),
        driver_acer_presente=detectar_driver_acer(sys_root),
        secure_boot_ativo=detectar_secure_boot(sys_root),
    )


def ler_estado_dgpu(sys_root: Path) -> str | None:
    """Consulta `power/runtime_status` da dGPU PCI sem acordar a placa suspensa."""
    pasta_pci = sys_root / "bus" / "pci" / "devices"
    try:
        dispositivos = sorted(pasta_pci.iterdir())
    except OSError:
        return None

    candidato_secundario: str | None = None
    for disp in dispositivos:
        classe = ler_texto_opcional(disp / "class")
        if not classe or not (classe.startswith("0x0300") or classe.startswith("0x0302")):
            continue
        vendor = (ler_texto_opcional(disp / "vendor") or "").lower()
        status = ler_texto_opcional(disp / "power" / "runtime_status")
        if not status:
            continue

        # Controlador 3D (0x0302) ou GPU discreta NVIDIA/AMD não-Intel tem prioridade.
        if classe.startswith("0x0302") or vendor in VENDORS_DGPU_PREFERIDOS:
            return status
        if vendor and vendor != VENDOR_INTEL and candidato_secundario is None:
            candidato_secundario = status

    return candidato_secundario


def _validar_temperatura_mc(valor_mc: int | None, res: ResultadoLeituraArquivo) -> tuple[float | None, str | None]:
    """Converte miligraus Celsius para °C ou retorna motivo claro de indisponibilidade."""
    if valor_mc is None:
        if not res.existe:
            return None, "Canal de temperatura ausente"
        if res.erro_errno == errno.EACCES:
            return None, "Sem permissão para ler o sensor"
        return None, res.motivo_erro or "Leitura inválida descartada"

    if valor_mc <= TEMP_MIN_MC:
        return None, "Temperatura 0 °C ou negativa ignorada"
    if valor_mc >= TEMP_MAX_MC:
        return None, "Temperatura acima da faixa válida descartada"

    return round(valor_mc / 1000.0, 2), None


def _ler_fallback_cpu_package(sys_root: Path) -> tuple[float | None, str | None]:
    """Fallback opcional de temperatura do pacote da CPU (`coretemp`, `k10temp`, `zenpower`)."""
    alvos = (
        ("coretemp", ("package id 0", "package")),
        ("k10temp", ("tctl", "tdie")),
        ("zenpower", ("tctl", "tdie")),
    )
    for nome_hwmon, prefixos_rotulo in alvos:
        pasta = localizar_hwmon(sys_root, nome_hwmon)
        if pasta is None:
            continue
        try:
            rotulos = sorted(pasta.glob("temp*_label"))
        except OSError:
            rotulos = []

        for arq_rotulo in rotulos:
            rotulo_texto = (ler_texto_opcional(arq_rotulo) or "").lower()
            if any(rotulo_texto.startswith(pref) for pref in prefixos_rotulo):
                arq_input = arq_rotulo.with_name(arq_rotulo.name.replace("_label", "_input"))
                val, res = ler_inteiro_sysfs(arq_input)
                temp_c, _ = _validar_temperatura_mc(val, res)
                if temp_c is not None:
                    return temp_c, nome_hwmon

        # Se `k10temp`/`zenpower` não expuserem *_label, aceita temp1_input válido.
        if nome_hwmon in ("k10temp", "zenpower"):
            val, res = ler_inteiro_sysfs(pasta / "temp1_input")
            temp_c, _ = _validar_temperatura_mc(val, res)
            if temp_c is not None:
                return temp_c, nome_hwmon

    return None, None


def ler_sensores_temperatura(
    sys_root: Path,
    *,
    dgpu_estado: str | None = None,
    permitir_fallback_cpu: bool = True,
) -> ResultadoSensores:
    """Lê temperaturas de CPU, GPU e Sistema a partir do hwmon `acer` descoberto por nome."""
    pasta_acer = localizar_hwmon(sys_root, "acer")
    leituras: list[LeituraSensor] = []
    cpu_usou_fallback = False
    fonte_fallback_cpu: str | None = None

    for indice, chave, rotulo in CANAIS_TEMPERATURA_ACER:
        # Não acorda nem reporta leitura obsoleta da GPU dedicada quando está suspensa.
        if chave == "gpu" and dgpu_estado == "suspended":
            leituras.append(
                LeituraSensor(
                    chave=chave,
                    rotulo=rotulo,
                    temperatura_c=None,
                    disponivel=False,
                    motivo_indisponivel="GPU suspensa (economia de energia)",
                )
            )
            continue

        if pasta_acer is None:
            if chave == "cpu" and permitir_fallback_cpu:
                temp_fb, fonte_fb = _ler_fallback_cpu_package(sys_root)
                if temp_fb is not None:
                    cpu_usou_fallback = True
                    fonte_fallback_cpu = fonte_fb
                    leituras.append(
                        LeituraSensor(
                            chave=chave,
                            rotulo=rotulo,
                            temperatura_c=temp_fb,
                            disponivel=True,
                        )
                    )
                    continue
            leituras.append(
                LeituraSensor(
                    chave=chave,
                    rotulo=rotulo,
                    temperatura_c=None,
                    disponivel=False,
                    motivo_indisponivel="Sensor Acer ausente",
                )
            )
            continue

        val_mc, res = ler_inteiro_sysfs(pasta_acer / f"temp{indice}_input")
        temp_c, motivo = _validar_temperatura_mc(val_mc, res)

        if temp_c is not None:
            leituras.append(
                LeituraSensor(
                    chave=chave,
                    rotulo=rotulo,
                    temperatura_c=temp_c,
                    disponivel=True,
                )
            )
            continue

        # Fallback opcional da CPU apenas quando o canal da CPU no hwmon Acer estiver ausente/inválido.
        if chave == "cpu" and permitir_fallback_cpu:
            temp_fb, fonte_fb = _ler_fallback_cpu_package(sys_root)
            if temp_fb is not None:
                cpu_usou_fallback = True
                fonte_fallback_cpu = fonte_fb
                leituras.append(
                    LeituraSensor(
                        chave=chave,
                        rotulo=rotulo,
                        temperatura_c=temp_fb,
                        disponivel=True,
                    )
                )
                continue

        leituras.append(
            LeituraSensor(
                chave=chave,
                rotulo=rotulo,
                temperatura_c=None,
                disponivel=False,
                motivo_indisponivel=motivo or "Temperatura indisponível",
            )
        )

    return ResultadoSensores(
        sensores=tuple(leituras),
        hwmon_acer=pasta_acer.name if pasta_acer is not None else None,
        cpu_usou_fallback=cpu_usou_fallback,
        fonte_fallback_cpu=fonte_fallback_cpu,
    )


def _ler_modo_firmware_pwm(pasta_acer: Path, indice: int) -> ModoVentoinha | None:
    """Lê `pwmN_enable` apenas em modo informativo (`0->max`, `1->custom`, `2`/ENXIO/ausente->`auto`)."""
    res = ler_arquivo_sysfs(pasta_acer / f"pwm{indice}_enable")
    if not res.existe or res.erro_errno == errno.ENXIO:
        return "auto"
    if res.texto is None:
        return "auto" if res.erro_errno in (errno.ENOENT, errno.ENXIO) else None

    mapa: dict[str, ModoVentoinha] = {
        "0": "max",
        "1": "custom",
        "2": "auto",
    }
    return mapa.get(res.texto)


def ler_ventoinhas(sys_root: Path) -> tuple[LeituraVentoinha, ...]:
    """Lê rotação (preservando 0 RPM válido) e modo informativo do firmware via `pwmN_enable`."""
    pasta_acer = localizar_hwmon(sys_root, "acer")
    if pasta_acer is None:
        return tuple(
            LeituraVentoinha(
                chave=chave,
                rotulo=rotulo,
                rpm=None,
                modo_firmware=None,
                disponivel=False,
                motivo_indisponivel="Canal hwmon Acer ausente",
            )
            for _, chave, rotulo in CANAIS_VENTOINHA_ACER
        )

    leituras: list[LeituraVentoinha] = []
    for indice, chave, rotulo in CANAIS_VENTOINHA_ACER:
        modo = _ler_modo_firmware_pwm(pasta_acer, indice)
        rpm, res = ler_inteiro_sysfs(pasta_acer / f"fan{indice}_input")
        if rpm is None:
            motivo = (
                "Canal de ventoinha ausente"
                if not res.existe
                else (res.motivo_erro or "Leitura de RPM inválida")
            )
            leituras.append(
                LeituraVentoinha(
                    chave=chave,
                    rotulo=rotulo,
                    rpm=None,
                    modo_firmware=modo,
                    disponivel=False,
                    motivo_indisponivel=motivo,
                )
            )
            continue

        if rpm < 0:
            leituras.append(
                LeituraVentoinha(
                    chave=chave,
                    rotulo=rotulo,
                    rpm=None,
                    modo_firmware=modo,
                    disponivel=False,
                    motivo_indisponivel="RPM negativo descartado",
                )
            )
            continue

        # Preserva 0 RPM válido (ex.: ventoinha parada em modo silencioso/baixa carga).
        leituras.append(
            LeituraVentoinha(
                chave=chave,
                rotulo=rotulo,
                rpm=rpm,
                modo_firmware=modo,
                disponivel=True,
            )
        )

    return tuple(leituras)


def ler_perfil_termico(sys_root: Path) -> EstadoPerfilTermico:
    """Descobre `platform-profile` de nome `acer-wmi`, com fallback somente leitura para ACPI."""
    pasta_acer = localizar_platform_profile(sys_root, "acer-wmi")
    if pasta_acer is not None:
        fonte = "acer-wmi"
        arq_perfil = pasta_acer / "profile"
        arq_opcoes = pasta_acer / "choices"
    else:
        fonte = "acpi"
        arq_perfil = sys_root / "firmware" / "acpi" / "platform_profile"
        arq_opcoes = sys_root / "firmware" / "acpi" / "platform_profile_choices"

    res_perfil = ler_arquivo_sysfs(arq_perfil)
    opcoes_texto = ler_texto_opcional(arq_opcoes) or ""
    opcoes = tuple(dict.fromkeys(opcoes_texto.split()))

    if res_perfil.texto:
        return EstadoPerfilTermico(
            fonte=fonte,
            ativo=res_perfil.texto,
            opcoes=opcoes,
            disponivel=True,
        )

    if pasta_acer is None and not res_perfil.existe:
        return EstadoPerfilTermico(
            fonte=None,
            ativo=None,
            opcoes=(),
            disponivel=False,
            motivo_indisponivel="Interface platform-profile não encontrada",
        )

    return EstadoPerfilTermico(
        fonte=fonte,
        ativo=None,
        opcoes=opcoes,
        disponivel=False,
        motivo_indisponivel=res_perfil.motivo_erro or "Perfil térmico indisponível",
    )


def _caminhos_plataforma_acer(sys_root: Path) -> tuple[Path, Path]:
    return (
        sys_root / "devices" / "platform" / "acer-wmi",
        sys_root / "module" / "linuwu_sense" / "drivers" / "platform:acer-wmi" / "acer-wmi",
    )


def _detectar_battery_limiter_plataforma(sys_root: Path) -> bool:
    for base in _caminhos_plataforma_acer(sys_root):
        for tipo in ("nitro_sense", "predator_sense"):
            try:
                if (base / tipo / "battery_limiter").is_file():
                    return True
            except OSError:
                continue
    return False


def ler_bateria(sys_root: Path) -> EstadoBateria:
    """Lê bateria principal e fonte AC em `/sys/class/power_supply/*`, ignorando `scope == 'Device'`."""
    pasta_ps = sys_root / "class" / "power_supply"
    try:
        fontes = sorted(pasta_ps.iterdir())
    except OSError:
        return EstadoBateria(presente=False)

    pasta_bateria: Path | None = None
    energia_ac: bool | None = None

    for fonte in fontes:
        escopo = ler_texto_opcional(fonte / "scope")
        if escopo == "Device":
            continue

        tipo = ler_texto_opcional(fonte / "type")
        if tipo == "Mains":
            online, _ = ler_inteiro_sysfs(fonte / "online")
            if online is not None:
                energia_ac = bool(online) if energia_ac is None else (energia_ac or bool(online))
        elif tipo == "Battery" and pasta_bateria is None:
            presente_raw, _ = ler_inteiro_sysfs(fonte / "present")
            if presente_raw is not None and presente_raw == 0:
                continue
            pasta_bateria = fonte

    limite_plataforma = _detectar_battery_limiter_plataforma(sys_root)

    if pasta_bateria is None:
        return EstadoBateria(
            presente=False,
            energia_ac=energia_ac,
            limite_carga_suportado=limite_plataforma,
        )

    carga_raw, _ = ler_inteiro_sysfs(pasta_bateria / "capacity")
    carga_pct = carga_raw if carga_raw is not None and 0 <= carga_raw <= 100 else None

    status_raw = ler_texto_opcional(pasta_bateria / "status")
    status_pt = STATUS_BATERIA_PT.get(status_raw, status_raw) if status_raw else None

    # Saúde da bateria: prefere energy_full/design, fallback para charge_full/design.
    saude_pct: float | None = None
    for arq_atual, arq_design in (
        ("energy_full", "energy_full_design"),
        ("charge_full", "charge_full_design"),
    ):
        atual, _ = ler_inteiro_sysfs(pasta_bateria / arq_atual)
        design, _ = ler_inteiro_sysfs(pasta_bateria / arq_design)
        if atual is not None and design is not None and atual > 0 and design > 0:
            saude_pct = round((atual / design) * 100.0, 1)
            break

    # Potência instantânea em Watts: prefere power_now (µW), fallback current_now (µA) * voltage_now (µV).
    potencia_w: float | None = None
    power_now, _ = ler_inteiro_sysfs(pasta_bateria / "power_now")
    if power_now is not None:
        potencia_w = round(abs(power_now) / 1_000_000.0, 2)
    else:
        current_now, _ = ler_inteiro_sysfs(pasta_bateria / "current_now")
        voltage_now, _ = ler_inteiro_sysfs(pasta_bateria / "voltage_now")
        if current_now is not None and voltage_now is not None:
            potencia_w = round((abs(current_now) * abs(voltage_now)) / 1_000_000_000_000.0, 2)

    # Limite de carga (apenas leitura/detecção informativa).
    arq_limite = pasta_bateria / "charge_control_end_threshold"
    limite_val, limite_res = ler_inteiro_sysfs(arq_limite)
    limite_suportado = limite_res.existe or limite_plataforma
    limite_pct = (
        limite_val
        if limite_val is not None and 0 <= limite_val <= 100
        else None
    )

    return EstadoBateria(
        presente=True,
        carga_pct=carga_pct,
        status=status_pt,
        energia_ac=energia_ac,
        saude_pct=saude_pct,
        potencia_w=potencia_w,
        limite_carga_suportado=limite_suportado,
        limite_carga_pct=limite_pct,
    )


def ler_recursos_opcionais(
    sys_root: Path,
    *,
    bateria: EstadoBateria | None = None,
) -> EstadoRecursosOpcionais:
    """Detecta RGB de 4 zonas e limite de carga sem jamais autorizar escrita física."""
    rgb_detectado = False
    rgb_driver: str | None = None
    base_acer, base_linuwu = _caminhos_plataforma_acer(sys_root)

    for base, nome_driver in ((base_linuwu, "linuwu_sense"), (base_acer, "acer-wmi")):
        for arq in ("per_zone_mode", "four_zone_mode"):
            try:
                if (base / "four_zoned_kb" / arq).is_file():
                    rgb_detectado = True
                    if nome_driver == "acer-wmi" and (sys_root / "module" / "linuwu_sense").exists():
                        rgb_driver = "linuwu_sense"
                    else:
                        rgb_driver = nome_driver
                    break
            except OSError:
                continue
        if rgb_detectado:
            break

    if bateria is None:
        bateria = ler_bateria(sys_root)

    return EstadoRecursosOpcionais(
        rgb_quatro_zonas_detectado=rgb_detectado,
        rgb_driver=rgb_driver,
        limite_carga_detectado=bateria.limite_carga_suportado,
        controle_fisico_autorizado=False,
    )
