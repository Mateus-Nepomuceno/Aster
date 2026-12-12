"""Testes unitários do contrato v2.0 de controle de ventoinhas e cliente fictício."""

import unittest

from nitrofin.controle_contrato import (
    CURVAS_PADRAO,
    AcessoNegadoControle,
    ComandoInvalidoControle,
    EstadoControleVentoinhas,
    ProtocoloClienteControle,
    ServicoIndisponivel,
    calcular_piso_seguranca,
    validar_curva,
    validar_percentual_ventoinha,
)
from nitrofin.controle_ficticio import CENARIOS_CONTROLE_FICTICIO, ClienteControleFicticio


class TesteContratoControleVentoinhas(unittest.TestCase):
    def test_piso_seguranca_respeita_limiares(self):
        self.assertEqual(calcular_piso_seguranca(None), 0)
        self.assertEqual(calcular_piso_seguranca(74.9), 0)
        self.assertEqual(calcular_piso_seguranca(75.0), 40)
        self.assertEqual(calcular_piso_seguranca(85.0), 70)
        self.assertEqual(calcular_piso_seguranca(90.0), 100)
        self.assertEqual(calcular_piso_seguranca(98.0), 100)

    def test_curvas_padrao_sao_validas_e_monotonicas(self):
        for nome, pontos in CURVAS_PADRAO.items():
            normalizada = validar_curva(pontos)
            self.assertEqual(normalizada, pontos, f"Curva padrão {nome} deve ser canônica")

    def test_validar_curva_rejeita_entradas_invalidas_e_torna_monotonica(self):
        with self.assertRaises(ValueError):
            validar_curva([(50, 30)])  # menos de 2 pontos
        with self.assertRaises(ValueError):
            validar_curva([(50, 30), (50, 60)])  # temperatura duplicada
        with self.assertRaises(ValueError):
            validar_curva([(10, 20), (80, 100)])  # temperatura abaixo de 20
        with self.assertRaises(ValueError):
            validar_curva([(40, -5), (80, 100)])  # percentual negativo

        monotonica = validar_curva([(80, 40), (50, 60)])
        self.assertEqual(monotonica, ((50, 60), (80, 60)))

    def test_validar_percentual_rejeita_booleano_e_fora_faixa(self):
        self.assertEqual(validar_percentual_ventoinha(0), 0)
        self.assertEqual(validar_percentual_ventoinha(100), 100)
        for invalido in (True, False, -1, 101, 50.5):
            with self.assertRaises(ValueError):
                validar_percentual_ventoinha(invalido)  # type: ignore[arg-type]

    def test_serializacao_estado_controle(self):
        estado = EstadoControleVentoinhas(
            servico_ativo=True,
            origem="simulado",
            modo="manual",
            alvo_cpu_pct=50,
            alvo_gpu_pct=60,
            aplicado_cpu_pct=70,
            aplicado_gpu_pct=60,
            piso_seguranca_ativo=True,
        )
        dados = estado.to_dict()
        self.assertEqual(dados["rotulo_modo"], "Manual")
        reconstruido = EstadoControleVentoinhas.from_dict(dados)
        self.assertEqual(reconstruido.modo, "manual")
        self.assertTrue(reconstruido.piso_seguranca_ativo)

    def test_cliente_ficticio_cobre_todos_cenarios(self):
        for cenario in CENARIOS_CONTROLE_FICTICIO:
            cli = ClienteControleFicticio(cenario)
            self.assertIsInstance(cli, ProtocoloClienteControle)

        indisp = ClienteControleFicticio("servico_indisponivel")
        self.assertFalse(indisp.disponivel())
        with self.assertRaises(ServicoIndisponivel):
            indisp.obter_status()

        negado = ClienteControleFicticio("acesso_negado")
        self.assertTrue(negado.disponivel())
        self.assertEqual(negado.obter_status().modo, "auto")
        with self.assertRaises(AcessoNegadoControle):
            negado.definir_maximo()

        carga = ClienteControleFicticio("carga_alta_piso")
        st = carga.definir_manual(0, 0)
        self.assertTrue(st.piso_seguranca_ativo)
        self.assertEqual(st.aplicado_cpu_pct, 70)
        self.assertEqual(st.aplicado_gpu_pct, 40)

        st_auto = carga.restaurar_automatico()
        self.assertEqual(st_auto.modo, "auto")
        self.assertFalse(st_auto.piso_seguranca_ativo)

        with self.assertRaises(ComandoInvalidoControle):
            carga.definir_curva("inexistente")

    def test_correcoes_auditoria_ciclo_2_contrato_e_ficticio(self):
        # C2-ACH-04: NaN/inf falham de forma segura em 100%
        self.assertEqual(calcular_piso_seguranca(float("nan")), 100)
        self.assertEqual(calcular_piso_seguranca(float("inf")), 100)
        with self.assertRaises(ValueError):
            calcular_piso_seguranca(True)  # type: ignore[arg-type]

        # C2-ACH-02: validar_curva rejeita bool
        with self.assertRaises(ValueError):
            validar_curva([(40, False), (80, True)])  # type: ignore[list-item]

        # C2-ACH-03: coerência de EstadoControleVentoinhas
        with self.assertRaises(ValueError):
            EstadoControleVentoinhas(servico_ativo=False, modo="manual")
        with self.assertRaises(ValueError):
            EstadoControleVentoinhas(
                servico_ativo=True,
                modo="max",
                emergencia_termica=True,
                aplicado_cpu_pct=0,
            )
        with self.assertRaises(ValueError):
            EstadoControleVentoinhas(falhas_sensor_consecutivas=True)  # type: ignore[arg-type]

        # C2-ACH-01: emergência térmica não é apagada por manual ou curva
        emerg = ClienteControleFicticio("emergencia_termica")
        st_m = emerg.definir_manual(10, 10)
        self.assertTrue(st_m.emergencia_termica)
        self.assertEqual(st_m.modo, "max")
        self.assertEqual(st_m.aplicado_cpu_pct, 100)
        st_c = emerg.definir_curva("silencioso")
        self.assertTrue(st_c.emergencia_termica)
        self.assertEqual(st_c.aplicado_gpu_pct, 100)


if __name__ == "__main__":
    unittest.main()
