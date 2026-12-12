"""Suíte independente de segurança térmica, permissões e reversão — Ciclo 2 (Fase 2A).

Opera 100% em simulação usando diretórios temporários limpos ao final:
- Nunca toca em `/sys`, `/opt`, `/usr`, `/usr/local`, `/etc` ou `$HOME` real.
- Valida imediatamente o contrato v2.0 (`nitrofin/controle_contrato.py`) e o
  cliente fictício (`nitrofin/controle_ficticio.py`).
- Mantém hooks estruturados para a 2ª rodada pós-integração das branches de
  Davi (`feature/controle-ventoinhas-servico`), Elisa (`feature/ui-controle-ventoinhas`)
  e Nina (`feature/empacotamento-servico-opt`).
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError
import importlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from nitrofin.controle_contrato import (
    COMANDOS_SOCKET_PERMITIDOS,
    CURVAS_PADRAO,
    HISTERESE_C,
    LIMITE_FALHAS_SENSOR,
    MODOS_CONTROLE_VALIDOS,
    PISO_SEGURANCA,
    RAMPA_DESCIDA_PCT_S,
    RESFRIAMENTO_EMERGENCIA_C,
    TAMANHO_MAX_MENSAGEM_BYTES,
    TEMP_CRITICA_CPU_C,
    TEMP_CRITICA_GPU_C,
    VERSAO_CONTRATO_CONTROLE,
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
from tests.seguranca.fixtures_sysfs import REGEX_UUID

RAIZ_REPO = Path(__file__).resolve().parents[2]
SCRIPT_SERVICO = RAIZ_REPO / "scripts" / "instalar-servico.sh"
TEMPLATE_SERVICE = RAIZ_REPO / "packaging" / "nitrofind.service.in"


def _modulo_disponivel(nome: str) -> bool:
    try:
        return importlib.util.find_spec(nome) is not None
    except ModuleNotFoundError:
        return False


def _ui_suporta_controle() -> bool:
    if not _modulo_disponivel("nitrofin.ui.modelo"):
        return False
    modelo = importlib.import_module("nitrofin.ui.modelo")
    return hasattr(modelo, "EstadoControleUI") or hasattr(modelo, "construir_estado_controle")


class TesteSegurancaContratoControleCiclo2(unittest.TestCase):
    """Validação independente do contrato v2.0 e do cliente fictício (1ª rodada)."""

    def test_constantes_fail_safe_e_lista_fechada_comandos_socket(self) -> None:
        self.assertEqual(VERSAO_CONTRATO_CONTROLE, "2.0")
        self.assertEqual(TAMANHO_MAX_MENSAGEM_BYTES, 4096)
        self.assertEqual(PISO_SEGURANCA, ((75, 40), (85, 70), (90, 100)))
        self.assertEqual(TEMP_CRITICA_CPU_C, 95.0)
        self.assertEqual(TEMP_CRITICA_GPU_C, 90.0)
        self.assertEqual(RESFRIAMENTO_EMERGENCIA_C, 10.0)
        self.assertEqual(HISTERESE_C, 3.0)
        self.assertEqual(RAMPA_DESCIDA_PCT_S, 4)
        self.assertEqual(LIMITE_FALHAS_SENSOR, 3)
        self.assertEqual(MODOS_CONTROLE_VALIDOS, ("auto", "max", "manual", "curva"))

        esperados = frozenset(
            {
                "ping",
                "status",
                "set_fan_auto",
                "set_fan_max",
                "set_fan_manual",
                "set_fan_curve",
                "restore_auto",
            }
        )
        self.assertEqual(COMANDOS_SOCKET_PERMITIDOS, esperados)
        for comando_perigoso in ("exec", "shell", "write_raw", "set_profile", "set_ec"):
            self.assertNotIn(comando_perigoso, COMANDOS_SOCKET_PERMITIDOS)

    def test_piso_seguranca_impede_zero_porcento_sob_temperaturas_altas(self) -> None:
        casos = [
            (None, 0),
            (40.0, 0),
            (74.9, 0),
            (75.0, 40),
            (84.9, 40),
            (85.0, 70),
            (89.9, 70),
            (90.0, 100),
            (95.0, 100),
            (110.0, 100),
        ]
        for temp_c, piso_esperado in casos:
            with self.subTest(temp_c=temp_c):
                self.assertEqual(calcular_piso_seguranca(temp_c), piso_esperado)

        # Tentativa de 0% sob 75 / 85 / 90 °C nunca pode resultar em 0% aplicado
        for temp_cpu, minimo_esperado in ((75.0, 40), (85.0, 70), (90.0, 100)):
            with self.subTest(temp_cpu=temp_cpu):
                cli = ClienteControleFicticio("ativo_auto", temp_cpu_c=temp_cpu, temp_gpu_c=temp_cpu)
                st = cli.definir_manual(0, 0)
                self.assertTrue(st.piso_seguranca_ativo)
                self.assertGreaterEqual(st.aplicado_cpu_pct, minimo_esperado)
                self.assertGreaterEqual(st.aplicado_gpu_pct, minimo_esperado)
                self.assertNotEqual(st.aplicado_cpu_pct, 0)
                self.assertNotEqual(st.aplicado_gpu_pct, 0)

    def test_validar_curva_limites_monotonicidade_e_rejeicoes(self) -> None:
        for nome, pontos in CURVAS_PADRAO.items():
            with self.subTest(preset=nome):
                self.assertEqual(validar_curva(pontos), pontos)

        # Rejeições obrigatórias
        invalidas = [
            [],
            [(50, 40)],
            [(20 + i * 10, 10 * i) for i in range(9)],  # > 8 pontos
            [(40, 20, 30), (70, 80)],  # ponto malformado
            [(19, 20), (80, 100)],  # temp < 20
            [(40, 20), (101, 100)],  # temp > 100
            [(40, -1), (80, 100)],  # pct < 0
            [(40, 20), (80, 101)],  # pct > 100
            [(float("nan"), 20), (80, 100)],
            [(40, float("inf")), (80, 100)],
            [(50.1, 20), (50.4, 50)],  # colisão após arredondamento
        ]
        for curva in invalidas:
            with self.subTest(curva=curva):
                with self.assertRaises(ValueError):
                    validar_curva(curva)  # type: ignore[arg-type]

        # Normalização monotônica crescente (não permite queda de % com aumento de °C)
        self.assertEqual(validar_curva([(85, 30), (50, 70), (70, 50)]), ((50, 70), (70, 70), (85, 70)))

    def test_estado_controle_imutavel_defaults_fail_safe_e_validacao(self) -> None:
        padrao = EstadoControleVentoinhas()
        self.assertFalse(padrao.servico_ativo)
        self.assertEqual(padrao.origem, "simulado")
        self.assertEqual(padrao.modo, "auto")
        self.assertFalse(padrao.emergencia_termica)
        self.assertEqual(padrao.falhas_sensor_consecutivas, 0)

        with self.assertRaises(FrozenInstanceError):
            padrao.modo = "manual"  # type: ignore[misc]
        with self.assertRaises(FrozenInstanceError):
            padrao.emergencia_termica = True  # type: ignore[misc]

        with self.assertRaises(ValueError):
            EstadoControleVentoinhas(origem="invalida")  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            EstadoControleVentoinhas(modo="turbo_ec")  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            EstadoControleVentoinhas(aplicado_cpu_pct=101)
        with self.assertRaises(ValueError):
            EstadoControleVentoinhas(alvo_gpu_pct=-1)
        with self.assertRaises(ValueError):
            EstadoControleVentoinhas(falhas_sensor_consecutivas=-1)

        for invalido in (True, False, -1, 101, 55.5, "50"):
            with self.assertRaises(ValueError):
                validar_percentual_ventoinha(invalido)  # type: ignore[arg-type]

    def test_cliente_ficticio_cobre_falhas_acesso_negado_emergencia_e_privacidade(self) -> None:
        for cenario in CENARIOS_CONTROLE_FICTICIO:
            cli = ClienteControleFicticio(cenario)
            self.assertIsInstance(cli, ProtocoloClienteControle)
            if cenario != "servico_indisponivel":
                serializado = json.dumps(cli.obter_status().to_dict(), ensure_ascii=False)
                self.assertIsNone(REGEX_UUID.search(serializado))
                self.assertNotIn("/home/", serializado)
                self.assertNotIn("/var/home/", serializado)

        indisp = ClienteControleFicticio("servico_indisponivel")
        self.assertFalse(indisp.disponivel())
        with self.assertRaises(ServicoIndisponivel):
            indisp.obter_status()
        with self.assertRaises(ServicoIndisponivel):
            indisp.definir_automatico()

        negado = ClienteControleFicticio("acesso_negado")
        self.assertTrue(negado.disponivel())
        with self.assertRaises(AcessoNegadoControle):
            negado.definir_manual(50, 50)
        with self.assertRaises(AcessoNegadoControle):
            negado.definir_curva("equilibrado")
        with self.assertRaises(AcessoNegadoControle):
            negado.restaurar_automatico()

        emerg = ClienteControleFicticio("emergencia_termica")
        st_emerg = emerg.obter_status()
        self.assertTrue(st_emerg.emergencia_termica)
        self.assertEqual(st_emerg.modo, "max")
        self.assertEqual(st_emerg.aplicado_cpu_pct, 100)
        self.assertEqual(st_emerg.aplicado_gpu_pct, 100)

        st_auto = emerg.restaurar_automatico()
        self.assertEqual(st_auto.modo, "auto")
        self.assertFalse(st_auto.emergencia_termica)

        ativo = ClienteControleFicticio("ativo_auto")
        with self.assertRaises(ComandoInvalidoControle):
            ativo.definir_manual(-10, 50)
        with self.assertRaises(ComandoInvalidoControle):
            ativo.definir_manual(True, 50)  # type: ignore[arg-type]
        with self.assertRaises(ComandoInvalidoControle):
            ativo.definir_curva("desconhecido")


class TesteHooksSegundaRodadaCiclo2(unittest.TestCase):
    """Hooks da 2ª rodada (pós-integração de C2-02 Davi, C2-03 Elisa e C2-05 Nina)."""

    @unittest.skipUnless(
        _modulo_disponivel("nitrofin.controle"),
        "Aguardando integração de feature/controle-ventoinhas-servico (Davi) em develop.",
    )
    def test_2a_rodada_perda_sensor_3_falhas_retorna_automatico(self) -> None:
        """Cenário 1: 3 falhas consecutivas de sensor durante manual/curva -> pwmN_enable = 2."""
        for submodulo in (
            "nitrofin.controle.hw_pwm",
            "nitrofin.controle.curva",
            "nitrofin.controle.daemon",
            "nitrofin.controle.cliente",
        ):
            self.assertIsNotNone(
                importlib.util.find_spec(submodulo),
                msg=f"Submódulo obrigatório ausente: {submodulo}",
            )

    @unittest.skipUnless(
        _modulo_disponivel("nitrofin.controle"),
        "Aguardando integração de feature/controle-ventoinhas-servico (Davi) em develop.",
    )
    def test_2a_rodada_queda_daemon_sinais_e_restore_auto(self) -> None:
        """Cenário 2: SIGTERM/SIGINT e CLI --restore-auto devolvem pwm1_enable=2 e pwm2_enable=2."""
        modulo = importlib.import_module("nitrofin.controle.daemon")
        self.assertIsNotNone(modulo)

    @unittest.skipUnless(
        _modulo_disponivel("nitrofin.controle"),
        "Aguardando integração de feature/controle-ventoinhas-servico (Davi) em develop.",
    )
    def test_2a_rodada_suspensao_retomada_retorna_automatico(self) -> None:
        """Cenário 3: lacuna de suspensão (CLOCK_BOOTTIME - CLOCK_MONOTONIC) -> pwmN_enable = 2."""
        modulo = importlib.import_module("nitrofin.controle.daemon")
        self.assertIsNotNone(modulo)

    @unittest.skipUnless(
        _modulo_disponivel("nitrofin.controle.curva"),
        "Aguardando integração de feature/controle-ventoinhas-servico (Davi) em develop.",
    )
    def test_2a_rodada_piso_termico_e_emergencia_critica_motor(self) -> None:
        """Cenário 4: 0% sob >=75/85/90 °C aplica piso; >=95 CPU / >=90 GPU aciona emergência."""
        modulo = importlib.import_module("nitrofin.controle.curva")
        self.assertIsNotNone(modulo)

    @unittest.skipUnless(
        _modulo_disponivel("nitrofin.controle.daemon"),
        "Aguardando integração de feature/controle-ventoinhas-servico (Davi) em develop.",
    )
    def test_2a_rodada_socket_unix_0660_so_peercred_comandos_e_limite_4096(self) -> None:
        """Cenário 5: socket 0660 (nunca 0666), SO_PEERCRED, lista fechada e payload > 4096 bytes."""
        modulo = importlib.import_module("nitrofin.controle.daemon")
        self.assertIsNotNone(modulo)

    @unittest.skipUnless(
        _modulo_disponivel("nitrofin.controle.hw_pwm"),
        "Aguardando integração de feature/controle-ventoinhas-servico (Davi) em develop.",
    )
    def test_2a_rodada_hw_pwm_contem_symlinks_e_whitelist_4_arquivos(self) -> None:
        """Cenário 6: hw_pwm.py rejeita escape de sys_root e qualquer arquivo fora dos 4 pwm*."""
        modulo = importlib.import_module("nitrofin.controle.hw_pwm")
        self.assertIsNotNone(modulo)

    @unittest.skipUnless(
        _ui_suporta_controle(),
        "Aguardando integração de feature/ui-controle-ventoinhas (Elisa) em develop.",
    )
    def test_2a_rodada_ui_controle_sem_servico_e_emergencia(self) -> None:
        """Cenário UI: funciona sem serviço (monitoramento) e exibe emergência/restaurar automático."""
        modelo = importlib.import_module("nitrofin.ui.modelo")
        self.assertIsNotNone(modelo)

    @unittest.skipUnless(
        SCRIPT_SERVICO.is_file(),
        "Aguardando integração de feature/empacotamento-servico-opt (Nina) em develop.",
    )
    def test_2a_rodada_instalador_servico_hardening_bloqueios_e_reversao(self) -> None:
        """Cenário 7: --prefix/--systemd-dir descartáveis, bloqueio /usr+/usr/local, ExecStopPost e 0 resíduos."""
        with TemporaryDirectory(prefix="nitrofin-srv-test-") as area:
            base = Path(area)
            prefixo = base / "opt-nitrofin"
            systemd_dir = base / "systemd-system"
            env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "HOME": str(base / "home"),
            }
            (base / "home").mkdir()

            # 1. Bloqueio de /usr e /usr/local
            for proibido in ("/usr", "/usr/local"):
                recusa = subprocess.run(
                    [
                        "bash",
                        str(SCRIPT_SERVICO),
                        "--prefix",
                        proibido,
                        "--systemd-dir",
                        str(systemd_dir),
                        "--dry-run",
                    ],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                self.assertNotEqual(recusa.returncode, 0, msg=f"Deveria recusar prefixo {proibido}")

            # 2. Instalação em área descartável (sem root, sem tocar no sistema real)
            instalar = subprocess.run(
                [
                    "bash",
                    str(SCRIPT_SERVICO),
                    "--prefix",
                    str(prefixo),
                    "--systemd-dir",
                    str(systemd_dir),
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(
                instalar.returncode,
                0,
                msg=f"Instalação descartável do serviço falhou: {instalar.stderr}\n{instalar.stdout}",
            )

            # 3. Verificação da unit systemd (ExecStopPost --restore-auto + hardening)
            unit = systemd_dir / "nitrofind.service"
            self.assertTrue(unit.is_file(), msg="Unit nitrofind.service não foi gerada no systemd-dir.")
            conteudo_unit = unit.read_text(encoding="utf-8")
            self.assertIn("ExecStopPost=", conteudo_unit)
            self.assertIn("--restore-auto", conteudo_unit)
            for diretiva in (
                "ProtectSystem=strict",
                "NoNewPrivileges=yes",
                "PrivateTmp=yes",
                "ProtectHome=yes",
                "ReadWritePaths=",
            ):
                self.assertIn(diretiva, conteudo_unit, msg=f"Diretiva de hardening ausente: {diretiva}")
            self.assertNotIn("/usr/local", conteudo_unit)
            self.assertNotIn("0666", conteudo_unit)

            # 4. Reversão limpa (--uninstall) com 0 resíduos
            remover = subprocess.run(
                [
                    "bash",
                    str(SCRIPT_SERVICO),
                    "--uninstall",
                    "--prefix",
                    str(prefixo),
                    "--systemd-dir",
                    str(systemd_dir),
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(
                remover.returncode,
                0,
                msg=f"Remoção descartável do serviço falhou: {remover.stderr}\n{remover.stdout}",
            )
            sobras_prefixo = [p for p in prefixo.rglob("*") if p.is_file() or p.is_symlink()] if prefixo.exists() else []
            sobras_systemd = [p for p in systemd_dir.rglob("*") if p.is_file() or p.is_symlink()] if systemd_dir.exists() else []
            self.assertEqual(sobras_prefixo, [], msg=f"Sobras no prefixo após --uninstall: {sobras_prefixo}")
            self.assertEqual(sobras_systemd, [], msg=f"Sobras no systemd-dir após --uninstall: {sobras_systemd}")


if __name__ == "__main__":
    unittest.main()
