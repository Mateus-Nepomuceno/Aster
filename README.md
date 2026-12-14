# Aster

Monitor local para o **Acer Nitro AN515-58** no **Bluefin LTS 10** (GNOME / GTK 4 + libadwaita).

O pacote, os executáveis e o serviço estão sendo renomeados de Nitrofin para Aster. Os relatórios de Ciclo 1/2 preservam o nome Nitrofin como registro histórico; veja [a nota de migração](docs/migracao-nitrofin-aster.md). A interface GTK ainda contém nomes internos antigos e será atualizada em uma entrega separada.

> **Escopo histórico da versão `v0.1.0` (Ciclo 1)**: o monitor original atuava sem privilégios e em modo somente leitura. O serviço Aster atual é uma instalação privilegiada separada, opcional e não habilitada automaticamente no boot. As restrições continuam: Secure Boot e o driver nativo `acer_wmi` são preservados; a migração e a reversão só prosseguem após confirmação de retorno ao automático.

## Executar agora (sem instalar)

Como usuário comum, na raiz deste repositório:

```bash
# Painel gráfico GNOME com leitura real dos sensores e TuneD
python3 -B -m aster.ui

# Painel gráfico com dados simulados (cenários: normal, gpu_suspensa, sensores_ausentes, conflito_energia, leitura_invalida)
python3 -B -m aster.ui --simulado gpu_suspensa

# Diagnóstico rápido em terminal (somente leitura)
python3 -B diagnostico/aster.py
```

### Serviço de controle de ventoinhas (versão de desenvolvimento)

O serviço chama-se `asterd.service`, executa `/var/opt/aster/bin/asterd` e usa `/run/aster/asterd.sock`. Quando instalado, pode ser iniciado sob demanda com `systemctl start asterd.service`; isso não o habilita no boot. A UI só deve habilitar controles depois de confirmar o socket e o estado retornado. A integração GTK ainda contém chamadas antigas a `nitrofind.service` e será ajustada separadamente; até lá, não presuma que a solicitação de início da UI alcança `asterd`.

Ao iniciar, o daemon solicita o modo automático do firmware como estado seguro inicial. Fechar a janela não para o serviço; ele permanece ativo até ser parado pelo usuário ou pelo sistema. Se um modo manual estiver aplicado, ele permanece sob controle do daemon mesmo com a janela fechada. O botão **Restaurar automático** devolve o controle ao firmware; parar o serviço com `systemctl stop asterd.service` também executa a restauração da unit.

## Rodar a suíte de testes

```bash
python3 -B -m unittest discover -s diagnostico -v
python3 -B -m unittest discover -s tests -v
```

## Empacotamento reversível em espaço de usuário

O instalador opera sem `root`, recusa prefixos sob `/usr`, `/usr/local`, `/etc` ou `/lib`, e remove todos os artefatos (inclusive caches de atalho e ícone quando vazios) com `--uninstall`:

```bash
# Pré-visualizar sem alterar nada
./scripts/instalar-usuario.sh --dry-run

# Instalar em ~/.local (ou informe --prefix /caminho/descartavel)
./scripts/instalar-usuario.sh

# Atualizar instalação existente
./scripts/instalar-usuario.sh --update

# Remover completamente (reversão limpa)
./scripts/instalar-usuario.sh --uninstall
```

## Evidências da versão `v0.1.0`

- **Observação real (Acer Nitro AN515-58 • Bluefin LTS 10 • kernel `7.2.11-300.fc45.x86_64` • BIOS `V2.21` • Secure Boot ativo)**:
  - Leitura real sem privilégios de CPU, Sistema, GPU dedicada (tanto suspensa quanto ativa a `66 °C` sem inventar `0 °C`), duas ventoinhas (`auto`), bateria/AC, perfil térmico Acer (`acer-wmi`: `low-power`, `quiet`, `balanced`, `balanced-performance`, `performance`) e perfil de energia do sistema via **TuneD** por D-Bus (`tuned-ppd`, sem depender de `powerprofilesctl`).
  - RGB de 4 zonas e limite de carga aparecem como `não detectado` com `acer_wmi` nativo e não expõem controles.
  - Nenhum número de série, UUID ou identificador pessoal é coletado ou exibido.
- **Resultado simulado**: `79/79` testes passando (`3` em `diagnostico/` + `76` em `tests/`, incluindo `35` testes independentes de segurança, privacidade, política AST somente leitura, bordas de sensores/symlinks e reversão limpa da instalação em prefixo descartável).
- **Ensaio físico posterior ao Ciclo 1**: a coordenação reportou um único teste autorizado de Máximo por 5 s no AN515-58, com aumento de RPM e retorno confirmado a `auto`; isso não faz parte do monitor `v0.1.0` e não valida modos manuais, curvas ou uso prolongado. Os detalhes e a origem do relato estão em [docs/validacao-ciclo-2.md](docs/validacao-ciclo-2.md).
- **Ainda sem validação**: inspeção visual interativa prolongada, suspensão/retomada real, GPU ativa após esse ensaio, outros modos ou ensaios físicos, outros modelos Acer e outros sistemas. Qualquer novo teste físico requer autorização específica, revisão de segurança e plano de interrupção e reversão. RGB e limite de carga continuam sem suporte detectado.

## Documentação e governança

- Compatibilidade de hardware e sistema operacional, com os limites de suporte: [docs/compatibilidade-hardware-os.md](docs/compatibilidade-hardware-os.md)
- Decisão técnica (`nitro-control` vs. adaptação mínima) e contrato v1.0: [docs/arquitetura-ciclo-1.md](docs/arquitetura-ciclo-1.md)
- Roadmap do Ciclo 1: [docs/roadmap.md](docs/roadmap.md)
- Relatório independente de segurança e critérios de liberação: [docs/validacao-ciclo-1.md](docs/validacao-ciclo-1.md)
- Fluxo Gitflow e padrões de commit: [CONTRIBUTING.md](CONTRIBUTING.md)

## Créditos e licença

O mapeamento de canais `sysfs`/`hwmon` e `platform-profile` segue a descoberta do [Nitro Control de thomasmartinoa](https://github.com/thomasmartinoa/nitro-control/blob/373b745895cf58c16dd424c133eaa3bf9d99843d/nitrocontrol/hw.py), preservando os créditos e a [licença MIT](LICENSE). Aster é um projeto independente da Acer.
