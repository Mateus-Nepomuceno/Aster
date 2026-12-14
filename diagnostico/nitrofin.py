"""Compatibilidade temporária para o antigo comando de diagnóstico Nitrofin."""

if __package__:
    from .aster import AUSENTE, diagnostico, detectar, ler, localizar, main, numero

    __all__ = ["AUSENTE", "diagnostico", "detectar", "ler", "localizar", "main", "numero"]
else:
    from pathlib import Path
    import runpy

    runpy.run_path(str(Path(__file__).with_name("aster.py")), run_name="__main__")
