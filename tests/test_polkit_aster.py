"""Verificações somente de leitura da regra opcional de início sem senha."""

from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "configurar-polkit-aster.sh"


class TesteRegraPolkitAster(unittest.TestCase):
    def test_dry_run_escopa_unidade_acao_usuario_e_sessao(self):
        resultado = subprocess.run(
            ["bash", str(SCRIPT), "--dry-run", "--user", "mateus"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(resultado.returncode, 0, resultado.stderr)
        self.assertIn('action.lookup("unit") === "asterd.service"', resultado.stdout)
        self.assertIn('action.lookup("verb") === "start"', resultado.stdout)
        self.assertIn('subject.user === "mateus"', resultado.stdout)
        self.assertIn("subject.local === true", resultado.stdout)
        self.assertIn("subject.active === true", resultado.stdout)
        self.assertNotIn('"stop"', resultado.stdout)
        self.assertNotIn('"restart"', resultado.stdout)

    def test_recusa_nome_de_usuario_com_caracteres_de_codigo(self):
        resultado = subprocess.run(
            ["bash", str(SCRIPT), "--dry-run", "--user", "mateus\" || true"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(resultado.returncode, 0)
        self.assertNotIn("polkit.Result.YES", resultado.stdout)


if __name__ == "__main__":
    unittest.main()
