"""Leitura somente leitura de energia do sistema (TuneD / PowerProfiles via D-Bus e CLI).

No Bluefin LTS 10, `powerprofilesctl` está ausente e o gerenciador de perfis
opera via `tuned-ppd` expondo a interface D-Bus `org.freedesktop.UPower.PowerProfiles`
e `net.hadess.PowerProfiles`, além do CLI `tuned-adm`.

Este módulo nunca altera perfis nem inicia serviços automaticamente.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, replace
from typing import Callable, Protocol

from ..contrato import (
    EstadoEnergiaSistema,
    EstadoPerfilTermico,
    rotulo_perfil_energia,
    rotulo_perfil_termico,
)

DESTINOS_DBUS_PPD: tuple[tuple[str, str, str], ...] = (
    (
        "org.freedesktop.UPower.PowerProfiles",
        "/org/freedesktop/UPower/PowerProfiles",
        "org.freedesktop.UPower.PowerProfiles",
    ),
    (
        "net.hadess.PowerProfiles",
        "/net/hadess/PowerProfiles",
        "net.hadess.PowerProfiles",
    ),
)

# Subcomandos estritamente de leitura permitidos neste módulo.
_COMANDOS_LEITURA_PERMITIDOS = frozenset(
    {
        ("tuned-adm", "active"),
        ("tuned-adm", "list"),
    }
)

PERFIS_TERMICOS_ECONOMIA = frozenset({"low-power", "cool", "quiet"})
PERFIS_TERMICOS_DESEMPENHO = frozenset({"balanced-performance", "performance"})

PERFIS_ENERGIA_ECONOMIA = frozenset(
    {"power-saver", "powersave", "laptop-battery-powersave"}
)
PERFIS_ENERGIA_DESEMPENHO = frozenset(
    {
        "performance",
        "throughput-performance",
        "latency-performance",
        "accelerator-performance",
    }
)


@dataclass(frozen=True)
class ResultadoComando:
    """Resultado simplificado de um comando externo somente leitura (injetável em testes)."""

    returncode: int
    stdout: str = ""
    stderr: str = ""


@dataclass(frozen=True)
class DadosDBusPowerProfiles:
    """Payload normalizado retornado por `PowerProfiles` via D-Bus."""

    ativo: str | None
    perfis: tuple[str, ...] = ()
    drivers: tuple[str, ...] = ()
    destino: str | None = None


CommandRunner = Callable[[list[str], float], ResultadoComando]
DBusReader = Callable[[], DadosDBusPowerProfiles | None]


class LeitorEnergiaSistema(Protocol):
    """Interface de leitura de energia do sistema usada pelo provedor."""

    def ler_estado(self) -> EstadoEnergiaSistema:
        ...


def _executar_comando_seguro(args: list[str], timeout: float = 2.5) -> ResultadoComando:
    """Executa apenas comandos de consulta somente leitura."""
    if not args:
        return ResultadoComando(returncode=1, stderr="Comando vazio")

    executavel = args[0]
    if executavel == "tuned-adm":
        if tuple(args) not in _COMANDOS_LEITURA_PERMITIDOS:
            raise ValueError(f"Comando tuned-adm não autorizado em modo leitura: {args!r}")
    elif executavel == "busctl":
        if "get-property" not in args:
            raise ValueError(f"Operação busctl não autorizada em modo leitura: {args!r}")
    elif executavel == "gdbus":
        metodos_gdbus_leitura = (
            "org.freedesktop.DBus.NameHasOwner",
            "org.freedesktop.DBus.Properties.GetAll",
        )
        if not any(metodo in args for metodo in metodos_gdbus_leitura):
            raise ValueError(f"Operação gdbus não autorizada em modo leitura: {args!r}")
    else:
        raise ValueError(f"Executável não autorizado em modo leitura: {executavel!r}")

    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return ResultadoComando(proc.returncode, proc.stdout, proc.stderr)
    except FileNotFoundError:
        return ResultadoComando(returncode=127, stderr=f"Comando não encontrado: {executavel}")
    except subprocess.TimeoutExpired:
        return ResultadoComando(returncode=124, stderr=f"Tempo esgotado ao executar {executavel}")
    except OSError as exc:
        return ResultadoComando(returncode=1, stderr=str(exc))


def _identificar_servico_ppd(drivers: tuple[str, ...]) -> str:
    """Identifica se o daemon por trás de PowerProfiles é `tuned-ppd` ou `power-profiles-daemon`."""
    if any("tuned" in drv.lower() for drv in drivers):
        return "tuned-ppd"
    return "power-profiles-daemon"


def ler_dbus_gio() -> DadosDBusPowerProfiles | None:
    """Lê PowerProfiles via `Gio.DBusProxy` com `DO_NOT_AUTO_START`."""
    try:
        import gi

        gi.require_version("Gio", "2.0")
        from gi.repository import Gio
    except Exception:
        return None

    for bus_name, obj_path, iface in DESTINOS_DBUS_PPD:
        try:
            proxy = Gio.DBusProxy.new_for_bus_sync(
                Gio.BusType.SYSTEM,
                Gio.DBusProxyFlags.DO_NOT_AUTO_START,
                None,
                bus_name,
                obj_path,
                iface,
                None,
            )
        except Exception:
            continue

        if not proxy.get_name_owner():
            continue

        prop_ativo = proxy.get_cached_property("ActiveProfile")
        ativo = prop_ativo.unpack() if prop_ativo is not None else None
        if not isinstance(ativo, str) or not ativo.strip():
            ativo = None
        else:
            ativo = ativo.strip()

        prop_perfis = proxy.get_cached_property("Profiles")
        perfis: list[str] = []
        drivers: list[str] = []
        if prop_perfis is not None:
            bruto = prop_perfis.unpack()
            if isinstance(bruto, (list, tuple)):
                for item in bruto:
                    if not isinstance(item, dict):
                        continue
                    nome = item.get("Profile")
                    if isinstance(nome, str) and nome.strip():
                        perfis.append(nome.strip())
                    drv = item.get("Driver")
                    if isinstance(drv, str) and drv.strip():
                        drivers.append(drv.strip())

        if ativo is not None or perfis:
            return DadosDBusPowerProfiles(
                ativo=ativo,
                perfis=tuple(dict.fromkeys(perfis)),
                drivers=tuple(dict.fromkeys(drivers)),
                destino=bus_name,
            )

    return None


def _parse_busctl_profiles(stdout: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Extrai perfis e drivers da saída JSON de `busctl --json=short get-property ... Profiles`."""
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError:
        return (), ()

    itens = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(itens, list):
        return (), ()

    perfis: list[str] = []
    drivers: list[str] = []
    for item in itens:
        if not isinstance(item, dict):
            continue
        prof_entry = item.get("Profile")
        if isinstance(prof_entry, dict) and isinstance(prof_entry.get("data"), str):
            nome = prof_entry["data"].strip()
            if nome:
                perfis.append(nome)
        drv_entry = item.get("Driver")
        if isinstance(drv_entry, dict) and isinstance(drv_entry.get("data"), str):
            drv = drv_entry["data"].strip()
            if drv:
                drivers.append(drv)
    return tuple(dict.fromkeys(perfis)), tuple(dict.fromkeys(drivers))


def ler_dbus_busctl(runner: CommandRunner) -> DadosDBusPowerProfiles | None:
    """Fallback D-Bus somente leitura usando `busctl --system --auto-start=no --json=short`."""
    for bus_name, obj_path, iface in DESTINOS_DBUS_PPD:
        res_ativo = runner(
            [
                "busctl",
                "--system",
                "--auto-start=no",
                "--json=short",
                "get-property",
                bus_name,
                obj_path,
                iface,
                "ActiveProfile",
            ],
            2.0,
        )
        if res_ativo.returncode != 0 or not res_ativo.stdout.strip():
            continue

        try:
            dados_ativo = json.loads(res_ativo.stdout)
        except json.JSONDecodeError:
            continue

        ativo = dados_ativo.get("data") if isinstance(dados_ativo, dict) else None
        if not isinstance(ativo, str) or not ativo.strip():
            ativo = None
        else:
            ativo = ativo.strip()

        res_perfis = runner(
            [
                "busctl",
                "--system",
                "--auto-start=no",
                "--json=short",
                "get-property",
                bus_name,
                obj_path,
                iface,
                "Profiles",
            ],
            2.0,
        )
        perfis, drivers = (
            _parse_busctl_profiles(res_perfis.stdout)
            if res_perfis.returncode == 0 and res_perfis.stdout.strip()
            else ((), ())
        )
        if ativo is not None or perfis:
            return DadosDBusPowerProfiles(
                ativo=ativo,
                perfis=perfis,
                drivers=drivers,
                destino=bus_name,
            )

    return None


def _parse_gdbus_getall(stdout: str) -> DadosDBusPowerProfiles | None:
    """Extrai ActiveProfile, Profiles e Driver da saída textual de `gdbus Properties.GetAll`."""
    match_ativo = re.search(r"'ActiveProfile'\s*:\s*<'([^']+)'>", stdout)
    ativo = match_ativo.group(1).strip() if match_ativo else None

    perfis = tuple(dict.fromkeys(re.findall(r"'Profile'\s*:\s*<'([^']+)'>", stdout)))
    drivers = tuple(dict.fromkeys(re.findall(r"'Driver'\s*:\s*<'([^']+)'>", stdout)))
    if ativo or perfis:
        return DadosDBusPowerProfiles(ativo=ativo, perfis=perfis, drivers=drivers)
    return None


def _gdbus_nome_ativo(runner: CommandRunner, bus_name: str) -> bool:
    """Confirma via `NameHasOwner` que o serviço já está ativo, evitando auto-ativação D-Bus."""
    res = runner(
        [
            "gdbus",
            "call",
            "--system",
            "--dest",
            "org.freedesktop.DBus",
            "--object-path",
            "/org/freedesktop/DBus",
            "--method",
            "org.freedesktop.DBus.NameHasOwner",
            bus_name,
        ],
        2.0,
    )
    return res.returncode == 0 and "true" in res.stdout.lower()


def ler_dbus_gdbus(runner: CommandRunner) -> DadosDBusPowerProfiles | None:
    """Fallback D-Bus somente leitura usando `NameHasOwner` + `Properties.GetAll` via `gdbus`."""
    for bus_name, obj_path, iface in DESTINOS_DBUS_PPD:
        if not _gdbus_nome_ativo(runner, bus_name):
            continue
        res = runner(
            [
                "gdbus",
                "call",
                "--system",
                "--dest",
                bus_name,
                "--object-path",
                obj_path,
                "--method",
                "org.freedesktop.DBus.Properties.GetAll",
                iface,
            ],
            2.0,
        )
        if res.returncode != 0 or not res.stdout.strip():
            continue
        dados = _parse_gdbus_getall(res.stdout)
        if dados is not None:
            return replace(dados, destino=bus_name)
    return None


def _parse_tuned_adm_active(stdout: str) -> str | None:
    """Extrai o perfil ativo da saída de `tuned-adm active`."""
    for linha in stdout.splitlines():
        linha = linha.strip()
        if linha.lower().startswith("current active profile:"):
            perfil = linha.split(":", 1)[1].strip()
            return perfil or None
    return None


def _parse_tuned_adm_list(stdout: str) -> tuple[str, ...]:
    """Extrai os nomes dos perfis anunciados por `tuned-adm list`."""
    perfis: list[str] = []
    for linha in stdout.splitlines():
        texto = linha.strip()
        if not texto.startswith("- "):
            continue
        resto = texto[2:].strip()
        if not resto:
            continue
        nome = resto.split()[0].strip()
        if nome:
            perfis.append(nome)
    return tuple(dict.fromkeys(perfis))


def ler_tuned_adm_cli(runner: CommandRunner) -> EstadoEnergiaSistema | None:
    """Fallback somente leitura via `tuned-adm active` e `tuned-adm list`."""
    res_ativo = runner(["tuned-adm", "active"], 2.5)
    if res_ativo.returncode != 0:
        return None

    ativo = _parse_tuned_adm_active(res_ativo.stdout)
    res_lista = runner(["tuned-adm", "list"], 2.5)
    opcoes = _parse_tuned_adm_list(res_lista.stdout) if res_lista.returncode == 0 else ()

    if ativo is None and not opcoes:
        return None

    return EstadoEnergiaSistema(
        servico="tuned",
        perfil_ativo=ativo,
        opcoes=opcoes,
        disponivel=ativo is not None,
        motivo_indisponivel=None if ativo is not None else "Nenhum perfil ativo retornado pelo TuneD",
    )


def avaliar_conflito_perfis(
    perfil_termico: EstadoPerfilTermico,
    energia_sistema: EstadoEnergiaSistema,
) -> str | None:
    """Detecta divergência relevante entre perfil térmico Acer e perfil de energia TuneD/GNOME.

    Apenas informa o conflito potencial em português brasileiro, sem aplicar alterações.
    """
    if not perfil_termico.disponivel or not energia_sistema.disponivel:
        return None
    if not perfil_termico.ativo or not energia_sistema.perfil_ativo:
        return None

    termico = perfil_termico.ativo.strip().lower()
    energia = energia_sistema.perfil_ativo.strip().lower()

    divergente = (
        (energia in PERFIS_ENERGIA_ECONOMIA and termico in PERFIS_TERMICOS_DESEMPENHO)
        or (energia in PERFIS_ENERGIA_DESEMPENHO and termico in PERFIS_TERMICOS_ECONOMIA)
    )
    if not divergente:
        return None

    nome_servico = "TuneD" if energia_sistema.servico and "tuned" in energia_sistema.servico.lower() else "Energia do sistema"
    rot_energia = rotulo_perfil_energia(energia_sistema.perfil_ativo)
    rot_termico = rotulo_perfil_termico(perfil_termico.ativo)
    return (
        f"{nome_servico} está em '{rot_energia}' enquanto o driver Acer está em '{rot_termico}'. "
        "Nenhuma alteração automática foi aplicada."
    )


def combinar_conflito_energia(
    energia_sistema: EstadoEnergiaSistema,
    perfil_termico: EstadoPerfilTermico,
) -> EstadoEnergiaSistema:
    """Retorna `EstadoEnergiaSistema` com `conflito_potencial` preenchido quando houver divergência."""
    conflito = avaliar_conflito_perfis(perfil_termico, energia_sistema)
    if conflito == energia_sistema.conflito_potencial:
        return energia_sistema
    return replace(energia_sistema, conflito_potencial=conflito)


class LeitorTuneD:
    """Lê o estado do TuneD / PowerProfiles via D-Bus com fallback para `tuned-adm`."""

    def __init__(
        self,
        *,
        dbus_reader: DBusReader | None = None,
        command_runner: CommandRunner | None = None,
        usar_gio: bool = True,
    ) -> None:
        self._dbus_reader = dbus_reader
        self._runner = command_runner or _executar_comando_seguro
        self._usar_gio = usar_gio

    def ler_estado(self) -> EstadoEnergiaSistema:
        dados_dbus: DadosDBusPowerProfiles | None = None
        if self._dbus_reader is not None:
            dados_dbus = self._dbus_reader()
        else:
            if self._usar_gio:
                dados_dbus = ler_dbus_gio()
            if dados_dbus is None:
                dados_dbus = ler_dbus_busctl(self._runner)
            if dados_dbus is None:
                dados_dbus = ler_dbus_gdbus(self._runner)

        if dados_dbus is not None and (dados_dbus.ativo is not None or dados_dbus.perfis):
            return EstadoEnergiaSistema(
                servico=_identificar_servico_ppd(dados_dbus.drivers),
                perfil_ativo=dados_dbus.ativo,
                opcoes=dados_dbus.perfis,
                disponivel=dados_dbus.ativo is not None,
                motivo_indisponivel=(
                    None
                    if dados_dbus.ativo is not None
                    else "Interface PowerProfiles ativa sem perfil selecionado"
                ),
            )

        estado_cli = ler_tuned_adm_cli(self._runner)
        if estado_cli is not None:
            return estado_cli

        return EstadoEnergiaSistema(
            servico=None,
            perfil_ativo=None,
            opcoes=(),
            disponivel=False,
            motivo_indisponivel="Serviço TuneD / PowerProfiles indisponível via D-Bus e tuned-adm",
        )
