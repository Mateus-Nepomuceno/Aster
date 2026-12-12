# Validação Independente de Segurança e Qualidade — Ciclo 1

- **Versão / base avaliada (3ª checagem — assinatura final)**: `0.1.0-dev` (contrato `v1.0`, `develop@c7d252f`)
- **Branch de validação final**: `docs/validacao-ciclo-1-final`
- **Responsável pela validação independente**: Hugo (Qualidade e segurança térmica)
- **Ambiente alvo**: Acer Nitro AN515-58 • Bluefin LTS 10
- **Modo de operação no computador real**: estritamente somente leitura. Nenhum serviço foi instalado, nenhum perfil foi alterado, nenhuma ventoinha foi controlada e nenhum arquivo foi gravado fora do worktree ou de diretórios temporários limpos ao final dos testes.

---

## Parecer Final — Assinatura para `release/0.1.0` (Somente Leitura)

> **PARECER FINAL: APROVADO para o corte de `release/0.1.0` -> `main` (escopo Ciclo 1 — monitoramento somente leitura e empacotamento reversível em espaço de usuário).**
>
> **CONTROLES FÍSICOS / ESCRITA / SERVIÇO PRIVILEGIADO: PERMANECEM BLOQUEADOS para ciclos futuros**, sujeitos à autorização explícita de Mateus, revisão `security-audit` e evidência de recuperação automática segura (Seção 4.2).

### Fechamento dos bloqueios e observações da 2ª rodada (`4be6ff9..c7d252f`)
- **BLOQ-01 (`nitrofin/adaptador/sysfs.py`) — RESOLVIDO**: adicionado `RPM_MAX_PLAUSIVEL = 20_000`; rotações acima do teto são descartadas como `disponivel=False` sem disparar `ValueError`.
- **BLOQ-02 (`nitrofin/adaptador/sysfs.py`) — RESOLVIDO**: adicionados `_dentro_da_base()`, `_arquivo_regular_na_base()` e `_ler_bytes_limitados()` (`MAX_BYTES_LEITURA = 4096`, teto `64 KiB`, `stat.S_ISREG`) com propagação de `sys_root`; symlinks fora de `sys_root` são bloqueados e symlinks internos legítimos do `/sys` real continuam funcionando (confirmado na coleta real com `hwmon5`).
- **BLOQ-03 (`nitrofin/adaptador/sysfs.py`) — RESOLVIDO**: faixa `0.0 < temp_c < 150.0` validada após `round(valor_mc / 1000.0, 2)`, eliminando `ValueError` nas bordas `1..4 m°C` e `149995..149999 m°C`.
- **OBS-01 (`nitrofin/adaptador/tuned.py`) — RESOLVIDA**: `_gdbus_nome_ativo()` consulta `org.freedesktop.DBus.NameHasOwner` antes de chamar `Properties.GetAll`, evitando auto-ativação D-Bus de serviço parado.
- **OBS-02 (`scripts/instalar-usuario.sh`) — RESOLVIDA**: removida atribuição morta na linha 20 e substituído `sed` por substituição literal em Python; validado em prefixo descartável contendo `#` e espaço (`prefixo#com espaco`) com `--update` e `--uninstall` sem resíduos.

---

## 1. Separação rigorosa das evidências (3ª checagem — `develop@c7d252f`)

### 1.1 Observação real (somente leitura no AN515-58 / Bluefin LTS 10)
Verificações executadas diretamente no notebook real sem elevação de privilégios e sem escrita:
- **Sistema imutável e segurança de boot**: `/usr` e `/usr/local` sob montagem `overlay` com opção `ro,nodev,relatime,seclabel`; `mokutil --sb-state` retornou `SecureBoot enabled`; `uname -r` retornou `7.2.11-300.fc45.x86_64`.
- **Coleta real integrada em `develop@c7d252f` (`resolver_provedor(None)` -> `ProvedorAcerLinux` -> `construir_estado_painel`)**:
  - Provedor selecionado automaticamente: `ProvedorAcerLinux` (sem fallback), descobrindo `hwmon5` através dos symlinks internos reais do `/sys` após a adição de `_dentro_da_base`.
  - Contrato: `origem="real"`, `somente_leitura=True`, `controle_fisico_autorizado=False`.
  - Equipamento: `Acer Nitro AN515-58`, BIOS `V2.21`, kernel `7.2.11-300.fc45.x86_64`, `driver_acer_presente=True`, `secure_boot_ativo=True`.
  - Sensores: CPU `65,0 °C`, GPU `Indisponível` (`GPU suspensa (economia de energia)`, `dgpu_estado="suspended"`, nunca `0 °C`), Sistema `64,0 °C`.
  - Ventoinhas: CPU `3296 rpm` (`auto`), GPU `3750 rpm` (`auto`).
  - Perfis separados: térmico `acer-wmi` = `balanced` (`low-power`, `quiet`, `balanced`, `balanced-performance`, `performance`); energia do sistema `tuned-ppd` = `balanced` (`power-saver`, `balanced`, `performance`), `conflito_potencial=None`.
  - Bateria: presente, `88%`, `Carregando`, `energia_ac=True`, saúde `64,5%`, potência `25,01 W`, `limite_carga_suportado=False`.
  - Modelo de UI: `origem_texto="Leitura real"`, `controles_escrita_expostos=False`.
  - Privacidade: zero UUIDs, zero seriais e zero caminhos `/home/` ou `/var/home/` no snapshot serializado.
- **Instanciação GTK 4 / libadwaita em sessão Wayland (`TesteJanelaGtkAdwaita`)**: executada sem erros, validando carregamento de CSS e ausência de widgets de escrita em todos os cenários.
- **Nota**: leituras térmicas pontuais variam conforme a carga do equipamento e não constituem ensaio de estresse térmico.

### 1.2 Resultado simulado (suítes isoladas e ambiente descartável)
Execução completa em `develop@c7d252f` com **0 falhas e 0 skips**:
- `python3 -B -m unittest discover -s tests/seguranca -v`: **35/35 OK** (0 falhas, 0 skips), incluindo todos os 3 testes de regressão de `BLOQ-01`, `BLOQ-02` e `BLOQ-03` e a auditoria AST somente leitura.
- `python3 -B -m unittest discover -s tests -q`: **76/76 OK** (0 falhas, 0 skips).
- `python3 -B -m unittest discover -s diagnostico -v`: **3/3 OK** (0 falhas, 0 skips).
- **Empacotamento reversível descartável (`scripts/instalar-usuario.sh`)**:
  - Recusa `/`, `/usr`, `/usr/local`, `/etc` e execução como `root`.
  - `--dry-run` não cria arquivos.
  - `--prefix` (testado inclusive com `#` e espaço no nome: `prefixo#com espaco`), wrappers `bin/nitrofin --help` e `bin/nitrofin-diag`, `.desktop` validado, `--update` limpando arquivos obsoletos e `--uninstall` removendo 100% dos artefatos e caches com **zero resíduos** em prefixo e em `/tmp`.

### 1.3 Hipótese / não validado (limites transparentes do Ciclo 1)
- **GPU dedicada RTX 3050 ativa em hardware real**: todas as medições reais colhidas ocorreram com a dGPU em `suspended`; leitura real com a dGPU ativa continua **não validada** (comportamento validado em simulação).
- **Uso interativo prolongado na sessão GNOME, suspensão/retomada real e sobrevivência/remoção após atualização do Bluefin LTS**: pendentes de verificação observacional após aprovação de Mateus para testar/instalar em sua conta de usuário.
- **Qualquer controle manual, escrita em `/sys`, limite de carga, RGB ou serviço privilegiado**: fora do escopo do Ciclo 1 e **bloqueado** até autorização explícita de Mateus e comprovação de recuperação segura.

---

## 2. Matriz final de validação (Ciclo 1 — `develop@c7d252f`)

| Versão / Componente | Cenário | Esperado | Observado | Evidência | Risco | Status |
|---|---|---|---|---|---|---|
| `0.1.0-dev` • Host Bluefin LTS 10 | `/usr`, `/usr/local` e Secure Boot | `/usr` e `/usr/local` `ro`; Secure Boot ativo | Overlay `ro` em `/usr` e `/usr/local`; `SecureBoot enabled`; kernel `7.2.11-300.fc45.x86_64` | Observação real | Alto se violado | **Aprovado** |
| `0.1.0-dev` • `diagnostico/nitrofin.py` + `pyproject.toml` | `main()`, contenção de symlink, teto RPM `20000`, `EACCES`/`ENXIO`/privacidade | Degradar sem exceção, sem vazamento e com entry point válido | `3/3` em `diagnostico` + testes em `tests/seguranca/` passando | Resultado simulado + Observação real | Baixo | **Aprovado** |
| `0.1.0-dev` • `nitrofin/contrato.py` + `ficticio.py` | Imutabilidade, `__post_init__`, `capacidades()`, privacidade | Rejeitar valores inválidos e `controle_fisico_autorizado=True` em somente leitura | Todos os testes passando (`test_contrato.py` + `tests/seguranca/`) | Resultado simulado | Baixo | **Aprovado** |
| `0.1.0-dev` • `nitrofin/adaptador/sysfs.py` | **BLOQ-01/02/03**: RPM `> 20000`, symlinks externos + limite 4 KiB/64 KiB, bordas `1..4` e `149995..149999 m°C`, symlinks internos reais do `/sys` | Descartar leituras inválidas sem exceção; bloquear escape de `sys_root`; preservar leitura real | `35/35` em `tests/seguranca/` + `hwmon5` lido corretamente no `/sys` real | Resultado simulado + Observação real | Baixo | **Aprovado** |
| `0.1.0-dev` • `nitrofin/adaptador/tuned.py` | TuneD ausente/parado, conflito com Acer, allowlist somente leitura e `NameHasOwner` no `gdbus` | Separar TuneD de `acer-wmi` sem ativar serviços nem alterar perfis | `test_adaptador_tuned.py` + `tests/seguranca/` + leitura real de `tuned-ppd` aprovados | Resultado simulado + Observação real | Baixo | **Aprovado** |
| `0.1.0-dev` • `nitrofin/ui/` | Modelo e janela GTK 4 + libadwaita sem root/daemon | Zero controles de escrita, `Real` vs `Simulado`, sem `0 °C` na GPU suspensa | `test_ui_painel.py` (com `TesteJanelaGtkAdwaita`) + `tests/seguranca/` aprovados | Observação real + Resultado simulado | Baixo | **Aprovado** |
| `0.1.0-dev` • `scripts/instalar-usuario.sh` | `--dry-run`, bloqueio `/usr`+`/usr/local`, `--prefix` (inclusive `#`/espaço), `--update`, `--uninstall` | Rejeitar áreas imutáveis e remover 100% sem resíduos | `test_empacotamento.py` + `tests/seguranca/` + teste com `#` e espaço aprovados (0 resíduos) | Resultado simulado | Baixo | **Aprovado** |
| `0.1.0-dev` • Política AST somente leitura | Todo o código de produção (`nitrofin/`, `diagnostico/`, `scripts/`, `packaging/`) | Zero escrita em `/sys`, `/usr`, `/usr/local`, EC, DKMS, `systemd`, `SetActiveProfile` ou DMI sensível | 0 violações em toda a base integrada | Resultado simulado | Crítico se violado | **Aprovado** |

---

## 3. Histórico resumido das rodadas do Ciclo 1

1. **1ª rodada (`develop@8d17506`, branch `feature/validacao-seguranca-ciclo-1`)**: criada suíte independente em `tests/seguranca/` e registrados 5 achados (`diagnostico.nitrofin:main`, `ProvedorFicticio("sensores_ausentes").capacidades()`, teto de RPM, contenção de symlink/tamanho no diagnóstico e `__post_init__` no contrato) — todos corrigidos em `e77b086`.
2. **2ª rodada (`develop@4be6ff9`, branch `docs/validacao-ciclo-1-rodada-2`)**: validada a integração completa; emitidos 3 bloqueios objetivos em `nitrofin/adaptador/sysfs.py` (`BLOQ-01`, `BLOQ-02`, `BLOQ-03`) com testes de regressão automatizados e 2 observações (`OBS-01` em `tuned.py` e `OBS-02` em `instalar-usuario.sh`) — todos corrigidos em `41350d8` e `dcd2ea0` (integrados em `develop@c7d252f`).
3. **3ª checagem (`develop@c7d252f`, branch `docs/validacao-ciclo-1-final`)**: `76/76` em `tests/` (com `35/35` em `tests/seguranca/`), `3/3` em `diagnostico/`, 0 falhas, 0 skips, coleta real somente leitura íntegra no AN515-58 e empacotamento descartável limpo — **APROVADO para corte de `release/0.1.0` -> `main` (somente leitura)**.

---

## 4. Limites de liberação

### 4.1 Condição de uso na conta real de Mateus (`release/0.1.0`)
- O pacote `0.1.0` está liberado para corte em `release/0.1.0` -> `main` estritamente em **modo somente leitura**.
- A instalação efetiva em `~/.local` na conta real de Mateus deve ocorrer somente mediante aprovação explícita dele.

### 4.2 Bloqueio obrigatório de qualquer controle manual ou escrita física (Ciclos futuros)
Qualquer funcionalidade que altere ventoinhas, perfis térmicos/energia, limite de carga, iluminação RGB ou instale serviço privilegiado permanece **BLOQUEADA** até existirem simultaneamente:

1. **Autorização explícita de Mateus** definindo exatamente qual mudança física testar, o risco aceito, o critério de interrupção imediata e o procedimento de reversão.
2. **Revisão defensiva (`security-audit`)** da fronteira de privilégios e do serviço (área fora de `/usr` e `/usr/local`, ex.: `/opt`, princípio do menor privilégio, preservação de `acer_wmi` nativo e Secure Boot, proibição absoluta de acesso direto ao EC via `/dev/port` ou `ec_sys`).
3. **Evidência comprovada de recuperação segura ao controle automático do firmware** sob todos os cenários de falha:
   - encerramento abrupto ou falha do serviço privilegiado;
   - permissão negada ou falha parcial de escrita;
   - perda de dados térmicos / sensor ausente / amostra congelada;
   - suspensão e retomada do sistema;
   - atualização da imagem do Bluefin LTS.
4. **Comunicação explícita de falha de restauração** no aplicativo caso o retorno ao modo automático não possa ser confirmado.
5. **Medição real antes e depois com restauração confirmada** no AN515-58, **sem nunca provocar sobreaquecimento** para fins de teste.
