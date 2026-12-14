"""Aplicação Adw.Application do painel GNOME do Aster."""

from __future__ import annotations

import ctypes
import os
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, Gtk

from aster import APP_ID
from aster.contrato import ProvedorLeitura
from aster.controle_contrato import ProtocoloClienteControle
from aster.ui.janela import JanelaAster

CAMINHO_CSS = Path(__file__).with_name("style.css")
CAMINHO_FONTES = Path(__file__).with_name("assets") / "fonts"


def carregar_fontes_locais() -> None:
    """Disponibiliza Space Grotesk/Manrope apenas ao processo da interface."""
    try:
        fontconfig = ctypes.CDLL("libfontconfig.so.1")
        adicionar = fontconfig.FcConfigAppFontAddFile
        adicionar.argtypes = (ctypes.c_void_p, ctypes.c_char_p)
        adicionar.restype = ctypes.c_int
        reconstruir = fontconfig.FcConfigBuildFonts
        reconstruir.argtypes = (ctypes.c_void_p,)
        reconstruir.restype = ctypes.c_int
        for nome in (
            "SpaceGrotesk-400.ttf",
            "SpaceGrotesk-600.ttf",
            "SpaceGrotesk-700.ttf",
            "Manrope-400.ttf",
            "Manrope-600.ttf",
            "Manrope-700.ttf",
        ):
            arquivo = CAMINHO_FONTES / nome
            if arquivo.is_file():
                adicionar(None, os.fsencode(arquivo))
        reconstruir(None)
    except (AttributeError, OSError):
        # A aplicação preserva a fonte definida pelo GNOME caso Fontconfig falhe.
        return


def carregar_css_padrao() -> Gtk.CssProvider | None:
    """Carrega style.css no display padrão, se houver display ativo."""
    display = Gdk.Display.get_default()
    if display is None or not CAMINHO_CSS.is_file():
        return None
    provider = Gtk.CssProvider()
    provider.load_from_path(str(CAMINHO_CSS))
    Gtk.StyleContext.add_provider_for_display(
        display,
        provider,
        Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
    )
    return provider


class AplicacaoAster(Adw.Application):
    """Aplicação GTK 4 / libadwaita com injeção de ProvedorLeitura e cliente de controle."""

    def __init__(
        self,
        provedor: ProvedorLeitura,
        intervalo_segundos: int = 2,
        application_id: str = APP_ID,
        cliente_controle: ProtocoloClienteControle | None = None,
        iniciar_servico_ao_abrir: bool = False,
    ) -> None:
        super().__init__(
            application_id=application_id,
            flags=Gio.ApplicationFlags.NON_UNIQUE,
        )
        self.provedor = provedor
        self.intervalo_segundos = intervalo_segundos
        self.cliente_controle = cliente_controle
        self.iniciar_servico_ao_abrir = bool(iniciar_servico_ao_abrir)
        self.janela: JanelaAster | None = None
        self._css_provider: Gtk.CssProvider | None = None

        acao_sair = Gio.SimpleAction.new("quit", None)
        acao_sair.connect("activate", lambda *_: self.quit())
        self.add_action(acao_sair)
        self.set_accels_for_action("app.quit", ["<Primary>q"])
        self.set_accels_for_action("win.atualizar", ["<Primary>r", "F5"])

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        carregar_fontes_locais()
        self._css_provider = carregar_css_padrao()

    def do_activate(self) -> None:
        janela_criada = self.janela is None or self.janela._encerrando
        if janela_criada:
            self.janela = JanelaAster(
                application=self,
                provedor=self.provedor,
                intervalo_segundos=self.intervalo_segundos,
                cliente_controle=self.cliente_controle,
                iniciar_servico_ao_abrir=self.iniciar_servico_ao_abrir,
            )
        self.janela.present()
        if janela_criada and self.iniciar_servico_ao_abrir and self.cliente_controle is None:
            self.janela.iniciar_controle_ao_abrir()
