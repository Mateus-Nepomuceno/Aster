"""Testes isolados do StartUnit interativo e dos gates de controle do Aster."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest import TestCase

from aster.contrato import IdentificacaoEquipamento, LeituraSensor, SnapshotSistema, agora_iso
from aster.controle_contrato import EstadoControleVentoinhas
from aster.ui.modelo import construir_estado_painel, telemetria_termica_valida
from aster.ui.servico_systemd import construir_pedido_inicio_asterd, enviar_inicio_asterd
from aster.ui.tarefas import controles_asterd_permitidos
from gi.repository import Gio, GLib


def _estado_real_de_teste():
    """Snapshot sintético local para testar somente a regra de frescor."""
    snapshot = SnapshotSistema(
        origem="real",
        equipamento=IdentificacaoEquipamento(fabricante="fixture de teste"),
        sensores=(LeituraSensor("cpu", "Processador", 55.0, True),),
        coletado_em=agora_iso(),
    )
    return construir_estado_painel(snapshot)


class ConexaoFake:
    def __init__(self):
        self.argumentos = None

    def call(self, *argumentos):
        self.argumentos = argumentos


class TesteInicioSeguroAposAutorizacao(TestCase):
    def test_startunit_eh_pedido_interativo_somente_para_asterd(self):
        conexao = ConexaoFake()
        enviar_inicio_asterd(conexao, lambda *_: None)

        destino, caminho, interface, metodo, parametros, resposta, flags, timeout = (
            conexao.argumentos[:8]
        )
        self.assertEqual(destino, "org.freedesktop.systemd1")
        self.assertEqual(caminho, "/org/freedesktop/systemd1")
        self.assertEqual(interface, "org.freedesktop.systemd1.Manager")
        self.assertEqual(metodo, "StartUnit")
        self.assertEqual(parametros.unpack(), ("asterd.service", "fail"))
        self.assertEqual(parametros, construir_pedido_inicio_asterd())
        self.assertEqual(resposta.dup_string(), "(o)")
        self.assertEqual(flags, Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION)
        self.assertEqual(timeout, 120000)

    def test_controles_exigem_telemetria_fresca_e_status_real_ativo(self):
        estado = _estado_real_de_teste()
        status_ativo = EstadoControleVentoinhas(servico_ativo=True, origem="real")
        status_simulado = replace(status_ativo, origem="simulado")

        self.assertTrue(telemetria_termica_valida(estado))
        self.assertTrue(controles_asterd_permitidos(True, status_ativo))
        self.assertFalse(controles_asterd_permitidos(True, None))
        self.assertFalse(controles_asterd_permitidos(True, status_simulado))
        self.assertFalse(
            controles_asterd_permitidos(
                False,
                status_ativo,
            )
        )

    def test_leitura_expirada_mantem_controles_bloqueados_apos_inicio(self):
        estado = _estado_real_de_teste()
        estado_expirado = replace(
            estado,
            coletado_em_iso=(datetime.now(timezone.utc) - timedelta(seconds=11)).isoformat(),
        )
        status_ativo = EstadoControleVentoinhas(servico_ativo=True, origem="real")

        self.assertFalse(telemetria_termica_valida(estado_expirado))
        self.assertFalse(
            controles_asterd_permitidos(
                telemetria_termica_valida(estado_expirado),
                status_ativo,
            )
        )
