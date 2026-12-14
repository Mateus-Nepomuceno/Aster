"""Alias temporário para manter compatibilidade durante a migração para Aster.

Os submódulos são servidos pelo pacote novo `aster`; código novo deve importar
`aster` diretamente. A UI antiga permanece byte a byte igual até sua migração.
"""

from pathlib import Path

from aster import APP_ID, VERSAO_CONTRATO, __version__

__path__ = [str(Path(__file__).resolve().parent.parent / "aster")]

__all__ = ["APP_ID", "VERSAO_CONTRATO", "__version__"]
