"""Interface gráfica GNOME (GTK 4 + libadwaita) do Aster."""

from aster.ui.modelo import (
    EstadoBateriaUI,
    EstadoEquipamentoUI,
    EstadoPainel,
    EstadoPerfisUI,
    EstadoRecursosOpcionaisUI,
    ItemSensorUI,
    ItemVentoinhaUI,
    construir_estado_painel,
    marcar_erro_coleta,
    telemetria_termica_valida,
)
from aster.ui.modelo_controle import (
    EstadoControleUI,
    construir_estado_controle,
    construir_estado_controle_sem_servico,
    marcar_erro_controle,
)

__all__ = [
    "EstadoBateriaUI",
    "EstadoControleUI",
    "EstadoEquipamentoUI",
    "EstadoPainel",
    "EstadoPerfisUI",
    "EstadoRecursosOpcionaisUI",
    "ItemSensorUI",
    "ItemVentoinhaUI",
    "construir_estado_controle",
    "construir_estado_controle_sem_servico",
    "construir_estado_painel",
    "marcar_erro_coleta",
    "telemetria_termica_valida",
    "marcar_erro_controle",
]
