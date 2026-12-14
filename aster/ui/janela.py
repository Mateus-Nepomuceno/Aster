"""Janela principal do Aster em GTK 4 e libadwaita (monitoramento e controle seguro)."""

from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
from functools import partial
import math
from pathlib import Path
from threading import Thread
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk

from aster import __version__
from aster.contrato import ProvedorLeitura, rotulo_perfil_termico
from aster.controle_contrato import (
    CURVAS_PADRAO,
    ROTULOS_MODO_CONTROLE,
    ROTULOS_PRESET_CURVA,
    AcessoNegadoControle,
    ProtocoloClienteControle,
)
from aster.ui.modelo import (
    EstadoPainel,
    ItemSensorUI,
    ItemVentoinhaUI,
    ROTULOS_MODO_VENTOINHA,
    construir_estado_painel,
    marcar_erro_coleta,
    telemetria_termica_valida,
)
from aster.ui.modelo_controle import (
    EstadoControleUI,
    construir_estado_controle,
    construir_estado_controle_sem_servico,
    marcar_erro_controle,
)
from aster.ui.tarefas import (
    PerfilNaoConfirmado,
    ResultadoColeta,
    coletar_estado,
    conectar_socket,
    controles_asterd_permitidos,
    executar_acao_validada,
)

ASSETS_DIR = Path(__file__).with_name("assets")
PERIODO_MINUTOS = 5
MAX_IDADE_HISTORICO_SEGUNDOS = PERIODO_MINUTOS * 60


def _cor_heat(valor: float) -> tuple[float, float, float, float]:
    """Interpolação de roxo a branco usada nos medidores da referência Aster."""
    t = min(1.0, max(0.0, (valor - 45.0) / 40.0))
    base = (195.0, 176.0, 255.0)
    return tuple((canal + (255.0 - canal) * t) / 255.0 for canal in base) + (1.0,)


def _criar_badge(texto: str, classes: tuple[str, ...]) -> Gtk.Label:
    label = Gtk.Label(label=texto)
    label.set_wrap(True)
    label.set_xalign(0.0)
    label.add_css_class("aster-pill")
    for cls in classes:
        label.add_css_class(cls)
    return label


def _definir_classes_badge(label: Gtk.Label, classe_ativa: str) -> None:
    if label.has_css_class(classe_ativa):
        return
    todas = (
        "aster-pill-real",
        "aster-pill-simulado",
        "aster-pill-readonly",
        "aster-pill-muted",
        "aster-pill-warning",
        "aster-pill-error",
    )
    for cls in todas:
        label.remove_css_class(cls)
    label.add_css_class(classe_ativa)


def _criar_linha_informativa(titulo: str, subtitulo: str = "") -> Adw.ActionRow:
    linha = Adw.ActionRow()
    linha.set_use_markup(False)
    linha.set_title(titulo)
    linha.set_subtitle(subtitulo)
    linha.set_activatable(False)
    return linha


class JanelaAster(Adw.ApplicationWindow):
    """Painel de monitoramento térmico e controle seguro de ventoinhas em pt-BR."""

    def __init__(
        self,
        application: Adw.Application,
        provedor: ProvedorLeitura,
        intervalo_segundos: int = 2,
        cliente_controle: ProtocoloClienteControle | None = None,
        iniciar_servico_ao_abrir: bool = False,
    ) -> None:
        super().__init__(application=application)
        self.provedor = provedor
        self.cliente_controle = cliente_controle
        self.iniciar_servico_ao_abrir = bool(iniciar_servico_ao_abrir)
        self.intervalo_segundos = max(0, int(intervalo_segundos))
        self.estado_atual: EstadoPainel | None = None
        self.estado_controle_atual: EstadoControleUI = construir_estado_controle_sem_servico()
        self._sincronizando_controles = False
        self._painel_modo_visivel: str = "auto"
        self._timer_id: int | None = None
        self._timer_socket_id: int | None = None
        self._inicio_servico_pendente = False
        self._encerrando = False
        self._backend_pendente = False
        self._coletando = False
        self._perfil_pendente = None
        self._erro_perfil = None
        self._inicio_automatico_solicitado = False
        self._amostras_historico: deque[tuple[float, dict[str, float]]] = deque(maxlen=1800)
        self._timer_validade_id: int | None = None
        self._timer_historico_id: int | None = None
        self._cancelamento_inicio_servico = None
        self._limite_espera_socket_us: int | None = None
        self._servico_ativo_aguardando_telemetria = False
        self._sensores_ui = {}
        self._ultimos_sensores: dict[str, ItemSensorUI] = {}
        self._ultimas_ventoinhas: dict[str, ItemVentoinhaUI | None] = {}
        self.canais = {}
        self.seletor_modo = None
        self._linhas_avisos: list[Adw.ActionRow] = []

        # Widgets opcionais criados apenas quando há cliente de controle injetado
        self.badge_origem_controle: Gtk.Label | None = None
        self.badge_status_controle: Gtk.Label | None = None
        self.botao_restaurar_auto: Gtk.Button | None = None
        self.caixa_emergencia: Gtk.Box | None = None
        self.rotulo_emergencia: Gtk.Label | None = None
        self.caixa_piso: Gtk.Box | None = None
        self.rotulo_piso: Gtk.Label | None = None
        self.caixa_erro_controle: Gtk.Box | None = None
        self.rotulo_erro_controle: Gtk.Label | None = None
        self.botoes_modo: dict[str, Gtk.CheckButton] = {}
        self.painel_manual: Gtk.FlowBoxChild | None = None
        self.slider_cpu: Gtk.Scale | None = None
        self.slider_gpu: Gtk.Scale | None = None
        self.label_cpu_pct: Gtk.Label | None = None
        self.label_gpu_pct: Gtk.Label | None = None
        self.botao_aplicar_manual: Gtk.Button | None = None
        self.painel_curva: Gtk.Box | None = None
        self.botoes_curva: dict[str, Gtk.ToggleButton] = {}
        self.linha_evento_controle: Adw.ActionRow | None = None
        self.linha_controle_inativo: Adw.ActionRow | None = None
        self.botao_tentar_iniciar: Gtk.Button | None = None
        self.spinner_inicio_servico: Gtk.Spinner | None = None
        self.area_historico: Gtk.DrawingArea | None = None
        self.resumo_historico: Gtk.Label | None = None
        self.eixo_historico: Gtk.Label | None = None
        self.cartoes_sensor: list[Gtk.Widget] = []
        self.caixa_sensores: Gtk.FlowBox | None = None
        self.logo_aster: Gtk.Picture | None = None
        self.botoes_tema: dict[str, Gtk.ToggleButton] = {}
        self.banner_marca: Gtk.Overlay | None = None
        self.colunas_dashboard: Gtk.Box | None = None
        self.coluna_principal: Gtk.Box | None = None
        self.coluna_secundaria: Gtk.Box | None = None
        self.cartao_ventoinhas: Gtk.Box | None = None
        self.detalhes_expander: Gtk.Expander | None = None
        self.leitura_expander: Gtk.Expander | None = None

        self.set_title("Aster")
        self.add_css_class("aster-window")
        self.set_default_size(1220, 900)
        self.set_size_request(320, 480)

        acao_atualizar = Gio.SimpleAction.new("atualizar", None)
        acao_atualizar.connect("activate", lambda *_: self.atualizar_agora())
        self.add_action(acao_atualizar)

        self._construir_interface()
        self.connect("close-request", self._ao_fechar)
        self.connect("destroy", self._ao_destruir)

        self.atualizar_agora()
        if self.intervalo_segundos > 0:
            self._timer_id = GLib.timeout_add_seconds(
                self.intervalo_segundos,
                self._ao_temporizador,
            )
        self._timer_validade_id = GLib.timeout_add_seconds(1, self._ao_expirar_validade)

    def _construir_interface(self) -> None:
        toolbar_view = Adw.ToolbarView()

        header = Adw.HeaderBar()
        header.add_css_class("aster-headerbar")
        self.titulo_janela = Adw.WindowTitle(
            title="Aster",
            subtitle="",
        )
        header.set_title_widget(self.titulo_janela)

        self.botao_atualizar = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        self.botao_atualizar.set_tooltip_text("Atualizar leituras agora (Ctrl+R ou F5)")
        self.botao_atualizar.update_property(
            [Gtk.AccessibleProperty.LABEL],
            ["Atualizar leituras agora"],
        )
        self.botao_atualizar.connect("clicked", lambda *_: self.atualizar_agora())
        header.pack_start(self.botao_atualizar)

        self.botao_sobre = Gtk.Button.new_from_icon_name("help-about-symbolic")
        self.botao_sobre.set_tooltip_text("Sobre o Aster")
        self.botao_sobre.update_property(
            [Gtk.AccessibleProperty.LABEL],
            ["Sobre o Aster"],
        )
        self.botao_sobre.connect("clicked", lambda *_: self._abrir_sobre())
        header.pack_end(self.botao_sobre)

        Adw.StyleManager.get_default().connect(
            "notify::dark", self._atualizar_tema_do_grafico
        )
        self._atualizar_classes_tema_grafico()

        toolbar_view.add_top_bar(header)

        self.banner = Adw.Banner(title="")
        self.banner.set_revealed(False)
        self.banner.connect("button-clicked", lambda *_: self.atualizar_agora())
        toolbar_view.add_top_bar(self.banner)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_vexpand(True)

        clamp = Adw.Clamp()
        clamp.set_maximum_size(1220)
        clamp.set_tightening_threshold(940)

        conteudo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        conteudo.set_margin_top(18)
        conteudo.set_margin_bottom(24)
        conteudo.set_margin_start(16)
        conteudo.set_margin_end(16)

        self.banner_marca = Gtk.Overlay()
        self.banner_marca.add_css_class("aster-brand-banner")
        faixa_marca = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        faixa_marca.add_css_class("aster-brand-content")
        marca = Gtk.Overlay()
        marca.set_size_request(134, 32)
        marca.set_valign(Gtk.Align.CENTER)
        self.logo_aster = Gtk.Picture.new_for_filename(str(ASSETS_DIR / "horizontal-branco.svg"))
        self.logo_aster.set_content_fit(Gtk.ContentFit.CONTAIN)
        self.logo_aster.update_property(
            [Gtk.AccessibleProperty.LABEL], ["Marca Aster"]
        )
        marca.add_overlay(self.logo_aster)
        faixa_marca.append(marca)

        espaco_marca = Gtk.Box()
        espaco_marca.set_hexpand(True)
        faixa_marca.append(espaco_marca)

        temas = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        temas.add_css_class("aster-theme-selector")
        grupo_tema: Gtk.ToggleButton | None = None
        for chave, rotulo, icone, esquema in (
            ("sistema", "Tema do sistema", None, Adw.ColorScheme.DEFAULT),
            ("claro", "Tema claro", "sol.svg", Adw.ColorScheme.FORCE_LIGHT),
            ("escuro", "Tema escuro", "lua.svg", Adw.ColorScheme.FORCE_DARK),
        ):
            botao_tema = Gtk.ToggleButton()
            imagem_tema = (
                Gtk.Image.new_from_icon_name("preferences-system-symbolic")
                if icone is None
                else Gtk.Picture.new_for_filename(str(ASSETS_DIR / icone))
            )
            if isinstance(imagem_tema, Gtk.Picture):
                imagem_tema.set_halign(Gtk.Align.CENTER)
                imagem_tema.set_valign(Gtk.Align.CENTER)
                imagem_tema.set_size_request(18, 18)
                imagem_tema.set_content_fit(Gtk.ContentFit.CONTAIN)
            botao_tema.set_child(imagem_tema)
            botao_tema.set_tooltip_text(rotulo)
            botao_tema.update_property([Gtk.AccessibleProperty.LABEL], [rotulo])
            if grupo_tema is None:
                grupo_tema = botao_tema
            else:
                botao_tema.set_group(grupo_tema)
            botao_tema.set_active(chave == "sistema")
            botao_tema.connect("toggled", self._ao_mudar_tema, esquema)
            temas.append(botao_tema)
            self.botoes_tema[chave] = botao_tema
        faixa_marca.append(temas)
        self.banner_marca.set_child(faixa_marca)

        conteudo.append(self.banner_marca)

        titulo_perfis = Gtk.Label(label="Perfil térmico", xalign=0, margin_top=8)
        titulo_perfis.add_css_class("title-2")
        conteudo.append(titulo_perfis)

        # Botões de perfil: o destaque só muda após leitura real confirmada.
        faixa = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
            min_children_per_line=1, max_children_per_line=5,
            column_spacing=4, row_spacing=4,
        )
        faixa.add_css_class("aster-profiles")
        faixa.update_property([Gtk.AccessibleProperty.LABEL], ["Selecionar perfil térmico Acer"])
        self.indicadores_perfil = {}
        perfis = ("low-power", "quiet", "balanced", "balanced-performance", "performance")
        for nivel, chave in enumerate(perfis, start=1):
            nome = rotulo_perfil_termico(chave)
            indicador = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER)
            barras = Gtk.DrawingArea(content_width=30, content_height=22)
            barras.set_accessible_role(Gtk.AccessibleRole.PRESENTATION)
            barras.set_draw_func(self._desenhar_nivel, nivel)
            indicador.append(barras)
            indicador.append(Gtk.Label(label=nome, wrap=True))
            item = Gtk.Button(child=indicador, focusable=True, can_target=True)
            item.add_css_class("aster-profile")
            item.connect("clicked", self._ao_selecionar_perfil_termico, chave)
            faixa.append(item)
            self.indicadores_perfil[nome] = (item, chave)
        faixa.set_margin_bottom(6)
        conteudo.append(faixa)
        self.aviso_perfil = Gtk.Label(wrap=True, xalign=0, visible=False)
        self.aviso_perfil.set_accessible_role(Gtk.AccessibleRole.STATUS)
        conteudo.append(self.aviso_perfil)

        # Faixa de badges de estado (origem, modo e horário)
        if hasattr(Adw, "WrapBox"):
            faixa_badges = Adw.WrapBox()
            faixa_badges.set_child_spacing(8)
            faixa_badges.set_line_spacing(8)
            adicionar_badge = faixa_badges.append
        else:
            faixa_badges = Gtk.FlowBox()
            faixa_badges.set_selection_mode(Gtk.SelectionMode.NONE)
            faixa_badges.set_max_children_per_line(3)
            faixa_badges.set_min_children_per_line(1)
            faixa_badges.set_row_spacing(8)
            faixa_badges.set_column_spacing(8)
            adicionar_badge = faixa_badges.append
        faixa_badges.add_css_class("aster-status-bar")

        self.badge_origem = _criar_badge("Carregando…", ("aster-pill-muted",))
        self.badge_modo = _criar_badge(
            "Somente leitura • Controle automático do firmware",
            ("aster-pill-readonly",),
        )
        self.badge_atualizacao = _criar_badge("Atualizando…", ("aster-pill-muted",))
        adicionar_badge(self.badge_origem)
        adicionar_badge(self.badge_modo)
        adicionar_badge(self.badge_atualizacao)
        self.detalhes_leitura = Adw.PreferencesGroup()
        self.detalhes_leitura.add_css_class("aster-detail-column")
        self.detalhes_leitura.add_css_class("aster-reading")
        self.faixa_badges = faixa_badges
        self.faixa_badges_controle = None

        # Callout de erro de coleta (visível apenas em falha)
        self.caixa_erro, self.rotulo_erro = self._criar_callout(
            icone="dialog-error-symbolic",
            titulo="Falha na atualização das leituras",
            classe="aster-callout-error",
        )
        self.caixa_erro.set_visible(False)
        conteudo.append(self.caixa_erro)

        # Grupo: Temperaturas
        self.grupo_sensores = Gtk.Overlay()
        self.grupo_sensores.add_css_class("aster-temperature-panel")
        leituras = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        titulo = Gtk.Label(label="Temperaturas", xalign=0)
        titulo.add_css_class("title-3")
        leituras.append(titulo)
        self.caixa_sensores = Gtk.FlowBox()
        self.caixa_sensores.set_selection_mode(Gtk.SelectionMode.NONE)
        self.caixa_sensores.set_homogeneous(True)
        self.caixa_sensores.set_max_children_per_line(3)
        self.caixa_sensores.set_min_children_per_line(1)
        self.caixa_sensores.set_hexpand(True)
        self.caixa_sensores.set_valign(Gtk.Align.CENTER)
        self.caixa_sensores.set_vexpand(True)
        self.caixa_sensores.set_row_spacing(6)
        self.caixa_sensores.set_column_spacing(4)
        self.caixa_sensores.set_activate_on_single_click(False)
        leituras.append(self.caixa_sensores)
        self.grupo_sensores.set_child(leituras)
        conteudo.append(self.grupo_sensores)

        self.grupo_historico = Adw.PreferencesGroup(
            title="Histórico",
            description="Leituras desta sessão",
        )
        self.grupo_historico.add_css_class("aster-dashboard-card")
        legenda = Gtk.FlowBox()
        legenda.set_halign(Gtk.Align.START)
        legenda.set_selection_mode(Gtk.SelectionMode.NONE)
        legenda.set_max_children_per_line(2)
        legenda.set_min_children_per_line(1)
        legenda.set_column_spacing(12)
        legenda.set_row_spacing(4)
        for chave, nome, descricao in (
            ("cpu", "Processador", "linha contínua violeta"),
            ("sistema", "Sistema", "linha tracejada lilás"),
        ):
            item_legenda = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            item_legenda.update_property(
                [Gtk.AccessibleProperty.LABEL], [f"{nome}: {descricao}"]
            )
            amostra = Gtk.DrawingArea()
            amostra.set_content_width(13)
            amostra.set_content_height(12)
            amostra.set_draw_func(self._desenhar_amostra_legenda, chave)
            amostra.set_accessible_role(Gtk.AccessibleRole.PRESENTATION)
            texto_legenda = Gtk.Label(label=nome)
            texto_legenda.add_css_class(
                "aster-legend-cpu" if chave == "cpu" else "aster-legend-system"
            )
            item_legenda.append(amostra)
            item_legenda.append(texto_legenda)
            legenda.append(item_legenda)
        self.grupo_historico.add(legenda)
        self.area_historico = Gtk.DrawingArea()
        self.area_historico.set_content_width(360)
        self.area_historico.set_content_height(180)
        self.area_historico.set_hexpand(True)
        self.area_historico.set_draw_func(self._desenhar_historico)
        self.area_historico.update_property(
            [Gtk.AccessibleProperty.LABEL], ["Histórico de temperaturas"]
        )
        self.grupo_historico.add(self.area_historico)
        faixa_eixo = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.eixo_historico = Gtk.Label(label=f"Há {PERIODO_MINUTOS} min")
        self.eixo_historico.set_xalign(0.0)
        self.eixo_historico.set_hexpand(True)
        self.eixo_historico.add_css_class("dim-label")
        faixa_eixo.append(self.eixo_historico)
        rotulo_agora = Gtk.Label(label="Agora")
        rotulo_agora.set_xalign(1.0)
        rotulo_agora.add_css_class("dim-label")
        faixa_eixo.append(rotulo_agora)
        self.grupo_historico.add(faixa_eixo)
        self.resumo_historico = Gtk.Label(label="Aguardando leituras.")
        self.resumo_historico.set_xalign(0.0)
        self.resumo_historico.set_wrap(True)
        self.resumo_historico.add_css_class("aster-history-summary")
        conteudo.append(self.grupo_historico)

        # Grupo: Ventoinhas
        self.grupo_ventoinhas = Adw.PreferencesGroup(title="Ventoinhas")
        self.caixa_canais_ventoinhas = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=4,
            valign=Gtk.Align.CENTER,
            vexpand=True,
        )
        self.caixa_canais_ventoinhas.add_css_class("aster-fan-channels")
        for chave in ("cpu", "gpu"):
            canal = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            linha = _criar_linha_informativa(f"Ventoinha {chave.upper()}")
            rotor = Gtk.DrawingArea(content_width=30, content_height=30)
            rotor.add_css_class("aster-fan-rotor")
            rotor.set_draw_func(self._desenhar_rotor)
            rotor.set_accessible_role(Gtk.AccessibleRole.PRESENTATION)
            linha.add_prefix(rotor)
            rpm = Gtk.Label(label="—")
            linha.add_suffix(rpm)
            linha.set_margin_top(0)
            linha.set_margin_bottom(0)
            canal.append(linha)
            self.canais[chave] = canal, linha, rpm
            self.caixa_canais_ventoinhas.append(canal)
        conteudo.append(self.grupo_ventoinhas)

        self.grupo_controle = Adw.PreferencesGroup()
        self._construir_secao_controle()
        conteudo.append(self.grupo_controle)

        # Grupo: Perfis (Acer separado de Energia do sistema)
        self.grupo_perfis = Adw.PreferencesGroup(
            title="Estado do notebook",
        )
        self.grupo_perfis.add_css_class("aster-dashboard-card")
        self.grupo_perfis.add_css_class("aster-state")
        self.caixa_conflito, self.rotulo_conflito = self._criar_callout(
            icone="dialog-warning-symbolic",
            titulo="Divergência entre perfil térmico Acer e energia do sistema",
            classe="aster-callout-warning",
        )
        self.caixa_conflito.set_visible(False)
        self.caixa_conflito.set_margin_bottom(10)
        self.grupo_perfis.add(self.caixa_conflito)

        self.linha_perfil_acer = _criar_linha_informativa("Perfil térmico (Acer)")
        self.valor_perfil_acer = Gtk.Label()
        self.valor_perfil_acer.add_css_class("aster-metric-value")
        self.linha_perfil_acer.add_suffix(self.valor_perfil_acer)
        self.grupo_perfis.add(self.linha_perfil_acer)

        self.linha_perfil_sistema = _criar_linha_informativa("Energia do sistema")
        self.valor_perfil_sistema = Gtk.Label()
        self.valor_perfil_sistema.add_css_class("aster-metric-value")
        self.linha_perfil_sistema.add_suffix(self.valor_perfil_sistema)
        self.grupo_perfis.add(self.linha_perfil_sistema)
        self.linha_status_ventoinhas = _criar_linha_informativa("Serviço de ventoinhas")
        self.fonte_acer = _criar_linha_informativa("Perfil térmico Acer")
        self.fonte_sistema = _criar_linha_informativa("Energia do sistema")
        self.linha_modo = _criar_linha_informativa("Ventoinhas")
        self.valor_modo = Gtk.Label(label="Sem confirmação", wrap=True, max_width_chars=18, justify=Gtk.Justification.RIGHT)
        self.linha_modo.add_suffix(self.valor_modo)
        self.grupo_perfis.add(self.linha_modo)
        self.linha_resumo_bateria = _criar_linha_informativa("Bateria")
        self.valor_resumo_bateria = Gtk.Label(hexpand=True, xalign=1.0, wrap=True, max_width_chars=18, justify=Gtk.Justification.RIGHT)
        self.linha_resumo_bateria.add_suffix(self.valor_resumo_bateria)
        self.grupo_perfis.add(self.linha_resumo_bateria)
        conteudo.append(self.grupo_perfis)

        # Detalhes: bateria e hardware em duas colunas, como na composição Aster.
        self.grupo_bateria = Adw.PreferencesGroup(
            title="Bateria",
        )
        self.grupo_bateria.add_css_class("aster-detail-column")
        self.linha_bateria_carga = _criar_linha_informativa("Carga")
        self.valor_bateria_carga = Gtk.Label()
        self.linha_bateria_carga.add_suffix(self.valor_bateria_carga)
        self.grupo_bateria.add(self.linha_bateria_carga)

        self.linha_bateria_ac = _criar_linha_informativa("Fonte externa")
        self.valor_bateria_ac = Gtk.Label()
        self.valor_bateria_ac.add_css_class("aster-detail-value")
        self.linha_bateria_ac.add_suffix(self.valor_bateria_ac)
        self.grupo_bateria.add(self.linha_bateria_ac)

        self.linha_bateria_saude = _criar_linha_informativa("Saúde estimada")
        self.valor_bateria_saude = Gtk.Label()
        self.valor_bateria_saude.add_css_class("aster-detail-value")
        self.linha_bateria_saude.add_suffix(self.valor_bateria_saude)
        self.grupo_bateria.add(self.linha_bateria_saude)

        self.linha_bateria_potencia = _criar_linha_informativa("Potência")
        self.valor_bateria_potencia = Gtk.Label()
        self.valor_bateria_potencia.add_css_class("aster-detail-value")
        self.linha_bateria_potencia.add_suffix(self.valor_bateria_potencia)
        self.grupo_bateria.add(self.linha_bateria_potencia)
        self.linha_limite_carga = _criar_linha_informativa("Limite de carga")
        self.valor_limite_carga = Gtk.Label()
        self.valor_limite_carga.add_css_class("aster-detail-value")
        self.linha_limite_carga.add_suffix(self.valor_limite_carga)
        self.grupo_bateria.add(self.linha_limite_carga)

        self.grupo_equipamento = Adw.PreferencesGroup(title="Hardware")
        self.grupo_equipamento.add_css_class("aster-detail-column")
        self.linha_modelo = _criar_linha_informativa("Modelo e sistema")
        self.grupo_equipamento.add(self.linha_modelo)
        self.linha_dgpu = _criar_linha_informativa("GPU dedicada")
        self.valor_dgpu = Gtk.Label()
        self.valor_dgpu.add_css_class("aster-detail-value")
        self.linha_dgpu.add_suffix(self.valor_dgpu)
        self.grupo_equipamento.add(self.linha_dgpu)
        self.linha_driver = _criar_linha_informativa("Driver acer_wmi")
        self.valor_driver = Gtk.Label()
        self.valor_driver.add_css_class("aster-detail-value")
        self.linha_driver.add_suffix(self.valor_driver)
        self.grupo_equipamento.add(self.linha_driver)
        self.linha_secure_boot = _criar_linha_informativa("Secure Boot")
        self.valor_secure_boot = Gtk.Label()
        self.valor_secure_boot.add_css_class("aster-detail-value")
        self.linha_secure_boot.add_suffix(self.valor_secure_boot)
        self.grupo_equipamento.add(self.linha_secure_boot)
        self.linha_rgb = _criar_linha_informativa("Teclado RGB de 4 zonas")
        self.valor_rgb = Gtk.Label()
        self.valor_rgb.add_css_class("aster-detail-value")
        self.linha_rgb.add_suffix(self.valor_rgb)
        self.grupo_equipamento.add(self.linha_rgb)

        for valor in (
            self.valor_bateria_carga, self.valor_bateria_ac, self.valor_bateria_saude,
            self.valor_bateria_potencia, self.valor_limite_carga,
            self.valor_dgpu, self.valor_driver, self.valor_secure_boot, self.valor_rgb,
        ):
            valor.add_css_class("aster-detail-value")
            valor.set_wrap(True)
            valor.set_hexpand(True)
            valor.set_max_width_chars(30)
            valor.set_xalign(1)
            valor.set_justify(Gtk.Justification.RIGHT)
        detalhes = Gtk.Expander(label="Detalhes da bateria e do sistema")
        detalhes.add_css_class("aster-details-expander")
        detalhes.set_expanded(False)
        painel_detalhes = Gtk.Box(spacing=52, homogeneous=True)
        self.painel_detalhes = painel_detalhes
        painel_detalhes.append(self.grupo_bateria)
        painel_detalhes.append(self.grupo_equipamento)
        divisor = Gtk.Separator(
            orientation=Gtk.Orientation.VERTICAL, halign=Gtk.Align.CENTER, can_target=False
        )
        moldura = Gtk.Overlay(child=painel_detalhes, margin_top=20)
        moldura.add_overlay(divisor)
        detalhes.set_child(moldura)
        self.detalhes_expander = detalhes

        leitura_detalhes = Gtk.Expander(label="Leituras e controle")
        leitura_detalhes.add_css_class("aster-details-expander")
        leitura_detalhes.set_expanded(False)
        self.detalhes_leitura.set_margin_top(16)
        leitura_detalhes.set_child(self.detalhes_leitura)
        self.leitura_expander = leitura_detalhes

        # A grade conserva a ordem visual do design e muda para uma coluna no breakpoint GNOME.
        for grupo in (
            self.grupo_sensores,
            self.grupo_historico,
            self.grupo_ventoinhas,
            self.grupo_controle,
            self.grupo_perfis,
            detalhes,
        ):
            if grupo.get_parent() is conteudo:
                conteudo.remove(grupo)

        # Cada linha compartilha a largura da célula direita e empilha na ordem de leitura.
        colunas = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=22)
        self.colunas_dashboard = colunas
        self.coluna_principal = Gtk.Grid(column_homogeneous=True, column_spacing=22, row_spacing=16)
        self.coluna_secundaria = Gtk.Grid(column_homogeneous=True, column_spacing=22, row_spacing=16)
        cartao_ventoinhas = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        cartao_ventoinhas.add_css_class("aster-fan-card")
        cartao_ventoinhas.append(self.grupo_ventoinhas)
        cartao_ventoinhas.append(self.caixa_canais_ventoinhas)
        cartao_ventoinhas.append(self.grupo_controle)
        self.cartao_ventoinhas = cartao_ventoinhas
        linhas = (
            (self.coluna_principal, self.grupo_sensores, cartao_ventoinhas),
            (self.coluna_secundaria, self.grupo_historico, self.grupo_perfis),
        )
        breakpoint = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 940px"))
        breakpoint_pequeno = Adw.Breakpoint.new(
            Adw.BreakpointCondition.parse("max-width: 600px")
        )
        for linha, esquerda, direita in linhas:
            linha.attach(esquerda, 0, 0, 5, 1)
            linha.attach(direita, 5, 0, 3, 1)
            colunas.append(linha)
            layout = linha.get_layout_manager()
            for regra in (breakpoint, breakpoint_pequeno):
                regra.add_setter(layout.get_layout_child(esquerda), "column-span", 1)
                celula = layout.get_layout_child(direita)
                regra.add_setter(celula, "column", 0)
                regra.add_setter(celula, "row", 1)
                regra.add_setter(celula, "column-span", 1)
        for regra in (breakpoint, breakpoint_pequeno):
            regra.add_setter(painel_detalhes, "orientation", Gtk.Orientation.VERTICAL)
            regra.add_setter(divisor, "orientation", Gtk.Orientation.HORIZONTAL)
            regra.add_setter(divisor, "halign", Gtk.Align.FILL)
            regra.add_setter(divisor, "valign", Gtk.Align.CENTER)
            regra.add_setter(painel_detalhes, "spacing", 28)
        breakpoint_pequeno.add_setter(colunas, "spacing", 12)
        breakpoint_pequeno.add_setter(faixa_marca, "orientation", Gtk.Orientation.VERTICAL)
        breakpoint_pequeno.add_setter(espaco_marca, "visible", False)
        breakpoint_pequeno.add_setter(temas, "halign", Gtk.Align.END)
        self.add_breakpoint(breakpoint)
        self.add_breakpoint(breakpoint_pequeno)
        conteudo.append(colunas)
        conteudo.append(detalhes)

        # Manter aqui apenas fontes e estado contextual, sem badges ou amostras.
        for widget in (
            self.linha_status_ventoinhas,
            self.fonte_acer,
            self.fonte_sistema,
            self.linha_evento_controle,
        ):
            if widget is not None:
                self.detalhes_leitura.add(widget)
        conteudo.append(leitura_detalhes)

        clamp.set_child(conteudo)
        scrolled.set_child(clamp)
        toolbar_view.set_content(scrolled)
        self.set_content(toolbar_view)

    def _ao_mudar_tema(self, botao: Gtk.ToggleButton, esquema: Adw.ColorScheme) -> None:
        if botao.get_active():
            Adw.StyleManager.get_default().set_color_scheme(esquema)

    def _atualizar_tema_do_grafico(self, *_args) -> None:
        self._atualizar_classes_tema_grafico()
        if self.area_historico is not None:
            self.area_historico.queue_draw()

    def _atualizar_classes_tema_grafico(self) -> None:
        classe_clara = "aster-chart-light"
        if Adw.StyleManager.get_default().get_dark():
            self.remove_css_class(classe_clara)
        else:
            self.add_css_class(classe_clara)

    def _construir_secao_controle(self) -> None:
        if self.cliente_controle is None:
            self.linha_controle_inativo = _criar_linha_informativa(
                (
                    "Serviço asterd aguardando inicialização"
                    if self.iniciar_servico_ao_abrir
                    else "Serviço asterd inativo"
                ),
                (
                    "O controle será habilitado após a autorização do sistema e a confirmação do serviço."
                    if self.iniciar_servico_ao_abrir
                    else "Somente leitura."
                ),
            )
            if self.iniciar_servico_ao_abrir:
                self.linha_controle_inativo.set_subtitle(
                    "O Aster solicita somente o início de asterd.service. O systemd pode pedir autorização; "
                    "controles aguardam telemetria recente e status real confirmado."
                )
            self.spinner_inicio_servico = Gtk.Spinner()
            self.spinner_inicio_servico.set_visible(False)
            self.linha_controle_inativo.add_suffix(self.spinner_inicio_servico)
            self.botao_tentar_iniciar = Gtk.Button(label="Tentar novamente")
            self.botao_tentar_iniciar.set_visible(False)
            self.botao_tentar_iniciar.set_sensitive(self.iniciar_servico_ao_abrir)
            self.botao_tentar_iniciar.connect("clicked", self._ao_tentar_iniciar_servico)
            self.linha_controle_inativo.add_suffix(self.botao_tentar_iniciar)
            self.grupo_controle.add(self.linha_controle_inativo)
            return

        painel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        painel.add_css_class("aster-control-panel")

        topo = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE, min_children_per_line=1,
            max_children_per_line=2, row_spacing=6, column_spacing=6,
        )
        self.badge_origem_controle = _criar_badge("Controle", ("aster-pill-muted",))
        self.badge_status_controle = _criar_badge("Verificando serviço…", ("aster-pill-muted",))
        topo.append(self.badge_origem_controle)
        topo.append(self.badge_status_controle)
        self.faixa_badges_controle = topo

        self.botao_restaurar_auto = Gtk.Button(label="Restaurar automático", visible=False)
        self.botao_restaurar_auto.set_tooltip_text(
            "Devolve imediatamente o controle das ventoinhas ao firmware automático"
        )
        self.botao_restaurar_auto.update_property(
            [Gtk.AccessibleProperty.LABEL],
            ["Restaurar controle automático do firmware"],
        )
        self.botao_restaurar_auto.connect("clicked", lambda *_: self.restaurar_automatico())

        # Callouts específicos do controle (emergência, piso térmico e erro)
        self.caixa_emergencia, self.rotulo_emergencia = self._criar_callout(
            icone="dialog-error-symbolic",
            titulo="Emergência térmica ativa",
            classe="aster-callout-error",
        )
        self.caixa_emergencia.set_visible(False)
        painel.append(self.caixa_emergencia)

        self.caixa_piso, self.rotulo_piso = self._criar_callout(
            icone="dialog-warning-symbolic",
            titulo="Piso térmico de segurança aplicado",
            classe="aster-callout-warning",
        )
        self.caixa_piso.set_visible(False)
        painel.append(self.caixa_piso)

        self.caixa_erro_controle, self.rotulo_erro_controle = self._criar_callout(
            icone="dialog-error-symbolic",
            titulo="Controle indisponível ou recusado",
            classe="aster-callout-error",
        )
        self.caixa_erro_controle.set_visible(False)
        painel.append(self.caixa_erro_controle)

        # Seletor dos 4 modos (Automático, Máximo, Manual, Curva térmica)
        self.seletor_modo = Gtk.MenuButton(label="Modo", sensitive=False)
        self.seletor_modo.update_property(
            [Gtk.AccessibleProperty.LABEL], ["Modo das ventoinhas"]
        )
        self.grupo_ventoinhas.set_header_suffix(self.seletor_modo)
        menu = Gtk.Popover()
        caixa_modos = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        menu.set_child(caixa_modos)
        self.seletor_modo.set_popover(menu)
        grupo_toggle = None
        for chave_modo, rotulo in (
            ("auto", "Automático"),
            ("max", "Máximo (100%)"),
            ("manual", "Manual"),
            ("curva", "Curva térmica"),
        ):
            botao = Gtk.CheckButton(label=rotulo)
            botao.update_property(
                [Gtk.AccessibleProperty.LABEL],
                [f"Modo de ventoinhas: {ROTULOS_MODO_CONTROLE[chave_modo]}"],
            )
            if grupo_toggle is None:
                grupo_toggle = botao
            else:
                botao.set_group(grupo_toggle)
            botao.connect("toggled", self._ao_alternar_modo, chave_modo)
            caixa_modos.append(botao)
            self.botoes_modo[chave_modo] = botao


        # Painel do modo Manual (sliders + botão explícito Aplicar velocidades)
        self.painel_manual = Gtk.FlowBoxChild(focusable=False)
        self.painel_manual.set_visible(False)

        self.slider_cpu, self.label_cpu_pct = self._criar_linha_slider(
            "Velocidade manual da ventoinha da CPU em porcentagem",
            50,
            self.canais["cpu"][0],
        )
        self.slider_gpu, self.label_gpu_pct = self._criar_linha_slider(
            "Velocidade manual da ventoinha da GPU em porcentagem",
            50,
            self.canais["gpu"][0],
        )

        self.botao_aplicar_manual = Gtk.Button(label="Aplicar")
        self.botao_aplicar_manual.add_css_class("suggested-action")
        self.botao_aplicar_manual.update_property(
            [Gtk.AccessibleProperty.LABEL],
            ["Aplicar velocidades manuais de CPU e GPU"],
        )
        self.botao_aplicar_manual.connect("clicked", lambda *_: self.aplicar_velocidades_manuais())
        self.painel_manual.set_child(self.botao_aplicar_manual)

        # Painel do modo Curva térmica (Silencioso, Equilibrado, Desempenho)
        self.painel_curva = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.painel_curva.set_visible(False)

        rotulo_curva = Gtk.Label(label="Preset de curva térmica (com histerese e piso térmico)")
        rotulo_curva.set_xalign(0.0)
        rotulo_curva.add_css_class("caption")
        self.painel_curva.append(rotulo_curva)

        caixa_curvas = Gtk.FlowBox()
        caixa_curvas.set_selection_mode(Gtk.SelectionMode.NONE)
        caixa_curvas.set_max_children_per_line(3)
        caixa_curvas.set_min_children_per_line(1)
        caixa_curvas.set_row_spacing(6)
        caixa_curvas.set_column_spacing(6)
        caixa_curvas.set_homogeneous(True)

        grupo_curva: Gtk.ToggleButton | None = None
        for preset in CURVAS_PADRAO:
            rotulo_preset = ROTULOS_PRESET_CURVA.get(preset, preset)
            btn_curva = Gtk.ToggleButton(label=rotulo_preset)
            btn_curva.add_css_class("aster-flow-button")
            btn_curva.update_property(
                [Gtk.AccessibleProperty.LABEL],
                [f"Ativar curva térmica {rotulo_preset}"],
            )
            if grupo_curva is None:
                grupo_curva = btn_curva
            else:
                btn_curva.set_group(grupo_curva)
            btn_curva.connect("toggled", self._ao_selecionar_curva, preset)
            caixa_curvas.append(btn_curva)
            self.botoes_curva[preset] = btn_curva
        self.painel_curva.append(caixa_curvas)
        painel.append(self.painel_curva)

        self.grupo_controle.add(painel)

        self.linha_evento_controle = _criar_linha_informativa(
            "Última resposta do controlador",
            "Aguardando resposta do serviço asterd…",
        )
        self.resumo_acao = Gtk.Label(wrap=True, xalign=0)
        self.resumo_acao.add_css_class("caption")
        painel.append(self.resumo_acao)

        rodape = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE, min_children_per_line=1,
            max_children_per_line=2, column_spacing=8, row_spacing=6,
        )
        rodape.add_css_class("aster-control-actions")
        self.item_restaurar = Gtk.FlowBoxChild(
            child=self.botao_restaurar_auto, focusable=False, visible=False,
        )
        rodape.append(self.item_restaurar)
        rodape.append(self.painel_manual)
        self.grupo_controle.add(rodape)

    def _criar_linha_slider(
        self,
        rotulo_acessivel: str,
        valor_inicial: int,
        container: Gtk.Box,
    ) -> tuple[Gtk.Scale, Gtk.Label]:
        linha = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        linha.set_valign(Gtk.Align.CENTER)

        self.painel_manual.bind_property("visible", linha, "visible", 0)
        linha.set_visible(False)
        slider = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 5)
        slider.set_digits(0)
        slider.set_draw_value(False)
        slider.set_hexpand(True)
        slider.set_size_request(80, -1)
        slider.set_value(valor_inicial)
        slider.update_property([Gtk.AccessibleProperty.LABEL], [rotulo_acessivel])
        linha.append(slider)

        lbl_valor = Gtk.Label(label=f"{valor_inicial}%")
        lbl_valor.set_xalign(1.0)
        lbl_valor.add_css_class("aster-slider-value")
        linha.append(lbl_valor)

        slider.connect(
            "value-changed",
            lambda s, lbl=lbl_valor: lbl.set_label(f"{int(round(s.get_value()))}%"),
        )
        container.append(linha)
        return slider, lbl_valor

    def _criar_callout(
        self,
        icone: str,
        titulo: str,
        classe: str,
    ) -> tuple[Gtk.Box, Gtk.Label]:
        caixa = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        caixa.add_css_class("aster-callout")
        caixa.add_css_class(classe)

        img = Gtk.Image.new_from_icon_name(icone)
        img.set_pixel_size(20)
        img.set_valign(Gtk.Align.START)
        caixa.append(img)

        textos = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        textos.set_hexpand(True)

        lbl_titulo = Gtk.Label(label=titulo)
        lbl_titulo.set_xalign(0.0)
        lbl_titulo.set_wrap(True)
        lbl_titulo.add_css_class("aster-callout-title")
        textos.append(lbl_titulo)

        lbl_corpo = Gtk.Label(label="")
        lbl_corpo.set_xalign(0.0)
        lbl_corpo.set_wrap(True)
        textos.append(lbl_corpo)

        caixa.append(textos)
        return caixa, lbl_corpo

    def iniciar_controle_ao_abrir(self) -> None:
        """Solicita uma única inicialização interativa ao abrir a janela normal."""
        if not self.iniciar_servico_ao_abrir:
            return
        self._inicio_automatico_solicitado = True
        if not telemetria_termica_valida(self.estado_atual):
            self._mostrar_estado_aguardando_telemetria()
            return
        self._solicitar_inicio_servico()

    def _executar_worker(self, tarefa, callback) -> bool:
        """Executa I/O serializado em thread e entrega o resultado à main loop."""
        if self._backend_pendente or self._encerrando:
            return False
        self._backend_pendente = True
        self._coletando = callback == self._ao_receber_coleta
        callback_principal = callback
        publicar = GLib.idle_add
        self._atualizar_sensibilidade_controle()

        def executar() -> None:
            try:
                resultado, erro = tarefa(), None
            except Exception as exc:  # falha fica sempre fail-closed na main loop
                resultado, erro = None, exc
            publicar(callback_principal, resultado, erro)

        Thread(target=executar, name="aster-ui-io", daemon=True).start()
        return True

    def _ao_receber_coleta(self, resultado: ResultadoColeta | None, erro: Exception | None) -> bool:
        self._backend_pendente = False
        self._coletando = False
        if self._encerrando:
            return GLib.SOURCE_REMOVE
        if erro is not None or resultado is None:
            estado = marcar_erro_coleta(self.estado_atual, erro or "Falha desconhecida na coleta")
            self.aplicar_estado(estado)
            if self.cliente_controle is not None:
                self.aplicar_estado_controle(
                    marcar_erro_controle(self.estado_controle_atual, erro or "Coleta falhou")
                )
        else:
            estado = construir_estado_painel(resultado.snapshot)
            self._registrar_amostra_historico(resultado.snapshot)
            self.aplicar_estado(estado)
            if self.cliente_controle is not None:
                if resultado.erro_controle is not None:
                    estado_ctrl = marcar_erro_controle(
                        self.estado_controle_atual,
                        resultado.erro_controle,
                        eh_simulado=getattr(self.cliente_controle, "cenario", None) is not None,
                    )
                elif resultado.controle is not None:
                    estado_ctrl = construir_estado_controle(resultado.controle)
                else:
                    estado_ctrl = construir_estado_controle_sem_servico()
                self.aplicar_estado_controle(estado_ctrl, coleta=True)
            else:
                self.estado_controle_atual = construir_estado_controle_sem_servico()
                self._atualizar_cabecalho_e_badges()
                if self.linha_status_ventoinhas is not None:
                    self.linha_status_ventoinhas.set_subtitle(
                        "Controle automático do firmware; nenhum serviço confirmado."
                    )
        if self._inicio_automatico_solicitado and telemetria_termica_valida(self.estado_atual):
            self._solicitar_inicio_servico()
        self._atualizar_sensibilidade_controle()
        return GLib.SOURCE_REMOVE

    def atualizar_agora(self) -> EstadoPainel | None:
        """Agenda coleta sem bloquear a thread GTK; leituras simultâneas são ignoradas."""
        tarefa = partial(coletar_estado, self.provedor, self.cliente_controle)
        self._executar_worker(tarefa, self._ao_receber_coleta)
        return self.estado_atual

    def _solicitar_inicio_servico(self) -> None:
        if (
            not self.iniciar_servico_ao_abrir
            or self._encerrando
            or self.cliente_controle is not None
            or self._inicio_servico_pendente
            or self._backend_pendente
        ):
            return
        if not telemetria_termica_valida(self.estado_atual):
            self._mostrar_estado_aguardando_telemetria()
            return
        self._inicio_automatico_solicitado = True
        self._inicio_servico_pendente = True
        if self.linha_controle_inativo is not None:
            self.linha_controle_inativo.set_title("Validando leitura e serviço")
            self.linha_controle_inativo.set_subtitle(
                "O início exige temperatura real recente e status confirmado."
            )
        if self.botao_tentar_iniciar is not None:
            self.botao_tentar_iniciar.set_sensitive(False)
            self.botao_tentar_iniciar.set_visible(False)
        if self.spinner_inicio_servico is not None:
            self.spinner_inicio_servico.set_visible(True)
            self.spinner_inicio_servico.start()
        self._executar_worker(
            partial(conectar_socket, self.provedor), self._ao_preparar_inicio_servico
        )

    def _mostrar_estado_aguardando_telemetria(self) -> None:
        if self.linha_controle_inativo is not None:
            self.linha_controle_inativo.set_title("Aguardando telemetria térmica válida")
            self.linha_controle_inativo.set_subtitle(
                "O serviço não será iniciado até haver temperatura real recente de CPU ou GPU."
            )
        if self.botao_tentar_iniciar is not None:
            self.botao_tentar_iniciar.set_sensitive(False)
            self.botao_tentar_iniciar.set_visible(True)

    def _ao_tentar_iniciar_servico(self, *_args) -> None:
        self._inicio_automatico_solicitado = True
        self._solicitar_inicio_servico()

    def _ao_preparar_inicio_servico(self, dados, erro: Exception | None) -> bool:
        self._backend_pendente = False
        if self._encerrando:
            return GLib.SOURCE_REMOVE
        if erro is not None or dados is None:
            self._falha_inicio_servico(str(erro or "Falha ao validar a telemetria."))
            return GLib.SOURCE_REMOVE
        snapshot, cliente, status, erro_status = dados
        if snapshot is not None:
            self._registrar_amostra_historico(snapshot)
            self.aplicar_estado(construir_estado_painel(snapshot))
        if erro_status is not None:
            self._falha_acesso_socket(str(erro_status))
            return GLib.SOURCE_REMOVE
        if cliente is not None and status is not None:
            if status.origem != "real":
                self._falha_acesso_socket("O status retornado não é de um serviço real.")
            elif status.servico_ativo:
                self._ativar_cliente_controle(cliente, status)
            else:
                self._solicitar_inicio_systemd()
            return GLib.SOURCE_REMOVE
        if not telemetria_termica_valida(self.estado_atual):
            self._falha_inicio_servico(
                "A telemetria expirou durante a validação; nenhuma solicitação foi enviada."
            )
            return GLib.SOURCE_REMOVE
        self._solicitar_inicio_systemd()
        return GLib.SOURCE_REMOVE

    def _solicitar_inicio_systemd(self) -> None:
        if not telemetria_termica_valida(self.estado_atual):
            self._falha_inicio_servico(
                "O início foi bloqueado porque não há leitura térmica real recente."
            )
            return
        try:
            from aster.ui.servico_systemd import solicitar_inicio_asterd

            self._cancelamento_inicio_servico = solicitar_inicio_asterd(
                self._ao_resultado_inicio_servico
            )
        except Exception:
            self._falha_inicio_servico(
                "Não foi possível solicitar o início ao systemd. O painel permanece somente leitura."
            )

    def _ao_resultado_inicio_servico(self, sucesso: bool, mensagem: str | None) -> None:
        self._cancelamento_inicio_servico = None
        if self._encerrando:
            return
        if not sucesso:
            self._falha_inicio_servico(mensagem or "Não foi possível iniciar o serviço asterd.")
            return
        self._limite_espera_socket_us = GLib.get_monotonic_time() + 15_000_000
        self._timer_socket_id = GLib.timeout_add(300, self._verificar_socket_servico)

    def _verificar_socket_servico(self) -> bool:
        """Consulta o socket em worker e agenda nova tentativa sem bloquear GTK."""
        self._timer_socket_id = None
        if self._encerrando:
            return GLib.SOURCE_REMOVE
        if self._backend_pendente:
            self._timer_socket_id = GLib.timeout_add(300, self._verificar_socket_servico)
            return GLib.SOURCE_REMOVE
        self._executar_worker(
            partial(conectar_socket, self.provedor, exigir_telemetria=False),
            self._ao_receber_socket_servico,
        )
        return GLib.SOURCE_REMOVE

    def _ao_receber_socket_servico(self, dados, erro: Exception | None) -> bool:
        self._backend_pendente = False
        if self._encerrando:
            return GLib.SOURCE_REMOVE
        if erro is None and dados is not None:
            snapshot, cliente, status, erro_status = dados
            if snapshot is not None:
                self._registrar_amostra_historico(snapshot)
                self.aplicar_estado(construir_estado_painel(snapshot))
            elif self.provedor is not None:
                self.aplicar_estado(
                    marcar_erro_coleta(
                        self.estado_atual,
                        "A telemetria não pôde ser atualizada após o início do serviço.",
                    )
                )
            if erro_status is not None:
                self._falha_acesso_socket(str(erro_status))
                return GLib.SOURCE_REMOVE
            if cliente is not None and status is not None and status.servico_ativo:
                if status.origem != "real":
                    self._falha_acesso_socket("O serviço não confirmou origem real.")
                elif not controles_asterd_permitidos(
                    telemetria_termica_valida(self.estado_atual), status
                ):
                    self._servico_ativo_aguardando_telemetria = True
                    if self.linha_controle_inativo is not None:
                        self.linha_controle_inativo.set_title(
                            "Serviço ativo; aguardando telemetria válida"
                        )
                        self.linha_controle_inativo.set_subtitle(
                            "O serviço iniciou em modo automático. Controles permanecem bloqueados "
                            "até uma leitura real recente e status confirmado."
                        )
                    if self.spinner_inicio_servico is not None:
                        self.spinner_inicio_servico.stop()
                        self.spinner_inicio_servico.set_visible(False)
                    if self.botao_tentar_iniciar is not None:
                        self.botao_tentar_iniciar.set_visible(False)
                        self.botao_tentar_iniciar.set_sensitive(False)
                    self._timer_socket_id = GLib.timeout_add(
                        2000, self._verificar_socket_servico
                    )
                else:
                    self._servico_ativo_aguardando_telemetria = False
                    self._ativar_cliente_controle(cliente, status)
                return GLib.SOURCE_REMOVE
        if self._servico_ativo_aguardando_telemetria:
            self._timer_socket_id = GLib.timeout_add(2000, self._verificar_socket_servico)
            return GLib.SOURCE_REMOVE
        limite = self._limite_espera_socket_us
        if limite is not None and GLib.get_monotonic_time() >= limite:
            self._falha_acesso_socket(
                "O pedido foi aceito pelo systemd, mas o socket ainda não confirmou o estado de asterd. "
                "Ele pode estar ativo em automático; os controles permanecem bloqueados até a confirmação."
            )
        else:
            self._timer_socket_id = GLib.timeout_add(300, self._verificar_socket_servico)
        return GLib.SOURCE_REMOVE

    def _ativar_cliente_controle(
        self,
        cliente: ProtocoloClienteControle,
        status=None,
    ) -> None:
        self._cancelar_espera_socket()
        self._inicio_servico_pendente = False
        self._inicio_automatico_solicitado = False
        if self.spinner_inicio_servico is not None:
            self.spinner_inicio_servico.stop()
        if self.linha_controle_inativo is not None:
            self.grupo_controle.remove(self.linha_controle_inativo)
            self.linha_controle_inativo = None
        self.botao_tentar_iniciar = None
        self.spinner_inicio_servico = None
        self.cliente_controle = cliente
        self._construir_secao_controle()
        if status is not None:
            self.aplicar_estado_controle(construir_estado_controle(status))
        else:
            self.atualizar_agora()

    def _falha_inicio_servico(self, mensagem: str) -> None:
        if self._encerrando:
            return
        self._cancelar_espera_socket()
        self._servico_ativo_aguardando_telemetria = False
        self._inicio_servico_pendente = False
        self._inicio_automatico_solicitado = False
        if self.spinner_inicio_servico is not None:
            self.spinner_inicio_servico.stop()
            self.spinner_inicio_servico.set_visible(False)
        if self.linha_controle_inativo is not None:
            self.linha_controle_inativo.set_title("Serviço asterd indisponível")
            self.linha_controle_inativo.set_subtitle(mensagem)
        if self.botao_tentar_iniciar is not None:
            valido = telemetria_termica_valida(self.estado_atual)
            self.botao_tentar_iniciar.set_sensitive(valido)
            self.botao_tentar_iniciar.set_visible(True)

    def _falha_acesso_socket(self, mensagem: str | None = None) -> None:
        """Mantém todos os comandos bloqueados quando status não foi confirmado."""
        self._cancelar_espera_socket()
        self._servico_ativo_aguardando_telemetria = False
        self._inicio_servico_pendente = False
        self._inicio_automatico_solicitado = False
        if self.spinner_inicio_servico is not None:
            self.spinner_inicio_servico.stop()
            self.spinner_inicio_servico.set_visible(False)
        if self.linha_controle_inativo is not None:
            self.linha_controle_inativo.set_title("Status do serviço não confirmado")
            self.linha_controle_inativo.set_subtitle(
                mensagem or "A resposta do socket foi recusada; o painel permanece somente leitura."
            )
        if self.botao_tentar_iniciar is not None:
            valido = telemetria_termica_valida(self.estado_atual)
            self.botao_tentar_iniciar.set_sensitive(valido)
            self.botao_tentar_iniciar.set_visible(True)

    def _cancelar_espera_socket(self) -> None:
        if self._timer_socket_id is not None:
            GLib.source_remove(self._timer_socket_id)
            self._timer_socket_id = None
        self._limite_espera_socket_us = None

    def _ao_receber_acao(self, dados, erro: Exception | None) -> bool:
        self._backend_pendente = False
        if self._encerrando:
            return GLib.SOURCE_REMOVE
        if self._perfil_pendente:
            pedido = rotulo_perfil_termico(self._perfil_pendente)
            self._perfil_pendente = None
            if erro is not None or dados is None:
                expirou = isinstance(erro, TimeoutError) or isinstance(
                    getattr(erro, "__cause__", None), TimeoutError
                )
                motivo = "Tempo de espera esgotado." if expirou else str(erro or "")
                self._erro_perfil = f"{pedido} não confirmado. {motivo}"
                if isinstance(erro, PerfilNaoConfirmado):
                    self.aplicar_estado(construir_estado_painel(erro.snapshot))
                self._mostrar_resultado_perfil()
        if erro is not None or dados is None:
            estado_ctrl = marcar_erro_controle(
                self.estado_controle_atual,
                erro or "O serviço não confirmou a ação.",
                eh_simulado=getattr(self.cliente_controle, "cenario", None) is not None,
            )
            self.aplicar_estado_controle(estado_ctrl)
            return GLib.SOURCE_REMOVE
        snapshot, bruto = dados
        estado = construir_estado_painel(snapshot)
        self._registrar_amostra_historico(snapshot)
        self.aplicar_estado(estado)
        self.aplicar_estado_controle(construir_estado_controle(bruto))
        self._atualizar_sensibilidade_controle()
        return GLib.SOURCE_REMOVE

    def _executar_acao_controle(self, metodo: str, argumentos: tuple = ()) -> EstadoControleUI:
        if self.cliente_controle is None or self._backend_pendente:
            return self.estado_controle_atual
        estado_capturado = self.estado_atual
        if (
            not telemetria_termica_valida(estado_capturado)
            or self.estado_controle_atual.eh_simulado
            or not self.estado_controle_atual.estado_confirmado
            or not self.estado_controle_atual.servico_ativo
            or not self.estado_controle_atual.controles_habilitados
        ):
            self.aplicar_estado_controle(
                marcar_erro_controle(
                    self.estado_controle_atual,
                    "Ação bloqueada: telemetria ou status do serviço não está confirmado.",
                )
            )
            return self.estado_controle_atual
        tarefa = partial(
            executar_acao_validada,
            self.provedor,
            self.cliente_controle,
            estado_capturado,
            metodo,
            tuple(argumentos),
        )
        self._executar_worker(tarefa, self._ao_receber_acao)
        return self.estado_controle_atual

    def definir_modo_automatico(self) -> EstadoControleUI:
        return self._executar_acao_controle("definir_automatico")

    def definir_modo_maximo(self) -> EstadoControleUI:
        return self._executar_acao_controle("definir_maximo")

    def aplicar_velocidades_manuais(
        self,
        cpu_pct: int | None = None,
        gpu_pct: int | None = None,
    ) -> EstadoControleUI:
        if cpu_pct is None and self.slider_cpu is not None:
            cpu_pct = int(round(self.slider_cpu.get_value()))
        if gpu_pct is None and self.slider_gpu is not None:
            gpu_pct = int(round(self.slider_gpu.get_value()))
        cpu_final = 50 if cpu_pct is None else int(cpu_pct)
        gpu_final = 50 if gpu_pct is None else int(gpu_pct)
        return self._executar_acao_controle("definir_manual", (cpu_final, gpu_final))

    def definir_curva(self, preset: str) -> EstadoControleUI:
        return self._executar_acao_controle("definir_curva", (preset,))

    def restaurar_automatico(self) -> EstadoControleUI:
        return self._executar_acao_controle("restaurar_automatico")

    def _ao_selecionar_perfil_termico(self, _botao, perfil: str) -> None:
        if not _botao.get_sensitive() or not self._controles_podem_ser_acionados():
            return
        self._perfil_pendente = perfil
        self._erro_perfil = None
        self._mostrar_resultado_perfil()
        self._executar_acao_controle("definir_perfil_termico", (perfil,))

    def _mostrar_resultado_perfil(self) -> None:
        estado = self.estado_atual
        if not estado:
            return
        ativo = estado.perfis.acer_ativo
        if estado.desatualizado or estado.eh_simulado or not estado.perfis.acer_disponivel:
            ativo = "sem confirmação"
        if self._perfil_pendente:
            pedido = rotulo_perfil_termico(self._perfil_pendente)
            texto = f"Aguardando confirmação de {pedido}. Última leitura: {ativo}."
        elif self._erro_perfil:
            texto = f"{self._erro_perfil} Última leitura: {ativo}."
        else:
            texto = ""
        self.aviso_perfil.set_label(texto)
        self.aviso_perfil.set_visible(bool(texto))
        if self._erro_perfil:
            self.aviso_perfil.add_css_class("error")
        else:
            self.aviso_perfil.remove_css_class("error")

    def _ao_alternar_modo(self, botao: Gtk.CheckButton, chave_modo: str) -> None:
        if self._sincronizando_controles or not botao.get_active():
            return
        if not self._controles_podem_ser_acionados():
            self._reverter_selecao(botao, self.botoes_modo.get(self._painel_modo_visivel))
            return
        self.seletor_modo.popdown()
        self.seletor_modo.set_label(botao.get_label())
        self._painel_modo_visivel = chave_modo
        if self.painel_manual is not None:
            self.painel_manual.set_visible(chave_modo == "manual")
        if self.painel_curva is not None:
            self.painel_curva.set_visible(chave_modo == "curva")

        if chave_modo == "auto":
            self.definir_modo_automatico()
        elif chave_modo == "max":
            self.definir_modo_maximo()

    def _ao_selecionar_curva(self, botao: Gtk.ToggleButton, preset: str) -> None:
        if self._sincronizando_controles or not botao.get_active():
            return
        if not self._controles_podem_ser_acionados():
            anterior = self.botoes_curva.get(self.estado_controle_atual.preset_curva)
            self._reverter_selecao(botao, anterior)
            return
        self.definir_curva(preset)

    def _reverter_selecao(self, botao, anterior) -> None:
        # GTK marca a opção antes de emitir toggled. Não confirmar um clique bloqueado.
        self._sincronizando_controles = True
        try:
            if anterior is None:
                botao.set_active(False)
            else:
                anterior.set_active(True)
        finally:
            self._sincronizando_controles = False

    def aplicar_estado_controle(self, estado: EstadoControleUI, *, coleta=False) -> None:
        """Reflete um EstadoControleUI imutável nos widgets de controle."""
        anterior = self.estado_controle_atual
        if coleta and anterior == estado and estado.estado_confirmado and not estado.erro_controle:
            self._atualizar_sensibilidade_controle()
            return
        self.estado_controle_atual = estado
        self._atualizar_cabecalho_e_badges()

        if self.cliente_controle is None:
            return

        assert self.badge_origem_controle is not None
        assert self.badge_status_controle is not None
        assert self.botao_restaurar_auto is not None
        assert self.caixa_emergencia is not None and self.rotulo_emergencia is not None
        assert self.caixa_piso is not None and self.rotulo_piso is not None
        assert self.caixa_erro_controle is not None and self.rotulo_erro_controle is not None
        assert self.painel_manual is not None and self.painel_curva is not None
        assert self.slider_cpu is not None and self.slider_gpu is not None
        assert self.botao_aplicar_manual is not None
        assert self.linha_evento_controle is not None

        self.badge_origem_controle.set_label(estado.origem_texto)
        _definir_classes_badge(
            self.badge_origem_controle,
            "aster-pill-simulado" if estado.eh_simulado else "aster-pill-real",
        )

        self.badge_status_controle.set_label(estado.status_servico_texto)
        if estado.emergencia_termica or estado.acesso_negado or not estado.servico_ativo:
            _definir_classes_badge(
                self.badge_status_controle,
                "aster-pill-error" if (estado.emergencia_termica or estado.acesso_negado) else "aster-pill-warning",
            )
        else:
            _definir_classes_badge(self.badge_status_controle, "aster-pill-readonly")

        self._atualizar_sensibilidade_controle()
        if self.linha_status_ventoinhas is not None:
            self.linha_status_ventoinhas.set_subtitle(
                estado.status_servico_texto
                if estado.estado_confirmado
                else "Estado do controlador não confirmado; automático do firmware não foi alterado."
            )

        modo = estado.modo_texto if estado.estado_confirmado else "Sem confirmação"
        if estado.estado_confirmado and estado.modo == "auto":
            modo = "Automático"
        if estado.estado_confirmado and estado.modo == "manual":
            if estado.aplicado_cpu_pct is not None and estado.aplicado_gpu_pct is not None:
                modo = f"Manual · {estado.aplicado_cpu_pct}% / {estado.aplicado_gpu_pct}%"
        self.valor_modo.set_label(modo)
        # A seleção em edição ainda não representa o modo aplicado.
        mostrar_restaurar = (
            estado.servico_ativo and estado.estado_confirmado
            and estado.modo in ("manual", "max", "curva")
        )
        self.botao_restaurar_auto.set_visible(mostrar_restaurar)
        self.item_restaurar.set_visible(mostrar_restaurar)
        if estado.mostrar_destaque_restaurar:
            self.botao_restaurar_auto.add_css_class("suggested-action")
        else:
            self.botao_restaurar_auto.remove_css_class("suggested-action")

        # Callouts de emergência, piso térmico e erro
        if estado.emergencia_termica and estado.emergencia_texto:
            self.rotulo_emergencia.set_label(estado.emergencia_texto)
            self.caixa_emergencia.set_visible(True)
        else:
            self.caixa_emergencia.set_visible(False)

        if estado.piso_seguranca_ativo and estado.piso_resumo_texto:
            self.rotulo_piso.set_label(estado.piso_resumo_texto)
            self.caixa_piso.set_visible(True)
        else:
            self.caixa_piso.set_visible(False)

        if estado.erro_controle:
            self.rotulo_erro_controle.set_label(estado.erro_controle)
            self.caixa_erro_controle.set_visible(True)
        else:
            self.caixa_erro_controle.set_visible(False)

        # Sincronizar botões de modo, sliders e curva com o estado confirmado pelo serviço
        # Uma coleta sem mudança de modo não desfaz uma edição ainda não aplicada.
        manter_edicao = (
            coleta and anterior.estado_confirmado and estado.estado_confirmado
            and estado.servico_ativo and not estado.emergencia_termica
            and not estado.erro_controle and anterior.modo == estado.modo
            and (anterior.alvo_cpu_pct, anterior.alvo_gpu_pct, anterior.preset_curva)
            == (estado.alvo_cpu_pct, estado.alvo_gpu_pct, estado.preset_curva)
        )
        if not manter_edicao:
            self._sincronizar_modo(estado)

        detalhes_evento = [f"Modo: {estado.modo_texto}"]
        if estado.preset_curva_texto:
            detalhes_evento.append(f"Curva: {estado.preset_curva_texto}")
        if estado.aplicado_cpu_pct is not None and estado.aplicado_gpu_pct is not None:
            detalhes_evento.append(
                f"Aplicado: CPU {estado.aplicado_cpu_pct}% / GPU {estado.aplicado_gpu_pct}%"
            )
        if estado.ultimo_evento:
            detalhes_evento.append(estado.ultimo_evento)
        self.linha_evento_controle.set_subtitle(" • ".join(detalhes_evento))
        self.resumo_acao.set_label(" • ".join(detalhes_evento))
        self.resumo_acao.set_visible(
            not estado.estado_confirmado or estado.modo != "auto" or bool(estado.erro_controle)
        )

    def _sincronizar_modo(self, estado: EstadoControleUI) -> None:
        self._sincronizando_controles = True
        try:
            self.seletor_modo.set_label(
                self.botoes_modo[estado.modo].get_label()
                if estado.estado_confirmado and estado.modo in self.botoes_modo else "Modo"
            )
            self._painel_modo_visivel = estado.modo
            if estado.estado_confirmado and estado.modo in self.botoes_modo:
                self.botoes_modo[estado.modo].set_active(True)
            elif not estado.estado_confirmado:
                for botao in self.botoes_modo.values():
                    botao.set_active(False)
            self.painel_manual.set_visible(estado.modo == "manual")
            self.painel_curva.set_visible(estado.modo == "curva")

            if estado.alvo_cpu_pct is not None:
                self.slider_cpu.set_value(estado.alvo_cpu_pct)
            if estado.alvo_gpu_pct is not None:
                self.slider_gpu.set_value(estado.alvo_gpu_pct)

            if estado.preset_curva and estado.preset_curva in self.botoes_curva:
                self.botoes_curva[estado.preset_curva].set_active(True)
        finally:
            self._sincronizando_controles = False

    def _controles_podem_ser_acionados(self) -> bool:
        return not self._backend_pendente and self._status_valido()

    def _status_valido(self) -> bool:
        estado = self.estado_controle_atual
        return bool(
            self.cliente_controle is not None
            and telemetria_termica_valida(self.estado_atual)
            and not estado.eh_simulado
            and estado.estado_confirmado
            and estado.servico_ativo
            and estado.controles_habilitados
            and not estado.erro_controle
            and not estado.acesso_negado
        )

    def _atualizar_sensibilidade_controle(self) -> None:
        # Durante a leitura, a última confirmação ainda válida mantém a aparência.
        # O bloqueio de envio é imediato em _controles_podem_ser_acionados e
        # _executar_acao_controle. Expiração, erro e escritas desabilitam também o GTK.
        habilitado = (self._coletando or not self._backend_pendente) and self._status_valido()
        if self.seletor_modo is not None:
            self.seletor_modo.set_sensitive(habilitado)
        for botao in self.botoes_modo.values():
            botao.set_sensitive(habilitado)
        for botao in self.botoes_curva.values():
            botao.set_sensitive(habilitado)
        for slider in (self.slider_cpu, self.slider_gpu):
            if slider is not None:
                slider.set_sensitive(habilitado)
        if self.botao_aplicar_manual is not None:
            self.botao_aplicar_manual.set_sensitive(habilitado)
        if self.botao_restaurar_auto is not None:
            self.botao_restaurar_auto.set_sensitive(habilitado)
        perfis = self.estado_atual.perfis if self.estado_atual is not None else None
        permitir_perfis = bool(
            habilitado
            and getattr(self.cliente_controle, "suporta_perfil_termico", False)
            and perfis and perfis.acer_disponivel
            and self.estado_controle_atual.modo == "auto"
        )
        for botao, chave in self.indicadores_perfil.values():
            botao.set_sensitive(bool(permitir_perfis and chave in perfis.acer_opcoes))

    def _ao_expirar_validade(self) -> bool:
        self._atualizar_sensibilidade_controle()
        if self.botao_tentar_iniciar is not None and not self._inicio_servico_pendente:
            self.botao_tentar_iniciar.set_sensitive(
                bool(
                    self.iniciar_servico_ao_abrir
                    and telemetria_termica_valida(self.estado_atual)
                )
            )
        return GLib.SOURCE_CONTINUE

    def _atualizar_cabecalho_e_badges(self) -> None:
        estado = self.estado_atual
        if estado is None:
            return
        ctrl = self.estado_controle_atual

        simulado = estado.eh_simulado or (ctrl.cliente_configurado and ctrl.eh_simulado)
        # A barra de título mantém apenas o nome; estado e horário já aparecem
        # nos badges do painel, sem repetir a faixa estreita acima do dashboard.
        self.titulo_janela.set_subtitle("")

        # Banner superior prioriza erro de coleta, depois emergência térmica, depois modo simulado
        prefixo = "Simulação • " if simulado else ""
        if estado.desatualizado:
            self.banner.set_title(prefixo + estado.banner_titulo)
            self.banner.set_button_label("Tentar novamente")
            self.banner.set_revealed(True)
        elif ctrl.emergencia_termica:
            self.banner.set_title(
                prefixo + "Emergência térmica ativa — ventoinhas em 100% pelo serviço de proteção."
            )
            self.banner.set_button_label("")
            self.banner.set_revealed(True)
        elif simulado:
            if estado.eh_simulado:
                titulo_banner = "Dados simulados • Nenhum comando será enviado ao equipamento."
            else:
                titulo_banner = "Telemetria real • Controle simulado, sem comandos físicos."
            self.banner.set_title(titulo_banner)
            self.banner.set_button_label("")
            self.banner.set_revealed(True)
        else:
            self.banner.set_title("")
            self.banner.set_button_label("")
            self.banner.set_revealed(False)

        if ctrl.cliente_configurado and ctrl.servico_ativo:
            texto_modo = (
                f"Controle simulado • {ctrl.modo_texto}"
                if ctrl.eh_simulado
                else f"Controle ativo • {ctrl.modo_texto}"
            )
            self.badge_modo.set_label(texto_modo)
            _definir_classes_badge(
                self.badge_modo,
                "aster-pill-simulado" if ctrl.eh_simulado else "aster-pill-readonly",
            )
        else:
            self.badge_modo.set_label(estado.modo_texto)
            _definir_classes_badge(self.badge_modo, "aster-pill-readonly")

    def aplicar_estado(self, estado: EstadoPainel) -> None:
        """Reflete um EstadoPainel imutável em todos os widgets de telemetria."""
        self.estado_atual = estado
        self._atualizar_cabecalho_e_badges()

        self.grupo_historico.set_description(
            "Sem registro na simulação" if estado.eh_simulado else ""
        )
        self._atualizar_resumo_historico()

        # Badges
        self.badge_origem.set_label(estado.origem_texto)
        _definir_classes_badge(
            self.badge_origem,
            "aster-pill-simulado" if estado.eh_simulado else "aster-pill-real",
        )

        if estado.desatualizado:
            self.badge_atualizacao.set_label(
                f"Desatualizado • Última leitura às {estado.horario_texto}"
            )
            _definir_classes_badge(self.badge_atualizacao, "aster-pill-error")
        else:
            self.badge_atualizacao.set_label(f"Atualizado às {estado.horario_texto}")
            _definir_classes_badge(self.badge_atualizacao, "aster-pill-muted")

        # Erro de coleta
        if estado.erro_coleta:
            self.rotulo_erro.set_label(estado.erro_coleta)
            self.caixa_erro.set_visible(True)
        else:
            self.caixa_erro.set_visible(False)

        # Sensores e ventoinhas
        self._atualizar_sensores(estado.sensores)
        self._atualizar_ventoinhas(estado.ventoinhas)

        # Perfis separados
        self._mostrar_resultado_perfil()
        perfis = estado.perfis
        if perfis.tem_conflito and perfis.conflito_texto:
            self.rotulo_conflito.set_label(perfis.conflito_texto)
            self.caixa_conflito.set_visible(True)
        else:
            self.caixa_conflito.set_visible(False)

        for nome, (indicador, chave) in self.indicadores_perfil.items():
            ativo = (
                perfis.acer_disponivel and not estado.eh_simulado
                and not estado.desatualizado
                and nome == perfis.acer_ativo
            )
            indicador.update_property(
                [Gtk.AccessibleProperty.LABEL],
                [f"{nome}, ativo" if ativo else f"{nome}, selecione para solicitar alteração"],
            )
            if ativo == indicador.has_css_class("active-profile"):
                continue
            if ativo:
                indicador.add_css_class("active-profile")
            else:
                indicador.remove_css_class("active-profile")
            indicador.get_child().get_first_child().queue_draw()
        self.fonte_acer.set_visible(perfis.acer_disponivel)
        self.fonte_sistema.set_visible(perfis.sistema_disponivel)
        self.valor_perfil_acer.set_label(perfis.acer_ativo)
        if perfis.acer_disponivel:
            self.linha_perfil_acer.set_subtitle("")
            self.fonte_acer.set_subtitle(
                f"Fonte: {perfis.acer_fonte} • Opções: {perfis.acer_opcoes_texto}"
            )
            self.valor_perfil_acer.remove_css_class("aster-metric-muted")
            self.valor_perfil_acer.add_css_class("aster-metric-value")
        else:
            self.linha_perfil_acer.set_subtitle(perfis.acer_motivo or "Perfil térmico indisponível")
            self.valor_perfil_acer.remove_css_class("aster-metric-value")
            self.valor_perfil_acer.add_css_class("aster-metric-muted")

        self.valor_perfil_sistema.set_label(perfis.sistema_ativo)
        if perfis.sistema_disponivel:
            self.linha_perfil_sistema.set_subtitle("")
            self.fonte_sistema.set_subtitle(
                f"Serviço: {perfis.sistema_servico} • Opções: {perfis.sistema_opcoes_texto}"
            )
            self.valor_perfil_sistema.remove_css_class("aster-metric-muted")
            self.valor_perfil_sistema.add_css_class("aster-metric-value")
        else:
            self.linha_perfil_sistema.set_subtitle(
                perfis.sistema_motivo or "Serviço de energia indisponível"
            )
            self.valor_perfil_sistema.remove_css_class("aster-metric-value")
            self.valor_perfil_sistema.add_css_class("aster-metric-muted")

        # Bateria
        bat = estado.bateria
        self.valor_bateria_carga.set_label(bat.resumo_carga)
        self.valor_resumo_bateria.set_label(bat.resumo_carga)
        self.linha_bateria_carga.set_subtitle("")
        self.valor_bateria_ac.set_label({
            "Conectado à tomada (AC)": "Conectada",
            "Operando na bateria": "Desconectada",
        }.get(bat.alimentacao_texto, bat.alimentacao_texto))
        self.valor_bateria_saude.set_label(bat.saude_texto)
        self.valor_bateria_potencia.set_label(bat.potencia_texto)
        self.valor_limite_carga.set_label(bat.limite_carga_texto.split(" / ")[0].split(" (somente")[0])

        # Recursos opcionais
        self.valor_rgb.set_label(estado.recursos_opcionais.rgb_texto.split(" / ")[0].split(" — ")[0])

        # Equipamento e avisos
        eq = estado.equipamento
        self.linha_modelo.set_subtitle(f"{eq.modelo_texto} • {eq.bios_kernel_texto}")
        self.valor_dgpu.set_label(eq.dgpu_texto.removesuffix(" (economia de energia)"))
        self.valor_dgpu.set_tooltip_text(eq.dgpu_texto)
        self.valor_driver.set_label(
            "Presente" if eq.driver_acer_texto.endswith("ativo") else "Ausente"
        )
        self.valor_secure_boot.set_label(
            eq.secure_boot_texto.removeprefix("Secure Boot ").capitalize()
        )
        self._atualizar_avisos(estado.avisos)
        self._atualizar_sensibilidade_controle()

    def _atualizar_sensores(self, sensores: tuple[ItemSensorUI, ...]) -> None:
        assert self.caixa_sensores is not None
        leituras = {sensor.chave: sensor for sensor in sensores}
        # Ausência em uma coleta não altera a composição nem preserva números antigos.
        nomes = {"cpu": "Processador", "sistema": "Sistema", "gpu": "GPU"}
        for chave in (*nomes, *leituras):
            if chave not in self._sensores_ui:
                self._criar_sensor(chave)

        for chave in self._sensores_ui:
            sensor = leituras.get(chave)
            anterior = self._ultimos_sensores.get(chave)
            if sensor is None:
                nome = anterior.rotulo if anterior else nomes.get(chave, chave)
                sensor = ItemSensorUI(
                    chave=chave, rotulo=nome, valor_texto="Indisponível",
                    detalhe="Sem leitura nesta coleta", badge_texto=None,
                    disponivel=False, nivel_alerta="indisponivel",
                    rotulo_acessivel=f"{nome}: sem leitura nesta coleta",
                )
            if sensor == anterior:
                continue
            self._ultimos_sensores[chave] = sensor
            cartao, grafico, valor, rotulo, detalhe = self._sensores_ui[sensor.chave]
            for widget in (cartao, grafico):
                widget.update_property([Gtk.AccessibleProperty.LABEL], [sensor.rotulo_acessivel])
            cartao.set_tooltip_text(sensor.detalhe)
            rotulo.set_label("GPU" if sensor.chave == "gpu" else sensor.rotulo)
            grafico.queue_draw()
            detalhe.set_visible(not sensor.disponivel)
            if sensor.disponivel:
                numero = GLib.markup_escape_text(sensor.valor_texto.removesuffix("°C").strip())
                classes = ["aster-metric-value", "aster-gauge-reading"]
                if len(numero) > 3:
                    classes.append("aster-gauge-decimal")
                valor.set_css_classes(classes)
                valor.set_markup(f'{numero}<span size="48%"> °C</span>')
            else:
                valor.set_css_classes(["aster-metric-muted"])
                valor.set_text(sensor.valor_texto)
                texto = sensor.detalhe
                if sensor.chave == "gpu":
                    texto = "GPU suspensa" if sensor.badge_texto == "Suspensa" else "Sem leitura nesta coleta"
                detalhe.set_label(texto)

    def _criar_sensor(self, chave: str) -> None:
        cartao = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True)
        cartao.set_size_request(140, -1)
        cartao.add_css_class("aster-metric-card")
        grafico = Gtk.DrawingArea(content_width=140, content_height=138, hexpand=True)
        grafico.add_css_class("aster-gauge")
        grafico.set_draw_func(self._desenhar_sensor, chave)
        valor = Gtk.Label(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, margin_top=20, wrap=True)
        overlay = Gtk.Overlay(child=grafico)
        overlay.add_overlay(valor)
        cartao.append(overlay)
        rotulo = Gtk.Label(wrap=True)
        rotulo.add_css_class("aster-metric-title")
        cartao.append(rotulo)
        detalhe = Gtk.Label(justify=Gtk.Justification.CENTER, max_width_chars=16, wrap=True)
        detalhe.add_css_class("caption")
        cartao.append(detalhe)
        self.caixa_sensores.append(cartao)
        self.cartoes_sensor.append(cartao)
        self._sensores_ui[chave] = cartao, grafico, valor, rotulo, detalhe

    def _desenhar_sensor(self, area, contexto, largura, altura, chave):
        sensor = self._ultimos_sensores[chave]
        self._desenhar_arco(area, contexto, largura, altura,
                            sensor.temperatura_c if sensor.disponivel else None)

    @staticmethod
    def _desenhar_nivel(area, cr, largura, altura, nivel):
        # Mesmos caminhos e viewBox 36 × 26 do SVG de perfis do HTML aprovado.
        cor = area.get_color()
        cr.scale(largura / 36, altura / 26)
        for indice in range(5):
            x = 1 + 7 * indice
            y = 20 - 4 * indice
            cr.set_source_rgba(cor.red, cor.green, cor.blue, 1 if indice < nivel else 0.22)
            cr.move_to(x, 24)
            cr.line_to(x, y)
            cr.line_to(x + 4, y - 3)
            cr.line_to(x + 4, 24)
            cr.close_path()
            cr.fill()

    @staticmethod
    def _desenhar_arco(area, contexto, largura: int, altura: int, temperatura: float | None = None) -> None:
        cx = largura / 2
        cy = min(80.0, altura * 0.58)
        # As pontas ficam 40° abaixo do eixo horizontal.
        limite_inferior = (altura - cy - 8) / math.sin(math.radians(40))
        raio = max(8.0, min(largura * 0.34, cy - 8, limite_inferior))
        inicio = math.radians(140)
        extensao = math.radians(260)
        contexto.set_line_width(8)
        contexto.set_line_cap(1)
        contexto.set_source_rgba(0.5, 0.5, 0.58, 0.28)
        contexto.arc(cx, cy, raio, inicio, inicio + extensao)
        contexto.stroke()
        if temperatura is None:
            return
        fracao = min(1.0, max(0.0, temperatura / 100.0))
        contexto.set_source_rgba(*_cor_heat(temperatura))
        contexto.arc(cx, cy, raio, inicio, inicio + extensao * fracao)
        contexto.stroke()
        fim = inicio + extensao * fracao
        contexto.arc(cx + raio * math.cos(fim), cy + raio * math.sin(fim), 5, 0, math.tau)
        contexto.fill()

    @staticmethod
    def _desenhar_amostra_legenda(_area, contexto, largura: int, altura: int, chave: str) -> None:
        tema_escuro = Adw.StyleManager.get_default().get_dark()
        cor = (
            (0.72, 0.62, 1.0, 1.0) if tema_escuro else (0.31, 0.21, 0.74, 1.0)
        ) if chave == "cpu" else (
            (0.89, 0.86, 1.0, 1.0) if tema_escuro else (0.44, 0.33, 0.60, 1.0)
        )
        contexto.set_source_rgba(*cor)
        contexto.set_line_width(2.5)
        contexto.set_dash([6.0, 4.0] if chave == "sistema" else [], 0)
        contexto.move_to(1, altura / 2)
        contexto.line_to(largura - 1, altura / 2)
        contexto.stroke()

    def _registrar_amostra_historico(self, snapshot) -> None:
        if snapshot.origem != "real":
            return
        try:
            coletado_em = datetime.fromisoformat(snapshot.coletado_em)
        except (TypeError, ValueError):
            return
        if coletado_em.tzinfo is None or coletado_em.utcoffset() is None:
            return
        instante = coletado_em.timestamp()
        agora = time.time()
        if instante > agora or agora - instante > MAX_IDADE_HISTORICO_SEGUNDOS:
            return
        valores: dict[str, float] = {}
        for sensor in snapshot.sensores:
            if (
                sensor.chave in {"cpu", "sistema"}
                and sensor.disponivel
                and sensor.temperatura_c is not None
                and math.isfinite(sensor.temperatura_c)
                and 0.0 < sensor.temperatura_c < 150.0
            ):
                valores[sensor.chave] = float(sensor.temperatura_c)
        if not valores:
            return
        if self._amostras_historico and instante <= self._amostras_historico[-1][0]:
            return
        self._amostras_historico.append((instante, valores))
        limite = agora - MAX_IDADE_HISTORICO_SEGUNDOS
        while self._amostras_historico and self._amostras_historico[0][0] < limite:
            self._amostras_historico.popleft()

    def _amostras_periodo(self) -> list[tuple[float, dict[str, float]]]:
        limite = time.time() - MAX_IDADE_HISTORICO_SEGUNDOS
        return [item for item in self._amostras_historico if item[0] >= limite]

    def _atualizar_resumo_historico(self) -> None:
        amostras = self._amostras_periodo()
        if self.resumo_historico is None:
            return
        if not amostras:
            self.resumo_historico.set_label(
                "Sem amostras neste período."
            )
        else:
            linhas = []
            for chave, rotulo in (("cpu", "Processador"), ("sistema", "Sistema")):
                serie = [(ts, valores[chave]) for ts, valores in amostras if chave in valores]
                if not serie:
                    continue
                minimo = min(valor for _, valor in serie)
                maximo = max(valor for _, valor in serie)
                ultimo_ts, ultimo = serie[-1]
                ultimas = "; ".join(
                    f"{datetime.fromtimestamp(ts).astimezone().strftime('%H:%M')} {valor:g} °C"
                    for ts, valor in serie[-5:]
                )
                linhas.append(
                    f"{rotulo}: faixa {minimo:g}–{maximo:g} °C; última {ultimo:g} °C às "
                    f"{datetime.fromtimestamp(ultimo_ts).astimezone().strftime('%H:%M:%S')}. "
                    f"Amostras recentes: {ultimas}."
                )
            self.resumo_historico.set_label("\n".join(linhas) or "Séries indisponíveis neste período.")
        if self.area_historico is not None:
            self.area_historico.update_property(
                [Gtk.AccessibleProperty.DESCRIPTION], [self.resumo_historico.get_label()]
            )
            self.area_historico.queue_draw()

    def _desenhar_historico(self, area, contexto, largura: int, altura: int, _dados=None) -> None:
        margem_esquerda, margem_direita = 42.0, 12.0
        margem_topo, margem_base = 12.0, 16.0
        x0, x1 = margem_esquerda, max(margem_esquerda + 1, largura - margem_direita)
        y0, y1 = margem_topo, max(margem_topo + 1, altura - margem_base)
        amostras = self._amostras_periodo()
        if not amostras:
            return
        valores = [v for _, registro in amostras for k, v in registro.items() if k in {"cpu", "sistema"}]
        if not valores:
            return
        menor, maior = min(valores), max(valores)
        margem = max(2.0, (maior - menor) * 0.15)
        menor, maior = menor - margem, maior + margem
        tema_escuro = Adw.StyleManager.get_default().get_dark()
        cor_grade = (0.78, 0.75, 0.88, 0.20) if tema_escuro else (0.22, 0.18, 0.35, 0.15)
        cor_eixo = (0.78, 0.75, 0.88, 0.82) if tema_escuro else (0.22, 0.18, 0.35, 0.82)
        contexto.select_font_face("Manrope", 0, 0)
        contexto.set_font_size(10)
        contexto.set_dash([3, 4])
        for i in range(4):
            y = y0 + (y1 - y0) * i / 3
            valor_eixo = maior - (maior - menor) * i / 3
            contexto.set_source_rgba(*cor_eixo)
            contexto.move_to(0, y + 3)
            contexto.show_text(f"{valor_eixo:.0f} °C")
            contexto.set_source_rgba(*cor_grade)
            contexto.set_line_width(1)
            contexto.move_to(x0, y)
            contexto.line_to(x1, y)
            contexto.stroke()
        fim = time.time()
        inicio = fim - MAX_IDADE_HISTORICO_SEGUNDOS
        largura_plot, altura_plot = x1 - x0, y1 - y0
        cores = {
            "cpu": (0.72, 0.62, 1.0, 1.0) if tema_escuro else (0.31, 0.21, 0.74, 1.0),
            "sistema": (0.89, 0.86, 1.0, 1.0) if tema_escuro else (0.44, 0.33, 0.60, 1.0),
        }
        for chave in ("cpu", "sistema"):
            segmentos: list[list[tuple[float, float]]] = []
            segmento: list[tuple[float, float]] = []
            for instante, registro in amostras:
                if chave not in registro:
                    if segmento:
                        segmentos.append(segmento)
                        segmento = []
                    continue
                x = x0 + max(0.0, min(1.0, (instante - inicio) / max(1.0, fim - inicio))) * largura_plot
                y = y0 + (maior - registro[chave]) / max(1e-6, maior - menor) * altura_plot
                segmento.append((x, y))
            if segmento:
                segmentos.append(segmento)

            for pontos in segmentos:
                contexto.new_path()
                if len(pontos) == 1:
                    contexto.set_source_rgba(*cores[chave])
                    contexto.arc(pontos[0][0], pontos[0][1], 3.5, 0, math.tau)
                    contexto.fill()
                    continue

                def curva_suave() -> None:
                    contexto.move_to(*pontos[0])
                    for anterior, atual in zip(pontos, pontos[1:]):
                        dx = atual[0] - anterior[0]
                        contexto.curve_to(
                            anterior[0] + dx / 3, anterior[1],
                            atual[0] - dx / 3, atual[1],
                            atual[0], atual[1],
                        )

                if chave == "cpu":
                    curva_suave()
                    contexto.line_to(pontos[-1][0], y1)
                    contexto.line_to(pontos[0][0], y1)
                    contexto.close_path()
                    contexto.set_source_rgba(*cores[chave][:3], 0.16)
                    contexto.fill()

                contexto.new_path()
                curva_suave()
                contexto.set_source_rgba(*cores[chave])
                contexto.set_line_width(2.5)
                contexto.set_line_cap(1)
                contexto.set_line_join(1)
                contexto.set_dash([6.0, 4.0] if chave == "sistema" else [], 0)
                contexto.stroke()
            if segmentos and segmentos[-1]:
                px, py = segmentos[-1][-1]
                contexto.set_dash([], 0)
                contexto.set_source_rgba(*cores[chave])
                contexto.arc(px, py, 4, 0, math.tau)
                contexto.fill()

    def _atualizar_ventoinhas(self, ventoinhas: tuple[ItemVentoinhaUI, ...]) -> None:
        # Manter o foco e o arraste do slider durante a atualização dos RPM.
        leituras = {item.chave: item for item in ventoinhas}
        for chave, (_, linha, rpm) in self.canais.items():
            item = leituras.get(chave)
            if chave in self._ultimas_ventoinhas and self._ultimas_ventoinhas[chave] == item:
                continue
            self._ultimas_ventoinhas[chave] = item
            nome = f"Ventoinha {chave.upper()}"
            linha.set_title(chave.upper())
            detalhe = item.detalhe if item else "Canal não reportado"
            automatico = (
                item and item.disponivel and not item.parada_valida
                and item.modo_texto == ROTULOS_MODO_VENTOINHA["auto"]
            )
            linha.set_subtitle("" if automatico else detalhe)
            linha.set_tooltip_text(detalhe)
            linha.update_property(
                [Gtk.AccessibleProperty.LABEL],
                [item.rotulo_acessivel if item else f"{nome}: rotação indisponível"],
            )
            if item and item.disponivel:
                numero = GLib.markup_escape_text(item.rpm_texto.lower().removesuffix("rpm").strip())
                rpm.set_markup(f'{numero}<span size="55%"> RPM</span>')
            else:
                rpm.set_label(item.rpm_texto if item else "—")
            rpm.set_css_classes([
                "aster-metric-value" if item and item.disponivel else "aster-metric-muted"
            ])

    @staticmethod
    def _desenhar_rotor(_area, contexto, largura: int, altura: int, _dados=None) -> None:
        cx, cy = largura / 2, altura / 2
        cor = (
            (0.76, 0.71, 1.0, 1.0)
            if Adw.StyleManager.get_default().get_dark()
            else (0.31, 0.21, 0.74, 1.0)
        )
        contexto.set_source_rgba(*cor)
        # Rotor do HTML Aster, viewBox 100 × 100 e nove pás de 40°.
        contexto.save()
        contexto.translate(cx, cy)
        escala = min(largura, altura) / 100
        contexto.scale(escala, escala)
        for _ in range(9):
            contexto.move_to(-6, -14)
            # Curvas quadráticas do SVG convertidas para Bézier cúbicas.
            contexto.curve_to(-16, -70 / 3, -16, -101 / 3, -6, -45)
            contexto.curve_to(2, -47, 10, -46, 18, -42)
            contexto.curve_to(16 / 3, -112 / 3, 2 / 3, -85 / 3, 4, -15)
            contexto.close_path()
            contexto.fill()
            contexto.rotate(math.tau / 9)
        contexto.arc(0, 0, 11, 0, math.tau)
        contexto.fill()
        contexto.restore()

    def _atualizar_avisos(self, avisos: tuple[str, ...]) -> None:
        while len(self._linhas_avisos) > len(avisos):
            self.detalhes_leitura.remove(self._linhas_avisos.pop())
        for indice, aviso in enumerate(avisos):
            if indice == len(self._linhas_avisos):
                linha = _criar_linha_informativa("Aviso da coleta")
                self.detalhes_leitura.add(linha)
                self._linhas_avisos.append(linha)
            self._linhas_avisos[indice].set_subtitle(aviso)

    def _ao_temporizador(self) -> bool:
        self.atualizar_agora()
        return GLib.SOURCE_CONTINUE

    def _cancelar_temporizador(self) -> None:
        if self._timer_id is not None:
            GLib.source_remove(self._timer_id)
            self._timer_id = None

    def _cancelar_timer_validade(self) -> None:
        if self._timer_validade_id is not None:
            GLib.source_remove(self._timer_validade_id)
            self._timer_validade_id = None

    def _ao_fechar(self, *_args) -> bool:
        self._encerrando = True
        if self._cancelamento_inicio_servico is not None:
            self._cancelamento_inicio_servico.cancel()
            self._cancelamento_inicio_servico = None
        self._cancelar_temporizador()
        self._cancelar_timer_validade()
        self._cancelar_espera_socket()
        return False

    def _ao_destruir(self, *_args) -> None:
        self._encerrando = True
        if self._cancelamento_inicio_servico is not None:
            self._cancelamento_inicio_servico.cancel()
            self._cancelamento_inicio_servico = None
        self._cancelar_temporizador()
        self._cancelar_timer_validade()
        self._cancelar_espera_socket()
        aplicacao = self.get_application()
        if getattr(aplicacao, "janela", None) is self:
            aplicacao.janela = None

    def _abrir_sobre(self) -> None:
        if hasattr(Adw, "AboutDialog"):
            dialogo = Adw.AboutDialog(
                application_name="Aster",
                version=__version__,
                comments=(
                    "Monitoramento térmico e controle seguro de ventoinhas "
                    "para Acer Nitro AN515-58 no Bluefin LTS."
                ),
                license_type=Gtk.License.MIT_X11,
                website="https://github.com/Mateus-Nepomuceno/aster",
            )
            dialogo.present(self)
        else:
            dialogo = Adw.AboutWindow(
                transient_for=self,
                application_name="Aster",
                version=__version__,
                comments=(
                    "Monitoramento térmico e controle seguro de ventoinhas "
                    "para Acer Nitro AN515-58 no Bluefin LTS."
                ),
                license_type=Gtk.License.MIT_X11,
                website="https://github.com/Mateus-Nepomuceno/aster",
            )
            dialogo.present()
