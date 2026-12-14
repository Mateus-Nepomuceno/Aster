"""Cliente Unix socket (`ClienteControleSocket`) para comunicação com o `asterd`.

Implementa `ProtocoloClienteControle` do contrato v2.0 sem escrever em `/sys`
nem executar comandos privilegiados.
"""

from __future__ import annotations

import json
import os
import socket
from pathlib import Path
from typing import Sequence

from ..controle_contrato import (
    COMANDOS_SOCKET_PERMITIDOS,
    SOCKET_PADRAO,
    TAMANHO_MAX_MENSAGEM_BYTES,
    AcessoNegadoControle,
    ComandoInvalidoControle,
    ErroControle,
    EstadoControleVentoinhas,
    ServicoIndisponivel,
)


class ClienteControleSocket:
    """Cliente síncrono sobre socket Unix (`AF_UNIX`) delimitado por `\\n`."""

    def __init__(
        self,
        socket_path: Path | str | None = None,
        *,
        timeout: float = 3.0,
    ) -> None:
        if socket_path is not None:
            self.socket_path = Path(socket_path)
        else:
            self.socket_path = Path(os.environ.get("ASTER_SOCKET") or SOCKET_PADRAO)
        self.timeout = float(timeout)
        self._suporta_perfil_termico = False

    def _enviar(self, cmd: str, args: dict | None = None) -> dict:
        if cmd not in COMANDOS_SOCKET_PERMITIDOS:
            raise ComandoInvalidoControle(f"Comando não permitido pelo protocolo: {cmd!r}")

        requisicao: dict = {"cmd": cmd}
        if args is not None:
            requisicao["args"] = args

        payload = (json.dumps(requisicao, ensure_ascii=False) + "\n").encode("utf-8")
        if len(payload) > TAMANHO_MAX_MENSAGEM_BYTES:
            raise ComandoInvalidoControle(
                f"Mensagem excede o limite de {TAMANHO_MAX_MENSAGEM_BYTES} bytes."
            )

        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.settimeout(self.timeout)
                sock.connect(str(self.socket_path))
                sock.sendall(payload)

                buffer = bytearray()
                while len(buffer) <= TAMANHO_MAX_MENSAGEM_BYTES:
                    pedaco = sock.recv(min(1024, TAMANHO_MAX_MENSAGEM_BYTES + 1 - len(buffer)))
                    if not pedaco:
                        break
                    idx = pedaco.find(b"\n")
                    if idx != -1:
                        buffer.extend(pedaco[:idx])
                        break
                    buffer.extend(pedaco)
        except PermissionError as exc:
            raise AcessoNegadoControle(
                f"Permissão negada ao acessar socket {self.socket_path}."
            ) from exc
        except (FileNotFoundError, ConnectionRefusedError, TimeoutError) as exc:
            raise ServicoIndisponivel(
                f"Serviço asterd indisponível em {self.socket_path}."
            ) from exc
        except OSError as exc:
            raise ServicoIndisponivel(
                f"Falha de comunicação com o serviço asterd: {exc}"
            ) from exc

        if not buffer:
            raise ServicoIndisponivel("Serviço asterd encerrou a conexão sem resposta.")

        try:
            resposta = json.loads(bytes(buffer).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ErroControle("Resposta inválida recebida do serviço asterd.") from exc

        if not isinstance(resposta, dict):
            raise ErroControle("Formato de resposta inesperado do serviço asterd.")

        if not resposta.get("ok"):
            codigo = resposta.get("codigo", "")
            mensagem = str(resposta.get("erro") or "Erro retornado pelo serviço asterd.")
            if codigo == "acesso_negado":
                raise AcessoNegadoControle(mensagem)
            if codigo == "comando_invalido":
                raise ComandoInvalidoControle(mensagem)
            raise ErroControle(mensagem)

        data = resposta.get("data")
        if not isinstance(data, dict):
            raise ErroControle("Campo 'data' ausente na resposta do serviço asterd.")
        return data

    def disponivel(self) -> bool:
        """Retorna True se o serviço está ativo (inclusive quando responde acesso negado)."""
        try:
            dados = self._enviar("ping")
            self._suporta_perfil_termico = (
                isinstance(dados.get("recursos"), list)
                and "perfil-termico-acer" in dados["recursos"]
            )
            return bool(dados.get("versao"))
        except AcessoNegadoControle:
            self._suporta_perfil_termico = False
            return True
        except (ServicoIndisponivel, ErroControle):
            self._suporta_perfil_termico = False
            return False

    @property
    def suporta_perfil_termico(self) -> bool:
        """Capability anunciada pelo ping do daemon conectado, sem tentativa de comando."""
        return self._suporta_perfil_termico

    def obter_status(self) -> EstadoControleVentoinhas:
        return EstadoControleVentoinhas.from_dict(self._enviar("status"))

    def definir_automatico(self) -> EstadoControleVentoinhas:
        return EstadoControleVentoinhas.from_dict(self._enviar("set_fan_auto"))

    def definir_maximo(self) -> EstadoControleVentoinhas:
        return EstadoControleVentoinhas.from_dict(self._enviar("set_fan_max"))

    def definir_manual(self, cpu_pct: int, gpu_pct: int) -> EstadoControleVentoinhas:
        return EstadoControleVentoinhas.from_dict(
            self._enviar("set_fan_manual", {"cpu": cpu_pct, "gpu": gpu_pct})
        )

    def definir_curva(self, preset: str) -> EstadoControleVentoinhas:
        return EstadoControleVentoinhas.from_dict(
            self._enviar("set_fan_curve", {"preset": preset})
        )

    def definir_curva_personalizada(
        self,
        cpu_pontos: Sequence[Sequence[float]],
        gpu_pontos: Sequence[Sequence[float]],
    ) -> EstadoControleVentoinhas:
        return EstadoControleVentoinhas.from_dict(
            self._enviar(
                "set_fan_curve",
                {
                    "curvas": {
                        "cpu": [list(p) for p in cpu_pontos],
                        "gpu": [list(p) for p in gpu_pontos],
                    }
                },
            )
        )

    def restaurar_automatico(self) -> EstadoControleVentoinhas:
        return EstadoControleVentoinhas.from_dict(self._enviar("restore_auto"))

    def definir_perfil_termico(self, perfil: str) -> EstadoControleVentoinhas:
        return EstadoControleVentoinhas.from_dict(
            self._enviar("set_thermal_profile", {"perfil": perfil})
        )
