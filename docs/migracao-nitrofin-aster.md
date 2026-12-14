# Migração técnica de Nitrofin para Aster

## Estado desta mudança

O nome de distribuição e pacote Python é `aster`; os pontos de entrada são `aster`, `aster-diag` e `asterd`. O serviço usa `asterd.service`, `/var/opt/aster/bin/asterd`, `ASTER_SOCKET` e `/run/aster/asterd.sock`. O escopo de hardware validado continua sendo somente Acer Nitro AN515-58 com Bluefin LTS 10; a renomeação não amplia compatibilidade.

O diretório `aster/ui/` foi movido preservando o conteúdo, sem rebranding interno. A UI ainda usa imports e identificadores Nitrofin e aponta para `nitrofind.service`; Elisa tratará essa integração separadamente. O pacote shim `nitrofin/`, `diagnostico/nitrofin.py` e os comandos `nitrofin`/`nitrofin-diag` preservam imports e chamadas antigas enquanto essa migração acontece. Código novo deve importar `aster` e usar os pontos de entrada Aster.

## Compatibilidade do serviço antigo

O instalador reconhece somente o layout legado conhecido em `/var/opt/nitrofin`, com manifesto e binário esperados e a unit `nitrofind.service` integralmente igual ao formato permitido. Primeiro prepara e valida os artefatos Aster em staging e publica a nova instalação com `daemon-reload` bem-sucedido. Só então para a unit antiga, confirma `--restore-auto`, desabilita-a e isola os artefatos Nitrofin para remoção. Em falhas de movimentação ou recarga, tenta restaurar a unit e o estado `enabled`/`active` anterior; se a recuperação não for confirmada, retorna erro e mantém os arquivos/backups para recuperação manual. Uma falha em `--restore-auto` deixa o serviço parado por segurança. Units customizadas, symlinks e layouts divergentes são preservados.

Uma instalação nova permanece parada e desabilitada até o usuário iniciar `asterd.service`; a migração não transfere a habilitação nem a atividade anteriores do Nitrofin. `--update` para o Aster, confirma retorno das ventoinhas ao automático e, quando conclui, deixa o daemon parado. Preserva o estado de habilitação no boot que já existia. Se a atualização falhar, tenta restaurar a versão e o estado ativo/habilitado anteriores; se o retorno ao automático não for confirmado, não reinicia o serviço.

As referências `nitrofind.service`, `/var/opt/nitrofin`, `nitrofind` e `/run/nitrofin/nitrofind.sock` no instalador são somente compatibilidade para essa migração; não são defaults Aster. `ServidorSocketNitrofind` e o import shim `nitrofin` também permanecem temporariamente para consumidores antigos. `NITROFIN_SOCKET` não é lido pelo novo cliente/daemon: configurações locais dessa variável precisam migrar para `ASTER_SOCKET`. O grupo `nitrofin` continua autorizado junto a `wheel` para não revogar acesso existente de forma implícita; a mudança desse grupo exige uma migração de permissões separada. O serviço não é habilitado automaticamente em uma instalação nova; `--update` preserva a habilitação já configurada e deixa o daemon parado até nova inicialização manual. A instalação de usuário anterior Nitrofin não é removida automaticamente por esta migração. O helper de atalho `scripts/atalho-gnome.py` ainda guarda o namespace antigo; nenhuma configuração GNOME foi alterada nesta mudança.

## Validação e limites

Esta mudança foi preparada sem instalar, iniciar ou parar serviços e sem acessar hardware ou escrever em sysfs. As verificações relatadas ficam limitadas a sintaxe e análise estática; não demonstram a integração GTK rebatizada, comportamento de instalação real, migração de uma unit ativa ou controle físico.
