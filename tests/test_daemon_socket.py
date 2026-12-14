"""Testes simulados do servidor Unix socket `asterd`, `ClienteControleSocket` e CLI.

Todos os testes usam `TemporaryDirectory` para `sys_root` e socket Unix, nunca
escrevendo em `/sys`, `/opt`, `/usr` ou `/etc` do computador real.
"""

from __future__ import annotations

import json
import os
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from aster.controle import (
    ClienteControleSocket,
    ControladorVentoinhas,
    ServidorSocketAsterd,
)
from aster.controle_contrato import (
    AcessoNegadoControle,
    ComandoInvalidoControle,
    ErroControle,
    ProtocoloClienteControle,
    ServicoIndisponivel,
)
from tests.test_controle_ventoinhas import _criar_arvore_acer_pwm

RAIZ_REPO = Path(__file__).resolve().parents[1]


def _enviar_bruto(socket_path: Path, dados: bytes) -> dict:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(3.0)
        sock.connect(str(socket_path))
        sock.sendall(dados)
        buf = bytearray()
        while True:
            pedaco = sock.recv(4096)
            if not pedaco:
                break
            buf.extend(pedaco)
            if b"\n" in pedaco:
                break
    return json.loads(bytes(buf).decode("utf-8").splitlines()[0])


class TesteDaemonUnixSocket(unittest.TestCase):
    def setUp(self) -> None:
        area = TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(area.cleanup)
        self.base = Path(area.name)
        self.sys_root = self.base / "sys"
        self.pasta_acer = _criar_arvore_acer_pwm(
            self.sys_root,
            temp_cpu_mc=86000,  # Piso térmico 70%
            temp_gpu_mc=76000,  # Piso térmico 40%
        )
        self.socket_path = self.base / "run" / "asterd.sock"

    def _subir_servidor_thread(
        self,
        *,
        grupos: tuple[str, ...] = (),
        uids: tuple[int, ...] | None = None,
    ) -> tuple[ServidorSocketAsterd, threading.Thread]:
        ctrl = ControladorVentoinhas(self.sys_root, permitir_fallback_cpu=False)
        uids_finais = (os.geteuid(),) if uids is None else uids
        servidor = ServidorSocketAsterd(
            self.socket_path,
            ctrl,
            grupos_autorizados=grupos,
            uids_autorizados=uids_finais,
            intervalo_ciclo_s=0.1,
        )
        thread = threading.Thread(target=servidor.servir_para_sempre, daemon=True)
        thread.start()
        self.assertTrue(servidor.aguardar_pronto(timeout=3.0), "Servidor não subiu a tempo.")
        self.addCleanup(lambda: (servidor.parar(), thread.join(timeout=3.0)))
        return servidor, thread

    def test_fluxo_completo_cliente_socket_e_permissao_0660(self) -> None:
        self._subir_servidor_thread()

        # Permissão estrita do socket (0660, nunca 0666)
        modo_sock = stat.S_IMODE(self.socket_path.lstat().st_mode)
        self.assertEqual(modo_sock, 0o660)

        # Testa resolução via variável ASTER_SOCKET
        anterior = os.environ.get("ASTER_SOCKET")
        os.environ["ASTER_SOCKET"] = str(self.socket_path)
        try:
            cliente = ClienteControleSocket()
            self.assertIsInstance(cliente, ProtocoloClienteControle)
            self.assertTrue(cliente.disponivel())
            with self.assertRaises(ComandoInvalidoControle):
                cliente.definir_perfil_termico("performance")

            st0 = cliente.obter_status()
            self.assertTrue(st0.servico_ativo)
            self.assertEqual(st0.origem, "simulado")
            self.assertEqual(st0.modo, "auto")

            # Manual 0% sob 86 °C / 76 °C deve aplicar piso 70% / 40%
            st_man = cliente.definir_manual(0, 0)
            self.assertEqual(st_man.modo, "manual")
            self.assertTrue(st_man.piso_seguranca_ativo)
            self.assertEqual(st_man.aplicado_cpu_pct, 70)
            self.assertEqual(st_man.aplicado_gpu_pct, 40)
            self.assertEqual((self.pasta_acer / "pwm1_enable").read_text().strip(), "1")

            # Curva preset equilibrado
            st_curva = cliente.definir_curva("equilibrado")
            self.assertEqual(st_curva.modo, "curva")
            self.assertEqual(st_curva.preset_curva, "equilibrado")

            # Curva personalizada
            st_custom = cliente.definir_curva_personalizada(
                [(40, 25), (85, 80)],
                [(40, 25), (85, 80)],
            )
            self.assertEqual(st_custom.modo, "curva")
            self.assertEqual(st_custom.preset_curva, "personalizada")

            # Máximo (pwm_enable = 0)
            st_max = cliente.definir_maximo()
            self.assertEqual(st_max.modo, "max")
            self.assertEqual((self.pasta_acer / "pwm1_enable").read_text().strip(), "0")

            # Restore auto (pwm_enable = 2)
            st_auto = cliente.restaurar_automatico()
            self.assertEqual(st_auto.modo, "auto")
            self.assertEqual((self.pasta_acer / "pwm1_enable").read_text().strip(), "2")
            self.assertEqual((self.pasta_acer / "pwm2_enable").read_text().strip(), "2")
        finally:
            if anterior is None:
                os.environ.pop("ASTER_SOCKET", None)
            else:
                os.environ["ASTER_SOCKET"] = anterior

    def test_rpc_perfil_exige_servico_real_e_automatico(self) -> None:
        from aster.controle_contrato import EstadoControleVentoinhas

        controlador = Mock()
        controlador.sys_root = self.sys_root
        controlador.origem = "real"
        controlador.obter_status.return_value = EstadoControleVentoinhas(
            servico_ativo=True, origem="real", modo="auto", ultimo_evento="ok"
        )
        servidor = ServidorSocketAsterd(self.socket_path, controlador)
        servidor.controlador_perfil = Mock()
        resposta = servidor._processar_requisicao(
            {"cmd": "set_thermal_profile", "args": {"perfil": "performance"}}
        )
        self.assertTrue(resposta["ok"])
        servidor.controlador_perfil.definir.assert_called_once_with("performance")

        controlador.obter_status.return_value = EstadoControleVentoinhas(
            servico_ativo=True, origem="real", modo="manual", ultimo_evento="manual"
        )
        servidor.controlador_perfil.reset_mock()
        resposta = servidor._processar_requisicao(
            {"cmd": "set_thermal_profile", "args": {"perfil": "performance"}}
        )
        self.assertFalse(resposta["ok"])
        servidor.controlador_perfil.definir.assert_not_called()

        controlador.origem = "simulado"
        resposta = servidor._processar_requisicao(
            {"cmd": "set_thermal_profile", "args": {"perfil": "performance"}}
        )
        self.assertFalse(resposta["ok"])
        self.assertIn("simulado", resposta["erro"])


    @unittest.skipIf(os.geteuid() == 0, "Teste de rejeição SO_PEERCRED exige usuário não-root.")
    def test_so_peercred_bloqueia_usuario_sem_grupo_autorizado(self) -> None:
        self._subir_servidor_thread(grupos=("grupo_inexistente_aster_999",), uids=())
        cliente = ClienteControleSocket(self.socket_path)

        # Serviço está ativo (respondeu acesso_negado), distinguindo de ServicoIndisponivel
        self.assertTrue(cliente.disponivel())
        with self.assertRaises(AcessoNegadoControle):
            cliente.obter_status()
        with self.assertRaises(AcessoNegadoControle):
            cliente.definir_maximo()

        # PWM permaneceu intacto em modo automático (2)
        self.assertEqual((self.pasta_acer / "pwm1_enable").read_text().strip(), "2")
        self.assertEqual((self.pasta_acer / "pwm2_enable").read_text().strip(), "2")

    def test_rejeita_comandos_proibidos_json_invalido_e_payload_maior_4096(self) -> None:
        self._subir_servidor_thread()

        resp_cmd = _enviar_bruto(
            self.socket_path,
            (json.dumps({"cmd": "exec_shell", "args": {"sh": "id"}}) + "\n").encode("utf-8"),
        )
        self.assertFalse(resp_cmd["ok"])
        self.assertEqual(resp_cmd["codigo"], "comando_invalido")

        resp_json = _enviar_bruto(self.socket_path, b"{json quebrado\n")
        self.assertFalse(resp_json["ok"])
        self.assertEqual(resp_json["codigo"], "comando_invalido")

        # Mensagem > 4096 bytes rejeitada sem derrubar o servidor
        grande = (json.dumps({"cmd": "ping", "args": {"pad": "x" * 5000}}) + "\n").encode("utf-8")
        self.assertGreater(len(grande), 4096)
        resp_grande = _enviar_bruto(self.socket_path, grande)
        self.assertFalse(resp_grande["ok"])
        self.assertEqual(resp_grande["codigo"], "comando_invalido")

        # Cliente continua operando normalmente após rejeições
        cliente = ClienteControleSocket(self.socket_path)
        self.assertTrue(cliente.disponivel())
        with self.assertRaises(ComandoInvalidoControle):
            cliente.definir_curva("preset_inexistente")

    def test_cliente_reporta_servico_indisponivel_quando_socket_nao_existe(self) -> None:
        cliente = ClienteControleSocket(self.base / "nao_existe.sock")
        self.assertFalse(cliente.disponivel())
        with self.assertRaises(ServicoIndisponivel):
            cliente.obter_status()

    def test_cli_sigterm_restaura_auto_e_remove_socket(self) -> None:
        proc = subprocess.Popen(
            [
                sys.executable,
                "-B",
                "-m",
                "aster.controle.daemon",
                "--socket",
                str(self.socket_path),
                "--sys-root",
                str(self.sys_root),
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
        )
        try:
            prazo = time.monotonic() + 5.0
            while not self.socket_path.exists() and time.monotonic() < prazo:
                time.sleep(0.05)
            self.assertTrue(self.socket_path.exists(), "Daemon CLI não criou socket.")

            cliente = ClienteControleSocket(self.socket_path)
            st = cliente.definir_maximo()
            self.assertEqual(st.modo, "max")
            self.assertEqual((self.pasta_acer / "pwm1_enable").read_text().strip(), "0")
            self.assertEqual((self.pasta_acer / "pwm2_enable").read_text().strip(), "0")

            proc.send_signal(signal.SIGTERM)
            stdout, stderr = proc.communicate(timeout=5.0)
            self.assertEqual(proc.returncode, 0, msg=f"stderr={stderr}\nstdout={stdout}")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=3.0)

        self.assertEqual((self.pasta_acer / "pwm1_enable").read_text().strip(), "2")
        self.assertEqual((self.pasta_acer / "pwm2_enable").read_text().strip(), "2")
        self.assertFalse(self.socket_path.exists())

    def test_cli_restore_auto_restaura_sem_subir_socket(self) -> None:
        (self.pasta_acer / "pwm1_enable").write_text("1\n", encoding="utf-8")
        (self.pasta_acer / "pwm2_enable").write_text("0\n", encoding="utf-8")

        res = subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                "aster.controle.daemon",
                "--sys-root",
                str(self.sys_root),
                "--restore-auto",
            ],
            cwd=str(RAIZ_REPO),
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        self.assertEqual((self.pasta_acer / "pwm1_enable").read_text().strip(), "2")
        self.assertEqual((self.pasta_acer / "pwm2_enable").read_text().strip(), "2")
        self.assertFalse(self.socket_path.exists())

    def test_cli_restore_auto_retorna_codigo_1_quando_retorno_nao_confirmado(self) -> None:
        from unittest.mock import patch
        from aster.controle.daemon import main as daemon_main
        from aster.controle.hw_pwm import ResultadoEscritaPwm

        falso_res = ResultadoEscritaPwm(
            hwmon_acer="hwmon5",
            modo_solicitado="auto",
            pwm1_enable_escrito=2,
            pwm2_enable_escrito=2,
            pwm1_enable_lido=1,
            pwm2_enable_lido=2,
            retorno_confirmado=False,
        )
        with patch("aster.controle.daemon.ControladorPwmAcer.aplicar_automatico", return_value=falso_res):
            rc = daemon_main(["--sys-root", str(self.sys_root), "--restore-auto"])
        self.assertEqual(rc, 1)

    def test_startup_nao_publica_socket_se_pwm_enable_nao_confirmar_auto(self) -> None:
        from unittest.mock import patch
        from aster.controle.hw_pwm import ResultadoEscritaPwm

        servidor = ServidorSocketAsterd(
            self.socket_path,
            ControladorVentoinhas(self.sys_root, permitir_fallback_cpu=False),
            uids_autorizados=(os.geteuid(),),
        )
        retorno_incorreto = ResultadoEscritaPwm(
            hwmon_acer="hwmon5",
            modo_solicitado="auto",
            pwm1_enable_escrito=2,
            pwm2_enable_escrito=2,
            pwm1_enable_lido=1,
            pwm2_enable_lido=2,
            retorno_confirmado=False,
        )

        with patch.object(servidor.controlador._pwm, "aplicar_automatico", return_value=retorno_incorreto):
            with self.assertRaisesRegex(ErroControle, "não confirmado"):
                servidor.servir_para_sempre()

        self.assertFalse(self.socket_path.exists())
        self.assertFalse(servidor.aguardar_pronto(timeout=0))
        self.assertFalse(servidor.controlador.obter_status().servico_ativo)

    def test_startup_nao_publica_socket_se_leitura_pwm_auto_gera_erro(self) -> None:
        from unittest.mock import patch

        servidor = ServidorSocketAsterd(
            self.socket_path,
            ControladorVentoinhas(self.sys_root, permitir_fallback_cpu=False),
            uids_autorizados=(os.geteuid(),),
        )

        with patch.object(
            servidor.controlador._pwm,
            "aplicar_automatico",
            side_effect=ErroControle("Falha simulada ao ler pwm2_enable."),
        ):
            with self.assertRaisesRegex(ErroControle, "Falha ao restaurar modo automático"):
                servidor.servir_para_sempre()

        self.assertFalse(self.socket_path.exists())
        self.assertFalse(servidor.controlador.obter_status().servico_ativo)

    def test_daemon_main_retorna_1_sem_traceback_se_restore_no_shutdown_falhar(self) -> None:
        from contextlib import redirect_stderr
        from io import StringIO
        from unittest.mock import patch
        from aster.controle.daemon import main as daemon_main

        stderr = StringIO()
        with patch(
            "aster.controle.daemon.ServidorSocketAsterd.servir_para_sempre",
            side_effect=ErroControle("Falha simulada ao restaurar automático no shutdown."),
        ), redirect_stderr(stderr):
            rc = daemon_main(["--sys-root", str(self.sys_root), "--socket", str(self.socket_path)])

        self.assertEqual(rc, 1)
        self.assertIn("falha no serviço ou na restauração ao encerrar", stderr.getvalue())
        self.assertIn("Falha simulada ao restaurar automático", stderr.getvalue())
        self.assertNotIn("Traceback", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
