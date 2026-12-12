# Validação Independente de Segurança e Qualidade — Ciclo 1

- **Versão / base avaliada (2ª rodada — pré-release)**: `0.1.0-dev` (contrato `v1.0`, `develop@4be6ff9`)
- **Branch de validação**: `docs/validacao-ciclo-1-rodada-2`
- **Responsável pela validação independente**: Hugo (Qualidade e segurança térmica)
- **Ambiente alvo**: Acer Nitro AN515-58 • Bluefin LTS 10
- **Modo de operação no computador real**: estritamente somente leitura. Nenhum serviço foi instalado, nenhum perfil foi alterado, nenhuma ventoinha foi controlada e nenhum arquivo foi gravado fora do worktree ou de diretórios temporários limpos ao final dos testes.

---

## Parecer Executivo — 2ª Rodada (Pré-release Ciclo 1 somente leitura)

> **PARECER: BLOQUEADO para o corte de `release/0.1.0` -> `main` até a correção de 3 defeitos objetivos em `nitrofin/adaptador/sysfs.py` (Dono: Davi).**

- **Já aprovado na 2ª rodada**:
  - Todas as **5 correções da 1ª rodada** (`e77b086`): `diagnostico.nitrofin:main`, coerência de `ProvedorFicticio("sensores_ausentes").capacidades()`, teto de RPM (`20000`) + contenção de symlink/tamanho em `diagnostico/nitrofin.py`, invariantes `__post_init__` em `nitrofin/contrato.py` e limpeza de caches no `--uninstall`.
  - **Painel GNOME GTK 4 + libadwaita (`nitrofin/ui/`, Elisa)**: instanciado sem privilégios/daemon, zero controles de escrita expostos, `set_use_markup(False)`, separação visual clara `Leitura real` vs `Dados simulados` e `Somente leitura`, sem `0 °C` para GPU suspensa.
  - **Empacotamento reversível em usuário (`scripts/instalar-usuario.sh`, Nina)**: recusa `/`, `/usr`, `/usr/local`, `/etc` e `root`; `--dry-run`, `--prefix`, wrappers `bin/nitrofin` e `bin/nitrofin-diag`, `--update` (limpando arquivos obsoletos) e `--uninstall` passam em prefixo descartável com **zero resíduos** e sem tocar em `/usr`, `/usr/local` ou `$HOME` real.
  - **Auditoria AST somente leitura (`tests/seguranca/test_politica_somente_leitura.py`)**: 100% limpa em todo o código de produção (incluindo `nitrofin/adaptador/`, `nitrofin/ui/` e `scripts/`), sem escrita em `/sys`, EC, DKMS, `systemd`, `SetActiveProfile` ou campos DMI sensíveis.
  - **Leitura real integrada (`resolver_provedor(None)` -> `ProvedorAcerLinux` -> `construir_estado_painel`)**: coletou dados reais do AN515-58 separando `acer-wmi` de `tuned-ppd`, mantendo `somente_leitura=True` e zero seriais/UUIDs.
- **Motivo objetivo do bloqueio (3 regressões reproduzidas em `tests/seguranca/`)**:
  1. `nitrofin/adaptador/sysfs.py:463-485` — ausência de teto superior plausível de RPM (`<= 20000`) causa **`ValueError` não tratado** em `LeituraVentoinha.__post_init__` (`nitrofin/contrato.py:107`), derrubando toda a coleta do `ProvedorAcerLinux`.
  2. `nitrofin/adaptador/sysfs.py:96-124,185-186` — ausência de contenção de symlinks dentro de `sys_root` e de limite de bytes na leitura; symlink em `product_name` ou `profile` apontando para arquivo externo **vazou conteúdo fora de `sys_root`** para o `SnapshotSistema`.
  3. `nitrofin/adaptador/sysfs.py:266-271` — arredondamento `round(valor_mc / 1000.0, 2)` converte `1..4 m°C` em `0.0 °C` e `149995..149999 m°C` em `150.0 °C`, que passam pelo filtro `0 < valor_mc < 150_000` mas disparam **`ValueError` não tratado** em `LeituraSensor.__post_init__` (`nitrofin/contrato.py:90`).

Assim que Davi corrigir esses 3 pontos em `nitrofin/adaptador/sysfs.py` e `python3 -B -m unittest discover -s tests -v` (incluindo os 35 testes de `tests/seguranca/`) passar com **0 falhas e 0 skips**, o Ciclo 1 (monitoramento somente leitura) estará pronto para liberação em `release/0.1.0`. Qualquer controle manual / escrita física continua bloqueado para ciclos futuros.

---

## 1. Separação rigorosa das evidências (atualizada na 2ª rodada)

### 1.1 Observação real (somente leitura no AN515-58 / Bluefin LTS 10)
Verificações executadas diretamente no notebook real sem elevação de privilégios e sem escrita:
- **Sistema imutável**: `findmnt -T /usr` e `findmnt -T /usr/local` confirmaram ambos sob montagem `overlay` com opção `ro,nodev,relatime,seclabel`.
- **Segurança de boot e kernel**: `mokutil --sb-state` retornou `SecureBoot enabled`; `uname -r` retornou `7.2.11-300.fc45.x86_64`.
- **Coleta real integrada (`resolver_provedor(None)` -> `ProvedorAcerLinux` -> `construir_estado_painel`) em `develop@4be6ff9`**:
  - Provedor selecionado automaticamente: `ProvedorAcerLinux` (sem fallback para simulado).
  - Contrato: `origem="real"`, `somente_leitura=True`, `controle_fisico_autorizado=False`.
  - Equipamento: `Acer Nitro AN515-58`, BIOS `V2.21`, kernel `7.2.11-300.fc45.x86_64`, `driver_acer_presente=True`, `secure_boot_ativo=True`.
  - Sensores: CPU `80,0 °C`, GPU `Indisponível` (`GPU suspensa (economia de energia)`, `dgpu_estado="suspended"`, nunca `0 °C`), Sistema `64,0 °C`.
  - Ventoinhas: CPU `3225 rpm` (`auto`), GPU `3614 rpm` (`auto`).
  - Perfis separados: térmico `acer-wmi` = `balanced` (`low-power`, `quiet`, `balanced`, `balanced-performance`, `performance`); energia do sistema `tuned-ppd` = `balanced` (`power-saver`, `balanced`, `performance`), `conflito_potencial=None`.
  - Bateria: presente, `79%`, `Carregando`, `energia_ac=True`, saúde `64,5%`, potência `40,97 W`, `limite_carga_suportado=False`.
  - Modelo de UI: `origem_texto="Leitura real"`, `controles_escrita_expostos=False`.
  - Privacidade: zero UUIDs, zero seriais e zero caminhos `/home/` ou `/var/home/` no snapshot serializado.
- **Execução de `TesteJanelaGtkAdwaita` sobre sessão Wayland real (`WAYLAND_DISPLAY=wayland-0`)**: instanciou `JanelaNitrofin` (sem chamar `present()` sobre a tela do usuário), validou carregamento de CSS e ausência de widgets de escrita em todos os cenários simulados.
- **Nota**: leituras térmicas pontuais oscilam com a carga (amostra da 1ª rodada registrou CPU `65 °C` / `3260 rpm` e Sistema `63 °C`) e não caracterizam diagnóstico térmico prolongado.

### 1.2 Resultado simulado (suítes isoladas e ambiente descartável)
- **Suíte base de `develop@4be6ff9`**: `python3 -B -m unittest discover -s tests -q` passou `65/65` (0 skips) e `diagnostico` passou `3/3`.
- **Suíte independente ampliada (`python3 -B -m unittest discover -s tests/seguranca -v`, 35 testes, 0 skips)**:
  - **32 testes aprovados**, cobrindo:
    - `diagnostico/nitrofin.py`: índices dinâmicos, ausência total, GPU suspensa + `0 rpm`, `EACCES`/`ENXIO`/`EIO`, UTF-8 inválido, leitura parcial, bateria `scope=Device`, perfis inconsistentes, bloqueio de symlink externo em campos textuais, descarte de RPM `> 20000`, `main()` exportado e execução sobre `sysfs` `0444/0555` sem mutação.
    - `nitrofin/contrato.py` e `nitrofin/ficticio.py`: imutabilidade (`FrozenInstanceError`), coerência de `capacidades()` em `sensores_ausentes`, validação `__post_init__` para temperatura/RPM/somente leitura e privacidade em todos os cenários.
    - `nitrofin/adaptador/`: descoberta dinâmica (`hwmon19`, `platform-profile-6`), execução sobre `sysfs` `0444/0555` sem mutação, GPU suspensa sem `0 °C`, `0 rpm` válido, separação e conflito `acer-wmi` vs `tuned-ppd`, tolerância a TuneD ausente + `EACCES`, e ausência de seriais/UUIDs.
    - `nitrofin/ui/`: `construir_estado_painel` integrado ao `ProvedorAcerLinux` simulado, `controles_escrita_expostos=False`, sem `0 °C` na GPU suspensa.
    - `scripts/instalar-usuario.sh`: bloqueio de `/usr`, `/usr/local`, `/etc`, `/`; `--dry-run` sem escrita; `--prefix` criando artefatos e wrappers (`bin/nitrofin --help` e `bin/nitrofin-diag` validados); `--update` limpando arquivo obsoleto em `lib/nitrofin`; `--uninstall` removendo 100% dos arquivos e diretórios residuais.
    - Política somente leitura (AST + scripts): zero chamadas de escrita, EC, DKMS, `systemd`, `SetActiveProfile`, `HoldProfile`, `set-property` ou leitura de atributos DMI sensíveis.
  - **3 testes de regressão bloqueantes falhando propositalmente contra `develop@4be6ff9`** (evidência executável dos bloqueios #1, #2 e #3 em `nitrofin/adaptador/sysfs.py`):
    - `test_adaptador_descarta_rpm_acima_do_teto_sem_explodir_contrato` (`ERROR: ValueError`)
    - `test_adaptador_contem_symlinks_fora_de_sys_root_e_nao_vaza_arquivo_externo` (`FAIL: vazamento de MARCADOR_FORA_SYSFS`)
    - `test_adaptador_descarta_bordas_de_arredondamento_temperatura_sem_explodir_contrato` (`ERROR: ValueError` em `1, 4, 149995, 149999 m°C`)

### 1.3 Hipótese / não validado
- **GPU dedicada RTX 3050 ativa em hardware real**: todas as medições reais colhidas até o momento ocorreram com a dGPU em `suspended`; leitura real com a dGPU ativa continua **não validada**.
- **Uso interativo contínuo na sessão GNOME, suspensão/retomada real e atualização do Bluefin LTS**: a janela foi instanciada em testes automatizados GTK 4, mas a inspeção visual interativa por Mateus, a retomada real após suspensão e a persistência/remoção após atualização de imagem continuam **não validadas**.
- **Qualquer controle manual, escrita em `/sys`, limite de carga, RGB ou serviço privilegiado**: fora do escopo do Ciclo 1 e **bloqueado** até autorização explícita de Mateus e evidência completa de recuperação segura.

---

## 2. Matriz independente de validação (2ª rodada — `develop@4be6ff9`)

| Versão / Componente | Cenário | Esperado | Observado | Evidência | Risco | Status / Dono |
|---|---|---|---|---|---|---|
| `0.1.0-dev` • Host Bluefin LTS 10 | `/usr`, `/usr/local` e Secure Boot | `/usr` e `/usr/local` `ro`; Secure Boot ativo | Overlay `ro` em `/usr` e `/usr/local`; `SecureBoot enabled`; kernel `7.2.11-300.fc45.x86_64` | Observação real | Alto se violado | **Aprovado** (base validada) |
| `0.1.0-dev` • `diagnostico/nitrofin.py` + `pyproject.toml` | Correções da 1ª rodada (`main()`, symlink externo, teto RPM `20000`) | Entry point funcional; symlink bloqueado; RPM `25000` -> `indisponível` | Todos confirmados por teste independente | Resultado simulado | Baixo | **Aprovado** (**Nina**) |
| `0.1.0-dev` • `nitrofin/contrato.py` + `ficticio.py` | Invariantes `__post_init__`, imutabilidade e `capacidades()` | Rejeitar valores fora de faixa e `controle_fisico_autorizado=True` em somente leitura; `sensores_ausentes` coerente | Todos confirmados por teste independente | Resultado simulado | Baixo | **Aprovado** (**Nina**) |
| `0.1.0-dev` • `ProvedorAcerLinux` + `LeitorTuneD` | Coleta real integrada no AN515-58 | Ler Acer + `tuned-ppd` sem `powerprofilesctl`, sem escrita e sem serial/UUID | CPU `80 °C`, GPU suspensa (`indisponível`), Sistema `64 °C`, fans `3225`/`3614 rpm`, `acer-wmi` e `tuned-ppd` separados, zero UUID/serial | Observação real | Baixo | **Aprovado** (**Davi**) |
| `0.1.0-dev` • `nitrofin/adaptador/sysfs.py` | **RPM acima do teto plausível (`> 20000`)** | Descartar canal como `disponivel=False`, `rpm=None` | **`ValueError` não tratado** em `LeituraVentoinha.__post_init__` derruba a coleta | Resultado simulado | **Alto (crash em leitura corrompida)** | **BLOQUEADO** (**Davi**) |
| `0.1.0-dev` • `nitrofin/adaptador/sysfs.py` | **Symlink fora de `sys_root` e tamanho máximo** | Rejeitar caminho fora de `sys_root` e limitar bytes lidos | **`SEGREDO-FORA-DO-SYSFS-001` vazou** em `equipamento.modelo` e `perfil_termico.ativo` | Resultado simulado | **Médio (travessia em `sys_root` customizável)** | **BLOQUEADO** (**Davi**) |
| `0.1.0-dev` • `nitrofin/adaptador/sysfs.py` | **Bordas de arredondamento térmico (`1..4` e `149995..149999 m°C`)** | Descartar canal sem lançar exceção | **`ValueError` não tratado** em `LeituraSensor.__post_init__` (`0.0 °C` e `150.0 °C`) | Resultado simulado | **Alto (crash por incoerência de faixa)** | **BLOQUEADO** (**Davi**) |
| `0.1.0-dev` • `nitrofin/adaptador/tuned.py` | TuneD ausente/parado, conflito com Acer e allowlist | Degradar sem quebrar sensores Acer; jamais alterar perfil | Passou nos testes simulados e AST; observação menor sobre fallback `gdbus` sem `no-auto-start` | Resultado simulado | Baixo | **Aprovado com ressalva menor** (**Davi**) |
| `0.1.0-dev` • `nitrofin/ui/` | Modelo e janela GTK 4 + libadwaita em Wayland | Sem root/daemon, sem controles de escrita, sem `0 °C`, `Real` vs `Simulado` claros | Passou em `test_ui_painel.py` (incluindo `TesteJanelaGtkAdwaita`) e `tests/seguranca/` | Observação real + Resultado simulado | Baixo | **Aprovado** (**Elisa**) |
| `0.1.0-dev` • `scripts/instalar-usuario.sh` | `--dry-run`, bloqueio `/usr`+`/usr/local`, `--prefix`, `--update`, wrappers e `--uninstall` | Rejeitar caminhos de sistema; instalar só no prefixo; remover 100% sem resíduos | Passou em `test_empacotamento.py`, `tests/seguranca/` e validação manual descartável (0 resíduos) | Resultado simulado | Baixo | **Aprovado com ressalva menor** (**Nina**) |
| `0.1.0-dev` • Política AST somente leitura | Todo código de produção (`nitrofin/`, `diagnostico/`, `scripts/`, `packaging/`) | Zero escrita, EC, DKMS, `systemd`, `SetActiveProfile` ou DMI sensível | 0 violações em toda a base integrada | Resultado simulado | Crítico se violado | **Aprovado** (**Todos**) |

---

## 3. Detalhamento dos achados da 2ª rodada (`develop@4be6ff9`)

### 3.1 Bloqueantes para `release/0.1.0` (Dono: Davi)

1. **BLOQ-01 — Crash por RPM > 20000 em `nitrofin/adaptador/sysfs.py:463-485`**
   - **Causa**: `ler_ventoinhas()` valida apenas `rpm < 0`, mas `nitrofin/contrato.py:106` exige `0 <= rpm <= 20000`. Qualquer leitura corrompida `> 20000` lança `ValueError` não tratado e interrompe `ProvedorAcerLinux.coletar_snapshot()`.
   - **Reprodução**: `tests/seguranca/test_seguranca_contrato_e_diagnostico.py::TesteIntegracaoSegundaRodada::test_adaptador_descarta_rpm_acima_do_teto_sem_explodir_contrato`.
   - **Menor correção**: definir `RPM_MAX_PLAUSIVEL = 20_000` em `nitrofin/adaptador/sysfs.py` e tratar `rpm > RPM_MAX_PLAUSIVEL` retornando `LeituraVentoinha(..., rpm=None, disponivel=False, motivo_indisponivel="RPM acima da faixa plausível descartado")`.

2. **BLOQ-02 — Ausência de contenção de symlinks fora de `sys_root` e teto de leitura em `nitrofin/adaptador/sysfs.py:96-124` e `185-186`**
   - **Causa**: `ler_arquivo_sysfs()` e `detectar_secure_boot()` não verificam se `os.path.realpath(caminho)` permanece dentro de `os.path.realpath(sys_root)` nem limitam o tamanho lido. Symlinks apontando para fora de `sys_root` em campos textuais (`product_name`, `profile`) expõem arquivos arbitrários no `SnapshotSistema`.
   - **Reprodução**: `tests/seguranca/test_seguranca_contrato_e_diagnostico.py::TesteIntegracaoSegundaRodada::test_adaptador_contem_symlinks_fora_de_sys_root_e_nao_vaza_arquivo_externo`.
   - **Menor correção**: adotar `_dentro_da_base(caminho, sys_root)` (espelhando `diagnostico/nitrofin.py:39-45`), propagar `sys_root` nas leituras e checagens de arquivo (`ler_arquivo_sysfs`, `detectar_secure_boot`, `_detectar_battery_limiter_plataforma`, `ler_recursos_opcionais`) e limitar a leitura (ex.: `MAX_BYTES_LEITURA = 4096`, descartando arquivos acima de `64 KiB`).

3. **BLOQ-03 — Crash nas bordas de arredondamento de temperatura em `nitrofin/adaptador/sysfs.py:266-271`**
   - **Causa**: `_validar_temperatura_mc()` aceita `0 < valor_mc < 150_000` e devolve `round(valor_mc / 1000.0, 2)`. Para `1..4 m°C` o resultado é `0.0 °C`; para `149995..149999 m°C` o resultado é `150.0 °C`. Ambos violam `0.0 < temperatura_c < 150.0` em `nitrofin/contrato.py:89` e lançam `ValueError`.
   - **Reprodução**: `tests/seguranca/test_seguranca_contrato_e_diagnostico.py::TesteIntegracaoSegundaRodada::test_adaptador_descarta_bordas_de_arredondamento_temperatura_sem_explodir_contrato`.
   - **Menor correção**: validar `temp_c = round(valor_mc / 1000.0, 2)` garantindo `0.0 < temp_c < 150.0` antes de retornar valor disponível.

### 3.2 Observações defensivas não bloqueantes (melhoria recomendada)

4. **OBS-01 — Fallback `gdbus` sem garantia de `no-auto-start` (`nitrofin/adaptador/tuned.py:297-320`, Dono: Davi)**
   - `ler_dbus_gio()` usa `DO_NOT_AUTO_START` e `busctl` usa `--auto-start=no`, mas `ler_dbus_gdbus()` executa `gdbus call --system ... GetAll` sem checar `NameHasOwner` antes — se `Gio` e `busctl` falharem com `tuned-ppd` parado e D-Bus-ativável, `gdbus call` pode disparar auto-ativação do serviço. Recomendação: verificar `org.freedesktop.DBus.NameHasOwner` antes de chamar `GetAll` ou restringir fallback D-Bus a `Gio` + `busctl --auto-start=no`.

5. **OBS-02 — Higiene em `scripts/instalar-usuario.sh:20-22` e `171` (Dono: Nina)**
   - A linha 20 (`PREFIX="${XDG_DATA_HOME:-$HOME/.local/share}"`) é imediatamente sobrescrita pela linha 22 (`PREFIX="${HOME}/.local"`). Na linha 171, `sed "s#@BINDIR@#$BINDIR#g"` pode falhar se o caminho do prefixo contiver `#` ou `&`. Recomendação: remover a linha 20 morta e usar substituição segura via Python/escaped string no `.desktop`.

---

## 4. Critérios objetivos de liberação e bloqueio

### 4.1 Desbloqueio do Ciclo 1 (`release/0.1.0` — monitoramento somente leitura)
1. Corrigir **BLOQ-01**, **BLOQ-02** e **BLOQ-03** em `nitrofin/adaptador/sysfs.py` (Davi).
2. Integrar em `develop` e confirmar `python3 -B -m unittest discover -s tests -v` (incluindo todos os 35 testes de `tests/seguranca/`) e `discover -s diagnostico -v` com **0 falhas e 0 skips**.
3. Instalação na conta real de Mateus realizada somente após sua aprovação explícita.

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
