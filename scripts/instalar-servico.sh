#!/usr/bin/env bash
# Aster — instalador reversível do serviço asterd fora da árvore imutável (/var/opt/aster)
#
# Uso:
#   ./scripts/instalar-servico.sh --dry-run
#   sudo ./scripts/instalar-servico.sh [--prefix /var/opt/aster] [--systemd-dir /etc/systemd/system]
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
SYSTEMCTL_BIN="/usr/bin/systemctl"
PREFIX="/var/opt/aster"
SYSTEMD_DIR="/etc/systemd/system"

usage() {
    cat <<'EOF'
Aster — empacotamento reversível do serviço asterd (fora da árvore imutável do sistema)

Opções:
  --prefix DIR       Diretório de destino do serviço (padrão: /var/opt/aster)
  --systemd-dir DIR  Diretório da unit systemd (padrão: /etc/systemd/system)
  --no-systemd       Não invoca systemctl (para validação em ambiente descartável)
  --update           Atualiza uma instalação existente mantendo remoção limpa
  --uninstall        Restaura ventoinhas para automático e remove todos os arquivos
  --dry-run          Mostra as operações sem alterar nenhum arquivo
  -h, --help         Exibe esta ajuda
EOF
}

# Rejeita symlinks em todos os componentes, incluindo o caminho final.
rejeitar_cadeia_symlink() {
    python3 - "$1" "$2" "${3:-0}" <<'PY'
import os
import stat
import sys
from pathlib import Path

label, raw, require_root = sys.argv[1], os.path.expanduser(sys.argv[2]), sys.argv[3] == "1"
path = Path(raw)
if not path.is_absolute():
    path = Path.cwd() / path
if ".." in path.parts:
    print(f"Erro: {label} contém componente '..': {raw}", file=sys.stderr)
    raise SystemExit(1)
current = Path(path.anchor)
parts = path.parts[1:]
for index, component in enumerate(parts):
    current = current / component
    try:
        info = os.lstat(current)
    except FileNotFoundError:
        continue
    except OSError as exc:
        print(f"Erro: não foi possível validar {label} ({current}): {exc}", file=sys.stderr)
        raise SystemExit(1)
    if stat.S_ISLNK(info.st_mode):
        print(f"Erro: symlink proibido em {label}: {current}", file=sys.stderr)
        raise SystemExit(1)
    if require_root and (info.st_uid != 0 or info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)):
        print(f"Erro: componente de {label} não é root-owned e não gravável por grupo/outros: {current}", file=sys.stderr)
        raise SystemExit(1)
    if index < len(parts) - 1 and not stat.S_ISDIR(info.st_mode):
        print(f"Erro: componente ancestral de {label} não é diretório: {current}", file=sys.stderr)
        raise SystemExit(1)
PY
}

validar_arvore_sem_symlinks() {
    python3 - "$1" "$2" "${3:-0}" <<'PY'
import os
import stat
import sys
from pathlib import Path

root, label = Path(sys.argv[1]), sys.argv[2]
require_root = sys.argv[3] == "1"
if not root.is_dir() or root.is_symlink():
    print(f"Erro: diretório inválido para {label}: {root}", file=sys.stderr)
    raise SystemExit(1)
for current, dirs, files in os.walk(root, followlinks=False):
    for name in dirs + files:
        path = Path(current) / name
        try:
            info = os.lstat(path)
        except OSError as exc:
            print(f"Erro: não foi possível validar {label} ({path}): {exc}", file=sys.stderr)
            raise SystemExit(1)
        if stat.S_ISLNK(info.st_mode):
            print(f"Erro: symlink proibido em {label}: {path}", file=sys.stderr)
            raise SystemExit(1)
        if require_root and (info.st_uid != 0 or info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)):
            print(f"Erro: item de {label} não é root-owned e não gravável por grupo/outros: {path}", file=sys.stderr)
            raise SystemExit(1)
PY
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

if ! rejeitar_cadeia_symlink "--prefix" "$PREFIX" || \
   ! rejeitar_cadeia_symlink "--systemd-dir" "$SYSTEMD_DIR" || \
   ! rejeitar_cadeia_symlink "raiz temporária" "/tmp"; then
    exit 1
fi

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

if [ "$NO_SYSTEMD" -eq 0 ] && [ "$DRY_RUN" -eq 0 ] && \
   [ "$RESOLVED_PREFIX" != "/var/opt/aster" ]; then
    echo "Erro: instalação real exige o prefixo fixo /var/opt/aster; caminhos customizados ficam restritos à simulação descartável." >&2
    exit 1
fi

TEMP_ROOT=$(python3 -B -c 'import os; print(os.path.realpath("/tmp"))')
is_disposable_path() {
    case "$1" in
        "$TEMP_ROOT"/*) return 0 ;;
        *) return 1 ;;
    esac
}

if [ "$NO_SYSTEMD" -eq 1 ]; then
    if ! is_disposable_path "$RESOLVED_PREFIX" || ! is_disposable_path "$RESOLVED_SYSTEMD"; then
        echo "Erro: --no-systemd exige --prefix e --systemd-dir dentro de $TEMP_ROOT; caminhos fora da área temporária não podem ser removidos sem confirmação do serviço." >&2
        exit 1
    fi
fi

# Modo sem systemd é exclusivamente para simulação descartável sem privilégios.
if [ "$DRY_RUN" -eq 0 ] && [ "$EUID" -eq 0 ]; then
    if [ "$NO_SYSTEMD" -eq 1 ]; then
        echo "Erro: --no-systemd é proibido como root; use uma conta sem privilégios para simulações descartáveis." >&2
        exit 1
    fi
fi

if [ "$DRY_RUN" -eq 0 ] && [ "$NO_SYSTEMD" -eq 0 ] && [ "$EUID" -ne 0 ]; then
    echo "Erro: instalação/remoção real do serviço em /var/opt e systemd exige root (use --dry-run ou --systemd-dir descartável para validar)." >&2
    exit 1
fi

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
REPO_ROOT=$(cd "$SCRIPT_DIR/.." && pwd)

LIBDIR="$RESOLVED_PREFIX/lib"
BINDIR="$RESOLVED_PREFIX/bin"
STATEDIR="$RESOLVED_PREFIX/share"
MANIFEST="$STATEDIR/manifest-servico.txt"
BIN_DAEMON="$BINDIR/asterd"
UNIT_FILE="$RESOLVED_SYSTEMD/asterd.service"
EXIGIR_ROOT=0
if [ "$NO_SYSTEMD" -eq 0 ] && [ "$DRY_RUN" -eq 0 ]; then
    EXIGIR_ROOT=1
fi

validar_caminhos_instalacao() {
    local par exigir_root=0
    if [ "$NO_SYSTEMD" -eq 0 ] && [ "$DRY_RUN" -eq 0 ]; then
        exigir_root=1
    fi
    for par in "$PREFIX" "$SYSTEMD_DIR"; do
        if ! rejeitar_cadeia_symlink "entrada do instalador" "$par" "$exigir_root"; then
            return 1
        fi
    done
    for par in "$RESOLVED_PREFIX" "$LIBDIR" "$LIBDIR/aster" "$BINDIR" \
               "$STATEDIR" "$MANIFEST" "$BIN_DAEMON" "$RESOLVED_SYSTEMD" "$UNIT_FILE"; do
        if ! rejeitar_cadeia_symlink "destino do serviço" "$par" "$exigir_root"; then
            return 1
        fi
    done
}

# Migração suportada somente para a instalação antiga conhecida.
LEGACY_PREFIX="/var/opt/nitrofin"
LEGACY_LIBDIR="$LEGACY_PREFIX/lib"
LEGACY_BINDIR="$LEGACY_PREFIX/bin"
LEGACY_STATEDIR="$LEGACY_PREFIX/share"
LEGACY_MANIFEST="$LEGACY_STATEDIR/manifest-servico.txt"
LEGACY_BIN_DAEMON="$LEGACY_BINDIR/nitrofind"
LEGACY_UNIT_FILE="$RESOLVED_SYSTEMD/nitrofind.service"

validar_caminhos_legados() {
    local par
    for par in "$LEGACY_PREFIX" "$LEGACY_BINDIR" "$LEGACY_BIN_DAEMON" \
               "$LEGACY_STATEDIR" "$LEGACY_MANIFEST" "$LEGACY_LIBDIR" "$LEGACY_UNIT_FILE"; do
        if ! rejeitar_cadeia_symlink "instalação legada" "$par" 1; then
            return 1
        fi
    done
    validar_arvore_sem_symlinks "$LEGACY_LIBDIR" "bibliotecas legadas" 1
}

migrate_legacy_service() {
    [ "$NO_SYSTEMD" -eq 0 ] || return 0
    local encontrados=0 caminho
    for caminho in "$LEGACY_UNIT_FILE" "$LEGACY_BIN_DAEMON" "$LEGACY_MANIFEST" "$LEGACY_LIBDIR"; do
        if [ -e "$caminho" ] || [ -L "$caminho" ]; then
            encontrados=1
        fi
    done
    [ "$encontrados" -eq 1 ] || return 0

    if [ "$RESOLVED_PREFIX" = "$LEGACY_PREFIX" ] || ! validar_caminhos_legados; then
        echo "Erro: prefixo legado reutilizado ou instalação antiga contém caminhos inseguros; tudo foi preservado." >&2
        return 1
    fi
    if [ ! -f "$LEGACY_UNIT_FILE" ] || [ ! -x "$LEGACY_BIN_DAEMON" ] || \
       [ ! -f "$LEGACY_MANIFEST" ] || [ ! -d "$LEGACY_LIBDIR/nitrofin" ] || \
       [ -e "$LEGACY_UNIT_FILE.d" ] || [ -L "$LEGACY_UNIT_FILE.d" ]; then
        echo "Erro: instalação legada incompleta/customizada; artefatos preservados." >&2
        return 1
    fi
    if ! cmp -s "$LEGACY_MANIFEST" <(printf '%s\n' "$LEGACY_BIN_DAEMON" "$LEGACY_UNIT_FILE" "$LEGACY_LIBDIR") || \
       ! grep -Fxq "ExecStart=$LEGACY_BIN_DAEMON --socket /run/nitrofin/nitrofind.sock" "$LEGACY_UNIT_FILE" || \
       { ! grep -Fxq "ExecStopPost=$LEGACY_BIN_DAEMON --restore-auto" "$LEGACY_UNIT_FILE" && \
         ! grep -Fxq "ExecStopPost=-$LEGACY_BIN_DAEMON --restore-auto" "$LEGACY_UNIT_FILE"; }; then
        echo "Erro: unit/manifesto antigo não corresponde exatamente à instalação conhecida; arquivos preservados." >&2
        return 1
    fi
    if ! command -v "$SYSTEMCTL_BIN" >/dev/null 2>&1; then
        echo "Erro: systemctl indisponível; instalação legada preservada." >&2
        return 1
    fi

    if ! "$SYSTEMCTL_BIN" stop nitrofind.service; then
        echo "Aviso: systemctl stop retornou falha; estado será conferido." >&2
    fi
    local estado_antigo
    estado_antigo=$("$SYSTEMCTL_BIN" is-active nitrofind.service 2>/dev/null) || true
    case "$estado_antigo" in
        inactive|failed) ;;
        *) echo "Erro: unit antiga não está confirmadamente parada ($estado_antigo); arquivos preservados." >&2; return 1 ;;
    esac
    if ! validar_caminhos_legados || ! "$LEGACY_BIN_DAEMON" --restore-auto; then
        echo "Erro: restauração automática antiga não confirmada; artefatos preservados." >&2
        return 1
    fi
    if ! "$SYSTEMCTL_BIN" disable nitrofind.service; then
        echo "Erro: não foi possível desabilitar unit antiga; artefatos preservados." >&2
        return 1
    fi
    if ! validar_caminhos_legados || ! rm -f -- "$LEGACY_UNIT_FILE"; then
        echo "Erro: não foi possível remover unit antiga após restaurar auto; demais artefatos preservados." >&2
        return 1
    fi
    if ! "$SYSTEMCTL_BIN" daemon-reload; then
        echo "Erro: daemon-reload falhou; binário e bibliotecas antigos foram preservados." >&2
        return 1
    fi
    if ! validar_caminhos_legados; then
        echo "Erro: caminhos antigos mudaram; arquivos restantes preservados." >&2
        return 1
    fi
    rm -f -- "$LEGACY_BIN_DAEMON" "$LEGACY_MANIFEST"
    rm -rf -- "$LEGACY_LIBDIR/nitrofin"
    rmdir "$LEGACY_LIBDIR" 2>/dev/null || true
    rmdir "$LEGACY_STATEDIR" 2>/dev/null || true
    rmdir "$LEGACY_BINDIR" 2>/dev/null || true
    rmdir "$LEGACY_PREFIX" 2>/dev/null || true
}

# Não substitui destinos existentes sem manifesto exato e unit da instalação Aster.
validar_instalacao_aster_existente() {
    local encontrados=0 caminho
    for caminho in "$MANIFEST" "$BIN_DAEMON" "$UNIT_FILE" "$LIBDIR/aster"; do
        if [ -e "$caminho" ] || [ -L "$caminho" ]; then
            encontrados=1
        fi
    done
    [ "$encontrados" -eq 1 ] || return 0
    if [ "$ACTION" != "update" ]; then
        echo "Erro: há artefatos Aster no destino; use --update somente para uma instalação íntegra." >&2
        return 1
    fi
    if ! validar_caminhos_instalacao || [ ! -f "$MANIFEST" ] || \
       ! cmp -s "$MANIFEST" <(printf '%s\n' "$BIN_DAEMON" "$UNIT_FILE" "$LIBDIR") || \
       [ ! -x "$BIN_DAEMON" ] || [ ! -f "$UNIT_FILE" ] || [ ! -d "$LIBDIR/aster" ] || \
       ! validar_arvore_sem_symlinks "$LIBDIR/aster" "bibliotecas Aster" "$EXIGIR_ROOT" || \
       ! grep -Fxq "ExecStart=$BIN_DAEMON --socket /run/aster/asterd.sock" "$UNIT_FILE" || \
       ! grep -Fxq "ExecStopPost=$BIN_DAEMON --restore-auto" "$UNIT_FILE"; then
        echo "Erro: instalação Aster existente incompleta ou divergente; arquivos preservados." >&2
        return 1
    fi
}

if [ "$ACTION" = "uninstall" ]; then
    if [ "$DRY_RUN" -eq 1 ]; then
        echo "[dry-run] Executaria --restore-auto e removeria: $BIN_DAEMON $LIBDIR $STATEDIR $UNIT_FILE"
        exit 0
    fi
    if ! validar_caminhos_instalacao; then
        echo "Erro: caminhos de destino contêm symlinks ou permissões inseguras; nada foi removido." >&2
        exit 1
    fi
    if [ -e "$MANIFEST" ] || [ -e "$BIN_DAEMON" ] || [ -e "$UNIT_FILE" ] || [ -e "$LIBDIR" ] || [ -d "$STATEDIR" ]; then
        if [ ! -f "$MANIFEST" ]; then
            echo "Erro: manifesto ausente; não é possível confirmar todos os caminhos da instalação. Arquivos preservados para recuperação manual." >&2
            exit 1
        fi
        if ! cmp -s "$MANIFEST" <(printf '%s\n' "$BIN_DAEMON" "$UNIT_FILE" "$LIBDIR"); then
            echo "Erro: manifesto não corresponde exatamente aos caminhos fixos; arquivos preservados." >&2
            exit 1
        fi
        if ! validar_arvore_sem_symlinks "$LIBDIR" "bibliotecas Aster" "$EXIGIR_ROOT"; then
            echo "Erro: bibliotecas contêm symlinks ou permissões inseguras; instalação preservada." >&2
            exit 1
        fi
        if [ ! -x "$BIN_DAEMON" ]; then
            echo "Erro: executável asterd ausente; não é possível confirmar --restore-auto. Arquivos preservados para recuperação manual." >&2
            exit 1
        fi
    fi
    if [ "$NO_SYSTEMD" -eq 0 ] && { [ -e "$UNIT_FILE" ] || [ -e "$BIN_DAEMON" ]; }; then
        if ! command -v "$SYSTEMCTL_BIN" >/dev/null 2>&1; then
            echo "Erro: systemctl indisponível; instalação preservada em $RESOLVED_PREFIX para recuperação manual." >&2
            exit 1
        fi
        if [ ! -x "$BIN_DAEMON" ]; then
            echo "Erro: executável asterd ausente; não é possível confirmar --restore-auto. Arquivos preservados para recuperação manual." >&2
            exit 1
        fi
        if ! "$SYSTEMCTL_BIN" disable --now asterd.service; then
            echo "Erro: não foi possível parar/desabilitar asterd.service; arquivos preservados em $RESOLVED_PREFIX." >&2
            exit 1
        fi
        if ! "$BIN_DAEMON" --restore-auto; then
            echo "Erro: retorno ao controle automático não foi confirmado; arquivos preservados em $RESOLVED_PREFIX para recuperação manual." >&2
            exit 1
        fi
    fi
    if ! validar_caminhos_instalacao || \
       { [ -d "$LIBDIR" ] && ! validar_arvore_sem_symlinks "$LIBDIR" "bibliotecas Aster" "$EXIGIR_ROOT"; }; then
        echo "Erro: caminhos mudaram antes da remoção; arquivos preservados." >&2
        exit 1
    fi
    rm -f "$BIN_DAEMON" "$UNIT_FILE" "$MANIFEST"
    rm -rf "$LIBDIR/aster"
    rmdir "$LIBDIR" 2>/dev/null || true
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
    echo "Serviço asterd removido de $RESOLVED_PREFIX (ventoinhas devolvidas ao firmware)."
    exit 0
fi

if [ ! -d "$REPO_ROOT/aster" ] || [ ! -f "$REPO_ROOT/packaging/asterd.service.in" ]; then
    echo "Erro: estrutura do repositório Aster incompleta em $REPO_ROOT" >&2
    exit 1
fi

if [ "$DRY_RUN" -eq 1 ]; then
    echo "[dry-run] Ação: $ACTION"
    echo "[dry-run] Prefixo serviço: $RESOLVED_PREFIX"
    echo "[dry-run] Unit systemd: $UNIT_FILE"
    echo "[dry-run] Executável: $BIN_DAEMON"
    if [ "$NO_SYSTEMD" -eq 0 ] && { [ -e "$LEGACY_UNIT_FILE" ] || [ -e "$LEGACY_BIN_DAEMON" ] || [ -e "$LEGACY_MANIFEST" ]; }; then
        echo "[dry-run] Migração planejada: parar/desabilitar nitrofind.service, confirmar --restore-auto e remover artefatos antigos."
    fi
    exit 0
fi

if ! validar_caminhos_instalacao || ! validar_instalacao_aster_existente; then
    echo "Erro: validação prévia falhou; nenhuma instalação foi substituída." >&2
    exit 1
fi

if ! migrate_legacy_service; then
    exit 1
fi

if ! validar_caminhos_instalacao || \
   ! rejeitar_cadeia_symlink "código fonte" "$REPO_ROOT/aster" || \
   ! rejeitar_cadeia_symlink "template systemd" "$REPO_ROOT/packaging/asterd.service.in" || \
   ! validar_arvore_sem_symlinks "$REPO_ROOT/aster" "código fonte do pacote Aster"; then
    echo "Erro: caminho de destino/fonte contém symlinks ou permissões inseguras; cópia cancelada." >&2
    exit 1
fi

mkdir -p "$LIBDIR" "$BINDIR" "$STATEDIR" "$RESOLVED_SYSTEMD"

if ! validar_caminhos_instalacao; then
    echo "Erro: cadeia de destinos mudou após mkdir; cópia cancelada." >&2
    exit 1
fi
rm -rf "$LIBDIR/aster"
cp -r "$REPO_ROOT/aster" "$LIBDIR/aster"
chmod -R go-w "$LIBDIR/aster"
if ! validar_arvore_sem_symlinks "$LIBDIR/aster" "bibliotecas instaladas" "$EXIGIR_ROOT"; then
    echo "Erro: cópia instalada contém symlink ou permissões inseguras; instalação abortada." >&2
    exit 1
fi
find "$LIBDIR" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true

cat > "$BIN_DAEMON" <<EOF
#!/usr/bin/env bash
set -euo pipefail
export PYTHONPATH="$LIBDIR\${PYTHONPATH:+:\$PYTHONPATH}"
exec python3 -B -m aster.controle.daemon "\$@"
EOF
chmod 0755 "$BIN_DAEMON"

python3 -B -c '
import pathlib, sys
src, dst, bindir = sys.argv[1], sys.argv[2], sys.argv[3]
text = pathlib.Path(src).read_text(encoding="utf-8").replace("@BINDIR@", bindir)
pathlib.Path(dst).write_text(text, encoding="utf-8")
' "$REPO_ROOT/packaging/asterd.service.in" "$UNIT_FILE" "$BINDIR"
chmod 0644 "$UNIT_FILE"

cat > "$MANIFEST" <<EOF
$BIN_DAEMON
$UNIT_FILE
$LIBDIR
EOF

if [ "$NO_SYSTEMD" -eq 0 ] && command -v "$SYSTEMCTL_BIN" >/dev/null 2>&1; then
    "$SYSTEMCTL_BIN" daemon-reload
    echo "Serviço instalado em $RESOLVED_PREFIX. Para iniciar sem habilitar no boot: systemctl start asterd.service"
else
    echo "Serviço asterd ($ACTION) preparado em $RESOLVED_PREFIX (modo sem systemd)."
fi
