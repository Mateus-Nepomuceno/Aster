#!/usr/bin/env bash
# Nitrofin — instalador reversível do serviço nitrofind fora da árvore imutável (/opt/nitrofin)
#
# Uso:
#   ./scripts/instalar-servico.sh --dry-run
#   sudo ./scripts/instalar-servico.sh [--prefix /opt/nitrofin] [--systemd-dir /etc/systemd/system]
#   sudo ./scripts/instalar-servico.sh --update
#   sudo ./scripts/instalar-servico.sh --uninstall
#
# Modo descartável para testes (sem root e sem tocar no systemd real):
#   ./scripts/instalar-servico.sh --prefix /tmp/teste --systemd-dir /tmp/teste/systemd --no-systemd
#
# Regras de segurança (Bluefin LTS 10):
# - Nunca grava em /usr, /usr/local, /lib ou /boot.
# - Antes de remover (--uninstall), devolve as ventoinhas ao controle automático (--restore-auto).
# - Nunca instala módulos do kernel (linuwu_sense) nem altera Secure Boot.

set -euo pipefail

ACTION="install"
DRY_RUN=0
NO_SYSTEMD=0
NO_SYSTEMD_EXPLICIT=0
SYSTEMD_TEST_MODE=0
SYSTEMCTL_BIN="systemctl"
PREFIX="/opt/nitrofin"
SYSTEMD_DIR="/etc/systemd/system"

usage() {
    cat <<'EOF'
Nitrofin — empacotamento reversível do serviço nitrofind (fora da árvore imutável do sistema)

Opções:
  --prefix DIR       Diretório de destino do serviço (padrão: /opt/nitrofin)
  --systemd-dir DIR  Diretório da unit systemd (padrão: /etc/systemd/system)
  --no-systemd       Não invoca systemctl (para validação em ambiente descartável)
  --systemctl-bin PATH Usa um systemctl falso em diretórios descartáveis (somente testes)
  --update           Atualiza uma instalação existente mantendo remoção limpa
  --uninstall        Restaura ventoinhas para automático e remove todos os arquivos
  --dry-run          Mostra as operações sem alterar nenhum arquivo
  -h, --help         Exibe esta ajuda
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
        --systemd-dir)
            [ $# -ge 2 ] || { echo "Erro: --systemd-dir exige um caminho." >&2; exit 2; }
            SYSTEMD_DIR="$2"
            shift
            ;;
        --systemd-dir=*)
            SYSTEMD_DIR="${1#*=}"
            ;;
        --no-systemd)
            NO_SYSTEMD=1
            NO_SYSTEMD_EXPLICIT=1
            ;;
        --systemctl-bin)
            [ $# -ge 2 ] || { echo "Erro: --systemctl-bin exige um caminho." >&2; exit 2; }
            SYSTEMCTL_BIN="$2"
            SYSTEMD_TEST_MODE=1
            shift
            ;;
        --systemctl-bin=*)
            SYSTEMCTL_BIN="${1#*=}"
            SYSTEMD_TEST_MODE=1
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

RESOLVED_PREFIX=$(python3 -B -c 'import os,sys; print(os.path.realpath(os.path.expanduser(sys.argv[1])))' "$PREFIX")
RESOLVED_SYSTEMD=$(python3 -B -c 'import os,sys; print(os.path.realpath(os.path.expanduser(sys.argv[1])))' "$SYSTEMD_DIR")

# Bloqueia estritamente gravação na árvore imutável do sistema
for ALVO in "$RESOLVED_PREFIX" "$RESOLVED_SYSTEMD"; do
    case "$ALVO" in
        /|/usr|/usr/*|/lib|/lib/*|/lib64|/lib64/*|/boot|/boot/*|/sys|/sys/*)
            echo "Erro: caminho proibido nesta imagem imutável: $ALVO" >&2
            exit 1
            ;;
    esac
done

# Prefixo do serviço nunca pode ser /etc
case "$RESOLVED_PREFIX" in
    /etc|/etc/*)
        echo "Erro: --prefix do serviço não pode apontar para /etc: $RESOLVED_PREFIX" >&2
        exit 1
        ;;
esac

if [ "$RESOLVED_SYSTEMD" != "/etc/systemd/system" ]; then
    NO_SYSTEMD=1
fi

TEMP_ROOT=$(python3 -B -c 'import os,tempfile; print(os.path.realpath(tempfile.gettempdir()))')
is_disposable_path() {
    case "$1" in
        "$TEMP_ROOT"/*) return 0 ;;
        *) return 1 ;;
    esac
}

if [ "$SYSTEMD_TEST_MODE" -eq 1 ]; then
    if [ "$NO_SYSTEMD_EXPLICIT" -eq 1 ]; then
        echo "Erro: --systemctl-bin e --no-systemd não podem ser combinados." >&2
        exit 1
    fi
    if ! is_disposable_path "$RESOLVED_PREFIX" || ! is_disposable_path "$RESOLVED_SYSTEMD"; then
        echo "Erro: --systemctl-bin só pode ser usado com prefixo e systemd-dir dentro de $TEMP_ROOT." >&2
        exit 1
    fi
    RESOLVED_SYSTEMCTL=$(python3 -B -c 'import os,sys; print(os.path.realpath(os.path.expanduser(sys.argv[1])))' "$SYSTEMCTL_BIN")
    if ! is_disposable_path "$RESOLVED_SYSTEMCTL"; then
        echo "Erro: --systemctl-bin deve apontar para um mock dentro de $TEMP_ROOT." >&2
        exit 1
    fi
    case "$RESOLVED_SYSTEMCTL" in
        /usr|/usr/*|/bin|/bin/*|/sbin|/sbin/*|/etc|/etc/*|/lib|/lib/*|/lib64|/lib64/*|/opt|/opt/*)
            echo "Erro: --systemctl-bin deve apontar para um mock fora dos diretórios do sistema." >&2
            exit 1
            ;;
    esac
    if [ ! -f "$RESOLVED_SYSTEMCTL" ] || [ ! -x "$RESOLVED_SYSTEMCTL" ] || ! python3 -B -c 'import pathlib,sys; sys.exit(0 if b"NITROFIN_SYSTEMCTL_MOCK=1" in pathlib.Path(sys.argv[1]).read_bytes() else 1)' "$RESOLVED_SYSTEMCTL"; then
        echo "Erro: --systemctl-bin deve apontar para um mock regular marcado NITROFIN_SYSTEMCTL_MOCK=1." >&2
        exit 1
    fi
    SYSTEMCTL_BIN="$RESOLVED_SYSTEMCTL"
    NO_SYSTEMD=0
elif [ "$NO_SYSTEMD" -eq 1 ]; then
    if ! is_disposable_path "$RESOLVED_PREFIX" || ! is_disposable_path "$RESOLVED_SYSTEMD"; then
        echo "Erro: --no-systemd exige --prefix e --systemd-dir dentro de $TEMP_ROOT; caminhos fora da área temporária não podem ser removidos sem confirmação do serviço." >&2
        exit 1
    fi
fi

# Nunca execute um binário substituto contra um host privilegiado. Mesmo
# confinado em /tmp, um --systemctl-bin poderia ser uma cópia do systemctl real.
# A remoção sem systemd também pode executar --restore-auto com privilégios de
# root; ela só é permitida em ambiente de usuário sem privilégios.
if [ "$DRY_RUN" -eq 0 ] && [ "$EUID" -eq 0 ]; then
    if [ "$SYSTEMD_TEST_MODE" -eq 1 ]; then
        echo "Erro: --systemctl-bin é proibido como root; execute os testes sem privilégios." >&2
        exit 1
    fi
    if [ "$ACTION" = "uninstall" ] && [ "$NO_SYSTEMD" -eq 1 ]; then
        echo "Erro: --uninstall --no-systemd é proibido como root; use o systemd real para confirmar a restauração automática." >&2
        exit 1
    fi
fi

if [ "$DRY_RUN" -eq 0 ] && [ "$NO_SYSTEMD" -eq 0 ] && [ "$SYSTEMD_TEST_MODE" -eq 0 ] && [ "$EUID" -ne 0 ]; then
    echo "Erro: instalação/remoção real do serviço em /opt e systemd exige root (use --dry-run ou --systemd-dir descartável para testar)." >&2
    exit 1
fi

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
REPO_ROOT=$(cd "$SCRIPT_DIR/.." && pwd)

LIBDIR="$RESOLVED_PREFIX/lib"
BINDIR="$RESOLVED_PREFIX/bin"
STATEDIR="$RESOLVED_PREFIX/share"
MANIFEST="$STATEDIR/manifest-servico.txt"
BIN_DAEMON="$BINDIR/nitrofind"
UNIT_FILE="$RESOLVED_SYSTEMD/nitrofind.service"

if [ "$ACTION" = "uninstall" ]; then
    if [ "$DRY_RUN" -eq 1 ]; then
        echo "[dry-run] Executaria --restore-auto e removeria: $BIN_DAEMON $LIBDIR $STATEDIR $UNIT_FILE"
        exit 0
    fi
    if [ -e "$MANIFEST" ] || [ -e "$BIN_DAEMON" ] || [ -e "$UNIT_FILE" ] || [ -e "$LIBDIR" ] || [ -d "$STATEDIR" ]; then
        if [ ! -f "$MANIFEST" ]; then
            echo "Erro: manifesto ausente; não é possível confirmar todos os caminhos da instalação. Arquivos preservados para recuperação manual." >&2
            exit 1
        fi
        for artefato in "$BIN_DAEMON" "$UNIT_FILE" "$LIBDIR"; do
            if ! grep -Fxq -- "$artefato" "$MANIFEST"; then
                echo "Erro: manifesto não corresponde ao caminho solicitado ($artefato). Arquivos preservados." >&2
                exit 1
            fi
        done
        if [ ! -x "$BIN_DAEMON" ]; then
            echo "Erro: executável nitrofind ausente; não é possível confirmar --restore-auto. Arquivos preservados para recuperação manual." >&2
            exit 1
        fi
    fi
    if [ "$NO_SYSTEMD" -eq 0 ] && { [ -e "$UNIT_FILE" ] || [ -e "$BIN_DAEMON" ]; }; then
        if ! command -v "$SYSTEMCTL_BIN" >/dev/null 2>&1; then
            echo "Erro: systemctl indisponível; instalação preservada em $RESOLVED_PREFIX para recuperação manual." >&2
            exit 1
        fi
        if [ ! -x "$BIN_DAEMON" ]; then
            echo "Erro: executável nitrofind ausente; não é possível confirmar --restore-auto. Arquivos preservados para recuperação manual." >&2
            exit 1
        fi
        if ! "$SYSTEMCTL_BIN" disable --now nitrofind.service; then
            echo "Erro: não foi possível parar/desabilitar nitrofind.service; arquivos preservados em $RESOLVED_PREFIX." >&2
            exit 1
        fi
        if ! "$BIN_DAEMON" --restore-auto; then
            echo "Erro: retorno ao controle automático não foi confirmado; arquivos preservados em $RESOLVED_PREFIX para recuperação manual." >&2
            exit 1
        fi
    fi
    rm -f "$BIN_DAEMON" "$UNIT_FILE" "$MANIFEST"
    rm -rf "$LIBDIR"
    rmdir "$STATEDIR" 2>/dev/null || true
    rmdir "$BINDIR" 2>/dev/null || true
    rmdir "$RESOLVED_PREFIX" 2>/dev/null || true
    rmdir "$RESOLVED_SYSTEMD" 2>/dev/null || true
    if [ "$NO_SYSTEMD" -eq 0 ] && command -v "$SYSTEMCTL_BIN" >/dev/null 2>&1; then
        if ! "$SYSTEMCTL_BIN" daemon-reload; then
            echo "Aviso: arquivos removidos e modo automático confirmado, mas systemd não atualizou a lista de units; execute systemctl daemon-reload manualmente." >&2
            exit 1
        fi
    fi
    echo "Serviço nitrofind removido de $RESOLVED_PREFIX (ventoinhas devolvidas ao firmware)."
    exit 0
fi

if [ ! -d "$REPO_ROOT/nitrofin" ] || [ ! -f "$REPO_ROOT/packaging/nitrofind.service.in" ]; then
    echo "Erro: estrutura do repositório Nitrofin incompleta em $REPO_ROOT" >&2
    exit 1
fi

if [ "$DRY_RUN" -eq 1 ]; then
    echo "[dry-run] Ação: $ACTION"
    echo "[dry-run] Prefixo serviço: $RESOLVED_PREFIX"
    echo "[dry-run] Unit systemd: $UNIT_FILE"
    echo "[dry-run] Executável: $BIN_DAEMON"
    exit 0
fi

mkdir -p "$LIBDIR" "$BINDIR" "$STATEDIR" "$RESOLVED_SYSTEMD"

rm -rf "$LIBDIR/nitrofin"
cp -r "$REPO_ROOT/nitrofin" "$LIBDIR/nitrofin"
find "$LIBDIR" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true

cat > "$BIN_DAEMON" <<EOF
#!/usr/bin/env bash
set -euo pipefail
export PYTHONPATH="$LIBDIR\${PYTHONPATH:+:\$PYTHONPATH}"
exec python3 -B -m nitrofin.controle.daemon "\$@"
EOF
chmod 0755 "$BIN_DAEMON"

python3 -B -c '
import pathlib, sys
src, dst, bindir = sys.argv[1], sys.argv[2], sys.argv[3]
text = pathlib.Path(src).read_text(encoding="utf-8").replace("@BINDIR@", bindir)
pathlib.Path(dst).write_text(text, encoding="utf-8")
' "$REPO_ROOT/packaging/nitrofind.service.in" "$UNIT_FILE" "$BINDIR"
chmod 0644 "$UNIT_FILE"

cat > "$MANIFEST" <<EOF
$BIN_DAEMON
$UNIT_FILE
$LIBDIR
EOF

if [ "$NO_SYSTEMD" -eq 0 ] && command -v "$SYSTEMCTL_BIN" >/dev/null 2>&1; then
    "$SYSTEMCTL_BIN" daemon-reload
    echo "Serviço instalado em $RESOLVED_PREFIX. Para ativar manualmente: systemctl enable --now nitrofind.service"
else
    echo "Serviço nitrofind ($ACTION) preparado em $RESOLVED_PREFIX (modo sem systemd)."
fi
