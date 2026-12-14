"""Testes de empacotamento reversível do serviço asterd em ambiente descartável."""

from pathlib import Path
import subprocess
import os
import shutil
import json
from tempfile import TemporaryDirectory
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "instalar-servico.sh"


class TesteEmpacotamentoServico(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory(prefix="aster-svc-pkg-")
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.prefix = self.base / "opt#com espaco" / "aster"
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

    def test_recusa_caminhos_na_arvore_imutavel(self):
        for proibido in ("/usr/local/aster", "/usr/bin", "/lib/aster", "/etc/aster"):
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
                "--prefix", "/var/opt/aster",
                "--systemd-dir", str(self.systemd_dir),
            ),
        )
        for argumentos in casos:
            with self.subTest(argumentos=argumentos):
                resultado = self._rodar(*argumentos)
                self.assertNotEqual(resultado.returncode, 0)
                self.assertIn("--no-systemd exige", resultado.stderr)

    def test_instalador_nao_expoe_injecao_de_systemctl(self):
        resultado = self._rodar("--systemctl-bin", "/tmp/systemctl-falso", "--dry-run")
        self.assertNotEqual(resultado.returncode, 0)
        self.assertIn("Opção desconhecida", resultado.stderr)

    def test_guards_de_privilegio_usam_euid_bash(self):
        texto = SCRIPT.read_text(encoding="utf-8")
        self.assertIn('[ "$EUID" -eq 0 ]', texto)
        self.assertIn('[ "$EUID" -ne 0 ]', texto)
        self.assertNotIn('$(id -u)', texto)
        self.assertIn('if [ "$NO_SYSTEMD" -eq 1 ]; then', texto)

    def test_tmpdir_nao_muda_raiz_descartavel(self):
        resultado = self._rodar(
            "--prefix", "/var/opt/aster",
            "--systemd-dir", "/var/opt/aster-test-units",
            "--no-systemd",
            "--dry-run",
            env={"TMPDIR": "/var/opt"},
        )
        self.assertNotEqual(resultado.returncode, 0)
        self.assertIn("--no-systemd exige", resultado.stderr)

    def test_uninstall_recusa_manifesto_com_unit_em_outro_diretorio(self):
        outro_systemd = self.base / "systemd-outro"
        argumentos = (
            "--prefix", str(self.prefix),
            "--systemd-dir", str(self.systemd_dir),
            "--no-systemd",
        )
        instalado = self._rodar(*argumentos)
        self.assertEqual(instalado.returncode, 0, instalado.stderr)
        binario = self.prefix / "bin" / "asterd"
        unit_original = self.systemd_dir / "asterd.service"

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
        binario = self.prefix / "bin" / "asterd"
        unit = self.systemd_dir / "asterd.service"
        manifesto = self.prefix / "share" / "manifest-servico.txt"
        libdir = self.prefix / "lib"
        binario.unlink()
        unit.unlink()

        removido = self._rodar("--uninstall", *argumentos)

        self.assertNotEqual(removido.returncode, 0)
        self.assertIn("executável asterd ausente", removido.stderr)
        self.assertTrue(manifesto.is_file())
        self.assertTrue(libdir.is_dir())

    def test_uninstall_confirma_parada_e_auto_antes_de_apagar(self):
        texto = SCRIPT.read_text(encoding="utf-8")
        pos_parada = texto.index('"$SYSTEMCTL_BIN" disable --now asterd.service')
        pos_auto = texto.index('"$BIN_DAEMON" --restore-auto', pos_parada)
        pos_remocao = texto.index('rm -f "$BIN_DAEMON" "$UNIT_FILE" "$MANIFEST"', pos_auto)
        self.assertLess(pos_parada, pos_auto)
        self.assertLess(pos_auto, pos_remocao)
        self.assertIn('SYSTEMCTL_BIN="/usr/bin/systemctl"', texto)

    def test_instalar_validar_hardening_atualizar_e_remover_sem_residuos(self):
        res_inst = self._rodar(
            "--prefix", str(self.prefix),
            "--systemd-dir", str(self.systemd_dir),
            "--no-systemd",
        )
        self.assertEqual(res_inst.returncode, 0, res_inst.stderr)

        bin_daemon = self.prefix / "bin" / "asterd"
        unit = self.systemd_dir / "asterd.service"
        manifesto = self.prefix / "share" / "manifest-servico.txt"
        libdir = self.prefix / "lib" / "aster"

        for esperado in (bin_daemon, unit, manifesto, libdir):
            self.assertTrue(esperado.exists(), f"Esperava existir: {esperado}")

        texto_unit = unit.read_text(encoding="utf-8")
        self.assertNotIn("@BINDIR@", texto_unit)
        self.assertIn(f"ExecStart={bin_daemon} --socket /run/aster/asterd.sock", texto_unit)
        self.assertIn(f"ExecStopPost={bin_daemon} --restore-auto", texto_unit)
        for diretiva in (
            "Group=wheel",
            "ProtectSystem=strict",
            "ReadWritePaths=/sys/devices/platform/acer-wmi /run/aster -/sys/firmware/acpi/platform_profile",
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

    def test_update_aceita_unit_aster_anterior_conhecida(self):
        argumentos = (
            "--prefix", str(self.prefix),
            "--systemd-dir", str(self.systemd_dir),
            "--no-systemd",
        )
        instalado = self._rodar(*argumentos)
        self.assertEqual(instalado.returncode, 0, instalado.stderr)

        unit = self.systemd_dir / "asterd.service"
        texto = unit.read_text(encoding="utf-8")
        linha_atual = "ReadWritePaths=/sys/devices/platform/acer-wmi /run/aster -/sys/firmware/acpi/platform_profile"
        linha_anterior = "ReadWritePaths=/sys/devices/platform/acer-wmi /run/aster"
        self.assertEqual(texto.count(linha_atual), 1)
        unit.write_text(texto.replace(linha_atual, linha_anterior), encoding="utf-8")

        atualizado = self._rodar("--update", *argumentos)

        self.assertEqual(atualizado.returncode, 0, atualizado.stderr)
        self.assertIn("Serviço asterd (update) preparado", atualizado.stdout)
        self.assertIn(linha_atual, unit.read_text(encoding="utf-8"))

    def test_update_recusa_unit_aster_customizada_sem_alterar_arquivos(self):
        argumentos = (
            "--prefix", str(self.prefix),
            "--systemd-dir", str(self.systemd_dir),
            "--no-systemd",
        )
        instalado = self._rodar(*argumentos)
        self.assertEqual(instalado.returncode, 0, instalado.stderr)

        unit = self.systemd_dir / "asterd.service"
        binario = self.prefix / "bin" / "asterd"
        texto_customizado = unit.read_text(encoding="utf-8").replace(
            "RestartSec=3\n", "RestartSec=3\nExecStartPre=/bin/true\n"
        )
        unit.write_text(texto_customizado, encoding="utf-8")
        binario_antes = binario.read_bytes()

        atualizado = self._rodar("--update", *argumentos)

        self.assertNotEqual(atualizado.returncode, 0)
        self.assertIn("instalação Aster existente incompleta ou divergente", atualizado.stderr)
        self.assertEqual(unit.read_text(encoding="utf-8"), texto_customizado)
        self.assertEqual(binario.read_bytes(), binario_antes)

    def test_update_falha_migracao_restaura_aster_apos_confirmar_legado(self):
        """Falha simulada no reload da migração não pode perder o backup Aster."""
        repo = self.base / "fixture-repo"
        (repo / "scripts").mkdir(parents=True)
        shutil.copytree(REPO_ROOT / "aster", repo / "aster")
        shutil.copytree(REPO_ROOT / "packaging", repo / "packaging")

        fake_systemd = self.base / "fake-systemd"
        fake_systemd.mkdir()
        fake_bin = self.base / "fake-bin"
        fake_bin.mkdir()
        fake_systemctl = fake_bin / "systemctl"
        fake_systemctl.write_text(
            """#!/usr/bin/env python3
import json, os, sys
state_path = os.environ['FAKE_SYSTEMCTL_STATE']
with open(state_path, encoding='utf-8') as stream:
    state = json.load(stream)
cmd = sys.argv[1]
unit = sys.argv[2] if len(sys.argv) > 2 else ''
if cmd == 'is-enabled':
    print(state['legacy_enabled'] if unit == 'nitrofind.service' else state['aster_enabled'])
elif cmd == 'is-active':
    print(state['legacy_active'] if unit == 'nitrofind.service' else state['aster_active'])
elif cmd in ('stop', 'start'):
    key = 'legacy_active' if unit == 'nitrofind.service' else 'aster_active'
    if not (cmd == 'start' and unit == 'nitrofind.service' and os.getenv('FAKE_REFUSE_LEGACY_START')):
        state[key] = 'inactive' if cmd == 'stop' else 'active'
elif cmd in ('disable', 'enable'):
    unit = sys.argv[-1]
    key = 'legacy_enabled' if unit == 'nitrofind.service' else 'aster_enabled'
    state[key] = 'disabled' if cmd == 'disable' else 'enabled'
elif cmd == 'daemon-reload':
    state['reloads'] += 1
    with open(state_path, 'w', encoding='utf-8') as stream:
        json.dump(state, stream)
    fail_at = int(os.getenv('FAKE_RELOAD_FAIL_AT', '2'))
    raise SystemExit(1 if fail_at and state['reloads'] == fail_at else 0)
else:
    raise SystemExit('unexpected fake systemctl command: ' + ' '.join(sys.argv[1:]))
with open(state_path, 'w', encoding='utf-8') as stream:
    json.dump(state, stream)
""",
            encoding="utf-8",
        )
        fake_systemctl.chmod(0o755)

        # Test-only rewrite confines all service paths and mocked systemd calls
        # to TemporaryDirectory while retaining the production transaction flow.
        script = (REPO_ROOT / "scripts" / "instalar-servico.sh").read_text(encoding="utf-8")
        script = script.replace('SYSTEMCTL_BIN="/usr/bin/systemctl"', f'SYSTEMCTL_BIN="{fake_systemctl}"')
        script = script.replace('if [ "$RESOLVED_SYSTEMD" != "/etc/systemd/system" ]; then',
                                f'if [ "$RESOLVED_SYSTEMD" != "{fake_systemd}" ]; then')
        script = script.replace(
            'if [ "$NO_SYSTEMD" -eq 0 ] && [ "$DRY_RUN" -eq 0 ] && \\\n   [ "$RESOLVED_PREFIX" != "/var/opt/aster" ]; then',
            'if false; then',
        )
        script = script.replace('LEGACY_PREFIX="/var/opt/nitrofin"', f'LEGACY_PREFIX="{self.base / "legacy-nitrofin"}"')
        script = script.replace('exec python3 -B -m aster.controle.daemon "\\$@"', 'exit 0')
        script = script.replace('EXIGIR_ROOT=1', 'EXIGIR_ROOT=0')
        script = script.replace('exigir_root=1', 'exigir_root=0')
        script = script.replace('"$par" 1;', '"$par" 0;')
        script = script.replace('"bibliotecas legadas" 1', '"bibliotecas legadas" 0')
        script = script.replace('"backup de bibliotecas legadas" 1', '"backup de bibliotecas legadas" 0')
        script = script.replace('"backup legado antes da remoção" 1', '"backup legado antes da remoção" 0')
        script = script.replace('"backup legado" 1', '"backup legado" 0')
        script = script.replace(
            'if [ "$DRY_RUN" -eq 0 ] && [ "$NO_SYSTEMD" -eq 1 ]; then',
            'if false; then',
        )
        script = script.replace(
            'if [ "$DRY_RUN" -eq 0 ] && [ "$NO_SYSTEMD" -eq 0 ] && [ "$EUID" -ne 0 ]; then',
            'if false; then',
        )
        fixture_script = repo / "scripts" / "instalar-servico.sh"
        fixture_script.write_text(script, encoding="utf-8")
        fixture_script.chmod(0o755)

        instalado = self._rodar(
            "--prefix", str(self.prefix), "--systemd-dir", str(fake_systemd), "--no-systemd"
        )
        self.assertEqual(instalado.returncode, 0, instalado.stderr)
        marcador_aster = self.prefix / "bin" / "asterd"
        marcador_aster.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        marcador_aster.chmod(0o755)
        estado = self.base / "systemctl-state.json"
        estado.write_text(
            '{"legacy_enabled":"disabled","legacy_active":"inactive",'
            '"aster_enabled":"disabled","aster_active":"inactive","reloads":0}',
            encoding="utf-8",
        )
        update_sem_legado = subprocess.run(
            ["bash", str(fixture_script), "--update", "--prefix", str(self.prefix),
             "--systemd-dir", str(fake_systemd)],
            capture_output=True, text=True, check=False,
            env={**os.environ, "FAKE_SYSTEMCTL_STATE": str(estado)},
        )
        self.assertEqual(update_sem_legado.returncode, 0, update_sem_legado.stderr)
        self.assertIn("Atualização concluída", update_sem_legado.stdout)
        self.assertFalse(list((self.prefix / "lib").glob(".aster-backup-*")))
        versao_aster_anterior = "#!/bin/sh\necho versao-anterior\nexit 0\n"
        marcador_aster.write_text(versao_aster_anterior, encoding="utf-8")
        marcador_aster.chmod(0o755)

        legacy_prefix = self.base / "legacy-nitrofin"
        legacy_bin = legacy_prefix / "bin" / "nitrofind"
        legacy_manifest = legacy_prefix / "share" / "manifest-servico.txt"
        legacy_lib = legacy_prefix / "lib" / "nitrofin"
        legacy_bin.parent.mkdir(parents=True)
        legacy_manifest.parent.mkdir(parents=True)
        legacy_lib.mkdir(parents=True)
        legacy_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        legacy_bin.chmod(0o755)
        (legacy_lib / "old-module.py").write_text("# legacy fixture\n", encoding="utf-8")
        legacy_unit = fake_systemd / "nitrofind.service"
        legacy_unit.write_text(
            "\n".join((
                "[Unit]", "Description=Nitrofin — serviço mínimo de controle seguro de ventoinhas (Acer Nitro AN515-58)",
                "After=multi-user.target", "ConditionPathExists=/sys/devices/platform/acer-wmi", "",
                "[Service]", "Type=simple", "Group=wheel",
                f"ExecStart={legacy_bin} --socket /run/nitrofin/nitrofind.sock",
                f"ExecStopPost={legacy_bin} --restore-auto", "Restart=on-failure", "RestartSec=3",
                "RuntimeDirectory=nitrofin", "RuntimeDirectoryMode=0750", "UMask=0007",
                "ProtectSystem=strict", "ReadWritePaths=/sys/devices/platform/acer-wmi /run/nitrofin",
                "ProtectHome=yes", "PrivateTmp=yes", "ProtectKernelModules=yes", "ProtectKernelLogs=yes",
                "ProtectControlGroups=yes", "NoNewPrivileges=yes", "CapabilityBoundingSet=",
                "RestrictAddressFamilies=AF_UNIX", "LockPersonality=yes", "MemoryDenyWriteExecute=yes", "",
                "[Install]", "WantedBy=multi-user.target",
            )) + "\n", encoding="utf-8"
        )
        legacy_manifest.write_text(
            f"{legacy_bin}\n{legacy_unit}\n{legacy_prefix / 'lib'}\n", encoding="utf-8"
        )
        estado.write_text(
            '{"legacy_enabled":"enabled","legacy_active":"active",'
            '"aster_enabled":"disabled","aster_active":"inactive","reloads":0}',
            encoding="utf-8",
        )

        resultado = subprocess.run(
            ["bash", str(fixture_script), "--update", "--prefix", str(self.prefix),
             "--systemd-dir", str(fake_systemd)],
            capture_output=True, text=True, check=False,
            env={**os.environ, "FAKE_SYSTEMCTL_STATE": str(estado)},
        )

        self.assertNotEqual(resultado.returncode, 0, resultado.stdout)
        self.assertIn("estado Nitrofin confirmados", resultado.stderr)
        self.assertIn("versão Aster anterior restaurada", resultado.stderr)
        self.assertEqual(marcador_aster.read_text(encoding="utf-8"), versao_aster_anterior)
        self.assertTrue(legacy_unit.is_file())
        self.assertTrue(legacy_bin.is_file())
        self.assertTrue(legacy_manifest.is_file())
        self.assertTrue((legacy_lib / "old-module.py").is_file())
        estado_final = json.loads(estado.read_text(encoding="utf-8"))
        self.assertEqual(estado_final["legacy_enabled"], "enabled")
        self.assertEqual(estado_final["legacy_active"], "active")

        # Se a recuperação não restabelecer o estado runtime anterior, a versão
        # Aster anterior não pode ser reativada nem substituir a instalação nova.
        estado.write_text(
            '{"legacy_enabled":"enabled","legacy_active":"active",'
            '"aster_enabled":"disabled","aster_active":"inactive","reloads":0}',
            encoding="utf-8",
        )
        resultado_incompleto = subprocess.run(
            ["bash", str(fixture_script), "--update", "--prefix", str(self.prefix),
             "--systemd-dir", str(fake_systemd)],
            capture_output=True, text=True, check=False,
            env={**os.environ, "FAKE_SYSTEMCTL_STATE": str(estado), "FAKE_REFUSE_LEGACY_START": "1"},
        )
        self.assertNotEqual(resultado_incompleto.returncode, 0, resultado_incompleto.stdout)
        self.assertIn("estado enabled/active confirmados", resultado_incompleto.stderr)
        self.assertNotEqual(marcador_aster.read_text(encoding="utf-8"), versao_aster_anterior)
        self.assertTrue(legacy_unit.is_file())
        self.assertTrue(legacy_bin.is_file())
        self.assertTrue(list((self.prefix / "lib").glob(".aster-backup-*")))
        self.assertTrue(list((self.prefix / "bin").glob(".asterd-backup-*")))

        # Recomeça a partir do estado preservado em fixture e deixa todas as
        # recargas simuladas passarem; a migração completa deve atravessar as
        # fases unit movida e restante do conjunto movido.
        for pasta in (self.prefix / "lib").glob(".aster-backup-*"):
            shutil.rmtree(pasta)
        for padrao, diretorio in (
            (".asterd-backup-*", self.prefix / "bin"),
            (".asterd.service-backup-*", fake_systemd),
            (".manifest-backup-*", self.prefix / "share"),
        ):
            for backup in diretorio.glob(padrao):
                backup.unlink()
        estado.write_text(
            '{"legacy_enabled":"enabled","legacy_active":"active",'
            '"aster_enabled":"disabled","aster_active":"inactive","reloads":0}',
            encoding="utf-8",
        )
        resultado_migracao_completa = subprocess.run(
            ["bash", str(fixture_script), "--update", "--prefix", str(self.prefix),
             "--systemd-dir", str(fake_systemd)],
            capture_output=True, text=True, check=False,
            env={**os.environ, "FAKE_SYSTEMCTL_STATE": str(estado), "FAKE_RELOAD_FAIL_AT": "0"},
        )
        self.assertEqual(resultado_migracao_completa.returncode, 0, resultado_migracao_completa.stderr)
        self.assertFalse(legacy_unit.exists())
        self.assertFalse(legacy_bin.exists())
        self.assertFalse(legacy_manifest.exists())
        self.assertFalse((legacy_prefix / "lib" / "nitrofin").exists())
        self.assertFalse(list((self.prefix / "lib").glob(".aster-backup-*")))
        self.assertFalse(list(fake_systemd.glob("*.aster-migration-backup-*")))


if __name__ == "__main__":
    unittest.main()
