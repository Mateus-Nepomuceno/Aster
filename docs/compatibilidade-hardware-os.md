# Compatibilidade de hardware e sistema operacional

Revisado em 13/12/2026. Este documento separa o que foi observado no equipamento de inferências sobre outros modelos e sistemas. “Não validado” significa que não há evidência suficiente para declarar suporte.

## Matriz de compatibilidade

| Hardware e sistema | Evidência disponível | Declaração do Nitrofin |
|---|---|---|
| Acer Nitro AN515-58 + instalação identificada nos registros como Bluefin LTS 10 | Coleta real sem privilégios de sensores, ventoinhas, bateria e perfis, em modo somente leitura; Secure Boot e `acer_wmi` preservados. | **Única combinação de hardware e sistema validada.** A validação cobre monitoramento e leituras observadas; não valida controle físico de ventoinhas. |
| Outros Acer Nitro, Predator ou modelos Acer | Não há matriz de modelos, mapeamento de canais nem validação de sensores por modelo. | **Não validado; suporte não declarado.** A semelhança de nome ou de geração não garante os mesmos canais, sensores ou comportamento de firmware. |
| Outras versões ou variantes Bluefin | Não há testes integrados por imagem, canal ou kernel. | **Não validado; suporte não declarado.** Isso inclui Bluefin fora de LTS e variantes LTS como HWE ou imagens com drivers adicionais. |
| CentOS Stream instalado diretamente | Nenhuma instalação direta do Nitrofin foi testada. | **Não validado; suporte não declarado.** Compartilhar uma base de pacotes com Bluefin LTS não torna as instalações equivalentes. |

## Escopo exato da validação

Os registros do Ciclo 1 identificam o host testado como Acer Nitro AN515-58 com Bluefin LTS 10 e registram o kernel `7.2.11-300.fc45.x86_64`. Eles não registram a referência OCI ou o canal exato da imagem. As páginas atuais do Bluefin distinguem imagens LTS e LTS HWE; por isso, esta evidência vale para a instalação observada nos registros, não para todas as variantes que usam o nome Bluefin LTS.

O [Bluefin LTS](https://docs.projectbluefin.io/lts/) é uma imagem mantida pelo projeto Bluefin e baseada em CentOS Stream 10; a documentação oficial também trata a família Bluefin baseada em Fedora e a família Bluefin LTS baseada em CentOS como imagens distintas, com migração entre famílias não suportada. A documentação de [CentOS Stream](https://docs.centos.org/centos-stream-docs/) descreve uma distribuição própria e seu ciclo de desenvolvimento e publicação. Portanto, uma instalação direta de CentOS Stream requer validação independente: ela não é automaticamente coberta pelo teste feito sobre a imagem Bluefin LTS.

## Inicialização da interface não comprova suporte de hardware

O painel GNOME pode abrir se o ambiente de usuário oferecer Python, GTK 4 e libadwaita compatíveis. Isso comprova apenas que o programa e sua interface iniciam naquele ambiente. Não comprova que o kernel expõe `hwmon` do Acer, que `acer_wmi` está presente, que os canais têm o mapeamento esperado ou que leituras e permissões funcionam naquele modelo.

Do mesmo modo, uma leitura de `pwmN_enable` ou a detecção dos arquivos PWM apenas identifica informação exposta por `sysfs`; não valida a escrita nem o efeito físico da ventoinha. A disponibilidade da UI, a compatibilidade de leitura e a compatibilidade de controle são afirmações diferentes, e cada uma exige evidência própria.

## Limites de segurança que permanecem

- **Ciclo 1:** monitoramento local sem privilégios e somente leitura. Não altera perfis, ventoinhas, bateria, RGB ou arquivos de sistema.
- **Ciclo 2, Fase 2A:** motor de controle, protocolo e serviço avaliados por testes simulados. Não houve teste físico de escrita nem instalação/ativação do serviço no host.
- **Fase 2B:** qualquer controle físico de ventoinha e instalação real do serviço continuam bloqueados até autorização explícita de Mateus, revisão de segurança e plano de interrupção e reversão, conforme [validação do Ciclo 2](validacao-ciclo-2.md).
- O controle automático do firmware, o driver nativo `acer_wmi` e Secure Boot devem permanecer preservados. Ausência de leitura ou de arquivo não deve ser interpretada como suporte.

## Registro que fundamenta a combinação validada

As evidências e limitações do host AN515-58 estão nos relatórios de [validação do Ciclo 1](validacao-ciclo-1.md) e [validação do Ciclo 2](validacao-ciclo-2.md). O primeiro registra a coleta real de sensores e perfis; o segundo limita a Fase 2A à simulação e mantém a validação física da Fase 2B bloqueada. A leitura de GPU ativa, atualizações de imagem, outros modelos e outras distribuições permanecem fora da evidência publicada nesses relatórios.
