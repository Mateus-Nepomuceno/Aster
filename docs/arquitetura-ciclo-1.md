# Arquitetura e Decisão Técnica — Ciclo 1

## 1. Avaliação do Nitro Control original vs. adaptação mínima

Verificação realizada no commit `373b745895cf58c16dd424c133eaa3bf9d99843d` do [Nitro Control](https://github.com/thomasmartinoa/nitro-control) (licença MIT) em confronto com o ambiente real do Acer Nitro AN515-58 no Bluefin LTS 10:

| Critério | Nitro Control original | Impacto no Bluefin LTS 10 | Decisão no Nitrofin |
|---|---|---|---|
| Instalador (`install.sh`) | Exige `root`/`sudo`, grava em `/usr/local`, cria serviço `systemd` em `/etc/systemd/system` e oferece driver DKMS `linuwu_sense`. | `/usr/local` é somente leitura nesta imagem; Secure Boot ativo impede DKMS sem assinatura; serviço privilegiado não está autorizado no Ciclo 1. | Criar empacotamento de usuário reversível (`~/.local`) sem privilégios e sem serviço no Ciclo 1. |
| Descoberta de sensores (`hw.py`) | Lê `/sys/class/hwmon` (`name == acer`), `/sys/class/platform-profile` (`name == acer-wmi`), `/sys/class/power_supply` e PCI `runtime_status` da dGPU. | Funciona em modo leitura no AN515-58 (confirmado no diagnóstico real). | Reaproveitar o mapeamento comprovado de caminhos sysfs com créditos e licença MIT preservados. |
| Energia do sistema (TuneD) | Detecta apenas o binário `powerprofilesctl`. | `powerprofilesctl` está ausente no Bluefin LTS 10; o sistema usa `tuned-adm` e D-Bus (`tuned-ppd`). | Implementar leitura de TuneD via D-Bus / `tuned-adm` (somente leitura) distinguindo perfil de energia do GNOME e perfil térmico Acer. |
| Interface gráfica (`gui/app.py`) | Interface em inglês acoplada ao socket do daemon privilegiado `nitro-controld` e com controles de escrita expostos. | Não atende uso sem serviço/privilégios nem interface em português brasileiro com separação clara entre leitura real, simulada e indisponível. | Construir painel enxuto em GTK 4 + libadwaita em pt-BR operando diretamente sobre o contrato de leitura (real ou fictício), sem daemon. |
| RGB e limite de carga | Depende de `linuwu_sense` ou `charge_control_end_threshold`. | Ambos `não detectado` na amostra real com `acer_wmi` nativo. | Manter apenas status informativo ("não detectado"), sem controles de escrita. |

### Conclusão
O Nitro Control original não atende diretamente no Bluefin LTS 10 sem violar a imagem imutável, o fluxo sem privilégios ou a compatibilidade com TuneD. A menor mudança que resolve o uso real com segurança é **reaproveitar a lógica de descoberta sysfs (MIT, com créditos)** em um pacote modular próprio (**Nitrofin**), começando no Ciclo 1 pelo **painel de monitoramento somente leitura em pt-BR**, **adaptador Linux + TuneD sem escrita**, **suíte independente de segurança/reversão** e **empacotamento reversível em área de usuário**.

---

## 2. Contrato compartilhado (v1.0)

Definido em [`nitrofin/contrato.py`](../nitrofin/contrato.py), com fixtures paralelas em [`nitrofin/ficticio.py`](../nitrofin/ficticio.py).

- **Fonte única de verdade**: `SnapshotSistema` representa uma coleta instantânea imutável (`frozen=True`).
- **Distinção explícita de evidência**:
  - `origem`: `"real"` ou `"simulado"`.
  - `somente_leitura`: sempre `True` no Ciclo 1.
  - Sensores/ventoinhas nunca inventam `0 °C` ou valores artificiais: usam `disponivel=False`, valor `None` e `motivo_indisponivel` legível em português.
- **Separação entre perfis**:
  - `perfil_termico`: estado do firmware/driver (`acer-wmi` ou `acpi`).
  - `energia_sistema`: estado do gerenciador de energia do sistema (`tuned-ppd` / `tuned`), com campo `conflito_potencial` para alertar sobre divergências sem escrever nada.
- **Privacidade**: `IdentificacaoEquipamento` expõe apenas fabricante, modelo, BIOS, kernel, presença de `acer_wmi` e status de Secure Boot — jamais números de série, UUIDs ou identificadores pessoais.

---

## 3. Estratégia de empacotamento reversível (Ciclo 1)

- **Escopo**: somente usuário (`~/.local` ou prefixo customizável para ambiente descartável em testes).
- **Arquivos instalados (quando aprovado para teste/uso)**:
  - Pacote em `<prefix>/lib/nitrofin`
  - Executáveis em `<prefix>/bin/nitrofin` e `<prefix>/bin/nitrofin-diag`
  - Atalho GNOME em `<prefix>/share/applications/io.github.mateusnepomuceno.Nitrofin.desktop`
  - Ícone em `<prefix>/share/icons/hicolor/scalable/apps/io.github.mateusnepomuceno.Nitrofin.svg`
- **Sem gravação** em `/usr`, `/usr/local`, `/etc/systemd/system` ou módulos do kernel.
- **Remoção completa**: script de instalação suporta `--uninstall` removendo exatamente o manifesto instalado, validado primeiro em diretório descartável (`HOME` / `XDG_DATA_HOME` temporários).
- **Serviço privilegiado futuro (fora do Ciclo 1)**: caso um ciclo posterior autorize escrita física, será avaliado separadamente sob `/opt/nitrofin` (fora da árvore imutável `/usr`) com política mínima de permissões e aprovação prévia de Mateus.
