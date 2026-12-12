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

__all__ = [
    "EstadoBateriaUI",
    "EstadoEquipamentoUI",
    "EstadoPainel",
    "EstadoPerfisUI",
    "EstadoRecursosOpcionaisUI",
    "ItemSensorUI",
    "ItemVentoinhaUI",
    "construir_estado_painel",
    "marcar_erro_coleta",
]
