"""Testes da interface de controle seguro de ventoinhas (Ciclo 2 — modelo e GTK 4/libadwaita)."""

from __future__ import annotations

import unittest
from dataclasses import replace
from unittest.mock import Mock, patch
import time

from aster.controle_contrato import (
    CURVAS_PADRAO,
    AcessoNegadoControle,
    ComandoInvalidoControle,
    EstadoControleVentoinhas,
    ServicoIndisponivel,
)
from aster.controle_ficticio import CENARIOS_CONTROLE_FICTICIO, ClienteControleFicticio
from aster.ficticio import ProvedorFicticio
from aster.ui.__main__ import criar_parser, resolver_cliente_controle
from aster.ui.modelo_controle import (
    construir_estado_controle,
    construir_estado_controle_sem_servico,
    marcar_erro_controle,
)


class ClienteEspiaoManual(ClienteControleFicticio):
    """Subclasse auxiliar para contar quantas chamadas definir_manual ocorrem."""

    def __init__(self, cenario: str = "ativo_auto") -> None:
        super().__init__(cenario)
        self.chamadas_manual = 0

    def definir_manual(self, cpu_pct: int, gpu_pct: int) -> EstadoControleVentoinhas:
        self.chamadas_manual += 1
        return super().definir_manual(cpu_pct, gpu_pct)


class TesteModeloControle(unittest.TestCase):
    def test_sem_servico_desabilita_controles(self):
        estado = construir_estado_controle_sem_servico()
        self.assertFalse(estado.cliente_configurado)
        self.assertFalse(estado.servico_ativo)
        self.assertFalse(estado.controles_habilitados)
        self.assertEqual(estado.modo, "auto")
        self.assertFalse(estado.mostrar_destaque_restaurar)

    def test_distingue_controle_real_de_simulado(self):
        sim = construir_estado_controle(
            EstadoControleVentoinhas(servico_ativo=True, origem="simulado", modo="auto")
        )
        real = construir_estado_controle(
            EstadoControleVentoinhas(servico_ativo=True, origem="real", modo="auto")
        )
        self.assertTrue(sim.eh_simulado)
        self.assertEqual(sim.origem_texto, "Controle simulado")
        self.assertFalse(real.eh_simulado)
        self.assertEqual(real.origem_texto, "Controle real")

    def test_piso_termico_exibe_pedido_vs_aplicado(self):
        cliente = ClienteControleFicticio("carga_alta_piso")
        bruto = cliente.definir_manual(20, 20)
        estado = construir_estado_controle(bruto)

        self.assertTrue(estado.piso_seguranca_ativo)
        self.assertEqual(estado.alvo_cpu_pct, 20)
        self.assertEqual(estado.aplicado_cpu_pct, 70)
        self.assertEqual(estado.aplicado_gpu_pct, 40)
        self.assertIn("20%", estado.piso_resumo_texto or "")
        self.assertIn("70%", estado.piso_resumo_texto or "")
        self.assertIn("40%", estado.piso_resumo_texto or "")
        self.assertTrue(estado.mostrar_destaque_restaurar)

    def test_emergencia_termica_sinalizada(self):
        cliente = ClienteControleFicticio("emergencia_termica")
        estado = construir_estado_controle(cliente.obter_status())
        self.assertTrue(estado.emergencia_termica)
        self.assertIn("100%", estado.emergencia_texto or "")
        self.assertTrue(estado.mostrar_destaque_restaurar)

    def test_erros_servico_e_permissao_nao_fingem_aplicacao(self):
        base = construir_estado_controle(
            EstadoControleVentoinhas(servico_ativo=True, origem="simulado", modo="auto")
        )

        indisp = marcar_erro_controle(base, ServicoIndisponivel("socket ausente"), eh_simulado=True)
        self.assertFalse(indisp.servico_ativo)
        self.assertFalse(indisp.controles_habilitados)
        self.assertIn("socket ausente", indisp.erro_controle or "")

        negado = marcar_erro_controle(base, AcessoNegadoControle("grupo nao autorizado"), eh_simulado=True)
        self.assertTrue(negado.acesso_negado)
        self.assertFalse(negado.controles_habilitados)
        self.assertFalse(negado.estado_confirmado)
        self.assertEqual(negado.modo_texto, "Indisponível (estado não confirmado)")
        self.assertIn("grupo nao autorizado", negado.erro_controle or "")

        invalido = marcar_erro_controle(base, ComandoInvalidoControle("fora da faixa"), eh_simulado=True)
        self.assertFalse(invalido.controles_habilitados)
        self.assertFalse(invalido.estado_confirmado)
        self.assertEqual(invalido.modo_texto, "Indisponível (estado não confirmado)")
        self.assertIn("fora da faixa", invalido.erro_controle or "")

    def test_servico_indisponivel_descarta_modo_maximo_obsoleto(self):
        ultimo_status = construir_estado_controle(
            EstadoControleVentoinhas(
                servico_ativo=True,
                origem="real",
                modo="max",
                alvo_cpu_pct=100,
                alvo_gpu_pct=100,
                aplicado_cpu_pct=100,
                aplicado_gpu_pct=100,
                ultimo_evento="Ventoinhas definidas em velocidade máxima (100%).",
            )
        )

        estado = marcar_erro_controle(
            ultimo_status,
            ServicoIndisponivel("socket ausente"),
        )

        self.assertFalse(estado.servico_ativo)
        self.assertFalse(estado.controles_habilitados)
        self.assertFalse(estado.estado_confirmado)
        self.assertEqual(estado.modo_texto, "Indisponível (estado não confirmado)")
        self.assertIsNone(estado.aplicado_cpu_pct)
        self.assertIsNone(estado.aplicado_gpu_pct)
        self.assertNotIn("100%", estado.ultimo_evento)
        self.assertIn("não confirma o estado atual", estado.ultimo_evento)

    def test_cli_simulado_controle_e_fallback(self):
        parser = criar_parser()
        args = parser.parse_args(
            ["--simulado", "gpu_suspensa", "--simulado-controle", "carga_alta_piso"]
        )
        self.assertEqual(args.simulado, "gpu_suspensa")
        self.assertEqual(args.simulado_controle, "carga_alta_piso")

        cliente, aviso = resolver_cliente_controle("ativo_auto")
        self.assertIsInstance(cliente, ClienteControleFicticio)
        self.assertIsNone(aviso)

        # Não dependa de um socket asterd que possa existir no computador de teste.
        from unittest.mock import patch

        with patch("aster.controle.cliente.ClienteControleSocket.disponivel", return_value=False):
            cliente_padrao, _ = resolver_cliente_controle(None)
        self.assertIsNone(cliente_padrao)


class TesteJanelaControleGtkAdwaita(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import gi

        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Adw, Gtk

        from aster import APP_ID
        from aster.ui.app import AplicacaoAster

        cls.Gtk = Gtk
        cls.Adw = Adw
        if not Gtk.init_check():
            raise unittest.SkipTest("Display gráfico GTK 4 indisponível neste ambiente")
        Adw.init()
        cls.app = AplicacaoAster(
            provedor=ProvedorFicticio("gpu_suspensa"),
            intervalo_segundos=0,
            application_id=f"{APP_ID}.TestesControle",
        )
        cls.app.register(None)

    def _aguardar_coleta(self, janela):
        from gi.repository import GLib

        contexto = GLib.MainContext.default()
        limite = time.monotonic() + 3.0
        while janela._backend_pendente and time.monotonic() < limite:
            while contexto.pending():
                contexto.iteration(False)
            time.sleep(0.005)
        self.assertFalse(janela._backend_pendente, "A coleta assíncrona não concluiu no prazo do teste")

    def _criar_janela(self, cliente_controle):
        from aster.ui.janela import JanelaAster

        return JanelaAster(
            application=self.app,
            provedor=ProvedorFicticio("gpu_suspensa"),
            intervalo_segundos=0,
            cliente_controle=cliente_controle,
        )

    def _janela_com_status_injetado(self):
        from aster.ui.janela import JanelaAster

        # Apenas objetos em memória. Nenhum adaptador, socket ou serviço.
        provedor = Mock(spec=["coletar_snapshot"])
        provedor.coletar_snapshot.return_value = replace(
            ProvedorFicticio("gpu_suspensa").coletar_snapshot(), origem="real",
        )
        cliente = Mock(spec=["obter_status", "definir_perfil_termico", "suporta_perfil_termico"])
        cliente.suporta_perfil_termico = True
        cliente.obter_status.return_value = EstadoControleVentoinhas(
            servico_ativo=True, origem="real",
        )
        cliente.definir_perfil_termico.return_value = cliente.obter_status.return_value
        janela = JanelaAster(
            application=self.app, provedor=provedor, cliente_controle=cliente,
            intervalo_segundos=0, iniciar_servico_ao_abrir=False,
        )
        self.addCleanup(janela.destroy)
        self._aguardar_coleta(janela)
        return janela

    def test_restaurar_depende_do_modo_confirmado_e_nao_da_edicao(self):
        janela = self._janela_com_status_injetado()
        botao = janela.botao_restaurar_auto
        self.assertFalse(botao.get_visible())
        janela.botoes_modo["manual"].set_active(True)
        self.assertTrue(janela.painel_manual.get_visible())
        self.assertFalse(botao.get_visible())
        for origem in ("real", "simulado"):
            for modo in ("max", "manual", "curva", "auto"):
                with self.subTest(origem=origem, modo=modo):
                    estado = construir_estado_controle(EstadoControleVentoinhas(
                        servico_ativo=True, origem=origem, modo=modo,
                    ))
                    janela.aplicar_estado_controle(estado)
                    self.assertEqual(botao.get_visible(), modo != "auto")
                    self.assertEqual(botao.get_parent().get_visible(), modo != "auto")
                    self.assertEqual(botao.get_sensitive(), origem == "real")
                    janela.aplicar_estado_controle(replace(estado, estado_confirmado=False))
                    self.assertFalse(botao.get_visible())
        self.assertTrue(all(c[0] == "obter_status" for c in janela.cliente_controle.method_calls))

    def test_historico_fixo_de_cinco_minutos(self):
        janela = self._janela_com_status_injetado()
        self.assertEqual(janela.eixo_historico.get_text(), "Há 5 min")
        self.assertIsNone(janela.grupo_historico.get_header_suffix())
        with patch("aster.ui.janela.time.time", return_value=1000):
            janela._amostras_historico.clear()
            janela._amostras_historico.extend([(699, {"cpu": 80}), (700, {"cpu": 52}), (999, {"cpu": 54})])
            janela._atualizar_resumo_historico()
            self.assertEqual([ts for ts, _ in janela._amostras_periodo()], [700, 999])
            self.assertIn("52–54", janela.resumo_historico.get_text())

    def test_cartoes_mapeados_durante_coleta_grafico_e_perfil(self):
        from gi.repository import GLib

        janela = self._janela_com_status_injetado()
        janela.present()
        contexto = GLib.MainContext.default()
        cartoes = (janela.grupo_sensores, janela.cartao_ventoinhas, janela.grupo_historico,
                   janela.area_historico, janela.grupo_perfis, *janela.cartoes_sensor)
        eventos = []
        for widget in cartoes:
            self.assertTrue(widget.get_mapped())
            for sinal in ("unmap", "hide"):
                widget.connect(sinal, lambda w, evento=sinal: eventos.append(evento))

        provedor = janela.provedor.coletar_snapshot
        completo = provedor.return_value
        parcial = replace(completo, sensores=tuple(s for s in completo.sensores if s.chave != "cpu"))
        # Exercita a fonte GLib de atualização enquanto o GTK processa frames.
        inicial = provedor.call_count
        timer = GLib.timeout_add(40, janela._ao_temporizador)
        try:
            limite = time.monotonic() + 2
            while provedor.call_count < inicial + 3 and time.monotonic() < limite:
                contexto.iteration(False)
                time.sleep(0.002)
        finally:
            GLib.source_remove(timer)
        self._aguardar_coleta(janela)
        self.assertGreaterEqual(provedor.call_count, inicial + 3)
        for snapshot in (completo, parcial, completo):
            provedor.return_value = snapshot
            janela._ao_temporizador()
            self._aguardar_coleta(janela)
            janela.area_historico.queue_draw()
            for _ in range(8):
                contexto.iteration(False)
            cpu = janela._sensores_ui["cpu"][2]
            self.assertEqual(cpu.get_text() == "Indisponível", snapshot is parcial)
        janela.indicadores_perfil["Desempenho"][0].emit("clicked")
        self._aguardar_coleta(janela)
        self.assertEqual(eventos, [])
        self.assertTrue(all(w.get_visible() and w.get_mapped() for w in cartoes))
        self.assertEqual(tuple(janela.cartoes_sensor), cartoes[-3:])

    def test_coleta_nao_alterna_apresentacao_dos_perfis_e_ventoinhas(self):
        from gi.repository import GLib

        janela = self._janela_com_status_injetado()
        janela.present()
        perfil = janela.indicadores_perfil["Desempenho"][0]
        faixa = perfil.get_parent().get_parent()
        caixa = janela.cartao_ventoinhas
        eventos = []
        widgets = [janela, faixa, caixa, janela.seletor_modo, janela.botao_restaurar_auto,
                   janela.botao_aplicar_manual, janela.slider_cpu, janela.slider_gpu,
                   *janela.botoes_modo.values(), *janela.botoes_curva.values(),
                   *(b for b, _ in janela.indicadores_perfil.values()),
                   *(rpm for _, _, rpm in janela.canais.values())]
        for w in widgets:
            for sinal in ("hide", "unmap", "notify::sensitive", "notify::css-classes",
                          "notify::opacity", "notify::visible"):
                w.connect(sinal, lambda obj, *args, nome=sinal: eventos.append((type(obj).__name__, nome)))
        self.assertTrue(perfil.get_sensitive())
        # Exceder os antigos 120 ms de atraso + 100 ms da animação de opacidade.
        provedor = janela.provedor.coletar_snapshot
        def coleta_lenta():
            time.sleep(0.26)
            return provedor.return_value

        provedor.side_effect = coleta_lenta
        for _ in range(3):
            janela._ao_temporizador()
            self.assertFalse(janela._controles_podem_ser_acionados())
            perfil.emit("clicked")
            janela.botao_restaurar_auto.emit("clicked")
            self.assertIsNone(janela._perfil_pendente)
            janela.area_historico.queue_draw()
            self._aguardar_coleta(janela)
            for _ in range(10):
                GLib.MainContext.default().iteration(False)
            self.assertTrue(all(w.get_visible() and w.get_mapped() for w in (caixa, faixa, perfil)))
        provedor.side_effect = None
        self.assertEqual(eventos[:10], [])
        janela.cliente_controle.definir_perfil_termico.assert_not_called()
        self.assertTrue(all(c[0] == "obter_status" for c in janela.cliente_controle.method_calls))
        janela.cliente_controle.obter_status.side_effect = ServicoIndisponivel("teste")
        janela._ao_temporizador()
        self._aguardar_coleta(janela)
        self.assertFalse(perfil.get_sensitive())
        self.assertFalse(janela.botao_restaurar_auto.get_sensitive())
        self.assertTrue(janela.caixa_erro_controle.get_visible())

    def test_menu_persiste_na_coleta_mas_acoes_ficam_bloqueadas(self):
        from gi.repository import GLib

        janela = self._janela_com_status_injetado()
        janela.present()
        contexto = GLib.MainContext.default()
        while contexto.pending():
            contexto.iteration(False)
        menu = janela.seletor_modo.get_popover()
        janela.seletor_modo.popup()
        self.assertTrue(menu.get_visible())
        cartoes = tuple(janela.cartoes_sensor)
        janela._ao_temporizador()
        self.assertTrue(menu.get_visible())
        janela.botoes_modo["max"].set_active(True)
        self.assertTrue(janela.botoes_modo["auto"].get_active())
        self.assertFalse(janela.botoes_modo["max"].get_active())
        self.assertTrue(menu.get_visible())
        self.assertFalse(janela._controles_podem_ser_acionados())
        self._aguardar_coleta(janela)
        self.assertTrue(menu.get_visible())
        self.assertEqual(cartoes, tuple(janela.cartoes_sensor))
        janela.botoes_modo["manual"].set_active(True)
        janela.slider_cpu.set_value(65)
        janela._ao_temporizador()
        self._aguardar_coleta(janela)
        self.assertTrue(janela.painel_manual.get_visible())
        self.assertEqual(janela.slider_cpu.get_value(), 65)
        janela.cliente_controle.obter_status.side_effect = ServicoIndisponivel("teste")
        janela._ao_temporizador()
        self._aguardar_coleta(janela)
        self.assertFalse(janela.seletor_modo.get_sensitive())
        self.assertFalse(janela.botao_aplicar_manual.get_sensitive())

    def test_perfil_recusado_ou_expirado_preserva_destaque_e_aviso(self):
        janela = self._janela_com_status_injetado()
        pedido = janela.indicadores_perfil["Desempenho"][0]
        ativo = janela.indicadores_perfil["Equilibrado"][0]
        for erro in (None, TimeoutError()):
            janela.cliente_controle.definir_perfil_termico.side_effect = erro
            pedido.emit("clicked")
            self._aguardar_coleta(janela)
            self.assertFalse(janela._controles_podem_ser_acionados())
            janela.atualizar_agora()
            self._aguardar_coleta(janela)
            self.assertTrue(ativo.has_css_class("active-profile"))
            self.assertFalse(pedido.has_css_class("active-profile"))
            self.assertIn("não confirmado", janela.aviso_perfil.get_label())
            self.assertIn("Equilibrado", janela.aviso_perfil.get_label())
            if erro:
                self.assertIn("Tempo de espera", janela.aviso_perfil.get_label())

    def test_gpu_volta_na_proxima_amostra_sem_recriar_medidor(self):
        janela = self._janela_com_status_injetado()
        cartao, _, valor, _, detalhe = janela._sensores_ui["gpu"]
        self.assertEqual(detalhe.get_text(), "GPU suspensa")
        janela.provedor.coletar_snapshot.return_value = replace(
            ProvedorFicticio("normal").coletar_snapshot(), origem="real",
        )
        janela.atualizar_agora()
        self._aguardar_coleta(janela)
        self.assertIs(cartao, janela._sensores_ui["gpu"][0])
        self.assertEqual(valor.get_text(), "59 °C")
        self.assertFalse(detalhe.get_visible())

    def test_todos_os_cinco_cenarios_ficticios_instanciam_sem_erro(self):
        for cenario in CENARIOS_CONTROLE_FICTICIO:
            with self.subTest(cenario=cenario):
                janela = self._criar_janela(ClienteControleFicticio(cenario))
                try:
                    self._aguardar_coleta(janela)
                    self.assertTrue(janela.banner.get_revealed())
                    self.assertEqual(janela.badge_origem_controle.get_label(), "Controle simulado")
                    if cenario == "servico_indisponivel":
                        self.assertFalse(janela.estado_controle_atual.controles_habilitados)
                        self.assertTrue(janela.caixa_erro_controle.get_visible())
                        for botao in janela.botoes_modo.values():
                            self.assertFalse(botao.get_sensitive())
                        self.assertFalse(janela.botao_aplicar_manual.get_sensitive())
                        self.assertFalse(janela.botao_restaurar_auto.get_sensitive())
                    elif cenario == "emergencia_termica":
                        self.assertTrue(janela.caixa_emergencia.get_visible())
                        self.assertTrue(janela.estado_controle_atual.emergencia_termica)
                        self.assertIn("Emergência", janela.banner.get_title())
                    else:
                        self.assertFalse(janela.estado_controle_atual.controles_habilitados)
                        self.assertFalse(janela.caixa_emergencia.get_visible())
                    for botao in janela.botoes_modo.values():
                        self.assertFalse(botao.get_sensitive())
                    for botao in janela.botoes_curva.values():
                        self.assertFalse(botao.get_sensitive())
                    self.assertFalse(janela.slider_cpu.get_sensitive())
                    self.assertFalse(janela.slider_gpu.get_sensitive())
                    self.assertFalse(janela.botao_aplicar_manual.get_sensitive())
                    self.assertFalse(janela.botao_restaurar_auto.get_sensitive())
                finally:
                    janela.destroy()

    def test_controle_simulado_mantem_widgets_desabilitados_e_nao_aplica_comandos(self):
        cliente = ClienteEspiaoManual("ativo_auto")
        janela = self._criar_janela(cliente)
        try:
            self._aguardar_coleta(janela)
            estado_antes = cliente.obter_status()
            janela.definir_modo_maximo()
            janela.botoes_modo["manual"].set_active(True)
            janela.slider_cpu.set_value(65)
            janela.slider_gpu.set_value(75)
            janela.aplicar_velocidades_manuais()
            for preset in CURVAS_PADRAO:
                janela.definir_curva(preset)
            janela.restaurar_automatico()
            self.assertEqual(cliente.chamadas_manual, 0)
            self.assertEqual(cliente.obter_status(), estado_antes)
            self.assertFalse(janela.estado_controle_atual.controles_habilitados)
            self.assertFalse(janela.botao_aplicar_manual.get_sensitive())
        finally:
            janela.destroy()

    def test_carga_alta_piso_exibe_alerta_e_acesso_negado_bloqueia_controles(self):
        # O status simulado é informativo; não deve aplicar nenhum comando físico.
        janela_piso = self._criar_janela(ClienteControleFicticio("carga_alta_piso"))
        try:
            self._aguardar_coleta(janela_piso)
            janela_piso.aplicar_velocidades_manuais(cpu_pct=15, gpu_pct=15)
            self.assertFalse(janela_piso.caixa_piso.get_visible())
            self.assertFalse(janela_piso.estado_controle_atual.controles_habilitados)
            self.assertFalse(janela_piso.botao_aplicar_manual.get_sensitive())
        finally:
            janela_piso.destroy()

        # 2. Acesso negado não finge alteração e desabilita controles
        janela_negado = self._criar_janela(ClienteControleFicticio("acesso_negado"))
        try:
            self._aguardar_coleta(janela_negado)
            janela_negado.aplicar_estado_controle(
                marcar_erro_controle(
                    janela_negado.estado_controle_atual,
                    AcessoNegadoControle("Permissão negada na simulação."),
                    eh_simulado=True,
                )
            )
            self.assertTrue(janela_negado.caixa_erro_controle.get_visible())
            self.assertTrue(janela_negado.estado_controle_atual.acesso_negado)
            self.assertEqual(janela_negado.estado_controle_atual.modo, "auto")
            self.assertFalse(janela_negado.botao_aplicar_manual.get_sensitive())
            for botao in janela_negado.botoes_modo.values():
                self.assertFalse(botao.get_sensitive())
        finally:
            janela_negado.destroy()


if __name__ == "__main__":
    unittest.main()
