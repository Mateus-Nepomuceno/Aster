# Compatibilidade de hardware e sistema operacional

Revisado em 13/12/2026. O projeto passou a se chamar Aster; referências a Nitrofin nos relatórios de Ciclo 1/2 são históricas. Este documento separa observações do equipamento de inferências sobre outros modelos e sistemas. “Não validado” significa que não há evidência suficiente para declarar suporte.

## Matriz de compatibilidade

| Hardware e sistema | Evidência disponível | Declaração do Aster |
|---|---|---|
| Acer Nitro AN515-58 + instalação identificada nos registros como Bluefin LTS 10 | Coleta real somente leitura e um ensaio real reportado de Máximo por 5 s, com aumento de RPM e retorno confirmado a `auto`. | **Única combinação de hardware e sistema validada.** O ensaio valida apenas essa execução curta e sua restauração; não valida controle manual, curvas ou operação prolongada. |
| Outros Acer Nitro, Predator ou modelos Acer | Não há matriz de modelos, mapeamento de canais nem validação de sensores por modelo. | **Não validado; suporte não declarado.** A semelhança de nome ou de geração não garante os mesmos canais, sensores ou comportamento de firmware. |
| Outras versões ou variantes Bluefin | Os registros não identificam a referência OCI nem o canal da imagem usada no host validado. | **Cobertura de `lts` versus `lts-hwe` indeterminada.** Não há evidência para declarar suporte geral a outras versões, imagens ou famílias Bluefin. |
| CentOS Stream instalado diretamente | Nenhuma instalação direta do Nitrofin foi testada. | **Não validado; suporte não declarado.** Compartilhar uma base de pacotes com Bluefin LTS não torna as instalações equivalentes. |

## Escopo exato da validação

Os registros identificam o host como Acer Nitro AN515-58 com Bluefin LTS 10 e anotam o kernel `7.2.11-300.fc45.x86_64`. Eles não preservam a referência OCI nem o canal exato da imagem. Como a documentação atual do Bluefin distingue `lts` de `lts-hwe`, esses dados não permitem determinar qual variante estava instalada nem atribuir a evidência exclusivamente a uma delas. A validação refere-se ao host e ao sistema identificados nos registros; a cobertura da variante OCI específica permanece indeterminada.

O [Bluefin LTS](https://docs.projectbluefin.io/lts/) é uma imagem mantida pelo projeto Bluefin e baseada em CentOS Stream 10; a documentação oficial também trata a família Bluefin baseada em Fedora e a família Bluefin LTS baseada em CentOS como imagens distintas, com migração entre famílias não suportada. O [projeto CentOS](https://www.centos.org/centos-stream/) descreve CentOS Stream como uma distribuição própria e seu posicionamento no ecossistema RHEL. Portanto, uma instalação direta de CentOS Stream requer validação independente: ela não é automaticamente coberta pelo teste feito sobre a imagem Bluefin LTS.

## Inicialização da interface não comprova suporte de hardware

O painel GNOME pode abrir se o ambiente de usuário oferecer Python, GTK 4 e libadwaita compatíveis. Isso comprova apenas que o programa e sua interface iniciam naquele ambiente. Não comprova que o kernel expõe `hwmon` do Acer, que `acer_wmi` está presente, que os canais têm o mapeamento esperado ou que leituras e permissões funcionam naquele modelo.

Do mesmo modo, uma leitura de `pwmN_enable` ou a detecção dos arquivos PWM apenas identifica informação exposta por `sysfs`; não valida a escrita nem o efeito físico da ventoinha. A disponibilidade da UI, a compatibilidade de leitura e a compatibilidade de controle são afirmações diferentes, e cada uma exige evidência própria.

## Limites de segurança que permanecem

- **Ciclo 1:** monitoramento local sem privilégios e somente leitura. Não altera perfis, ventoinhas, bateria, RGB ou arquivos de sistema.
- **Ciclo 2, Fase 2A:** motor, protocolo e serviço foram avaliados por testes simulados; essa evidência não é ensaio físico.
- **Ensaio posterior de Fase 2B:** a coordenação reportou uma única execução real de Máximo por 5 s no AN515-58. O ensaio não libera outros modos, duração, modelos, sistemas ou operações futuras.
- **Serviço:** a coordenação reportou instalação em `/var/opt/nitrofin`; a última observação disponível informa o serviço inativo/desabilitado. Essa atualização documental não reconsultou o host.
- Qualquer novo teste físico requer autorização explícita de Mateus, revisão de segurança e plano de interrupção e reversão, conforme [validação do Ciclo 2](validacao-ciclo-2.md).
- O controle automático do firmware, o driver nativo `acer_wmi` e Secure Boot devem permanecer preservados. Ausência de leitura ou de arquivo não deve ser interpretada como suporte.

O ensaio físico está registrado aqui com base no relato da coordenação, recebido em 13/12/2026; seus registros brutos não foram anexados nem rechecados por Davi. Os valores são apresentados como observação real reportada, não como resultado simulado ou verificação independente.

## Registro que fundamenta a combinação validada

As evidências e limitações do host AN515-58 estão nos relatórios de [validação do Ciclo 1](validacao-ciclo-1.md) e [validação do Ciclo 2](validacao-ciclo-2.md). O segundo mantém os resultados simulados da Fase 2A separados do ensaio físico curto posterior. A leitura de GPU ativa, atualizações de imagem, outros modelos e outras distribuições permanecem fora da evidência publicada nesses relatórios.
