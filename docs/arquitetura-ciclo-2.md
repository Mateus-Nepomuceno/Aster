# Arquitetura do Ciclo 2 — Controle Seguro de Ventoinhas (`nitrofind`)

## 1. Evidência real (somente leitura) no Acer Nitro AN515-58 • Bluefin LTS 10

Inspeção somente leitura realizada em `/sys/class/hwmon/hwmon5` (`-> /sys/devices/platform/acer-wmi/hwmon/hwmon5`):

| Atributo | Permissão / Dono | Leitura observada | Papel no Ciclo 2 |
|---|---|---|---|
| `fan1_input`, `fan2_input` | `-r--r--r-- root:root` | `3750` e `4054` rpm | Telemetria das ventoinhas CPU e GPU |
| `pwm1`, `pwm2` | `-rw-r--r-- root:root` | `127` e `127` | Ciclo de trabalho `0..255` (0%..100%) em modo manual |
| `pwm1_enable`, `pwm2_enable` | `-rw-r--r-- root:root` | `2` e `2` | Modo do firmware: `2 = auto`, `1 = manual`, `0 = max` |
| `/opt` | `symlink -> /var/opt` (`drwxr-xr-x root:root`) | Fora de `/usr` (`ro`) | Candidato reversível para instalação futura do serviço |

### Por que um serviço privilegiado mínimo é necessário
Os arquivos `pwm*` pertencem a `root:root` (`0644`). Abrir permissão irrestrita (`0666`) ou gravar direto no controlador embarcado (EC) viola os limites de segurança do projeto. Por isso, toda escrita em hardware fica isolada em um único serviço pequeno e auditável (**`nitrofind`**), que:
- Opera exclusivamente pela interface documentada do driver nativo `acer_wmi` (`pwm1`, `pwm2`, `pwm1_enable`, `pwm2_enable`);
- Preserva **Secure Boot** e as proteções térmicas do firmware;
- Mantém **`auto` (`pwmN_enable = 2`)** como padrão na inicialização, em qualquer erro, na suspensão e no encerramento;
- Aceita comandos apenas de `root` ou membros de grupos autorizados (`wheel`, `nitrofin`) validados via `SO_PEERCRED` em socket Unix com permissão `0660` (nunca `0666`).

---

## 2. Escopo estrito do Ciclo 2

- **Incluído (Fase 2A — desenvolvimento e validação 100% simulada)**:
  - Controle de ventoinhas: `auto` (padrão), `max`, `manual` (CPU/GPU com piso térmico obrigatório) e `curva` (presets seguros + histerese + rampa suave + piso térmico).
  - Serviço `nitrofind` + cliente Unix socket + comando `--restore-auto` testados integralmente em `sys_root` simulado.
  - Evolução da interface GNOME GTK 4 + libadwaita em pt-BR para operar tanto sem serviço (monitoramento com aviso claro) quanto conectada ao serviço (real ou simulado).
  - Auditoria independente de falhas, permissões, segurança de socket e empacotamento reversível sob `/opt/nitrofin` em ambiente descartável.
- **Fora do Ciclo 2**:
  - Escrita de perfis térmicos / TuneD (evitar conflito com GNOME/TuneD até validar ventoinhas).
  - Iluminação RGB de 4 zonas e limite de carga (não detectados com `acer_wmi` nativo).
- **Portão obrigatório antes da Fase 2B (teste físico real)**:
  - Nenhum arquivo será gravado em `/opt`, `/etc/systemd/system` ou `/sys` no computador real durante a Fase 2A.
  - O 1º teste físico só ocorrerá após 100% de aprovação do Hugo em simulação e alinhamento explícito com Mateus sobre ação exata, risco, interrupção imediata e reversão.

---

## 3. Regras obrigatórias de segurança térmica (fail-safe)

Seguindo os princípios comprovados do [Nitro Control](https://github.com/thomasmartinoa/nitro-control/blob/373b745895cf58c16dd424c133eaa3bf9d99843d/nitrocontrol/fancurve.py) (licença MIT, créditos preservados), reforçados para retorno conservador:

1. **Piso térmico de segurança (`PISO_SEGURANCA`)**:
   - `>= 75 °C` → mínimo `40%`
   - `>= 85 °C` → mínimo `70%`
   - `>= 90 °C` → mínimo `100%`
   - Aplica-se sobre **qualquer** pedido `manual` ou `curva`: nunca permite desligar ou reduzir ventoinhas abaixo do piso sob carga térmica.
2. **Emergência térmica crítica**:
   - CPU `>= 95 °C` ou GPU `>= 90 °C` aciona imediatamente modo máximo (`pwmN_enable = 0`) e marca `emergencia_termica = True`.
   - Só sai da emergência quando ambas caírem pelo menos `10 °C` abaixo do limite crítico (`RESFRIAMENTO_EMERGENCIA_C = 10`).
3. **Histerese e rampa segura na curva**:
   - Subida de rotação é imediata; redução exige queda de `3 °C` (`HISTERESE_C = 3.0`) e limite máximo de desaceleração de `4%/s` (`RAMPA_DESCIDA_PCT_S = 4`).
4. **Watchdog de sensores**:
   - Após `3` falhas consecutivas de leitura dos sensores de temperatura durante modo `manual` ou `curva`, o serviço devolve imediatamente ambas as ventoinhas ao firmware automático (`pwmN_enable = 2`) e registra o evento.
5. **Suspensão/retomada e queda do serviço**:
   - Ao detectar lacuna de suspensão (`CLOCK_BOOTTIME - CLOCK_MONOTONIC`), `nitrofind` devolve as ventoinhas para `auto` (`pwmN_enable = 2`) de forma conservadora.
   - Em `SIGTERM`/`SIGINT`/erro fatal, o serviço executa `restaurar_automatico()`.
   - Na unit `systemd` (para uso futuro autorizado), `ExecStopPost` executa `nitrofind --restore-auto` garantindo retorno ao firmware mesmo em `SIGKILL`.
6. **Contenção estrita de escrita (`hw_pwm.py`)**:
   - Escrita permitida **exclusivamente** nos 4 arquivos whitelisted (`pwm1`, `pwm2`, `pwm1_enable`, `pwm2_enable`) dentro do `hwmon` cujo `name == "acer"`, com verificação `os.path.realpath` contido em `sys_root` e arquivo regular.

---

## 4. Protocolo Unix Socket (`nitrofind`)

- Transporte: `AF_UNIX` `SOCK_STREAM`, JSON delimitado por `\n` (máx. `4096` bytes por mensagem).
- Caminho padrão (produção futura): `/run/nitrofin/nitrofind.sock` (sobrescrevível por `NITROFIN_SOCKET` para testes isolados).
- Permissão do socket: `0660`, diretório `/run/nitrofin` `0750`, verificação `SO_PEERCRED` exigindo `uid == 0` ou pertencimento a grupo autorizado (`wheel`, `nitrofin` — configurável em testes).
- Comandos permitidos (lista fechada):
  - `ping` → `{ok: true, data: {versao, somente_leitura: false}}`
  - `status` → `{ok: true, data: EstadoControleVentoinhas.to_dict()}`
  - `set_fan_auto` → devolve ao firmware (`pwmN_enable = 2`)
  - `set_fan_max` → máxima rotação (`pwmN_enable = 0`)
  - `set_fan_manual` (`args: {cpu: int, gpu: int}`) → `pwmN_enable = 1` + PWM respeitando `PISO_SEGURANCA`
  - `set_fan_curve` (`args: {preset: str}`, com presets validados `silencioso`, `equilibrado` ou `desempenho`, alinhado a `ProtocoloClienteControle.definir_curva(preset)`) → malha fechada validada + `PISO_SEGURANCA`
  - `restore_auto` → atalho de emergência que limpa emergência/manual/curva e força `pwmN_enable = 2`

---

## 5. Estratégia de empacotamento reversível do serviço (somente simulada na Fase 2A)

- **Painel do usuário**: continua em `~/.local` sem privilégios (inalterado).
- **Serviço privilegiado (`nitrofind`) — fora da árvore imutável**:
  - Código/binário em `/opt/nitrofin` (`/var/opt/nitrofin` no Bluefin LTS 10, `root:root`, `0755`).
  - Unit `systemd` em `/etc/systemd/system/nitrofind.service` com `ExecStopPost=/opt/nitrofin/bin/nitrofind --restore-auto` e hardening (`ProtectSystem=strict`, `ReadWritePaths=/sys/devices/platform/acer-wmi /run/nitrofin`, `NoNewPrivileges=yes`, `PrivateTmp=yes`, `ProtectHome=yes`).
  - Script `scripts/instalar-servico.sh` com `--prefix`, `--systemd-dir`, `--dry-run`, `--uninstall` (executa `--restore-auto` antes de parar e remover tudo, validado primeiro em diretório temporário sem `root`!).
