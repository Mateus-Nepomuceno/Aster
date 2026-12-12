"""Janela principal do Nitrofin em GTK 4 e libadwaita (modo somente leitura)."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk

from nitrofin import __version__
from nitrofin.contrato import ProvedorLeitura
from nitrofin.ui.modelo import (
    EstadoPainel,
    ItemSensorUI,
    ItemVentoinhaUI,
    construir_estado_painel,
    marcar_erro_coleta,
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
    """Painel de monitoramento térmico e de energia em português brasileiro."""

    def __init__(
        self,
        application: Adw.Application,
        provedor: ProvedorLeitura,
        intervalo_segundos: int = 2,
    ) -> None:
        super().__init__(application=application)
        self.provedor = provedor
        self.intervalo_segundos = max(0, int(intervalo_segundos))
        self.estado_atual: EstadoPainel | None = None
        self._timer_id: int | None = None
        self._linhas_sensores: list[Adw.ActionRow] = []
        self._linhas_ventoinhas: list[Adw.ActionRow] = []
        self._linhas_avisos: list[Adw.ActionRow] = []

        self.set_title("Nitrofin")
        self.set_default_size(680, 760)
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

        # Faixa de badges de estado (origem, modo somente leitura e horário)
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
            description="Apenas informativo no Ciclo 1 — nenhum controle físico de escrita está ativo",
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

    def atualizar_agora(self) -> EstadoPainel:
        """Coleta um novo snapshot do provedor e atualiza a interface sem travar."""
        try:
            snapshot = self.provedor.coletar_snapshot()
            novo_estado = construir_estado_painel(snapshot)
        except Exception as exc:
            novo_estado = marcar_erro_coleta(self.estado_atual, exc)

        self.aplicar_estado(novo_estado)
        return novo_estado

    def aplicar_estado(self, estado: EstadoPainel) -> None:
        """Reflete um EstadoPainel imutável em todos os widgets da janela."""
        self.estado_atual = estado

        # Cabeçalho e banner
        subtitulo_origem = "Dados simulados" if estado.eh_simulado else "Leitura real"
        self.titulo_janela.set_subtitle(f"{subtitulo_origem} • Somente leitura")

        self.banner.set_title(estado.banner_titulo)
        self.banner.set_button_label("Tentar novamente" if estado.desatualizado else "")
        self.banner.set_revealed(estado.banner_visivel)

        # Badges
        self.badge_origem.set_label(estado.origem_texto)
        _definir_classes_badge(
            self.badge_origem,
            "nitrofin-pill-simulado" if estado.eh_simulado else "nitrofin-pill-real",
        )
        self.badge_modo.set_label(estado.modo_texto)

        if estado.desatualizado:
            self.badge_atualizacao.set_label(f"Desatualizado • Última leitura às {estado.horario_texto}")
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
        self._cancelar_temporizador()
        return False

    def _ao_destruir(self, *_args) -> None:
        self._cancelar_temporizador()

    def _abrir_sobre(self) -> None:
        if hasattr(Adw, "AboutDialog"):
            dialogo = Adw.AboutDialog(
                application_name="Nitrofin",
                version=__version__,
                comments=(
                    "Monitoramento térmico e de energia em modo somente leitura "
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
                    "Monitoramento térmico e de energia em modo somente leitura "
                    "para Acer Nitro AN515-58 no Bluefin LTS."
                ),
                license_type=Gtk.License.MIT_X11,
                website="https://github.com/Mateus-Nepomuceno/nitrofin",
            )
            dialogo.present()
