"""Provedor de leituras fictícias para desenvolvimento paralelo de UI e testes.

Todos os snapshots emitidos aqui marcam explicitamente origem="simulado" para
nunca serem confundidos com medições físicas do notebook.
"""

from __future__ import annotations

from .contrato import (
    EstadoBateria,
    EstadoEnergiaSistema,
    EstadoPerfilTermico,
    EstadoRecursosOpcionais,
    IdentificacaoEquipamento,
    LeituraSensor,
    LeituraVentoinha,
    SnapshotSistema,
)

CENARIOS_DISPONIVEIS = (
    "normal",
    "gpu_suspensa",
    "sensores_ausentes",
    "conflito_energia",
    "leitura_invalida",
)


class ProvedorFicticio:
    """Emite snapshots simulados determinísticos conforme o cenário escolhido."""

    def __init__(self, cenario: str = "gpu_suspensa") -> None:
        if cenario not in CENARIOS_DISPONIVEIS:
            raise ValueError(
                f"Cenário fictício desconhecido: {cenario!r}. "
                f"Use um de: {', '.join(CENARIOS_DISPONIVEIS)}"
            )
        self.cenario = cenario

    def capacidades(self) -> dict:
        ausente = self.cenario == "sensores_ausentes"
        return {
            "origem": "simulado",
            "somente_leitura": True,
            "driver_acer": not ausente,
            "sensores": [] if ausente else ["cpu", "gpu", "sistema"],
            "ventoinhas": [] if ausente else ["cpu", "gpu"],
            "perfil_termico": not ausente,
            "energia_sistema": not ausente,
            "bateria": not ausente,
            "rgb_quatro_zonas": False,
            "limite_carga": False,
        }

    def coletar_snapshot(self) -> SnapshotSistema:
        eq = IdentificacaoEquipamento(
            fabricante="Acer",
            modelo="Nitro AN515-58 (Simulado)",
            bios="V2.21",
            kernel="7.2.11-300.fc45.x86_64",
            driver_acer_presente=self.cenario != "sensores_ausentes",
            secure_boot_ativo=True,
        )

        if self.cenario == "sensores_ausentes":
            return SnapshotSistema(
                origem="simulado",
                equipamento=eq,
                sensores=(
                    LeituraSensor("cpu", "Processador", None, False, "Sensor Acer ausente"),
                    LeituraSensor("gpu", "GPU dedicada", None, False, "Sensor Acer ausente"),
                    LeituraSensor("sistema", "Sistema", None, False, "Sensor Acer ausente"),
                ),
                ventoinhas=(
                    LeituraVentoinha("cpu", "Ventoinha CPU", None, None, False, "Canal hwmon ausente"),
                    LeituraVentoinha("gpu", "Ventoinha GPU", None, None, False, "Canal hwmon ausente"),
                ),
                perfil_termico=EstadoPerfilTermico(
                    fonte=None,
                    ativo=None,
                    opcoes=(),
                    disponivel=False,
                    motivo_indisponivel="Interface platform-profile não encontrada",
                ),
                energia_sistema=EstadoEnergiaSistema(
                    servico=None,
                    perfil_ativo=None,
                    opcoes=(),
                    disponivel=False,
                    motivo_indisponivel="Serviço TuneD indisponível na simulação",
                ),
                bateria=EstadoBateria(presente=False),
                recursos_opcionais=EstadoRecursosOpcionais(),
                dgpu_estado=None,
                avisos=(
                    "Dados simulados para desenvolvimento (cenário: sensores_ausentes).",
                    "Nenhum controle físico está ativo.",
                ),
            )

        if self.cenario == "leitura_invalida":
            return SnapshotSistema(
                origem="simulado",
                equipamento=eq,
                sensores=(
                    LeituraSensor("cpu", "Processador", None, False, "Leitura inválida descartada"),
                    LeituraSensor("gpu", "GPU dedicada", None, False, "Valor 0 °C ignorado"),
                    LeituraSensor("sistema", "Sistema", 58.0, True),
                ),
                ventoinhas=(
                    LeituraVentoinha("cpu", "Ventoinha CPU", None, "auto", False, "RPM negativo descartado"),
                    LeituraVentoinha("gpu", "Ventoinha GPU", 3600, "auto", True),
                ),
                perfil_termico=EstadoPerfilTermico(
                    fonte="acer-wmi",
                    ativo="balanced",
                    opcoes=("low-power", "quiet", "balanced", "balanced-performance", "performance"),
                    disponivel=True,
                ),
                energia_sistema=EstadoEnergiaSistema(
                    servico="tuned-ppd",
                    perfil_ativo="balanced",
                    opcoes=("power-saver", "balanced", "performance"),
                    disponivel=True,
                ),
                bateria=EstadoBateria(
                    presente=True,
                    carga_pct=82,
                    status="Carregando",
                    energia_ac=True,
                    saude_pct=91.5,
                    potencia_w=18.4,
                    limite_carga_suportado=False,
                ),
                recursos_opcionais=EstadoRecursosOpcionais(),
                dgpu_estado="suspended",
                avisos=(
                    "Dados simulados para desenvolvimento (cenário: leitura_invalida).",
                    "Leituras fora de faixa foram marcadas como indisponíveis.",
                ),
            )

        gpu_suspensa = self.cenario in ("gpu_suspensa", "conflito_energia")
        conflito = self.cenario == "conflito_energia"

        sensores = (
            LeituraSensor("cpu", "Processador", 64.0 if not conflito else 78.5, True),
            LeituraSensor(
                "gpu",
                "GPU dedicada",
                None if gpu_suspensa else 59.0,
                not gpu_suspensa,
                "GPU suspensa (economia de energia)" if gpu_suspensa else None,
            ),
            LeituraSensor("sistema", "Sistema", 56.0 if not conflito else 65.0, True),
        )
        ventoinhas = (
            LeituraVentoinha("cpu", "Ventoinha CPU", 3260 if not conflito else 4420, "auto", True),
            LeituraVentoinha("gpu", "Ventoinha GPU", 3703 if not conflito else 4810, "auto", True),
        )
        perfil_termico = EstadoPerfilTermico(
            fonte="acer-wmi",
            ativo="performance" if conflito else "balanced",
            opcoes=("low-power", "quiet", "balanced", "balanced-performance", "performance"),
            disponivel=True,
        )
        energia = EstadoEnergiaSistema(
            servico="tuned-ppd",
            perfil_ativo="power-saver" if conflito else "balanced",
            opcoes=("power-saver", "balanced", "performance"),
            disponivel=True,
            conflito_potencial=(
                "TuneD está em 'Economia de energia' enquanto o driver Acer está em 'Turbo'. "
                "Nenhuma alteração automática foi aplicada."
                if conflito
                else None
            ),
        )
        bateria = EstadoBateria(
            presente=True,
            carga_pct=78 if not conflito else 64,
            status="Descarregando" if gpu_suspensa and not conflito else "Carregando",
            energia_ac=conflito or not gpu_suspensa,
            saude_pct=92.0,
            potencia_w=14.2 if not conflito else 41.8,
            limite_carga_suportado=False,
        )
        avisos = [f"Dados simulados para desenvolvimento (cenário: {self.cenario})."]
        if conflito:
            avisos.append("Divergência detectada entre perfil de energia do GNOME/TuneD e perfil térmico Acer.")
        avisos.append("Modo somente leitura: o firmware mantém o controle automático das ventoinhas.")

        return SnapshotSistema(
            origem="simulado",
            equipamento=eq,
            sensores=sensores,
            ventoinhas=ventoinhas,
            perfil_termico=perfil_termico,
            energia_sistema=energia,
            bateria=bateria,
            recursos_opcionais=EstadoRecursosOpcionais(),
            dgpu_estado="suspended" if gpu_suspensa else "active",
            avisos=tuple(avisos),
        )
