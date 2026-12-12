"""Testes unitários simulados da leitura TuneD (D-Bus, CLI e detecção de conflitos)."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from nitrofin.adaptador import (
    DadosDBusPowerProfiles,
    LeitorTuneD,
    ProvedorAcerLinux,
    ResultadoComando,
    avaliar_conflito_perfis,
)
from nitrofin.adaptador.tuned import _executar_comando_seguro
from nitrofin.contrato import EstadoEnergiaSistema, EstadoPerfilTermico


class TesteAdaptadorTuneD(unittest.TestCase):
    def test_leitura_dbus_tuned_ppd_sem_powerprofilesctl(self) -> None:
        leitor = LeitorTuneD(
            dbus_reader=lambda: DadosDBusPowerProfiles(
                ativo="balanced",
                perfis=("power-saver", "balanced", "performance"),
                drivers=("tuned",),
                destino="org.freedesktop.UPower.PowerProfiles",
            ),
            command_runner=lambda args, timeout: ResultadoComando(returncode=127),
        )
        estado = leitor.ler_estado()
        self.assertTrue(estado.disponivel)
        self.assertEqual(estado.servico, "tuned-ppd")
        self.assertEqual(estado.perfil_ativo, "balanced")
        self.assertEqual(estado.opcoes, ("power-saver", "balanced", "performance"))
        self.assertIsNone(estado.motivo_indisponivel)

    def test_fallback_dbus_via_busctl_json(self) -> None:
        chamadas: list[list[str]] = []

        def fake_runner(args: list[str], timeout: float) -> ResultadoComando:
            chamadas.append(args)
            if args[0] == "busctl" and args[-1] == "ActiveProfile":
                return ResultadoComando(
                    returncode=0,
                    stdout=json.dumps({"type": "s", "data": "power-saver"}),
                )
            if args[0] == "busctl" and args[-1] == "Profiles":
                return ResultadoComando(
                    returncode=0,
                    stdout=json.dumps(
                        {
                            "type": "aa{sv}",
                            "data": [
                                {"Profile": {"type": "s", "data": "power-saver"}, "Driver": {"type": "s", "data": "tuned"}},
                                {"Profile": {"type": "s", "data": "balanced"}, "Driver": {"type": "s", "data": "tuned"}},
                                {"Profile": {"type": "s", "data": "performance"}, "Driver": {"type": "s", "data": "tuned"}},
                            ],
                        }
                    ),
                )
            return ResultadoComando(returncode=1)

        leitor = LeitorTuneD(command_runner=fake_runner, usar_gio=False)
        estado = leitor.ler_estado()
        self.assertTrue(estado.disponivel)
        self.assertEqual(estado.servico, "tuned-ppd")
        self.assertEqual(estado.perfil_ativo, "power-saver")
        self.assertEqual(estado.opcoes, ("power-saver", "balanced", "performance"))
        self.assertTrue(any("--auto-start=no" in cmd for cmd in chamadas))

    def test_fallback_dbus_via_gdbus(self) -> None:
        saida_gdbus = (
            "({'ActiveProfile': <'performance'>, "
            "'Profiles': <[{'Profile': <'power-saver'>, 'Driver': <'tuned'>}, "
            "{'Profile': <'balanced'>, 'Driver': <'tuned'>}, "
            "{'Profile': <'performance'>, 'Driver': <'tuned'>}]>},)"
        )
        metodos_gdbus: list[str] = []

        def fake_runner(args: list[str], timeout: float) -> ResultadoComando:
            if args[0] == "gdbus":
                if "org.freedesktop.DBus.NameHasOwner" in args:
                    metodos_gdbus.append("NameHasOwner")
                    return ResultadoComando(returncode=0, stdout="(true,)\n")
                if "org.freedesktop.DBus.Properties.GetAll" in args:
                    metodos_gdbus.append("GetAll")
                    return ResultadoComando(returncode=0, stdout=saida_gdbus)
            return ResultadoComando(returncode=127)

        leitor = LeitorTuneD(command_runner=fake_runner, usar_gio=False)
        estado = leitor.ler_estado()
        self.assertTrue(estado.disponivel)
        self.assertEqual(estado.servico, "tuned-ppd")
        self.assertEqual(estado.perfil_ativo, "performance")
        self.assertEqual(estado.opcoes, ("power-saver", "balanced", "performance"))
        self.assertEqual(metodos_gdbus, ["NameHasOwner", "GetAll"])

    def test_fallback_gdbus_evita_auto_ativacao_quando_name_has_owner_falso(self) -> None:
        chamadas_getall: list[list[str]] = []

        def fake_runner(args: list[str], timeout: float) -> ResultadoComando:
            if args[0] == "gdbus":
                if "org.freedesktop.DBus.NameHasOwner" in args:
                    return ResultadoComando(returncode=0, stdout="(false,)\n")
                if "org.freedesktop.DBus.Properties.GetAll" in args:
                    chamadas_getall.append(args)
                    return ResultadoComando(returncode=0, stdout="({'ActiveProfile': <'balanced'>},)")
            return ResultadoComando(returncode=127)

        leitor = LeitorTuneD(command_runner=fake_runner, usar_gio=False)
        estado = leitor.ler_estado()
        self.assertFalse(estado.disponivel)
        self.assertEqual(chamadas_getall, [])

    def test_fallback_cli_tuned_adm_somente_leitura(self) -> None:
        comandos_vistos: list[list[str]] = []

        def fake_runner(args: list[str], timeout: float) -> ResultadoComando:
            comandos_vistos.append(args)
            if args == ["tuned-adm", "active"]:
                return ResultadoComando(
                    returncode=0,
                    stdout="Current active profile: balanced-battery\n",
                )
            if args == ["tuned-adm", "list"]:
                return ResultadoComando(
                    returncode=0,
                    stdout=(
                        "Available profiles:\n"
                        "- balanced                    - General non-specialized tuned profile\n"
                        "- balanced-battery            - Balanced profile biased towards power savings\n"
                        "- powersave                   - Optimize for low power consumption\n"
                        "- throughput-performance      - Broadly applicable tuning\n"
                        "Current active profile: balanced-battery\n"
                    ),
                )
            return ResultadoComando(returncode=127)

        leitor = LeitorTuneD(dbus_reader=lambda: None, command_runner=fake_runner)
        estado = leitor.ler_estado()
        self.assertTrue(estado.disponivel)
        self.assertEqual(estado.servico, "tuned")
        self.assertEqual(estado.perfil_ativo, "balanced-battery")
        self.assertIn("powersave", estado.opcoes)
        self.assertIn("throughput-performance", estado.opcoes)
        self.assertEqual(comandos_vistos, [["tuned-adm", "active"], ["tuned-adm", "list"]])

    def test_servico_indisponivel_retorna_estado_seguro(self) -> None:
        leitor = LeitorTuneD(
            dbus_reader=lambda: None,
            command_runner=lambda args, timeout: ResultadoComando(returncode=127),
        )
        estado = leitor.ler_estado()
        self.assertFalse(estado.disponivel)
        self.assertIsNone(estado.perfil_ativo)
        self.assertEqual(estado.opcoes, ())
        self.assertIsNotNone(estado.motivo_indisponivel)

    def test_conflito_perfis_divergentes_e_alinhados(self) -> None:
        acer_turbo = EstadoPerfilTermico(
            fonte="acer-wmi",
            ativo="performance",
            opcoes=("low-power", "quiet", "balanced", "balanced-performance", "performance"),
            disponivel=True,
        )
        acer_silencioso = EstadoPerfilTermico(
            fonte="acer-wmi",
            ativo="quiet",
            opcoes=("low-power", "quiet", "balanced", "balanced-performance", "performance"),
            disponivel=True,
        )
        acer_equilibrado = EstadoPerfilTermico(
            fonte="acer-wmi",
            ativo="balanced",
            opcoes=("low-power", "quiet", "balanced", "balanced-performance", "performance"),
            disponivel=True,
        )

        tuned_economia = EstadoEnergiaSistema(
            servico="tuned-ppd",
            perfil_ativo="power-saver",
            opcoes=("power-saver", "balanced", "performance"),
            disponivel=True,
        )
        tuned_desempenho = EstadoEnergiaSistema(
            servico="tuned-ppd",
            perfil_ativo="performance",
            opcoes=("power-saver", "balanced", "performance"),
            disponivel=True,
        )
        tuned_equilibrado = EstadoEnergiaSistema(
            servico="tuned-ppd",
            perfil_ativo="balanced",
            opcoes=("power-saver", "balanced", "performance"),
            disponivel=True,
        )

        conflito_1 = avaliar_conflito_perfis(acer_turbo, tuned_economia)
        self.assertIsNotNone(conflito_1)
        self.assertIn("Economia de energia", conflito_1 or "")
        self.assertIn("Turbo", conflito_1 or "")
        self.assertIn("Nenhuma alteração", conflito_1 or "")

        conflito_2 = avaliar_conflito_perfis(acer_silencioso, tuned_desempenho)
        self.assertIsNotNone(conflito_2)
        self.assertIn("Alto desempenho", conflito_2 or "")
        self.assertIn("Silencioso", conflito_2 or "")

        self.assertIsNone(avaliar_conflito_perfis(acer_equilibrado, tuned_equilibrado))
        self.assertIsNone(avaliar_conflito_perfis(acer_turbo, tuned_desempenho))
        self.assertIsNone(avaliar_conflito_perfis(acer_turbo, tuned_equilibrado))

    def test_provedor_integra_divergencia_sem_alterar_perfis(self) -> None:
        with TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
            base = Path(tmp)
            pasta_pp = base / "class/platform-profile/platform-profile-0"
            pasta_pp.mkdir(parents=True)
            (pasta_pp / "name").write_text("acer-wmi", encoding="utf-8")
            (pasta_pp / "profile").write_text("performance", encoding="utf-8")
            (pasta_pp / "choices").write_text(
                "low-power quiet balanced balanced-performance performance",
                encoding="utf-8",
            )

            leitor = LeitorTuneD(
                dbus_reader=lambda: DadosDBusPowerProfiles(
                    ativo="power-saver",
                    perfis=("power-saver", "balanced", "performance"),
                    drivers=("tuned",),
                )
            )
            provedor = ProvedorAcerLinux(sys_root=base, leitor_energia=leitor)
            snap = provedor.coletar_snapshot()

            self.assertEqual(snap.perfil_termico.ativo, "performance")
            self.assertEqual(snap.energia_sistema.perfil_ativo, "power-saver")
            self.assertIsNotNone(snap.energia_sistema.conflito_potencial)
            self.assertTrue(any("Divergência" in aviso for aviso in snap.avisos))
            self.assertTrue(snap.somente_leitura)

    def test_guarda_de_leitura_bloqueia_comandos_de_escrita(self) -> None:
        for cmd_proibido in (
            ["tuned-adm", "profile", "performance"],
            ["busctl", "set-property", "org.freedesktop.UPower.PowerProfiles"],
            ["powerprofilesctl", "set", "performance"],
        ):
            with self.assertRaises(ValueError):
                _executar_comando_seguro(cmd_proibido)


if __name__ == "__main__":
    unittest.main()
