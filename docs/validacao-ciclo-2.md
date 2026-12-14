# Validação Independente de Segurança Térmica e Permissões — Ciclo 2

- **Versão / base avaliada (Fase 2A — revalidação final)**: contrato controle `v2.0` (`develop@04b3aa3`)
- **Branch de validação final**: `docs/validacao-ciclo-2-final`
- **Responsável pela validação independente**: Hugo (Qualidade e segurança térmica)
- **Ambiente alvo**: Acer Nitro AN515-58 • Bluefin LTS 10
- **Regime da revalidação da Fase 2A**: estritamente somente leitura; nessa etapa nenhum serviço foi instalado e nenhum arquivo foi criado em `/opt`, `/etc/systemd/system`, `/usr`, `/usr/local` ou `/sys`. Todos os testes da Fase 2A usam diretórios temporários descartados ao final.
- **Atualização posterior (relato recebido em 13/12/2026)**: Mateus autorizou um único ensaio real curto de Máximo no AN515-58. A coordenação reporta serviço instalado em `/var/opt/nitrofin` e última leitura de estado inativo/desabilitado. Esta atualização não executou nem reconsultou o host; os dados do ensaio não vieram acompanhados de logs brutos.

---

## Parecer Final — Fase 2A (100% Simulação)

> **PARECER FASE 2A: APROVADO em simulação.** Esse parecer permanece restrito ao código e cenários simulados.
>
> **FASE 2B: PARCIALMENTE VALIDADA** por um único ensaio real reportado: modo Máximo por 5 s, aumento observado de RPM e retorno confirmado dos dois canais a `auto`. Isso não valida manual, curvas, operação prolongada nem outra plataforma.
>
> **MONITORAMENTO SOMENTE LEITURA (`0.1.0`):** continua **preservado e liberado de forma independente**, sem depender do serviço privilegiado.

### Fechamento dos bloqueios e observações da 2ª rodada (`249ec34..04b3aa3`)
- **`C2-BLOQ-01` (`nitrofin/controle/daemon.py`) — RESOLVIDO**: `_restaurar_automatico_interno()` sinaliza falha tanto em exceção de escrita quanto quando `not res.retorno_confirmado`, propagando `ErroControle` em `restaurar_automatico()` (`propagar_erro_hw=True` no RPC, mantendo best-effort apenas no `finally` de encerramento); CLI `--restore-auto` retorna código `1` quando `not res.retorno_confirmado`.
- **`C2-BLOQ-02` (`nitrofin/controle/daemon.py`) — RESOLVIDO**: `definir_maximo()`, `definir_manual()` e `definir_curva()` executam a escrita PWM antes de atualizar `_modo_configurado` e, em falha parcial (`ErroControle`), executam rollback imediato para automático (`_restaurar_automatico_interno(..., propagar_erro_hw=False)`) antes de relançar o erro.
- **`C2-BLOQ-03` (`nitrofin/controle/hw_pwm.py`) — RESOLVIDO**: `_validar_alvo_escrita()` resolve o diretório `hwmon` e valida contenção em `sys_root`; `_escrever_inteiro()` abre o arquivo folha com `os.open(alvo, os.O_WRONLY | os.O_NOFOLLOW)` (sem `O_CREAT`), confirma `stat.S_ISREG(os.fstat(fd).st_mode)`, trata `ftruncate` defensivamente para kernfs/sysfs e grava via `os.write(fd, payload)` verificando escrita completa.
- **`C2-BLOQ-04` (`packaging/nitrofind.service.in`) — RESOLVIDO**: adicionado `Group=wheel`, mantendo `/run/nitrofin` (`0750 root:wheel`) e `/run/nitrofin/nitrofind.sock` (`0660 root:wheel`) acessíveis ao grupo autorizado sem jamais usar `0666`.
- **`C2-OBS-01` (`nitrofin/controle/cliente.py`) — RESOLVIDA**: `ClienteControleSocket.disponivel()` retorna `True` em `AcessoNegadoControle`, permitindo à UI comunicar `"Permissão negada"` em vez de `"Serviço inativo"`.

---

## 1. Separação rigorosa das evidências

### 1.1 Observação real da revalidação da Fase 2A (somente leitura no AN515-58 / Bluefin LTS 10)
Verificações executadas diretamente no notebook real como usuário comum, sem qualquer escrita:
- **Estado intocado confirmado após toda a Fase 2A**:
  - `/sys/class/hwmon/hwmon5 -> /sys/devices/platform/acer-wmi/hwmon/hwmon5`: `pwm1_enable = 2` e `pwm2_enable = 2` (controle automático do firmware mantido), `pwm1`/`pwm2` (`0644 root:root`), `fan1_input`/`fan2_input` (`0444 root:root`).
  - `/opt/nitrofin` inexistente (`False`); `/etc/systemd/system/nitrofind.service` inexistente (`False`).
  - `/opt -> /var/opt` (`drwxr-xr-x root:root`), `/usr` e `/usr/local` montados somente leitura (`ro`), `SecureBoot enabled`, driver nativo `acer_wmi` ativo.
- **Instanciação GTK 4 / libadwaita (`TesteJanelaControleGtkAdwaita` e `TesteJanelaGtkAdwaita`)**: executadas na sessão Wayland sem privilégios e sem comandos físicos.

### 1.2 Ensaio físico posterior — observação real reportada pela coordenação

Após a revalidação da Fase 2A, Mateus autorizou um único ensaio real de Máximo por 5 s no Acer Nitro AN515-58. Os números abaixo foram comunicados pela coordenação em 13/12/2026; logs brutos não foram anexados a esta atualização nem rechecados por Davi.

- **Antes do pedido de Máximo:** aproximadamente `3260 rpm` e `3703 rpm`.
- **Durante Máximo (5 s):** aproximadamente `7894 rpm` e `8000 rpm`.
- **Depois da restauração:** `pwm1_enable=2` e `pwm2_enable=2` foram reportados confirmados; ventoinhas aproximadamente `3191 rpm` e `3703 rpm`.
- **Alcance da evidência:** demonstra resposta e retorno a `auto` nesse único ensaio curto informado. Não comprova modo manual, curvas, uso prolongado, retomada de suspensão, falha de serviço, atualização do sistema ou resposta em outro equipamento.
- **Serviço:** instalado em `/var/opt/nitrofin`; a última leitura disponível o reporta `inactive/disabled`. Não foi feita nova consulta neste trabalho documental.

### 1.3 Resultado simulado (suítes isoladas e ambiente descartável)
Execução completa em `develop@04b3aa3` com **0 falhas, 0 skips e zero `ResourceWarning`**:
- `python3 -B -W default -m unittest discover -s tests/seguranca -v`: **53/53 OK** (incluindo os 8 testes de política AST segregada, os 8 cenários integrados do Ciclo 2 e as 4 regressões `C2-BLOQ-01..04`).
- `python3 -B -m unittest discover -s tests -q`: **134/134 OK**.
- `python3 -B -m unittest discover -s diagnostico -v`: **3/3 OK**.
- **Limpeza de temporários**: zero arquivos ou diretórios residuais em `/tmp`.

### 1.4 Hipóteses / ainda não validados fisicamente
- **Modo manual (`pwmN_enable=1`) e curvas térmicas:** não foram ensaiados fisicamente.
- **Máximo por mais de 5 s, ciclos repetidos, carga prolongada e operação sob falhas:** não foram validados; o ensaio reportado não pode ser generalizado.
- **Suspensão/retomada real**, recuperação após falha do serviço e comportamento após atualização de imagem Bluefin: não foram validados neste ensaio.
- **Leitura real com a GPU dedicada RTX 3050 ativa:** permanece sem validação neste relatório.
- **Outros modelos Acer e instalação direta de CentOS Stream:** sem validação. Para a instalação Bluefin LTS 10 deste relatório, a referência OCI/canal não foi preservada; por isso, não é possível determinar se a evidência corresponde a `lts` ou `lts-hwe`, nem declarar cobertura geral de outras variantes.

---

## 2. Matriz de segurança — Fase 2A e ensaio físico posterior

| Versão / Componente | Cenário | Esperado | Observado | Evidência | Risco | Status |
|---|---|---|---|---|---|---|
| `2.0-dev` • Host AN515-58 | Estado inicial `pwm*`, `/opt`, `/usr`, Secure Boot | `pwmN_enable=2`, nada instalado em `/opt` ou `systemd`, `/usr` `ro` | Confirmado sem escrita | Observação real | Baixo | **Verificado** |
| `2.0-dev` • Política AST segregada | Escrita apenas em `hw_pwm.py`, zero `0666`/EC/DKMS/`/usr/local`/DMI sensível | 0 violações em produção e scripts | `8/8` aprovados | Resultado simulado | Crítico se violado | **Aprovado** |
| `2.0-dev` • `controle_contrato.py` + `controle_ficticio.py` | Constantes fail-safe, piso `75/85/90 °C`, `NaN -> 100%`, emergência preservada, privacidade | Rejeitar inválidos/bool e preservar emergência | Todos aprovados | Resultado simulado | Baixo | **Aprovado** |
| `2.0-dev` • `nitrofin/controle/hw_pwm.py` | Whitelist 4 `pwm*`, symlinks fora de `sys_root`, `O_WRONLY \| O_NOFOLLOW` + `fstat` (`C2-BLOQ-03`) | Zero TOCTOU, zero `O_CREAT`, zero escape | Aprovado em simulação | Resultado simulado | Baixo em simulação / validar em 2B | **Aprovado (Fase 2A)** |
| `2.0-dev` • `nitrofin/controle/curva.py` + `daemon.py` | Watchdog 3 falhas, `SIGTERM` + `--restore-auto` (exit `1` se não confirmado), suspensão, piso/emergência (`-10 °C`), `restore_auto` propagando erro (`C2-BLOQ-01`), rollback em falha parcial (`C2-BLOQ-02`), socket `0660` + `SO_PEERCRED` + `4096 B` | Recuperação automática determinística e erro explícito se restauração falhar | `53/53` em `tests/seguranca/` + `test_controle_ventoinhas` + `test_daemon_socket` aprovados | Resultado simulado | Baixo em simulação / validar em 2B | **Aprovado (Fase 2A)** |
| `2.0-dev` • `nitrofin/controle/cliente.py` + `nitrofin/ui/` | Operação sem serviço, `AcessoNegadoControle` (`C2-OBS-01`), piso/emergência, erro explícito de restauração | Degradação limpa, zero escrita direta em `/sys` | `test_ui_controle.py` + `tests/seguranca/` aprovados | Observação real + Resultado simulado | Baixo | **Aprovado (Fase 2A)** |
| `2.0-dev` • `scripts/instalar-servico.sh` + `nitrofind.service.in` | `--prefix`/`--systemd-dir` descartáveis, bloqueio `/usr`+`/usr/local`, `Group=wheel` (`C2-BLOQ-04`), `ExecStopPost --restore-auto`, hardening e `--uninstall` 0 resíduos | Instalação/remoção reversível sem tocar `/usr` ou `/usr/local` | `test_empacotamento_servico.py` + `tests/seguranca/` aprovados (0 resíduos) | Resultado simulado | Baixo em simulação / validar em 2B | **Aprovado (Fase 2A)** |
| `2.0` • Hardware real AN515-58 (ensaio posterior de Fase 2B) | Máximo por 5 s, leitura de RPM antes/durante/depois e retorno dos dois enables a `2` | Resposta observável e retorno confirmado a `auto` | `3260/3703` → `7894/8000` → `3191/3703 rpm`; `pwm1_enable=2`, `pwm2_enable=2` reportados | Relato de observação real da coordenação; logs brutos não anexados | Crítico (térmico) | **Parcial, somente este ensaio** |
| `2.0` • Hardware real AN515-58 | Modo manual, curvas, uso prolongado, falha/retomada e repetibilidade | Validação específica e autorização prévia para cada teste | Não ensaiado neste trabalho | Sem evidência física | Crítico (térmico) | **Não validado; não inferir do ensaio Máximo** |

---

## 3. Histórico resumido da Fase 2A

1. **1ª rodada (`develop@fe37663`, branch `feature/validacao-seguranca-ciclo-2`)**: política AST segregada para `hw_pwm.py`, proibição global de `0666`/`S_IWOTH`, suíte `test_seguranca_ciclo_2.py` e 6 achados (`C2-ACH-01..06`) — todos corrigidos em `a22252d`.
2. **2ª rodada (`develop@249ec34`, branch `docs/validacao-ciclo-2-rodada-2`)**: auditoria completa do motor PWM, daemon, UI e serviço; identificados 4 bloqueios objetivos (`C2-BLOQ-01..04`) com testes de regressão automatizados e 2 observações (`C2-OBS-01..02`) — todos os 4 bloqueios e `C2-OBS-01` corrigidos em `ea49b81` e `cd454f5` (integrados em `develop@04b3aa3`).
3. **Revalidação final da Fase 2A (`develop@04b3aa3`, branch `docs/validacao-ciclo-2-final`)**: `134/134` em `tests/` (`53/53` em `tests/seguranca/`), `3/3` em `diagnostico/`, `0` falhas, `0` skips, computador real intocado — **APROVADO em simulação**.
4. **Ensaio físico posterior da Fase 2B**: um Máximo por 5 s no AN515-58 foi reportado como autorizado e executado, com elevação de RPM e retorno confirmado a `auto`. Registro limitado aos valores comunicados pela coordenação; restantes modos e cenários continuam não validados.

---

## 4. Limites para testes físicos adicionais e releases futuras

### 4.1 Antes de novos comandos de instalação ou escrita física
O ensaio único de Máximo não autoriza outros comandos nem repetição. Qualquer novo teste físico requer **autorização explícita de Mateus** alinhando os 4 pontos obrigatórios:
1. **Ação exata**: modos/canais a ensaiar, duração, critério de RPM e retorno a `auto`; não repetir Máximo ou ampliar duração implicitamente.
2. **Risco**: operação privilegiada sobre controle térmico das ventoinhas via `acer_wmi`, mitigada por piso térmico obrigatório, emergência crítica, watchdog de 3 falhas e `ExecStopPost=--restore-auto`.
3. **Interrupção imediata**: `sudo /var/opt/nitrofin/bin/nitrofind --restore-auto` e/ou `sudo systemctl stop nitrofind.service`.
4. **Reversão completa**: procedimento específico para a instalação existente sob `/var/opt/nitrofin`, incluindo restauração de automático e reversão da unit/artefatos instalados, sem tocar em `/usr` ou `/usr/local`.

### 4.2 Critérios de validação adicional
O ensaio de Máximo não demonstra suporte físico aos modos manuais ou curvas. Para declarar esses recursos validados em release futura, cada modo precisa de ensaio e aprovação próprios, com medições antes/durante/depois, restauração confirmada a `auto`, teste de interrupção/retomada conforme escopo autorizado, preservação de `SecureBoot enabled` e `acer_wmi`, e remoção limpa do serviço. Qualquer falha de restauração mantém o recurso correspondente **bloqueado**, sem afetar a liberação independente do monitoramento somente leitura (`0.1.0`).
