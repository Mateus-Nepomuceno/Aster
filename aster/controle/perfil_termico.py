"""Escrita delimitada de perfis Acer via interface Linux platform-profile."""

from __future__ import annotations

import os
import stat
from pathlib import Path

from ..adaptador.sysfs import localizar_platform_profile, ler_texto_opcional
from ..controle_contrato import ComandoInvalidoControle, ErroControle

PERFIS_ACER_PERMITIDOS = frozenset(
    {"low-power", "quiet", "balanced", "balanced-performance", "performance"}
)


class ControladorPerfilTermicoAcer:
    """Altera somente o perfil acer-wmi previamente anunciado pelo kernel."""

    def __init__(self, sys_root: Path | str = Path("/sys")) -> None:
        self.sys_root = Path(sys_root)

    def definir(self, perfil: str) -> str:
        if not isinstance(perfil, str) or perfil not in PERFIS_ACER_PERMITIDOS:
            raise ComandoInvalidoControle("Perfil térmico Acer não permitido.")
        base = localizar_platform_profile(self.sys_root, "acer-wmi")
        if base is not None:
            caminho = base / "profile"
            raiz_permitida = self.sys_root / "devices" / "platform" / "acer-wmi"
            try:
                alvo = os.path.realpath(caminho)
                raiz = os.path.realpath(raiz_permitida)
                if alvo != os.path.join(raiz, "profile") and not alvo.startswith(raiz + os.sep):
                    raise ErroControle("Interface Acer platform-profile fora do caminho autorizado.")
            except OSError as exc:
                raise ErroControle("Não foi possível validar a interface Acer.") from exc
        else:
            # O fallback ACPI só é aceito quando não há interface acer-wmi; nunca deriva caminhos do cliente.
            caminho = self.sys_root / "firmware" / "acpi" / "platform_profile"
        opcoes_caminho = (
            base / "choices" if base is not None
            else self.sys_root / "firmware" / "acpi" / "platform_profile_choices"
        )
        opcoes = (ler_texto_opcional(opcoes_caminho, sys_root=self.sys_root) or "").split()
        if perfil not in opcoes:
            raise ComandoInvalidoControle("Perfil não consta nas opções atuais do firmware.")
        try:
            raiz_real = os.path.realpath(self.sys_root)
            alvo_real = os.path.realpath(caminho)
            if not alvo_real.startswith(raiz_real.rstrip(os.sep) + os.sep):
                raise ErroControle("Interface de perfil térmico escapou da raiz sysfs autorizada.")
        except OSError as exc:
            raise ErroControle("Não foi possível validar a interface do perfil térmico.") from exc
        if not caminho.exists() or not caminho.is_file():
            raise ErroControle("Arquivo platform-profile indisponível.")
        flags = os.O_WRONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(caminho, flags)
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    raise ErroControle("Alvo de perfil térmico não é arquivo regular.")
                escrito = os.write(fd, (perfil + "\n").encode("ascii"))
                if escrito != len((perfil + "\n").encode("ascii")):
                    raise ErroControle("Escrita incompleta do perfil térmico.")
            finally:
                os.close(fd)
        except OSError as exc:
            raise ErroControle(f"Falha ao definir perfil térmico Acer: {exc}") from exc
        atual = ler_texto_opcional(caminho, sys_root=self.sys_root)
        if atual != perfil:
            raise ErroControle("Firmware não confirmou o perfil térmico solicitado.")
        return atual
