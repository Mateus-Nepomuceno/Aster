"""Testes de escrita restrita do perfil Acer em sysfs simulado."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from aster.controle.perfil_termico import ControladorPerfilTermicoAcer
from aster.controle_contrato import ComandoInvalidoControle, ErroControle


class TestePerfilTermicoAcer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.base = self.root / "devices/platform/acer-wmi/platform-profile"
        self.base.mkdir(parents=True)
        classe = self.root / "class/platform-profile/platform-profile-0"
        classe.parent.mkdir(parents=True)
        classe.symlink_to(self.base)
        (self.base / "name").write_text("acer-wmi\n")
        self.profile = self.base / "profile"
        self.profile.write_text("balanced\n")
        (self.base / "choices").write_text(
            "low-power quiet balanced balanced-performance performance\n"
        )
        self.controlador = ControladorPerfilTermicoAcer(self.root)

    def test_escreve_apenas_opcao_anunciada_e_confirma(self):
        resultado = self.controlador.definir("low-power")
        self.assertEqual(resultado, "low-power")
        self.assertEqual(self.profile.read_text(), "low-power\n")

    def test_recusa_valor_arbitrario_e_opcao_nao_anunciada(self):
        with self.assertRaises(ComandoInvalidoControle):
            self.controlador.definir("../../etc/passwd")
        (self.base / "choices").write_text("balanced quiet\n")
        with self.assertRaises(ComandoInvalidoControle):
            self.controlador.definir("performance")
        self.assertEqual(self.profile.read_text(), "balanced\n")

    def test_recusa_interface_acer_que_escapa_da_raiz(self):
        classe = self.root / "class/platform-profile/platform-profile-0"
        classe.unlink()
        outside_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(outside_tmp.cleanup)
        outside = Path(outside_tmp.name)
        (outside / "name").write_text("acer-wmi\n")
        (outside / "profile").write_text("balanced\n")
        (outside / "choices").write_text("balanced performance\n")
        classe.symlink_to(outside)
        with self.assertRaises(ErroControle):
            self.controlador.definir("performance")
        self.assertEqual((outside / "profile").read_text(), "balanced\n")


if __name__ == "__main__":
    unittest.main()
