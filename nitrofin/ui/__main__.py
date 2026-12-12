"""Ponto de entrada CLI para executar o painel GNOME do Nitrofin.

Exemplos:
    python3 -B -m nitrofin.ui --simulado gpu_suspensa
    python3 -B -m nitrofin.ui --simulado conflito_energia
    python3 -B -m nitrofin.ui
"""

from __future__ import annotations

import argparse
import importlib
import sys
from collections.abc import Sequence

from nitrofin.contrato import ProvedorLeitura
from nitrofin.ficticio import CENARIOS_DISPONIVEIS, ProvedorFicticio


def resolver_provedor(
    cenario_simulado: str | None = None,
) -> tuple[ProvedorLeitura, str | None]:
    """Retorna o provedor de leitura e uma eventual mensagem de fallback.

    Quando `cenario_simulado` é informado, instancia `ProvedorFicticio`.
    Caso contrário, tenta carregar `ProvedorAcerLinux` do adaptador real e,
    se ainda não estiver integrado nesta branch, cai graciosamente para
    `ProvedorFicticio("gpu_suspensa")` sinalizando o fallback.
    """
    if cenario_simulado is not None:
        return ProvedorFicticio(cenario_simulado), None

    for modulo_nome in ("nitrofin.adaptador", "nitrofin.adaptador.linux"):
        try:
            modulo = importlib.import_module(modulo_nome)
        except ImportError:
            continue
        classe = getattr(modulo, "ProvedorAcerLinux", None)
        if classe is not None:
            return classe(), None

    aviso = (
        "Aviso: adaptador Linux real (ProvedorAcerLinux) não encontrado nesta branch; "
        "iniciando com ProvedorFicticio('gpu_suspensa') em modo simulado."
    )
    return ProvedorFicticio("gpu_suspensa"), aviso


def criar_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nitrofin.ui",
        description="Painel GNOME somente leitura do Nitrofin (GTK 4 + libadwaita).",
    )
    parser.add_argument(
        "--simulado",
        nargs="?",
        const="gpu_suspensa",
        default=None,
        choices=CENARIOS_DISPONIVEIS,
        metavar="CENARIO",
        help=(
            "Executa com dados simulados do ProvedorFicticio. "
            f"Cenários: {', '.join(CENARIOS_DISPONIVEIS)}."
        ),
    )
    parser.add_argument(
        "--intervalo",
        type=int,
        default=2,
        help="Intervalo de atualização automática em segundos (padrão: 2; 0 desativa).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = criar_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.intervalo < 0:
        parser.error("--intervalo deve ser maior ou igual a 0.")

    provedor, aviso_fallback = resolver_provedor(args.simulado)
    if aviso_fallback:
        print(aviso_fallback, file=sys.stderr)

    from nitrofin.ui.app import AplicacaoNitrofin

    app = AplicacaoNitrofin(
        provedor=provedor,
        intervalo_segundos=args.intervalo,
    )
    return int(app.run([]))


if __name__ == "__main__":
    raise SystemExit(main())
