# Atalho opcional da tecla NitroSense

O instalador não registra atalhos GNOME durante a instalação comum. Depois que a tecla física for confirmada em uma sessão do Mateus, o vínculo opcional pode ser ativado com:

```bash
./scripts/instalar-usuario.sh --enable-nitrosense-shortcut
```

O comando grava apenas um atalho personalizado do GNOME para o usuário atual. Ele recusa conflito com outro atalho `XF86Launch1`, preserva caminhos existentes e cria um marcador de propriedade Nitrofin. Para remover somente esse vínculo:

```bash
./scripts/instalar-usuario.sh --disable-nitrosense-shortcut
```

`--uninstall` também o remove quando o marcador Nitrofin existe. Se o usuário tiver editado a entrada depois da instalação, a remoção aborta para preservar a alteração. Instalação normal, `--dry-run` e atualização não alteram GSettings.

## Estado da validação

- **Leitura local estática:** o hwdb associa a tecla ao símbolo `KEY_PROG1`/`XF86Launch1`; o XKB lista esse keysym, e a leitura de Davi encontrou a capacidade `KEY_PROG1` em Acer WMI.
- **Ainda não validado:** não foi capturado um pressionamento da tecla física chegando à sessão GNOME. Portanto, o vínculo fica desativado por padrão; não use a opção de ativação antes dessa confirmação.
- **API usada:** o atalho personalizado do GNOME usa a lista `custom-keybindings` e uma entrada relocatable do schema `org.gnome.settings-daemon.plugins.media-keys`. O instalador só escreve essas preferências no comando explícito de opt-in.

Se o evento não chegar como `XF86Launch1`, não tente listener, daemon ou remapeamento global. Use as Configurações do GNOME → Teclado → Atalhos personalizados somente após identificar o evento correto. Consulte a [Ajuda do GNOME sobre atalhos](https://help.gnome.org/gnome-help/keyboard-shortcuts-set).
