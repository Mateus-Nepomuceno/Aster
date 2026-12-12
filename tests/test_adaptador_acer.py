"""Testes unitários simulados do adaptador sysfs Acer (modo somente leitura)."""

from __future__ import annotations

import errno
import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nitrofin.adaptador import (
    DadosDBusPowerProfiles,
    LeitorTuneD,
    ProvedorAcerLinux,
    ResultadoComando,
    ler_ventoinhas,
)
from nitrofin.adaptador.sysfs import ResultadoLeituraArquivo
from nitrofin.contrato import ProvedorLeitura


def _leitor_energia_simulado(
    ativo: str = "balanced",
    perfis: tuple[str, ...] = ("power-saver", "balanced", "performance"),
    drivers: tuple[str, ...] = ("tuned",),
) -> LeitorTuneD:
    return LeitorTuneD(
        dbus_reader=lambda: DadosDBusPowerProfiles(
            ativo=ativo,
            perfis=perfis,
            drivers=drivers,
            destino="org.freedesktop.UPower.PowerProfiles",
        ),
        command_runner=lambda args, timeout: ResultadoComando(returncode=127),
    )


class TesteAdaptadorAcer(unittest.TestCase):
    def setUp(self) -> None:
        area = TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(area.cleanup)
        self.sys_root = Path(area.name)

    def simular(self, pasta: str, **atributos: object) -> Path:
        destino = self.sys_root / pasta
        destino.mkdir(parents=True, exist_ok=True)
        for nome, valor in atributos.items():
            arquivo = destino / nome
            if isinstance(valor, bytes):
                arquivo.write_bytes(valor)
            else:
                arquivo.write_text(str(valor), encoding="utf-8")
        return destino

    def test_coleta_completa_an515_58_simulado_e_privacidade(self) -> None:
        self.simular(
            "class/dmi/id",
            sys_vendor="Acer",
            product_name="Nitro AN515-58",
            bios_version="V2.21",
            # Campos sensíveis que NUNCA podem vazar no snapshot:
            product_serial="SN-SECRETO-12345",
            board_serial="BOARD-SECRETO-999",
            product_uuid="00000000-1111-2222-3333-444444444444",
        )
        self.simular("module/acer_wmi", refcnt="1")
        self.simular(
            "firmware/efi/efivars",
            **{"SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c": b"\x06\x00\x00\x00\x01"},
        )
        self.simular("class/hwmon/hwmon0", name="outro", temp1_input=42000)
        self.simular(
            "class/hwmon/hwmon19",
            name="acer",
            temp1_input=53750,
            temp2_input=49000,
            temp3_input=36000,
            fan1_input=3250,
            fan2_input=0,  # 0 RPM válido deve ser preservado
            pwm1_enable=2,
            pwm2_enable=0,
        )
        self.simular(
            "class/platform-profile/platform-profile-4",
            name="acer-wmi",
            profile="balanced",
            choices="low-power quiet balanced balanced-performance performance",
        )
        self.simular(
            "bus/pci/devices/0000:00:02.0",
            **{"class": "0x030000", "vendor": "0x8086"},
        )
        self.simular("bus/pci/devices/0000:00:02.0/power", runtime_status="active")
        self.simular(
            "bus/pci/devices/0000:01:00.0",
            **{"class": "0x030000", "vendor": "0x10de"},
        )
        self.simular("bus/pci/devices/0000:01:00.0/power", runtime_status="active")

        self.simular("class/power_supply/ACAD", type="Mains", online="0")
        self.simular(
            "class/power_supply/BAT1",
            type="Battery",
            status="Discharging",
            capacity="79",
            charge_full="2407000",
            charge_full_design="3733000",
            current_now="1874000",
            voltage_now="15495000",
        )
        # Dispositivo com scope == Device deve ser ignorado
        self.simular(
            "class/power_supply/mouse_bt",
            type="Battery",
            scope="Device",
            capacity="10",
            charge_control_end_threshold="80",
        )

        provedor = ProvedorAcerLinux(
            sys_root=self.sys_root,
            leitor_energia=_leitor_energia_simulado(),
            kernel="7.2.11-test",
        )
        self.assertIsInstance(provedor, ProvedorLeitura)

        snap = provedor.coletar_snapshot()
        self.assertEqual(snap.origem, "simulado")
        self.assertTrue(snap.somente_leitura)
        self.assertFalse(snap.recursos_opcionais.controle_fisico_autorizado)

        # Identificação sem vazamento de dados sensíveis
        self.assertEqual(snap.equipamento.fabricante, "Acer")
        self.assertEqual(snap.equipamento.modelo, "Nitro AN515-58")
        self.assertEqual(snap.equipamento.bios, "V2.21")
        self.assertEqual(snap.equipamento.kernel, "7.2.11-test")
        self.assertTrue(snap.equipamento.driver_acer_presente)
        self.assertTrue(snap.equipamento.secure_boot_ativo)

        serializado = json.dumps(snap.to_dict(), ensure_ascii=False)
        for segredo in ("SN-SECRETO-12345", "BOARD-SECRETO-999", "00000000-1111-2222-3333-444444444444"):
            self.assertNotIn(segredo, serializado)

        # Sensores e ventoinhas
        sensores = {s.chave: s for s in snap.sensores}
        self.assertEqual(sensores["cpu"].temperatura_c, 53.75)
        self.assertEqual(sensores["gpu"].temperatura_c, 49.0)
        self.assertEqual(sensores["sistema"].temperatura_c, 36.0)
        self.assertTrue(all(s.disponivel for s in snap.sensores))

        fans = {v.chave: v for v in snap.ventoinhas}
        self.assertEqual(fans["cpu"].rpm, 3250)
        self.assertEqual(fans["cpu"].modo_firmware, "auto")
        self.assertEqual(fans["gpu"].rpm, 0)
        self.assertTrue(fans["gpu"].disponivel)
        self.assertEqual(fans["gpu"].modo_firmware, "max")

        # Perfil térmico e bateria
        self.assertEqual(snap.perfil_termico.fonte, "acer-wmi")
        self.assertEqual(snap.perfil_termico.ativo, "balanced")
        self.assertEqual(len(snap.perfil_termico.opcoes), 5)

        self.assertTrue(snap.bateria.presente)
        self.assertEqual(snap.bateria.carga_pct, 79)
        self.assertEqual(snap.bateria.status, "Descarregando")
        self.assertFalse(snap.bateria.energia_ac)
        self.assertAlmostEqual(snap.bateria.saude_pct or 0.0, 64.5, places=1)
        self.assertAlmostEqual(snap.bateria.potencia_w or 0.0, 29.04, places=2)
        self.assertFalse(snap.bateria.limite_carga_suportado)

        caps = provedor.capacidades()
        self.assertEqual(caps["hwmon_acer"], "hwmon19")
        self.assertEqual(caps["platform_profile_fonte"], "acer-wmi")
        self.assertFalse(caps["controle_fisico_autorizado"])

    def test_gpu_suspensa_nao_inventa_temperatura_nem_usa_valor_obsoleto(self) -> None:
        self.simular(
            "class/hwmon/hwmon5",
            name="acer",
            temp1_input=65000,
            temp2_input=48000,  # Mesmo com leitura obsoleta no EC, dGPU suspensa deve prevalecer
            temp3_input=58000,
            fan1_input=3100,
            fan2_input=3500,
        )
        self.simular(
            "bus/pci/devices/0000:01:00.0",
            **{"class": "0x030000", "vendor": "0x10de"},
        )
        self.simular("bus/pci/devices/0000:01:00.0/power", runtime_status="suspended")

        provedor = ProvedorAcerLinux(
            sys_root=self.sys_root,
            leitor_energia=_leitor_energia_simulado(),
            permitir_fallback_cpu=False,
        )
        snap = provedor.coletar_snapshot()
        self.assertEqual(snap.dgpu_estado, "suspended")
        gpu = next(s for s in snap.sensores if s.chave == "gpu")
        self.assertFalse(gpu.disponivel)
        self.assertIsNone(gpu.temperatura_c)
        self.assertIn("suspensa", (gpu.motivo_indisponivel or "").lower())

    def test_ausencia_total_de_sensores_sem_excecao(self) -> None:
        provedor = ProvedorAcerLinux(
            sys_root=self.sys_root,
            leitor_energia=LeitorTuneD(
                dbus_reader=lambda: None,
                command_runner=lambda args, timeout: ResultadoComando(returncode=127),
            ),
            kernel="7.2.11-test",
        )
        snap = provedor.coletar_snapshot()
        self.assertFalse(snap.equipamento.driver_acer_presente)
        self.assertTrue(all(not s.disponivel and s.temperatura_c is None for s in snap.sensores))
        self.assertTrue(all(not v.disponivel and v.rpm is None for v in snap.ventoinhas))
        self.assertFalse(snap.perfil_termico.disponivel)
        self.assertFalse(snap.energia_sistema.disponivel)
        self.assertFalse(snap.bateria.presente)
        self.assertIsNone(provedor.ultima_leitura_valida_em)
        self.assertIsNone(provedor.tempo_desde_ultima_valida_s())

    def test_valores_invalidos_e_fora_da_faixa_sao_descartados(self) -> None:
        self.simular(
            "class/hwmon/hwmon3",
            name="acer",
            temp1_input="nao_numerico",
            temp2_input=0,
            temp3_input=150000,  # >= 150000 m°C fora da faixa
            fan1_input=-1,
            fan2_input="abc",
            pwm1_enable=1,
        )
        provedor = ProvedorAcerLinux(
            sys_root=self.sys_root,
            leitor_energia=_leitor_energia_simulado(),
            permitir_fallback_cpu=False,
        )
        snap = provedor.coletar_snapshot()
        sensores = {s.chave: s for s in snap.sensores}
        for chave in ("cpu", "gpu", "sistema"):
            self.assertFalse(sensores[chave].disponivel)
            self.assertIsNone(sensores[chave].temperatura_c)
            self.assertTrue(bool(sensores[chave].motivo_indisponivel))

        fans = {v.chave: v for v in snap.ventoinhas}
        self.assertFalse(fans["cpu"].disponivel)
        self.assertIsNone(fans["cpu"].rpm)
        self.assertEqual(fans["cpu"].modo_firmware, "custom")
        self.assertIn("negativo", (fans["cpu"].motivo_indisponivel or "").lower())

        self.assertFalse(fans["gpu"].disponivel)
        self.assertIsNone(fans["gpu"].rpm)
        # pwm2_enable ausente -> informado como auto
        self.assertEqual(fans["gpu"].modo_firmware, "auto")

    def test_pwm_enable_enxio_informa_modo_auto(self) -> None:
        self.simular(
            "class/hwmon/hwmon7",
            name="acer",
            fan1_input=2800,
            fan2_input=3100,
            pwm1_enable=2,
            pwm2_enable=2,
        )
        real_ler = __import__("nitrofin.adaptador.sysfs", fromlist=["ler_arquivo_sysfs"]).ler_arquivo_sysfs

        def fake_ler(caminho: Path, **kwargs: object) -> ResultadoLeituraArquivo:
            if caminho.name == "pwm2_enable":
                return ResultadoLeituraArquivo(
                    existe=True,
                    texto=None,
                    erro_errno=errno.ENXIO,
                    motivo_erro="Erro de leitura no kernel (errno 6)",
                )
            return real_ler(caminho, **kwargs)

        with patch("nitrofin.adaptador.sysfs.ler_arquivo_sysfs", side_effect=fake_ler):
            fans = {v.chave: v for v in ler_ventoinhas(self.sys_root)}

        self.assertEqual(fans["cpu"].modo_firmware, "auto")
        self.assertEqual(fans["gpu"].modo_firmware, "auto")
        self.assertEqual(fans["gpu"].rpm, 3100)

    def test_fallback_cpu_package_sem_sobrescrever_rotulo_nem_acer_valido(self) -> None:
        self.simular(
            "class/hwmon/hwmon6",
            name="coretemp",
            temp1_label="Package id 0",
            temp1_input=62000,
        )
        # Caso 1: hwmon acer ausente -> usa fallback coretemp mantendo rótulo "Processador"
        provedor = ProvedorAcerLinux(
            sys_root=self.sys_root,
            leitor_energia=_leitor_energia_simulado(),
        )
        snap1 = provedor.coletar_snapshot()
        cpu1 = next(s for s in snap1.sensores if s.chave == "cpu")
        self.assertTrue(cpu1.disponivel)
        self.assertEqual(cpu1.rotulo, "Processador")
        self.assertEqual(cpu1.temperatura_c, 62.0)
        self.assertTrue(any("fallback" in a.lower() for a in snap1.avisos))

        # Caso 2: hwmon acer válido -> prevalece sobre coretemp
        self.simular(
            "class/hwmon/hwmon8",
            name="acer",
            temp1_input=71000,
            temp2_input=55000,
            temp3_input=52000,
        )
        snap2 = provedor.coletar_snapshot()
        cpu2 = next(s for s in snap2.sensores if s.chave == "cpu")
        self.assertEqual(cpu2.rotulo, "Processador")
        self.assertEqual(cpu2.temperatura_c, 71.0)
        self.assertFalse(any("fallback" in a.lower() for a in snap2.avisos))

    def test_fallback_acpi_e_recursos_opcionais_sem_controle_autorizado(self) -> None:
        self.simular(
            "firmware/acpi",
            platform_profile="quiet",
            platform_profile_choices="low-power quiet balanced performance",
        )
        self.simular("class/power_supply/AC0", type="Mains", online="1")
        self.simular(
            "class/power_supply/BAT0",
            type="Battery",
            status="Charging",
            capacity="80",
            energy_full="52000000",
            energy_full_design="57000000",
            power_now="21500000",
            charge_control_end_threshold="80",
        )
        self.simular("devices/platform/acer-wmi/four_zoned_kb", per_zone_mode="0")

        provedor = ProvedorAcerLinux(
            sys_root=self.sys_root,
            leitor_energia=_leitor_energia_simulado(),
        )
        snap = provedor.coletar_snapshot()
        self.assertEqual(snap.perfil_termico.fonte, "acpi")
        self.assertEqual(snap.perfil_termico.ativo, "quiet")
        self.assertTrue(snap.bateria.energia_ac)
        self.assertEqual(snap.bateria.status, "Carregando")
        self.assertAlmostEqual(snap.bateria.potencia_w or 0.0, 21.5, places=1)
        self.assertTrue(snap.bateria.limite_carga_suportado)
        self.assertEqual(snap.bateria.limite_carga_pct, 80)

        self.assertTrue(snap.recursos_opcionais.rgb_quatro_zonas_detectado)
        self.assertEqual(snap.recursos_opcionais.rgb_driver, "acer-wmi")
        self.assertTrue(snap.recursos_opcionais.limite_carga_detectado)
        self.assertFalse(snap.recursos_opcionais.controle_fisico_autorizado)

    def test_revalidacao_dinamica_apos_mudanca_de_indice_hwmon_e_relogio(self) -> None:
        self.simular(
            "class/hwmon/hwmon5",
            name="acer",
            temp1_input=60000,
            temp2_input=50000,
            temp3_input=45000,
            fan1_input=2400,
            fan2_input=2600,
        )
        instante = [100.0]
        provedor = ProvedorAcerLinux(
            sys_root=self.sys_root,
            leitor_energia=_leitor_energia_simulado(),
            relogio=lambda: instante[0],
        )

        snap1 = provedor.coletar_snapshot()
        self.assertEqual(next(s for s in snap1.sensores if s.chave == "cpu").temperatura_c, 60.0)
        self.assertIsNotNone(provedor.ultima_leitura_valida_em)
        self.assertEqual(provedor.tempo_desde_ultima_valida_s(), 0.0)

        # Simula troca de índice hwmon após suspensão/troca de kernel
        shutil.move(
            str(self.sys_root / "class/hwmon/hwmon5"),
            str(self.sys_root / "class/hwmon/hwmon11"),
        )
        (self.sys_root / "class/hwmon/hwmon11/temp1_input").write_text("67500", encoding="utf-8")

        instante[0] = 112.5
        self.assertEqual(provedor.tempo_desde_ultima_valida_s(), 12.5)

        snap2 = provedor.coletar_snapshot()
        self.assertEqual(next(s for s in snap2.sensores if s.chave == "cpu").temperatura_c, 67.5)
        self.assertEqual(provedor.capacidades()["hwmon_acer"], "hwmon11")

    def test_erro_permissao_e_diferenciado_de_ausencia(self) -> None:
        self.simular(
            "class/hwmon/hwmon4",
            name="acer",
            temp1_input=62000,
            temp2_input=50000,
            temp3_input=49000,
            fan1_input=3000,
            fan2_input=3200,
        )
        real_ler = __import__("nitrofin.adaptador.sysfs", fromlist=["ler_arquivo_sysfs"]).ler_arquivo_sysfs

        def fake_ler(caminho: Path, **kwargs: object) -> ResultadoLeituraArquivo:
            if caminho.name in ("temp1_input", "fan1_input"):
                return ResultadoLeituraArquivo(
                    existe=True,
                    texto=None,
                    erro_errno=errno.EACCES,
                    motivo_erro="Sem permissão de leitura",
                )
            return real_ler(caminho, **kwargs)

        provedor = ProvedorAcerLinux(
            sys_root=self.sys_root,
            leitor_energia=_leitor_energia_simulado(),
            permitir_fallback_cpu=False,
        )
        with patch("nitrofin.adaptador.sysfs.ler_arquivo_sysfs", side_effect=fake_ler):
            snap = provedor.coletar_snapshot()

        cpu = next(s for s in snap.sensores if s.chave == "cpu")
        fan_cpu = next(v for v in snap.ventoinhas if v.chave == "cpu")
        self.assertFalse(cpu.disponivel)
        self.assertIn("permissão", (cpu.motivo_indisponivel or "").lower())
        self.assertFalse(fan_cpu.disponivel)
        self.assertIn("permissão", (fan_cpu.motivo_indisponivel or "").lower())

    def test_teto_superior_rpm_descarta_valor_implausivel(self) -> None:
        self.simular(
            "class/hwmon/hwmon5",
            name="acer",
            temp1_input=60000,
            temp2_input=50000,
            temp3_input=45000,
            fan1_input=20001,
            fan2_input=20000,
        )
        provedor = ProvedorAcerLinux(
            sys_root=self.sys_root,
            leitor_energia=_leitor_energia_simulado(),
            permitir_fallback_cpu=False,
        )
        snap = provedor.coletar_snapshot()
        fans = {v.chave: v for v in snap.ventoinhas}
        self.assertFalse(fans["cpu"].disponivel)
        self.assertIsNone(fans["cpu"].rpm)
        self.assertIn("faixa", (fans["cpu"].motivo_indisponivel or "").lower())
        self.assertTrue(fans["gpu"].disponivel)
        self.assertEqual(fans["gpu"].rpm, 20000)

    def test_bordas_arredondamento_temperatura_nao_disparam_erro(self) -> None:
        for invalido in (1, 4, 149995, 149999):
            with self.subTest(invalido=invalido):
                self.simular(
                    "class/hwmon/hwmon5",
                    name="acer",
                    temp1_input=invalido,
                    temp2_input=50000,
                    temp3_input=45000,
                )
                provedor = ProvedorAcerLinux(
                    sys_root=self.sys_root,
                    leitor_energia=_leitor_energia_simulado(),
                    permitir_fallback_cpu=False,
                )
                snap = provedor.coletar_snapshot()
                cpu = next(s for s in snap.sensores if s.chave == "cpu")
                self.assertFalse(cpu.disponivel)
                self.assertIsNone(cpu.temperatura_c)

        for valido, esperado in ((5, 0.01), (149994, 149.99)):
            with self.subTest(valido=valido):
                self.simular(
                    "class/hwmon/hwmon5",
                    name="acer",
                    temp1_input=valido,
                    temp2_input=50000,
                    temp3_input=45000,
                )
                provedor = ProvedorAcerLinux(
                    sys_root=self.sys_root,
                    leitor_energia=_leitor_energia_simulado(),
                    permitir_fallback_cpu=False,
                )
                snap = provedor.coletar_snapshot()
                cpu = next(s for s in snap.sensores if s.chave == "cpu")
                self.assertTrue(cpu.disponivel)
                self.assertEqual(cpu.temperatura_c, esperado)

    def test_contencao_symlinks_externos_preserva_internos_e_limite_de_tamanho(self) -> None:
        # Symlink interno legítimo (espelha /sys/class/hwmon/hwmon* -> ../../devices/...)
        alvo_interno = self.simular(
            "devices/platform/acer-wmi/hwmon/hwmon5",
            name="acer",
            temp1_input=64000,
            temp2_input=51000,
            temp3_input=48000,
            fan1_input=3100,
            fan2_input=3400,
        )
        pasta_hwmon = self.sys_root / "class/hwmon"
        pasta_hwmon.mkdir(parents=True, exist_ok=True)
        (pasta_hwmon / "hwmon5").symlink_to(alvo_interno)

        # Arquivo gigante (> 4096 bytes) deve ser rejeitado com segurança
        self.simular("class/dmi/id", sys_vendor="A" * 5000, bios_version="V2.21")

        # Symlink apontando para fora de sys_root deve ser bloqueado
        with TemporaryDirectory(dir=Path(__file__).resolve().parent) as externo_dir:
            segredo = Path(externo_dir) / "externo.txt"
            segredo.write_text("SEGREDO-EXTERNO-NAO-VAZAR", encoding="utf-8")
            (self.sys_root / "class/dmi/id/product_name").symlink_to(segredo)

            provedor = ProvedorAcerLinux(
                sys_root=self.sys_root,
                leitor_energia=_leitor_energia_simulado(),
                permitir_fallback_cpu=False,
            )
            snap = provedor.coletar_snapshot()

        self.assertIsNone(snap.equipamento.fabricante)
        self.assertIsNone(snap.equipamento.modelo)
        self.assertEqual(snap.equipamento.bios, "V2.21")
        self.assertNotIn("SEGREDO-EXTERNO-NAO-VAZAR", json.dumps(snap.to_dict(), ensure_ascii=False))
        cpu = next(s for s in snap.sensores if s.chave == "cpu")
        self.assertTrue(cpu.disponivel)
        self.assertEqual(cpu.temperatura_c, 64.0)


if __name__ == "__main__":
    unittest.main()
