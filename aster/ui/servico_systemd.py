"""Autorização e início sob demanda do serviço via D-Bus do systemd/Polkit."""

from __future__ import annotations

from collections.abc import Callable

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

CallbackAutorizacao = Callable[[Gio.DBusConnection | None, bool, str | None], None]
CallbackInicio = Callable[[bool, str | None], None]
ACAO_SYSTEMD_MANAGE_UNITS = "org.freedesktop.systemd1.manage-units"


def construir_pedido_autorizacao(unique_name: str) -> GLib.Variant:
    """Preflight genérico. Apenas chamadores privilegiados podem suprir detalhes."""
    return GLib.Variant(
        "((sa{sv})sa{ss}us)",
        (
            ("system-bus-name", {"name": GLib.Variant("s", unique_name)}),
            ACAO_SYSTEMD_MANAGE_UNITS,
            {},
            1,  # AllowUserInteraction, em resposta à abertura iniciada pelo usuário.
            "",
        ),
    )


def construir_pedido_inicio_asterd() -> GLib.Variant:
    """StartUnit específico; systemd inclui unit/verb no seu próprio pedido Polkit."""
    return GLib.Variant("(ss)", ("asterd.service", "fail"))


def solicitar_autorizacao_inicio(callback: CallbackAutorizacao) -> Gio.Cancellable:
    """Executa apenas CheckAuthorization; autorização tardia não inicia a unit.

    O início é uma chamada separada, não interativa, feita somente depois de
    validar telemetria recente. A mesma conexão D-Bus é mantida para que uma
    autorização temporária concedida ao subject system-bus-name possa valer.
    """
    cancelamento = Gio.Cancellable()

    def ao_obter_bus(_origem, resultado, _dados) -> None:
        try:
            conexao = Gio.bus_get_finish(resultado)
        except GLib.Error as erro:
            callback(None, False, _mensagem_erro(erro.message))
            return

        conexao.call(
            "org.freedesktop.PolicyKit1",
            "/org/freedesktop/PolicyKit1/Authority",
            "org.freedesktop.PolicyKit1.Authority",
            "CheckAuthorization",
            construir_pedido_autorizacao(conexao.get_unique_name()),
            GLib.VariantType.new("(bba{ss})"),
            Gio.DBusCallFlags.NONE,
            30000,
            cancelamento,
            ao_verificar_autorizacao,
            (callback, conexao),
        )

    def ao_verificar_autorizacao(_conexao, resultado, contexto) -> None:
        retorno, conexao = contexto
        try:
            autorizado, _desafio, _detalhes = conexao.call_finish(resultado).unpack()
        except GLib.Error as erro:
            retorno(conexao, False, _mensagem_erro(erro.message))
            return
        retorno(
            conexao,
            bool(autorizado),
            None if autorizado else "A autorização para iniciar o serviço Aster foi recusada.",
        )

    Gio.bus_get(Gio.BusType.SYSTEM, None, ao_obter_bus, None)
    return cancelamento


def solicitar_inicio_asterd(conexao: Gio.DBusConnection, callback: CallbackInicio) -> Gio.Cancellable:
    """Inicia a unit sem prompt interativo; falha fechada se a autorização expirou."""
    cancelamento = Gio.Cancellable()

    def ao_iniciar_unit(_conexao, resultado, retorno: CallbackInicio) -> None:
        try:
            _conexao.call_finish(resultado)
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
        Gio.DBusCallFlags.NONE,
        10000,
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
