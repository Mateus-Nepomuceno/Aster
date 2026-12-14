"""Ponto de entrada CLI para executar o painel GNOME do Aster.

Exemplos:
    python3 -B -m aster.ui --simulado gpu_suspensa
    python3 -B -m aster.ui --simulado gpu_suspensa --simulado-controle ativo_auto
    python3 -B -m aster.ui --simulado conflito_energia --simulado-controle carga_alta_piso
    python3 -B -m aster.ui
"""

from __future__ import annotations

import argparse
import importlib
import sys
from collections.abc import Sequence

from aster.contrato import ProvedorLeitura
from aster.controle_contrato import ProtocoloClienteControle
from aster.controle_ficticio import CENARIOS_CONTROLE_FICTICIO, ClienteControleFicticio
from aster.ficticio import CENARIOS_DISPONIVEIS, ProvedorFicticio


def resolver_provedor(
    cenario_simulado: str | None = None,
) -> tuple[ProvedorLeitura, str | None]:
    """Retorna o provedor de leitura e uma eventual mensagem de fallback."""
    if cenario_simulado is not None:
        return ProvedorFicticio(cenario_simulado), None

    for modulo_nome in ("aster.adaptador", "aster.adaptador.linux"):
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


def resolver_cliente_controle(
    cenario_simulado_controle: str | None = None,
) -> tuple[ProtocoloClienteControle | None, str | None]:
    """Resolve o cliente de controle de ventoinhas com fallback gracioso para somente leitura."""
    if cenario_simulado_controle is not None:
        return ClienteControleFicticio(cenario_simulado_controle), None

    for modulo_nome in ("aster.controle", "aster.controle.cliente"):
        try:
            modulo = importlib.import_module(modulo_nome)
        except ImportError:
            continue
        classe = getattr(modulo, "ClienteControleSocket", None)
        if classe is None:
            continue
        try:
            cliente = classe()
            if cliente.disponivel():
                return cliente, None
        except Exception:
            return None, None
        return None, None

    return None, None


def criar_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aster.ui",
        description="Painel GNOME do Aster (GTK 4 + libadwaita).",
    )
    parser.add_argument(
        "--simulado",
        nargs="?",
        const="gpu_suspensa",
        default=None,
        choices=CENARIOS_DISPONIVEIS,
        metavar="CENARIO",
        help=(
            "Executa com telemetria simulada do ProvedorFicticio. "
            f"Cenários: {', '.join(CENARIOS_DISPONIVEIS)}."
        ),
    )
    parser.add_argument(
        "--simulado-controle",
        nargs="?",
        const="ativo_auto",
        default=None,
        choices=CENARIOS_CONTROLE_FICTICIO,
        metavar="CENARIO_CONTROLE",
        help=(
            "Conecta a interface ao ClienteControleFicticio em memória. "
            f"Cenários: {', '.join(CENARIOS_CONTROLE_FICTICIO)}."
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

    if args.simulado_controle is not None:
        cliente_controle, aviso_controle = resolver_cliente_controle(args.simulado_controle)
        if aviso_controle:
            print(aviso_controle, file=sys.stderr)
    else:
        # O modo real resolve e inicia o serviço depois de apresentar a janela,
        # para não atrasar a interface com uma conexão síncrona ao socket.
        cliente_controle = None

    from aster.ui.app import AplicacaoAster

    app = AplicacaoAster(
        provedor=provedor,
        intervalo_segundos=args.intervalo,
        cliente_controle=cliente_controle,
        iniciar_servico_ao_abrir=(
            args.simulado is None
            and args.simulado_controle is None
            and aviso_fallback is None
            and not isinstance(provedor, ProvedorFicticio)
        ),
    )
    return int(app.run([]))


if __name__ == "__main__":
    raise SystemExit(main())
