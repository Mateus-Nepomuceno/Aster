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
  --update           Atualiza; após sucesso, mantém asterd parado e ventoinhas em automático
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

if [ "$DRY_RUN" -eq 0 ] && [ "$NO_SYSTEMD" -eq 0 ] && ! command -v "$SYSTEMCTL_BIN" >/dev/null 2>&1; then
    echo "Erro: systemctl indisponível; instalação/atualização real cancelada sem alterar artefatos." >&2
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
TXN_TAG="$$-${RANDOM}"
STAGE_PACKAGE="$LIBDIR/.aster-stage-$TXN_TAG"
STAGE_DAEMON="$BINDIR/.asterd-stage-$TXN_TAG"
STAGE_UNIT="$RESOLVED_SYSTEMD/.asterd.service-stage-$TXN_TAG"
STAGE_MANIFEST="$STATEDIR/.manifest-stage-$TXN_TAG"
BACKUP_PACKAGE="$LIBDIR/.aster-backup-$TXN_TAG"
BACKUP_DAEMON="$BINDIR/.asterd-backup-$TXN_TAG"
BACKUP_UNIT="$RESOLVED_SYSTEMD/.asterd.service-backup-$TXN_TAG"
BACKUP_MANIFEST="$STATEDIR/.manifest-backup-$TXN_TAG"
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

renderizar_unit_aster() {
    python3 -B -c '
import pathlib, sys
src, bindir = sys.argv[1], sys.argv[2]
sys.stdout.write(pathlib.Path(src).read_text(encoding="utf-8").replace("@BINDIR@", bindir))
' "$REPO_ROOT/packaging/asterd.service.in" "$BINDIR"
}

# Compatibilidade estrita com a unit Aster publicada antes do suporte ao
# platform_profile. A única diferença admitida é a ausência desse caminho.
renderizar_unit_aster_anterior() {
    python3 -B -c '
import pathlib, sys
src, bindir = sys.argv[1], sys.argv[2]
texto = pathlib.Path(src).read_text(encoding="utf-8").replace("@BINDIR@", bindir)
atual = "ReadWritePaths=/sys/devices/platform/acer-wmi /run/aster -/sys/firmware/acpi/platform_profile"
anterior = "ReadWritePaths=/sys/devices/platform/acer-wmi /run/aster"
if texto.count(atual) != 1:
    raise SystemExit("template Aster atual inesperado")
sys.stdout.write(texto.replace(atual, anterior))
' "$REPO_ROOT/packaging/asterd.service.in" "$BINDIR"
}

restaurar_habilitacao_systemd() {
    local unidade="$1" habilitado="$2" estado
    estado=$("$SYSTEMCTL_BIN" is-enabled "$unidade" 2>/dev/null) || true
    case "$habilitado" in
        enabled)
            if [ "$estado" != "enabled" ] && ! "$SYSTEMCTL_BIN" enable "$unidade"; then
                echo "Erro: não foi possível restaurar habilitação de $unidade." >&2
                return 1
            fi
            estado=$("$SYSTEMCTL_BIN" is-enabled "$unidade" 2>/dev/null) || true
            [ "$estado" = "enabled" ] || { echo "Erro: habilitação de $unidade não foi confirmada ($estado)." >&2; return 1; }
            ;;
        disabled)
            if [ "$estado" != "disabled" ] && ! "$SYSTEMCTL_BIN" disable "$unidade"; then
                echo "Erro: não foi possível restaurar desabilitação de $unidade." >&2
                return 1
            fi
            estado=$("$SYSTEMCTL_BIN" is-enabled "$unidade" 2>/dev/null) || true
            [ "$estado" = "disabled" ] || { echo "Erro: desabilitação de $unidade não foi confirmada ($estado)." >&2; return 1; }
            ;;
        *)
            echo "Erro: estado de habilitação desconhecido para $unidade: $habilitado." >&2
            return 1
            ;;
    esac
}

restaurar_estado_systemd() {
    local unidade="$1" habilitado="$2" ativo="$3" estado
    restaurar_habilitacao_systemd "$unidade" "$habilitado" || return 1
    estado=$("$SYSTEMCTL_BIN" is-active "$unidade" 2>/dev/null) || true
    if [ "$ativo" = "active" ]; then
        if [ "$estado" != "active" ] && ! "$SYSTEMCTL_BIN" start "$unidade"; then
            echo "Erro: não foi possível restaurar execução de $unidade." >&2
            return 1
        fi
        estado=$("$SYSTEMCTL_BIN" is-active "$unidade" 2>/dev/null) || true
        [ "$estado" = "active" ] || { echo "Erro: execução de $unidade não foi confirmada ($estado)." >&2; return 1; }
    else
        if [ "$estado" = "active" ] && ! "$SYSTEMCTL_BIN" stop "$unidade"; then
            echo "Erro: não foi possível manter $unidade parado." >&2
            return 1
        fi
        estado=$("$SYSTEMCTL_BIN" is-active "$unidade" 2>/dev/null) || true
        case "$estado" in
            inactive|failed) ;;
            *) echo "Erro: estado parado de $unidade não foi confirmado ($estado)." >&2; return 1 ;;
        esac
    fi
}

# Migração suportada somente para a instalação antiga conhecida.
LEGACY_PREFIX="/var/opt/nitrofin"
LEGACY_LIBDIR="$LEGACY_PREFIX/lib"
LEGACY_BINDIR="$LEGACY_PREFIX/bin"
LEGACY_STATEDIR="$LEGACY_PREFIX/share"
LEGACY_MANIFEST="$LEGACY_STATEDIR/manifest-servico.txt"
LEGACY_BIN_DAEMON="$LEGACY_BINDIR/nitrofind"
LEGACY_UNIT_FILE="$RESOLVED_SYSTEMD/nitrofind.service"
LEGACY_UNIT_BACKUP="${LEGACY_UNIT_FILE}.aster-migration-backup-$TXN_TAG"
LEGACY_BIN_BACKUP="${LEGACY_BIN_DAEMON}.aster-migration-backup-$TXN_TAG"
LEGACY_MANIFEST_BACKUP="${LEGACY_MANIFEST}.aster-migration-backup-$TXN_TAG"
LEGACY_LIB_BACKUP="$LEGACY_PREFIX/.nitrofin-lib-migration-backup-$TXN_TAG"

validar_unit_legada() {
    local stop_post
    for stop_post in "-$LEGACY_BIN_DAEMON --restore-auto" "$LEGACY_BIN_DAEMON --restore-auto"; do
        if cmp -s "$LEGACY_UNIT_FILE" <(printf '%s\n' \
            '[Unit]' \
            'Description=Nitrofin — serviço mínimo de controle seguro de ventoinhas (Acer Nitro AN515-58)' \
            'After=multi-user.target' \
            'ConditionPathExists=/sys/devices/platform/acer-wmi' \
            '' \
            '[Service]' \
            'Type=simple' \
            'Group=wheel' \
            "ExecStart=$LEGACY_BIN_DAEMON --socket /run/nitrofin/nitrofind.sock" \
            "ExecStopPost=$stop_post" \
            'Restart=on-failure' \
            'RestartSec=3' \
            'RuntimeDirectory=nitrofin' \
            'RuntimeDirectoryMode=0750' \
            'UMask=0007' \
            'ProtectSystem=strict' \
            'ReadWritePaths=/sys/devices/platform/acer-wmi /run/nitrofin' \
            'ProtectHome=yes' \
            'PrivateTmp=yes' \
            'ProtectKernelModules=yes' \
            'ProtectKernelLogs=yes' \
            'ProtectControlGroups=yes' \
            'NoNewPrivileges=yes' \
            'CapabilityBoundingSet=' \
            'RestrictAddressFamilies=AF_UNIX' \
            'LockPersonality=yes' \
            'MemoryDenyWriteExecute=yes' \
            '' \
            '[Install]' \
            'WantedBy=multi-user.target'); then
            return 0
        fi
    done
    return 1
}

validar_caminhos_legados() {
    local par candidato originais=0 backups=0
    # Backups de uma execução interrompida usam o PID daquela execução. Não
    # os ignore só porque esta execução tem outro PID: um conjunto antigo pode
    # representar uma migração incompleta. Só os nomes desta transação podem
    # existir durante as fases abaixo; qualquer outro exige recuperação manual.
    for candidato in \
        "${LEGACY_UNIT_FILE}.aster-migration-backup-"* \
        "${LEGACY_BIN_DAEMON}.aster-migration-backup-"* \
        "${LEGACY_MANIFEST}.aster-migration-backup-"* \
        "$LEGACY_PREFIX/.nitrofin-lib-migration-backup-"*; do
        if [ ! -e "$candidato" ] && [ ! -L "$candidato" ]; then
            continue
        fi
        case "$candidato" in
            "$LEGACY_UNIT_BACKUP"|"$LEGACY_BIN_BACKUP"|"$LEGACY_MANIFEST_BACKUP"|"$LEGACY_LIB_BACKUP") ;;
            *)
                echo "Erro: backup de uma transação Nitrofin anterior encontrado ($candidato); recuperação manual necessária." >&2
                return 1
                ;;
        esac
    done
    for par in "$LEGACY_PREFIX" "$LEGACY_BINDIR" "$LEGACY_BIN_DAEMON" \
               "$LEGACY_STATEDIR" "$LEGACY_MANIFEST" "$LEGACY_LIBDIR" "$LEGACY_LIBDIR/nitrofin" "$LEGACY_UNIT_FILE" \
               "$LEGACY_UNIT_BACKUP" "$LEGACY_BIN_BACKUP" "$LEGACY_MANIFEST_BACKUP" "$LEGACY_LIB_BACKUP"; do
        if ! rejeitar_cadeia_symlink "instalação legada" "$par" 1; then
            return 1
        fi
    done
    for par in "$LEGACY_UNIT_FILE" "$LEGACY_BIN_DAEMON" "$LEGACY_MANIFEST" "$LEGACY_LIBDIR/nitrofin"; do
        if [ -e "$par" ] || [ -L "$par" ]; then
            originais=$((originais + 1))
        fi
    done
    for par in "$LEGACY_UNIT_BACKUP" "$LEGACY_BIN_BACKUP" "$LEGACY_MANIFEST_BACKUP" "$LEGACY_LIB_BACKUP"; do
        if [ -e "$par" ] || [ -L "$par" ]; then
            backups=$((backups + 1))
        fi
    done
    # Ausência total é um estado válido para instalações sem Nitrofin legado;
    # estados parciais continuam sendo recusados abaixo.
    if [ "$originais" -eq 0 ] && [ "$backups" -eq 0 ]; then
        return 0
    fi
    # Estados transitórios permitidos pela ordem de movimentação são:
    # conjunto original completo; unit isolada no backup; conjunto completo
    # isolado. Outros subconjuntos significam falha parcial e são recusados.
    if ! { { [ "$originais" -eq 4 ] && [ "$backups" -eq 0 ]; } || \
           { [ "$originais" -eq 3 ] && [ "$backups" -eq 1 ] && \
             [ ! -e "$LEGACY_UNIT_FILE" ] && [ -e "$LEGACY_UNIT_BACKUP" ] && \
             [ ! -e "$LEGACY_BIN_BACKUP" ] && [ ! -e "$LEGACY_MANIFEST_BACKUP" ] && [ ! -e "$LEGACY_LIB_BACKUP" ]; } || \
           { [ "$originais" -eq 0 ] && [ "$backups" -eq 4 ]; }; }; then
        echo "Erro: instalação/backup Nitrofin está parcial; recuperação não é segura." >&2
        return 1
    fi
    if [ -d "$LEGACY_LIBDIR/nitrofin" ]; then
        validar_arvore_sem_symlinks "$LEGACY_LIBDIR/nitrofin" "bibliotecas legadas" 1 || return 1
    fi
    if [ -d "$LEGACY_LIB_BACKUP" ]; then
        validar_arvore_sem_symlinks "$LEGACY_LIB_BACKUP" "backup de bibliotecas legadas" 1 || return 1
    fi
    return 0
}

recusar_backups_legados_preexistentes() {
    local candidato encontrou=0
    for candidato in \
        "${LEGACY_UNIT_FILE}.aster-migration-backup-"* \
        "${LEGACY_BIN_DAEMON}.aster-migration-backup-"* \
        "${LEGACY_MANIFEST}.aster-migration-backup-"* \
        "$LEGACY_PREFIX/.nitrofin-lib-migration-backup-"*; do
        if [ -e "$candidato" ] || [ -L "$candidato" ]; then
            echo "Erro: backup Nitrofin de transação anterior encontrado ($candidato); recuperação manual necessária." >&2
            encontrou=1
        fi
    done
    [ "$encontrou" -eq 0 ]
}

restaurar_estado_legado() {
    restaurar_estado_systemd nitrofind.service "$LEGACY_PREV_ENABLED" "$LEGACY_PREV_ACTIVE"
}

validar_legado_restaurado() {
    local estado_enabled estado_active
    case "${LEGACY_PREV_ENABLED:-}" in
        enabled|disabled) ;;
        *) echo "Erro: estado Nitrofin anterior não foi capturado; recuperação não pode ser confirmada." >&2; return 1 ;;
    esac
    case "${LEGACY_PREV_ACTIVE:-}" in
        active|inactive|failed) ;;
        *) echo "Erro: atividade Nitrofin anterior não foi capturada; recuperação não pode ser confirmada." >&2; return 1 ;;
    esac
    if [ ! -f "$LEGACY_UNIT_FILE" ] || [ -L "$LEGACY_UNIT_FILE" ] || \
       [ ! -f "$LEGACY_BIN_DAEMON" ] || [ ! -x "$LEGACY_BIN_DAEMON" ] || [ -L "$LEGACY_BIN_DAEMON" ] || \
       [ ! -f "$LEGACY_MANIFEST" ] || [ -L "$LEGACY_MANIFEST" ] || \
       [ ! -d "$LEGACY_LIBDIR/nitrofin" ] || [ -L "$LEGACY_LIBDIR/nitrofin" ] || \
       ! cmp -s "$LEGACY_MANIFEST" <(printf '%s\n' "$LEGACY_BIN_DAEMON" "$LEGACY_UNIT_FILE" "$LEGACY_LIBDIR") || \
       ! validar_unit_legada || ! validar_caminhos_legados; then
        echo "Erro: artefatos Nitrofin não foram confirmados no layout original; Aster e legado permanecem preservados." >&2
        return 1
    fi
    if ! "$SYSTEMCTL_BIN" daemon-reload; then
        echo "Erro: daemon-reload não confirmou a unit Nitrofin restaurada; Aster e legado permanecem preservados." >&2
        return 1
    fi
    estado_enabled=$("$SYSTEMCTL_BIN" is-enabled nitrofind.service 2>/dev/null) || true
    estado_active=$("$SYSTEMCTL_BIN" is-active nitrofind.service 2>/dev/null) || true
    if [ "$estado_enabled" != "$LEGACY_PREV_ENABLED" ] || [ "$estado_active" != "$LEGACY_PREV_ACTIVE" ]; then
        echo "Erro: estado Nitrofin restaurado diverge do anterior (enabled=$estado_enabled/$LEGACY_PREV_ENABLED, active=$estado_active/$LEGACY_PREV_ACTIVE); Aster e legado permanecem preservados." >&2
        return 1
    fi
}

restaurar_estado_aster() {
    [ -n "${ASTER_PREV_ENABLED:-}" ] || return 0
    restaurar_estado_systemd asterd.service "$ASTER_PREV_ENABLED" "$ASTER_PREV_ACTIVE"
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
    if [ ! -f "$LEGACY_UNIT_FILE" ] || [ ! -f "$LEGACY_BIN_DAEMON" ] || [ ! -x "$LEGACY_BIN_DAEMON" ] || \
       [ ! -f "$LEGACY_MANIFEST" ] || [ ! -d "$LEGACY_LIBDIR/nitrofin" ] || \
       [ -e "$LEGACY_UNIT_FILE.d" ] || [ -L "$LEGACY_UNIT_FILE.d" ]; then
        echo "Erro: instalação legada incompleta/customizada; artefatos preservados." >&2
        return 1
    fi
    if ! cmp -s "$LEGACY_MANIFEST" <(printf '%s\n' "$LEGACY_BIN_DAEMON" "$LEGACY_UNIT_FILE" "$LEGACY_LIBDIR") || \
       ! validar_unit_legada; then
        echo "Erro: unit/manifesto antigo não corresponde exatamente à instalação conhecida; arquivos preservados." >&2
        return 1
    fi
    for caminho in "$LEGACY_UNIT_BACKUP" "$LEGACY_BIN_BACKUP" "$LEGACY_MANIFEST_BACKUP" "$LEGACY_LIB_BACKUP"; do
        if [ -e "$caminho" ] || [ -L "$caminho" ]; then
            echo "Erro: backup de migração já existe ($caminho); instalação antiga preservada." >&2
            return 1
        fi
    done
    if ! command -v "$SYSTEMCTL_BIN" >/dev/null 2>&1; then
        echo "Erro: systemctl indisponível; instalação legada preservada." >&2
        return 1
    fi

    LEGACY_PREV_ENABLED=$("$SYSTEMCTL_BIN" is-enabled nitrofind.service 2>/dev/null) || true
    LEGACY_PREV_ACTIVE=$("$SYSTEMCTL_BIN" is-active nitrofind.service 2>/dev/null) || true
    case "$LEGACY_PREV_ENABLED" in
        enabled|disabled) ;;
        *) echo "Erro: estado de habilitação Nitrofin não reconhecido ($LEGACY_PREV_ENABLED); migração cancelada." >&2; return 1 ;;
    esac
    case "$LEGACY_PREV_ACTIVE" in
        active|inactive|failed) ;;
        *) echo "Erro: estado ativo Nitrofin não reconhecido ($LEGACY_PREV_ACTIVE); migração cancelada." >&2; return 1 ;;
    esac
    if ! "$SYSTEMCTL_BIN" stop nitrofind.service; then
        echo "Aviso: systemctl stop retornou falha; estado será conferido." >&2
    fi
    local estado_antigo
    estado_antigo=$("$SYSTEMCTL_BIN" is-active nitrofind.service 2>/dev/null) || true
    case "$estado_antigo" in
        inactive|failed) ;;
        *)
            restaurar_estado_legado || echo "Erro: não foi possível restaurar o estado ativo/habilitado anterior." >&2
            echo "Erro: unit antiga não está confirmadamente parada ($estado_antigo); arquivos preservados." >&2
            return 1
            ;;
    esac
    if ! validar_caminhos_legados || ! "$LEGACY_BIN_DAEMON" --restore-auto; then
        echo "Erro: restauração automática antiga não confirmada; artefatos preservados e unit mantida parada por segurança." >&2
        return 1
    fi
    if ! "$SYSTEMCTL_BIN" disable nitrofind.service; then
        restaurar_estado_legado || echo "Erro: não foi possível restaurar o estado anterior da unit Nitrofin." >&2
        echo "Erro: não foi possível desabilitar unit antiga; artefatos preservados." >&2
        return 1
    fi
    if ! validar_caminhos_legados || ! mv -- "$LEGACY_UNIT_FILE" "$LEGACY_UNIT_BACKUP"; then
        restaurar_estado_legado || echo "Erro: não foi possível restaurar o estado anterior da unit Nitrofin." >&2
        echo "Erro: não foi possível isolar a unit antiga após restaurar auto; artefatos preservados." >&2
        return 1
    fi
    if ! "$SYSTEMCTL_BIN" daemon-reload; then
        if ! mv -- "$LEGACY_UNIT_BACKUP" "$LEGACY_UNIT_FILE"; then
            echo "Erro crítico: daemon-reload falhou e a unit antiga não pôde ser restaurada; backup preservado em $LEGACY_UNIT_BACKUP." >&2
            return 1
        fi
        if ! "$SYSTEMCTL_BIN" daemon-reload; then
            echo "Erro crítico: daemon-reload falhou também após restaurar a unit Nitrofin; binário e bibliotecas antigos foram preservados." >&2
            restaurar_habilitacao_systemd nitrofind.service "$LEGACY_PREV_ENABLED" || echo "Erro: estado habilitado anterior da unit Nitrofin também não foi confirmado." >&2
            restaurar_estado_legado || echo "Erro crítico: recuperação do estado ativo/habilitado Nitrofin incompleta; backups mantidos." >&2
            return 1
        fi
        restaurar_estado_legado || echo "Erro: a unit antiga foi restaurada, mas o estado ativo/habilitado anterior não pôde ser confirmado." >&2
        echo "Erro: daemon-reload falhou ao isolar unit antiga; ela foi restaurada e os demais artefatos foram preservados." >&2
        return 1
    fi
    if ! validar_caminhos_legados || \
       ! mv -- "$LEGACY_BIN_DAEMON" "$LEGACY_BIN_BACKUP" || \
       ! mv -- "$LEGACY_MANIFEST" "$LEGACY_MANIFEST_BACKUP" || \
       ! mv -- "$LEGACY_LIBDIR/nitrofin" "$LEGACY_LIB_BACKUP"; then
        local restauracao_falhou=0
        [ ! -e "$LEGACY_LIB_BACKUP" ] || mv -- "$LEGACY_LIB_BACKUP" "$LEGACY_LIBDIR/nitrofin" || restauracao_falhou=1
        [ ! -e "$LEGACY_MANIFEST_BACKUP" ] || mv -- "$LEGACY_MANIFEST_BACKUP" "$LEGACY_MANIFEST" || restauracao_falhou=1
        [ ! -e "$LEGACY_BIN_BACKUP" ] || mv -- "$LEGACY_BIN_BACKUP" "$LEGACY_BIN_DAEMON" || restauracao_falhou=1
        if [ "$restauracao_falhou" -eq 1 ] || ! mv -- "$LEGACY_UNIT_BACKUP" "$LEGACY_UNIT_FILE"; then
            echo "Erro crítico: migração parcial; backups legados preservados para recuperação manual." >&2
            return 1
        fi
        if ! "$SYSTEMCTL_BIN" daemon-reload; then
            echo "Erro crítico: artefatos legados restaurados, mas systemd não recarregou a unit; verifique nitrofind.service manualmente." >&2
            restaurar_habilitacao_systemd nitrofind.service "$LEGACY_PREV_ENABLED" || echo "Erro: estado habilitado anterior da unit Nitrofin também não foi confirmado." >&2
            restaurar_estado_legado || echo "Erro crítico: recuperação do estado ativo/habilitado Nitrofin incompleta; backups mantidos." >&2
            return 1
        fi
        restaurar_estado_legado || echo "Erro: unit/artefatos Nitrofin restaurados, mas o estado ativo/habilitado anterior não foi confirmado." >&2
        echo "Erro: não foi possível isolar os artefatos legados; unit e arquivos foram restaurados." >&2
        return 1
    fi
    if ! validar_caminhos_legados || \
       ! validar_arvore_sem_symlinks "$LEGACY_LIB_BACKUP" "backup legado antes da remoção" 1; then
        echo "Erro: backups legados não passaram na validação final; estão preservados em $LEGACY_PREFIX e $RESOLVED_SYSTEMD." >&2
        return 1
    fi
    # Em update, a instalação Aster anterior ainda pode ser necessária se o
    # chamador decidir reverter a publicação após esta migração.
    if [ "$ACTION" = "update" ]; then
        return 0
    fi
    if ! rm -f -- "$LEGACY_UNIT_BACKUP" "$LEGACY_BIN_BACKUP" "$LEGACY_MANIFEST_BACKUP" || \
       ! rm -rf -- "$LEGACY_LIB_BACKUP"; then
        echo "Aviso: Aster está instalado e a unit legada foi retirada; backups antigos permanecem para remoção manual." >&2
        return 1
    fi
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
       [ ! -f "$BIN_DAEMON" ] || [ ! -x "$BIN_DAEMON" ] || [ ! -f "$UNIT_FILE" ] || [ ! -d "$LIBDIR/aster" ] || \
       ! validar_arvore_sem_symlinks "$LIBDIR/aster" "bibliotecas Aster" "$EXIGIR_ROOT" || \
       { ! cmp -s "$UNIT_FILE" <(renderizar_unit_aster) && \
         ! cmp -s "$UNIT_FILE" <(renderizar_unit_aster_anterior); }; then
        echo "Erro: instalação Aster existente incompleta ou divergente; arquivos preservados." >&2
        return 1
    fi
}

preparar_artefatos() {
    if ! mkdir -p "$LIBDIR" "$BINDIR" "$STATEDIR" "$RESOLVED_SYSTEMD"; then
        echo "Erro: não foi possível preparar diretórios de destino; instalação preservada." >&2
        return 1
    fi
    if ! validar_caminhos_instalacao || \
       ! rejeitar_cadeia_symlink "código fonte" "$REPO_ROOT/aster" || \
       ! rejeitar_cadeia_symlink "template systemd" "$REPO_ROOT/packaging/asterd.service.in" || \
       ! validar_arvore_sem_symlinks "$REPO_ROOT/aster" "código fonte do pacote Aster"; then
        echo "Erro: cadeia de destinos insegura; preparação cancelada." >&2
        return 1
    fi
    for caminho in "$STAGE_PACKAGE" "$STAGE_DAEMON" "$STAGE_UNIT" "$STAGE_MANIFEST" \
                   "$BACKUP_PACKAGE" "$BACKUP_DAEMON" "$BACKUP_UNIT" "$BACKUP_MANIFEST"; do
        if [ -e "$caminho" ] || [ -L "$caminho" ]; then
            echo "Erro: caminho temporário de transação já existe ($caminho); nenhum arquivo foi substituído." >&2
            return 1
        fi
        if ! rejeitar_cadeia_symlink "transação Aster" "$caminho" "$EXIGIR_ROOT"; then
            return 1
        fi
    done
    if ! cp -r "$REPO_ROOT/aster" "$STAGE_PACKAGE" || \
       ! chmod -R go-w "$STAGE_PACKAGE" || \
       ! validar_arvore_sem_symlinks "$STAGE_PACKAGE" "bibliotecas Aster preparadas" "$EXIGIR_ROOT"; then
        echo "Erro: não foi possível preparar/validar o pacote Aster; instalação existente preservada." >&2
        return 1
    fi
    find "$STAGE_PACKAGE" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
    if ! cat > "$STAGE_DAEMON" <<EOF
#!/usr/bin/env bash
set -euo pipefail
export PYTHONPATH="$LIBDIR\${PYTHONPATH:+:\$PYTHONPATH}"
exec python3 -B -m aster.controle.daemon "\$@"
EOF
    then
        echo "Erro: não foi possível preparar o executável; instalação existente preservada." >&2
        return 1
    fi
    if ! chmod 0755 "$STAGE_DAEMON" || \
       ! renderizar_unit_aster > "$STAGE_UNIT" || ! chmod 0644 "$STAGE_UNIT" || \
       ! printf '%s\n' "$BIN_DAEMON" "$UNIT_FILE" "$LIBDIR" > "$STAGE_MANIFEST" || \
       ! validar_caminhos_instalacao || \
       ! rejeitar_cadeia_symlink "pacote preparado" "$STAGE_PACKAGE" "$EXIGIR_ROOT" || \
       ! rejeitar_cadeia_symlink "daemon preparado" "$STAGE_DAEMON" "$EXIGIR_ROOT" || \
       ! rejeitar_cadeia_symlink "unit preparada" "$STAGE_UNIT" "$EXIGIR_ROOT" || \
       ! rejeitar_cadeia_symlink "manifesto preparado" "$STAGE_MANIFEST" "$EXIGIR_ROOT"; then
        echo "Erro: validação dos artefatos preparados falhou; instalação existente preservada." >&2
        return 1
    fi
}

limpar_staging() {
    rm -rf -- "$STAGE_PACKAGE" "$STAGE_DAEMON" "$STAGE_UNIT" "$STAGE_MANIFEST"
}

rollback_instalacao() {
    local rc=0
    if [ "${ASTER_START_ATTEMPTED:-0}" -eq 1 ] && [ "$NO_SYSTEMD" -eq 0 ]; then
        local estado_novo
        estado_novo=$("$SYSTEMCTL_BIN" is-active asterd.service 2>/dev/null) || true
        if [ "$estado_novo" = "active" ]; then
            if ! "$SYSTEMCTL_BIN" stop asterd.service; then
                estado_novo=$("$SYSTEMCTL_BIN" is-active asterd.service 2>/dev/null) || true
            fi
            case "$estado_novo" in
                inactive|failed) ;;
                *) echo "Erro crítico: atualização falhou, mas asterd não está confirmadamente parado; backups preservados." >&2; return 1 ;;
            esac
            if ! "$BIN_DAEMON" --restore-auto; then
                echo "Erro: retorno ao automático após tentativa de início não confirmado; restauração do estado ativo foi suprimida." >&2
                ASTER_PREV_ACTIVE="inactive"
                rc=1
            fi
        fi
    fi
    rollback_um() {
        local final="$1" backup="$2" publicou="$3" backou="$4" tipo="$5"
        if [ "$publicou" -eq 1 ]; then
            if [ "$tipo" = "dir" ]; then
                rm -rf -- "$final" || { rc=1; return; }
            else
                rm -f -- "$final" || { rc=1; return; }
            fi
        fi
        if [ "$backou" -eq 1 ]; then
            if [ -e "$final" ] || [ -L "$final" ]; then
                rc=1
                return
            fi
            mv -- "$backup" "$final" || rc=1
        fi
    }
    # Remove apenas novos destinos que foram realmente publicados; se isso falhar,
    # deixa o backup intacto para recuperação em vez de movê-lo para dentro do novo.
    rollback_um "$LIBDIR/aster" "$BACKUP_PACKAGE" "${PUBLICOU_PACOTE:-0}" "${BACKUPOU_PACOTE:-0}" dir
    rollback_um "$BIN_DAEMON" "$BACKUP_DAEMON" "${PUBLICOU_DAEMON:-0}" "${BACKUPOU_DAEMON:-0}" file
    rollback_um "$UNIT_FILE" "$BACKUP_UNIT" "${PUBLICOU_UNIT:-0}" "${BACKUPOU_UNIT:-0}" file
    rollback_um "$MANIFEST" "$BACKUP_MANIFEST" "${PUBLICOU_MANIFESTO:-0}" "${BACKUPOU_MANIFESTO:-0}" file
    if [ "$NO_SYSTEMD" -eq 0 ] && [ "$DRY_RUN" -eq 0 ] && command -v "$SYSTEMCTL_BIN" >/dev/null 2>&1; then
        if ! "$SYSTEMCTL_BIN" daemon-reload; then
            rc=1
            if [ -n "${ASTER_PREV_ENABLED:-}" ]; then
                restaurar_habilitacao_systemd asterd.service "$ASTER_PREV_ENABLED" || rc=1
            fi
        elif [ -n "${ASTER_PREV_ENABLED:-}" ]; then
            restaurar_estado_aster || rc=1
        fi
    fi
    return "$rc"
}

publicar_artefatos() {
    local -a finais=("$LIBDIR/aster" "$BIN_DAEMON" "$UNIT_FILE" "$MANIFEST")
    local -a stages=("$STAGE_PACKAGE" "$STAGE_DAEMON" "$STAGE_UNIT" "$STAGE_MANIFEST")
    local -a backups=("$BACKUP_PACKAGE" "$BACKUP_DAEMON" "$BACKUP_UNIT" "$BACKUP_MANIFEST")
    local i
    PUBLICOU_PACOTE=0 PUBLICOU_DAEMON=0 PUBLICOU_UNIT=0 PUBLICOU_MANIFESTO=0
    BACKUPOU_PACOTE=0 BACKUPOU_DAEMON=0 BACKUPOU_UNIT=0 BACKUPOU_MANIFESTO=0
    if [ "$ACTION" = "update" ] && [ "$NO_SYSTEMD" -eq 0 ]; then
        ASTER_PREV_ENABLED=$("$SYSTEMCTL_BIN" is-enabled asterd.service 2>/dev/null) || true
        ASTER_PREV_ACTIVE=$("$SYSTEMCTL_BIN" is-active asterd.service 2>/dev/null) || true
        case "$ASTER_PREV_ENABLED" in
            enabled|disabled) ;;
            *) echo "Erro: estado de habilitação Aster não reconhecido ($ASTER_PREV_ENABLED); atualização cancelada." >&2; return 1 ;;
        esac
        case "$ASTER_PREV_ACTIVE" in
            active|inactive|failed) ;;
            *) echo "Erro: estado ativo Aster não reconhecido ($ASTER_PREV_ACTIVE); atualização cancelada." >&2; return 1 ;;
        esac
        if [ "$ASTER_PREV_ACTIVE" = "active" ] && { [ -e "$LEGACY_UNIT_FILE" ] || [ -L "$LEGACY_UNIT_FILE" ]; }; then
            local estado_legacy_antes
            estado_legacy_antes=$("$SYSTEMCTL_BIN" is-active nitrofind.service 2>/dev/null) || true
            case "$estado_legacy_antes" in
                inactive|failed) ;;
                active)
                    echo "Erro: asterd e nitrofind.service estão ambos ativos; atualização cancelada sem alterar o estado." >&2
                    return 1
                    ;;
                *) echo "Erro: estado de nitrofind.service não foi confirmado ($estado_legacy_antes); atualização cancelada." >&2; return 1 ;;
            esac
        fi
        if ! "$SYSTEMCTL_BIN" stop asterd.service; then
            echo "Aviso: systemctl stop asterd.service retornou falha; estado será conferido." >&2
        fi
        local estado_aster
        estado_aster=$("$SYSTEMCTL_BIN" is-active asterd.service 2>/dev/null) || true
        case "$estado_aster" in
            inactive|failed) ;;
            *)
                restaurar_estado_aster || echo "Erro: estado Aster anterior não pôde ser restaurado." >&2
                echo "Erro: serviço Aster não está confirmadamente parado ($estado_aster); atualização cancelada." >&2
                return 1
                ;;
        esac
        if ! "$BIN_DAEMON" --restore-auto; then
            echo "Erro: retorno ao automático não confirmado; atualização cancelada e versão anterior preservada." >&2
            return 1
        fi
    fi
    for i in "${!finais[@]}"; do
        if [ -e "${finais[$i]}" ] || [ -L "${finais[$i]}" ]; then
            if ! mv -- "${finais[$i]}" "${backups[$i]}"; then
                echo "Erro: não foi possível guardar artefato anterior; iniciando rollback." >&2
                rollback_instalacao || echo "Erro crítico: rollback incompleto; verifique os arquivos .aster-backup-* preservados." >&2
                return 1
            fi
            case "$i" in
                0) BACKUPOU_PACOTE=1 ;;
                1) BACKUPOU_DAEMON=1 ;;
                2) BACKUPOU_UNIT=1 ;;
                3) BACKUPOU_MANIFESTO=1 ;;
            esac
        fi
        if ! mv -- "${stages[$i]}" "${finais[$i]}"; then
            echo "Erro: publicação incompleta de artefatos; iniciando rollback." >&2
            rollback_instalacao || echo "Erro crítico: rollback incompleto; verifique os arquivos .aster-backup-* preservados." >&2
            return 1
        fi
        case "$i" in
            0) PUBLICOU_PACOTE=1 ;;
            1) PUBLICOU_DAEMON=1 ;;
            2) PUBLICOU_UNIT=1 ;;
            3) PUBLICOU_MANIFESTO=1 ;;
        esac
    done
    if ! validar_caminhos_instalacao || \
       ! validar_arvore_sem_symlinks "$LIBDIR/aster" "bibliotecas publicadas" "$EXIGIR_ROOT" || \
       ! cmp -s "$UNIT_FILE" <(renderizar_unit_aster) || \
       ! cmp -s "$MANIFEST" <(printf '%s\n' "$BIN_DAEMON" "$UNIT_FILE" "$LIBDIR"); then
        echo "Erro: validação pós-publicação falhou; iniciando rollback." >&2
        rollback_instalacao || echo "Erro crítico: rollback incompleto; verifique os arquivos .aster-backup-* preservados." >&2
        return 1
    fi
    if [ "$NO_SYSTEMD" -eq 0 ] && command -v "$SYSTEMCTL_BIN" >/dev/null 2>&1; then
        if ! "$SYSTEMCTL_BIN" daemon-reload; then
            echo "Erro: daemon-reload falhou; restaurando instalação anterior." >&2
            rollback_instalacao || echo "Erro crítico: rollback/daemon-reload falhou; backups preservados para recuperação manual." >&2
            return 1
        fi
    fi
    if [ "$ACTION" = "update" ] && [ "$NO_SYSTEMD" -eq 0 ]; then
        # --update conserva a habilitação configurada, mas termina parado em auto.
        ASTER_START_ATTEMPTED=1
        local habilitado_pos_update estado_pos_update
        habilitado_pos_update=$("$SYSTEMCTL_BIN" is-enabled asterd.service 2>/dev/null) || true
        if [ "$habilitado_pos_update" != "$ASTER_PREV_ENABLED" ]; then
            echo "Erro: estado de habilitação mudou durante atualização ($ASTER_PREV_ENABLED -> $habilitado_pos_update); iniciando rollback." >&2
            rollback_instalacao || echo "Erro crítico: rollback/estado anterior incompleto; backups preservados." >&2
            return 1
        fi
        estado_pos_update=$("$SYSTEMCTL_BIN" is-active asterd.service 2>/dev/null) || true
        if [ "$estado_pos_update" = "active" ]; then
            "$SYSTEMCTL_BIN" stop asterd.service || true
            estado_pos_update=$("$SYSTEMCTL_BIN" is-active asterd.service 2>/dev/null) || true
        fi
        case "$estado_pos_update" in
            inactive|failed) ;;
            *)
                echo "Erro: asterd não ficou parado após atualização ($estado_pos_update); iniciando rollback." >&2
                rollback_instalacao || echo "Erro crítico: rollback/estado anterior incompleto; backups preservados." >&2
                return 1
                ;;
        esac
        if ! "$BIN_DAEMON" --restore-auto; then
            echo "Erro: atualização não confirmou retorno ao automático; serviço ficará parado e o rollback não o reiniciará." >&2
            ASTER_PREV_ACTIVE="inactive"
            rollback_instalacao || echo "Erro crítico: rollback incompleto; backups preservados e serviço mantido parado." >&2
            return 1
        fi
        ASTER_START_ATTEMPTED=0
    fi
    if [ "$ACTION" = "update" ] && [ "$NO_SYSTEMD" -eq 0 ]; then
        return 0
    fi
    if ! rm -rf -- "$BACKUP_PACKAGE" || \
       ! rm -f -- "$BACKUP_DAEMON" "$BACKUP_UNIT" "$BACKUP_MANIFEST"; then
        echo "Aviso: Aster foi publicado, mas backups da versão anterior permanecem para remoção manual." >&2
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

# O PID pode ser reutilizado depois de uma interrupção. Recuse qualquer
# backup de uma execução anterior antes de preparar, mover ou apagar arquivos.
if ! recusar_backups_legados_preexistentes; then
    echo "Erro: migração Nitrofin anterior incompleta; nenhuma alteração foi iniciada." >&2
    exit 1
fi

trap limpar_staging EXIT
if ! preparar_artefatos; then
    exit 1
fi

if ! publicar_artefatos; then
    exit 1
fi

if ! migrate_legacy_service; then
    if [ "$ACTION" = "update" ] && [ "$NO_SYSTEMD" -eq 0 ]; then
        if ! validar_legado_restaurado; then
            echo "Erro crítico: migração falhou e o legado não teve artefatos, daemon-reload e estado enabled/active confirmados; instalação Aster nova e backups anteriores preservados para recuperação manual." >&2
            exit 1
        fi
        if ! rollback_instalacao; then
            echo "Erro crítico: legado preservado, mas rollback Aster incompleto; ambos os conjuntos de artefatos foram preservados onde possível." >&2
            exit 1
        fi
        echo "Erro: migração Nitrofin falhou; artefatos, daemon-reload e estado Nitrofin confirmados, versão Aster anterior restaurada." >&2
    fi
    exit 1
fi

# Confirmação da migração é o ponto de commit da transação. Só agora é seguro
# descartar os backups de ambas as instalações.
if [ "$ACTION" = "update" ] && [ "$NO_SYSTEMD" -eq 0 ]; then
    if ! validar_caminhos_legados || \
       { [ -e "$LEGACY_LIB_BACKUP" ] && ! validar_arvore_sem_symlinks "$LEGACY_LIB_BACKUP" "backup legado" 1; }; then
        echo "Aviso: migração concluída, mas os backups não passaram na validação de limpeza; ambos permanecem para remoção manual." >&2
        exit 1
    fi
    if ! rm -rf -- "$BACKUP_PACKAGE" || \
       ! rm -f -- "$BACKUP_DAEMON" "$BACKUP_UNIT" "$BACKUP_MANIFEST" || \
       ! rm -f -- "$LEGACY_UNIT_BACKUP" "$LEGACY_BIN_BACKUP" "$LEGACY_MANIFEST_BACKUP" || \
       ! rm -rf -- "$LEGACY_LIB_BACKUP"; then
        echo "Aviso: migração concluída, mas backups anteriores permanecem parcialmente para remoção manual." >&2
        exit 1
    fi
fi

limpar_staging
trap - EXIT

if [ "$NO_SYSTEMD" -eq 0 ] && command -v "$SYSTEMCTL_BIN" >/dev/null 2>&1; then
    if [ "$ACTION" = "update" ]; then
        echo "Atualização concluída: asterd permanece parado e o retorno ao automático foi confirmado. Habilitação no boot preservada ($ASTER_PREV_ENABLED). Para iniciar manualmente: systemctl start asterd.service"
    else
        echo "Serviço instalado em $RESOLVED_PREFIX. Para iniciar sem habilitar no boot: systemctl start asterd.service"
    fi
else
    echo "Serviço asterd ($ACTION) preparado em $RESOLVED_PREFIX (modo sem systemd)."
fi
