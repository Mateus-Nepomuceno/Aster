"""Janela principal do Nitrofin em GTK 4 e libadwaita (monitoramento e controle seguro)."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk

from nitrofin import __version__
from nitrofin.contrato import ProvedorLeitura
from nitrofin.controle_contrato import (
    CURVAS_PADRAO,
    ROTULOS_MODO_CONTROLE,
    ROTULOS_PRESET_CURVA,
    AcessoNegadoControle,
    ProtocoloClienteControle,
)
from nitrofin.ui.modelo import (
    EstadoPainel,
    ItemSensorUI,
    ItemVentoinhaUI,
    construir_estado_painel,
    marcar_erro_coleta,
)
from nitrofin.ui.modelo_controle import (
    EstadoControleUI,
    construir_estado_controle,
    construir_estado_controle_sem_servico,
    marcar_erro_controle,
)


def _criar_badge(texto: str, classes: tuple[str, ...]) -> Gtk.Label:
    label = Gtk.Label(label=texto)
    label.set_wrap(True)
    label.set_xalign(0.0)
    label.add_css_class("nitrofin-pill")
    for cls in classes:
        label.add_css_class(cls)
    return label


def _definir_classes_badge(label: Gtk.Label, classe_ativa: str) -> None:
    todas = (
        "nitrofin-pill-real",
        "nitrofin-pill-simulado",
        "nitrofin-pill-readonly",
        "nitrofin-pill-muted",
        "nitrofin-pill-warning",
        "nitrofin-pill-error",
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


class JanelaNitrofin(Adw.ApplicationWindow):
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
        self._cancelamento_inicio_servico = None
        self._limite_espera_socket_us: int | None = None
        self._linhas_sensores: list[Adw.ActionRow] = []
        self._linhas_ventoinhas: list[Adw.ActionRow] = []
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
        self.botoes_modo: dict[str, Gtk.ToggleButton] = {}
        self.painel_manual: Gtk.Box | None = None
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

        self.set_title("Nitrofin")
        self.set_default_size(680, 780)
        self.set_size_request(340, 420)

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

    def _construir_interface(self) -> None:
        toolbar_view = Adw.ToolbarView()

        header = Adw.HeaderBar()
        self.titulo_janela = Adw.WindowTitle(
            title="Nitrofin",
            subtitle="Monitoramento térmico • Somente leitura",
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
        self.botao_sobre.set_tooltip_text("Sobre o Nitrofin")
        self.botao_sobre.update_property(
            [Gtk.AccessibleProperty.LABEL],
            ["Sobre o Nitrofin"],
        )
        self.botao_sobre.connect("clicked", lambda *_: self._abrir_sobre())
        header.pack_end(self.botao_sobre)

        toolbar_view.add_top_bar(header)

        self.banner = Adw.Banner(title="")
        self.banner.set_revealed(False)
        self.banner.connect("button-clicked", lambda *_: self.atualizar_agora())
        toolbar_view.add_top_bar(self.banner)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_vexpand(True)

        clamp = Adw.Clamp()
        clamp.set_maximum_size(820)
        clamp.set_tightening_threshold(520)

        conteudo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        conteudo.set_margin_top(18)
        conteudo.set_margin_bottom(24)
        conteudo.set_margin_start(16)
        conteudo.set_margin_end(16)

        # Faixa de badges de estado (origem, modo e horário)
        if hasattr(Adw, "WrapBox"):
            faixa_badges = Adw.WrapBox()
            faixa_badges.set_child_spacing(8)
            faixa_badges.set_line_spacing(8)
            adicionar_badge = faixa_badges.append
        else:
            faixa_badges = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            adicionar_badge = faixa_badges.append
        faixa_badges.add_css_class("nitrofin-status-bar")

        self.badge_origem = _criar_badge("Carregando…", ("nitrofin-pill-muted",))
        self.badge_modo = _criar_badge(
            "Somente leitura • Controle automático do firmware",
            ("nitrofin-pill-readonly",),
        )
        self.badge_atualizacao = _criar_badge("Atualizando…", ("nitrofin-pill-muted",))
        adicionar_badge(self.badge_origem)
        adicionar_badge(self.badge_modo)
        adicionar_badge(self.badge_atualizacao)
        conteudo.append(faixa_badges)

        # Callout de erro de coleta (visível apenas em falha)
        self.caixa_erro, self.rotulo_erro = self._criar_callout(
            icone="dialog-error-symbolic",
            titulo="Falha na atualização das leituras",
            classe="nitrofin-callout-error",
        )
        self.caixa_erro.set_visible(False)
        conteudo.append(self.caixa_erro)

        # Grupo: Temperaturas
        self.grupo_sensores = Adw.PreferencesGroup(
            title="Temperaturas",
            description="Sensores térmicos em °C sem acordar a GPU dedicada suspensa",
        )
        conteudo.append(self.grupo_sensores)

        # Grupo: Ventoinhas
        self.grupo_ventoinhas = Adw.PreferencesGroup(
            title="Ventoinhas",
            description="Rotações em RPM e modo gerenciado pelo firmware",
        )
        conteudo.append(self.grupo_ventoinhas)

        # Grupo: Controle de ventoinhas (Ciclo 2 — via ProtocoloClienteControle)
        self.grupo_controle = Adw.PreferencesGroup(
            title="Controle de ventoinhas",
            description=(
                "Ajustes enviados exclusivamente pelo serviço nitrofind com piso térmico de segurança"
                if self.cliente_controle is not None
                else "Serviço nitrofind inativo — painel operando somente em modo de monitoramento"
            ),
        )
        self._construir_secao_controle()
        conteudo.append(self.grupo_controle)

        # Grupo: Perfis (Acer separado de Energia do sistema)
        self.grupo_perfis = Adw.PreferencesGroup(
            title="Perfis de desempenho",
            description="Perfil térmico Acer exibido separadamente da energia do sistema (TuneD/GNOME)",
        )
        self.caixa_conflito, self.rotulo_conflito = self._criar_callout(
            icone="dialog-warning-symbolic",
            titulo="Divergência entre perfil térmico Acer e energia do sistema",
            classe="nitrofin-callout-warning",
        )
        self.caixa_conflito.set_visible(False)
        self.caixa_conflito.set_margin_bottom(10)
        self.grupo_perfis.add(self.caixa_conflito)

        self.linha_perfil_acer = _criar_linha_informativa("Perfil térmico (Acer)")
        self.valor_perfil_acer = Gtk.Label()
        self.valor_perfil_acer.add_css_class("nitrofin-metric-value")
        self.linha_perfil_acer.add_suffix(self.valor_perfil_acer)
        self.grupo_perfis.add(self.linha_perfil_acer)

        self.linha_perfil_sistema = _criar_linha_informativa("Energia do sistema (TuneD/GNOME)")
        self.valor_perfil_sistema = Gtk.Label()
        self.valor_perfil_sistema.add_css_class("nitrofin-metric-value")
        self.linha_perfil_sistema.add_suffix(self.valor_perfil_sistema)
        self.grupo_perfis.add(self.linha_perfil_sistema)
        conteudo.append(self.grupo_perfis)

        # Grupo: Bateria e energia
        self.grupo_bateria = Adw.PreferencesGroup(
            title="Bateria e energia",
            description="Estado atual da bateria e da fonte de alimentação",
        )
        self.linha_bateria_carga = _criar_linha_informativa("Carga e status")
        self.valor_bateria_carga = Gtk.Label()
        self.valor_bateria_carga.add_css_class("nitrofin-metric-value")
        self.linha_bateria_carga.add_suffix(self.valor_bateria_carga)
        self.grupo_bateria.add(self.linha_bateria_carga)

        self.linha_bateria_ac = _criar_linha_informativa("Alimentação")
        self.valor_bateria_ac = Gtk.Label()
        self.valor_bateria_ac.add_css_class("nitrofin-metric-muted")
        self.linha_bateria_ac.add_suffix(self.valor_bateria_ac)
        self.grupo_bateria.add(self.linha_bateria_ac)

        self.linha_bateria_saude = _criar_linha_informativa("Saúde e potência")
        self.valor_bateria_saude = Gtk.Label()
        self.valor_bateria_saude.add_css_class("nitrofin-metric-muted")
        self.linha_bateria_saude.add_suffix(self.valor_bateria_saude)
        self.grupo_bateria.add(self.linha_bateria_saude)
        conteudo.append(self.grupo_bateria)

        # Grupo: Recursos opcionais (informativo, sem controles de escrita)
        self.grupo_opcionais = Adw.PreferencesGroup(
            title="Recursos opcionais",
            description="Apenas informativo — nenhum controle físico de RGB ou limite de carga está ativo",
        )
        self.linha_rgb = _criar_linha_informativa("Teclado RGB de 4 zonas")
        self.grupo_opcionais.add(self.linha_rgb)

        self.linha_limite_carga = _criar_linha_informativa("Limite de carga da bateria")
        self.grupo_opcionais.add(self.linha_limite_carga)
        conteudo.append(self.grupo_opcionais)

        # Grupo: Equipamento e origem dos dados
        self.grupo_equipamento = Adw.PreferencesGroup(
            title="Equipamento e origem dos dados",
            description="Identificação não sensível do ambiente e avisos da coleta",
        )
        self.linha_modelo = _criar_linha_informativa("Equipamento")
        self.grupo_equipamento.add(self.linha_modelo)

        self.linha_driver = _criar_linha_informativa("Driver e segurança")
        self.grupo_equipamento.add(self.linha_driver)

        self.linha_dgpu = _criar_linha_informativa("GPU dedicada")
        self.grupo_equipamento.add(self.linha_dgpu)
        conteudo.append(self.grupo_equipamento)

        clamp.set_child(conteudo)
        scrolled.set_child(clamp)
        toolbar_view.set_content(scrolled)
        self.set_content(toolbar_view)

    def _construir_secao_controle(self) -> None:
        if self.cliente_controle is None:
            self.linha_controle_inativo = _criar_linha_informativa(
                (
                    "Serviço nitrofind aguardando inicialização"
                    if self.iniciar_servico_ao_abrir
                    else "Serviço nitrofind inativo"
                ),
                (
                    "O controle será habilitado após a autorização do sistema e a confirmação do serviço."
                    if self.iniciar_servico_ao_abrir
                    else "Operando em modo somente leitura. Nenhuma alteração de ventoinhas está habilitada."
                ),
            )
            self.spinner_inicio_servico = Gtk.Spinner()
            self.spinner_inicio_servico.set_visible(False)
            self.linha_controle_inativo.add_suffix(self.spinner_inicio_servico)
            self.botao_tentar_iniciar = Gtk.Button(label="Tentar novamente")
            self.botao_tentar_iniciar.set_visible(False)
            self.botao_tentar_iniciar.set_sensitive(self.iniciar_servico_ao_abrir)
            self.botao_tentar_iniciar.connect("clicked", lambda *_: self._solicitar_inicio_servico())
            self.linha_controle_inativo.add_suffix(self.botao_tentar_iniciar)
            self.grupo_controle.add(self.linha_controle_inativo)
            return

        painel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        painel.add_css_class("nitrofin-control-panel")

        # Cabeçalho do controle: badges de origem/status + botão Restaurar automático
        topo = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        topo.set_valign(Gtk.Align.CENTER)

        badges_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        badges_box.set_hexpand(True)
        self.badge_origem_controle = _criar_badge("Controle", ("nitrofin-pill-muted",))
        self.badge_status_controle = _criar_badge("Verificando serviço…", ("nitrofin-pill-muted",))
        badges_box.append(self.badge_origem_controle)
        badges_box.append(self.badge_status_controle)
        topo.append(badges_box)

        self.botao_restaurar_auto = Gtk.Button(label="Restaurar automático")
        self.botao_restaurar_auto.set_tooltip_text(
            "Devolve imediatamente o controle das ventoinhas ao firmware automático"
        )
        self.botao_restaurar_auto.update_property(
            [Gtk.AccessibleProperty.LABEL],
            ["Restaurar controle automático do firmware"],
        )
        self.botao_restaurar_auto.connect("clicked", lambda *_: self.restaurar_automatico())
        topo.append(self.botao_restaurar_auto)
        painel.append(topo)

        # Callouts específicos do controle (emergência, piso térmico e erro)
        self.caixa_emergencia, self.rotulo_emergencia = self._criar_callout(
            icone="dialog-error-symbolic",
            titulo="Emergência térmica ativa",
            classe="nitrofin-callout-error",
        )
        self.caixa_emergencia.set_visible(False)
        painel.append(self.caixa_emergencia)

        self.caixa_piso, self.rotulo_piso = self._criar_callout(
            icone="dialog-warning-symbolic",
            titulo="Piso térmico de segurança aplicado",
            classe="nitrofin-callout-warning",
        )
        self.caixa_piso.set_visible(False)
        painel.append(self.caixa_piso)

        self.caixa_erro_controle, self.rotulo_erro_controle = self._criar_callout(
            icone="dialog-error-symbolic",
            titulo="Controle indisponível ou recusado",
            classe="nitrofin-callout-error",
        )
        self.caixa_erro_controle.set_visible(False)
        painel.append(self.caixa_erro_controle)

        # Seletor dos 4 modos (Automático, Máximo, Manual, Curva térmica)
        rotulo_modos = Gtk.Label(label="Modo de controle")
        rotulo_modos.set_xalign(0.0)
        rotulo_modos.add_css_class("heading")
        painel.append(rotulo_modos)

        caixa_modos = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        caixa_modos.add_css_class("linked")
        caixa_modos.set_homogeneous(True)

        grupo_toggle: Gtk.ToggleButton | None = None
        for chave_modo, rotulo in (
            ("auto", "Automático"),
            ("max", "Máximo (100%)"),
            ("manual", "Manual"),
            ("curva", "Curva térmica"),
        ):
            botao = Gtk.ToggleButton(label=rotulo)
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
        painel.append(caixa_modos)

        # Painel do modo Manual (sliders + botão explícito Aplicar velocidades)
        self.painel_manual = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.painel_manual.set_visible(False)

        self.slider_cpu, self.label_cpu_pct = self._criar_linha_slider(
            "Ventoinha CPU",
            "Velocidade manual da ventoinha da CPU em porcentagem",
            50,
            self.painel_manual,
        )
        self.slider_gpu, self.label_gpu_pct = self._criar_linha_slider(
            "Ventoinha GPU",
            "Velocidade manual da ventoinha da GPU em porcentagem",
            50,
            self.painel_manual,
        )

        acoes_manual = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        acoes_manual.add_css_class("nitrofin-control-actions")
        acoes_manual.set_halign(Gtk.Align.END)

        self.botao_aplicar_manual = Gtk.Button(label="Aplicar velocidades")
        self.botao_aplicar_manual.add_css_class("suggested-action")
        self.botao_aplicar_manual.update_property(
            [Gtk.AccessibleProperty.LABEL],
            ["Aplicar velocidades manuais de CPU e GPU"],
        )
        self.botao_aplicar_manual.connect("clicked", lambda *_: self.aplicar_velocidades_manuais())
        acoes_manual.append(self.botao_aplicar_manual)
        self.painel_manual.append(acoes_manual)
        painel.append(self.painel_manual)

        # Painel do modo Curva térmica (Silencioso, Equilibrado, Desempenho)
        self.painel_curva = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.painel_curva.set_visible(False)

        rotulo_curva = Gtk.Label(label="Preset de curva térmica (com histerese e piso térmico)")
        rotulo_curva.set_xalign(0.0)
        rotulo_curva.add_css_class("caption")
        self.painel_curva.append(rotulo_curva)

        caixa_curvas = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        caixa_curvas.add_css_class("linked")
        caixa_curvas.set_homogeneous(True)

        grupo_curva: Gtk.ToggleButton | None = None
        for preset in CURVAS_PADRAO:
            rotulo_preset = ROTULOS_PRESET_CURVA.get(preset, preset)
            btn_curva = Gtk.ToggleButton(label=rotulo_preset)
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
            "Estado confirmado do controlador",
            "Aguardando resposta do serviço nitrofind…",
        )
        self.grupo_controle.add(self.linha_evento_controle)

    def _criar_linha_slider(
        self,
        titulo: str,
        rotulo_acessivel: str,
        valor_inicial: int,
        container: Gtk.Box,
    ) -> tuple[Gtk.Scale, Gtk.Label]:
        linha = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        linha.set_valign(Gtk.Align.CENTER)

        lbl_nome = Gtk.Label(label=titulo)
        lbl_nome.set_xalign(0.0)
        lbl_nome.set_width_chars(14)
        linha.append(lbl_nome)

        slider = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 5)
        slider.set_digits(0)
        slider.set_draw_value(False)
        slider.set_hexpand(True)
        slider.set_value(valor_inicial)
        slider.update_property([Gtk.AccessibleProperty.LABEL], [rotulo_acessivel])
        linha.append(slider)

        lbl_valor = Gtk.Label(label=f"{valor_inicial}%")
        lbl_valor.set_xalign(1.0)
        lbl_valor.add_css_class("nitrofin-slider-value")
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
        caixa.add_css_class("nitrofin-callout")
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
        lbl_titulo.add_css_class("nitrofin-callout-title")
        textos.append(lbl_titulo)

        lbl_corpo = Gtk.Label(label="")
        lbl_corpo.set_xalign(0.0)
        lbl_corpo.set_wrap(True)
        textos.append(lbl_corpo)

        caixa.append(textos)
        return caixa, lbl_corpo

    def iniciar_controle_ao_abrir(self) -> None:
        """Solicita uma única inicialização interativa ao abrir a janela normal."""
        self._solicitar_inicio_servico()

    def _solicitar_inicio_servico(self) -> None:
        if (
            not self.iniciar_servico_ao_abrir
            or self._encerrando
            or self.cliente_controle is not None
            or self._inicio_servico_pendente
        ):
            return
        try:
            from nitrofin.controle import ClienteControleSocket

            cliente_existente = ClienteControleSocket(timeout=0.25)
            if cliente_existente.disponivel():
                try:
                    estado_existente = cliente_existente.obter_status()
                except AcessoNegadoControle:
                    self._falha_acesso_socket()
                    return
                else:
                    if estado_existente.servico_ativo:
                        self._ativar_cliente_controle(cliente_existente)
                        return
        except Exception:
            pass

        self._inicio_servico_pendente = True
        if self.linha_controle_inativo is not None:
            self.linha_controle_inativo.set_title("Aguardando autorização do sistema")
            self.linha_controle_inativo.set_subtitle(
                "O Nitrofin solicitará permissão para iniciar o serviço. Ao iniciar, ele devolve "
                "as ventoinhas ao automático do firmware e continua ativo mesmo após fechar a janela. "
                "Não será habilitado no boot."
            )
        if self.botao_tentar_iniciar is not None:
            self.botao_tentar_iniciar.set_sensitive(False)
            self.botao_tentar_iniciar.set_visible(False)
        if self.spinner_inicio_servico is not None:
            self.spinner_inicio_servico.set_visible(True)
            self.spinner_inicio_servico.start()

        try:
            from nitrofin.ui.servico_systemd import solicitar_inicio_nitrofind

            self._cancelamento_inicio_servico = solicitar_inicio_nitrofind(
                self._ao_resultado_inicio_servico
            )
        except Exception:
            self._falha_inicio_servico(
                "Não foi possível solicitar a autorização do sistema. O painel continua somente leitura."
            )

    def _ao_resultado_inicio_servico(self, sucesso: bool, mensagem: str | None) -> None:
        self._cancelamento_inicio_servico = None
        if self._encerrando:
            return
        if not sucesso:
            self._falha_inicio_servico(mensagem or "Não foi possível iniciar o serviço nitrofind.")
            return
        self._limite_espera_socket_us = GLib.get_monotonic_time() + 15_000_000
        self._timer_socket_id = GLib.timeout_add(300, self._verificar_socket_servico)

    def _verificar_socket_servico(self) -> bool:
        """Aguarda o socket e um status ativo após a conclusão do job do systemd."""
        try:
            from nitrofin.controle import ClienteControleSocket

            cliente = ClienteControleSocket(timeout=0.25)
            if cliente.disponivel():
                try:
                    estado = cliente.obter_status()
                except AcessoNegadoControle:
                    self._timer_socket_id = None
                    self._limite_espera_socket_us = None
                    self._falha_acesso_socket()
                    return False
                except Exception:
                    # A confirmação ainda não chegou; mantém o estado pendente.
                    pass
                else:
                    if estado.servico_ativo:
                        self._timer_socket_id = None
                        self._limite_espera_socket_us = None
                        self._ativar_cliente_controle(cliente)
                        return False
        except Exception:
            pass

        limite = self._limite_espera_socket_us
        if limite is not None and GLib.get_monotonic_time() >= limite:
            self._timer_socket_id = None
            self._limite_espera_socket_us = None
            self._falha_inicio_servico(
                "O systemd iniciou a solicitação, mas o socket do serviço não respondeu. "
                "O painel continua somente leitura."
            )
            return False
        return True

    def _ativar_cliente_controle(self, cliente: ProtocoloClienteControle) -> None:
        self._cancelar_espera_socket()
        self._inicio_servico_pendente = False
        if self.spinner_inicio_servico is not None:
            self.spinner_inicio_servico.stop()
        if self.linha_controle_inativo is not None:
            self.grupo_controle.remove(self.linha_controle_inativo)
            self.linha_controle_inativo = None
        self.botao_tentar_iniciar = None
        self.spinner_inicio_servico = None
        self.cliente_controle = cliente
        self.grupo_controle.set_description(
            "Controle enviado pelo serviço nitrofind com piso térmico de segurança"
        )
        self._construir_secao_controle()
        self.atualizar_status_controle()

    def _falha_inicio_servico(self, mensagem: str) -> None:
        if self._encerrando:
            return
        self._cancelar_espera_socket()
        self._inicio_servico_pendente = False
        if self.spinner_inicio_servico is not None:
            self.spinner_inicio_servico.stop()
            self.spinner_inicio_servico.set_visible(False)
        if self.linha_controle_inativo is not None:
            self.linha_controle_inativo.set_title("Serviço nitrofind indisponível")
            self.linha_controle_inativo.set_subtitle(mensagem)
        if self.botao_tentar_iniciar is not None:
            self.botao_tentar_iniciar.set_sensitive(True)
            self.botao_tentar_iniciar.set_visible(True)

    def _falha_acesso_socket(self) -> None:
        """Mantém o painel somente leitura se não foi possível confirmar o status."""
        self._cancelar_espera_socket()
        self._inicio_servico_pendente = False
        if self.spinner_inicio_servico is not None:
            self.spinner_inicio_servico.stop()
            self.spinner_inicio_servico.set_visible(False)
        if self.linha_controle_inativo is not None:
            self.linha_controle_inativo.set_title("Serviço ativo, mas sem permissão de leitura")
            self.linha_controle_inativo.set_subtitle(
                "O Nitrofin não conseguiu confirmar o status do serviço. Os controles permanecem "
                "desabilitados até que a permissão do socket seja corrigida."
            )
        if self.botao_tentar_iniciar is not None:
            self.botao_tentar_iniciar.set_sensitive(True)
            self.botao_tentar_iniciar.set_visible(True)

    def _cancelar_espera_socket(self) -> None:
        if self._timer_socket_id is not None:
            GLib.source_remove(self._timer_socket_id)
            self._timer_socket_id = None
        self._limite_espera_socket_us = None

    def atualizar_agora(self) -> EstadoPainel:
        """Coleta um novo snapshot do provedor e atualiza telemetria e controle."""
        try:
            snapshot = self.provedor.coletar_snapshot()
            novo_estado = construir_estado_painel(snapshot)
        except Exception as exc:
            novo_estado = marcar_erro_coleta(self.estado_atual, exc)

        self.aplicar_estado(novo_estado)
        if self.cliente_controle is not None:
            self.atualizar_status_controle()
        return novo_estado

    def atualizar_status_controle(self) -> EstadoControleUI:
        """Consulta o status do serviço de controle sem enviar comandos de escrita."""
        if self.cliente_controle is None:
            estado_ctrl = construir_estado_controle_sem_servico()
            self.aplicar_estado_controle(estado_ctrl)
            return estado_ctrl

        try:
            bruto = self.cliente_controle.obter_status()
            estado_ctrl = construir_estado_controle(bruto)
        except Exception as exc:
            eh_simulado = getattr(self.cliente_controle, "cenario", None) is not None
            estado_ctrl = marcar_erro_controle(
                self.estado_controle_atual if self.estado_controle_atual.cliente_configurado else None,
                exc,
                eh_simulado=eh_simulado,
            )

        self.aplicar_estado_controle(estado_ctrl)
        return estado_ctrl

    def _executar_acao_controle(self, acao) -> EstadoControleUI:
        if self.cliente_controle is None:
            return self.estado_controle_atual
        try:
            bruto = acao()
            estado_ctrl = construir_estado_controle(bruto)
        except Exception as exc:
            eh_simulado = getattr(self.cliente_controle, "cenario", None) is not None
            estado_ctrl = marcar_erro_controle(
                self.estado_controle_atual if self.estado_controle_atual.cliente_configurado else None,
                exc,
                eh_simulado=eh_simulado,
            )
        self.aplicar_estado_controle(estado_ctrl)
        return estado_ctrl

    def definir_modo_automatico(self) -> EstadoControleUI:
        return self._executar_acao_controle(lambda: self.cliente_controle.definir_automatico())

    def definir_modo_maximo(self) -> EstadoControleUI:
        return self._executar_acao_controle(lambda: self.cliente_controle.definir_maximo())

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
        return self._executar_acao_controle(
            lambda: self.cliente_controle.definir_manual(cpu_final, gpu_final)
        )

    def definir_curva(self, preset: str) -> EstadoControleUI:
        return self._executar_acao_controle(lambda: self.cliente_controle.definir_curva(preset))

    def restaurar_automatico(self) -> EstadoControleUI:
        return self._executar_acao_controle(lambda: self.cliente_controle.restaurar_automatico())

    def _ao_alternar_modo(self, botao: Gtk.ToggleButton, chave_modo: str) -> None:
        if self._sincronizando_controles or not botao.get_active():
            return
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
        self.definir_curva(preset)

    def aplicar_estado_controle(self, estado: EstadoControleUI) -> None:
        """Reflete um EstadoControleUI imutável nos widgets de controle."""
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
            "nitrofin-pill-simulado" if estado.eh_simulado else "nitrofin-pill-real",
        )

        self.badge_status_controle.set_label(estado.status_servico_texto)
        if estado.emergencia_termica or estado.acesso_negado or not estado.servico_ativo:
            _definir_classes_badge(
                self.badge_status_controle,
                "nitrofin-pill-error" if (estado.emergencia_termica or estado.acesso_negado) else "nitrofin-pill-warning",
            )
        else:
            _definir_classes_badge(self.badge_status_controle, "nitrofin-pill-readonly")

        # Sensibilidade dos controles: desabilitados quando serviço inativo ou acesso negado
        habilitado = estado.controles_habilitados
        for botao in self.botoes_modo.values():
            botao.set_sensitive(habilitado)
        for botao in self.botoes_curva.values():
            botao.set_sensitive(habilitado)
        self.slider_cpu.set_sensitive(habilitado)
        self.slider_gpu.set_sensitive(habilitado)
        self.botao_aplicar_manual.set_sensitive(habilitado)
        self.botao_restaurar_auto.set_sensitive(habilitado)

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
        self._sincronizando_controles = True
        try:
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

    def _atualizar_cabecalho_e_badges(self) -> None:
        estado = self.estado_atual
        if estado is None:
            return
        ctrl = self.estado_controle_atual

        subtitulo_origem = "Dados simulados" if estado.eh_simulado else "Leitura real"
        if ctrl.cliente_configurado and ctrl.servico_ativo:
            sufixo_modo = (
                f"Controle simulado ({ctrl.modo_texto})"
                if ctrl.eh_simulado
                else f"Controle ativo ({ctrl.modo_texto})"
            )
        else:
            sufixo_modo = "Somente leitura"
        self.titulo_janela.set_subtitle(f"{subtitulo_origem} • {sufixo_modo}")

        # Banner superior prioriza erro de coleta, depois emergência térmica, depois modo simulado
        if estado.desatualizado:
            self.banner.set_title(estado.banner_titulo)
            self.banner.set_button_label("Tentar novamente")
            self.banner.set_revealed(True)
        elif ctrl.emergencia_termica:
            self.banner.set_title(
                "Emergência térmica ativa — ventoinhas em 100% pelo serviço de proteção."
            )
            self.banner.set_button_label("")
            self.banner.set_revealed(True)
        elif estado.eh_simulado or (ctrl.cliente_configurado and ctrl.eh_simulado):
            if estado.eh_simulado and ctrl.cliente_configurado and ctrl.eh_simulado:
                titulo_banner = (
                    "Modo simulado ativo (telemetria e controle) — "
                    "nenhuma leitura ou escrita física no equipamento."
                )
            elif ctrl.cliente_configurado and ctrl.eh_simulado:
                titulo_banner = (
                    "Controle de ventoinhas simulado — "
                    "nenhum comando físico está sendo enviado ao hardware."
                )
            else:
                titulo_banner = estado.banner_titulo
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
                "nitrofin-pill-simulado" if ctrl.eh_simulado else "nitrofin-pill-readonly",
            )
        else:
            self.badge_modo.set_label(estado.modo_texto)
            _definir_classes_badge(self.badge_modo, "nitrofin-pill-readonly")

    def aplicar_estado(self, estado: EstadoPainel) -> None:
        """Reflete um EstadoPainel imutável em todos os widgets de telemetria."""
        self.estado_atual = estado
        self._atualizar_cabecalho_e_badges()

        # Badges
        self.badge_origem.set_label(estado.origem_texto)
        _definir_classes_badge(
            self.badge_origem,
            "nitrofin-pill-simulado" if estado.eh_simulado else "nitrofin-pill-real",
        )

        if estado.desatualizado:
            self.badge_atualizacao.set_label(
                f"Desatualizado • Última leitura às {estado.horario_texto}"
            )
            _definir_classes_badge(self.badge_atualizacao, "nitrofin-pill-error")
        else:
            self.badge_atualizacao.set_label(f"Atualizado às {estado.horario_texto}")
            _definir_classes_badge(self.badge_atualizacao, "nitrofin-pill-muted")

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
        perfis = estado.perfis
        if perfis.tem_conflito and perfis.conflito_texto:
            self.rotulo_conflito.set_label(perfis.conflito_texto)
            self.caixa_conflito.set_visible(True)
        else:
            self.caixa_conflito.set_visible(False)

        self.valor_perfil_acer.set_label(perfis.acer_ativo)
        if perfis.acer_disponivel:
            self.linha_perfil_acer.set_subtitle(
                f"Fonte: {perfis.acer_fonte} • Opções: {perfis.acer_opcoes_texto}"
            )
            self.valor_perfil_acer.remove_css_class("nitrofin-metric-muted")
            self.valor_perfil_acer.add_css_class("nitrofin-metric-value")
        else:
            self.linha_perfil_acer.set_subtitle(perfis.acer_motivo or "Perfil térmico indisponível")
            self.valor_perfil_acer.remove_css_class("nitrofin-metric-value")
            self.valor_perfil_acer.add_css_class("nitrofin-metric-muted")

        self.valor_perfil_sistema.set_label(perfis.sistema_ativo)
        if perfis.sistema_disponivel:
            self.linha_perfil_sistema.set_subtitle(
                f"Serviço: {perfis.sistema_servico} • Opções: {perfis.sistema_opcoes_texto}"
            )
            self.valor_perfil_sistema.remove_css_class("nitrofin-metric-muted")
            self.valor_perfil_sistema.add_css_class("nitrofin-metric-value")
        else:
            self.linha_perfil_sistema.set_subtitle(
                perfis.sistema_motivo or "Serviço de energia indisponível"
            )
            self.valor_perfil_sistema.remove_css_class("nitrofin-metric-value")
            self.valor_perfil_sistema.add_css_class("nitrofin-metric-muted")

        # Bateria
        bat = estado.bateria
        self.valor_bateria_carga.set_label(bat.resumo_carga)
        self.linha_bateria_carga.set_subtitle(
            "Leitura da bateria do notebook" if bat.presente else "Nenhuma bateria detectada"
        )
        self.valor_bateria_ac.set_label(bat.alimentacao_texto)
        self.valor_bateria_saude.set_label(bat.saude_potencia_texto)

        # Recursos opcionais
        self.linha_rgb.set_subtitle(estado.recursos_opcionais.rgb_texto)
        self.linha_limite_carga.set_subtitle(estado.recursos_opcionais.limite_carga_texto)

        # Equipamento e avisos
        eq = estado.equipamento
        self.linha_modelo.set_title(eq.modelo_texto)
        self.linha_modelo.set_subtitle(eq.bios_kernel_texto)
        self.linha_driver.set_subtitle(f"{eq.driver_acer_texto} • {eq.secure_boot_texto}")
        self.linha_dgpu.set_subtitle(eq.dgpu_texto)
        self._atualizar_avisos(estado.avisos)

    def _atualizar_sensores(self, sensores: tuple[ItemSensorUI, ...]) -> None:
        for linha in self._linhas_sensores:
            self.grupo_sensores.remove(linha)
        self._linhas_sensores.clear()

        if not sensores:
            vazio = _criar_linha_informativa(
                "Nenhum sensor reportado",
                "O provedor não retornou sensores térmicos nesta coleta.",
            )
            self.grupo_sensores.add(vazio)
            self._linhas_sensores.append(vazio)
            return

        for sensor in sensores:
            linha = _criar_linha_informativa(sensor.rotulo, sensor.detalhe)
            linha.update_property(
                [Gtk.AccessibleProperty.LABEL],
                [sensor.rotulo_acessivel],
            )
            caixa_sufixo = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            caixa_sufixo.set_valign(Gtk.Align.CENTER)

            if sensor.badge_texto:
                classe_badge = "nitrofin-pill-muted"
                if sensor.nivel_alerta == "critico":
                    classe_badge = "nitrofin-pill-error"
                elif sensor.nivel_alerta == "atencao":
                    classe_badge = "nitrofin-pill-warning"
                caixa_sufixo.append(_criar_badge(sensor.badge_texto, (classe_badge,)))

            lbl_valor = Gtk.Label(label=sensor.valor_texto)
            if sensor.disponivel:
                lbl_valor.add_css_class("nitrofin-metric-value")
                if sensor.nivel_alerta == "critico":
                    lbl_valor.add_css_class("nitrofin-metric-error")
                elif sensor.nivel_alerta == "atencao":
                    lbl_valor.add_css_class("nitrofin-metric-warning")
            else:
                lbl_valor.add_css_class("nitrofin-metric-muted")

            caixa_sufixo.append(lbl_valor)
            linha.add_suffix(caixa_sufixo)
            self.grupo_sensores.add(linha)
            self._linhas_sensores.append(linha)

    def _atualizar_ventoinhas(self, ventoinhas: tuple[ItemVentoinhaUI, ...]) -> None:
        for linha in self._linhas_ventoinhas:
            self.grupo_ventoinhas.remove(linha)
        self._linhas_ventoinhas.clear()

        if not ventoinhas:
            vazio = _criar_linha_informativa(
                "Nenhuma ventoinha reportada",
                "O provedor não retornou canais de ventoinha nesta coleta.",
            )
            self.grupo_ventoinhas.add(vazio)
            self._linhas_ventoinhas.append(vazio)
            return

        for ventoinha in ventoinhas:
            linha = _criar_linha_informativa(ventoinha.rotulo, ventoinha.detalhe)
            linha.update_property(
                [Gtk.AccessibleProperty.LABEL],
                [ventoinha.rotulo_acessivel],
            )

            lbl_rpm = Gtk.Label(label=ventoinha.rpm_texto)
            lbl_rpm.set_valign(Gtk.Align.CENTER)
            if ventoinha.disponivel:
                lbl_rpm.add_css_class("nitrofin-metric-value")
            else:
                lbl_rpm.add_css_class("nitrofin-metric-muted")
            linha.add_suffix(lbl_rpm)

            self.grupo_ventoinhas.add(linha)
            self._linhas_ventoinhas.append(linha)

    def _atualizar_avisos(self, avisos: tuple[str, ...]) -> None:
        for linha in self._linhas_avisos:
            self.grupo_equipamento.remove(linha)
        self._linhas_avisos.clear()

        for indice, aviso in enumerate(avisos, start=1):
            titulo = "Aviso da coleta" if len(avisos) == 1 else f"Aviso {indice}"
            linha = _criar_linha_informativa(titulo, aviso)
            self.grupo_equipamento.add(linha)
            self._linhas_avisos.append(linha)

    def _ao_temporizador(self) -> bool:
        self.atualizar_agora()
        return GLib.SOURCE_CONTINUE

    def _cancelar_temporizador(self) -> None:
        if self._timer_id is not None:
            GLib.source_remove(self._timer_id)
            self._timer_id = None

    def _ao_fechar(self, *_args) -> bool:
        self._encerrando = True
        if self._cancelamento_inicio_servico is not None:
            self._cancelamento_inicio_servico.cancel()
            self._cancelamento_inicio_servico = None
        self._cancelar_temporizador()
        self._cancelar_espera_socket()
        return False

    def _ao_destruir(self, *_args) -> None:
        self._encerrando = True
        if self._cancelamento_inicio_servico is not None:
            self._cancelamento_inicio_servico.cancel()
            self._cancelamento_inicio_servico = None
        self._cancelar_temporizador()
        self._cancelar_espera_socket()
        aplicacao = self.get_application()
        if getattr(aplicacao, "janela", None) is self:
            aplicacao.janela = None

    def _abrir_sobre(self) -> None:
        if hasattr(Adw, "AboutDialog"):
            dialogo = Adw.AboutDialog(
                application_name="Nitrofin",
                version=__version__,
                comments=(
                    "Monitoramento térmico e controle seguro de ventoinhas "
                    "para Acer Nitro AN515-58 no Bluefin LTS."
                ),
                license_type=Gtk.License.MIT_X11,
                website="https://github.com/Mateus-Nepomuceno/nitrofin",
            )
            dialogo.present(self)
        else:
            dialogo = Adw.AboutWindow(
                transient_for=self,
                application_name="Nitrofin",
                version=__version__,
                comments=(
                    "Monitoramento térmico e controle seguro de ventoinhas "
                    "para Acer Nitro AN515-58 no Bluefin LTS."
                ),
                license_type=Gtk.License.MIT_X11,
                website="https://github.com/Mateus-Nepomuceno/nitrofin",
            )
            dialogo.present()
