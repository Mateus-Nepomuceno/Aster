"""Auditoria estática e comportamental da política de escrita segregada (Ciclos 1 e 2).

Garante, por inspeção AST e execução isolada sobre árvore somente leitura, que:
- Todos os módulos de diagnóstico, leitura, contrato, fixtures e UI permanecem
  100% somente leitura (`diagnostico/`, `aster/adaptador/`, `aster/ui/`,
  `aster/contrato.py`, `aster/ficticio.py`, `aster/controle_contrato.py`,
  `aster/controle_ficticio.py`, `aster/controle/curva.py`,
  `aster/controle/cliente.py`);
- Escritas em sysfs ficam restritas aos módulos dedicados `aster/controle/hw_pwm.py`
  e `aster/controle/perfil_termico.py`; este último só altera o perfil acer-wmi
  anunciado pelo kernel, com testes para caminhos inválidos e symlinks. O daemon
  gerencia apenas o ciclo de vida do socket Unix, sem escrever em `/sys`;
- Todo o repositório proíbe acesso direto ao controlador embarcado (`/dev/port`,
  `ec_sys`, `/sys/kernel/debug/ec`), carregamento de `linuwu_sense`, alteração de
  Secure Boot, gravação em `/usr` ou `/usr/local`, leitura de DMI sensível
  (serial/UUID/machine-id) e permissões world-writable (`0666`/`0777`/`o+w`).
"""

from __future__ import annotations

import ast
import os
from pathlib import Path
import re
import unittest

from diagnostico.aster import diagnostico
from tests.seguranca.fixtures_sysfs import ArvoreSysfsFicticia

RAIZ_REPO = Path(__file__).resolve().parents[2]
PASTAS_PRODUCAO_PY = ("aster", "diagnostico")
PASTAS_SCRIPTS = ("scripts", "packaging")

# Módulos Python dedicados autorizados a escrever em sysfs, com destinos delimitados.
MODULOS_PY_ESCRITA_SYSFS_PERMITIDOS = frozenset({
    "aster/controle/hw_pwm.py",
    "aster/controle/perfil_termico.py",
})

# Módulo daemon autorizado apenas a gerenciar ciclo de vida de socket (mkdir/unlink/chmod restrito),
# nunca a gravar arquivos de dados ou escrever diretamente em /sys.
MODULOS_PY_GERENCIA_SOCKET_PERMITIDOS = frozenset({"aster/controle/daemon.py"})

METODOS_ESCRITA_DADOS_PATH = {
    "write_text",
    "write_bytes",
    "touch",
    "rename",
    "symlink_to",
    "hardlink_to",
}

METODOS_GERENCIA_DIR_SOCKET_PATH = {
    "mkdir",
    "unlink",
    "rmdir",
    "chmod",
}

METODOS_ESCRITA_PATH = METODOS_ESCRITA_DADOS_PATH | METODOS_GERENCIA_DIR_SOCKET_PATH

CHAMADAS_ESCRITA_DADOS_OS_SHUTIL = {
    ("os", "write"),
    ("os", "chown"),
    ("os", "remove"),
    ("os", "rename"),
    ("os", "replace"),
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

CHAMADAS_GERENCIA_SOCKET_OS = {
    ("os", "chmod"),
    ("os", "unlink"),
    ("os", "mkdir"),
    ("os", "makedirs"),
    ("os", "rmdir"),
}

CHAMADAS_ESCRITA_OS_SHUTIL = CHAMADAS_ESCRITA_DADOS_OS_SHUTIL | CHAMADAS_GERENCIA_SOCKET_OS

CHAMADAS_ESCRITA_IMPORT_DIRETO = {nome for _, nome in CHAMADAS_ESCRITA_OS_SHUTIL}
CHAMADAS_GERENCIA_SOCKET_IMPORT_DIRETO = {nome for _, nome in CHAMADAS_GERENCIA_SOCKET_OS}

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

# Padrões de permissão world-writable proibidos em scripts e arquivos de empacotamento.
REGEX_WORLD_WRITABLE_SCRIPT = re.compile(
    r"(?:chmod\s+(?:-[A-Za-z]+\s+)*(?:0?[0-7]{2}[2367]\b|(?:[ao]+)?\+[^\s]*w)|\b0?(?:666|777)\b)",
    re.IGNORECASE,
)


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
            if arquivo.is_file() and arquivo.suffix in (
                ".sh",
                ".py",
                ".desktop",
                ".service",
                ".in",
                "",
            ):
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


def _inteiro_e_world_writable(node: ast.AST | None) -> bool:
    """Detecta literais de permissão POSIX com bit de escrita para outros (0o002)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
        return bool(node.value & 0o002)
    return False


def _auditar_ast_permissoes_world_writable(codigo: str, rotulo: str) -> list[str]:
    """Detecta qualquer uso de 0666/0777 ou bit world-writable (S_IWOTH) em Python."""
    violacoes: list[str] = []
    arvore = ast.parse(codigo, filename=rotulo)

    for no in ast.walk(arvore):
        if isinstance(no, ast.Attribute) and no.attr == "S_IWOTH":
            violacoes.append(f"{rotulo}:{no.lineno}: uso proibido de S_IWOTH (world-writable)")

        if not isinstance(no, ast.Call):
            continue

        nome_chamada: str | None = None
        if isinstance(no.func, ast.Attribute):
            nome_chamada = no.func.attr
        elif isinstance(no.func, ast.Name):
            nome_chamada = no.func.id

        if nome_chamada in ("chmod", "mkdir", "makedirs", "umask"):
            for arg in no.args:
                if _inteiro_e_world_writable(arg) and nome_chamada != "umask":
                    violacoes.append(
                        f"{rotulo}:{no.lineno}: {nome_chamada}() com permissão world-writable ({oct(arg.value)})"
                    )
            for kw in no.keywords:
                if kw.arg == "mode" and _inteiro_e_world_writable(kw.value):
                    violacoes.append(
                        f"{rotulo}:{no.lineno}: {nome_chamada}(mode=...) world-writable ({oct(kw.value.value)})"
                    )

    return violacoes


def _auditar_ast_escrita(
    codigo: str,
    rotulo: str,
    *,
    permitir_gerencia_socket: bool = False,
) -> list[str]:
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
                elif not (
                    permitir_gerencia_socket
                    and alvo.startswith("os.")
                    and alvo.split(".", 1)[1] in CHAMADAS_GERENCIA_SOCKET_IMPORT_DIRETO
                ):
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
            metodos_bloqueados = (
                METODOS_ESCRITA_DADOS_PATH
                if permitir_gerencia_socket
                else METODOS_ESCRITA_PATH
            )
            if attr in metodos_bloqueados:
                violacoes.append(f"{rotulo}:{no.lineno}: chamada proibida .{attr}()")
            elif attr == "replace":
                e_chamada_os = isinstance(no.func.value, ast.Name) and no.func.value.id == "os"
                if not e_chamada_os and len(no.args) == 1 and not no.keywords:
                    violacoes.append(f"{rotulo}:{no.lineno}: chamada proibida Path.replace()")

            # 4. Chamadas os.* / shutil.* de mutação
            if isinstance(no.func.value, ast.Name):
                par = (no.func.value.id, attr)
                chamadas_bloqueadas = (
                    CHAMADAS_ESCRITA_DADOS_OS_SHUTIL
                    if permitir_gerencia_socket
                    else CHAMADAS_ESCRITA_OS_SHUTIL
                )
                if par in chamadas_bloqueadas:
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
    """Auditoria estática e dinâmica da política de escrita segregada (Ciclos 1 e 2)."""

    def test_existe_codigo_producao_para_auditar(self) -> None:
        arquivos = _arquivos_python_producao()
        nomes = {str(p.relative_to(RAIZ_REPO)) for p in arquivos}
        for obrigatorio in (
            "aster/contrato.py",
            "aster/ficticio.py",
            "aster/controle_contrato.py",
            "aster/controle_ficticio.py",
            "diagnostico/aster.py",
        ):
            self.assertIn(obrigatorio, nomes)

    def test_auditor_ast_detecta_violacoes_reais_e_world_writable(self) -> None:
        amostra_segura = 'texto = "1.5".replace(".", ",")\nos.chmod("/tmp/s", 0o660)\n'
        self.assertEqual(
            _auditar_ast_escrita(amostra_segura, "daemon.py", permitir_gerencia_socket=True),
            [],
        )
        self.assertEqual(_auditar_ast_permissoes_world_writable(amostra_segura, "daemon.py"), [])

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

        amostra_world = "\n".join(
            [
                'os.chmod("/run/aster/asterd.sock", 0o666)',
                'Path("/run/aster").mkdir(mode=0o777)',
                "flag = stat.S_IWOTH",
            ]
        )
        achados_world = _auditar_ast_permissoes_world_writable(amostra_world, "world.py")
        self.assertEqual(len(achados_world), 3, msg=f"Esperado 3 violações world-writable: {achados_world}")

        for linha_ok in ("chmod 0755 /opt/aster", "chmod 0660 /run/aster/s", "chmod u+w arquivo"):
            self.assertIsNone(REGEX_WORLD_WRITABLE_SCRIPT.search(linha_ok))
        for linha_ruim in ("chmod 0666 /run/aster/s", "chmod 777 /opt/x", "chmod o+w arq", "SocketMode=0666"):
            self.assertIsNotNone(REGEX_WORLD_WRITABLE_SCRIPT.search(linha_ruim))

    def test_ast_escrita_segregada_em_modulos_sysfs_dedicados(self) -> None:
        """Proíbe escrita fora dos módulos sysfs dedicados e das rotinas de socket."""
        violacoes: list[str] = []
        for arquivo in _arquivos_python_producao():
            rel = str(arquivo.relative_to(RAIZ_REPO))
            if rel in MODULOS_PY_ESCRITA_SYSFS_PERMITIDOS:
                arvore = ast.parse(arquivo.read_text(encoding="utf-8"), filename=rel)
                for no in ast.walk(arvore):
                    if isinstance(no, ast.Call) and isinstance(no.func, ast.Attribute):
                        if isinstance(no.func.value, ast.Name) and no.func.value.id == "subprocess":
                            violacoes.append(f"{rel}:{no.lineno}: módulo sysfs não deve executar subprocess")
                if rel == "aster/controle/perfil_termico.py":
                    chamadas = [
                        no for no in ast.walk(arvore)
                        if isinstance(no, ast.Call)
                        and isinstance(no.func, ast.Attribute)
                        and isinstance(no.func.value, ast.Name)
                        and no.func.value.id == "os"
                    ]
                    escritas = [no for no in chamadas if no.func.attr == "write"]
                    aberturas = [no for no in chamadas if no.func.attr == "open"]
                    if len(escritas) != 1 or len(aberturas) != 1:
                        violacoes.append(
                            f"{rel}: esperado exatamente um os.open e um os.write confinados ao perfil"
                        )
                    else:
                        escrita, abertura = escritas[0], aberturas[0]
                        if (
                            not escrita.args or not isinstance(escrita.args[0], ast.Name)
                            or escrita.args[0].id != "fd"
                        ):
                            violacoes.append(f"{rel}:{escrita.lineno}: os.write deve usar somente o fd validado")
                        if (
                            len(abertura.args) < 2
                            or not isinstance(abertura.args[0], ast.Name)
                            or abertura.args[0].id != "caminho"
                            or not isinstance(abertura.args[1], ast.Name)
                            or abertura.args[1].id != "flags"
                        ):
                            violacoes.append(f"{rel}:{abertura.lineno}: os.open deve usar caminho e flags validados")
                    for achado in _auditar_ast_escrita(arquivo.read_text(encoding="utf-8"), rel):
                        if not (
                            achado.endswith(": chamada proibida os.write()")
                            or ": os.open() com flag de escrita O_WRONLY" in achado
                        ):
                            violacoes.append(achado)
                continue

            permitir_socket = rel in MODULOS_PY_GERENCIA_SOCKET_PERMITIDOS
            violacoes.extend(
                _auditar_ast_escrita(
                    arquivo.read_text(encoding="utf-8"),
                    rel,
                    permitir_gerencia_socket=permitir_socket,
                )
            )

        self.assertEqual(
            violacoes,
            [],
            msg="Violações da política de escrita segregada detectadas:\n" + "\n".join(violacoes),
        )

    def test_ast_sem_permissoes_world_writable_em_codigo_producao(self) -> None:
        violacoes: list[str] = []
        for arquivo in _arquivos_python_producao():
            rel = str(arquivo.relative_to(RAIZ_REPO))
            violacoes.extend(
                _auditar_ast_permissoes_world_writable(arquivo.read_text(encoding="utf-8"), rel)
            )
        self.assertEqual(
            violacoes,
            [],
            msg="Permissões world-writable (0666/0777/S_IWOTH) proibidas:\n" + "\n".join(violacoes),
        )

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

    def test_scripts_empacotamento_sem_usr_local_ec_dkms_ou_world_writable(self) -> None:
        """Audita scripts/packaging segregando instalador de usuário e instalador de serviço."""
        padroes_proibidos_globais = (
            "/usr/local",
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
            rel = str(arquivo.relative_to(RAIZ_REPO))
            e_artefato_servico = rel in (
                "scripts/instalar-servico.sh",
                "packaging/asterd.service.in",
            )
            for idx, linha in enumerate(
                arquivo.read_text(encoding="utf-8", errors="replace").splitlines(),
                start=1,
            ):
                limpa = linha.strip()
                if not limpa or limpa.startswith("#"):
                    continue
                for padrao in padroes_proibidos_globais:
                    if padrao in limpa:
                        violacoes.append(f"{rel}:{idx}: padrão proibido em script/empacotamento: {padrao!r}")
                if not e_artefato_servico and "/etc/systemd/system" in limpa:
                    violacoes.append(
                        f"{rel}:{idx}: empacotamento de usuário não pode referenciar /etc/systemd/system"
                    )
                if re.search(
                    r"(?:install|cp|mv|rm|mkdir|ln|tee|PREFIX=|DESTDIR=|>)\s*[^\n]*?/usr/(?:bin|lib|share)\b",
                    limpa,
                ):
                    violacoes.append(f"{rel}:{idx}: tentativa de gravação na árvore imutável /usr")
                if REGEX_WORLD_WRITABLE_SCRIPT.search(limpa):
                    violacoes.append(f"{rel}:{idx}: permissão world-writable proibida em script/empacotamento")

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
