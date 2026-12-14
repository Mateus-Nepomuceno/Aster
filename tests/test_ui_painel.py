"""Testes do painel GNOME Aster (modelo puro e widgets GTK 4 / libadwaita)."""

from __future__ import annotations

import unittest
import time

from aster.contrato import (
    EstadoBateria,
    EstadoEnergiaSistema,
    EstadoPerfilTermico,
    EstadoRecursosOpcionais,
    IdentificacaoEquipamento,
    LeituraSensor,
    LeituraVentoinha,
    SnapshotSistema,
)
from aster.ficticio import CENARIOS_DISPONIVEIS, ProvedorFicticio
from aster.ui.__main__ import criar_parser, resolver_provedor
from aster.ui.modelo import (
    TEXTO_RECURSO_AUSENTE_CICLO_1,
    TEXTO_SOMENTE_LEITURA,
    construir_estado_painel,
    marcar_erro_coleta,
)


class ProvedorFalhaNaSegundaColeta:
    """Provedor auxiliar que funciona na 1ª leitura e falha na 2ª."""

    def __init__(self, base: ProvedorFicticio) -> None:
        self._base = base
        self._chamadas = 0

    def coletar_snapshot(self) -> SnapshotSistema:
        self._chamadas += 1
        if self._chamadas >= 2:
            raise RuntimeError("Falha simulada de leitura sysfs")
        return self._base.coletar_snapshot()

    def capacidades(self) -> dict:
        return self._base.capacidades()


class TesteModeloPainel(unittest.TestCase):
    def test_heat_mantem_gradiente_violeta_branco_e_limites(self):
        from aster.ui.janela import _cor_heat

        self.assertEqual(_cor_heat(45), (195 / 255, 176 / 255, 1.0, 1.0))
        self.assertEqual(_cor_heat(85), (1.0, 1.0, 1.0, 1.0))
        self.assertEqual(_cor_heat(10), _cor_heat(45))
        self.assertEqual(_cor_heat(100), _cor_heat(85))

    def test_todos_cenarios_ficticios_sinalizam_simulacao_e_somente_leitura(self):
        for cenario in CENARIOS_DISPONIVEIS:
            with self.subTest(cenario=cenario):
                snap = ProvedorFicticio(cenario).coletar_snapshot()
                estado = construir_estado_painel(snap)
                self.assertTrue(estado.eh_simulado)
                self.assertEqual(estado.origem_texto, "Dados simulados")
                self.assertEqual(estado.modo_texto, TEXTO_SOMENTE_LEITURA)
                self.assertTrue(estado.banner_visivel)
                self.assertIn("simulados", estado.banner_titulo.lower())
                self.assertFalse(estado.controles_escrita_expostos)
                self.assertEqual(estado.recursos_opcionais.rgb_texto, TEXTO_RECURSO_AUSENTE_CICLO_1)
                self.assertEqual(
                    estado.recursos_opcionais.limite_carga_texto,
                    TEXTO_RECURSO_AUSENTE_CICLO_1,
                )

    def test_gpu_suspensa_nao_inventa_temperatura_e_preserva_ventoinha(self):
        snap = ProvedorFicticio("gpu_suspensa").coletar_snapshot()
        estado = construir_estado_painel(snap)

        gpu = next(s for s in estado.sensores if s.chave == "gpu")
        self.assertFalse(gpu.disponivel)
        self.assertEqual(gpu.valor_texto, "Indisponível")
        self.assertNotIn("0 °C", gpu.valor_texto)
        self.assertEqual(gpu.badge_texto, "Suspensa")
        self.assertIn("suspensa", gpu.detalhe.lower())

        fan_gpu = next(v for v in estado.ventoinhas if v.chave == "gpu")
        self.assertTrue(fan_gpu.disponivel)
        self.assertEqual(fan_gpu.rpm_texto, "3.703 rpm")

    def test_conflito_energia_separa_perfis_e_destaca_divergencia(self):
        snap = ProvedorFicticio("conflito_energia").coletar_snapshot()
        estado = construir_estado_painel(snap)

        self.assertTrue(estado.perfis.tem_conflito)
        self.assertEqual(estado.perfis.acer_ativo, "Desempenho")
        self.assertEqual(estado.perfis.sistema_ativo, "Economia de energia")
        self.assertIn("TuneD", estado.perfis.conflito_texto or "")
        self.assertIn("Acer", estado.perfis.conflito_texto or "")

    def test_sensores_ausentes_nao_quebra_e_marca_indisponivel(self):
        snap = ProvedorFicticio("sensores_ausentes").coletar_snapshot()
        estado = construir_estado_painel(snap)

        self.assertTrue(all(not s.disponivel and s.valor_texto == "Indisponível" for s in estado.sensores))
        self.assertTrue(all(not v.disponivel and v.rpm_texto == "Indisponível" for v in estado.ventoinhas))
        self.assertFalse(estado.perfis.acer_disponivel)
        self.assertFalse(estado.perfis.sistema_disponivel)
        self.assertFalse(estado.bateria.presente)

    def test_leitura_invalida_descarta_zero_graus_e_preserva_leituras_validas(self):
        snap = ProvedorFicticio("leitura_invalida").coletar_snapshot()
        estado = construir_estado_painel(snap)

        cpu = next(s for s in estado.sensores if s.chave == "cpu")
        gpu = next(s for s in estado.sensores if s.chave == "gpu")
        sistema = next(s for s in estado.sensores if s.chave == "sistema")
        self.assertEqual(cpu.valor_texto, "Indisponível")
        self.assertEqual(gpu.valor_texto, "Indisponível")
        self.assertNotIn("0 °C", gpu.valor_texto)
        self.assertEqual(sistema.valor_texto, "58 °C")

        fan_cpu = next(v for v in estado.ventoinhas if v.chave == "cpu")
        fan_gpu = next(v for v in estado.ventoinhas if v.chave == "gpu")
        self.assertFalse(fan_cpu.disponivel)
        self.assertEqual(fan_cpu.rpm_texto, "Indisponível")
        self.assertTrue(fan_gpu.disponivel)
        self.assertEqual(fan_gpu.rpm_texto, "3.600 rpm")

    def test_zero_rpm_valido_eh_diferente_de_sensor_ausente(self):
        snap = SnapshotSistema(
            origem="real",
            equipamento=IdentificacaoEquipamento(fabricante="Acer", modelo="Nitro AN515-58"),
            sensores=(
                LeituraSensor("gpu", "GPU dedicada", 0.0, False, "GPU suspensa"),
            ),
            ventoinhas=(
                LeituraVentoinha("cpu", "Ventoinha CPU", 0, "auto", True),
                LeituraVentoinha("gpu", "Ventoinha GPU", None, None, False, "Canal ausente"),
            ),
            perfil_termico=EstadoPerfilTermico(fonte="acer-wmi", ativo="balanced", disponivel=True),
            energia_sistema=EstadoEnergiaSistema(servico="tuned-ppd", perfil_ativo="balanced", disponivel=True),
            bateria=EstadoBateria(presente=True, carga_pct=90, status="Carregando", energia_ac=True),
            recursos_opcionais=EstadoRecursosOpcionais(),
            dgpu_estado="suspended",
        )
        estado = construir_estado_painel(snap)

        self.assertFalse(estado.eh_simulado)
        self.assertEqual(estado.origem_texto, "Leitura real")
        self.assertFalse(estado.banner_visivel)

        # Mesmo que temperatura_c venha 0.0 com disponivel=False, nunca exibir "0 °C"
        self.assertEqual(estado.sensores[0].valor_texto, "Indisponível")

        fan_cpu = estado.ventoinhas[0]
        fan_gpu = estado.ventoinhas[1]
        self.assertTrue(fan_cpu.disponivel)
        self.assertTrue(fan_cpu.parada_valida)
        self.assertEqual(fan_cpu.rpm_texto, "0 rpm")
        self.assertIn("0 rpm válidos", fan_cpu.detalhe)

        self.assertFalse(fan_gpu.disponivel)
        self.assertEqual(fan_gpu.rpm_texto, "Indisponível")

    def test_erro_coleta_preserva_ultimo_estado_com_indicacao_de_desatualizado(self):
        snap = ProvedorFicticio("normal").coletar_snapshot()
        estado_valido = construir_estado_painel(snap)
        estado_erro = marcar_erro_coleta(estado_valido, RuntimeError("sysfs ocupado"))

        self.assertTrue(estado_erro.desatualizado)
        self.assertTrue(estado_erro.banner_visivel)
        self.assertIn(estado_valido.horario_texto, estado_erro.erro_coleta or "")
        self.assertEqual(estado_erro.sensores, estado_valido.sensores)
        self.assertEqual(estado_erro.ventoinhas, estado_valido.ventoinhas)

    def test_cli_e_fallback_provedor(self):
        parser = criar_parser()
        args = parser.parse_args(["--simulado", "conflito_energia", "--intervalo", "3"])
        self.assertEqual(args.simulado, "conflito_energia")
        self.assertEqual(args.intervalo, 3)

        prov, aviso = resolver_provedor("gpu_suspensa")
        self.assertIsInstance(prov, ProvedorFicticio)
        self.assertIsNone(aviso)

        prov_padrao, _ = resolver_provedor(None)
        self.assertIsNotNone(prov_padrao.coletar_snapshot())


def _percorrer_widgets(raiz) -> list:
    resultado = []
    pilha = [raiz]
    while pilha:
        atual = pilha.pop()
        resultado.append(atual)
        filho = atual.get_first_child()
        while filho is not None:
            pilha.append(filho)
            filho = filho.get_next_sibling()
    return resultado


class TesteJanelaGtkAdwaita(unittest.TestCase):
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
            application_id=f"{APP_ID}.Testes",
        )
        cls.app.register(None)

    def _aguardar_coleta(self, janela, condicao=lambda janela: not janela._backend_pendente):
        from gi.repository import GLib

        contexto = GLib.MainContext.default()
        limite = time.monotonic() + 3.0
        while not condicao(janela) and time.monotonic() < limite:
            while contexto.pending():
                contexto.iteration(False)
            time.sleep(0.005)
        self.assertTrue(condicao(janela), "A coleta assíncrona não concluiu no prazo do teste")

    def test_app_usa_app_id_oficial(self):
        from aster import APP_ID
        from aster.ui.app import AplicacaoAster

        app = AplicacaoAster(
            provedor=ProvedorFicticio("normal"),
            intervalo_segundos=0,
        )
        self.assertEqual(app.get_application_id(), APP_ID)

    def test_composicao_aster_e_tema_em_colunas_sem_controles_de_perfil(self):
        from aster.ui.janela import JanelaAster

        janela = JanelaAster(
            application=self.app,
            provedor=ProvedorFicticio("gpu_suspensa"),
            intervalo_segundos=0,
        )
        try:
            self._aguardar_coleta(janela)
            self.assertIs(janela.grupo_sensores.get_parent(), janela.coluna_principal)
            self.assertIs(janela.grupo_ventoinhas.get_parent(), janela.cartao_ventoinhas)
            self.assertIs(janela.caixa_canais_ventoinhas.get_parent(), janela.cartao_ventoinhas)
            self.assertTrue(janela.caixa_canais_ventoinhas.get_vexpand())
            self.assertIs(janela.grupo_controle.get_parent(), janela.cartao_ventoinhas)
            self.assertIs(janela.grupo_historico.get_parent(), janela.coluna_secundaria)
            self.assertIs(janela.grupo_perfis.get_parent(), janela.coluna_secundaria)
            self.assertFalse(janela.detalhes_expander.get_expanded())
            self.assertEqual(janela.titulo_janela.get_subtitle(), "")
            self.assertIs(janela.grupo_bateria.get_parent(), janela.painel_detalhes)
            self.assertIs(janela.grupo_equipamento.get_parent(), janela.painel_detalhes)
            self.assertIn("BIOS", janela.linha_modelo.get_subtitle())
            self.assertFalse(janela.leitura_expander.get_expanded())
            self.assertEqual(janela.valor_bateria_saude.get_label(), "92%")
            self.assertEqual(janela.valor_bateria_potencia.get_label(), "14,2 W")
            self.assertTrue(janela.botoes_tema["sistema"].get_active())
            self.assertTrue(janela.botoes_tema["claro"].get_can_focus())
            self.assertTrue(janela.botoes_tema["escuro"].get_can_focus())
            gerente_tema = self.Adw.StyleManager.get_default()
            janela.botoes_tema["claro"].set_active(True)
            self.assertEqual(gerente_tema.get_color_scheme(), self.Adw.ColorScheme.FORCE_LIGHT)
            janela.botoes_tema["sistema"].set_active(True)
            self.assertEqual(gerente_tema.get_color_scheme(), self.Adw.ColorScheme.DEFAULT)
        finally:
            janela.destroy()

    def test_gtk_executa_callbacks_de_desenho_com_dados_registrados(self):
        from aster.ui.janela import JanelaAster

        # Registrar só depois do desenho. O GTK pode capturar TypeError sem
        # propagá-lo ao teste quando a assinatura do callback está errada.
        arcos, rotores, legendas, historico = {}, set(), set(), set()

        class JanelaObservada(JanelaAster):
            def _desenhar_arco(self, area, cr, largura, altura, *dados):
                super()._desenhar_arco(area, cr, largura, altura, *dados)
                arcos[area] = dados[0] if dados else None

            def _desenhar_rotor(self, area, *args):
                super()._desenhar_rotor(area, *args)
                rotores.add(area)

            def _desenhar_amostra_legenda(self, area, *args):
                super()._desenhar_amostra_legenda(area, *args)
                legendas.add(args[-1])

            def _desenhar_historico(self, area, *args):
                super()._desenhar_historico(area, *args)
                historico.add(area)

        janela = JanelaObservada(
            application=self.app, provedor=ProvedorFicticio("gpu_suspensa"),
            intervalo_segundos=0, iniciar_servico_ao_abrir=False,
        )
        try:
            self._aguardar_coleta(janela)
            janela.present()
            self._aguardar_coleta(
                janela, lambda j: len(arcos) == 3 and len(rotores) == 2
                and legendas == {"cpu", "sistema"} and j.area_historico in historico,
            )
            self.assertCountEqual(
                arcos.values(),
                [s.temperatura_c if s.disponivel else None for s in janela.estado_atual.sensores],
            )
        finally:
            janela.destroy()

    def test_medidor_e_historico_renderizam_em_contexto_cairo_isolado(self):
        import cairo
        from aster.ui.janela import JanelaAster

        janela = JanelaAster(
            application=self.app,
            provedor=ProvedorFicticio("gpu_suspensa"),
            intervalo_segundos=0,
        )
        try:
            agora = time.time()
            janela._amostras_historico.extend(
                (
                    (agora - 8, {"cpu": 55.0, "sistema": 48.0}),
                    (agora - 4, {"cpu": 61.0, "sistema": 52.0}),
                    (agora, {"cpu": 58.0, "sistema": 50.0}),
                )
            )
            superficie = cairo.ImageSurface(cairo.FORMAT_ARGB32, 360, 180)
            contexto = cairo.Context(superficie)
            janela._desenhar_historico(None, contexto, 360, 180, None)
            JanelaAster._desenhar_arco(None, contexto, 200, 138, 74.0)
            superficie.flush()
            self.assertTrue(any(superficie.get_data()))
        finally:
            janela.destroy()

    def test_instanciacao_janela_todos_cenarios_sem_controles_escrita(self):
        from aster.ui.app import carregar_css_padrao
        from aster.ui.janela import JanelaAster

        css_provider = carregar_css_padrao()
        self.assertIsNotNone(css_provider)

        tipos_escrita_proibidos = tuple(
            cls
            for cls in (
                self.Gtk.Switch,
                self.Gtk.Scale,
                self.Gtk.SpinButton,
                getattr(self.Adw, "SwitchRow", None),
                getattr(self.Adw, "ComboRow", None),
                getattr(self.Adw, "SpinRow", None),
            )
            if cls is not None
        )

        for cenario in CENARIOS_DISPONIVEIS:
            with self.subTest(cenario=cenario):
                provedor = ProvedorFicticio(cenario)
                janela = JanelaAster(
                    application=self.app,
                    provedor=provedor,
                    intervalo_segundos=0,
                )
                try:
                    self._aguardar_coleta(janela)
                    self.assertIsNotNone(janela.estado_atual)
                    self.assertTrue(janela.banner.get_revealed())
                    self.assertEqual(janela.badge_origem.get_label(), "Dados simulados")
                    self.assertEqual(
                        janela.caixa_conflito.get_visible(),
                        cenario == "conflito_energia",
                    )
                    self.assertFalse(janela.caixa_erro.get_visible())
                    self.assertTrue(janela.botao_atualizar.get_can_focus())
                    self.assertTrue(janela.botao_sobre.get_can_focus())

                    widgets = _percorrer_widgets(janela)
                    for widget in widgets:
                        self.assertNotIsInstance(widget, tipos_escrita_proibidos)
                    self.assertTrue(janela.botoes_tema["sistema"].get_active())
                    self.assertEqual(set(janela.botoes_tema), {"sistema", "claro", "escuro"})
                    self.assertIsNotNone(janela.banner_marca)
                    self.assertEqual(len(janela.indicadores_perfil), 5)
                    for botao, _chave in janela.indicadores_perfil.values():
                        self.assertIsInstance(botao, self.Gtk.Button)
                        self.assertFalse(
                            botao.get_sensitive(),
                            "Perfis devem permanecer bloqueados em dados simulados.",
                        )
                finally:
                    janela.destroy()

    def test_janela_preserva_estado_em_erro_de_coleta(self):
        from aster.ui.janela import JanelaAster

        provedor = ProvedorFalhaNaSegundaColeta(ProvedorFicticio("gpu_suspensa"))
        janela = JanelaAster(application=self.app, provedor=provedor, intervalo_segundos=0)
        try:
            self._aguardar_coleta(janela)
            self.assertFalse(janela.caixa_erro.get_visible())
            sensores_antes = janela.estado_atual.sensores

            janela.atualizar_agora()
            self._aguardar_coleta(janela)
            self.assertTrue(janela.caixa_erro.get_visible())
            self.assertTrue(janela.estado_atual.desatualizado)
            self.assertEqual(janela.estado_atual.sensores, sensores_antes)
            self.assertIn("Desatualizado", janela.badge_atualizacao.get_label())
        finally:
            janela.destroy()


if __name__ == "__main__":
    unittest.main()
