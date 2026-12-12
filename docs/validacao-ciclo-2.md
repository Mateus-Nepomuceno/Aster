# Validação Independente de Segurança Térmica e Permissões — Ciclo 2

- **Versão / base avaliada (Fase 2A — revalidação final)**: contrato controle `v2.0` (`develop@04b3aa3`)
- **Branch de validação final**: `docs/validacao-ciclo-2-final`
- **Responsável pela validação independente**: Hugo (Qualidade e segurança térmica)
- **Ambiente alvo**: Acer Nitro AN515-58 • Bluefin LTS 10
- **Regime de execução no computador real**: estritamente somente leitura. Nenhum serviço foi instalado, nenhum arquivo foi criado em `/opt`, `/etc/systemd/system`, `/usr`, `/usr/local` ou `/sys`, e todos os testes usam diretórios temporários descartados ao final.

---

## Parecer Final — Fase 2A (100% Simulação)

> **PARECER FASE 2A: APROVADO em simulação — pronto para apresentar ao Mateus o protocolo controlado do 1º teste físico (Fase 2B).**
>
> **FASE 2B (Instalação real do serviço `nitrofind` e qualquer escrita física em `/sys`): PERMANECE BLOQUEADA** até autorização explícita de Mateus definindo ação exata, risco, interrupção imediata e reversão completa (Seção 4.2).
>
> **MONITORAMENTO SOMENTE LEITURA (`0.1.0`):** continua **preservado e liberado de forma independente**, sem depender do serviço privilegiado.

### Fechamento dos bloqueios e observações da 2ª rodada (`249ec34..04b3aa3`)
- **`C2-BLOQ-01` (`nitrofin/controle/daemon.py`) — RESOLVIDO**: `_restaurar_automatico_interno()` sinaliza falha tanto em exceção de escrita quanto quando `not res.retorno_confirmado`, propagando `ErroControle` em `restaurar_automatico()` (`propagar_erro_hw=True` no RPC, mantendo best-effort apenas no `finally` de encerramento); CLI `--restore-auto` retorna código `1` quando `not res.retorno_confirmado`.
- **`C2-BLOQ-02` (`nitrofin/controle/daemon.py`) — RESOLVIDO**: `definir_maximo()`, `definir_manual()` e `definir_curva()` executam a escrita PWM antes de atualizar `_modo_configurado` e, em falha parcial (`ErroControle`), executam rollback imediato para automático (`_restaurar_automatico_interno(..., propagar_erro_hw=False)`) antes de relançar o erro.
- **`C2-BLOQ-03` (`nitrofin/controle/hw_pwm.py`) — RESOLVIDO**: `_validar_alvo_escrita()` resolve o diretório `hwmon` e valida contenção em `sys_root`; `_escrever_inteiro()` abre o arquivo folha com `os.open(alvo, os.O_WRONLY | os.O_NOFOLLOW)` (sem `O_CREAT`), confirma `stat.S_ISREG(os.fstat(fd).st_mode)`, trata `ftruncate` defensivamente para kernfs/sysfs e grava via `os.write(fd, payload)` verificando escrita completa.
- **`C2-BLOQ-04` (`packaging/nitrofind.service.in`) — RESOLVIDO**: adicionado `Group=wheel`, mantendo `/run/nitrofin` (`0750 root:wheel`) e `/run/nitrofin/nitrofind.sock` (`0660 root:wheel`) acessíveis ao grupo autorizado sem jamais usar `0666`.
- **`C2-OBS-01` (`nitrofin/controle/cliente.py`) — RESOLVIDA**: `ClienteControleSocket.disponivel()` retorna `True` em `AcessoNegadoControle`, permitindo à UI comunicar `"Permissão negada"` em vez de `"Serviço inativo"`.

---

## 1. Separação rigorosa das evidências (revalidação final — `develop@04b3aa3`)

### 1.1 Observação real (somente leitura no AN515-58 / Bluefin LTS 10)
Verificações executadas diretamente no notebook real como usuário comum, sem qualquer escrita:
- **Estado intocado confirmado após toda a Fase 2A**:
  - `/sys/class/hwmon/hwmon5 -> /sys/devices/platform/acer-wmi/hwmon/hwmon5`: `pwm1_enable = 2` e `pwm2_enable = 2` (controle automático do firmware mantido), `pwm1`/`pwm2` (`0644 root:root`), `fan1_input`/`fan2_input` (`0444 root:root`).
  - `/opt/nitrofin` inexistente (`False`); `/etc/systemd/system/nitrofind.service` inexistente (`False`).
  - `/opt -> /var/opt` (`drwxr-xr-x root:root`), `/usr` e `/usr/local` montados somente leitura (`ro`), `SecureBoot enabled`, driver nativo `acer_wmi` ativo.
- **Instanciação GTK 4 / libadwaita (`TesteJanelaControleGtkAdwaita` e `TesteJanelaGtkAdwaita`)**: executadas na sessão Wayland sem privilégios e sem comandos físicos.

### 1.2 Resultado simulado (suítes isoladas e ambiente descartável)
Execução completa em `develop@04b3aa3` com **0 falhas, 0 skips e zero `ResourceWarning`**:
- `python3 -B -W default -m unittest discover -s tests/seguranca -v`: **53/53 OK** (incluindo os 8 testes de política AST segregada, os 8 cenários integrados do Ciclo 2 e as 4 regressões `C2-BLOQ-01..04`).
- `python3 -B -m unittest discover -s tests -q`: **134/134 OK**.
- `python3 -B -m unittest discover -s diagnostico -v`: **3/3 OK**.
- **Limpeza de temporários**: zero arquivos ou diretórios residuais em `/tmp`.

### 1.3 Hipótese / não validado fisicamente (pendente da Fase 2B autorizada por Mateus)
- **Resposta física real do BIOS `V2.21` + `acer_wmi`** ao escrever em `pwm1_enable`/`pwm2_enable` (`2 -> 1 -> 2` e `2 -> 0 -> 2`), tempo de resposta, linearidade real de `pwm1`/`pwm2` em RPM medido antes/durante/depois e confirmação de retorno integral ao controle automático do firmware sem reiniciar.
- **Suspensão/retomada real** e comportamento do serviço em `/opt/nitrofin` após **atualização real da imagem Bluefin LTS 10**.
- **Leitura real com a GPU dedicada RTX 3050 ativa**.

---

## 2. Matriz final de segurança — Fase 2A (`develop@04b3aa3`)

| Versão / Componente | Cenário | Esperado | Observado | Evidência | Risco | Status |
|---|---|---|---|---|---|---|
| `2.0-dev` • Host AN515-58 | Estado inicial `pwm*`, `/opt`, `/usr`, Secure Boot | `pwmN_enable=2`, nada instalado em `/opt` ou `systemd`, `/usr` `ro` | Confirmado sem escrita | Observação real | Baixo | **Verificado** |
| `2.0-dev` • Política AST segregada | Escrita apenas em `hw_pwm.py`, zero `0666`/EC/DKMS/`/usr/local`/DMI sensível | 0 violações em produção e scripts | `8/8` aprovados | Resultado simulado | Crítico se violado | **Aprovado** |
| `2.0-dev` • `controle_contrato.py` + `controle_ficticio.py` | Constantes fail-safe, piso `75/85/90 °C`, `NaN -> 100%`, emergência preservada, privacidade | Rejeitar inválidos/bool e preservar emergência | Todos aprovados | Resultado simulado | Baixo | **Aprovado** |
| `2.0-dev` • `nitrofin/controle/hw_pwm.py` | Whitelist 4 `pwm*`, symlinks fora de `sys_root`, `O_WRONLY \| O_NOFOLLOW` + `fstat` (`C2-BLOQ-03`) | Zero TOCTOU, zero `O_CREAT`, zero escape | Aprovado em simulação | Resultado simulado | Baixo em simulação / validar em 2B | **Aprovado (Fase 2A)** |
| `2.0-dev` • `nitrofin/controle/curva.py` + `daemon.py` | Watchdog 3 falhas, `SIGTERM` + `--restore-auto` (exit `1` se não confirmado), suspensão, piso/emergência (`-10 °C`), `restore_auto` propagando erro (`C2-BLOQ-01`), rollback em falha parcial (`C2-BLOQ-02`), socket `0660` + `SO_PEERCRED` + `4096 B` | Recuperação automática determinística e erro explícito se restauração falhar | `53/53` em `tests/seguranca/` + `test_controle_ventoinhas` + `test_daemon_socket` aprovados | Resultado simulado | Baixo em simulação / validar em 2B | **Aprovado (Fase 2A)** |
| `2.0-dev` • `nitrofin/controle/cliente.py` + `nitrofin/ui/` | Operação sem serviço, `AcessoNegadoControle` (`C2-OBS-01`), piso/emergência, erro explícito de restauração | Degradação limpa, zero escrita direta em `/sys` | `test_ui_controle.py` + `tests/seguranca/` aprovados | Observação real + Resultado simulado | Baixo | **Aprovado (Fase 2A)** |
| `2.0-dev` • `scripts/instalar-servico.sh` + `nitrofind.service.in` | `--prefix`/`--systemd-dir` descartáveis, bloqueio `/usr`+`/usr/local`, `Group=wheel` (`C2-BLOQ-04`), `ExecStopPost --restore-auto`, hardening e `--uninstall` 0 resíduos | Instalação/remoção reversível sem tocar `/usr` ou `/usr/local` | `test_empacotamento_servico.py` + `tests/seguranca/` aprovados (0 resíduos) | Resultado simulado | Baixo em simulação / validar em 2B | **Aprovado (Fase 2A)** |
| `2.0` • Hardware real AN515-58 (Fase 2B) | 1º teste físico controlado em `pwm*` | Autorização de Mateus + medição antes/depois + retorno confirmado a `2` | **Não executado** | Não validado fisicamente | **Crítico (segurança térmica)** | **BLOQUEADO até aprovação de Mateus** |

---

## 3. Histórico resumido da Fase 2A

1. **1ª rodada (`develop@fe37663`, branch `feature/validacao-seguranca-ciclo-2`)**: política AST segregada para `hw_pwm.py`, proibição global de `0666`/`S_IWOTH`, suíte `test_seguranca_ciclo_2.py` e 6 achados (`C2-ACH-01..06`) — todos corrigidos em `a22252d`.
2. **2ª rodada (`develop@249ec34`, branch `docs/validacao-ciclo-2-rodada-2`)**: auditoria completa do motor PWM, daemon, UI e serviço; identificados 4 bloqueios objetivos (`C2-BLOQ-01..04`) com testes de regressão automatizados e 2 observações (`C2-OBS-01..02`) — todos os 4 bloqueios e `C2-OBS-01` corrigidos em `ea49b81` e `cd454f5` (integrados em `develop@04b3aa3`).
3. **Revalidação final (`develop@04b3aa3`, branch `docs/validacao-ciclo-2-final`)**: `134/134` em `tests/` (`53/53` em `tests/seguranca/`), `3/3` em `diagnostico/`, `0` falhas, `0` skips, computador real intocado — **APROVADO em simulação para propor a Fase 2B ao Mateus**.

---

## 4. Condições obrigatórias para a Fase 2B (1º Teste Físico Controlado) e Release

### 4.1 Antes de executar qualquer comando de instalação ou escrita física (Fase 2B)
A Fase 2B só pode iniciar mediante **autorização explícita de Mateus** alinhando os 4 pontos obrigatórios:
1. **Ação exata**: instalação reversível de `nitrofind` em `/opt/nitrofin` (`/etc/systemd/system/nitrofind.service`), seguida de um único teste curto sob baixa carga (ex.: leitura inicial `pwm1_enable/pwm2_enable = 2`, aplicação segura moderada por poucos segundos e retorno imediato a `2 = auto`, **sem nunca provocar sobreaquecimento**).
2. **Risco**: operação privilegiada sobre controle térmico das ventoinhas via `acer_wmi`, mitigada por piso térmico obrigatório, emergência crítica, watchdog de 3 falhas e `ExecStopPost=--restore-auto`.
3. **Interrupção imediata**: `sudo /opt/nitrofin/bin/nitrofind --restore-auto` e/ou `sudo systemctl stop nitrofind.service`.
4. **Reversão completa**: `sudo ./scripts/instalar-servico.sh --uninstall` (restaura automático, desabilita/remove a unit `systemd` e remove `/opt/nitrofin` sem tocar em `/usr` ou `/usr/local`).

### 4.2 Critério para declarar o controle manual validado em release futura
Só será declarado validado após:
- Medição real antes, durante e depois no AN515-58 comprovando mudança efetiva de RPM e retorno confirmado de `pwm1_enable`/`pwm2_enable` para `2` (`auto`);
- Confirmação de retorno automático após parada do serviço e após suspensão/retomada real;
- Preservação comprovada de `SecureBoot enabled`, driver nativo `acer_wmi`, `/usr` e `/usr/local` somente leitura e remoção limpa comprovada.
- Caso qualquer etapa de recuperação falhe, o controle manual permanece **bloqueado**, preservando-se a liberação independente do monitoramento somente leitura (`0.1.0`).
