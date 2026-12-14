#!/usr/bin/env bash
# Nitrofin — instalador reversível em espaço de usuário (Ciclo 1: somente leitura)
#
# Uso:
#   ./scripts/instalar-usuario.sh [--prefix DIR]
#   ./scripts/instalar-usuario.sh --update [--prefix DIR]
#   ./scripts/instalar-usuario.sh --uninstall [--prefix DIR]
#   ./scripts/instalar-usuario.sh --dry-run [--prefix DIR]
#   ./scripts/instalar-usuario.sh --enable-nitrosense-shortcut [--prefix DIR]
#   ./scripts/instalar-usuario.sh --disable-nitrosense-shortcut [--prefix DIR]
#
# Regras de segurança (Bluefin LTS 10):
# - Não exige root e recusa execução como root (UID 0).
# - Nunca grava em /usr, /usr/local, /etc ou /lib.
# - Não instala nem ativa serviços systemd, não carrega módulos do kernel e não escreve em /sys.

set -euo pipefail

APP_ID="io.github.mateusnepomuceno.Nitrofin"
ACTION="install"
DRY_RUN=0
HOTKEY_ACTION=""
# Padrão segue hierarquia ~/.local (bin/, lib/nitrofin/, share/...)
PREFIX="${HOME}/.local"

usage() {
    cat <<'EOF'
Nitrofin — empacotamento reversível em espaço de usuário

Opções:
  --prefix DIR   Diretório de destino (padrão: ~/.local)
  --update       Atualiza uma instalação existente mantendo a remoção limpa
  --uninstall    Remove completamente os arquivos instalados pelo manifesto
  --dry-run      Mostra as operações sem alterar nenhum arquivo
  --enable-nitrosense-shortcut   Registra XF86Launch1 como atalho do Nitrofin no GNOME
  --disable-nitrosense-shortcut  Remove somente o atalho registrado pelo Nitrofin
  -h, --help     Exibe esta ajuda

Aviso: não edite atalhos personalizados nas Configurações do GNOME ao mesmo tempo
que ativa, desativa ou remove o atalho Nitrofin; a lista não tem gravação condicional.
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --prefix)
            [ $# -ge 2 ] || { echo "Erro: --prefix exige um caminho." >&2; exit 2; }
            PREFIX="$2"
            shift
            ;;
        --prefix=*)
            PREFIX="${1#*=}"
            ;;
        --update)
            ACTION="update"
            ;;
        --uninstall)
            ACTION="uninstall"
            ;;
        --dry-run)
            DRY_RUN=1
            ;;
        --enable-nitrosense-shortcut)
            HOTKEY_ACTION="enable"
            ;;
        --disable-nitrosense-shortcut)
            HOTKEY_ACTION="disable"
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "Opção desconhecida: $1" >&2
            exit 2
            ;;
    esac
    shift
done

if [ "$(id -u)" -eq 0 ]; then
    echo "Erro: este instalador opera apenas em modo usuário (sem root)." >&2
    exit 1
fi

if [ -n "$HOTKEY_ACTION" ] && [ "$ACTION" != "install" ]; then
    echo "Erro: opção de atalho não pode ser combinada com --update ou --uninstall." >&2
    exit 2
fi

# Normaliza caminho para impedir gravação na árvore do sistema
RESOLVED_PREFIX=$(python3 -B -c 'import os,sys; print(os.path.realpath(os.path.expanduser(sys.argv[1])))' "$PREFIX")
case "$RESOLVED_PREFIX" in
    /|/usr|/usr/*|/etc|/etc/*|/lib|/lib/*|/lib64|/lib64/*|/boot|/boot/*|/sys|/sys/*)
        echo "Erro: prefixo proibido nesta imagem imutável: $RESOLVED_PREFIX" >&2
        exit 1
        ;;
esac

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
REPO_ROOT=$(cd "$SCRIPT_DIR/.." && pwd)

LIBDIR="$RESOLVED_PREFIX/lib/nitrofin"
BINDIR="$RESOLVED_PREFIX/bin"
APPDIR="$RESOLVED_PREFIX/share/applications"
ICONDIR="$RESOLVED_PREFIX/share/icons/hicolor/scalable/apps"
STATEDIR="$RESOLVED_PREFIX/share/nitrofin"
MANIFEST="$STATEDIR/manifest.txt"

DESKTOP_FILE="$APPDIR/$APP_ID.desktop"
ICON_FILE="$ICONDIR/$APP_ID.svg"
BIN_UI="$BINDIR/nitrofin"
BIN_DIAG="$BINDIR/nitrofin-diag"
HOTKEY_TOOL="$STATEDIR/atalho-gnome.py"
HOTKEY_MARKER="$STATEDIR/nitrosense-hotkey-enabled"

if [ -n "$HOTKEY_ACTION" ]; then
    if [ "$DRY_RUN" -eq 1 ]; then
        echo "[dry-run] Atalho NitroSense: $HOTKEY_ACTION (XF86Launch1) em $RESOLVED_PREFIX"
        exit 0
    fi
    if [ ! -x "$BIN_UI" ] || [ ! -f "$HOTKEY_TOOL" ]; then
        echo "Erro: instale o Nitrofin neste prefixo antes de configurar o atalho." >&2
        exit 1
    fi
    echo "Aviso: não edite atalhos GNOME simultaneamente durante esta operação."
    python3 -B "$HOTKEY_TOOL" "$HOTKEY_ACTION" "$BIN_UI" "$HOTKEY_MARKER"
    if [ "$HOTKEY_ACTION" = "disable" ]; then
        rm -f "$HOTKEY_MARKER"
    fi
    exit 0
fi

if [ "$ACTION" = "uninstall" ]; then
    if [ "$DRY_RUN" -eq 1 ]; then
        echo "[dry-run] Removeria: $BIN_UI $BIN_DIAG $DESKTOP_FILE $ICON_FILE $LIBDIR $STATEDIR"
        if [ -f "$HOTKEY_MARKER" ]; then
            echo "[dry-run] Também removeria o atalho Nitrofin XF86Launch1, se a entrada não tiver sido editada."
        fi
        exit 0
    fi
    # O helper só remove o binding Nitrofin se nome, comando e tecla ainda
    # corresponderem ao que ele registrou. Se o usuário o editou, aborta e
    # preserva a instalação para evitar apagar uma configuração alheia.
    if [ -f "$HOTKEY_MARKER" ]; then
        if [ ! -f "$HOTKEY_TOOL" ] || [ ! -x "$BIN_UI" ]; then
            echo "Erro: atalho Nitrofin marcado, mas o helper ou launcher está ausente; instalação preservada." >&2
            exit 1
        fi
        python3 -B "$HOTKEY_TOOL" disable "$BIN_UI" "$HOTKEY_MARKER"
    fi
    rm -f "$BIN_UI" "$BIN_DIAG" "$DESKTOP_FILE" "$ICON_FILE" "$HOTKEY_TOOL" "$HOTKEY_MARKER" "$MANIFEST"
    rm -rf "$LIBDIR"
    if [ -d "$APPDIR" ]; then
        if [ -z "$(find "$APPDIR" -maxdepth 1 -name '*.desktop' 2>/dev/null)" ]; then
            rm -f "$APPDIR/mimeinfo.cache"
        elif command -v update-desktop-database >/dev/null 2>&1; then
            update-desktop-database -q "$APPDIR" 2>/dev/null || true
        fi
    fi
    ICON_THEME_DIR="$RESOLVED_PREFIX/share/icons/hicolor"
    if [ -d "$ICON_THEME_DIR" ]; then
        if [ -z "$(find "$ICON_THEME_DIR" -type f ! -name 'icon-theme.cache' 2>/dev/null)" ]; then
            rm -f "$ICON_THEME_DIR/icon-theme.cache"
        elif command -v gtk-update-icon-cache >/dev/null 2>&1; then
            gtk-update-icon-cache -q -t "$ICON_THEME_DIR" 2>/dev/null || true
        fi
    fi
    rmdir -p "$STATEDIR" 2>/dev/null || true
    rmdir -p "$APPDIR" 2>/dev/null || true
    rmdir -p "$ICONDIR" 2>/dev/null || true
    rmdir -p "$BINDIR" 2>/dev/null || true
    rmdir -p "$RESOLVED_PREFIX/lib" 2>/dev/null || true
    echo "Nitrofin removido de $RESOLVED_PREFIX."
    exit 0
fi

if [ ! -d "$REPO_ROOT/nitrofin" ] || [ ! -d "$REPO_ROOT/diagnostico" ]; then
    echo "Erro: estrutura do repositório Nitrofin incompleta em $REPO_ROOT" >&2
    exit 1
fi

if [ "$DRY_RUN" -eq 1 ]; then
    echo "[dry-run] Ação: $ACTION"
    echo "[dry-run] Prefixo: $RESOLVED_PREFIX"
    echo "[dry-run] Biblioteca: $LIBDIR"
    echo "[dry-run] Executáveis: $BIN_UI, $BIN_DIAG"
    echo "[dry-run] Atalho: $DESKTOP_FILE"
    echo "[dry-run] Ícone: $ICON_FILE"
    exit 0
fi

mkdir -p "$LIBDIR" "$BINDIR" "$APPDIR" "$ICONDIR" "$STATEDIR"

# Atualiza código-fonte sem deixar lixo de versões anteriores
rm -rf "$LIBDIR/nitrofin" "$LIBDIR/diagnostico"
cp -r "$REPO_ROOT/nitrofin" "$LIBDIR/nitrofin"
cp -r "$REPO_ROOT/diagnostico" "$LIBDIR/diagnostico"
cp "$REPO_ROOT/scripts/atalho-gnome.py" "$HOTKEY_TOOL"
chmod 0644 "$HOTKEY_TOOL"
find "$LIBDIR" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true

cat > "$BIN_DIAG" <<EOF
#!/usr/bin/env bash
set -euo pipefail
export PYTHONPATH="$LIBDIR\${PYTHONPATH:+:\$PYTHONPATH}"
exec python3 -B "$LIBDIR/diagnostico/nitrofin.py" "\$@"
EOF
chmod 0755 "$BIN_DIAG"

cat > "$BIN_UI" <<EOF
#!/usr/bin/env bash
set -euo pipefail
export PYTHONPATH="$LIBDIR\${PYTHONPATH:+:\$PYTHONPATH}"
if python3 -B -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('nitrofin.ui') else 1)"; then
    exec python3 -B -m nitrofin.ui "\$@"
else
    exec python3 -B "$LIBDIR/diagnostico/nitrofin.py" "\$@"
fi
EOF
chmod 0755 "$BIN_UI"

python3 -B -c '
import pathlib, sys
src, dst, bindir = sys.argv[1], sys.argv[2], sys.argv[3]
text = pathlib.Path(src).read_text(encoding="utf-8").replace("@BINDIR@", bindir)
pathlib.Path(dst).write_text(text, encoding="utf-8")
' "$REPO_ROOT/packaging/$APP_ID.desktop.in" "$DESKTOP_FILE" "$BINDIR"
chmod 0644 "$DESKTOP_FILE"

cp "$REPO_ROOT/packaging/$APP_ID.svg" "$ICON_FILE"
chmod 0644 "$ICON_FILE"

cat > "$MANIFEST" <<EOF
$BIN_UI
$BIN_DIAG
$DESKTOP_FILE
$ICON_FILE
$HOTKEY_TOOL
$HOTKEY_MARKER
$LIBDIR
EOF

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q "$APPDIR" 2>/dev/null || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -q -t "$RESOLVED_PREFIX/share/icons/hicolor" 2>/dev/null || true
fi

echo "Nitrofin ($ACTION) concluído em $RESOLVED_PREFIX (modo usuário, sem serviço)."
