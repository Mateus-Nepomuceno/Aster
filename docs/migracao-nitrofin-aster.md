# Migração técnica de Nitrofin para Aster

## Estado desta mudança

O nome de distribuição e pacote Python é `aster`; os pontos de entrada são `aster`, `aster-diag` e `asterd`. O serviço usa `asterd.service`, `/var/opt/aster/bin/asterd`, `ASTER_SOCKET` e `/run/aster/asterd.sock`. O escopo de hardware validado continua sendo somente Acer Nitro AN515-58 com Bluefin LTS 10; a renomeação não amplia compatibilidade.

O diretório `aster/ui/` foi movido preservando o conteúdo, sem rebranding interno. A UI ainda usa imports e identificadores Nitrofin e aponta para `nitrofind.service`; Elisa tratará essa integração separadamente. O pacote shim `nitrofin/`, `diagnostico/nitrofin.py` e os comandos `nitrofin`/`nitrofin-diag` preservam imports e chamadas antigas enquanto essa migração acontece. Código novo deve importar `aster` e usar os pontos de entrada Aster.

## Compatibilidade do serviço antigo

O instalador do serviço reconhece somente o layout legado conhecido em `/var/opt/nitrofin`, com manifesto exato, binário esperado e unit `nitrofind.service` correspondente. Antes de remover os artefatos, ele solicita a parada, confirma que a unit não está ativa, executa `--restore-auto`, exige sucesso, desabilita a unit e recarrega systemd. Se a confirmação de automático ou qualquer validação falhar, preserva os arquivos antigos e não instala a nova unit. Não remove units customizadas, symlinks nem layouts divergentes.

As referências `nitrofind.service`, `/var/opt/nitrofin`, `nitrofind` e `/run/nitrofin/nitrofind.sock` no instalador são somente compatibilidade para essa migração; não são defaults Aster. `ServidorSocketNitrofind` e o import shim `nitrofin` também permanecem temporariamente para consumidores antigos. `NITROFIN_SOCKET` não é lido pelo novo cliente/daemon: configurações locais dessa variável precisam migrar para `ASTER_SOCKET`. O grupo `nitrofin` continua autorizado junto a `wheel` para não revogar acesso existente de forma implícita; a mudança desse grupo exige uma migração de permissões separada. A unit Aster não é habilitada no boot pelo instalador; o início é uma ação manual separada. A instalação de usuário anterior Nitrofin não é removida automaticamente por esta migração. O helper de atalho `scripts/atalho-gnome.py` ainda guarda o namespace antigo; nenhuma configuração GNOME foi alterada nesta mudança.

## Validação e limites

Esta mudança foi preparada sem instalar, iniciar ou parar serviços e sem acessar hardware ou escrever em sysfs. As verificações relatadas ficam limitadas a sintaxe e análise estática; não demonstram a integração GTK rebatizada, comportamento de instalação real, migração de uma unit ativa ou controle físico.
