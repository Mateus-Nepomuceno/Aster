"""Testes isolados do gate posterior à autorização interativa de systemd."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import Mock

from aster.contrato import IdentificacaoEquipamento, LeituraSensor, SnapshotSistema, agora_iso
from aster.ui.modelo import construir_estado_painel, telemetria_termica_valida
from aster.ui.servico_systemd import (
    ACAO_SYSTEMD_MANAGE_UNITS,
    construir_pedido_autorizacao,
    construir_pedido_inicio_asterd,
)
from aster.ui.tarefas import inicio_pos_autorizacao_permitido


def _estado_real_de_teste():
    """Snapshot sintético local para testar somente a regra de frescor."""
    snapshot = SnapshotSistema(
        origem="real",
        equipamento=IdentificacaoEquipamento(fabricante="fixture de teste"),
        sensores=(LeituraSensor("cpu", "Processador", 55.0, True),),
        coletado_em=agora_iso(),
    )
    return construir_estado_painel(snapshot)


class TesteInicioSeguroAposAutorizacao(TestCase):
    def test_preflight_polkit_nao_finge_escopo_unitario_e_startunit_nomeia_asterd(self):
        subject, action_id, details, flags, _cancellation_id = (
            construir_pedido_autorizacao(":1.42").unpack()
        )
        self.assertEqual(action_id, ACAO_SYSTEMD_MANAGE_UNITS)
        self.assertEqual(details, {})
        self.assertEqual(subject[0], "system-bus-name")
        self.assertEqual(subject[1]["name"], ":1.42")
        self.assertEqual(flags, 1)

        self.assertEqual(
            construir_pedido_inicio_asterd().unpack(),
            ("asterd.service", "fail"),
        )

    def test_aprovacao_tardia_exige_nova_telemetria_fresca_antes_de_startunit(self):
        estado = _estado_real_de_teste()
        estado_expirado = replace(
            estado,
            coletado_em_iso=(
                datetime.now(timezone.utc) - timedelta(seconds=11)
            ).isoformat(),
        )
        start_unit = Mock()

        # A resposta de Polkit chegou, mas a amostra expirada bloqueia StartUnit.
        if inicio_pos_autorizacao_permitido(
            autorizado=True,
            telemetria_valida=telemetria_termica_valida(estado_expirado),
            status=None,
        ):
            start_unit()

        start_unit.assert_not_called()

    def test_inicio_pos_autorizacao_aceita_leitura_real_fresca_e_servico_inativo(self):
        estado = _estado_real_de_teste()
        self.assertTrue(telemetria_termica_valida(estado))
        self.assertTrue(inicio_pos_autorizacao_permitido(True, True, None))
