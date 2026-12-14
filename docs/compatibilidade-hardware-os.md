# Compatibilidade de hardware e sistema

Esta tabela descreve somente combinações com evidência disponível. A interface abrir em outro computador não significa que os sensores ou controles sejam compatíveis.

| Hardware e sistema | O que foi observado | Limites |
|---|---|---|
| Acer Nitro AN515-58 com Bluefin LTS 10 | Leitura local de sensores e ventoinhas. Há relato de um ensaio de Máximo por 5 segundos, com aumento de RPM e retorno ao automático. | É a única combinação documentada. O ensaio curto não valida controle manual, curvas nem uso prolongado. A variante exata da imagem Bluefin não foi registrada. |
| Outros modelos Acer, outras distribuições ou versões do Bluefin | Sem validação suficiente. | Suporte não declarado; nomes de modelo ou base de pacotes parecidos não garantem os mesmos sensores e controles. |

## Leituras indisponíveis

A GPU dedicada pode entrar em suspensão para economizar energia. Nessa condição, sua temperatura aparece como indisponível até uma coleta válida voltar. O Aster não acorda a GPU nem reutiliza valores antigos. A ausência de leitura não significa, por si só, defeito no sensor.

## Sobre os controles

Leitura de temperatura e RPM não comprova que um controle físico seja seguro ou compatível. Os comandos de ventoinha dependem do serviço e só ficam disponíveis com telemetria recente, estado do serviço confirmado e suporte anunciado pelo driver. Consulte [Controles e segurança](controle-seguro.md) antes de usá-los.
