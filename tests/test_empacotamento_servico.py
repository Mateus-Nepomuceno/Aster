"""Testes de empacotamento reversível do serviço nitrofind em ambiente descartável."""

from pathlib import Path
import subprocess
import os
import shutil
from tempfile import TemporaryDirectory
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "instalar-servico.sh"


class TesteEmpacotamentoServico(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory(prefix="nitrofin-svc-pkg-")
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.prefix = self.base / "opt#com espaco" / "nitrofin"
        self.systemd_dir = self.base / "systemd#dir"

    def _rodar(self, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        ambiente = os.environ.copy()
        if env:
            ambiente.update(env)
        return subprocess.run(
            ["bash", str(SCRIPT), *args],
            capture_output=True,
            text=True,
            check=False,
            env=ambiente,
        )

    def _preparar_systemctl_falso(self) -> Path:
        caminho = self.base / "fake-bin" / "systemctl"
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text(
            "#!/bin/sh\n"
            'printf "%s\\n" "$*" >> "$NITROFIN_TEST_SYSTEMCTL_LOG"\n'
            'if [ "$1" = "disable" ] && [ "${NITROFIN_FAIL_DISABLE:-0}" = "1" ]; then exit 1; fi\n'
            "exit 0\n",
            encoding="utf-8",
        )
        caminho.chmod(0o755)
        return caminho

    def _preparar_id_root_falso(self) -> Path:
        diretorio = self.base / "root-bin"
        diretorio.mkdir(parents=True, exist_ok=True)
        caminho = diretorio / "id"
        caminho.write_text("#!/bin/sh\nprintf '0\\n'\n", encoding="utf-8")
        caminho.chmod(0o755)
        return caminho

    def test_recusa_caminhos_na_arvore_imutavel(self):
        for proibido in ("/usr/local/nitrofin", "/usr/bin", "/lib/nitrofin", "/etc/nitrofin"):
            res = self._rodar("--prefix", proibido, "--systemd-dir", str(self.systemd_dir), "--dry-run")
            self.assertNotEqual(res.returncode, 0, f"Deveria recusar prefixo {proibido}")

        res_sd = self._rodar("--prefix", str(self.prefix), "--systemd-dir", "/usr/lib/systemd/system", "--dry-run")
        self.assertNotEqual(res_sd.returncode, 0, "Deveria recusar unit sob /usr")

    def test_dry_run_nao_cria_arquivos(self):
        res = self._rodar(
            "--prefix", str(self.prefix),
            "--systemd-dir", str(self.systemd_dir),
            "--no-systemd",
            "--dry-run",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(self.prefix.exists())
        self.assertFalse(self.systemd_dir.exists())

    def test_no_systemd_recusa_caminhos_de_producao(self):
        casos = (
            ("--no-systemd", "--dry-run"),
            (
                "--no-systemd", "--dry-run",
                "--prefix", str(self.prefix),
            ),
            (
                "--no-systemd", "--dry-run",
                "--prefix", str(self.prefix),
                "--systemd-dir", "/etc/systemd/system",
            ),
            (
                "--no-systemd", "--dry-run",
                "--prefix", "/var/opt/nitrofin",
                "--systemd-dir", str(self.systemd_dir),
            ),
        )
        for argumentos in casos:
            with self.subTest(argumentos=argumentos):
                resultado = self._rodar(*argumentos)
                self.assertNotEqual(resultado.returncode, 0)
                self.assertIn("--no-systemd exige", resultado.stderr)

    def test_systemctl_bin_recusa_executavel_real(self):
        systemctl_real = shutil.which("systemctl")
        self.assertIsNotNone(systemctl_real)
        resultado = self._rodar(
            "--dry-run",
            "--prefix", str(self.prefix),
            "--systemd-dir", str(self.systemd_dir),
            "--systemctl-bin", systemctl_real or "systemctl",
        )
        self.assertNotEqual(resultado.returncode, 0)
        self.assertIn("mock dentro de", resultado.stderr)

    def test_modo_de_teste_privilegiado_e_recusado(self):
        systemctl_falso = self._preparar_systemctl_falso()
        falso_id = self._preparar_id_root_falso()
        ambiente = {"PATH": f"{falso_id.parent}:{os.environ['PATH']}"}

        resultado = self._rodar(
            "--prefix", str(self.prefix),
            "--systemd-dir", str(self.systemd_dir),
            "--systemctl-bin", str(systemctl_falso),
            env=ambiente,
        )

        self.assertNotEqual(resultado.returncode, 0)
        self.assertIn("--systemctl-bin é proibido como root", resultado.stderr)
        self.assertFalse(self.prefix.exists())
        self.assertFalse(self.systemd_dir.exists())

        argumentos_sem_systemd = (
            "--prefix", str(self.prefix),
            "--systemd-dir", str(self.systemd_dir),
            "--no-systemd",
        )
        instalado = self._rodar(*argumentos_sem_systemd)
        self.assertEqual(instalado.returncode, 0, instalado.stderr)
        manifesto = self.prefix / "share" / "manifest-servico.txt"
        ambiente_root = {"PATH": f"{falso_id.parent}:{os.environ['PATH']}"}

        removido = self._rodar("--uninstall", *argumentos_sem_systemd, env=ambiente_root)

        self.assertNotEqual(removido.returncode, 0)
        self.assertIn("--uninstall --no-systemd é proibido como root", removido.stderr)
        self.assertTrue(manifesto.is_file())

    def test_uninstall_recusa_manifesto_com_unit_em_outro_diretorio(self):
        outro_systemd = self.base / "systemd-outro"
        argumentos = (
            "--prefix", str(self.prefix),
            "--systemd-dir", str(self.systemd_dir),
            "--no-systemd",
        )
        instalado = self._rodar(*argumentos)
        self.assertEqual(instalado.returncode, 0, instalado.stderr)
        binario = self.prefix / "bin" / "nitrofind"
        unit_original = self.systemd_dir / "nitrofind.service"

        removido = self._rodar(
            "--uninstall",
            "--prefix", str(self.prefix),
            "--systemd-dir", str(outro_systemd),
            "--no-systemd",
        )

        self.assertNotEqual(removido.returncode, 0)
        self.assertIn("manifesto não corresponde", removido.stderr)
        self.assertTrue(binario.is_file())
        self.assertTrue(unit_original.is_file())

    def test_uninstall_recusa_instalacao_parcial_sem_binario(self):
        argumentos = (
            "--prefix", str(self.prefix),
            "--systemd-dir", str(self.systemd_dir),
            "--no-systemd",
        )
        instalado = self._rodar(*argumentos)
        self.assertEqual(instalado.returncode, 0, instalado.stderr)
        binario = self.prefix / "bin" / "nitrofind"
        unit = self.systemd_dir / "nitrofind.service"
        manifesto = self.prefix / "share" / "manifest-servico.txt"
        libdir = self.prefix / "lib"
        binario.unlink()
        unit.unlink()

        removido = self._rodar("--uninstall", *argumentos)

        self.assertNotEqual(removido.returncode, 0)
        self.assertIn("executável nitrofind ausente", removido.stderr)
        self.assertTrue(manifesto.is_file())
        self.assertTrue(libdir.is_dir())

    def test_falha_ao_parar_servico_preserva_binario_e_unit(self):
        systemctl_falso = self._preparar_systemctl_falso()
        log_systemctl = self.base / "systemctl.log"
        argumentos = (
            "--prefix", str(self.prefix),
            "--systemd-dir", str(self.systemd_dir),
            "--systemctl-bin", str(systemctl_falso),
        )
        ambiente = {"NITROFIN_TEST_SYSTEMCTL_LOG": str(log_systemctl)}

        instalado = self._rodar(*argumentos)
        self.assertEqual(instalado.returncode, 0, instalado.stderr)
        binario = self.prefix / "bin" / "nitrofind"
        unit = self.systemd_dir / "nitrofind.service"
        self.assertTrue(binario.is_file())
        self.assertTrue(unit.is_file())

        removido = self._rodar(
            "--uninstall", *argumentos,
            env={**ambiente, "NITROFIN_FAIL_DISABLE": "1"},
        )

        self.assertNotEqual(removido.returncode, 0)
        self.assertIn("arquivos preservados", removido.stderr)
        self.assertTrue(binario.is_file())
        self.assertTrue(unit.is_file())
        chamadas = log_systemctl.read_text(encoding="utf-8").splitlines()
        self.assertEqual(chamadas[-1], "disable --now nitrofind.service")

    def test_falha_ao_restaurar_auto_preserva_binario_e_unit(self):
        systemctl_falso = self._preparar_systemctl_falso()
        log_systemctl = self.base / "systemctl.log"
        argumentos = (
            "--prefix", str(self.prefix),
            "--systemd-dir", str(self.systemd_dir),
            "--systemctl-bin", str(systemctl_falso),
        )
        ambiente = {"NITROFIN_TEST_SYSTEMCTL_LOG": str(log_systemctl)}

        instalado = self._rodar(*argumentos)
        self.assertEqual(instalado.returncode, 0, instalado.stderr)
        binario = self.prefix / "bin" / "nitrofind"
        unit = self.systemd_dir / "nitrofind.service"
        binario.write_text("#!/bin/sh\nexit 17\n", encoding="utf-8")
        binario.chmod(0o755)

        removido = self._rodar("--uninstall", *argumentos, env=ambiente)

        self.assertNotEqual(removido.returncode, 0)
        self.assertIn("retorno ao controle automático não foi confirmado", removido.stderr)
        self.assertTrue(binario.is_file())
        self.assertTrue(unit.is_file())
        chamadas = log_systemctl.read_text(encoding="utf-8").splitlines()
        self.assertEqual(chamadas[-1], "disable --now nitrofind.service")

    def test_instalar_validar_hardening_atualizar_e_remover_sem_residuos(self):
        res_inst = self._rodar(
            "--prefix", str(self.prefix),
            "--systemd-dir", str(self.systemd_dir),
            "--no-systemd",
        )
        self.assertEqual(res_inst.returncode, 0, res_inst.stderr)

        bin_daemon = self.prefix / "bin" / "nitrofind"
        unit = self.systemd_dir / "nitrofind.service"
        manifesto = self.prefix / "share" / "manifest-servico.txt"
        libdir = self.prefix / "lib" / "nitrofin"

        for esperado in (bin_daemon, unit, manifesto, libdir):
            self.assertTrue(esperado.exists(), f"Esperava existir: {esperado}")

        texto_unit = unit.read_text(encoding="utf-8")
        self.assertNotIn("@BINDIR@", texto_unit)
        self.assertIn(f"ExecStart={bin_daemon} --socket /run/nitrofin/nitrofind.sock", texto_unit)
        self.assertIn(f"ExecStopPost=-{bin_daemon} --restore-auto", texto_unit)
        for diretiva in (
            "Group=wheel",
            "ProtectSystem=strict",
            "ReadWritePaths=/sys/devices/platform/acer-wmi /run/nitrofin",
            "ProtectHome=yes",
            "PrivateTmp=yes",
            "ProtectKernelModules=yes",
            "NoNewPrivileges=yes",
            "CapabilityBoundingSet=",
            "RestrictAddressFamilies=AF_UNIX",
        ):
            self.assertIn(diretiva, texto_unit)

        # Atualização idempotente
        res_upd = self._rodar(
            "--update",
            "--prefix", str(self.prefix),
            "--systemd-dir", str(self.systemd_dir),
            "--no-systemd",
        )
        self.assertEqual(res_upd.returncode, 0, res_upd.stderr)
        self.assertTrue(bin_daemon.exists())

        # Remoção limpa sem resíduos
        res_rm = self._rodar(
            "--uninstall",
            "--prefix", str(self.prefix),
            "--systemd-dir", str(self.systemd_dir),
            "--no-systemd",
        )
        self.assertEqual(res_rm.returncode, 0, res_rm.stderr)
        restantes_prefix = list(self.prefix.rglob("*")) if self.prefix.exists() else []
        restantes_sd = list(self.systemd_dir.rglob("*")) if self.systemd_dir.exists() else []
        self.assertEqual(restantes_prefix, [], f"Resíduos no prefixo: {restantes_prefix}")
        self.assertEqual(restantes_sd, [], f"Resíduos no systemd-dir: {restantes_sd}")


if __name__ == "__main__":
    unittest.main()
