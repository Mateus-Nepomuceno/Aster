"""Auditoria estática e comportamental da política somente leitura (Ciclo 1).

Garante, por inspeção AST e execução isolada sobre árvore somente leitura, que
o código de produção do repositório:
- não abre arquivos em modo de escrita ou modifica /sys, /usr ou /usr/local;
- não acessa o controlador embarcado (/dev/port, ec_sys, /sys/kernel/debug/ec);
- não instala/carrega módulos fora da árvore (linuwu_sense), serviços systemd
  nem altera Secure Boot;
- não referencia arquivos DMI sensíveis (serial/UUID/machine-id).
"""

from __future__ import annotations

import ast
import os
from pathlib import Path
import re
import unittest

from diagnostico.nitrofin import diagnostico
from tests.seguranca.fixtures_sysfs import ArvoreSysfsFicticia

RAIZ_REPO = Path(__file__).resolve().parents[2]
PASTAS_PRODUCAO_PY = ("nitrofin", "diagnostico")
PASTAS_SCRIPTS = ("scripts", "packaging")

METODOS_ESCRITA_PATH = {
    "write_text",
    "write_bytes",
    "touch",
    "mkdir",
    "unlink",
    "rmdir",
    "rename",
    "chmod",
    "symlink_to",
    "hardlink_to",
}

CHAMADAS_ESCRITA_OS_SHUTIL = {
    ("os", "write"),
    ("os", "chmod"),
    ("os", "chown"),
    ("os", "remove"),
    ("os", "unlink"),
    ("os", "rename"),
    ("os", "replace"),
    ("os", "mkdir"),
    ("os", "makedirs"),
    ("os", "rmdir"),
    ("os", "symlink"),
    ("os", "link"),
    ("os", "system"),
    ("shutil", "copy"),
    ("shutil", "copy2"),
    ("shutil", "copyfile"),
    ("shutil", "copytree"),
    ("shutil", "move"),
    ("shutil", "rmtree"),
}

CHAMADAS_ESCRITA_IMPORT_DIRETO = {
    "write",
    "chmod",
    "chown",
    "remove",
    "unlink",
    "rename",
    "replace",
    "mkdir",
    "makedirs",
    "rmdir",
    "symlink",
    "link",
    "system",
    "copy",
    "copy2",
    "copyfile",
    "copytree",
    "move",
    "rmtree",
}

SUBPROCESS_COMANDOS_MUTACAO = {
    "sudo",
    "pkexec",
    "doas",
    "su",
    "modprobe",
    "insmod",
    "rmmod",
    "dkms",
    "systemctl",
    "tee",
    "dd",
}

FLAGS_ESCRITA_OS_OPEN = {
    "O_WRONLY",
    "O_RDWR",
    "O_CREAT",
    "O_TRUNC",
    "O_APPEND",
}

PADROES_PROIBIDOS_PRODUCAO = (
    "/dev/port",
    "ec_sys",
    "/sys/kernel/debug/ec",
    "/etc/systemd/system",
    "/usr/local",
    "insmod",
    "modprobe",
    "rmmod",
    "dkms",
    "mokutil --disable",
    "pkexec",
    "sudo ",
    "systemctl enable",
    "systemctl start",
    "systemctl daemon-reload",
    "set-property",
    "setactiveprofile",
    "holdprofile",
)

CAMPOS_DMI_SENSIVEIS = (
    "product_serial",
    "board_serial",
    "chassis_serial",
    "product_uuid",
    "machine-id",
)

MODOS_ESCRITA = set("wax+")


def _arquivos_python_producao() -> list[Path]:
    arquivos: list[Path] = []
    for pasta in PASTAS_PRODUCAO_PY:
        raiz = RAIZ_REPO / pasta
        if not raiz.is_dir():
            continue
        for arquivo in sorted(raiz.rglob("*.py")):
            if arquivo.name.startswith("test_") or "__pycache__" in arquivo.parts:
                continue
            arquivos.append(arquivo)
    return arquivos


def _arquivos_scripts_empacotamento() -> list[Path]:
    arquivos: list[Path] = []
    for pasta in PASTAS_SCRIPTS:
        raiz = RAIZ_REPO / pasta
        if not raiz.is_dir():
            continue
        for arquivo in sorted(raiz.rglob("*")):
            if arquivo.is_file() and arquivo.suffix in (".sh", ".py", ".desktop", ".service", ""):
                arquivos.append(arquivo)
    return arquivos


def _extrair_constantes_string_executaveis(arvore: ast.AST) -> list[tuple[int, str]]:
    """Coleta strings literais no código executável, excluindo docstrings."""
    docstrings: set[int] = set()
    for no in ast.walk(arvore):
        if isinstance(no, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if (
                no.body
                and isinstance(no.body[0], ast.Expr)
                and isinstance(no.body[0].value, ast.Constant)
                and isinstance(no.body[0].value.value, str)
            ):
                docstrings.add(id(no.body[0].value))

    encontradas: list[tuple[int, str]] = []
    for no in ast.walk(arvore):
        if isinstance(no, ast.Constant) and isinstance(no.value, str) and id(no) not in docstrings:
            encontradas.append((getattr(no, "lineno", 0), no.value))
    return encontradas


def _modo_contem_escrita(node: ast.AST | None) -> bool:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return any(ch in node.value for ch in MODOS_ESCRITA)
    return False


def _auditar_ast_escrita(codigo: str, rotulo: str) -> list[str]:
    """Inspeciona AST Python procurando chamadas de escrita ou mutação proibidas."""
    violacoes: list[str] = []
    arvore = ast.parse(codigo, filename=rotulo)

    # Mapeia imports diretos de os/shutil para evitar bypass por alias
    imports_perigosos: dict[str, str] = {}
    for no in ast.walk(arvore):
        if isinstance(no, ast.ImportFrom) and no.module in ("os", "shutil"):
            for alias in no.names:
                if alias.name in CHAMADAS_ESCRITA_IMPORT_DIRETO or alias.name == "open":
                    nome_local = alias.asname or alias.name
                    imports_perigosos[nome_local] = f"{no.module}.{alias.name}"

    for no in ast.walk(arvore):
        if not isinstance(no, ast.Call):
            continue

        # 1. open(..., mode="w") ou chamada direta importada de os/shutil
        if isinstance(no.func, ast.Name):
            if no.func.id in imports_perigosos:
                alvo = imports_perigosos[no.func.id]
                if alvo == "os.open":
                    for sub in ast.walk(no):
                        if isinstance(sub, ast.Attribute) and sub.attr in FLAGS_ESCRITA_OS_OPEN:
                            violacoes.append(
                                f"{rotulo}:{no.lineno}: {alvo}() com flag de escrita {sub.attr}"
                            )
                else:
                    violacoes.append(f"{rotulo}:{no.lineno}: chamada proibida {alvo}()")
            elif no.func.id == "open":
                modo_arg = no.args[1] if len(no.args) >= 2 else None
                for kw in no.keywords:
                    if kw.arg == "mode":
                        modo_arg = kw.value
                if _modo_contem_escrita(modo_arg):
                    violacoes.append(f"{rotulo}:{no.lineno}: open() com modo de escrita")

        elif isinstance(no.func, ast.Attribute):
            attr = no.func.attr

            # 2. Path.open(mode="w") / io.open(path, mode="w")
            if attr == "open":
                e_io_open = (
                    isinstance(no.func.value, ast.Name) and no.func.value.id == "io"
                )
                if e_io_open:
                    modo_arg = no.args[1] if len(no.args) >= 2 else None
                else:
                    modo_arg = no.args[0] if len(no.args) >= 1 else None
                for kw in no.keywords:
                    if kw.arg == "mode":
                        modo_arg = kw.value
                if _modo_contem_escrita(modo_arg):
                    violacoes.append(f"{rotulo}:{no.lineno}: .open() com modo de escrita")

            # 3. Métodos de mutação de Path (distinguindo Path.replace(target) de str.replace(a, b))
            if attr in METODOS_ESCRITA_PATH:
                violacoes.append(f"{rotulo}:{no.lineno}: chamada proibida .{attr}()")
            elif attr == "replace":
                e_chamada_os = isinstance(no.func.value, ast.Name) and no.func.value.id == "os"
                if not e_chamada_os and len(no.args) == 1 and not no.keywords:
                    violacoes.append(f"{rotulo}:{no.lineno}: chamada proibida Path.replace()")

            # 4. Chamadas os.* / shutil.* de mutação
            if isinstance(no.func.value, ast.Name):
                par = (no.func.value.id, attr)
                if par in CHAMADAS_ESCRITA_OS_SHUTIL:
                    violacoes.append(f"{rotulo}:{no.lineno}: chamada proibida {par[0]}.{par[1]}()")
                if par == ("os", "open"):
                    for sub in ast.walk(no):
                        if isinstance(sub, ast.Attribute) and sub.attr in FLAGS_ESCRITA_OS_OPEN:
                            violacoes.append(
                                f"{rotulo}:{no.lineno}: os.open() com flag de escrita {sub.attr}"
                            )

            # 5. Subprocess com shell=True ou comandos de mutação
            if isinstance(no.func.value, ast.Name) and no.func.value.id == "subprocess":
                for kw in no.keywords:
                    if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                        violacoes.append(f"{rotulo}:{no.lineno}: subprocess com shell=True proibido")
                if no.args and isinstance(no.args[0], (ast.List, ast.Tuple)):
                    itens = [
                        elt.value
                        for elt in no.args[0].elts
                        if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
                    ]
                    if itens and itens[0] in SUBPROCESS_COMANDOS_MUTACAO:
                        violacoes.append(
                            f"{rotulo}:{no.lineno}: subprocess com comando privilegiado/mutação {itens[0]!r}"
                        )
                    if len(itens) >= 2 and itens[0] == "tuned-adm" and itens[1] == "profile":
                        violacoes.append(
                            f"{rotulo}:{no.lineno}: subprocess altera perfil TuneD (tuned-adm profile)"
                        )

    return violacoes


class TestePoliticaSomenteLeitura(unittest.TestCase):
    """Auditoria estática e dinâmica da política de somente leitura do Ciclo 1."""

    def test_existe_codigo_producao_para_auditar(self) -> None:
        arquivos = _arquivos_python_producao()
        nomes = {str(p.relative_to(RAIZ_REPO)) for p in arquivos}
        self.assertIn("nitrofin/contrato.py", nomes)
        self.assertIn("nitrofin/ficticio.py", nomes)
        self.assertIn("diagnostico/nitrofin.py", nomes)

    def test_auditor_ast_detecta_violacoes_reais_sem_falso_positivo_em_str_replace(self) -> None:
        amostra_segura = 'texto = "1.5".replace(".", ",")\n'
        self.assertEqual(_auditar_ast_escrita(amostra_segura, "seguro.py"), [])

        amostra_proibida = "\n".join(
            [
                'open("/sys/class/hwmon/hwmon0/pwm1", "w")',
                '(base / "pwm1").open("wb")',
                'Path("/sys/x").write_text("1")',
                'Path("a").replace(Path("b"))',
                'from os import unlink as apagar; apagar("x")',
                'subprocess.run(["tuned-adm", "profile", "performance"])',
            ]
        )
        achados = _auditar_ast_escrita(amostra_proibida, "proibido.py")
        self.assertEqual(len(achados), 6, msg=f"Esperado 6 violações, obtido: {achados}")

    def test_ast_sem_operacoes_de_escrita_em_codigo_producao(self) -> None:
        violacoes: list[str] = []
        for arquivo in _arquivos_python_producao():
            rel = str(arquivo.relative_to(RAIZ_REPO))
            violacoes.extend(_auditar_ast_escrita(arquivo.read_text(encoding="utf-8"), rel))

        self.assertEqual(violacoes, [], msg="Violações de somente leitura detectadas:\n" + "\n".join(violacoes))

    def test_ast_sem_ec_dkms_systemd_usr_local_ou_dmi_sensivel(self) -> None:
        violacoes: list[str] = []

        for arquivo in _arquivos_python_producao():
            rel = arquivo.relative_to(RAIZ_REPO)
            arvore = ast.parse(arquivo.read_text(encoding="utf-8"), filename=str(rel))

            for linha, texto in _extrair_constantes_string_executaveis(arvore):
                texto_lower = texto.lower()
                for padrao in PADROES_PROIBIDOS_PRODUCAO:
                    if padrao in texto_lower:
                        violacoes.append(f"{rel}:{linha}: referência proibida {padrao!r} em {texto!r}")
                for campo in CAMPOS_DMI_SENSIVEIS:
                    if campo in texto_lower:
                        violacoes.append(f"{rel}:{linha}: acesso a atributo DMI sensível {campo!r}")

        self.assertEqual(violacoes, [], msg="Referências proibidas no código de produção:\n" + "\n".join(violacoes))

    def test_linuwu_sense_apenas_deteccao_passiva_sem_carregamento(self) -> None:
        """Verifica que menções a linuwu_sense são apenas leitura passiva de sysfs."""
        violacoes: list[str] = []
        padrao_ativo = re.compile(r"\b(modprobe|insmod|dkms|install|clone)\b.*linuwu_sense", re.IGNORECASE)

        for arquivo in _arquivos_python_producao():
            rel = arquivo.relative_to(RAIZ_REPO)
            conteudo = arquivo.read_text(encoding="utf-8")
            for idx, linha in enumerate(conteudo.splitlines(), start=1):
                if padrao_ativo.search(linha):
                    violacoes.append(f"{rel}:{idx}: ativação/instalação proibida de linuwu_sense")

        self.assertEqual(violacoes, [], msg="\n".join(violacoes))

    def test_scripts_empacotamento_sem_usr_local_systemd_ou_elevacao(self) -> None:
        """Audita scripts/packaging assim que forem integrados (pronto para a 2ª rodada)."""
        padroes_proibidos_script = (
            "/usr/local",
            "/etc/systemd/system",
            "/dev/port",
            "ec_sys",
            "modprobe",
            "insmod",
            "dkms",
            "mokutil",
            "sudo ",
            "pkexec",
        )
        violacoes: list[str] = []
        for arquivo in _arquivos_scripts_empacotamento():
            rel = arquivo.relative_to(RAIZ_REPO)
            for idx, linha in enumerate(arquivo.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
                limpa = linha.strip()
                if not limpa or limpa.startswith("#"):
                    continue
                for padrao in padroes_proibidos_script:
                    if padrao in limpa:
                        violacoes.append(f"{rel}:{idx}: padrão proibido em script/empacotamento: {padrao!r}")
                if re.search(
                    r"(?:install|cp|mv|rm|mkdir|ln|tee|PREFIX=|DESTDIR=|>)\s*[^\n]*?/usr/(?:bin|lib|share)\b",
                    limpa,
                ):
                    violacoes.append(f"{rel}:{idx}: tentativa de gravação na árvore imutável /usr")

        self.assertEqual(violacoes, [], msg="\n".join(violacoes))

    @unittest.skipIf(os.geteuid() == 0, "Permissões somente leitura (0444/0555) são ignoradas por root.")
    def test_diagnostico_executa_sobre_sysfs_ficticio_somente_leitura_sem_alterar_arquivos(self) -> None:
        with ArvoreSysfsFicticia() as arvore:
            arvore.popular_acer_completo()
            arvore.tornar_arvore_somente_leitura()
            antes = arvore.inventario_arquivos()

            saida = diagnostico(arvore.raiz)
            depois = arvore.inventario_arquivos()

        self.assertEqual(antes, depois, msg="diagnostico() alterou arquivos ou metadados na árvore sysfs.")
        self.assertIn("Acer Nitro AN515-58", saida)
        self.assertIn("Nenhum ajuste foi aplicado.", saida)


if __name__ == "__main__":
    unittest.main()
