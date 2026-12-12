# Validação Independente de Segurança Térmica e Permissões — Ciclo 2

- **Versão / base avaliada (Fase 2A — 2ª rodada pós-integração)**: contrato controle `v2.0` (`develop@249ec34`)
- **Branch de validação**: `docs/validacao-ciclo-2-rodada-2`
- **Responsável pela validação independente**: Hugo (Qualidade e segurança térmica)
- **Ambiente alvo**: Acer Nitro AN515-58 • Bluefin LTS 10
- **Regime de execução no computador real**: estritamente somente leitura. Nenhum serviço foi instalado, nenhum arquivo foi criado em `/opt`, `/etc/systemd/system`, `/usr`, `/usr/local` ou `/sys`, e todos os testes usam diretórios temporários descartados ao final.

---

## Parecer Executivo — 2ª Rodada da Fase 2A (100% Simulação)

> **PARECER FASE 2A: BLOQUEADO para apresentar o protocolo do 1º teste físico (Fase 2B) ao Mateus até a correção de 4 defeitos objetivos (`C2-BLOQ-01`..`C2-BLOQ-04`).**
>
> **FASE 2B (Escrita física / instalação real do serviço `nitrofind`): MANTIDA ESTRITAMENTE BLOQUEADA.**
>
> **MONITORAMENTO SOMENTE LEITURA (`0.1.0`):** continua **preservado e liberado de forma independente**, sem depender do serviço privilegiado.

### O que já está APROVADO em simulação na 2ª rodada (`develop@249ec34`)
- **Todos os 6 achados da 1ª rodada (`C2-ACH-01..06`) corrigidos (`a22252d`)**: emergência preservada no `ClienteControleFicticio`, rejeição de `bool` em `validar_curva` e `EstadoControleVentoinhas`, `NaN`/`inf` fail-safe `100%` em `calcular_piso_seguranca`, invariantes de coerência em `EstadoControleVentoinhas`, alinhamento de `set_fan_curve`, diretivas `systemd` (`CapabilityBoundingSet=`, `RuntimeDirectory=nitrofin`, `RuntimeDirectoryMode=0750`, `UMask=0007`, `RestrictAddressFamilies=AF_UNIX`) e modo descartável automático sem `root` em `scripts/instalar-servico.sh`.
- **Política AST de escrita segregada (`tests/seguranca/test_politica_somente_leitura.py`)**: `8/8` aprovados em toda a base integrada — escrita de dados em Python isolada exclusivamente a `nitrofin/controle/hw_pwm.py`, zero permissões world-writable (`0666`/`0777`/`S_IWOTH`/`o+w`), zero acesso ao EC (`/dev/port`/`ec_sys`), zero `linuwu_sense` ativo, zero gravação em `/usr` ou `/usr/local`.
- **Todos os 8 cenários integrados de `tests/seguranca/test_seguranca_ciclo_2.py` (0 skips)**:
  1. Watchdog de 3 falhas de sensor em `manual`/`curva` → retorno a `pwm1_enable = 2` e `pwm2_enable = 2`.
  2. `SIGTERM` real no subprocesso `nitrofind` e execução de `--restore-auto` → retorno a `pwm1_enable = 2` e `pwm2_enable = 2`.
  3. Lacuna de suspensão (`CLOCK_BOOTTIME - CLOCK_MONOTONIC`) → retorno conservador a `pwm1_enable = 2` e `pwm2_enable = 2`.
  4. Piso térmico (`75/85/90 °C` impedindo `0%`) e emergência crítica (`>= 95 °C` CPU / `>= 90 °C` GPU com saída apenas após queda de `10 °C`).
  5. Socket Unix `0660` em diretório `0750` (nunca `0666`), `SO_PEERCRED` rejeitando não autorizado (`acesso_negado`), lista fechada de 7 comandos e rejeição de payloads `> 4096` bytes.
  6. Whitelist estrita de 4 arquivos (`pwm1`, `pwm2`, `pwm1_enable`, `pwm2_enable`) e bloqueio de symlinks escapando de `sys_root` em `hw_pwm.py`.
  7. `scripts/instalar-servico.sh` + `packaging/nitrofind.service.in` em prefixo e `--systemd-dir` descartáveis: bloqueio de `/usr`, `/usr/local`, `/etc`, `ExecStopPost` com `--restore-auto`, hardening `systemd` e `0` resíduos no `--uninstall`.
  8. UI de controle (`nitrofin/ui/modelo_controle.py` + `janela.py`): degradação limpa sem serviço, botão explícito para aplicar manual, alerta de piso/emergência e `set_use_markup(False)`.

### Motivo objetivo do bloqueio (4 regressões reproduzidas em `tests/seguranca/test_seguranca_ciclo_2.py`)
1. **`C2-BLOQ-01` [Crítico — Davi] `nitrofin/controle/daemon.py:218-249, 275-284, 662-663, 861-871`**: `restore_auto` via socket silencia erro de escrita no hardware (`propagar_erro_hw=False`) e responde `ok: true, modo: "auto"`, fazendo a UI mascarar uma falha real de retorno ao firmware. Adicionalmente, `--restore-auto` via CLI retorna `0` mesmo se `retorno_confirmado == False`.
2. **`C2-BLOQ-02` [Alto — Davi] `nitrofin/controle/daemon.py:328-356, 401-411`**: falha parcial em `definir_manual()` / `definir_curva()` (ex.: `pwm1_enable=1` gravado, mas `pwm2_enable` falha com `EACCES`/`EIO`) deixa `pwm1_enable` preso em `1` sem rollback para `auto` e deixa `self._modo_configurado` preso em `"manual"`/`"curva"` dessincronizado de `self._estado`.
3. **`C2-BLOQ-03` [Alto — Davi] `nitrofin/controle/hw_pwm.py:154-186`**: TOCTOU e `O_CREAT` na escrita privilegiada — `_validar_alvo_escrita()` chama `alvo.stat()` e depois `_escrever_inteiro()` chama `alvo.open("w")` (`O_CREAT | O_TRUNC`, seguindo symlinks no leaf) em vez de `os.open(alvo_real, os.O_WRONLY | os.O_NOFOLLOW)` + `stat.S_ISREG(os.fstat(fd).st_mode)`.
4. **`C2-BLOQ-04` [Alto — Nina] `packaging/nitrofind.service.in:6-14`**: unit `systemd` define `RuntimeDirectoryMode=0750` e `UMask=0007` (socket `0660`), mas **não define `Group=`** (ex.: `Group=wheel` ou `Group=nitrofin`). Sem `Group=`, `/run/nitrofin` e `nitrofind.sock` nascem `root:root`, impedindo qualquer usuário não-root (mesmo em `wheel`/`nitrofin`) de conectar ao socket (`EACCES` antes de `SO_PEERCRED`).

---

## 1. Separação rigorosa das evidências (2ª rodada — `develop@249ec34`)

### 1.1 Observação real (somente leitura no AN515-58 / Bluefin LTS 10)
Verificações executadas diretamente no notebook real como usuário comum, sem qualquer escrita:
- **Atributos PWM do `acer_wmi`** em `/sys/class/hwmon/hwmon5 -> /sys/devices/platform/acer-wmi/hwmon/hwmon5`:
  - `fan1_input`, `fan2_input`: `0444 root:root` (`3703` e `4109` rpm em amostra pontual).
  - `pwm1`, `pwm2`: `0644 root:root` (`127` e `127`).
  - `pwm1_enable`, `pwm2_enable`: `0644 root:root` (`2` e `2` — modo automático do firmware).
- **Estrutura imutável**: `/opt -> /var/opt` (`drwxr-xr-x root:root`), `/usr` e `/usr/local` sob overlay `ro`, `SecureBoot enabled`, driver nativo `acer_wmi` ativo.
- **Instanciação GTK 4 / libadwaita (`TesteJanelaControleGtkAdwaita` e `TesteJanelaGtkAdwaita`)**: executadas na sessão Wayland sem privilégios e sem enviar comandos físicos.

### 1.2 Resultado simulado (suítes isoladas e ambiente descartável)
- **`python3 -B -m unittest discover -s tests/seguranca -v`**: **53 testes, 0 skips** — **49 aprovados** e **4 falhas** correspondentes exatamente às 4 regressões bloqueantes (`C2-BLOQ-01`..`C2-BLOQ-04`).
- **`python3 -B -m unittest discover -s tests -q`**: **131 testes, 0 skips** — **127 aprovados** (todas as suítes de contrato, adaptador, UI, empacotamento, motor PWM e daemon) + as **4 regressões bloqueantes** em `tests/seguranca/test_seguranca_ciclo_2.py`.
- **`python3 -B -m unittest discover -s diagnostico -v`**: **3/3 OK**.
- **Limpeza de temporários**: zero arquivos ou diretórios residuais em `/tmp`.

### 1.3 Hipótese / não validado fisicamente (bloqueado até Fase 2B autorizada por Mateus)
- Comportamento físico real do BIOS `V2.21` + `acer_wmi` no AN515-58 ao escrever `pwm1_enable`/`pwm2_enable` (`2 -> 1 -> 2` e `2 -> 0 -> 2`), linearidade real de `pwm1`/`pwm2` em RPM observado e confirmação de retorno integral ao controle automático do firmware sem reiniciar.
- Suspensão/retomada real e sobrevivência/remoção completa do serviço em `/opt/nitrofin` sob atualização real do Bluefin LTS 10.
- Leitura real com a GPU dedicada RTX 3050 ativa.

---

## 2. Detalhamento dos achados da 2ª rodada (`develop@249ec34`)

### 2.1 Bloqueantes para aprovação da Fase 2A

1. **`C2-BLOQ-01` [Crítico — Davi] Falha silenciosa em `restore_auto` (`nitrofin/controle/daemon.py:218-249, 275-284, 662-663, 861-871`)**
   - **Causa**: `ControladorVentoinhas.restaurar_automatico()` usa `propagar_erro_hw=False`. Em erro de escrita (`EACCES`/`EIO`/`hwmon` ausente) ou `retorno_confirmado == False`, o daemon responde `{"ok": true, "data": {"modo": "auto", ...}}`, fazendo a UI (`modelo_controle.py`) limpar `erro_controle` e exibir `"Automático (Firmware)"`.
   - **Reprodução**: `TesteRegressoesBloqueantesFase2A::test_regressao_bloq01_restore_auto_propaga_falha_hardware_e_nao_finge_auto`.
   - **Menor correção**: no comando RPC `restore_auto` (e em `restaurar_automatico(..., propagar_erro_hw=True)`), propagar `ErroControle` se a escrita falhar ou `not res.retorno_confirmado`, deixando `propagar_erro_hw=False` apenas no `finally`/subida interna; no CLI `--restore-auto`, retornar código `1` quando `not res.retorno_confirmado`.

2. **`C2-BLOQ-02` [Alto — Davi] Estado dessincronizado e sem rollback após falha parcial em `definir_manual` / `definir_curva` (`nitrofin/controle/daemon.py:328-356, 401-411`)**
   - **Causa**: `self._modo_configurado` e os parâmetros de manual/curva são gravados antes de `self._pwm.aplicar_manual(...)`. Se `pwm2_enable` falhar depois de `pwm1_enable = 1`, `pwm1_enable` fica em modo manual e `_modo_configurado` permanece em `"manual"`/`"curva"`.
   - **Reprodução**: `TesteRegressoesBloqueantesFase2A::test_regressao_bloq02_falha_parcial_manual_nao_dessincroniza_nem_deixa_pwm_preso`.
   - **Menor correção**: em `except ErroControle` durante aplicação manual/curva/max, tentar rollback fail-safe chamando `self._pwm.aplicar_automatico()` (melhor esforço) e só atualizar `self._modo_configurado` / alvos após a escrita confirmar sucesso (ou reverter para `"auto"` na falha).

3. **`C2-BLOQ-03` [Alto — Davi] TOCTOU e `O_CREAT` na escrita privilegiada (`nitrofin/controle/hw_pwm.py:154-186`)**
   - **Causa**: `alvo.stat()` seguido de `alvo.open("w")` usa `O_CREAT | O_TRUNC` e segue symlink no leaf entre checagem e abertura.
   - **Reprodução**: `TesteRegressoesBloqueantesFase2A::test_regressao_bloq03_hw_pwm_usa_o_nofollow_sem_o_creat_na_escrita`.
   - **Menor correção**: abrir `alvo_real` com `fd = os.open(alvo_real, os.O_WRONLY | os.O_NOFOLLOW)`, validar `stat.S_ISREG(os.fstat(fd).st_mode)` no descritor aberto e gravar os bytes ASCII diretamente antes de fechar `fd`.

4. **`C2-BLOQ-04` [Alto — Nina] Ausência de `Group=` em `packaging/nitrofind.service.in:6-14`**
   - **Causa**: `RuntimeDirectory=nitrofin`, `RuntimeDirectoryMode=0750` e `UMask=0007` sem `Group=` criam diretório e socket como `root:root`, impedindo acesso de membros de `wheel`/`nitrofin` (`EACCES`).
   - **Reprodução**: `TesteRegressoesBloqueantesFase2A::test_regressao_bloq04_unit_systemd_define_group_para_acesso_ao_socket_0660`.
   - **Menor correção**: adicionar `Group=wheel` (ou `Group=nitrofin` com criação do grupo no instalador) em `packaging/nitrofind.service.in`, mantendo o socket `0660` e nunca `0666`.

### 2.2 Observações defensivas não bloqueantes (melhoria recomendada)

5. **`C2-OBS-01` (`nitrofin/controle/cliente.py:110-116` + `nitrofin/ui/__main__.py:61-67`, Dono: Davi/Elisa)**: `ClienteControleSocket.disponivel()` engole `AcessoNegadoControle` e retorna `False`, fazendo o painel iniciar como `"Serviço nitrofind inativo"` em vez de sinalizar `"Permissão negada"` quando o usuário não pertence ao grupo autorizado.
6. **`C2-OBS-02` (`nitrofin/controle/daemon.py:795`, Dono: Davi)**: `_atender_conexao()` atende uma conexão por vez na thread do `accept()`; um cliente autorizado lento bloqueia outros clientes por até 2 s (o loop de supervisão térmica roda em thread separada e não é bloqueado).

---

## 3. Matriz independente de segurança — Ciclo 2 (2ª rodada)

| Versão / Componente | Cenário | Esperado | Observado | Evidência | Risco | Status / Dono |
|---|---|---|---|---|---|---|
| `2.0-dev` • Host AN515-58 | Leitura de `pwm*`, `/opt`, `/usr`, Secure Boot | `0644 root:root`, `pwmN_enable=2`, `/opt -> /var/opt`, `/usr` `ro` | Confirmado em `hwmon5` sem escrita | Observação real | Baixo | **Verificado** |
| `2.0-dev` • Política AST segregada | Escrita apenas em `hw_pwm.py`, zero `0666`/EC/DKMS/`/usr/local` | 0 violações em produção e scripts | `8/8` aprovados | Resultado simulado | Crítico se violado | **Aprovado** |
| `2.0-dev` • `controle_contrato.py` + `controle_ficticio.py` | Correções `C2-ACH-01..05` | Emergência preservada, `bool` rejeitado, `NaN -> 100%`, coerência | Todos confirmados | Resultado simulado | Baixo | **Aprovado (Nina)** |
| `2.0-dev` • `nitrofin/controle/` (8 cenários) | Watchdog 3 falhas, `SIGTERM` + `--restore-auto`, suspensão, piso/emergência, socket `0660` + `SO_PEERCRED` + `4096 B`, whitelist 4 `pwm*` | Todos os cenários fail-safe aprovados | `7/7` cenários de daemon/motor aprovados | Resultado simulado | Baixo | **Aprovado nos fluxos base (Davi)** |
| `2.0-dev` • `daemon.py` (`restore_auto`) | **C2-BLOQ-01**: erro de escrita ao restaurar automático | Retornar erro (`ok: false`) para UI alertar o usuário | Retornou `ok: true, modo="auto"` silenciando a falha | Resultado simulado | **Crítico** | **BLOQUEADO (Davi)** |
| `2.0-dev` • `daemon.py` (falha parcial) | **C2-BLOQ-02**: falha em `pwm2_enable` após `pwm1_enable=1` | Rollback para `auto` e `_modo_configurado="auto"` | `pwm1_enable` ficou em `1` e `_modo_configurado` ficou em `"manual"` | Resultado simulado | **Alto** | **BLOQUEADO (Davi)** |
| `2.0-dev` • `hw_pwm.py` | **C2-BLOQ-03**: escrita sem TOCTOU / `O_CREAT` | `os.open(..., O_WRONLY | O_NOFOLLOW)` + `os.fstat` | Usa `alvo.open("w")` após `alvo.stat()` | Resultado simulado | **Alto** | **BLOQUEADO (Davi)** |
| `2.0-dev` • `packaging/nitrofind.service.in` | **C2-BLOQ-04**: acesso ao socket `0660` em `/run/nitrofin` (`0750`) | `Group=` não-root definido (ex.: `wheel` ou `nitrofin`) | Sem `Group=` (cria `root:root`, dá `EACCES` ao usuário) | Resultado simulado | **Alto** | **BLOQUEADO (Nina)** |
| `2.0-dev` • `nitrofin/ui/` (C2-03) | Modelo + GTK 4 sem serviço, piso/emergência, erro explícito | Degradar sem serviço, nunca escrever `/sys`, comunicar erro | `test_ui_controle.py` + `tests/seguranca/` aprovados | Observação real + Resultado simulado | Baixo | **Aprovado (Elisa)** |
| `2.0-dev` • `scripts/instalar-servico.sh` | `--prefix`/`--systemd-dir` descartáveis, bloqueio `/usr`+`/usr/local`, `--uninstall` | 0 resíduos e hardening `systemd` | Passou em `test_empacotamento_servico.py` e `tests/seguranca/` (pendente apenas `C2-BLOQ-04` na unit) | Resultado simulado | Alto até `C2-BLOQ-04` | **Aprovado exceto `C2-BLOQ-04` (Nina)** |
| `2.0` • Hardware real AN515-58 (Fase 2B) | 1º teste físico controlado em `pwm*` | Aprovação Fase 2A + autorização de Mateus + reversão confirmada | **Não executado** | Não validado fisicamente | **Crítico** | **BLOQUEADO até Fase 2B** |

---

## 4. Condições objetivas para desbloqueio

### 4.1 Desbloqueio da Fase 2A (para propor o protocolo da Fase 2B a Mateus)
1. **Davi**: corrigir `C2-BLOQ-01` (`restore_auto` propagando falha de escrita/confirmação), `C2-BLOQ-02` (rollback fail-safe e sincronização de `_modo_configurado` em falha parcial) e `C2-BLOQ-03` (`os.open(..., O_WRONLY | O_NOFOLLOW)` + `os.fstat` em `hw_pwm.py`).
2. **Nina**: corrigir `C2-BLOQ-04` (definir `Group=` não-root em `packaging/nitrofind.service.in` alinhado à política `SO_PEERCRED` do Bluefin LTS).
3. Integrar em `develop` e confirmar `python3 -B -m unittest discover -s tests -v` (todos os **131 testes**, incluindo **53/53** em `tests/seguranca/`) e `discover -s diagnostico -v` (**3/3**) com **0 falhas e 0 skips**.

### 4.2 Condições obrigatórias antes do 1º teste físico no AN515-58 (Fase 2B)
Mesmo após 100% de aprovação na Fase 2A, nenhum serviço pode ser instalado em `/opt` ou `/etc/systemd/system` e nenhuma escrita em `/sys` pode ocorrer sem:
1. **Aprovação explícita de Mateus** alinhando: ação exata, risco térmico/operacional, comando de interrupção imediata (`nitrofind --restore-auto` / `systemctl stop nitrofind`) e reversão completa (`./scripts/instalar-servico.sh --uninstall`).
2. **Medição real antes, durante e depois** comprovando retorno efetivo de `pwm1_enable` e `pwm2_enable` para `2` (`auto`) sem provocar sobreaquecimento, preservando Secure Boot e `acer_wmi`.
3. **Preservação do monitoramento independente**: qualquer falha de recuperação na Fase 2B bloqueia a liberação do controle manual sem impactar o monitoramento somente leitura (`0.1.0`).
