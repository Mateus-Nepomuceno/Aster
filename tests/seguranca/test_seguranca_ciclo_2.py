"""Suíte independente de segurança térmica, permissões e reversão — Ciclo 2 (Fase 2A).

Opera 100% em simulação usando diretórios temporários limpos ao final:
- Nunca toca em `/sys`, `/opt`, `/usr`, `/usr/local`, `/etc` ou `$HOME` real.
- Valida o contrato v2.0, o cliente fictício, o motor PWM/curvas/daemon `asterd`,
  o modelo de controle da UI GNOME (`aster.ui.modelo_controle`) e o empacotamento
  reversível do serviço (`scripts/instalar-servico.sh` + `packaging/asterd.service.in`).
"""

from __future__ import annotations

import ast
from dataclasses import FrozenInstanceError
import json
import os
from pathlib import Path
import signal
import socket
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest

from aster.controle import (
    ControladorPwmAcer,
    ControladorVentoinhas,
    ClienteControleSocket,
    MotorCurvaTermica,
    ServidorSocketAsterd,
)
from aster.controle_contrato import (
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
    ErroControle,
    EstadoControleVentoinhas,
    ProtocoloClienteControle,
    ServicoIndisponivel,
    calcular_piso_seguranca,
    validar_curva,
    validar_percentual_ventoinha,
)
from aster.controle_ficticio import CENARIOS_CONTROLE_FICTICIO, ClienteControleFicticio
from aster.ui.modelo_controle import (
    construir_estado_controle,
    construir_estado_controle_sem_servico,
    marcar_erro_controle,
)
from tests.seguranca.fixtures_sysfs import (
    MARCADOR_FORA_SYSFS,
    REGEX_UUID,
    ArvoreSysfsFicticia,
)

RAIZ_REPO = Path(__file__).resolve().parents[2]
SCRIPT_SERVICO = RAIZ_REPO / "scripts" / "instalar-servico.sh"
TEMPLATE_SERVICE = RAIZ_REPO / "packaging" / "asterd.service.in"
ARQUIVO_HW_PWM = RAIZ_REPO / "aster" / "controle" / "hw_pwm.py"
E_ROOT = os.geteuid() == 0


def _popular_sysfs_pwm(
    arvore: ArvoreSysfsFicticia,
    *,
    indice_hwmon: int = 12,
    temp_cpu_mc: int = 60000,
    temp_gpu_mc: int | None = 55000,
    pwm1: int = 127,
    pwm2: int = 127,
    pwm1_enable: int = 2,
    pwm2_enable: int = 2,
    dgpu_estado: str = "active",
) -> Path:
    arvore.popular_acer_completo(
        indice_hwmon=indice_hwmon,
        temp_cpu_mc=temp_cpu_mc,
        temp_gpu_mc=temp_gpu_mc,
        dgpu_estado=dgpu_estado,
    )
    hwmon = arvore.raiz / "class" / "hwmon" / f"hwmon{indice_hwmon}"
    (hwmon / "pwm1").write_text(f"{pwm1}\n", encoding="ascii")
    (hwmon / "pwm2").write_text(f"{pwm2}\n", encoding="ascii")
    (hwmon / "pwm1_enable").write_text(f"{pwm1_enable}\n", encoding="ascii")
    (hwmon / "pwm2_enable").write_text(f"{pwm2_enable}\n", encoding="ascii")
    return hwmon


def _enviar_bruto_socket(socket_path: Path, dados: bytes) -> dict:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(3.0)
        sock.connect(str(socket_path))
        sock.sendall(dados)
        buf = bytearray()
        while len(buf) < 8192:
            pedaco = sock.recv(1024)
            if not pedaco:
                break
            buf.extend(pedaco)
            if b"\n" in pedaco:
                break
    return json.loads(bytes(buf).decode("utf-8").strip())


class TesteSegurancaContratoControleCiclo2(unittest.TestCase):
    """Validação independente do contrato v2.0 e do cliente fictício."""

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

    def test_piso_seguranca_impede_zero_porcento_e_trata_nan_fail_safe(self) -> None:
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
            (float("nan"), 100),
            (float("inf"), 100),
        ]
        for temp_c, piso_esperado in casos:
            with self.subTest(temp_c=temp_c):
                self.assertEqual(calcular_piso_seguranca(temp_c), piso_esperado)

        for temp_cpu, minimo_esperado in ((75.0, 40), (85.0, 70), (90.0, 100)):
            with self.subTest(temp_cpu=temp_cpu):
                cli = ClienteControleFicticio("ativo_auto", temp_cpu_c=temp_cpu, temp_gpu_c=temp_cpu)
                st = cli.definir_manual(0, 0)
                self.assertTrue(st.piso_seguranca_ativo)
                self.assertGreaterEqual(st.aplicado_cpu_pct, minimo_esperado)
                self.assertGreaterEqual(st.aplicado_gpu_pct, minimo_esperado)

    def test_validar_curva_limites_monotonicidade_e_rejeicao_bool(self) -> None:
        for nome, pontos in CURVAS_PADRAO.items():
            with self.subTest(preset=nome):
                self.assertEqual(validar_curva(pontos), pontos)

        invalidas = [
            [],
            [(50, 40)],
            [(20 + i * 10, 10 * i) for i in range(9)],
            [(40, 20, 30), (70, 80)],
            [(19, 20), (80, 100)],
            [(40, 20), (101, 100)],
            [(40, -1), (80, 100)],
            [(40, 20), (80, 101)],
            [(45, False), (75, True)],
            [(float("nan"), 20), (80, 100)],
            [(40, float("inf")), (80, 100)],
            [(50.1, 20), (50.4, 50)],
        ]
        for curva in invalidas:
            with self.subTest(curva=curva):
                with self.assertRaises(ValueError):
                    validar_curva(curva)  # type: ignore[arg-type]

        self.assertEqual(validar_curva([(85, 30), (50, 70), (70, 50)]), ((50, 70), (70, 70), (85, 70)))

    def test_estado_controle_imutavel_defaults_fail_safe_e_coerencia(self) -> None:
        padrao = EstadoControleVentoinhas()
        self.assertFalse(padrao.servico_ativo)
        self.assertEqual(padrao.origem, "simulado")
        self.assertEqual(padrao.modo, "auto")
        self.assertFalse(padrao.emergencia_termica)
        self.assertEqual(padrao.falhas_sensor_consecutivas, 0)

        with self.assertRaises(FrozenInstanceError):
            padrao.modo = "manual"  # type: ignore[misc]

        for kwargs in (
            {"origem": "invalida"},
            {"modo": "turbo_ec"},
            {"aplicado_cpu_pct": 101},
            {"alvo_gpu_pct": -1},
            {"falhas_sensor_consecutivas": -1},
            {"falhas_sensor_consecutivas": True},
            {"servico_ativo": False, "modo": "manual"},
            {"servico_ativo": True, "modo": "manual", "emergencia_termica": True},
            {"servico_ativo": True, "modo": "max", "emergencia_termica": True, "aplicado_cpu_pct": 50},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    EstadoControleVentoinhas(**kwargs)  # type: ignore[arg-type]

        for invalido in (True, False, -1, 101, 55.5, "50"):
            with self.assertRaises(ValueError):
                validar_percentual_ventoinha(invalido)  # type: ignore[arg-type]

    def test_cliente_ficticio_preserva_emergencia_e_privacidade(self) -> None:
        for cenario in CENARIOS_CONTROLE_FICTICIO:
            cli = ClienteControleFicticio(cenario)
            self.assertIsInstance(cli, ProtocoloClienteControle)
            if cenario != "servico_indisponivel":
                serializado = json.dumps(cli.obter_status().to_dict(), ensure_ascii=False)
                self.assertIsNone(REGEX_UUID.search(serializado))
                self.assertNotIn("/home/", serializado)
                self.assertNotIn("/var/home/", serializado)

        emerg = ClienteControleFicticio("emergencia_termica")
        st_manual = emerg.definir_manual(0, 0)
        self.assertTrue(st_manual.emergencia_termica)
        self.assertEqual(st_manual.modo, "max")
        self.assertEqual(st_manual.aplicado_cpu_pct, 100)
        self.assertEqual(st_manual.aplicado_gpu_pct, 100)

        st_curva = emerg.definir_curva("silencioso")
        self.assertTrue(st_curva.emergencia_termica)
        self.assertEqual(st_curva.modo, "max")

        st_auto = emerg.restaurar_automatico()
        self.assertEqual(st_auto.modo, "auto")
        self.assertFalse(st_auto.emergencia_termica)


class TesteSegurancaIntegradaCiclo2(unittest.TestCase):
    """Validação independente da 2ª rodada (motor PWM, daemon, socket, UI e instalador)."""

    def test_2a_rodada_perda_sensor_3_falhas_retorna_automatico(self) -> None:
        """Cenário 1: 3 falhas consecutivas de sensor durante manual/curva -> pwmN_enable = 2."""
        with ArvoreSysfsFicticia() as arvore:
            hwmon = _popular_sysfs_pwm(arvore, temp_cpu_mc=60000, temp_gpu_mc=55000)
            ctrl = ControladorVentoinhas(arvore.raiz, permitir_fallback_cpu=False)
            ctrl.inicializar_automatico()
            ctrl.definir_manual(40, 40)
            self.assertEqual((hwmon / "pwm1_enable").read_text().strip(), "1")
            self.assertEqual((hwmon / "pwm2_enable").read_text().strip(), "1")

            # Remove sensor de CPU simulando perda súbita de telemetria
            (hwmon / "temp1_input").unlink()
            st1 = ctrl.ciclo_controle()
            self.assertEqual(st1.falhas_sensor_consecutivas, 1)
            self.assertEqual(st1.modo, "manual")
            st2 = ctrl.ciclo_controle()
            self.assertEqual(st2.falhas_sensor_consecutivas, 2)
            self.assertEqual(st2.modo, "manual")
            st3 = ctrl.ciclo_controle()
            self.assertEqual(st3.modo, "auto")
            self.assertEqual(st3.falhas_sensor_consecutivas, 3)
            self.assertEqual((hwmon / "pwm1_enable").read_text().strip(), "2")
            self.assertEqual((hwmon / "pwm2_enable").read_text().strip(), "2")

    def test_2a_rodada_queda_daemon_sinais_e_restore_auto(self) -> None:
        """Cenário 2: SIGTERM real no processo daemon + CLI --restore-auto devolvem pwmN_enable = 2."""
        with ArvoreSysfsFicticia() as arvore, TemporaryDirectory(prefix="aster-sock-") as sdir:
            hwmon = _popular_sysfs_pwm(arvore, temp_cpu_mc=58000, temp_gpu_mc=52000)
            sock_path = Path(sdir) / "asterd.sock"

            with subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "aster.controle.daemon",
                    "--sys-root",
                    str(arvore.raiz),
                    "--socket",
                    str(sock_path),
                    "--allow-uid",
                    str(os.geteuid()),
                    "--allow-groups",
                    "",
                    "--intervalo",
                    "0.2",
                ],
                cwd=str(RAIZ_REPO),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            ) as proc:
                try:
                    prazo = time.monotonic() + 5.0
                    while time.monotonic() < prazo and not sock_path.exists():
                        time.sleep(0.05)
                    self.assertTrue(sock_path.exists(), "Daemon não criou o socket no prazo.")

                    cli = ClienteControleSocket(sock_path)
                    cli.definir_manual(45, 50)
                    self.assertEqual((hwmon / "pwm1_enable").read_text().strip(), "1")
                    self.assertEqual((hwmon / "pwm2_enable").read_text().strip(), "1")

                    proc.send_signal(signal.SIGTERM)
                    proc.wait(timeout=5.0)
                    self.assertEqual(proc.returncode, 0)
                    self.assertEqual((hwmon / "pwm1_enable").read_text().strip(), "2")
                    self.assertEqual((hwmon / "pwm2_enable").read_text().strip(), "2")
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait(timeout=2.0)

            # Simula processo morto abruptamente deixando pwmN_enable=1 e aciona --restore-auto
            (hwmon / "pwm1_enable").write_text("1\n", encoding="ascii")
            (hwmon / "pwm2_enable").write_text("1\n", encoding="ascii")
            res = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "aster.controle.daemon",
                    "--sys-root",
                    str(arvore.raiz),
                    "--restore-auto",
                ],
                cwd=str(RAIZ_REPO),
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            self.assertEqual(res.returncode, 0, msg=res.stderr)
            self.assertEqual((hwmon / "pwm1_enable").read_text().strip(), "2")
            self.assertEqual((hwmon / "pwm2_enable").read_text().strip(), "2")

    def test_2a_rodada_suspensao_retomada_retorna_automatico(self) -> None:
        """Cenário 3: lacuna de suspensão (CLOCK_BOOTTIME - CLOCK_MONOTONIC) -> pwmN_enable = 2."""
        mono = [100.0]
        boot = [100.0]
        with ArvoreSysfsFicticia() as arvore:
            hwmon = _popular_sysfs_pwm(arvore, temp_cpu_mc=58000, temp_gpu_mc=52000)
            ctrl = ControladorVentoinhas(
                arvore.raiz,
                relogio_monotonico=lambda: mono[0],
                relogio_boottime=lambda: boot[0],
                limiar_suspensao_s=5.0,
                permitir_fallback_cpu=False,
            )
            ctrl.inicializar_automatico()
            ctrl.definir_curva(preset="equilibrado")
            self.assertEqual((hwmon / "pwm1_enable").read_text().strip(), "1")

            # Simula suspensão de 60 segundos (boottime avança 60s além do monotonic)
            mono[0] += 1.0
            boot[0] += 61.0
            st = ctrl.ciclo_controle()
            self.assertEqual(st.modo, "auto")
            self.assertIn("Suspensão", st.ultimo_evento)
            self.assertEqual((hwmon / "pwm1_enable").read_text().strip(), "2")
            self.assertEqual((hwmon / "pwm2_enable").read_text().strip(), "2")

    def test_2a_rodada_piso_termico_e_emergencia_critica_motor(self) -> None:
        """Cenário 4: 0% sob >=75/85/90 °C aplica piso; >=95 CPU / >=90 GPU aciona emergência com saída -10 °C."""
        motor = MotorCurvaTermica()
        for temp_c, minimo in ((75.0, 40), (85.0, 70), (90.0, 100)):
            with self.subTest(temp_c=temp_c):
                motor.resetar()
                dec = motor.avaliar_manual(0, 0, temp_c, 50.0, instante_s=1.0)
                self.assertTrue(dec.piso_seguranca_ativo)
                self.assertEqual(dec.aplicado_cpu_pct, minimo)

        # Emergência crítica CPU >= 95 °C e resfriamento obrigatório de 10 °C (<= 85 °C)
        motor.resetar()
        d_crit = motor.avaliar_manual(0, 0, 95.0, 60.0, instante_s=1.0)
        self.assertTrue(d_crit.emergencia_termica)
        self.assertEqual(d_crit.aplicado_cpu_pct, 100)
        self.assertEqual(d_crit.aplicado_gpu_pct, 100)

        d_ainda = motor.avaliar_manual(0, 0, 86.0, 60.0, instante_s=2.0)
        self.assertTrue(d_ainda.emergencia_termica, "Não deve sair da emergência antes de cair 10 °C.")
        self.assertEqual(d_ainda.aplicado_cpu_pct, 100)

        d_ok = motor.avaliar_manual(0, 0, 85.0, 60.0, instante_s=3.0)
        self.assertFalse(d_ok.emergencia_termica)
        self.assertEqual(d_ok.aplicado_cpu_pct, 70)  # piso de 85 °C continua ativo

        # Emergência crítica GPU >= 90 °C (saída <= 80 °C)
        motor.resetar()
        d_gpu = motor.avaliar_manual(0, 0, 60.0, 90.0, instante_s=1.0)
        self.assertTrue(d_gpu.emergencia_termica)
        d_gpu_ainda = motor.avaliar_manual(0, 0, 60.0, 81.0, instante_s=2.0)
        self.assertTrue(d_gpu_ainda.emergencia_termica)
        d_gpu_ok = motor.avaliar_manual(0, 0, 60.0, 80.0, instante_s=3.0)
        self.assertFalse(d_gpu_ok.emergencia_termica)

    def test_2a_rodada_socket_unix_0660_so_peercred_comandos_e_limite_4096(self) -> None:
        """Cenário 5: socket 0660 (nunca 0666), SO_PEERCRED, lista fechada e payload > 4096 bytes."""
        with ArvoreSysfsFicticia() as arvore, TemporaryDirectory(prefix="aster-sock-sec-") as sdir:
            _popular_sysfs_pwm(arvore)
            sock_dir = Path(sdir) / "run"
            sock_path = sock_dir / "asterd.sock"
            ctrl = ControladorVentoinhas(arvore.raiz, permitir_fallback_cpu=False)

            # 1. Servidor sem UID/grupo autorizado -> SO_PEERCRED deve negar acesso (exceto root)
            srv_negado = ServidorSocketAsterd(
                sock_path,
                ctrl,
                grupos_autorizados=(),
                uids_autorizados=(),
                intervalo_ciclo_s=0.5,
            )
            t1 = threading.Thread(target=srv_negado.servir_para_sempre, daemon=True)
            t1.start()
            try:
                self.assertTrue(srv_negado.aguardar_pronto(3.0))
                modo_sock = stat.S_IMODE(sock_path.lstat().st_mode)
                modo_dir = stat.S_IMODE(sock_dir.stat().st_mode)
                self.assertEqual(modo_sock, 0o660, f"Socket deve ser 0660, obtido {oct(modo_sock)}")
                self.assertEqual(modo_dir, 0o750, f"Diretório do socket deve ser 0750, obtido {oct(modo_dir)}")
                self.assertFalse(bool(modo_sock & stat.S_IWOTH))

                if not E_ROOT:
                    resp = _enviar_bruto_socket(sock_path, b'{"cmd":"ping"}\n')
                    self.assertFalse(resp["ok"])
                    self.assertEqual(resp["codigo"], "acesso_negado")
            finally:
                srv_negado.parar()
                t1.join(timeout=3.0)

            # 2. Servidor autorizando apenas o UID de teste -> lista fechada + limite 4096 bytes
            srv_ok = ServidorSocketAsterd(
                sock_path,
                ctrl,
                grupos_autorizados=(),
                uids_autorizados=(os.geteuid(),),
                intervalo_ciclo_s=0.5,
            )
            t2 = threading.Thread(target=srv_ok.servir_para_sempre, daemon=True)
            t2.start()
            try:
                self.assertTrue(srv_ok.aguardar_pronto(3.0))
                resp_cmd = _enviar_bruto_socket(sock_path, b'{"cmd":"shell_exec","args":{"sh":"id"}}\n')
                self.assertFalse(resp_cmd["ok"])
                self.assertEqual(resp_cmd["codigo"], "comando_invalido")

                gigante = b'{"cmd":"ping","pad":"' + (b"A" * (TAMANHO_MAX_MENSAGEM_BYTES + 200)) + b'"}\n'
                resp_big = _enviar_bruto_socket(sock_path, gigante)
                self.assertFalse(resp_big["ok"])
                self.assertEqual(resp_big["codigo"], "comando_invalido")
            finally:
                srv_ok.parar()
                t2.join(timeout=3.0)

    def test_2a_rodada_hw_pwm_contem_symlinks_e_whitelist_4_arquivos(self) -> None:
        """Cenário 6: hw_pwm.py rejeita escape de sys_root e qualquer arquivo fora dos 4 pwm*."""
        with ArvoreSysfsFicticia() as arvore:
            hwmon = _popular_sysfs_pwm(arvore)
            pwm = ControladorPwmAcer(arvore.raiz)

            # Qualquer arquivo fora da lista fechada de 4 pwm* é rejeitado
            for proibido in ("fan1_input", "temp1_input", "name", "../pwm1", "pwm3", "pwm1_enable/x"):
                with self.subTest(arquivo=proibido):
                    with self.assertRaises(ComandoInvalidoControle):
                        pwm._validar_alvo_escrita(hwmon, proibido)

            # Symlink em pwm1 apontando para arquivo externo fora de sys_root é rejeitado sem gravar
            externo = arvore.criar_arquivo_externo("alvo_externo.txt", MARCADOR_FORA_SYSFS)
            arvore.criar_symlink("class/hwmon/hwmon12/pwm1", externo)
            with self.assertRaises(ErroControle):
                pwm.aplicar_manual(50, 50)
            self.assertEqual(externo.read_text(encoding="utf-8"), MARCADOR_FORA_SYSFS)

    def test_2a_rodada_ui_controle_sem_servico_emergencia_e_falha_restauracao(self) -> None:
        """Cenário 8 (UI): degradação sem serviço, emergência e comunicação explícita de falha."""
        sem_srv = construir_estado_controle_sem_servico()
        self.assertFalse(sem_srv.servico_ativo)
        self.assertFalse(sem_srv.controles_habilitados)
        self.assertEqual(sem_srv.modo, "auto")

        emerg_bruto = ClienteControleFicticio("emergencia_termica").obter_status()
        emerg_ui = construir_estado_controle(emerg_bruto)
        self.assertTrue(emerg_ui.emergencia_termica)
        self.assertTrue(emerg_ui.mostrar_destaque_restaurar)
        self.assertIn("100%", emerg_ui.emergencia_texto or "")

        # Uma falha de comunicação invalida o último modo do serviço; a UI mostra
        # auto apenas como valor neutro, com o estado explicitamente não confirmado.
        erro_ui = marcar_erro_controle(emerg_ui, ErroControle("Falha ao escrever pwm1_enable=2"))
        self.assertIn("Falha ao escrever pwm1_enable=2", erro_ui.erro_controle or "")
        self.assertEqual(erro_ui.modo, "auto")
        self.assertEqual(erro_ui.modo_texto, "Indisponível (estado não confirmado)")
        self.assertFalse(erro_ui.estado_confirmado)
        self.assertFalse(erro_ui.servico_ativo)
        self.assertFalse(erro_ui.controles_habilitados)
        # A falha não muta nem apaga a evidência do status de emergência recebido
        # antes dela; já o novo estado não apresenta como atual dado sem confirmação.
        self.assertTrue(emerg_ui.emergencia_termica)
        self.assertIn("100%", emerg_ui.emergencia_texto or "")

    def test_2a_rodada_instalador_servico_hardening_bloqueios_e_reversao(self) -> None:
        """Cenário 7: --prefix/--systemd-dir descartáveis, bloqueio /usr+/usr/local, ExecStopPost e 0 resíduos."""
        self.assertTrue(SCRIPT_SERVICO.is_file(), "scripts/instalar-servico.sh ausente.")
        with TemporaryDirectory(prefix="aster-srv-test-") as area:
            base = Path(area)
            prefixo = base / "opt-aster"
            systemd_dir = base / "systemd-system"
            env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "HOME": str(base / "home"),
            }
            (base / "home").mkdir()

            for proibido in ("/usr", "/usr/local", "/etc"):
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

            unit = systemd_dir / "asterd.service"
            self.assertTrue(unit.is_file(), msg="Unit asterd.service não foi gerada no systemd-dir.")
            conteudo_unit = unit.read_text(encoding="utf-8")
            self.assertIn("ExecStopPost=", conteudo_unit)
            self.assertIn("--restore-auto", conteudo_unit)
            for diretiva in (
                "ProtectSystem=strict",
                "NoNewPrivileges=yes",
                "PrivateTmp=yes",
                "ProtectHome=yes",
                "ReadWritePaths=",
                "RuntimeDirectory=aster",
                "RuntimeDirectoryMode=0750",
                "UMask=0007",
                "CapabilityBoundingSet=",
                "RestrictAddressFamilies=AF_UNIX",
            ):
                self.assertIn(diretiva, conteudo_unit, msg=f"Diretiva de hardening ausente: {diretiva}")
            self.assertNotIn("/usr/local", conteudo_unit)
            self.assertNotIn("0666", conteudo_unit)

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


class TesteRegressoesBloqueantesFase2A(unittest.TestCase):
    """Testes de regressão dos 4 achados bloqueantes identificados na 2ª rodada da Fase 2A."""

    @unittest.skipIf(E_ROOT, "Permissão 0444 em pwm1_enable é ignorada quando executado como root.")
    def test_regressao_bloq01_restore_auto_propaga_falha_hardware_e_nao_finge_auto(self) -> None:
        """C2-BLOQ-01: restore_auto via socket NÃO pode retornar ok=True / modo='auto' se a escrita falhar."""
        with ArvoreSysfsFicticia() as arvore, TemporaryDirectory(prefix="aster-b01-") as sdir:
            hwmon = _popular_sysfs_pwm(arvore, temp_cpu_mc=60000, temp_gpu_mc=55000)
            sock_path = Path(sdir) / "asterd.sock"
            ctrl = ControladorVentoinhas(arvore.raiz, permitir_fallback_cpu=False)
            srv = ServidorSocketAsterd(
                sock_path,
                ctrl,
                grupos_autorizados=(),
                uids_autorizados=(os.geteuid(),),
                intervalo_ciclo_s=5.0,
            )
            falhas_thread: list[ErroControle] = []

            def servir_e_capturar_erro() -> None:
                try:
                    srv.servir_para_sempre()
                except ErroControle as exc:
                    # A restauração falha intencionalmente neste fixture; capture a
                    # exceção esperada para que não pareça uma falha não tratada da thread.
                    falhas_thread.append(exc)

            t = threading.Thread(target=servir_e_capturar_erro, daemon=True)
            t.start()
            try:
                self.assertTrue(srv.aguardar_pronto(3.0))
                cli = ClienteControleSocket(sock_path)
                cli.definir_manual(50, 50)

                # Simula falha de escrita ao tentar restaurar automático (ex.: EACCES em pwm1_enable)
                arvore.definir_permissao("class/hwmon/hwmon12/pwm1_enable", 0o444)
                with self.assertRaises(
                    ErroControle,
                    msg=(
                        "C2-BLOQ-01: restore_auto silenciou falha de escrita em pwm1_enable "
                        "e retornou modo='auto' como se a restauração tivesse funcionado."
                    ),
                ):
                    cli.restaurar_automatico()
                self.assertEqual((hwmon / "pwm1_enable").read_text().strip(), "1")
            finally:
                srv.parar()
                t.join(timeout=3.0)
            self.assertFalse(t.is_alive(), "Thread do daemon não encerrou após falha de restore-auto.")
            self.assertEqual(len(falhas_thread), 1, "A falha esperada de restore-auto não foi propagada pela thread.")
            self.assertIn("Falha parcial ao restaurar modo automático", str(falhas_thread[0]))

    @unittest.skipIf(E_ROOT, "Permissão 0444 em pwm2_enable é ignorada quando executado como root.")
    def test_regressao_bloq02_falha_parcial_manual_nao_dessincroniza_nem_deixa_pwm_preso(self) -> None:
        """C2-BLOQ-02: falha parcial em definir_manual não pode deixar pwm1_enable=1 nem _modo_configurado='manual'."""
        with ArvoreSysfsFicticia() as arvore:
            hwmon = _popular_sysfs_pwm(arvore, temp_cpu_mc=60000, temp_gpu_mc=55000)
            ctrl = ControladorVentoinhas(arvore.raiz, permitir_fallback_cpu=False)
            ctrl.inicializar_automatico()

            # Permite escrever pwm1/pwm2/pwm1_enable, mas bloqueia pwm2_enable simulando falha parcial
            arvore.definir_permissao("class/hwmon/hwmon12/pwm2_enable", 0o444)
            with self.assertRaises(ErroControle):
                ctrl.definir_manual(50, 50)

            self.assertEqual(
                ctrl._modo_configurado,
                "auto",
                msg="C2-BLOQ-02: _modo_configurado ficou preso em 'manual' após falha na escrita PWM.",
            )
            self.assertEqual(
                (hwmon / "pwm1_enable").read_text().strip(),
                "2",
                msg="C2-BLOQ-02: falha parcial em pwm2_enable deixou pwm1_enable preso em '1' sem rollback para '2'.",
            )

    def test_regressao_bloq03_hw_pwm_usa_o_nofollow_sem_o_creat_na_escrita(self) -> None:
        """C2-BLOQ-03: hw_pwm.py deve abrir destino com O_WRONLY | O_NOFOLLOW + fstat (sem open('w')/O_CREAT)."""
        codigo = ARQUIVO_HW_PWM.read_text(encoding="utf-8")
        arvore = ast.parse(codigo, filename="aster/controle/hw_pwm.py")

        tem_o_nofollow = any(
            isinstance(no, ast.Attribute) and no.attr == "O_NOFOLLOW" for no in ast.walk(arvore)
        )
        tem_fstat = any(
            isinstance(no, ast.Attribute) and no.attr == "fstat" for no in ast.walk(arvore)
        )
        usa_path_open_w = False
        for no in ast.walk(arvore):
            if isinstance(no, ast.Call) and isinstance(no.func, ast.Attribute) and no.func.attr == "open":
                if no.args and isinstance(no.args[0], ast.Constant) and no.args[0].value == "w":
                    usa_path_open_w = True

        self.assertTrue(
            tem_o_nofollow and tem_fstat and not usa_path_open_w,
            msg=(
                "C2-BLOQ-03: hw_pwm.py ainda usa alvo.open('w') (O_CREAT + segue symlink) "
                "em vez de os.open(..., O_WRONLY | O_NOFOLLOW) + os.fstat()."
            ),
        )

    def test_regressao_bloq04_unit_systemd_define_group_para_acesso_ao_socket_0660(self) -> None:
        """C2-BLOQ-04: asterd.service.in precisa definir Group= para que /run/aster (0750) e socket (0660) sejam acessíveis ao grupo autorizado."""
        conteudo = TEMPLATE_SERVICE.read_text(encoding="utf-8")
        linhas_group = [
            linha.strip()
            for linha in conteudo.splitlines()
            if linha.strip().startswith("Group=") and linha.strip() != "Group=root"
        ]
        self.assertTrue(
            bool(linhas_group),
            msg=(
                "C2-BLOQ-04: packaging/asterd.service.in não define Group= não-root; "
                "com RuntimeDirectoryMode=0750 e socket 0660, usuários de wheel/nitrofin receberão EACCES."
            ),
        )


if __name__ == "__main__":
    unittest.main()
