<div align="center">

<img src="aster/ui/assets/aster.svg" width="112" alt="Ícone do Aster">

# Aster

<strong>Painel GNOME para acompanhar temperaturas, ventoinhas, perfis e bateria em Linux.</strong><br>
A interface nativa usa GTK 4 e libadwaita; a telemetria permanece somente leitura.

![Sistema Linux](https://img.shields.io/badge/sistema-Linux-5036BD)
![GTK 4 e libadwaita](https://img.shields.io/badge/interface-GTK%204%20%2B%20libadwaita-5036BD)
![Hardware validado](https://img.shields.io/badge/validado-Acer%20AN515--58-5036BD)
[![Licença MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-5036BD)](LICENSE)

[Abrir o painel](#abrir-o-painel) | [Controles de ventoinha](docs/controle-seguro.md) | [Compatibilidade](docs/compatibilidade-hardware-os.md) | [Instalação e suporte](#instalação-e-suporte)

</div>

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

## Prévia do painel

![Aster em tema escuro, com perfil térmico, temperaturas, ventoinhas, histórico e estado do notebook](docs/images/painel-aster.png)

## Controle de ventoinhas

O painel solicita somente `StartUnit("asterd.service", "fail")`, depois de confirmar telemetria térmica real, válida e recente. A chamada permite autorização interativa; o próprio systemd consulta Polkit com os detalhes da unit e do verbo. As regras Polkit instaladas no sistema decidem a autorização efetiva: esses detalhes identificam a solicitação, mas não restringem sozinhos a política do sistema. O serviço não é habilitado no boot. Se a autorização demorar e a telemetria expirar, o serviço pode iniciar em modo automático; o painel mantém os controles bloqueados até uma nova leitura térmica válida e status real confirmado. Simulações, erros e leituras expiradas não habilitam controles. Fechar o painel não para o serviço.

Quando o serviço está ativo, controles de ventoinhas usam o contrato de segurança de `asterd`. Os perfis térmicos Acer também podem ser selecionados pelo serviço quando o kernel os anuncia; isso só fica habilitado com serviço ativo em modo automático e telemetria real recente. O perfil é conferido novamente pelo driver após a escrita. Simulações e serviço antigo mantêm a seleção bloqueada ou retornam erro explícito. Consulte [Controles e segurança](docs/controle-seguro.md) antes de operar o controle.

## Instalação e suporte

O instalador de usuário oferece pré-visualização, instalação, atualização e remoção reversível:

```bash
./scripts/instalar-usuario.sh --dry-run
./scripts/instalar-usuario.sh
./scripts/instalar-usuario.sh --uninstall
```

Aster é um projeto independente da Acer. Consulte [compatibilidade de hardware](docs/compatibilidade-hardware-os.md) e, se a tecla NitroSense tiver sido confirmada como `XF86Launch1`, o [atalho opcional](docs/atalho-nitrosense.md).
