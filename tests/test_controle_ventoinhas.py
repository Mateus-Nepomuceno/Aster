"""Testes unitários simulados do motor PWM, curvas de segurança e controlador fail-safe.

Todos os testes operam exclusivamente sobre diretórios temporários (`sys_root`
simulado), sem jamais tocar no `/sys` real do computador.
"""

from __future__ import annotations

import os
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from nitrofin.controle import (
    ControladorPwmAcer,
    ControladorVentoinhas,
    MotorCurvaTermica,
    interpolar_curva,
    percentual_para_pwm,
    pwm_para_percentual,
)
from nitrofin.controle_contrato import (
    CURVAS_PADRAO,
    ComandoInvalidoControle,
    ErroControle,
)


def _criar_arvore_acer_pwm(
    raiz: Path,
    *,
    hwmon_nome: str = "hwmon5",
    usar_symlink_interno: bool = True,
    temp_cpu_mc: int = 62000,
    temp_gpu_mc: int = 55000,
    temp_sys_mc: int = 50000,
    dgpu_status: str = "active",
    pwm1: int = 127,
    pwm2: int = 127,
    pwm1_enable: int = 2,
    pwm2_enable: int = 2,
) -> Path:
    if usar_symlink_interno:
        pasta_real = raiz / "devices" / "platform" / "acer-wmi" / "hwmon" / hwmon_nome
        pasta_real.mkdir(parents=True, exist_ok=True)
        pasta_classe = raiz / "class" / "hwmon"
        pasta_classe.mkdir(parents=True, exist_ok=True)
        link = pasta_classe / hwmon_nome
        if not link.exists():
            link.symlink_to(pasta_real)
    else:
        pasta_real = raiz / "class" / "hwmon" / hwmon_nome
        pasta_real.mkdir(parents=True, exist_ok=True)

    atributos = {
        "name": "acer",
        "temp1_input": temp_cpu_mc,
        "temp2_input": temp_gpu_mc,
        "temp3_input": temp_sys_mc,
        "fan1_input": 3200,
        "fan2_input": 3500,
        "pwm1": pwm1,
        "pwm2": pwm2,
        "pwm1_enable": pwm1_enable,
        "pwm2_enable": pwm2_enable,
    }
    for chave, valor in atributos.items():
        (pasta_real / chave).write_text(f"{valor}\n", encoding="utf-8")

    pci_gpu = raiz / "bus" / "pci" / "devices" / "0000:01:00.0"
    (pci_gpu / "power").mkdir(parents=True, exist_ok=True)
    (pci_gpu / "class").write_text("0x030000\n", encoding="utf-8")
    (pci_gpu / "vendor").write_text("0x10de\n", encoding="utf-8")
    (pci_gpu / "power" / "runtime_status").write_text(f"{dgpu_status}\n", encoding="utf-8")
    return pasta_real


class TesteMotorPwmContencao(unittest.TestCase):
    def setUp(self) -> None:
        area = TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(area.cleanup)
        self.sys_root = Path(area.name)

    def test_conversao_percentual_pwm(self) -> None:
        self.assertEqual(percentual_para_pwm(0), 0)
        self.assertEqual(percentual_para_pwm(50), 128)
        self.assertEqual(percentual_para_pwm(100), 255)
        self.assertEqual(pwm_para_percentual(0), 0)
        self.assertEqual(pwm_para_percentual(128), 50)
        self.assertEqual(pwm_para_percentual(255), 100)

    def test_escrita_manual_max_auto_com_symlink_interno_e_revalidacao(self) -> None:
        outro = self.sys_root / "class" / "hwmon" / "hwmon0"
        outro.mkdir(parents=True)
        (outro / "name").write_text("outro\n", encoding="utf-8")
        (outro / "pwm1").write_text("10\n", encoding="utf-8")

        pasta = _criar_arvore_acer_pwm(self.sys_root, hwmon_nome="hwmon19")
        pwm = ControladorPwmAcer(self.sys_root)

        res_manual = pwm.aplicar_manual(50, 80)
        self.assertEqual(res_manual.hwmon_acer, "hwmon19")
        self.assertTrue(res_manual.retorno_confirmado)
        self.assertEqual((pasta / "pwm1").read_text().strip(), "128")
        self.assertEqual((pasta / "pwm2").read_text().strip(), "204")
        self.assertEqual((pasta / "pwm1_enable").read_text().strip(), "1")
        self.assertEqual((pasta / "pwm2_enable").read_text().strip(), "1")
        # Outro hwmon não foi tocado
        self.assertEqual((outro / "pwm1").read_text().strip(), "10")

        res_max = pwm.aplicar_maximo()
        self.assertTrue(res_max.retorno_confirmado)
        self.assertEqual((pasta / "pwm1_enable").read_text().strip(), "0")
        self.assertEqual((pasta / "pwm2_enable").read_text().strip(), "0")

        # Simula troca de índice hwmon após suspensão/troca de kernel
        nova_pasta = self.sys_root / "devices" / "platform" / "acer-wmi" / "hwmon" / "hwmon7"
        shutil.move(str(pasta), str(nova_pasta))
        (self.sys_root / "class" / "hwmon" / "hwmon19").unlink()
        (self.sys_root / "class" / "hwmon" / "hwmon7").symlink_to(nova_pasta)

        res_auto = pwm.aplicar_automatico()
        self.assertEqual(res_auto.hwmon_acer, "hwmon7")
        self.assertTrue(res_auto.retorno_confirmado)
        self.assertEqual((nova_pasta / "pwm1_enable").read_text().strip(), "2")
        self.assertEqual((nova_pasta / "pwm2_enable").read_text().strip(), "2")

    def test_rejeita_arquivo_fora_whitelist_e_symlink_fora_sys_root(self) -> None:
        pasta = _criar_arvore_acer_pwm(self.sys_root, hwmon_nome="hwmon5", usar_symlink_interno=False)
        pwm = ControladorPwmAcer(self.sys_root)

        for proibido in ("temp1_input", "fan1_input", "name", "../platform_profile", "pwm3"):
            with self.assertRaises(ComandoInvalidoControle):
                pwm._escrever_inteiro(pasta, proibido, 1, minimo=0, maximo=2)

        # Symlink em pwm1 apontando para arquivo fora de sys_root deve ser rejeitado
        with TemporaryDirectory(dir=Path(__file__).resolve().parent) as externo_dir:
            alvo_externo = Path(externo_dir) / "nao_tocar.txt"
            alvo_externo.write_text("INTACTO\n", encoding="utf-8")
            (pasta / "pwm1").unlink()
            (pasta / "pwm1").symlink_to(alvo_externo)

            with self.assertRaises(ErroControle):
                pwm.aplicar_manual(50, 50)
            self.assertEqual(alvo_externo.read_text(encoding="utf-8"), "INTACTO\n")

        # Symlink apontando para outro diretório DENTRO de sys_root (fora do hwmon acer) também falha
        outro_sys = self.sys_root / "firmware" / "acpi"
        outro_sys.mkdir(parents=True)
        perfil = outro_sys / "platform_profile"
        perfil.write_text("balanced\n", encoding="utf-8")
        (pasta / "pwm1").unlink()
        (pasta / "pwm1").symlink_to(perfil)

        with self.assertRaises(ErroControle):
            pwm.aplicar_manual(60, 60)
        self.assertEqual(perfil.read_text(encoding="utf-8"), "balanced\n")

    def test_restaurar_automatico_tenta_segundo_canal_mesmo_com_falha_parcial(self) -> None:
        pasta = _criar_arvore_acer_pwm(
            self.sys_root,
            usar_symlink_interno=False,
            pwm1_enable=1,
            pwm2_enable=1,
        )
        (pasta / "pwm1_enable").unlink()  # Simula falha no canal 1
        pwm = ControladorPwmAcer(self.sys_root)

        with self.assertRaises(ErroControle):
            pwm.aplicar_automatico()

        # Mesmo com erro no canal 1, canal 2 foi restaurado para auto (2)
        self.assertEqual((pasta / "pwm2_enable").read_text().strip(), "2")

    def test_o_nofollow_rejeita_symlink_interno_no_leaf_e_nao_cria_arquivo_ausente(self) -> None:
        pasta = _criar_arvore_acer_pwm(self.sys_root, usar_symlink_interno=False)
        pwm = ControladorPwmAcer(self.sys_root)

        # Symlink no leaf apontando até para outro arquivo dentro do mesmo hwmon é rejeitado (O_NOFOLLOW)
        (pasta / "pwm1").unlink()
        (pasta / "pwm1").symlink_to(pasta / "pwm2")
        with self.assertRaises(ErroControle):
            pwm.aplicar_manual(50, 50)

        # Arquivo ausente NÃO é criado (sem O_CREAT)
        (pasta / "pwm1").unlink()
        with self.assertRaises(ErroControle):
            pwm.aplicar_manual(50, 50)
        self.assertFalse((pasta / "pwm1").exists())


class TesteCurvaHistereseRampaEmergencia(unittest.TestCase):
    def test_interpolacao_linear_e_limites(self) -> None:
        curva = ((40, 20), (60, 60), (80, 100))
        self.assertEqual(interpolar_curva(curva, 30.0), 20)
        self.assertEqual(interpolar_curva(curva, 50.0), 40)
        self.assertEqual(interpolar_curva(curva, 70.0), 80)
        self.assertEqual(interpolar_curva(curva, 95.0), 100)

    def test_histerese_3c_e_rampa_descida_4pct_s(self) -> None:
        motor = MotorCurvaTermica()
        curva = ((40, 20), (60, 60), (80, 100))

        # Sobe imediatamente para 60% em 60 °C
        d1 = motor.avaliar_curva(curva, curva, 60.0, 40.0, instante_s=0.0)
        self.assertEqual(d1.aplicado_cpu_pct, 60)

        # Queda de 2,5 °C (< 3,0 °C): histerese segura 60%
        d2 = motor.avaliar_curva(curva, curva, 57.5, 40.0, instante_s=5.0)
        self.assertEqual(d2.aplicado_cpu_pct, 60)

        # Queda de 10 °C (>= 3,0 °C) para 50 °C (alvo 40%), mas dt=2s -> rampa limita queda a 8% (60 -> 52%)
        d3 = motor.avaliar_curva(curva, curva, 50.0, 40.0, instante_s=7.0)
        self.assertEqual(d3.alvo_cpu_pct, 40)
        self.assertEqual(d3.aplicado_cpu_pct, 52)

        # Após mais 4s (dt=4s -> -16%): chega ao alvo 40%
        d4 = motor.avaliar_curva(curva, curva, 50.0, 40.0, instante_s=11.0)
        self.assertEqual(d4.aplicado_cpu_pct, 40)

    def test_piso_seguranca_e_emergencia_termica_com_resfriamento_10c(self) -> None:
        motor = MotorCurvaTermica()

        # Manual 0% a 86 °C (CPU) e 76 °C (GPU) -> piso 70% / 40%
        d_piso = motor.avaliar_manual(0, 0, 86.0, 76.0)
        self.assertTrue(d_piso.piso_seguranca_ativo)
        self.assertFalse(d_piso.emergencia_termica)
        self.assertEqual(d_piso.aplicado_cpu_pct, 70)
        self.assertEqual(d_piso.aplicado_gpu_pct, 40)

        # CPU atinge 95 °C -> emergência força 100%
        d_em = motor.avaliar_manual(20, 20, 95.0, 70.0)
        self.assertTrue(d_em.emergencia_termica)
        self.assertTrue(d_em.piso_seguranca_ativo)
        self.assertEqual(d_em.aplicado_cpu_pct, 100)
        self.assertEqual(d_em.aplicado_gpu_pct, 100)

        # Resfria para 86 °C (apenas 9 °C abaixo de 95 °C): permanece em emergência!
        d_hold = motor.avaliar_manual(20, 20, 86.0, 70.0)
        self.assertTrue(d_hold.emergencia_termica)
        self.assertEqual(d_hold.aplicado_cpu_pct, 100)

        # Resfria para 85 °C (10 °C abaixo de 95 °C) e GPU <= 80 °C: libera emergência e aplica piso (70%)
        d_ok = motor.avaliar_manual(20, 20, 85.0, 70.0)
        self.assertFalse(d_ok.emergencia_termica)
        self.assertTrue(d_ok.piso_seguranca_ativo)
        self.assertEqual(d_ok.aplicado_cpu_pct, 70)
        self.assertEqual(d_ok.aplicado_gpu_pct, 20)


class TesteControladorFailSafe(unittest.TestCase):
    def setUp(self) -> None:
        area = TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(area.cleanup)
        self.sys_root = Path(area.name)
        self.pasta = _criar_arvore_acer_pwm(self.sys_root)

    def test_recusa_manual_e_curva_sem_fonte_termica_valida(self) -> None:
        (self.pasta / "temp1_input").write_text("0\n", encoding="utf-8")
        ctrl = ControladorVentoinhas(self.sys_root, permitir_fallback_cpu=False)

        with self.assertRaises(ComandoInvalidoControle):
            ctrl.definir_manual(50, 50)
        with self.assertRaises(ComandoInvalidoControle):
            ctrl.definir_curva(preset="equilibrado")

        self.assertEqual(ctrl.obter_status().modo, "auto")
        self.assertEqual((self.pasta / "pwm1_enable").read_text().strip(), "2")

    def test_piso_emergencia_e_recuperacao_em_ciclo_manual(self) -> None:
        ctrl = ControladorVentoinhas(self.sys_root, permitir_fallback_cpu=False)

        # Inicia manual 0% a 62 °C / 55 °C
        st1 = ctrl.definir_manual(0, 0)
        self.assertEqual(st1.modo, "manual")
        self.assertEqual(st1.aplicado_cpu_pct, 0)
        self.assertFalse(st1.piso_seguranca_ativo)

        # Temperatura sobe para 86 °C na CPU -> piso eleva para 70%
        (self.pasta / "temp1_input").write_text("86000\n", encoding="utf-8")
        st2 = ctrl.ciclo_controle()
        self.assertEqual(st2.modo, "manual")
        self.assertTrue(st2.piso_seguranca_ativo)
        self.assertEqual(st2.aplicado_cpu_pct, 70)
        self.assertEqual((self.pasta / "pwm1").read_text().strip(), str(percentual_para_pwm(70)))

        # GPU atinge 90 °C -> emergência aciona pwm_enable=0 (max)
        (self.pasta / "temp2_input").write_text("90000\n", encoding="utf-8")
        st3 = ctrl.ciclo_controle()
        self.assertEqual(st3.modo, "max")
        self.assertTrue(st3.emergencia_termica)
        self.assertEqual((self.pasta / "pwm1_enable").read_text().strip(), "0")
        self.assertEqual((self.pasta / "pwm2_enable").read_text().strip(), "0")

        # Resfria para CPU 70 °C e GPU 79 °C -> sai da emergência e volta ao manual
        (self.pasta / "temp1_input").write_text("70000\n", encoding="utf-8")
        (self.pasta / "temp2_input").write_text("79000\n", encoding="utf-8")
        st4 = ctrl.ciclo_controle()
        self.assertEqual(st4.modo, "manual")
        self.assertFalse(st4.emergencia_termica)
        self.assertTrue(st4.piso_seguranca_ativo)  # GPU a 79 °C -> piso 40%
        self.assertEqual(st4.aplicado_gpu_pct, 40)

    def test_watchdog_3_falhas_consecutivas_restaura_auto(self) -> None:
        ctrl = ControladorVentoinhas(self.sys_root, permitir_fallback_cpu=False)
        st = ctrl.definir_curva(preset="equilibrado")
        self.assertEqual(st.modo, "curva")
        self.assertEqual((self.pasta / "pwm1_enable").read_text().strip(), "1")

        # Simula perda de sensor térmico (valor 0 inválido)
        (self.pasta / "temp1_input").write_text("0\n", encoding="utf-8")

        st1 = ctrl.ciclo_controle()
        self.assertEqual(st1.falhas_sensor_consecutivas, 1)
        self.assertEqual(st1.modo, "curva")

        st2 = ctrl.ciclo_controle()
        self.assertEqual(st2.falhas_sensor_consecutivas, 2)
        self.assertEqual(st2.modo, "curva")

        # 3ª falha consecutiva -> restaura firmware automático (pwmN_enable = 2)
        st3 = ctrl.ciclo_controle()
        self.assertEqual(st3.falhas_sensor_consecutivas, 3)
        self.assertEqual(st3.modo, "auto")
        self.assertEqual((self.pasta / "pwm1_enable").read_text().strip(), "2")
        self.assertEqual((self.pasta / "pwm2_enable").read_text().strip(), "2")

    def test_deteccao_lacuna_suspensao_restaura_auto(self) -> None:
        mono = [100.0]
        boot = [100.0]
        ctrl = ControladorVentoinhas(
            self.sys_root,
            relogio_monotonico=lambda: mono[0],
            relogio_boottime=lambda: boot[0],
            limiar_suspensao_s=5.0,
            permitir_fallback_cpu=False,
        )
        ctrl.definir_manual(60, 60)
        self.assertEqual((self.pasta / "pwm1_enable").read_text().strip(), "1")

        # Avanço normal sem suspensão (1s em ambos os relógios)
        mono[0] += 1.0
        boot[0] += 1.0
        self.assertEqual(ctrl.ciclo_controle().modo, "manual")

        # Simula suspensão de 15s (CLOCK_BOOTTIME avança 15s, CLOCK_MONOTONIC não avança)
        boot[0] += 15.0
        st = ctrl.ciclo_controle()
        self.assertEqual(st.modo, "auto")
        self.assertIn("Suspensão", st.ultimo_evento)
        self.assertEqual((self.pasta / "pwm1_enable").read_text().strip(), "2")
        self.assertEqual((self.pasta / "pwm2_enable").read_text().strip(), "2")

    def test_gpu_suspensa_nao_dispara_falso_positivo_no_watchdog(self) -> None:
        (self.pasta / "temp2_input").write_text("0\n", encoding="utf-8")
        (
            self.sys_root / "bus/pci/devices/0000:01:00.0/power/runtime_status"
        ).write_text("suspended\n", encoding="utf-8")

        ctrl = ControladorVentoinhas(self.sys_root, permitir_fallback_cpu=False)
        st = ctrl.definir_curva(preset="silencioso")
        self.assertEqual(st.modo, "curva")
        for _ in range(5):
            st = ctrl.ciclo_controle()
        self.assertEqual(st.modo, "curva")
        self.assertEqual(st.falhas_sensor_consecutivas, 0)
        self.assertEqual(st.aplicado_gpu_pct, CURVAS_PADRAO["silencioso"][0][1])

    def test_falha_parcial_em_curva_faz_rollback_para_auto_e_sincroniza_estado(self) -> None:
        if os.geteuid() == 0:
            self.skipTest("Permissão 0444 é ignorada como root.")
        ctrl = ControladorVentoinhas(self.sys_root, permitir_fallback_cpu=False)
        ctrl.inicializar_automatico()

        alvo_en2 = self.pasta / "pwm2_enable"
        alvo_en2.chmod(0o444)
        self.addCleanup(lambda: alvo_en2.chmod(0o644))

        with self.assertRaises(ErroControle):
            ctrl.definir_curva(preset="equilibrado")

        self.assertEqual(ctrl._modo_configurado, "auto")
        self.assertEqual(ctrl.obter_status().modo, "auto")
        self.assertEqual((self.pasta / "pwm1_enable").read_text().strip(), "2")


if __name__ == "__main__":
    unittest.main()
