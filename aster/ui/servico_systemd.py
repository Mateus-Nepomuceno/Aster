"""Início sob demanda do serviço via D-Bus do systemd/Polkit."""

from __future__ import annotations

from collections.abc import Callable

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

CallbackInicio = Callable[[bool, str | None], None]


def construir_pedido_inicio_asterd() -> GLib.Variant:
    """Única operação de serviço solicitada pelo painel: iniciar asterd."""
    return GLib.Variant("(ss)", ("asterd.service", "fail"))


def solicitar_inicio_asterd(callback: CallbackInicio) -> Gio.Cancellable:
    """Envia StartUnit interativo; systemd consulta Polkit com unit e verb reais."""
    cancelamento = Gio.Cancellable()

    def ao_obter_bus(_origem, resultado, _dados) -> None:
        try:
            conexao = Gio.bus_get_finish(resultado)
        except GLib.Error as erro:
            callback(False, _mensagem_erro(erro.message))
            return

        enviar_inicio_asterd(conexao, callback, cancelamento)

    Gio.bus_get(Gio.BusType.SYSTEM, cancelamento, ao_obter_bus, None)
    return cancelamento


def enviar_inicio_asterd(
    conexao: Gio.DBusConnection,
    callback: CallbackInicio,
    cancelamento: Gio.Cancellable | None = None,
) -> Gio.Cancellable:
    """Envia somente StartUnit(asterd.service, fail), permitindo Polkit interativo."""
    cancelamento = cancelamento or Gio.Cancellable()

    def ao_iniciar_unit(bus, resultado, retorno: CallbackInicio) -> None:
        try:
            bus.call_finish(resultado)
        except GLib.Error as erro:
            retorno(False, _mensagem_erro(erro.message))
            return
        retorno(True, None)

    conexao.call(
        "org.freedesktop.systemd1",
        "/org/freedesktop/systemd1",
        "org.freedesktop.systemd1.Manager",
        "StartUnit",
        construir_pedido_inicio_asterd(),
        GLib.VariantType.new("(o)"),
        Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION,
        120000,
        cancelamento,
        ao_iniciar_unit,
        callback,
    )
    return cancelamento


def _mensagem_erro(mensagem: str) -> str:
    normalizada = mensagem.casefold()
    if any(
        termo in normalizada
        for termo in (
            "notauthorized",
            "not authorized",
            "accessdenied",
            "access denied",
            "authentication",
            "denied",
            "cancelled",
            "canceled",
        )
    ):
        return "Autorização cancelada ou negada. O painel continua somente leitura."
    if any(termo in normalizada for termo in ("no such unit", "nosuchunit", "not-found")):
        return "O serviço asterd não está instalado."
    if "timed out" in normalizada or "timeout" in normalizada:
        return "A autorização ou a resposta do systemd expirou."
    return "Não foi possível iniciar o serviço asterd. O painel continua somente leitura."
