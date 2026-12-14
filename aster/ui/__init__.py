"""Interface gráfica GNOME (GTK 4 + libadwaita) do Nitrofin."""

from nitrofin.ui.modelo import (
    EstadoBateriaUI,
    EstadoEquipamentoUI,
    EstadoPainel,
    EstadoPerfisUI,
    EstadoRecursosOpcionaisUI,
    ItemSensorUI,
    ItemVentoinhaUI,
    construir_estado_painel,
    marcar_erro_coleta,
)
from nitrofin.ui.modelo_controle import (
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
    "marcar_erro_controle",
]
