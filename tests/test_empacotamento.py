"""Testes de empacotamento reversível em ambiente descartável (sem alterar o sistema real)."""

from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "instalar-usuario.sh"
APP_ID = "io.github.mateusnepomuceno.Nitrofin"


class TesteEmpacotamentoUsuario(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory(prefix="nitrofin-pkg-test-")
        self.addCleanup(self._tmp.cleanup)
        self.prefix = Path(self._tmp.name) / "prefix"

    def _rodar(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(SCRIPT), *args],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_recusa_prefixo_em_usr_local_e_etc(self):
        for proibido in ("/usr/local", "/usr", "/etc/nitrofin"):
            res = self._rodar("--prefix", proibido, "--dry-run")
            self.assertNotEqual(res.returncode, 0, f"Deveria recusar {proibido}")
            self.assertIn("prefixo proibido", res.stderr.lower())

    def test_dry_run_nao_cria_arquivos(self):
        res = self._rodar("--prefix", str(self.prefix), "--dry-run")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(self.prefix.exists())

    def test_instalar_atualizar_validar_atalho_e_remover_sem_sobras(self):
        res_inst = self._rodar("--prefix", str(self.prefix))
        self.assertEqual(res_inst.returncode, 0, res_inst.stderr)

        bin_ui = self.prefix / "bin" / "nitrofin"
        bin_diag = self.prefix / "bin" / "nitrofin-diag"
        desktop = self.prefix / "share" / "applications" / f"{APP_ID}.desktop"
        icone = self.prefix / "share" / "icons" / "hicolor" / "scalable" / "apps" / f"{APP_ID}.svg"
        manifesto = self.prefix / "share" / "nitrofin" / "manifest.txt"
        libdir = self.prefix / "lib" / "nitrofin"

        for esperado in (bin_ui, bin_diag, desktop, icone, manifesto, libdir):
            self.assertTrue(esperado.exists(), f"Esperava existir: {esperado}")

        conteudo_desktop = desktop.read_text(encoding="utf-8")
        self.assertIn(f"Exec={bin_ui}", conteudo_desktop)
        self.assertIn(f"Icon={APP_ID}", conteudo_desktop)
        self.assertNotIn("@BINDIR@", conteudo_desktop)

        if shutil.which("desktop-file-validate"):
            val = subprocess.run(
                ["desktop-file-validate", str(desktop)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(val.returncode, 0, val.stdout + val.stderr)

        # Atualização idempotente
        res_upd = self._rodar("--update", "--prefix", str(self.prefix))
        self.assertEqual(res_upd.returncode, 0, res_upd.stderr)
        self.assertTrue(bin_ui.exists())

        # Remoção limpa
        res_rm = self._rodar("--uninstall", "--prefix", str(self.prefix))
        self.assertEqual(res_rm.returncode, 0, res_rm.stderr)
        for removido in (bin_ui, bin_diag, desktop, icone, manifesto, libdir):
            self.assertFalse(removido.exists(), f"Deveria ter sido removido: {removido}")


if __name__ == "__main__":
    unittest.main()
