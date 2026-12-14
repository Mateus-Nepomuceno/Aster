#!/usr/bin/env bash
set -euo pipefail
export LC_ALL=C

DEST_DIR="/etc/polkit-1/rules.d"
DEST_FILE="$DEST_DIR/50-aster-start.rules"
TEMPLATE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)/packaging/asterd-start.rules.in"
ACAO="install"
USUARIO="${SUDO_USER:-}"

uso() {
    cat <<'EOF'
Uso: configurar-polkit-aster.sh [--install|--remove|--dry-run] [--user USUARIO]

Instala ou remove uma regra Polkit exata que permite ao usuário indicado iniciar
somente asterd.service durante uma sessão local ativa. Não habilita, para, nem
inicia o serviço e não concede permissões de stop/restart ou de outras units.
Ao chamar via sudo, o padrão é o usuário que invocou sudo.
EOF
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --install) ACAO="install" ;;
        --remove) ACAO="remove" ;;
        --dry-run) ACAO="dry-run" ;;
        --user)
            shift
            if [ "$#" -eq 0 ]; then
                echo "Erro: --user exige um nome de usuário." >&2
                exit 2
            fi
            USUARIO="$1"
            ;;
        -h|--help)
            uso
            exit 0
            ;;
        *)
            echo "Erro: opção desconhecida: $1" >&2
            uso >&2
            exit 2
            ;;
    esac
    shift
done

if [ -z "$USUARIO" ] || [[ ! "$USUARIO" =~ ^[a-z_][a-z0-9_-]*\$?$ ]] || ! getent passwd "$USUARIO" >/dev/null; then
    echo "Erro: informe um usuário local válido com --user ou execute via sudo." >&2
    exit 2
fi
if [ ! -f "$TEMPLATE" ] || [ -L "$TEMPLATE" ]; then
    echo "Erro: template Polkit Aster ausente ou inválido." >&2
    exit 1
fi

REGRA="$(<"$TEMPLATE")"
REGRA="${REGRA//@ASTER_POLKIT_USER@/$USUARIO}"

if [ "$ACAO" = "dry-run" ]; then
    printf '[dry-run] Ação: %s\n' "$ACAO"
    printf '[dry-run] Usuário: %s\n' "$USUARIO"
    printf '[dry-run] Regra: %s\n' "$DEST_FILE"
    printf '%s\n' "$REGRA"
    exit 0
fi

if [ "$EUID" -ne 0 ]; then
    echo "Erro: instalar ou remover a regra exige root (use sudo)." >&2
    exit 1
fi
for caminho in /etc /etc/polkit-1 "$DEST_DIR"; do
    if [ -L "$caminho" ] || [ ! -d "$caminho" ]; then
        echo "Erro: diretório Polkit ausente ou symlink: $caminho" >&2
        exit 1
    fi
done

case "$ACAO" in
    install)
        if [ -e "$DEST_FILE" ] || [ -L "$DEST_FILE" ]; then
            if [ -f "$DEST_FILE" ] && [ ! -L "$DEST_FILE" ] && cmp -s "$DEST_FILE" <(printf '%s\n' "$REGRA"); then
                echo "Regra Aster já instalada para $USUARIO."
                exit 0
            fi
            echo "Erro: $DEST_FILE já existe e não é a regra Aster esperada; preservado." >&2
            exit 1
        fi
        temporario="$(mktemp "$DEST_DIR/.aster-start.XXXXXX")"
        trap 'rm -f -- "$temporario"' EXIT
        printf '%s\n' "$REGRA" >"$temporario"
        chmod 0644 "$temporario"
        chown root:root "$temporario"
        if ! ln -- "$temporario" "$DEST_FILE"; then
            echo "Erro: não foi possível instalar a regra Polkit; nenhum arquivo existente foi substituído." >&2
            exit 1
        fi
        rm -f -- "$temporario"
        trap - EXIT
        echo "Regra Aster instalada para $USUARIO. Só StartUnit(asterd.service) foi autorizado sem senha na sessão local ativa."
        ;;
    remove)
        if [ ! -e "$DEST_FILE" ] && [ ! -L "$DEST_FILE" ]; then
            echo "Regra Aster não instalada; nada a remover."
            exit 0
        fi
        if [ ! -f "$DEST_FILE" ] || [ -L "$DEST_FILE" ] || ! cmp -s "$DEST_FILE" <(printf '%s\n' "$REGRA"); then
            echo "Erro: $DEST_FILE não corresponde exatamente à regra Aster para $USUARIO; preservado." >&2
            exit 1
        fi
        rm -- "$DEST_FILE"
        echo "Regra Aster removida para $USUARIO."
        ;;
esac
