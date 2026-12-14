#!/usr/bin/env python3
"""Gerencia, sob pedido explícito, o atalho GNOME da tecla NitroSense do Aster.

O script altera somente o array de atalhos personalizados do usuário e a
entrada exclusiva do Aster. Não é chamado durante a instalação normal.
"""

from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys

SCHEMA = "org.gnome.settings-daemon.plugins.media-keys"
ITEM_SCHEMA = "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding"
ITEM_PATH = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/aster/"
LEGACY_ITEM_PATH = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/custom4/"
LEGACY_LABEL = "Nitrofin"
LEGACY_BINDING = "Launch1"
ARRAY_KEY = "custom-keybindings"
KEY = "XF86Launch1"
LABEL = "Abrir Aster"


class ShortcutError(RuntimeError):
    pass


def _legacy_tuple(command: str) -> tuple[str, str, str]:
    """Fingerprint exato do launcher Nitrofin no mesmo diretório do Aster."""
    legacy_command = os.path.join(os.path.dirname(command), "nitrofin")
    return LEGACY_LABEL, legacy_command, LEGACY_BINDING


def _owned_path(marker: str) -> str:
    """Resolve path do atalho próprio, aceitando marcador vazio da versão anterior."""
    try:
        with open(marker, encoding="utf-8") as marker_file:
            value = marker_file.read()
    except FileNotFoundError:
        return ITEM_PATH
    if value in ("", ITEM_PATH, LEGACY_ITEM_PATH):
        return value or ITEM_PATH
    raise ShortcutError("Marcador Aster inválido; configuração preservada.")


def _call(*args: str) -> str:
    if shutil.which("gsettings") is None:
        raise ShortcutError("gsettings não está disponível; nenhuma alteração foi feita.")
    result = subprocess.run(
        ["gsettings", *args], capture_output=True, text=True, check=False
    )
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip() or "erro desconhecido"
        raise ShortcutError(f"gsettings falhou: {detail}")
    return result.stdout.strip()


def _array() -> list[str]:
    raw = _call("get", SCHEMA, ARRAY_KEY)
    if raw.startswith("@as "):
        raw = raw[4:]
    try:
        value = ast.literal_eval(raw)
    except (SyntaxError, ValueError) as exc:
        raise ShortcutError("gsettings retornou uma lista de atalhos inválida.") from exc
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ShortcutError("gsettings retornou uma lista de atalhos inválida.")
    return value


def _item_get(key: str) -> str:
    return _item_get_for_path(ITEM_PATH, key)


def _item_get_for_path(path: str, key: str) -> str:
    raw = _call("get", f"{ITEM_SCHEMA}:{path}", key)
    try:
        value = ast.literal_eval(raw)
    except (SyntaxError, ValueError) as exc:
        raise ShortcutError(f"gsettings retornou valor inválido para {key}.") from exc
    if not isinstance(value, str):
        raise ShortcutError(f"gsettings retornou tipo inválido para {key}.")
    return value


def _item_set(key: str, value: str) -> None:
    _item_set_for_path(ITEM_PATH, key, value)


def _item_set_for_path(path: str, key: str, value: str) -> None:
    _call("set", f"{ITEM_SCHEMA}:{path}", key, json.dumps(value, ensure_ascii=False))


def _item_reset(key: str) -> None:
    _item_reset_for_path(ITEM_PATH, key)


def _item_reset_for_path(path: str, key: str) -> None:
    _call("reset", f"{ITEM_SCHEMA}:{path}", key)


def _rollback_enable(
    paths: list[str],
    attempted: list[tuple[str, str]],
    expected: tuple[str, str, str],
    marker: str,
    marker_created: bool,
) -> list[str]:
    """Undo this attempt only; preserve values or paths changed by someone else."""
    issues: list[str] = []
    try:
        current_paths = _array()
    except ShortcutError as exc:
        return [f"não foi possível conferir a lista de atalhos ({exc}); valores preservados"]

    if ITEM_PATH in current_paths:
        try:
            item = _read_item(ITEM_PATH)
        except ShortcutError as exc:
            return [f"não foi possível conferir a entrada Aster ({exc}); valores preservados"]
        if item != expected:
            return ["a entrada Aster mudou durante a operação; caminho e valores preservados"]
        try:
            _call(
                "set",
                SCHEMA,
                ARRAY_KEY,
                _array_literal([path for path in current_paths if path != ITEM_PATH]),
            )
        except ShortcutError as exc:
            return [f"não foi possível desativar a entrada parcial ({exc}); valores preservados"]

    for key, value in reversed(attempted):
        try:
            current = _item_get(key)
            if current == value:
                _item_reset(key)
            elif current:
                issues.append(f"{key} mudou durante a operação e foi preservado")
        except ShortcutError as exc:
            issues.append(f"não foi possível limpar {key} ({exc})")

    if marker_created:
        try:
            with open(marker, encoding="utf-8") as marker_file:
                marker_value = marker_file.read()
            if marker_value in ("", ITEM_PATH, LEGACY_ITEM_PATH):
                os.unlink(marker)
            else:
                issues.append("marcador alterado durante a operação e preservado")
        except FileNotFoundError:
            pass
        except OSError as exc:
            issues.append(f"não foi possível remover o marcador ({exc})")
    return issues


def _rollback_migration(
    original: tuple[str, str, str],
    attempted: list[tuple[str, str]],
    marker: str,
    marker_created: bool,
) -> list[str]:
    """Restore only values still matching the Aster values written by this attempt."""
    issues: list[str] = []
    for key, new_value in reversed(attempted):
        index = ("name", "command", "binding").index(key)
        old_value = original[index]
        try:
            current = _item_get_for_path(LEGACY_ITEM_PATH, key)
            if current == new_value:
                _item_set_for_path(LEGACY_ITEM_PATH, key, old_value)
            elif current != old_value:
                issues.append(f"{key} mudou durante a migração e foi preservado")
        except ShortcutError as exc:
            issues.append(f"não foi possível restaurar {key} ({exc})")

    if marker_created:
        try:
            with open(marker, encoding="utf-8") as marker_file:
                marker_value = marker_file.read()
            if marker_value == LEGACY_ITEM_PATH:
                os.unlink(marker)
            else:
                issues.append("marcador alterado durante a migração e preservado")
        except FileNotFoundError:
            pass
        except OSError as exc:
            issues.append(f"não foi possível remover o marcador ({exc})")
    return issues


def _read_item(path: str) -> tuple[str, str, str]:
    return tuple(_item_get_for_path(path, key) for key in ("name", "command", "binding"))


def _array_literal(items: list[str]) -> str:
    return "[" + ", ".join(json.dumps(item, ensure_ascii=False) for item in items) + "]"


def _check_builtin_conflict() -> None:
    for key in _call("list-keys", SCHEMA).splitlines():
        key = key.strip()
        if not key or key == ARRAY_KEY:
            continue
        raw = _call("get", SCHEMA, key)
        try:
            value = ast.literal_eval(raw)
        except (SyntaxError, ValueError):
            continue
        if isinstance(value, str) and value in (KEY, LEGACY_BINDING):
            raise ShortcutError(f"Conflito: {KEY} já está ligado à ação GNOME '{key}'.")


def enable(command: str, marker: str) -> None:
    paths = _array()
    expected = (LABEL, command, KEY)
    if os.path.exists(marker):
        owned_path = _owned_path(marker)
        owned_binding = LEGACY_BINDING if owned_path == LEGACY_ITEM_PATH else KEY
        if (
            owned_path in paths
            and _read_item(owned_path) == (LABEL, command, owned_binding)
        ):
            print("Atalho NitroSense do Aster já estava ativo (nenhuma alteração).")
            return
        raise ShortcutError("Marcador Aster existente; configuração preservada.")
    _check_builtin_conflict()
    legacy_expected = _legacy_tuple(command)
    legacy_candidates: list[str] = []
    for path in paths:
        if path == ITEM_PATH:
            continue
        item = _read_item(path)
        if item == legacy_expected:
            legacy_candidates.append(path)
            continue
        if path == LEGACY_ITEM_PATH:
            raise ShortcutError(
                "A entrada Nitrofin em custom4 diverge da tupla conhecida; foi preservada."
            )
        if item[2] in (KEY, LEGACY_BINDING):
            raise ShortcutError(
                f"Conflito: {item[2]} já está ligado a '{item[0]}' ({item[1]}); preservado."
            )
    if len(legacy_candidates) > 1:
        raise ShortcutError("Há várias entradas Nitrofin candidatas; todas foram preservadas.")
    if legacy_candidates:
        if legacy_candidates[0] != LEGACY_ITEM_PATH:
            raise ShortcutError("A tupla Nitrofin conhecida está fora de custom4; preservada.")
        if ITEM_PATH in paths:
            raise ShortcutError("Já existe outra entrada Aster; a migração foi cancelada.")
        _migrate_legacy_entry(command, marker, paths, legacy_expected)
        return
    if ITEM_PATH in paths:
        if not os.path.isfile(marker) or _owned_path(marker) != ITEM_PATH or _read_item(ITEM_PATH) != expected:
            raise ShortcutError(
                "O caminho reservado já existe sem marcador Aster válido; preservado."
            )
        print("Atalho NitroSense do Aster já estava ativo (nenhuma alteração).")
        return

    # Não adota nem sobrescreve uma entrada órfã que não esteja na lista.
    stale = _read_item(ITEM_PATH)
    if any(stale):
        raise ShortcutError("Há dados antigos no caminho Aster; preservados.")
    attempted: list[tuple[str, str]] = []
    marker_created = False
    try:
        for key, value in (("name", LABEL), ("command", command), ("binding", KEY)):
            # Registre antes do set: gsettings pode retornar erro após uma escrita parcial.
            attempted.append((key, value))
            _item_set(key, value)
        with open(marker, "x", encoding="utf-8") as marker_file:
            marker_created = True
            marker_file.write(ITEM_PATH)
        if _array() != paths:
            raise ShortcutError("A lista de atalhos mudou durante a operação; nenhuma entrada foi anexada.")
        _call("set", SCHEMA, ARRAY_KEY, _array_literal([*paths, ITEM_PATH]))
    except (ShortcutError, OSError) as exc:
        cleanup_issues = _rollback_enable(paths, attempted, expected, marker, marker_created)
        detail = f"Não foi possível registrar o atalho: {exc}"
        if cleanup_issues:
            detail += "; recuperação incompleta: " + "; ".join(cleanup_issues)
        raise ShortcutError(detail) from exc
    print(f"Atalho GNOME ativado: {KEY} → Aster.")


def _migrate_legacy_entry(
    command: str,
    marker: str,
    paths: list[str],
    original: tuple[str, str, str],
) -> None:
    """Migra somente a tupla legada exata, mantendo path e posição custom4."""
    expected = (LABEL, command, LEGACY_BINDING)
    attempted: list[tuple[str, str]] = []
    marker_created = False
    current = original
    try:
        if _array() != paths or _read_item(LEGACY_ITEM_PATH) != original:
            raise ShortcutError("A entrada Nitrofin mudou antes da migração; preservada.")
        for index, (key, value) in enumerate(
            (("name", expected[0]), ("command", expected[1]))
        ):
            if _read_item(LEGACY_ITEM_PATH) != current:
                raise ShortcutError("A entrada Nitrofin mudou durante a migração; preservada.")
            attempted.append((key, value))
            _item_set_for_path(LEGACY_ITEM_PATH, key, value)
            updated = list(current)
            updated[index] = value
            current = tuple(updated)
        with open(marker, "x", encoding="utf-8") as marker_file:
            marker_created = True
            marker_file.write(LEGACY_ITEM_PATH)
        if _array() != paths or _read_item(LEGACY_ITEM_PATH) != expected:
            raise ShortcutError("A migração não foi confirmada; entrada preservada.")
    except (ShortcutError, OSError) as exc:
        cleanup_issues = _rollback_migration(original, attempted, marker, marker_created)
        detail = f"Não foi possível migrar o atalho: {exc}"
        if cleanup_issues:
            detail += "; recuperação incompleta: " + "; ".join(cleanup_issues)
        raise ShortcutError(detail) from exc
    print("Atalho NitroSense Nitrofin migrado para Aster (Launch1), mantendo custom4.")


def disable(command: str, marker: str) -> None:
    paths = _array()
    if not os.path.isfile(marker):
        if ITEM_PATH not in paths and LEGACY_ITEM_PATH not in paths:
            print("Atalho NitroSense do Aster não estava ativo.")
            return
        raise ShortcutError("O atalho não tem marcador de propriedade; configuração preservada.")
    owned_path = _owned_path(marker)
    if owned_path not in paths:
        print("Atalho NitroSense do Aster não estava ativo.")
        return
    expected_binding = LEGACY_BINDING if owned_path == LEGACY_ITEM_PATH else KEY
    expected = (LABEL, command, expected_binding)
    if _read_item(owned_path) != expected:
        raise ShortcutError(
            "O atalho Aster foi alterado; não removi a entrada para preservar sua edição."
        )
    if _array() != paths:
        raise ShortcutError("A lista de atalhos mudou durante a operação; entrada preservada.")
    _call("set", SCHEMA, ARRAY_KEY, _array_literal([path for path in paths if path != owned_path]))
    for key in ("binding", "command", "name"):
        _item_reset_for_path(owned_path, key)
    print("Atalho GNOME do Aster removido.")


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[0] not in {"enable", "disable"}:
        print("Uso: atalho-gnome.py {enable|disable} /caminho/bin/aster MARCADOR", file=sys.stderr)
        return 2
    try:
        if argv[0] == "enable":
            enable(argv[1], argv[2])
        else:
            disable(argv[1], argv[2])
    except ShortcutError as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
