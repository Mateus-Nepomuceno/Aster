"""Dados fictícios e isolados. Execute com python3 -B -m unittest -v."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from diagnostico.aster import diagnostico


class TesteAster(unittest.TestCase):
    def setUp(self):
        area = TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(area.cleanup)
        self.base = Path(area.name)

    def simular(self, pasta, **atributos):
        destino = self.base / pasta
        destino.mkdir(parents=True, exist_ok=True)
        for nome, valor in atributos.items():
            (destino / nome).write_text(str(valor), encoding="utf-8")

    def test_leituras_e_perfil_da_acer(self):
        self.simular("class/dmi/id", sys_vendor="Acer", product_name="Nitro AN515-58")
        self.simular("class/hwmon/hwmon0", name="outro", temp1_input=42000)
        self.simular("class/hwmon/hwmon19", name="acer", temp1_input=53750,
                     temp2_input=49000, temp3_input=36000, fan1_input=3250, fan2_input=0)
        self.simular("class/platform-profile/platform-profile-4", name="acer-wmi",
                     profile="balanced", choices="quiet balanced performance")
        self.simular("class/power_supply/BAT0", type="Battery", charge_control_end_threshold=80)
        self.simular("devices/platform/acer-wmi/four_zoned_kb", per_zone_mode="0")
        saida = diagnostico(self.base)
        for esperado in ("Acer Nitro AN515-58", "53,75 °C", "49 °C", "36 °C",
                         "3250 rpm", "Ventoinha 0 rpm", "(Acer)  balanced",
                         "quiet · balanced · performance", "Limite de carga  detectado",
                         "(Linuwu)  detectado"):
            self.assertIn(esperado, saida)
        self.assertNotIn("42 °C", saida)

    def test_ausencia_total(self):
        saida = diagnostico(self.base)
        self.assertIn("Sensores Acer indisponíveis", saida)
        self.assertIn("Perfis anunciados  indisponível", saida)
        self.assertEqual(saida.count("não detectado"), 2)

    def test_placa_suspensa_e_sensor_invalido(self):
        self.simular("class/hwmon/hwmon5", name="acer", temp1_input="x",
                     temp2_input=0, fan1_input=-1, fan2_input=3600)
        self.simular("firmware/acpi", platform_profile="quiet")
        self.simular("class/power_supply/mouse", type="Battery", scope="Device",
                     charge_control_end_threshold=80)
        saida = diagnostico(self.base)
        self.assertNotIn("0 °C", saida)
        self.assertIn("Temperatura indisponível  ·  Ventoinha 3600 rpm", saida)
        self.assertIn("(ACPI do sistema)  quiet", saida)
        self.assertIn("Limite de carga  não detectado", saida)
        self.assertNotIn("-1 rpm", saida)


if __name__ == "__main__":
    unittest.main()
