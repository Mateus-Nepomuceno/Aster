"""Inicialização sob demanda do serviço de ventoinhas via systemd D-Bus."""

from __future__ import annotations

from collections.abc import Callable

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

CallbackInicio = Callable[[bool, str | None], None]


def solicitar_inicio_nitrofind(callback: CallbackInicio) -> Gio.Cancellable:
    """Pede ao systemd para iniciar a unit sem habilitá-la na inicialização.

    A chamada é assíncrona e permite que o polkit da sessão gráfica solicite
    autorização. Nenhum comando privilegiado é executado pelo processo da UI.
    """

    cancelamento = Gio.Cancellable()

    def ao_obter_bus(_origem, resultado, _dados) -> None:
        try:
            conexao = Gio.bus_get_finish(resultado)
        except GLib.Error as erro:
            callback(False, _mensagem_erro(erro.message))
            return

        conexao.call(
            "org.freedesktop.systemd1",
            "/org/freedesktop/systemd1",
            "org.freedesktop.systemd1.Manager",
            "StartUnit",
            GLib.Variant("(ss)", ("nitrofind.service", "replace")),
            GLib.VariantType.new("(o)"),
            Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION,
            30000,
            cancelamento,
            ao_iniciar_unit,
            callback,
        )

    def ao_iniciar_unit(_conexao, resultado, retorno: CallbackInicio) -> None:
        try:
            _conexao.call_finish(resultado)
        except GLib.Error as erro:
            retorno(False, _mensagem_erro(erro.message))
            return
        retorno(True, None)

    Gio.bus_get(Gio.BusType.SYSTEM, None, ao_obter_bus, None)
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
        return "O serviço nitrofind não está instalado."
    if "timed out" in normalizada or "timeout" in normalizada:
        return "A autorização ou a resposta do systemd expirou."
    return "Não foi possível iniciar o serviço nitrofind. O painel continua somente leitura."
