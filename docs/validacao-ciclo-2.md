# Validação Independente de Segurança Térmica e Permissões — Ciclo 2

- **Versão / base avaliada (Fase 2A — 1ª rodada pré-integração)**: contrato controle `v2.0` (`develop@fe37663`, sobre `0.1.0`)
- **Branch de validação**: `feature/validacao-seguranca-ciclo-2`
- **Responsável pela validação independente**: Hugo (Qualidade e segurança térmica)
- **Ambiente alvo**: Acer Nitro AN515-58 • Bluefin LTS 10
- **Regime de execução no computador real**: estritamente somente leitura. Nenhum serviço foi instalado, nenhum arquivo foi criado em `/opt`, `/etc/systemd/system`, `/usr`, `/usr/local` ou `/sys`, e todos os testes usam diretórios temporários descartados ao final.

---

## Status Executivo

> **FASE 2A (Simulação — 1ª rodada): EM ANDAMENTO — estrutura de política segregada e auditoria do contrato v2.0 concluídas; aguardando integração de C2-02 (Davi), C2-03 (Elisa) e C2-05 (Nina) para a 2ª rodada.**
>
> **FASE 2B (Instalação real do serviço `nitrofind` e qualquer escrita física em `/sys`): ESTRITAMENTE BLOQUEADA** até fechamento completo da Fase 2A com 0 falhas / 0 skips, correção dos achados defensivos e autorização explícita de Mateus sobre ação, risco, interrupção e reversão.
>
> **MONITORAMENTO SOMENTE LEITURA (`0.1.0`):** continua **preservado e liberável de forma independente**, sem depender do serviço privilegiado.

---

## 1. Separação rigorosa das evidências

### 1.1 Observação real (somente leitura no AN515-58 / Bluefin LTS 10)
Verificações executadas diretamente no notebook real como usuário comum, sem qualquer escrita:
- **Atributos PWM do `acer_wmi`** em `/sys/class/hwmon/hwmon5 -> /sys/devices/platform/acer-wmi/hwmon/hwmon5`:
  - `fan1_input`: `0444 root:root` — leitura observada `3703` rpm.
  - `fan2_input`: `0444 root:root` — leitura observada `4109` rpm.
  - `pwm1`: `0644 root:root` — leitura observada `127`.
  - `pwm2`: `0644 root:root` — leitura observada `127`.
  - `pwm1_enable`: `0644 root:root` — leitura observada `2` (modo automático do firmware).
  - `pwm2_enable`: `0644 root:root` — leitura observada `2` (modo automático do firmware).
- **Estrutura de diretórios do sistema**:
  - `/opt` é symlink para `/var/opt` (`drwxr-xr-x root:root`), fora da árvore imutável `/usr` (`ro`).
  - `/usr` e `/usr/local` permanecem montados somente leitura (`ro`); `SecureBoot enabled`; driver nativo `acer_wmi` ativo.

### 1.2 Resultado simulado (suíte independente em memória / `TemporaryDirectory`)
Executado via `python3 -B -m unittest discover -s tests/seguranca -v` (**49 testes: 41 aprovados, 8 hooks da 2ª rodada aguardando integração, 0 falhas**):
- **Política de escrita segregada (`tests/seguranca/test_politica_somente_leitura.py`)**:
  - Proibição AST de escrita mantida em `diagnostico/`, `nitrofin/adaptador/`, `nitrofin/ui/`, `nitrofin/contrato.py`, `nitrofin/ficticio.py`, `nitrofin/controle_contrato.py`, `nitrofin/controle_ficticio.py`, `nitrofin/controle/curva.py` e `nitrofin/controle/cliente.py`.
  - Escrita de dados em Python segregada **exclusivamente** ao futuro módulo `nitrofin/controle/hw_pwm.py` (sem permissão para `subprocess`), com `nitrofin/controle/daemon.py` restrito ao ciclo de vida do socket Unix (sem escrita de arquivos ou `/sys`).
  - Proibição global de permissões world-writable (`0o666`, `0o777`, `stat.S_IWOTH`, `chmod o+w`/`a+w`), acesso direto ao EC (`/dev/port`, `ec_sys`, `/sys/kernel/debug/ec`), carregamento de `linuwu_sense`, alteração de Secure Boot, gravação em `/usr`/`/usr/local` e leitura de DMI sensível (serial/UUID/machine-id).
  - Self-test AST confirma detecção de violações reais e ausência de falsos positivos em `str.replace` e `chmod 0660`/`0755`/`u+w`.
- **Contrato v2.0 e cliente fictício (`tests/seguranca/test_seguranca_ciclo_2.py`)**:
  - Constantes fail-safe confirmadas (`PISO_SEGURANCA = ((75, 40), (85, 70), (90, 100))`, `TEMP_CRITICA_CPU_C = 95.0`, `TEMP_CRITICA_GPU_C = 90.0`, `RESFRIAMENTO_EMERGENCIA_C = 10.0`, `HISTERESE_C = 3.0`, `RAMPA_DESCIDA_PCT_S = 4`, `LIMITE_FALHAS_SENSOR = 3`, `TAMANHO_MAX_MENSAGEM_BYTES = 4096`).
  - Lista fechada de 7 comandos no socket (`ping`, `status`, `set_fan_auto`, `set_fan_max`, `set_fan_manual`, `set_fan_curve`, `restore_auto`).
  - Tentativa de `0%` sob `75 °C`, `85 °C` e `90 °C` bloqueada pelo piso térmico (`>= 40%`, `>= 70%`, `100%`).
  - Imutabilidade (`FrozenInstanceError`), defaults fail-safe (`servico_ativo=False`, `modo="auto"`), validação de curva monotônica e ausência de seriais/UUIDs/caminhos pessoais nos snapshots de controle.

### 1.3 Hipótese / não validado fisicamente (pendente da 2ª rodada da Fase 2A ou da Fase 2B)
- **Pendentes na Fase 2A (aguardando merge em `develop` para a 2ª rodada em simulação)**:
  - Motor PWM, curvas com histerese/rampa, watchdog de 3 falhas, detecção de suspensão (`CLOCK_BOOTTIME - CLOCK_MONOTONIC`), sinais `SIGTERM`/`SIGINT`, CLI `--restore-auto`, socket `0660` + `SO_PEERCRED` + limite `4096` bytes e contenção de symlinks em `nitrofin/controle/` (**Davi — C2-02**).
  - Evolução da UI GNOME de controle (degradação limpa sem serviço, alertas de piso/emergência, botão "Restaurar automático", zero escrita direta em `/sys`) (**Elisa — C2-03**).
  - Empacotamento reversível do serviço (`scripts/instalar-servico.sh` e `packaging/nitrofind.service.in`: `--prefix`, `--systemd-dir`, bloqueio de `/usr` e `/usr/local`, `ExecStopPost` com `--restore-auto`, hardening `systemd` e `--uninstall` com 0 resíduos) (**Nina — C2-05**).
- **Não validados fisicamente no AN515-58 (bloqueados até Fase 2B autorizada por Mateus)**:
  - Resposta física real do BIOS `V2.21` + `acer_wmi` à escrita em `pwm1_enable`/`pwm2_enable` (`2 -> 1 -> 2` e `2 -> 0 -> 2`), tempo de resposta do firmware e confirmação de que o retorno a `2` restaura integralmente a curva automática original sem reiniciar.
  - Linearidade real da escala `pwm1`/`pwm2` (`0..255`) em RPM observado antes e depois.
  - Comportamento físico real após suspensão/retomada e sobrevivência/reversão do serviço em `/opt/nitrofin` após atualização da imagem Bluefin LTS 10.

---

## 2. Achados defensivos no contrato v2.0 e cliente fictício (`develop@fe37663`)

Revisão focada de `nitrofin/controle_contrato.py`, `nitrofin/controle_ficticio.py` e `docs/arquitetura-ciclo-2.md` (sem editar arquivos de terceiros):

1. **C2-ACH-01 [Médio — Simulação de segurança térmica] `nitrofin/controle_ficticio.py:127-184` — `definir_manual()` e `definir_curva()` limpam `emergencia_termica=True` sob 96 °C / 91 °C (Dono: Nina)**
   - **Evidência**: no cenário `"emergencia_termica"` (`_temp_cpu_c=96.0`, `_temp_gpu_c=91.0`), chamar `cli.definir_manual(0, 0)` aplica `100%` pelo piso, mas reconstrói `EstadoControleVentoinhas` sem preservar `emergencia_termica=True` (cai no default `False` e `modo="manual"`).
   - **Impacto**: durante os testes da UI da Elisa, o alerta visual de emergência desapareceria enquanto a simulação ainda indica CPU a 96 °C e GPU a 91 °C, violando a regra de saída da emergência apenas após queda de `10 °C` abaixo do limiar (`arquitetura-ciclo-2.md:50`).
   - **Menor correção**: em `ClienteControleFicticio`, se `self._estado.emergencia_termica` estiver ativo e as temperaturas simuladas continuarem acima de `TEMP_CRITICA - RESFRIAMENTO_EMERGENCIA_C`, manter `emergencia_termica=True` (ou rejeitar redução/saída até `restaurar_automatico()` / resfriamento).

2. **C2-ACH-02 [Baixo/Médio — Validação de entrada] `nitrofin/controle_contrato.py:115` — `validar_curva()` aceita `bool` (`True`/`False`) como percentual (Dono: Nina)**
   - **Evidência**: `validar_curva([(45, False), (75, True)])` retorna `((45, 0), (75, 1))` porque `float(True) == 1.0`, divergindo de `validar_percentual_ventoinha()`, que rejeita `bool`.
   - **Menor correção**: rejeitar `isinstance(ponto[0], bool) or isinstance(ponto[1], bool)` antes da conversão `float(...)`.

3. **C2-ACH-03 [Médio — Invariantes do contrato] `nitrofin/controle_contrato.py:164-202` — `EstadoControleVentoinhas` aceita combinações incoerentes e `bool` em `from_dict()` (Dono: Nina)**
   - **Evidência**: `EstadoControleVentoinhas(servico_ativo=False, modo="manual", emergencia_termica=True, aplicado_cpu_pct=0)` é aceito sem erro; e `from_dict()` faz `int(dados.get("falhas_sensor_consecutivas", 0))`, aceitando `True`/`False`.
   - **Menor correção**: validar no `__post_init__` que `not servico_ativo` exige `modo == "auto"` (ou estado coerente) e que `emergencia_termica=True` não permite `aplicado_*_pct < 100` quando preenchido; rejeitar `bool` em `falhas_sensor_consecutivas`.

4. **C2-ACH-04 [Baixo/Defensivo] `nitrofin/controle_contrato.py:92-100` — `calcular_piso_seguranca(float("nan"))` retorna `0` silenciosamente (Dono: Nina)**
   - **Evidência**: `math.nan >= 75` avalia `False`, retornando `0%`.
   - **Menor correção**: validar `if not math.isfinite(temp_c): raise ValueError(...)` (ou tratar explicitamente como falha de sensor no motor de controle de Davi).

5. **C2-ACH-05 [Alinhamento de protocolo] `docs/arquitetura-ciclo-2.md:75` vs `nitrofin/controle_contrato.py:229` (Dono: Nina / Davi / Elisa)**
   - **Evidência**: a arquitetura prevê `set_fan_curve` aceitando `{preset}` ou `{curvas: {cpu, gpu}}`, enquanto `ProtocoloClienteControle` expõe apenas `definir_curva(preset: str)`. Documentar explicitamente se curvas customizadas ficam restritas ao protocolo do daemon ou se o método aceitará parâmetro opcional `curvas`.

6. **C2-ACH-06 [Revisão `security-audit` — Fronteira de privilégios e `systemd`] `docs/arquitetura-ciclo-2.md:19, 68, 85` (Dono: Davi / Nina)**
   - **Recomendação**: na unit `packaging/nitrofind.service.in`, incluir além de `ProtectSystem=strict`, `NoNewPrivileges=yes`, `PrivateTmp=yes`, `ProtectHome=yes` e `ReadWritePaths=`, também `RuntimeDirectory=nitrofin`, `RuntimeDirectoryMode=0750`, `UMask=0007`, `RestrictAddressFamilies=AF_UNIX` e `CapabilityBoundingSet=` (vazio, pois `root` já escreve nos `pwm*` `0644 root:root` sem capabilities extras), reduzindo ao mínimo a superfície do daemon. Em `SO_PEERCRED`, documentar claramente o risco/conveniência de permitir `wheel` versus exigir grupo dedicado `nitrofin`.

---

## 3. Matriz independente de segurança — Ciclo 2

| Versão / Componente | Cenário | Esperado | Observado | Evidência | Risco | Status / Dono |
|---|---|---|---|---|---|---|
| `2.0-dev` • Host AN515-58 | Leitura de `pwm1`, `pwm2`, `pwm1_enable`, `pwm2_enable` e `/opt` | `0644 root:root`, modo inicial `2` (`auto`), `/opt -> /var/opt`, `/usr` `ro` | Confirmado em `hwmon5`: `pwm1/2=127`, `pwm1/2_enable=2`, `0644 root:root`, `/opt -> /var/opt` | Observação real | Baixo | **Verificado** |
| `2.0-dev` • Política AST segregada | Escrita restrita a `hw_pwm.py`, proibição de EC, DKMS, `/usr/local` e `0666`/`S_IWOTH` | Zero escrita fora de `hw_pwm.py`; zero world-writable em Python e scripts | `8/8` testes em `test_politica_somente_leitura.py` aprovados | Resultado simulado | Crítico se violado | **Aprovado (1ª rodada)** |
| `2.0-dev` • `controle_contrato.py` | Constantes fail-safe, piso `75/85/90 °C`, lista fechada de 7 comandos, curva monotônica | Piso impede `0%` sob alta temp; rejeita entradas inválidas | Testes base passam; registrados achados `C2-ACH-02/03/04/05` | Resultado simulado | Médio | **Ajustes recomendados (Nina)** |
| `2.0-dev` • `controle_ficticio.py` | Indisponível, acesso negado, piso alto, emergência e privacidade | Preservar `emergencia_termica` sob 96/91 °C; sem UUID/serial | Privacidade/exceções ok; achado `C2-ACH-01` (manual apaga emergência) | Resultado simulado | Médio | **Corrigir antes da UI final (Nina)** |
| `2.0-dev` • `nitrofin/controle/` (C2-02) | 3 falhas de sensor -> `auto`, queda/sinais + `--restore-auto`, suspensão -> `auto`, piso/emergência, socket `0660` + `SO_PEERCRED` + `4096 B`, whitelist 4 `pwm*` + symlinks | Todos os 6 cenários fail-safe aprovados em `TemporaryDirectory` sem tocar `/sys` real | Aguardando integração em `develop` (6 hooks em `test_seguranca_ciclo_2.py`) | Não validado | **Alto / Crítico** | **Pendente 2ª rodada (Davi)** |
| `2.0-dev` • `nitrofin/ui/` (C2-03) | Operação sem serviço (monitoramento), piso/emergência, botão "Restaurar automático", zero escrita em `/sys` | Monitoramento íntegro sem daemon; UI nunca escreve direto em `/sys`; comunica falha de restauração | Aguardando integração em `develop` (hook UI em `test_seguranca_ciclo_2.py`) | Não validado | Médio | **Pendente 2ª rodada (Elisa)** |
| `2.0-dev` • `scripts/instalar-servico.sh` (C2-05) | `--prefix`/`--systemd-dir` descartáveis, bloqueio `/usr`+`/usr/local`, `ExecStopPost --restore-auto`, hardening e `--uninstall` 0 resíduos | Instalação e remoção 100% reversíveis fora da imagem imutável | Aguardando integração em `develop` (hook #7 em `test_seguranca_ciclo_2.py`) | Não validado | **Alto** | **Pendente 2ª rodada (Nina)** |
| `2.0` • Hardware real AN515-58 (Fase 2B) | Escrita física controlada em `pwm*`, medição antes/depois e confirmação de retorno a `2` (`auto`) | Autorização de Mateus + reversão imediata comprovada sem sobreaquecimento | **Não executado (bloqueado na Fase 2A)** | Não validado fisicamente | **Crítico (segurança térmica)** | **BLOQUEADO até Fase 2B (Mateus + Hugo)** |

---

## 4. Condições objetivas de bloqueio

### 4.1 Portão 1 — Aprovação da Fase 2A (Simulação completa)
Para concluir a Fase 2A e liberar a proposta de protocolo físico a Mateus, exigir-se-ão simultaneamente:
1. Correção de `C2-ACH-01`, `C2-ACH-02`, `C2-ACH-03` e `C2-ACH-04` em `controle_ficticio.py` / `controle_contrato.py` (Nina).
2. Integração de C2-02 (Davi), C2-03 (Elisa) e C2-05 (Nina) em `develop` com **0 falhas e 0 skips** em `python3 -B -m unittest discover -s tests -v` (incluindo todos os testes reais dos 8 hooks em `tests/seguranca/test_seguranca_ciclo_2.py`).
3. Comprovação independente em simulação de **todos** os mecanismos de recuperação:
   - perda súbita / `3` falhas consecutivas de sensor → `pwm1_enable = 2` e `pwm2_enable = 2`;
   - encerramento por `SIGTERM`/`SIGINT` e execução de `--restore-auto` → `pwm1_enable = 2` e `pwm2_enable = 2`;
   - suspensão/retomada simulada (`CLOCK_BOOTTIME - CLOCK_MONOTONIC`) → `pwm1_enable = 2` e `pwm2_enable = 2`;
   - comunicação clara de erro na UI caso `restaurar_automatico()` falhe (ex.: daemon morto ou permissão negada);
   - tentativa de `0%` sob `>= 75/85/90 °C` bloqueada pelo piso e emergência crítica em `>= 95 °C` CPU / `>= 90 °C` GPU com saída apenas após queda de `10 °C`;
   - contenção absoluta de `hw_pwm.py` (rejeição de symlinks fora de `sys_root` e de qualquer caminho fora de `pwm1`, `pwm2`, `pwm1_enable`, `pwm2_enable` de `hwmon` `acer`);
   - socket Unix `0660` (nunca `0666`), `SO_PEERCRED` rejeitando UID/grupo não autorizado, rejeição de comandos fora da lista fechada e payloads `> 4096` bytes;
   - `scripts/instalar-servico.sh` recusando `/usr` e `/usr/local`, gerando `nitrofind.service` com `ExecStopPost` (`--restore-auto`) e hardening completo, e removendo 100% dos artefatos no `--uninstall`.

### 4.2 Portão 2 — Condições obrigatórias antes do 1º teste físico no AN515-58 (Fase 2B)
Mesmo após 100% de aprovação na Fase 2A, **nenhum teste físico ou instalação de serviço em `/opt` / `/etc/systemd/system` pode ocorrer** sem:
1. **Aprovação explícita de Mateus** definindo em comum acordo:
   - a **ação exata** (ex.: confirmar leitura/escrita em modo seguro por poucos segundos sob baixa carga, nunca provocar sobreaquecimento);
   - o **risco** térmico e operacional;
   - o **comando de interrupção imediata** (`nitrofind --restore-auto` / `systemctl stop nitrofind`);
   - o **procedimento de reversão completa** (`./scripts/instalar-servico.sh --uninstall` removendo `/opt/nitrofin` e a unit `systemd`).
2. **Medição real antes, durante e depois** comprovando retorno efetivo de `pwm1_enable` e `pwm2_enable` para `2` (`auto`) e estabilidade de RPM/temperatura sob controle do firmware.
3. **Preservação integral** de Secure Boot ativo, driver nativo `acer_wmi`, `/usr` e `/usr/local` somente leitura, e zero uso de acesso direto ao EC (`/dev/port`, `ec_sys`).

### 4.3 Portão 3 — Liberação do controle manual em release de produção
O controle manual só poderá ser declarado validado e liberado após evidência real de Portão 2 **mais** confirmação de retorno ao modo automático após parada do serviço e suspensão/retomada real no AN515-58. Caso qualquer etapa de recuperação falhe, o controle manual permanece **bloqueado**, preservando-se a liberação independente do monitoramento somente leitura (`0.1.0`).
