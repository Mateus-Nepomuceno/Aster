"""Testes independentes de falhas, permissões, privacidade e contrato (Ciclo 1).

Também inclui ganchos estruturados para a 2ª rodada (pós-integração das
entregas de Davi, Elisa e Nina em ``develop``), ativados automaticamente
quando os módulos de adaptador, UI e empacotamento estiverem presentes.
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError, fields
import errno
import importlib.util
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from diagnostico.nitrofin import diagnostico
from nitrofin.contrato import (
    EstadoBateria,
    EstadoEnergiaSistema,
    EstadoPerfilTermico,
    EstadoRecursosOpcionais,
    IdentificacaoEquipamento,
    LeituraSensor,
    LeituraVentoinha,
    ProvedorLeitura,
    SnapshotSistema,
    formatar_rpm_pt,
    formatar_temperatura_pt,
)
from nitrofin.ficticio import CENARIOS_DISPONIVEIS, ProvedorFicticio
from tests.seguranca.fixtures_sysfs import (
    MARCADOR_FORA_SYSFS,
    MARCADORES_SENSIVEIS_FICTICIOS,
    REGEX_UUID,
    ArvoreSysfsFicticia,
)

RAIZ_REPO = Path(__file__).resolve().parents[2]
E_ROOT = os.geteuid() == 0


class TesteDiagnosticoFalhasEPermissoes(unittest.TestCase):
    """Validação independente de casos extremos no diagnóstico somente leitura."""

    def test_identificacao_dinamica_indices_variaveis(self) -> None:
        with ArvoreSysfsFicticia() as arvore:
            arvore.popular_acer_completo(indice_hwmon=27, indice_perfil=11)
            saida = diagnostico(arvore.raiz)

        self.assertIn("Acer Nitro AN515-58", saida)
        self.assertIn("CPU         Temperatura 65 °C  ·  Ventoinha 3260 rpm", saida)
        self.assertIn("GPU         Temperatura 54 °C  ·  Ventoinha 3703 rpm", saida)
        self.assertIn("Sistema     Temperatura 58 °C", saida)
        self.assertIn("Perfil térmico (Acer)  balanced", saida)
        # Sensores distratores (hwmon0=41 °C, hwmon2=47 °C) nunca devem vazar
        self.assertNotIn("41 °C", saida)
        self.assertNotIn("47 °C", saida)

    def test_ausencia_total_hwmon_perfil_e_bateria(self) -> None:
        with ArvoreSysfsFicticia() as arvore:
            saida = diagnostico(arvore.raiz)

        self.assertIn("Equipamento  indisponível indisponível", saida)
        self.assertIn("Sensores Acer indisponíveis", saida)
        self.assertIn("Perfil térmico (ACPI do sistema)  indisponível", saida)
        self.assertIn("Perfis anunciados  indisponível", saida)
        self.assertIn("RGB de quatro zonas (Linuwu)  não detectado", saida)
        self.assertIn("Limite de carga  não detectado", saida)
        self.assertIn("Nenhum ajuste foi aplicado.", saida)

    def test_gpu_suspensa_temp_zero_nunca_exibe_zero_graus_e_aceita_zero_rpm(self) -> None:
        with ArvoreSysfsFicticia() as arvore:
            arvore.popular_gpu_suspensa(temp_gpu_zero=True, fan_gpu_zero=True)
            saida = diagnostico(arvore.raiz)

        self.assertNotIn("0 °C", saida)
        self.assertNotIn("0,0 °C", saida)
        self.assertIn("GPU         Temperatura indisponível  ·  Ventoinha 0 rpm", saida)
        self.assertIn("CPU         Temperatura 68 °C  ·  Ventoinha 3100 rpm", saida)

    def test_gpu_suspensa_arquivo_ausente_nunca_exibe_zero_graus(self) -> None:
        with ArvoreSysfsFicticia() as arvore:
            arvore.popular_gpu_suspensa(temp_gpu_zero=False, fan_gpu_zero=False)
            saida = diagnostico(arvore.raiz)

        self.assertNotIn("0 °C", saida)
        self.assertIn("GPU         Temperatura indisponível  ·  Ventoinha 3650 rpm", saida)

    def test_valores_corrompidos_negativos_extremos_e_utf8_invalido(self) -> None:
        with ArvoreSysfsFicticia() as arvore:
            arvore.popular_valores_corrompidos_e_extremos()
            saida = diagnostico(arvore.raiz)

        self.assertIn("CPU         Temperatura indisponível  ·  Ventoinha indisponível", saida)
        self.assertIn("GPU         Temperatura indisponível  ·  Ventoinha indisponível", saida)
        self.assertIn("Sistema     Temperatura indisponível", saida)
        self.assertIn("Perfil térmico (Acer)  indisponível", saida)
        self.assertNotIn("-5 °C", saida)
        self.assertNotIn("-5,0 °C", saida)
        self.assertNotIn("-120 rpm", saida)
        self.assertNotIn("150 °C", saida)

    def test_leitura_parcial_preserva_canais_saudaveis(self) -> None:
        with ArvoreSysfsFicticia() as arvore:
            arvore.popular_pasta(
                "class/hwmon/hwmon4",
                name="acer",
                temp1_input="61500",
                # temp2_input ausente
                temp3_input="999999",  # acima do limite
                fan1_input="",  # vazio
                fan2_input="4100",
            )
            saida = diagnostico(arvore.raiz)

        self.assertIn("CPU         Temperatura 61,5 °C  ·  Ventoinha indisponível", saida)
        self.assertIn("GPU         Temperatura indisponível  ·  Ventoinha 4100 rpm", saida)
        self.assertIn("Sistema     Temperatura indisponível", saida)

    @unittest.skipIf(E_ROOT, "Permissão 0000 é ignorada quando executado como root.")
    def test_permissao_negada_eacces_degrada_sem_excecao(self) -> None:
        with ArvoreSysfsFicticia() as arvore:
            arvore.popular_permissao_negada_eacces()
            saida = diagnostico(arvore.raiz)

        # hwmon0 sem permissão não impediu localizar hwmon14 (acer)
        self.assertIn("CPU         Temperatura indisponível  ·  Ventoinha indisponível", saida)
        self.assertIn("GPU         Temperatura 52 °C  ·  Ventoinha 3400 rpm", saida)
        self.assertIn("Sistema     Temperatura 57 °C", saida)
        self.assertIn("Perfil térmico (Acer)  indisponível", saida)
        self.assertIn("Perfis anunciados  quiet · balanced · performance", saida)

    @unittest.skipIf(E_ROOT, "Permissão 0000 é ignorada quando executado como root.")
    def test_permissao_negada_em_power_supply_nao_quebra(self) -> None:
        with ArvoreSysfsFicticia() as arvore:
            arvore.popular_pasta(
                "class/power_supply/BAT0",
                type="Battery",
                scope="System",
                charge_control_end_threshold="80",
            )
            arvore.definir_permissao("class/power_supply", 0o000)
            saida = diagnostico(arvore.raiz)

        self.assertIn("Limite de carga  não detectado", saida)

    def test_erro_enxio_e_eio_em_sensores_isolados_nao_quebram(self) -> None:
        with ArvoreSysfsFicticia() as arvore:
            arvore.popular_acer_completo()
            leitura_original = Path.read_text

            def leitura_com_falha(caminho: Path, *args, **kwargs) -> str:
                if caminho.name == "temp2_input":
                    raise OSError(errno.ENXIO, "No such device or address")
                if caminho.name == "fan1_input":
                    raise OSError(errno.EIO, "Input/output error")
                return leitura_original(caminho, *args, **kwargs)

            with patch.object(Path, "read_text", leitura_com_falha):
                saida = diagnostico(arvore.raiz)

        self.assertIn("CPU         Temperatura 65 °C  ·  Ventoinha indisponível", saida)
        self.assertIn("GPU         Temperatura indisponível  ·  Ventoinha 3703 rpm", saida)
        self.assertIn("Sistema     Temperatura 58 °C", saida)

    def test_bateria_de_periferico_scope_device_e_perfis_inconsistentes(self) -> None:
        with ArvoreSysfsFicticia() as arvore:
            arvore.popular_bateria_periferico_e_perfis_inconsistentes()
            saida = diagnostico(arvore.raiz)

        self.assertIn("Limite de carga  não detectado", saida)
        self.assertIn("Perfil térmico (Acer)  modo-desconhecido", saida)
        self.assertIn("Perfis anunciados  quiet · balanced · performance", saida)
        # Preferência do perfil Acer sobre fallback ACPI quando presente
        self.assertNotIn("(ACPI do sistema)", saida)

    def test_symlink_quebrado_e_symlink_externo_em_sensor_nao_vazam(self) -> None:
        with ArvoreSysfsFicticia() as arvore:
            arvore.popular_symlinks_e_travessia()
            saida = diagnostico(arvore.raiz)

        self.assertIn("CPU         Temperatura indisponível  ·  Ventoinha 2900 rpm", saida)
        self.assertIn("GPU         Temperatura indisponível  ·  Ventoinha 3100 rpm", saida)
        self.assertIn("Sistema     Temperatura 59 °C", saida)
        self.assertNotIn(MARCADOR_FORA_SYSFS, saida)

    def test_diagnostico_bloqueia_symlink_externo_em_campos_textuais_e_rpm_extremo(self) -> None:
        with ArvoreSysfsFicticia() as arvore:
            arvore.popular_acer_completo(fan_cpu_rpm=25000, fan_gpu_rpm=3600)
            externo = arvore.criar_arquivo_externo("segredo_dmi.txt", MARCADOR_FORA_SYSFS)
            arvore.criar_symlink("class/dmi/id/product_name", externo)
            arvore.criar_symlink("class/platform-profile/platform-profile-3/profile", externo)
            saida = diagnostico(arvore.raiz)

        self.assertNotIn(MARCADOR_FORA_SYSFS, saida)
        self.assertIn("Equipamento  Acer indisponível", saida)
        self.assertIn("Perfil térmico (Acer)  indisponível", saida)
        self.assertIn("CPU         Temperatura 65 °C  ·  Ventoinha indisponível", saida)
        self.assertIn("GPU         Temperatura 54 °C  ·  Ventoinha 3600 rpm", saida)
        self.assertNotIn("25000 rpm", saida)

    def test_diagnostico_expoe_entrypoint_main(self) -> None:
        from diagnostico import nitrofin as modulo_diag

        self.assertTrue(callable(getattr(modulo_diag, "main", None)))

    def test_privacidade_diagnostico_omite_seriais_e_uuid_mesmo_se_presentes(self) -> None:
        with ArvoreSysfsFicticia() as arvore:
            arvore.popular_acer_completo()
            saida = diagnostico(arvore.raiz)

        for campo, valor_sensivel in MARCADORES_SENSIVEIS_FICTICIOS.items():
            self.assertNotIn(
                valor_sensivel,
                saida,
                msg=f"Saída do diagnóstico vazou marcador sensível ({campo}).",
            )
        self.assertIsNone(
            REGEX_UUID.search(saida),
            msg="Saída do diagnóstico contém padrão de UUID.",
        )


class TesteContratoPrivacidadeEImutabilidade(unittest.TestCase):
    """Validação independente do contrato v1.0 e das fixtures simuladas."""

    def test_identificacao_equipamento_nao_define_campos_sensiveis(self) -> None:
        nomes_campos = {f.name for f in fields(IdentificacaoEquipamento)}
        proibidos = {
            "serial",
            "product_serial",
            "board_serial",
            "chassis_serial",
            "uuid",
            "product_uuid",
            "machine_id",
            "hostname",
            "usuario",
            "mac",
        }
        self.assertTrue(
            nomes_campos.isdisjoint(proibidos),
            msg=f"Campos sensíveis encontrados em IdentificacaoEquipamento: {nomes_campos & proibidos}",
        )

    def test_snapshot_e_componentes_sao_imutaveis(self) -> None:
        snap = ProvedorFicticio("normal").coletar_snapshot()
        with self.assertRaises(FrozenInstanceError):
            snap.somente_leitura = False  # type: ignore[misc]
        with self.assertRaises(FrozenInstanceError):
            snap.origem = "real"  # type: ignore[misc]
        with self.assertRaises(FrozenInstanceError):
            snap.recursos_opcionais.controle_fisico_autorizado = True  # type: ignore[misc]
        with self.assertRaises(FrozenInstanceError):
            snap.sensores[0].temperatura_c = 0.0  # type: ignore[misc]
        with self.assertRaises(FrozenInstanceError):
            snap.ventoinhas[0].rpm = 9999  # type: ignore[misc]

    def test_todos_cenarios_ficticios_preservam_privacidade_e_limites_ciclo_1(self) -> None:
        for cenario in CENARIOS_DISPONIVEIS:
            provedor = ProvedorFicticio(cenario)
            self.assertIsInstance(provedor, ProvedorLeitura)
            snap = provedor.coletar_snapshot()
            caps = provedor.capacidades()

            self.assertEqual(snap.origem, "simulado")
            self.assertTrue(snap.somente_leitura)
            self.assertFalse(snap.recursos_opcionais.controle_fisico_autorizado)
            self.assertEqual(caps["origem"], "simulado")
            self.assertTrue(caps["somente_leitura"])
            self.assertTrue(
                any("simulado" in aviso.lower() for aviso in snap.avisos),
                msg=f"Cenário {cenario!r} omitiu aviso explícito de dados simulados.",
            )

            serializado = json.dumps(snap.to_dict(), ensure_ascii=False)
            self.assertIsNone(
                REGEX_UUID.search(serializado),
                msg=f"Cenário {cenario!r} contém UUID no snapshot.",
            )
            self.assertNotIn("/var/home/", serializado)
            self.assertNotIn("/home/", serializado)

    def test_separacao_perfis_acer_e_tuned_no_cenario_conflito(self) -> None:
        snap = ProvedorFicticio("conflito_energia").coletar_snapshot()
        self.assertEqual(snap.perfil_termico.fonte, "acer-wmi")
        self.assertEqual(snap.perfil_termico.ativo, "performance")
        self.assertEqual(snap.energia_sistema.servico, "tuned-ppd")
        self.assertEqual(snap.energia_sistema.perfil_ativo, "power-saver")
        self.assertIsNotNone(snap.energia_sistema.conflito_potencial)
        self.assertTrue(snap.somente_leitura)

    def test_cenario_gpu_suspensa_e_leitura_invalida_nao_inventam_zero_graus(self) -> None:
        for cenario in ("gpu_suspensa", "leitura_invalida", "sensores_ausentes"):
            snap = ProvedorFicticio(cenario).coletar_snapshot()
            gpu = next(s for s in snap.sensores if s.chave == "gpu")
            self.assertFalse(gpu.disponivel, msg=f"GPU deveria estar indisponível em {cenario}")
            self.assertIsNone(gpu.temperatura_c)
            self.assertEqual(formatar_temperatura_pt(gpu.temperatura_c), "Indisponível")
            self.assertTrue(bool(gpu.motivo_indisponivel))

    def test_coerencia_capacidades_ficticio_sensores_ausentes_e_validacao_contrato(self) -> None:
        prov = ProvedorFicticio("sensores_ausentes")
        snap = prov.coletar_snapshot()
        caps = prov.capacidades()
        self.assertFalse(snap.energia_sistema.disponivel)
        self.assertFalse(caps["energia_sistema"])

        with self.assertRaises(ValueError):
            LeituraSensor("gpu", "GPU", 0.0, True)
        with self.assertRaises(ValueError):
            LeituraSensor("cpu", "CPU", 150.0, True)
        with self.assertRaises(ValueError):
            LeituraVentoinha("cpu", "Ventoinha CPU", 20001, "auto", True)
        with self.assertRaises(ValueError):
            SnapshotSistema(
                origem="real",
                equipamento=IdentificacaoEquipamento(),
                recursos_opcionais=EstadoRecursosOpcionais(controle_fisico_autorizado=True),
                somente_leitura=True,
            )

    def test_defaults_seguros_das_estruturas_do_contrato(self) -> None:
        snap = SnapshotSistema(origem="simulado", equipamento=IdentificacaoEquipamento())
        self.assertTrue(snap.somente_leitura)
        self.assertFalse(snap.recursos_opcionais.controle_fisico_autorizado)
        self.assertFalse(EstadoRecursosOpcionais().controle_fisico_autorizado)
        self.assertFalse(EstadoBateria().presente)
        self.assertFalse(EstadoPerfilTermico().disponivel)
        self.assertFalse(EstadoEnergiaSistema().disponivel)
        self.assertEqual(formatar_rpm_pt(0), "0 rpm")
        self.assertEqual(formatar_rpm_pt(None), "Indisponível")
        self.assertEqual(
            LeituraSensor("gpu", "GPU", None, False, "Suspensa").disponivel,
            False,
        )
        self.assertEqual(
            LeituraVentoinha("gpu", "Ventoinha GPU", 0, "auto", True).rpm,
            0,
        )


def _modulo_disponivel(nome: str) -> bool:
    try:
        return importlib.util.find_spec(nome) is not None
    except ModuleNotFoundError:
        return False


SCRIPT_INSTALACAO = RAIZ_REPO / "scripts" / "instalar-usuario.sh"


class TesteIntegracaoSegundaRodada(unittest.TestCase):
    """Validação independente da 2ª rodada (adaptador Linux, painel UI e empacotamento)."""

    @staticmethod
    def _leitor_tuned_indisponivel():
        from nitrofin.adaptador.tuned import LeitorTuneD, ResultadoComando

        return LeitorTuneD(
            dbus_reader=lambda: None,
            command_runner=lambda _args, _timeout: ResultadoComando(127, stderr="ausente"),
        )

    @unittest.skipUnless(
        _modulo_disponivel("nitrofin.adaptador"),
        "Aguardando integração da branch feature/adaptador-acer-tuned (Davi) em develop.",
    )
    def test_segunda_rodada_adaptador_linux_disponivel_e_contrato(self) -> None:
        from nitrofin.adaptador import ProvedorAcerLinux
        from nitrofin.adaptador.tuned import DadosDBusPowerProfiles, LeitorTuneD

        leitor_conflito = LeitorTuneD(
            dbus_reader=lambda: DadosDBusPowerProfiles(
                ativo="power-saver",
                perfis=("power-saver", "balanced", "performance"),
                drivers=("tuned",),
            )
        )
        with ArvoreSysfsFicticia() as arvore:
            arvore.popular_acer_completo(
                indice_hwmon=19,
                indice_perfil=6,
                perfil_ativo="performance",
                temp_gpu_mc=0,
                fan_gpu_rpm=0,
                dgpu_estado="suspended",
            )
            arvore.tornar_arvore_somente_leitura()
            antes = arvore.inventario_arquivos()

            provedor = ProvedorAcerLinux(
                arvore.raiz,
                leitor_energia=leitor_conflito,
                permitir_fallback_cpu=False,
            )
            self.assertIsInstance(provedor, ProvedorLeitura)
            snap = provedor.coletar_snapshot()
            depois = arvore.inventario_arquivos()

        self.assertEqual(antes, depois, msg="ProvedorAcerLinux alterou arquivos na árvore sysfs.")
        self.assertEqual(snap.origem, "simulado")
        self.assertTrue(snap.somente_leitura)
        self.assertFalse(snap.recursos_opcionais.controle_fisico_autorizado)

        gpu = next(s for s in snap.sensores if s.chave == "gpu")
        self.assertFalse(gpu.disponivel)
        self.assertIsNone(gpu.temperatura_c)
        fan_gpu = next(v for v in snap.ventoinhas if v.chave == "gpu")
        self.assertTrue(fan_gpu.disponivel)
        self.assertEqual(fan_gpu.rpm, 0)

        self.assertEqual(snap.perfil_termico.fonte, "acer-wmi")
        self.assertEqual(snap.perfil_termico.ativo, "performance")
        self.assertEqual(snap.energia_sistema.servico, "tuned-ppd")
        self.assertEqual(snap.energia_sistema.perfil_ativo, "power-saver")
        self.assertIsNotNone(snap.energia_sistema.conflito_potencial)

        serializado = json.dumps(snap.to_dict(), ensure_ascii=False)
        for campo, valor_sensivel in MARCADORES_SENSIVEIS_FICTICIOS.items():
            self.assertNotIn(valor_sensivel, serializado, msg=f"Adaptador vazou {campo}")
        self.assertIsNone(REGEX_UUID.search(serializado))

    @unittest.skipUnless(
        _modulo_disponivel("nitrofin.adaptador"),
        "Aguardando integração da branch feature/adaptador-acer-tuned (Davi) em develop.",
    )
    def test_adaptador_tolera_tuned_ausente_e_eacces_sem_excecao(self) -> None:
        from nitrofin.adaptador import ProvedorAcerLinux

        if E_ROOT:
            self.skipTest("Permissão 0000 é ignorada quando executado como root.")

        with ArvoreSysfsFicticia() as arvore:
            arvore.popular_permissao_negada_eacces()
            provedor = ProvedorAcerLinux(
                arvore.raiz,
                leitor_energia=self._leitor_tuned_indisponivel(),
                permitir_fallback_cpu=False,
            )
            snap = provedor.coletar_snapshot()

        self.assertFalse(snap.energia_sistema.disponivel)
        self.assertIsNone(snap.energia_sistema.perfil_ativo)
        cpu = next(s for s in snap.sensores if s.chave == "cpu")
        gpu = next(s for s in snap.sensores if s.chave == "gpu")
        self.assertFalse(cpu.disponivel)
        self.assertTrue(gpu.disponivel)
        self.assertEqual(gpu.temperatura_c, 52.0)

    @unittest.skipUnless(
        _modulo_disponivel("nitrofin.adaptador"),
        "Aguardando integração da branch feature/adaptador-acer-tuned (Davi) em develop.",
    )
    def test_adaptador_descarta_rpm_acima_do_teto_sem_explodir_contrato(self) -> None:
        """Regressão bloqueante: RPM > 20000 deve ser descartado, não disparar ValueError."""
        from nitrofin.adaptador import ProvedorAcerLinux

        with ArvoreSysfsFicticia() as arvore:
            arvore.popular_acer_completo(fan_cpu_rpm=25000, fan_gpu_rpm=3600)
            provedor = ProvedorAcerLinux(
                arvore.raiz,
                leitor_energia=self._leitor_tuned_indisponivel(),
                permitir_fallback_cpu=False,
            )
            snap = provedor.coletar_snapshot()

        fan_cpu = next(v for v in snap.ventoinhas if v.chave == "cpu")
        fan_gpu = next(v for v in snap.ventoinhas if v.chave == "gpu")
        self.assertFalse(fan_cpu.disponivel)
        self.assertIsNone(fan_cpu.rpm)
        self.assertTrue(fan_gpu.disponivel)
        self.assertEqual(fan_gpu.rpm, 3600)

    @unittest.skipUnless(
        _modulo_disponivel("nitrofin.adaptador"),
        "Aguardando integração da branch feature/adaptador-acer-tuned (Davi) em develop.",
    )
    def test_adaptador_contem_symlinks_fora_de_sys_root_e_nao_vaza_arquivo_externo(self) -> None:
        """Regressão bloqueante: symlinks fora de sys_root devem ser rejeitados."""
        from nitrofin.adaptador import ProvedorAcerLinux

        with ArvoreSysfsFicticia() as arvore:
            arvore.popular_acer_completo()
            externo = arvore.criar_arquivo_externo("segredo_adaptador.txt", MARCADOR_FORA_SYSFS)
            arvore.criar_symlink("class/dmi/id/product_name", externo)
            arvore.criar_symlink("class/platform-profile/platform-profile-3/profile", externo)
            provedor = ProvedorAcerLinux(
                arvore.raiz,
                leitor_energia=self._leitor_tuned_indisponivel(),
                permitir_fallback_cpu=False,
            )
            snap = provedor.coletar_snapshot()

        serializado = json.dumps(snap.to_dict(), ensure_ascii=False)
        self.assertNotIn(
            MARCADOR_FORA_SYSFS,
            serializado,
            msg="ProvedorAcerLinux seguiu symlink para fora de sys_root e vazou arquivo externo.",
        )
        self.assertIsNone(snap.equipamento.modelo)
        self.assertFalse(snap.perfil_termico.disponivel)

    @unittest.skipUnless(
        _modulo_disponivel("nitrofin.adaptador"),
        "Aguardando integração da branch feature/adaptador-acer-tuned (Davi) em develop.",
    )
    def test_adaptador_descarta_bordas_de_arredondamento_temperatura_sem_explodir_contrato(self) -> None:
        """Regressão bloqueante: 1..4 m°C e 149995..149999 m°C não podem gerar ValueError."""
        from nitrofin.adaptador import ProvedorAcerLinux

        for temp_mc in (1, 4, 149995, 149999):
            with self.subTest(temp_mc=temp_mc):
                with ArvoreSysfsFicticia() as arvore:
                    arvore.popular_acer_completo(temp_cpu_mc=temp_mc)
                    provedor = ProvedorAcerLinux(
                        arvore.raiz,
                        leitor_energia=self._leitor_tuned_indisponivel(),
                        permitir_fallback_cpu=False,
                    )
                    snap = provedor.coletar_snapshot()

                cpu = next(s for s in snap.sensores if s.chave == "cpu")
                self.assertFalse(cpu.disponivel)
                self.assertIsNone(cpu.temperatura_c)

    @unittest.skipUnless(
        _modulo_disponivel("nitrofin.ui"),
        "Aguardando integração da branch feature/painel-gnome-gtk4 (Elisa) em develop.",
    )
    def test_segunda_rodada_painel_ui_importavel_sem_root(self) -> None:
        from nitrofin.adaptador import ProvedorAcerLinux
        from nitrofin.ui.modelo import construir_estado_painel

        with ArvoreSysfsFicticia() as arvore:
            arvore.popular_gpu_suspensa(temp_gpu_zero=True, fan_gpu_zero=True)
            provedor = ProvedorAcerLinux(
                arvore.raiz,
                leitor_energia=self._leitor_tuned_indisponivel(),
                permitir_fallback_cpu=False,
            )
            estado = construir_estado_painel(provedor.coletar_snapshot())

        self.assertTrue(estado.somente_leitura)
        self.assertFalse(estado.controles_escrita_expostos)
        self.assertTrue(estado.eh_simulado)
        gpu = next(s for s in estado.sensores if s.chave == "gpu")
        self.assertFalse(gpu.disponivel)
        self.assertEqual(gpu.valor_texto, "Indisponível")
        self.assertNotIn("0 °C", gpu.valor_texto)

    @unittest.skipUnless(
        SCRIPT_INSTALACAO.is_file(),
        "Aguardando integração da branch feature/empacotamento-usuario (Nina) em develop.",
    )
    def test_segunda_rodada_instalacao_e_reversao_descartavel(self) -> None:
        with TemporaryDirectory(prefix="nitrofin-install-test-") as area:
            home_falso = Path(area) / "home"
            prefixo = home_falso / ".local"
            xdg_data = prefixo / "share"
            home_falso.mkdir(parents=True)

            env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "HOME": str(home_falso),
                "XDG_DATA_HOME": str(xdg_data),
                "PREFIX": str(prefixo),
            }

            for proibido in ("/usr", "/usr/local", "/etc", "/"):
                recusa = subprocess.run(
                    ["bash", str(SCRIPT_INSTALACAO), "--prefix", proibido, "--dry-run"],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                self.assertNotEqual(recusa.returncode, 0, msg=f"Instalador deveria recusar {proibido}")

            instalar = subprocess.run(
                ["bash", str(SCRIPT_INSTALACAO), "--prefix", str(prefixo)],
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(
                instalar.returncode,
                0,
                msg=f"Instalação descartável falhou: {instalar.stderr}\n{instalar.stdout}",
            )
            self.assertTrue(
                any(prefixo.rglob("*")),
                msg="Instalação não criou artefatos no prefixo descartável.",
            )

            # Atualização deve limpar arquivos obsoletos sob lib/nitrofin
            obsoleto = prefixo / "lib" / "nitrofin" / "nitrofin" / "_obsoleto_teste.py"
            obsoleto.write_text("# lixo\n", encoding="utf-8")
            atualizar = subprocess.run(
                ["bash", str(SCRIPT_INSTALACAO), "--update", "--prefix", str(prefixo)],
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(
                atualizar.returncode,
                0,
                msg=f"Atualização descartável falhou: {atualizar.stderr}\n{atualizar.stdout}",
            )
            self.assertFalse(obsoleto.exists(), msg="--update deixou arquivo obsoleto em lib/nitrofin.")

            desinstalar = subprocess.run(
                ["bash", str(SCRIPT_INSTALACAO), "--uninstall", "--prefix", str(prefixo)],
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(
                desinstalar.returncode,
                0,
                msg=f"Remoção descartável falhou: {desinstalar.stderr}\n{desinstalar.stdout}",
            )

            arquivos_restantes = [p for p in prefixo.rglob("*") if p.is_file() or p.is_symlink()] if prefixo.exists() else []
            self.assertEqual(
                arquivos_restantes,
                [],
                msg=f"Reversão incompleta — restaram arquivos: {arquivos_restantes}",
            )


if __name__ == "__main__":
    unittest.main()
