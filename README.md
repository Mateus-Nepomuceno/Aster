# Aster

Painel GNOME para acompanhar temperaturas, ventoinhas, perfis e bateria em Linux. A interface nativa usa GTK 4 e libadwaita; a telemetria permanece somente leitura.

## Abrir o painel

Na raiz do repositório:

```bash
python3 -B -m aster.ui
```

Para visualizar um cenário de demonstração:

```bash
python3 -B -m aster.ui --simulado gpu_suspensa
```

Dados simulados são identificados na tela. A GPU suspensa e sensores ausentes aparecem como indisponíveis, sem leituras inventadas. O histórico usa somente amostras reais da sessão atual.

## Controle de ventoinhas

O painel pode solicitar o início pontual de `asterd.service` quando há telemetria térmica real, válida e recente. A autenticação Polkit pode ficar pendente; depois da resposta, o painel coleta telemetria e estado do serviço novamente antes de enviar `StartUnit` sem prompt interativo. O serviço não é habilitado no boot. A pré-autorização usa a ação geral `org.freedesktop.systemd1.manage-units` sem detalhes fornecidos pelo aplicativo; o próprio systemd acrescenta `unit` e `verb` ao pedido real de início. Isso não substitui nem restringe as regras Polkit instaladas localmente. O código do Aster só solicita `asterd.service`; erros, simulações e leituras expiradas mantêm o painel em modo somente leitura. A recusa de autorização também preserva esse modo.

Quando o serviço está ativo, controles de ventoinhas usam o contrato de segurança de `asterd`. Fechar a janela não para o serviço. Consulte [a documentação de segurança](docs/validacao-ciclo-2.md) antes de operar o controle.

## Instalação e suporte

O instalador de usuário oferece pré-visualização, instalação, atualização e remoção reversível:

```bash
./scripts/instalar-usuario.sh --dry-run
./scripts/instalar-usuario.sh
./scripts/instalar-usuario.sh --uninstall
```

Aster é um projeto independente da Acer. O escopo de hardware e sistema está em [compatibilidade](docs/compatibilidade-hardware-os.md); detalhes da migração estão em [migração Nitrofin → Aster](docs/migracao-nitrofin-aster.md).
