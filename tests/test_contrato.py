"""Testes unitários do contrato compartilhado e do provedor fictício (dados simulados)."""

import unittest

from nitrofin.contrato import (
    EstadoRecursosOpcionais,
    IdentificacaoEquipamento,
    LeituraSensor,
    LeituraVentoinha,
    ProvedorLeitura,
    SnapshotSistema,
    formatar_rpm_pt,
    formatar_temperatura_pt,
    rotulo_perfil_energia,
    rotulo_perfil_termico,
)
from nitrofin.ficticio import CENARIOS_DISPONIVEIS, ProvedorFicticio


class TesteContratoEFicticio(unittest.TestCase):
    def test_todos_cenarios_cumprem_contrato_somente_leitura(self):
        for cenario in CENARIOS_DISPONIVEIS:
            provedor = ProvedorFicticio(cenario)
            self.assertIsInstance(provedor, ProvedorLeitura)
            snap = provedor.coletar_snapshot()
            self.assertEqual(snap.origem, "simulado")
            self.assertTrue(snap.somente_leitura)
            self.assertFalse(snap.recursos_opcionais.controle_fisico_autorizado)
            dados = snap.to_dict()
            self.assertEqual(dados["versao_contrato"], "1.0")
            self.assertIn("rotulo_ativo", dados["perfil_termico"])
            self.assertIn("rotulo_ativo", dados["energia_sistema"])

    def test_gpu_suspensa_nao_inventa_zero_graus(self):
        snap = ProvedorFicticio("gpu_suspensa").coletar_snapshot()
        gpu = next(s for s in snap.sensores if s.chave == "gpu")
        self.assertFalse(gpu.disponivel)
        self.assertIsNone(gpu.temperatura_c)
        self.assertIn("suspensa", (gpu.motivo_indisponivel or "").lower())

    def test_conflito_energia_reporta_divergencia_sem_alterar(self):
        snap = ProvedorFicticio("conflito_energia").coletar_snapshot()
        self.assertIsNotNone(snap.energia_sistema.conflito_potencial)
        self.assertEqual(snap.perfil_termico.rotulo_ativo, "Turbo")
        self.assertEqual(snap.energia_sistema.rotulo_ativo, "Economia de energia")

    def test_cenario_invalido_dispara_erro(self):
        with self.assertRaises(ValueError):
            ProvedorFicticio("inexistente")

    def test_formatadores_pt_br(self):
        self.assertEqual(formatar_temperatura_pt(64.0), "64 °C")
        self.assertEqual(formatar_temperatura_pt(53.75), "53,8 °C")
        self.assertEqual(formatar_temperatura_pt(None), "Indisponível")
        self.assertEqual(formatar_rpm_pt(3703), "3.703 rpm")
        self.assertEqual(formatar_rpm_pt(None), "Indisponível")
        self.assertEqual(rotulo_perfil_termico("balanced-performance"), "Desempenho")
        self.assertEqual(rotulo_perfil_energia("power-saver"), "Economia de energia")


    def test_validacao_coerencia_contrato(self):
        with self.assertRaises(ValueError):
            LeituraSensor("cpu", "Processador", None, True)
        with self.assertRaises(ValueError):
            LeituraSensor("gpu", "GPU dedicada", 0.0, True)
        with self.assertRaises(ValueError):
            LeituraVentoinha("cpu", "Ventoinha CPU", 25000, "auto", True)
        with self.assertRaises(ValueError):
            SnapshotSistema(
                origem="simulado",
                equipamento=IdentificacaoEquipamento(),
                recursos_opcionais=EstadoRecursosOpcionais(controle_fisico_autorizado=True),
                somente_leitura=True,
            )
        caps_ausente = ProvedorFicticio("sensores_ausentes").capacidades()
        self.assertFalse(caps_ausente["energia_sistema"])


if __name__ == "__main__":
    unittest.main()
