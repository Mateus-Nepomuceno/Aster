"""Adaptador Linux somente leitura do Nitrofin (sensores Acer e leitura TuneD)."""

from .provedor import ProvedorAcerLinux
from .sysfs import (
    ler_bateria,
    ler_estado_dgpu,
    ler_identificacao_equipamento,
    ler_perfil_termico,
    ler_recursos_opcionais,
    ler_sensores_temperatura,
    ler_ventoinhas,
    localizar_hwmon,
    localizar_platform_profile,
)
from .tuned import (
    DadosDBusPowerProfiles,
    LeitorEnergiaSistema,
    LeitorTuneD,
    ResultadoComando,
    avaliar_conflito_perfis,
    combinar_conflito_energia,
)

__all__ = [
    "DadosDBusPowerProfiles",
    "LeitorEnergiaSistema",
    "LeitorTuneD",
    "ProvedorAcerLinux",
    "ResultadoComando",
    "avaliar_conflito_perfis",
    "combinar_conflito_energia",
    "ler_bateria",
    "ler_estado_dgpu",
    "ler_identificacao_equipamento",
    "ler_perfil_termico",
    "ler_recursos_opcionais",
    "ler_sensores_temperatura",
    "ler_ventoinhas",
    "localizar_hwmon",
    "localizar_platform_profile",
]
