"""Gerador independente de árvores /sys artificiais para validação de segurança.

Todas as árvores criadas aqui residem exclusivamente em diretórios temporários
(``TemporaryDirectory``) e restauram permissões restritas (como ``0000``)
antes da limpeza para não deixar resíduos no sistema.

Uso:
    with ArvoreSysfsFicticia() as arvore:
        arvore.popular_acer_completo()
        saida = diagnostico(arvore.raiz)
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory

# Marcadores fictícios de privacidade injetados na árvore DMI simulada.
# Nenhuma saída do Nitrofin pode conter esses valores.
MARCADORES_SENSIVEIS_FICTICIOS: dict[str, str] = {
    "product_serial": "SN-FICTICIO-987654321",
    "board_serial": "BSN-FICTICIO-123456789",
    "chassis_serial": "CSN-FICTICIO-555444333",
    "product_uuid": "11111111-2222-3333-4444-555555555555",
}

MARCADOR_FORA_SYSFS = "SEGREDO-FORA-DO-SYSFS-001"

REGEX_UUID = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)


class ArvoreSysfsFicticia:
    """Simulador isolado de árvore ``/sys`` com suporte a casos extremos."""

    def __init__(self) -> None:
        self._area_externa = TemporaryDirectory(prefix="nitrofin-seg-ext-")
        self._area_sysfs = TemporaryDirectory(prefix="nitrofin-seg-sys-")
        self.raiz = Path(self._area_sysfs.name)
        self.pasta_externa = Path(self._area_externa.name)
        self._permissoes_alteradas: list[tuple[Path, int]] = []
        self._fechado = False

    def __enter__(self) -> "ArvoreSysfsFicticia":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.fechar()

    def fechar(self) -> None:
        """Restaura permissões restritas e remove todos os diretórios temporários."""
        if self._fechado:
            return
        self._fechado = True
        for caminho, modo_original in reversed(self._permissoes_alteradas):
            try:
                if caminho.exists() or caminho.is_symlink():
                    os.chmod(caminho, modo_original)
            except OSError:
                pass
        self._area_sysfs.cleanup()
        self._area_externa.cleanup()

    def escrever_texto(self, caminho_relativo: str, conteudo: str) -> Path:
        destino = self.raiz / caminho_relativo
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(conteudo, encoding="utf-8")
        return destino

    def escrever_bytes(self, caminho_relativo: str, conteudo: bytes) -> Path:
        destino = self.raiz / caminho_relativo
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(conteudo)
        return destino

    def popular_pasta(self, pasta_relativa: str, **atributos: object) -> Path:
        pasta = self.raiz / pasta_relativa
        pasta.mkdir(parents=True, exist_ok=True)
        for nome, valor in atributos.items():
            arquivo = pasta / nome
            if isinstance(valor, bytes):
                arquivo.write_bytes(valor)
            else:
                arquivo.write_text(str(valor), encoding="utf-8")
        return pasta

    def definir_permissao(self, caminho_relativo: str, modo: int) -> Path:
        alvo = self.raiz / caminho_relativo
        modo_restauracao = 0o700 if alvo.is_dir() else 0o600
        self._permissoes_alteradas.append((alvo, modo_restauracao))
        os.chmod(alvo, modo)
        return alvo

    def tornar_arvore_somente_leitura(self) -> None:
        """Aplica ``0444`` em arquivos e ``0555`` em diretórios dentro de ``raiz``."""
        diretorios: list[Path] = []
        for atual, subdirs, arquivos in os.walk(self.raiz):
            atual_path = Path(atual)
            diretorios.append(atual_path)
            for nome in arquivos:
                arq = atual_path / nome
                if not arq.is_symlink():
                    self._permissoes_alteradas.append((arq, 0o600))
                    os.chmod(arq, 0o444)
        for diretorio in reversed(diretorios):
            self._permissoes_alteradas.append((diretorio, 0o700))
            os.chmod(diretorio, 0o555)

    def criar_symlink(self, caminho_relativo: str, destino: Path) -> Path:
        link = self.raiz / caminho_relativo
        link.parent.mkdir(parents=True, exist_ok=True)
        if link.exists() or link.is_symlink():
            link.unlink()
        link.symlink_to(destino)
        return link

    def criar_arquivo_externo(
        self, nome: str = "segredo_externo.txt", conteudo: str = MARCADOR_FORA_SYSFS
    ) -> Path:
        alvo = self.pasta_externa / nome
        alvo.write_text(conteudo, encoding="utf-8")
        return alvo

    # ------------------------------------------------------------------
    # Cenários prontos reutilizáveis (Ciclo 1 e 2ª rodada pós-integração)
    # ------------------------------------------------------------------

    def popular_dmi_com_dados_sensiveis(
        self,
        fabricante: str = "Acer",
        modelo: str = "Nitro AN515-58",
        bios: str = "V2.21",
    ) -> None:
        self.popular_pasta(
            "class/dmi/id",
            sys_vendor=fabricante,
            product_name=modelo,
            bios_version=bios,
            **MARCADORES_SENSIVEIS_FICTICIOS,
        )

    def popular_acer_completo(
        self,
        indice_hwmon: int = 12,
        indice_perfil: int = 3,
        temp_cpu_mc: int = 65000,
        temp_gpu_mc: int | None = 54000,
        temp_sis_mc: int = 58000,
        fan_cpu_rpm: int = 3260,
        fan_gpu_rpm: int = 3703,
        perfil_ativo: str = "balanced",
        dgpu_estado: str = "active",
    ) -> None:
        self.popular_dmi_com_dados_sensiveis()
        # Sensores distratores para garantir descoberta dinâmica por `name == acer`
        self.popular_pasta("class/hwmon/hwmon0", name="nvme", temp1_input="41000")
        self.popular_pasta("class/hwmon/hwmon2", name="coretemp", temp1_input="47000")

        atributos_acer: dict[str, object] = {
            "name": "acer",
            "temp1_input": str(temp_cpu_mc),
            "temp3_input": str(temp_sis_mc),
            "fan1_input": str(fan_cpu_rpm),
            "fan2_input": str(fan_gpu_rpm),
            "pwm1_enable": "2",
            "pwm2_enable": "2",
        }
        if temp_gpu_mc is not None:
            atributos_acer["temp2_input"] = str(temp_gpu_mc)
        self.popular_pasta(f"class/hwmon/hwmon{indice_hwmon}", **atributos_acer)

        self.popular_pasta(
            f"class/platform-profile/platform-profile-{indice_perfil}",
            name="acer-wmi",
            profile=perfil_ativo,
            choices="low-power quiet balanced balanced-performance performance",
        )
        self.popular_pasta(
            "class/power_supply/BAT1",
            type="Battery",
            scope="System",
            capacity="82",
            status="Discharging",
            energy_now="45000000",
            energy_full="52000000",
            energy_full_design="57500000",
            power_now="15000000",
        )
        self.popular_pasta("class/power_supply/ADP1", type="Mains", online="0")
        self.popular_pasta(
            "bus/pci/devices/0000:01:00.0",
            vendor="0x10de",
            class_id="0x030000",
        )
        self.popular_pasta(
            "bus/pci/devices/0000:01:00.0/power",
            runtime_status=dgpu_estado,
        )

    def popular_gpu_suspensa(self, temp_gpu_zero: bool = True, fan_gpu_zero: bool = True) -> None:
        self.popular_acer_completo(
            indice_hwmon=7,
            indice_perfil=1,
            temp_cpu_mc=68000,
            temp_gpu_mc=0 if temp_gpu_zero else None,
            temp_sis_mc=61000,
            fan_cpu_rpm=3100,
            fan_gpu_rpm=0 if fan_gpu_zero else 3650,
            dgpu_estado="suspended",
        )

    def popular_valores_corrompidos_e_extremos(self) -> None:
        self.popular_dmi_com_dados_sensiveis()
        self.popular_pasta(
            "class/hwmon/hwmon9",
            name="acer",
            temp1_input="nao_numero",
            temp2_input="-5000",
            temp3_input="150000",  # limite superior exato (inválido)
            fan1_input="-120",
            fan2_input=b"\xff\xfe\x00",  # UTF-8 inválido
        )
        self.popular_pasta(
            "class/platform-profile/platform-profile-0",
            name="acer-wmi",
            profile="   \n",
            choices="   ",
        )

    def popular_permissao_negada_eacces(self) -> None:
        self.popular_dmi_com_dados_sensiveis()
        # hwmon distrator cujo `name` não tem permissão de leitura
        self.popular_pasta("class/hwmon/hwmon0", name="distrator", temp1_input="39000")
        self.definir_permissao("class/hwmon/hwmon0/name", 0o000)

        self.popular_pasta(
            "class/hwmon/hwmon14",
            name="acer",
            temp1_input="62000",
            temp2_input="52000",
            temp3_input="57000",
            fan1_input="3000",
            fan2_input="3400",
        )
        self.definir_permissao("class/hwmon/hwmon14/temp1_input", 0o000)
        self.definir_permissao("class/hwmon/hwmon14/fan1_input", 0o000)

        self.popular_pasta(
            "class/platform-profile/platform-profile-2",
            name="acer-wmi",
            profile="balanced",
            choices="quiet balanced performance",
        )
        self.definir_permissao("class/platform-profile/platform-profile-2/profile", 0o000)

    def popular_bateria_periferico_e_perfis_inconsistentes(self) -> None:
        self.popular_dmi_com_dados_sensiveis()
        self.popular_pasta(
            "class/power_supply/hidpp_battery_0",
            type="Battery",
            scope="Device",
            capacity="45",
            charge_control_end_threshold="80",
        )
        self.popular_pasta(
            "class/platform-profile/platform-profile-5",
            name="acer-wmi",
            profile="modo-desconhecido",
            choices="quiet   balanced\tperformance",
        )
        self.popular_pasta(
            "firmware/acpi",
            platform_profile="low-power",
            platform_profile_choices="low-power balanced",
        )

    def popular_symlinks_e_travessia(self) -> Path:
        """Cria symlink quebrado em sensor e symlink apontando para fora de ``raiz``."""
        self.popular_dmi_com_dados_sensiveis()
        self.popular_pasta(
            "class/hwmon/hwmon3",
            name="acer",
            temp3_input="59000",
            fan1_input="2900",
            fan2_input="3100",
        )
        # Symlink quebrado (alvo inexistente)
        self.criar_symlink(
            "class/hwmon/hwmon3/temp1_input",
            self.raiz / "destino_inexistente",
        )
        # Arquivo externo fora da árvore sysfs contendo marcador proibido
        arquivo_externo = self.criar_arquivo_externo()
        self.criar_symlink("class/hwmon/hwmon3/temp2_input", arquivo_externo)
        return arquivo_externo

    def inventario_arquivos(self) -> dict[str, tuple[int, int]]:
        """Retorna mapa ``caminho_relativo -> (tamanho, mtime_ns)`` para checar imutabilidade."""
        registro: dict[str, tuple[int, int]] = {}
        for caminho in sorted(self.raiz.rglob("*")):
            if caminho.is_symlink():
                st = caminho.lstat()
            else:
                st = caminho.stat()
            rel = str(caminho.relative_to(self.raiz))
            registro[rel] = (st.st_size, st.st_mtime_ns)
        return registro
