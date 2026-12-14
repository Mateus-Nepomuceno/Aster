"""Serviço local `asterd` sobre socket Unix restrito (`AF_UNIX`, `0660`, `SO_PEERCRED`).

Isola o controle de ventoinhas em um daemon mínimo e auditável:
- Estado padrão = `auto` (`pwmN_enable = 2`);
- Piso térmico obrigatório e emergência crítica em `manual` e `curva`;
- Watchdog de sensores (3 falhas consecutivas -> `auto`);
- Detecção de suspensão (`CLOCK_BOOTTIME - CLOCK_MONOTONIC` -> `auto`);
- Restauração para `auto` em `SIGTERM`/`SIGINT`, erro fatal ou `--restore-auto`.
"""

from __future__ import annotations

import argparse
import grp
import json
import os
import pwd
import signal
import socket
import stat
import struct
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Literal, Sequence

from ..adaptador.sysfs import ler_estado_dgpu, ler_sensores_temperatura
from ..controle_contrato import (
    COMANDOS_SOCKET_PERMITIDOS,
    CURVAS_PADRAO,
    LIMITE_FALHAS_SENSOR,
    TAMANHO_MAX_MENSAGEM_BYTES,
    VERSAO_CONTRATO_CONTROLE,
    ComandoInvalidoControle,
    ErroControle,
    EstadoControleVentoinhas,
    ModoControleVentoinha,
    agora_iso,
    validar_curva,
    validar_percentual_ventoinha,
)
from .curva import MotorCurvaTermica
from .hw_pwm import ControladorPwmAcer
from .perfil_termico import ControladorPerfilTermicoAcer

GRUPOS_AUTORIZADOS_PADRAO: tuple[str, ...] = ("wheel", "nitrofin")
LIMIAR_SUSPENSAO_PADRAO_S = 5.0
PERMISSAO_DIRETORIO_SOCKET = 0o750
PERMISSAO_SOCKET = 0o660
SOCKET_ASTER_PADRAO = "/run/aster/asterd.sock"


def _relogio_boottime_padrao() -> float:
    if hasattr(time, "CLOCK_BOOTTIME"):
        return time.clock_gettime(time.CLOCK_BOOTTIME)
    return time.monotonic()


def _extrair_peercred(conn: socket.socket) -> tuple[int, int, int]:
    """Extrai `(pid, uid, gid)` do cliente conectado via `SO_PEERCRED`."""
    tamanho = struct.calcsize("3i")
    bruto = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, tamanho)
    pid, uid, gid = struct.unpack("3i", bruto)
    return int(pid), int(uid), int(gid)


def verificar_peer_autorizado(
    uid: int,
    gid: int,
    *,
    grupos_autorizados: Sequence[str] = GRUPOS_AUTORIZADOS_PADRAO,
    uids_autorizados: Sequence[int] = (),
) -> bool:
    """Autoriza `uid == 0`, UID explícito (testes) ou membro de grupo autorizado."""
    if uid == 0 or uid in uids_autorizados:
        return True

    if not grupos_autorizados:
        return False

    nome_usuario: str | None = None
    gids_usuario: set[int] = {gid}
    try:
        info_pw = pwd.getpwuid(uid)
        nome_usuario = info_pw.pw_name
        gids_usuario.add(info_pw.pw_gid)
        if hasattr(os, "getgrouplist"):
            gids_usuario.update(os.getgrouplist(nome_usuario, info_pw.pw_gid))
    except (KeyError, OSError):
        nome_usuario = None

    for grupo in grupos_autorizados:
        grupo_limpo = grupo.strip()
        if not grupo_limpo:
            continue
        try:
            info_grp = grp.getgrnam(grupo_limpo)
        except KeyError:
            continue
        if info_grp.gr_gid in gids_usuario:
            return True
        if nome_usuario and nome_usuario in info_grp.gr_mem:
            return True

    return False


class ControladorVentoinhas:
    """Máquina de estados fail-safe do controlador de ventoinhas do `asterd`."""

    def __init__(
        self,
        sys_root: Path | str = Path("/sys"),
        *,
        origem: Literal["real", "simulado"] | None = None,
        controlador_pwm: ControladorPwmAcer | None = None,
        relogio_monotonico: Callable[[], float] | None = None,
        relogio_boottime: Callable[[], float] | None = None,
        limiar_suspensao_s: float = LIMIAR_SUSPENSAO_PADRAO_S,
        permitir_fallback_cpu: bool = True,
    ) -> None:
        self.sys_root = Path(sys_root)
        if origem is not None:
            if origem not in ("real", "simulado"):
                raise ValueError(f"Origem inválida: {origem!r}")
            self.origem: Literal["real", "simulado"] = origem
        else:
            self.origem = "real" if self.sys_root == Path("/sys") else "simulado"

        self._pwm = controlador_pwm or ControladorPwmAcer(self.sys_root)
        self._mono = relogio_monotonico or time.monotonic
        self._boot = relogio_boottime or _relogio_boottime_padrao
        self._limiar_suspensao_s = float(limiar_suspensao_s)
        self._permitir_fallback_cpu = permitir_fallback_cpu

        self._lock = threading.RLock()
        self._motor = MotorCurvaTermica()
        self._modo_configurado: ModoControleVentoinha = "auto"
        self._manual_cpu_req: int | None = None
        self._manual_gpu_req: int | None = None
        self._preset_curva: str | None = None
        self._curva_cpu: tuple[tuple[int, int], ...] = CURVAS_PADRAO["equilibrado"]
        self._curva_gpu: tuple[tuple[int, int], ...] = CURVAS_PADRAO["equilibrado"]
        self._falhas_sensor: int = 0
        self._ultimo_delta_boot: float = self._delta_boot_atual()

        self._estado = EstadoControleVentoinhas(
            # Só anuncia serviço ativo depois que o retorno ao modo automático
            # foi confirmado na inicialização.
            servico_ativo=False,
            origem=self.origem,
            modo="auto",
            ultimo_evento="Controle automático do firmware ativo.",
        )

    def _delta_boot_atual(self) -> float:
        return float(self._boot()) - float(self._mono())

    def _verificar_lacuna_suspensao(self) -> bool:
        delta_atual = self._delta_boot_atual()
        salto = delta_atual - self._ultimo_delta_boot
        self._ultimo_delta_boot = delta_atual
        return salto >= self._limiar_suspensao_s

    def _ler_temperaturas(self) -> tuple[float | None, float | None, bool]:
        """Lê CPU/GPU de forma somente leitura; retorna `(temp_cpu, temp_gpu, fonte_valida)`."""
        dgpu_estado = ler_estado_dgpu(self.sys_root)
        res = ler_sensores_temperatura(
            self.sys_root,
            dgpu_estado=dgpu_estado,
            permitir_fallback_cpu=self._permitir_fallback_cpu,
        )
        mapa = {s.chave: s for s in res.sensores}
        cpu = mapa.get("cpu")
        gpu = mapa.get("gpu")

        temp_cpu = cpu.temperatura_c if (cpu and cpu.disponivel) else None
        temp_gpu = gpu.temperatura_c if (gpu and gpu.disponivel) else None

        # CPU precisa estar disponível; GPU pode estar suspensa em D3cold sem contar como falha.
        gpu_ativa_sem_sensor = dgpu_estado == "active" and temp_gpu is None
        fonte_valida = (temp_cpu is not None) and (not gpu_ativa_sem_sensor)
        return temp_cpu, temp_gpu, fonte_valida

    def _atualizar_estado(
        self,
        *,
        modo: ModoControleVentoinha,
        alvo_cpu_pct: int | None = None,
        alvo_gpu_pct: int | None = None,
        aplicado_cpu_pct: int | None = None,
        aplicado_gpu_pct: int | None = None,
        preset_curva: str | None = None,
        piso_seguranca_ativo: bool = False,
        emergencia_termica: bool = False,
        falhas_sensor_consecutivas: int | None = None,
        ultimo_evento: str,
    ) -> EstadoControleVentoinhas:
        self._estado = EstadoControleVentoinhas(
            servico_ativo=True,
            origem=self.origem,
            modo=modo,
            alvo_cpu_pct=alvo_cpu_pct,
            alvo_gpu_pct=alvo_gpu_pct,
            aplicado_cpu_pct=aplicado_cpu_pct,
            aplicado_gpu_pct=aplicado_gpu_pct,
            preset_curva=preset_curva,
            piso_seguranca_ativo=piso_seguranca_ativo,
            emergencia_termica=emergencia_termica,
            falhas_sensor_consecutivas=(
                self._falhas_sensor
                if falhas_sensor_consecutivas is None
                else falhas_sensor_consecutivas
            ),
            ultimo_evento=ultimo_evento,
            atualizado_em=agora_iso(),
        )
        return self._estado

    def _restaurar_automatico_interno(
        self,
        motivo: str,
        *,
        zerar_falhas: bool = True,
        propagar_erro_hw: bool = False,
    ) -> EstadoControleVentoinhas:
        erro_hw: str | None = None
        try:
            res = self._pwm.aplicar_automatico()
            if not res.retorno_confirmado:
                erro_hw = (
                    f"Retorno pwm_enable=2 não confirmado em {res.hwmon_acer} "
                    f"(pwm1_enable={res.pwm1_enable_lido}, pwm2_enable={res.pwm2_enable_lido})."
                )
        except ErroControle as exc:
            erro_hw = str(exc)

        if erro_hw is not None and propagar_erro_hw:
            raise ErroControle(f"Falha ao restaurar modo automático do firmware: {erro_hw}")

        self._modo_configurado = "auto"
        self._manual_cpu_req = None
        self._manual_gpu_req = None
        self._preset_curva = None
        self._motor.resetar()
        if zerar_falhas:
            self._falhas_sensor = 0

        evento_final = f"{motivo} Falha ao confirmar escrita: {erro_hw}" if erro_hw else motivo
        return self._atualizar_estado(
            modo="auto",
            piso_seguranca_ativo=False,
            emergencia_termica=False,
            ultimo_evento=evento_final,
        )

    def inicializar_automatico(self) -> EstadoControleVentoinhas:
        """Só conclui startup depois de confirmar ambos os canais em modo `auto`."""
        with self._lock:
            return self._restaurar_automatico_interno(
                "Serviço asterd iniciado em modo automático do firmware.",
                zerar_falhas=True,
                propagar_erro_hw=True,
            )

    def obter_status(self) -> EstadoControleVentoinhas:
        with self._lock:
            return self._estado

    def definir_automatico(
        self,
        motivo: str = "Controle devolvido ao modo automático do firmware.",
    ) -> EstadoControleVentoinhas:
        with self._lock:
            return self._restaurar_automatico_interno(
                motivo,
                zerar_falhas=True,
                propagar_erro_hw=True,
            )

    def restaurar_automatico(
        self,
        motivo: str = "Recuperação imediata: controle devolvido ao automático do firmware.",
        *,
        propagar_erro_hw: bool = True,
    ) -> EstadoControleVentoinhas:
        with self._lock:
            return self._restaurar_automatico_interno(
                motivo,
                zerar_falhas=True,
                propagar_erro_hw=propagar_erro_hw,
            )

    def definir_maximo(self) -> EstadoControleVentoinhas:
        with self._lock:
            try:
                self._pwm.aplicar_maximo()
            except ErroControle:
                self._restaurar_automatico_interno(
                    "Falha parcial ao acionar modo máximo; rollback para automático executado.",
                    zerar_falhas=False,
                    propagar_erro_hw=False,
                )
                raise
            self._modo_configurado = "max"
            self._manual_cpu_req = 100
            self._manual_gpu_req = 100
            self._preset_curva = None
            self._falhas_sensor = 0
            return self._atualizar_estado(
                modo="max",
                alvo_cpu_pct=100,
                alvo_gpu_pct=100,
                aplicado_cpu_pct=100,
                aplicado_gpu_pct=100,
                piso_seguranca_ativo=self._motor.emergencia_termica,
                emergencia_termica=self._motor.emergencia_termica,
                ultimo_evento="Ventoinhas definidas em velocidade máxima (100%).",
            )

    def definir_manual(self, cpu_pct: int, gpu_pct: int) -> EstadoControleVentoinhas:
        with self._lock:
            try:
                cpu_req = validar_percentual_ventoinha(cpu_pct, "CPU")
                gpu_req = validar_percentual_ventoinha(gpu_pct, "GPU")
            except ValueError as exc:
                raise ComandoInvalidoControle(str(exc)) from exc

            temp_cpu, temp_gpu, fonte_valida = self._ler_temperaturas()
            if not fonte_valida:
                raise ComandoInvalidoControle(
                    "Sem fonte térmica válida: controle manual não pode ser habilitado."
                )

            instante = self._mono()
            decisao = self._motor.avaliar_manual(
                cpu_req,
                gpu_req,
                temp_cpu,
                temp_gpu,
                instante_s=instante,
            )

            try:
                if decisao.emergencia_termica:
                    self._pwm.aplicar_maximo()
                else:
                    self._pwm.aplicar_manual(decisao.aplicado_cpu_pct, decisao.aplicado_gpu_pct)
            except ErroControle:
                self._restaurar_automatico_interno(
                    "Falha parcial ao aplicar modo manual; rollback para automático executado.",
                    zerar_falhas=False,
                    propagar_erro_hw=False,
                )
                raise

            self._falhas_sensor = 0
            self._modo_configurado = "manual"
            self._manual_cpu_req = cpu_req
            self._manual_gpu_req = gpu_req
            self._preset_curva = None

            if decisao.emergencia_termica:
                return self._atualizar_estado(
                    modo="max",
                    alvo_cpu_pct=decisao.alvo_cpu_pct,
                    alvo_gpu_pct=decisao.alvo_gpu_pct,
                    aplicado_cpu_pct=100,
                    aplicado_gpu_pct=100,
                    piso_seguranca_ativo=True,
                    emergencia_termica=True,
                    ultimo_evento=decisao.motivo,
                )

            return self._atualizar_estado(
                modo="manual",
                alvo_cpu_pct=decisao.alvo_cpu_pct,
                alvo_gpu_pct=decisao.alvo_gpu_pct,
                aplicado_cpu_pct=decisao.aplicado_cpu_pct,
                aplicado_gpu_pct=decisao.aplicado_gpu_pct,
                piso_seguranca_ativo=decisao.piso_seguranca_ativo,
                emergencia_termica=False,
                ultimo_evento=decisao.motivo,
            )

    def definir_curva(
        self,
        *,
        preset: str | None = None,
        curvas: dict | None = None,
    ) -> EstadoControleVentoinhas:
        with self._lock:
            if preset is not None and curvas is not None:
                raise ComandoInvalidoControle(
                    "Informe apenas 'preset' ou 'curvas', não ambos simultaneamente."
                )

            if preset is not None:
                if not isinstance(preset, str) or preset not in CURVAS_PADRAO:
                    raise ComandoInvalidoControle(
                        f"Preset de curva desconhecido: {preset!r}. "
                        f"Use: {', '.join(CURVAS_PADRAO)}"
                    )
                curva_cpu = CURVAS_PADRAO[preset]
                curva_gpu = CURVAS_PADRAO[preset]
                nome_preset: str | None = preset
            elif curvas is not None:
                if not isinstance(curvas, dict) or "cpu" not in curvas or "gpu" not in curvas:
                    raise ComandoInvalidoControle(
                        "Objeto 'curvas' deve conter as listas 'cpu' e 'gpu'."
                    )
                try:
                    curva_cpu = validar_curva(curvas["cpu"])
                    curva_gpu = validar_curva(curvas["gpu"])
                except (ValueError, TypeError) as exc:
                    raise ComandoInvalidoControle(str(exc)) from exc
                nome_preset = "personalizada"
            else:
                raise ComandoInvalidoControle(
                    "Informe um 'preset' válido ou 'curvas' personalizadas."
                )

            temp_cpu, temp_gpu, fonte_valida = self._ler_temperaturas()
            if not fonte_valida:
                raise ComandoInvalidoControle(
                    "Sem fonte térmica válida: curva térmica não pode ser habilitada."
                )

            self._motor.canal_cpu.resetar()
            self._motor.canal_gpu.resetar()
            instante = self._mono()
            decisao = self._motor.avaliar_curva(
                curva_cpu,
                curva_gpu,
                temp_cpu,
                temp_gpu,
                instante_s=instante,
            )

            try:
                if decisao.emergencia_termica:
                    self._pwm.aplicar_maximo()
                else:
                    self._pwm.aplicar_manual(decisao.aplicado_cpu_pct, decisao.aplicado_gpu_pct)
            except ErroControle:
                self._restaurar_automatico_interno(
                    "Falha parcial ao aplicar curva térmica; rollback para automático executado.",
                    zerar_falhas=False,
                    propagar_erro_hw=False,
                )
                raise

            self._falhas_sensor = 0
            self._modo_configurado = "curva"
            self._preset_curva = nome_preset
            self._curva_cpu = curva_cpu
            self._curva_gpu = curva_gpu
            self._manual_cpu_req = None
            self._manual_gpu_req = None

            if decisao.emergencia_termica:
                return self._atualizar_estado(
                    modo="max",
                    alvo_cpu_pct=decisao.alvo_cpu_pct,
                    alvo_gpu_pct=decisao.alvo_gpu_pct,
                    aplicado_cpu_pct=100,
                    aplicado_gpu_pct=100,
                    preset_curva=self._preset_curva,
                    piso_seguranca_ativo=True,
                    emergencia_termica=True,
                    ultimo_evento=decisao.motivo,
                )

            return self._atualizar_estado(
                modo="curva",
                alvo_cpu_pct=decisao.alvo_cpu_pct,
                alvo_gpu_pct=decisao.alvo_gpu_pct,
                aplicado_cpu_pct=decisao.aplicado_cpu_pct,
                aplicado_gpu_pct=decisao.aplicado_gpu_pct,
                preset_curva=self._preset_curva,
                piso_seguranca_ativo=decisao.piso_seguranca_ativo,
                emergencia_termica=False,
                ultimo_evento=decisao.motivo,
            )

    def _aplicar_tick_curva_ou_emergencia(
        self,
        temp_cpu: float | None,
        temp_gpu: float | None,
    ) -> EstadoControleVentoinhas:
        instante = self._mono()
        decisao = self._motor.avaliar_curva(
            self._curva_cpu,
            self._curva_gpu,
            temp_cpu,
            temp_gpu,
            instante_s=instante,
        )
        if decisao.emergencia_termica:
            self._pwm.aplicar_maximo()
            return self._atualizar_estado(
                modo="max",
                alvo_cpu_pct=decisao.alvo_cpu_pct,
                alvo_gpu_pct=decisao.alvo_gpu_pct,
                aplicado_cpu_pct=100,
                aplicado_gpu_pct=100,
                preset_curva=self._preset_curva,
                piso_seguranca_ativo=True,
                emergencia_termica=True,
                ultimo_evento=decisao.motivo,
            )

        self._pwm.aplicar_manual(decisao.aplicado_cpu_pct, decisao.aplicado_gpu_pct)
        return self._atualizar_estado(
            modo="curva",
            alvo_cpu_pct=decisao.alvo_cpu_pct,
            alvo_gpu_pct=decisao.alvo_gpu_pct,
            aplicado_cpu_pct=decisao.aplicado_cpu_pct,
            aplicado_gpu_pct=decisao.aplicado_gpu_pct,
            preset_curva=self._preset_curva,
            piso_seguranca_ativo=decisao.piso_seguranca_ativo,
            emergencia_termica=False,
            ultimo_evento=decisao.motivo,
        )

    def ciclo_controle(self) -> EstadoControleVentoinhas:
        """Executa um ciclo determinístico: suspensão, watchdog de sensores, emergência e curva."""
        with self._lock:
            if self._verificar_lacuna_suspensao():
                return self._restaurar_automatico_interno(
                    "Suspensão do sistema detectada: ventoinhas devolvidas ao modo automático do firmware.",
                    zerar_falhas=True,
                    propagar_erro_hw=False,
                )

            if self._modo_configurado == "auto" and not self._motor.emergencia_termica:
                return self._estado

            temp_cpu, temp_gpu, fonte_valida = self._ler_temperaturas()
            if not fonte_valida:
                self._falhas_sensor += 1
                if self._falhas_sensor >= LIMITE_FALHAS_SENSOR:
                    return self._restaurar_automatico_interno(
                        f"Watchdog térmico: {self._falhas_sensor} falhas consecutivas de sensor; "
                        "controle devolvido ao firmware automático.",
                        zerar_falhas=False,
                        propagar_erro_hw=False,
                    )
                return self._atualizar_estado(
                    modo=self._estado.modo,
                    alvo_cpu_pct=self._estado.alvo_cpu_pct,
                    alvo_gpu_pct=self._estado.alvo_gpu_pct,
                    aplicado_cpu_pct=self._estado.aplicado_cpu_pct,
                    aplicado_gpu_pct=self._estado.aplicado_gpu_pct,
                    preset_curva=self._estado.preset_curva,
                    piso_seguranca_ativo=self._estado.piso_seguranca_ativo,
                    emergencia_termica=self._estado.emergencia_termica,
                    ultimo_evento=(
                        f"Falha de leitura térmica ({self._falhas_sensor}/{LIMITE_FALHAS_SENSOR})."
                    ),
                )

            self._falhas_sensor = 0
            try:
                if self._modo_configurado == "manual":
                    assert self._manual_cpu_req is not None and self._manual_gpu_req is not None
                    decisao = self._motor.avaliar_manual(
                        self._manual_cpu_req,
                        self._manual_gpu_req,
                        temp_cpu,
                        temp_gpu,
                        instante_s=self._mono(),
                    )
                    if decisao.emergencia_termica:
                        self._pwm.aplicar_maximo()
                        return self._atualizar_estado(
                            modo="max",
                            alvo_cpu_pct=decisao.alvo_cpu_pct,
                            alvo_gpu_pct=decisao.alvo_gpu_pct,
                            aplicado_cpu_pct=100,
                            aplicado_gpu_pct=100,
                            piso_seguranca_ativo=True,
                            emergencia_termica=True,
                            ultimo_evento=decisao.motivo,
                        )
                    self._pwm.aplicar_manual(decisao.aplicado_cpu_pct, decisao.aplicado_gpu_pct)
                    return self._atualizar_estado(
                        modo="manual",
                        alvo_cpu_pct=decisao.alvo_cpu_pct,
                        alvo_gpu_pct=decisao.alvo_gpu_pct,
                        aplicado_cpu_pct=decisao.aplicado_cpu_pct,
                        aplicado_gpu_pct=decisao.aplicado_gpu_pct,
                        piso_seguranca_ativo=decisao.piso_seguranca_ativo,
                        emergencia_termica=False,
                        ultimo_evento=decisao.motivo,
                    )

                if self._modo_configurado == "curva":
                    return self._aplicar_tick_curva_ou_emergencia(temp_cpu, temp_gpu)

                if self._modo_configurado == "max":
                    em_emergencia = self._motor.atualizar_emergencia(temp_cpu, temp_gpu)
                    return self._atualizar_estado(
                        modo="max",
                        alvo_cpu_pct=100,
                        alvo_gpu_pct=100,
                        aplicado_cpu_pct=100,
                        aplicado_gpu_pct=100,
                        piso_seguranca_ativo=em_emergencia,
                        emergencia_termica=em_emergencia,
                        ultimo_evento=(
                            "Emergência térmica crítica: ventoinhas mantidas em 100%."
                            if em_emergencia
                            else "Ventoinhas mantidas em velocidade máxima (100%)."
                        ),
                    )
            except ErroControle as exc:
                return self._restaurar_automatico_interno(
                    f"Erro ao atualizar PWM ({exc}); retorno ao modo automático.",
                    zerar_falhas=False,
                    propagar_erro_hw=False,
                )

            return self._estado


class ServidorSocketAsterd:
    """Servidor Unix socket (`AF_UNIX`, `SOCK_STREAM`, `0660`, `SO_PEERCRED`) do `asterd`."""

    def __init__(
        self,
        socket_path: Path | str,
        controlador: ControladorVentoinhas,
        *,
        grupos_autorizados: Sequence[str] = GRUPOS_AUTORIZADOS_PADRAO,
        uids_autorizados: Sequence[int] = (),
        intervalo_ciclo_s: float = 1.0,
    ) -> None:
        self.socket_path = Path(socket_path)
        self.controlador = controlador
        self.controlador_perfil = ControladorPerfilTermicoAcer(controlador.sys_root)
        self.grupos_autorizados = tuple(grupos_autorizados)
        self.uids_autorizados = tuple(uids_autorizados)
        self.intervalo_ciclo_s = max(0.05, float(intervalo_ciclo_s))

        self._parar = threading.Event()
        self._pronto = threading.Event()
        self._sock: socket.socket | None = None
        self._thread_ciclo: threading.Thread | None = None

    def _preparar_socket(self) -> socket.socket:
        pasta = self.socket_path.parent
        pasta.mkdir(parents=True, mode=PERMISSAO_DIRETORIO_SOCKET, exist_ok=True)
        try:
            os.chmod(pasta, PERMISSAO_DIRETORIO_SOCKET)
        except OSError:
            pass

        if self.socket_path.exists() or self.socket_path.is_symlink():
            try:
                info = self.socket_path.lstat()
            except OSError as exc:
                raise ErroControle(f"Não foi possível inspecionar {self.socket_path}: {exc}") from exc
            if not stat.S_ISSOCK(info.st_mode):
                raise ErroControle(
                    f"Caminho do socket já existe e não é socket Unix: {self.socket_path}"
                )
            os.unlink(self.socket_path)

        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        umask_anterior = os.umask(0o117)
        try:
            sock.bind(str(self.socket_path))
        finally:
            os.umask(umask_anterior)

        os.chmod(self.socket_path, PERMISSAO_SOCKET)
        sock.listen(16)
        sock.settimeout(0.2)
        return sock

    def _ler_linha_limitada(self, conn: socket.socket) -> bytes:
        conn.settimeout(2.0)
        buffer = bytearray()
        while len(buffer) <= TAMANHO_MAX_MENSAGEM_BYTES:
            pedaco = conn.recv(min(1024, TAMANHO_MAX_MENSAGEM_BYTES + 1 - len(buffer)))
            if not pedaco:
                break
            idx = pedaco.find(b"\n")
            if idx != -1:
                buffer.extend(pedaco[:idx])
                return bytes(buffer)
            buffer.extend(pedaco)
        if len(buffer) > TAMANHO_MAX_MENSAGEM_BYTES:
            raise ComandoInvalidoControle(
                f"Mensagem excede o limite de {TAMANHO_MAX_MENSAGEM_BYTES} bytes."
            )
        return bytes(buffer)

    def _enviar_resposta(self, conn: socket.socket, payload: dict) -> None:
        dados = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        conn.sendall(dados)

    def _processar_requisicao(self, req: dict) -> dict:
        cmd = req.get("cmd")
        if not isinstance(cmd, str) or cmd not in COMANDOS_SOCKET_PERMITIDOS:
            return {
                "ok": False,
                "codigo": "comando_invalido",
                "erro": f"Comando não permitido: {cmd!r}.",
            }

        args = req.get("args", {})
        if args is None:
            args = {}
        if not isinstance(args, dict):
            return {
                "ok": False,
                "codigo": "comando_invalido",
                "erro": "Campo 'args' deve ser um objeto JSON.",
            }

        try:
            if cmd == "ping":
                return {
                    "ok": True,
                    "data": {
                        "versao": VERSAO_CONTRATO_CONTROLE,
                        "somente_leitura": False,
                        "recursos": ["perfil-termico-acer"],
                    },
                }
            if cmd == "status":
                return {"ok": True, "data": self.controlador.obter_status().to_dict()}
            if cmd == "set_fan_auto":
                return {"ok": True, "data": self.controlador.definir_automatico().to_dict()}
            if cmd == "restore_auto":
                return {"ok": True, "data": self.controlador.restaurar_automatico().to_dict()}
            if cmd == "set_fan_max":
                return {"ok": True, "data": self.controlador.definir_maximo().to_dict()}
            if cmd == "set_fan_manual":
                if "cpu" not in args or "gpu" not in args:
                    raise ComandoInvalidoControle(
                        "set_fan_manual exige os parâmetros inteiros 'cpu' e 'gpu'."
                    )
                estado = self.controlador.definir_manual(args["cpu"], args["gpu"])
                return {"ok": True, "data": estado.to_dict()}
            if cmd == "set_fan_curve":
                estado = self.controlador.definir_curva(
                    preset=args.get("preset"),
                    curvas=args.get("curvas"),
                )
                return {"ok": True, "data": estado.to_dict()}
            if cmd == "set_thermal_profile":
                if set(args) != {"perfil"}:
                    raise ComandoInvalidoControle(
                        "set_thermal_profile exige somente o parâmetro 'perfil'."
                    )
                if self.controlador.origem != "real":
                    raise ComandoInvalidoControle(
                        "Alteração de perfil térmico bloqueada em modo simulado."
                    )
                with self.controlador._lock:
                    estado = self.controlador.obter_status()
                    if not estado.servico_ativo or estado.modo != "auto":
                        raise ComandoInvalidoControle(
                            "Restaure o controle automático das ventoinhas antes de alterar o perfil Acer."
                        )
                    self.controlador_perfil.definir(args["perfil"])
                    return {"ok": True, "data": self.controlador.obter_status().to_dict()}
        except ComandoInvalidoControle as exc:
            return {"ok": False, "codigo": "comando_invalido", "erro": str(exc)}
        except ErroControle as exc:
            return {"ok": False, "codigo": "erro_controle", "erro": str(exc)}

        return {
            "ok": False,
            "codigo": "comando_invalido",
            "erro": f"Comando não tratado: {cmd!r}.",
        }

    def _atender_conexao(self, conn: socket.socket) -> None:
        with conn:
            try:
                _, uid, gid = _extrair_peercred(conn)
            except OSError:
                self._enviar_resposta(
                    conn,
                    {
                        "ok": False,
                        "codigo": "acesso_negado",
                        "erro": "Não foi possível verificar credenciais do cliente (SO_PEERCRED).",
                    },
                )
                return

            if not verificar_peer_autorizado(
                uid,
                gid,
                grupos_autorizados=self.grupos_autorizados,
                uids_autorizados=self.uids_autorizados,
            ):
                self._enviar_resposta(
                    conn,
                    {
                        "ok": False,
                        "codigo": "acesso_negado",
                        "erro": "Permissão negada: usuário não pertence a grupo autorizado.",
                    },
                )
                return

            try:
                linha = self._ler_linha_limitada(conn)
            except ComandoInvalidoControle as exc:
                self._enviar_resposta(
                    conn,
                    {"ok": False, "codigo": "comando_invalido", "erro": str(exc)},
                )
                return
            except OSError:
                return

            if not linha:
                self._enviar_resposta(
                    conn,
                    {"ok": False, "codigo": "comando_invalido", "erro": "Mensagem vazia."},
                )
                return

            try:
                req = json.loads(linha.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._enviar_resposta(
                    conn,
                    {"ok": False, "codigo": "comando_invalido", "erro": "JSON inválido."},
                )
                return

            if not isinstance(req, dict):
                self._enviar_resposta(
                    conn,
                    {
                        "ok": False,
                        "codigo": "comando_invalido",
                        "erro": "Requisição deve ser um objeto JSON.",
                    },
                )
                return

            resposta = self._processar_requisicao(req)
            try:
                self._enviar_resposta(conn, resposta)
            except OSError:
                pass

    def _loop_controle(self) -> None:
        while not self._parar.wait(self.intervalo_ciclo_s):
            self.controlador.ciclo_controle()

    def aguardar_pronto(self, timeout: float = 5.0) -> bool:
        return self._pronto.wait(timeout)

    def parar(self) -> None:
        self._parar.set()

    def servir_para_sempre(self) -> None:
        self._parar.clear()
        self.controlador.inicializar_automatico()
        self._sock = self._preparar_socket()
        self._thread_ciclo = threading.Thread(
            target=self._loop_controle,
            name="asterd-loop",
            daemon=True,
        )
        self._thread_ciclo.start()
        self._pronto.set()

        try:
            while not self._parar.is_set():
                try:
                    conn, _ = self._sock.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                self._atender_conexao(conn)
        finally:
            self._parar.set()
            if self._thread_ciclo is not None:
                self._thread_ciclo.join(timeout=2.0)
            if self._sock is not None:
                try:
                    self._sock.close()
                except OSError:
                    pass
                self._sock = None
            try:
                self.controlador.restaurar_automatico(
                    "Encerramento do serviço asterd: controle devolvido ao firmware automático.",
                    propagar_erro_hw=True,
                )
            finally:
                try:
                    if self.socket_path.exists() and stat.S_ISSOCK(self.socket_path.lstat().st_mode):
                        os.unlink(self.socket_path)
                except OSError:
                    pass


# Compatibilidade temporária com consumidores ainda não renomeados.
ServidorSocketNitrofind = ServidorSocketAsterd


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="asterd",
        description="Serviço local mínimo e fail-safe para controle de ventoinhas Aster.",
    )
    parser.add_argument(
        "--socket",
        default=os.environ.get("ASTER_SOCKET", SOCKET_ASTER_PADRAO),
        help="Caminho do socket Unix (padrão: ASTER_SOCKET ou /run/aster/asterd.sock).",
    )
    parser.add_argument(
        "--sys-root",
        default="/sys",
        help="Raiz sysfs utilizada (padrão: /sys; use diretório temporário em simulações).",
    )
    parser.add_argument(
        "--restore-auto",
        action="store_true",
        help="Restaura imediatamente pwm1_enable=2 e pwm2_enable=2 e encerra.",
    )
    parser.add_argument(
        "--allow-uid",
        action="append",
        type=int,
        default=[],
        help="UID adicional autorizado via SO_PEERCRED (uso em testes isolados).",
    )
    parser.add_argument(
        "--allow-groups",
        default=",".join(GRUPOS_AUTORIZADOS_PADRAO),
        help="Grupos autorizados separados por vírgula (padrão: wheel,nitrofin para compatibilidade).",
    )
    parser.add_argument(
        "--intervalo",
        type=float,
        default=1.0,
        help="Intervalo em segundos do ciclo de supervisão térmica (padrão: 1.0).",
    )
    return parser.parse_args(list(argv) if argv is not None else None)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    sys_root = Path(args.sys_root)

    if args.restore_auto:
        try:
            res = ControladorPwmAcer(sys_root).aplicar_automatico()
        except ErroControle as exc:
            print(f"asterd --restore-auto falhou: {exc}", file=sys.stderr)
            return 1
        if not res.retorno_confirmado:
            print(
                f"asterd --restore-auto falhou: retorno pwm_enable=2 não confirmado em {res.hwmon_acer} "
                f"(pwm1_enable={res.pwm1_enable_lido}, pwm2_enable={res.pwm2_enable_lido}).",
                file=sys.stderr,
            )
            return 1
        print(
            f"asterd: modo automático restaurado em {res.hwmon_acer} "
            f"(pwm1_enable={res.pwm1_enable_lido}, pwm2_enable={res.pwm2_enable_lido})."
        )
        return 0

    grupos = tuple(g.strip() for g in args.allow_groups.split(",") if g.strip())
    controlador = ControladorVentoinhas(sys_root=sys_root)
    servidor = ServidorSocketAsterd(
        args.socket,
        controlador,
        grupos_autorizados=grupos,
        uids_autorizados=tuple(args.allow_uid),
        intervalo_ciclo_s=args.intervalo,
    )

    def _tratar_sinal(signum: int, _frame: object) -> None:
        servidor.parar()

    sinal_anterior_term = signal.signal(signal.SIGTERM, _tratar_sinal)
    sinal_anterior_int = signal.signal(signal.SIGINT, _tratar_sinal)
    try:
        servidor.servir_para_sempre()
    except ErroControle as exc:
        print(f"asterd: falha no serviço ou na restauração ao encerrar: {exc}", file=sys.stderr)
        return 1
    finally:
        signal.signal(signal.SIGTERM, sinal_anterior_term)
        signal.signal(signal.SIGINT, sinal_anterior_int)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
