# Atalho opcional da tecla NitroSense

O Aster não registra atalhos GNOME durante a instalação comum. O recurso pode vincular a tecla NitroSense ao Aster quando o GNOME a reconhece como `XF86Launch1`.

> A tecla física ainda não foi confirmada nesta combinação de hardware e sistema. O atalho fica desativado por padrão. Antes de ativá-lo, confirme que a tecla gera `XF86Launch1` na sua sessão GNOME.

Ativar para o usuário atual:

```bash
./scripts/instalar-usuario.sh --enable-nitrosense-shortcut
```

Remover somente esse atalho:

```bash
./scripts/instalar-usuario.sh --disable-nitrosense-shortcut
```

O instalador recusa conflitos com outra tecla `XF86Launch1` e preserva atalhos que não pertencem ao Aster. A instalação comum, a atualização e `--dry-run` não alteram os atalhos do GNOME.

Feche Configurações → Teclado → Atalhos antes de ativar ou desativar o vínculo; reabra depois que o comando terminar. Se o evento da tecla for diferente, não ative este atalho: configure-o manualmente apenas depois de identificar o evento correto. Consulte a [ajuda do GNOME sobre atalhos](https://help.gnome.org/gnome-help/keyboard-shortcuts-set).
