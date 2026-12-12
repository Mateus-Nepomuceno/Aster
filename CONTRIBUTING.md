# Diretrizes de Contribuição — Nitrofin

## Fluxo Git (Gitflow)
- `main`: versões estáveis e validadas para entrega.
- `develop`: branch de integração do ciclo atual.
- `feature/<nome>`: novas entregas, sempre abertas a partir de `develop` e integradas em `develop` via merge `--no-ff`.
- `release/<versao>`: estabilização antes de subir para `main` e sincronizar de volta com `develop`.
- `hotfix/<nome>`: correções urgentes a partir de `main`.

## Commits
- Use **Conventional Commits** em português:
  - `feat(escopo): descrição curta`
  - `fix(escopo): descrição curta`
  - `test(escopo): descrição curta`
  - `docs(escopo): descrição curta`
  - `chore(escopo): descrição curta`
  - `refactor(escopo): descrição curta`
- **Nunca** inclua `Co-Authored-By` ou qualquer coautoria do OpenBot.

## Limites técnicos e segurança (Acer Nitro AN515-58 • Bluefin LTS 10)
1. **Modo somente leitura por padrão**: não instalar serviços, não escrever em `/sys`, não alterar perfis térmicos ou de energia, não mudar rotação de ventoinhas e não carregar módulos sem autorização explícita prévia de Mateus.
2. **Preservar Secure Boot e `acer_wmi`**: nunca usar comandos diretos ao controlador embarcado (EC), nunca desativar proteções térmicas do firmware e nunca instalar drivers fora da árvore (como Linuwu-Sense) sem validação e decisão explícita.
3. **Sem gravação em `/usr/local` ou `/usr`**: manter o empacotamento reversível em área de usuário (`~/.local`) no Ciclo 1.
4. **Privacidade**: omitir números de série, UUIDs e identificadores pessoais em qualquer saída, log ou snapshot.
5. **Clareza de evidências**: separar sempre o que é leitura real, o que é simulação e o que é hipótese.

## Divisão de arquivos por papel (Ciclo 1)
- **Nina (Coordenação, contrato e empacotamento)**: `docs/`, `nitrofin/__init__.py`, `nitrofin/contrato.py`, `nitrofin/ficticio.py`, `packaging/`, `scripts/`, `pyproject.toml`, `README.md`, `CONTRIBUTING.md`.
- **Davi (Camada Linux e TuneD)**: `nitrofin/adaptador/` e `tests/test_adaptador_*.py`.
- **Elisa (Painel GNOME GTK 4 + libadwaita em pt-BR)**: `nitrofin/ui/` e `tests/test_ui_*.py`.
- **Hugo (Testes independentes de falhas, permissões e reversão)**: `tests/seguranca/` e `docs/validacao-ciclo-1.md`.
