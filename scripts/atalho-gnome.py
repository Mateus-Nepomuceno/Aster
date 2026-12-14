#!/usr/bin/env python3
"""Gerencia, sob pedido explícito, o atalho GNOME da tecla NitroSense.

O script altera somente o array de atalhos personalizados do usuário e a
entrada exclusiva do Nitrofin. Não é chamado durante a instalação normal.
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
ITEM_PATH = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/nitrofin/"
ARRAY_KEY = "custom-keybindings"
KEY = "XF86Launch1"
LABEL = "Abrir Nitrofin"


class ShortcutError(RuntimeError):
    pass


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
    raw = _call("get", f"{ITEM_SCHEMA}:{ITEM_PATH}", key)
    try:
        value = ast.literal_eval(raw)
    except (SyntaxError, ValueError) as exc:
        raise ShortcutError(f"gsettings retornou valor inválido para {key}.") from exc
    if not isinstance(value, str):
        raise ShortcutError(f"gsettings retornou tipo inválido para {key}.")
    return value


def _item_set(key: str, value: str) -> None:
    _call("set", f"{ITEM_SCHEMA}:{ITEM_PATH}", key, json.dumps(value, ensure_ascii=False))


def _item_reset(key: str) -> None:
    _call("reset", f"{ITEM_SCHEMA}:{ITEM_PATH}", key)


def _read_item(path: str) -> tuple[str, str, str]:
    schema = f"{ITEM_SCHEMA}:{path}"
    values = []
    for key in ("name", "command", "binding"):
        raw = _call("get", schema, key)
        try:
            value = ast.literal_eval(raw)
        except (SyntaxError, ValueError) as exc:
            raise ShortcutError(f"gsettings retornou valor inválido para {key}.") from exc
        if not isinstance(value, str):
            raise ShortcutError(f"gsettings retornou tipo inválido para {key}.")
        values.append(value)
    return values[0], values[1], values[2]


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
        if isinstance(value, str) and value == KEY:
            raise ShortcutError(f"Conflito: {KEY} já está ligado à ação GNOME '{key}'.")


def enable(command: str, marker: str) -> None:
    paths = _array()
    expected = (LABEL, command, KEY)
    _check_builtin_conflict()
    for path in paths:
        if path == ITEM_PATH:
            continue
        name, existing_command, binding = _read_item(path)
        if binding == KEY:
            raise ShortcutError(
                f"Conflito: {KEY} já está ligado a '{name}' ({existing_command}); preservado."
            )
    if ITEM_PATH in paths:
        if not os.path.isfile(marker) or _read_item(ITEM_PATH) != expected:
            raise ShortcutError(
                "O caminho reservado já existe sem marcador Nitrofin válido; preservado."
            )
        print("Atalho NitroSense do Nitrofin já estava ativo (nenhuma alteração).")
        return

    # Não adota nem sobrescreve uma entrada órfã que não esteja na lista.
    stale = _read_item(ITEM_PATH)
    if any(stale):
        raise ShortcutError("Há dados antigos no caminho Nitrofin; preservados.")
    if os.path.exists(marker):
        raise ShortcutError("Marcador Nitrofin antigo encontrado; configuração preservada.")

    _item_set("name", LABEL)
    _item_set("command", command)
    _item_set("binding", KEY)
    marker_created = False
    try:
        with open(marker, "x", encoding="utf-8") as marker_file:
            marker_file.write("XF86Launch1\n")
        marker_created = True
    except OSError as exc:
        for key in ("binding", "command", "name"):
            try:
                _item_reset(key)
            except ShortcutError:
                pass
        raise ShortcutError(f"Não foi possível gravar o marcador Nitrofin: {exc}") from exc

    try:
        if _array() != paths:
            raise ShortcutError("A lista de atalhos mudou durante a operação; nenhuma entrada foi anexada.")
        _call("set", SCHEMA, ARRAY_KEY, _array_literal([*paths, ITEM_PATH]))
    except ShortcutError:
        # Entrada sem referência não ativa; remova os valores escritos pela tentativa.
        for key in ("binding", "command", "name"):
            try:
                _item_reset(key)
            except ShortcutError:
                pass
        if marker_created:
            try:
                os.unlink(marker)
            except OSError:
                pass
        raise
    print(f"Atalho GNOME ativado: {KEY} → Nitrofin.")


def disable(command: str, marker: str) -> None:
    paths = _array()
    if ITEM_PATH not in paths:
        print("Atalho NitroSense do Nitrofin não estava ativo.")
        return
    if not os.path.isfile(marker):
        raise ShortcutError("A entrada Nitrofin não tem marcador de propriedade; preservada.")
    expected = (LABEL, command, KEY)
    if _read_item(ITEM_PATH) != expected:
        raise ShortcutError(
            "O atalho Nitrofin foi alterado; não removi a entrada para preservar sua edição."
        )
    if _array() != paths:
        raise ShortcutError("A lista de atalhos mudou durante a operação; entrada preservada.")
    _call("set", SCHEMA, ARRAY_KEY, _array_literal([path for path in paths if path != ITEM_PATH]))
    for key in ("binding", "command", "name"):
        _item_reset(key)
    print("Atalho GNOME do Nitrofin removido.")


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[0] not in {"enable", "disable"}:
        print("Uso: atalho-gnome.py {enable|disable} /caminho/bin/nitrofin MARCADOR", file=sys.stderr)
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
