# Nitrofin

**Decisão de 12/12/2026** — adaptar o [Nitro Control de thomasmartinoa](https://github.com/thomasmartinoa/nitro-control) ao Acer Nitro AN515-58 no Bluefin LTS. Começar pelo monitoramento e pelo empacotamento. Uma instalação reversível do projeto original pode dispensar o desenvolvimento de um gerenciador novo.

Este pacote contém o diagnóstico em português e os testes. O aplicativo gráfico e os controles físicos ainda estão em avaliação.

## Conferir o notebook agora

Na pasta deste arquivo, execute como usuário comum, sem instalar pacotes.

```bash
python3 -B diagnostico/nitrofin.py
```

O programa imprime uma amostra dos sensores, ventoinhas e perfis. Ele não envia dados, não altera a rotação e não instala serviços. Para executar os testes com dados fictícios, use o comando abaixo. Os testes criam uma pasta temporária junto ao código e a removem ao terminar.

```bash
python3 -B -m unittest discover -s diagnostico -v
```

## O que foi verificado no Acer

Máquina com Bluefin LTS 10, base CentOS, kernel 7.2.11-300.fc45.x86_64, BIOS V2.21, Intel UHD e GeForce RTX 3050 Mobile. Secure Boot ativo. A área /usr/local está montada somente para leitura. Python 3, GTK 4, libadwaita e Cairo estão disponíveis.

| Função | Evidência em 12/12 | O que ainda falta |
|---|---|---|
| Ventoinhas | O Nitro Control leu 3.658 e 4.109 RPM em modo automático em uma amostra. O driver expõe dois canais de controle. | Validar mudança física e recuperação segura em teste autorizado. |
| Temperaturas | Na mesma amostra, processador a 74 °C e sistema a 64 °C. A GPU estava suspensa, sem temperatura válida. | Conferir a leitura quando a GPU já estiver ativa. |
| Modos térmicos | O driver Acer anunciou low-power, quiet, balanced, balanced-performance e performance. O perfil ativo era balanced. | Verificar a troca, os nomes na interface e a reversão. |
| Energia do sistema | TuneD ofereceu três perfis por D-Bus. O aplicativo não reconheceu o serviço pelo utilitário powerprofilesctl, ausente aqui. | Evitar alterações concorrentes entre o aplicativo e o GNOME. |
| Bateria e teclado | A carga é legível. O aplicativo não encontrou ajuste de limite de carga nem iluminação RGB. | Confirmar suporte antes de oferecer controles. |
| Interface | As bibliotecas e o módulo gráfico puderam ser importados. | Abrir e validar a janela em sessão GNOME. |

As leituras oscilam com o uso. Uma medição isolada não estabelece um diagnóstico térmico. O teste do [código original](https://github.com/thomasmartinoa/nitro-control/tree/373b745895cf58c16dd424c133eaa3bf9d99843d) usou os comandos de consulta info, status e profile sem argumentos de alteração. O processo foi isolado da rede, com os sensores somente para leitura e sem o serviço privilegiado. Os 34 testes do projeto passaram com hardware simulado após incluir uma identidade fictícia de usuário e grupo no ambiente isolado para o teste de permissões.

## Por que adaptar

- O [Div Acer Manager Max](https://github.com/PXDiv/Div-Acer-Manager-Max/blob/main/Compatibility.md) inclui o AN515-58. A lista de distribuições testadas cita Ubuntu e Kubuntu. A causa específica da falha anterior no Bluefin permanece desconhecida.
- O [instalador do Nitro Control](https://github.com/thomasmartinoa/nitro-control/blob/373b745895cf58c16dd424c133eaa3bf9d99843d/install.sh) admite outro prefixo. A opção padrão usa /usr/local. Avaliar instalação de usuário para o painel e, se necessário, uma área sob /opt com propriedade administrativa para o serviço. Confirmar descoberta do atalho no GNOME e remoção limpa antes de instalar na máquina real. O [guia do Bluefin](https://docs.projectbluefin.io/administration/) descreve a preferência por preservar a imagem do sistema.
- O [acerctl](https://github.com/FnnDK/acerctl/blob/main/packaging/install.sh) oferece pacotes para Bluefin baseado em Fedora. O instalador exige a versão RPM do Fedora, ausente neste [Bluefin LTS](https://docs.projectbluefin.io/lts/) baseado em CentOS. O [ASense](https://github.com/fladirm/asense/blob/main/install.sh) instala arquivos em /usr, protegido aqui.

## Trabalho da equipe

| Responsável | Primeira entrega proposta | Critério de aceite |
|---|---|---|
| Nina | Comparar o pacote original com uma adaptação mínima em ambiente descartável. | Abrir, fechar, atualizar e remover o painel sem alterar a imagem do sistema. |
| Davi | Adaptador de sensores Acer e integração com TuneD. | Descobrir os canais por nome, distinguir perfis de energia e térmicos e tratar leitura ausente. |
| Elisa | Painel em português para GNOME com GTK 4 e libadwaita. | Exibir medições reais sem serviço ou permissão administrativa, sem inventar temperaturas. |
| Hugo | Testes independentes de permissões, perda de sensores, suspensão e falha do serviço. | Separar evidências reais e simuladas. Bloquear qualquer controle sem recuperação comprovada. |

Nina coordena o escopo. Davi e Elisa podem avançar em paralelo após combinar o formato das leituras. Hugo pode validar os casos de falha desde o início. O primeiro teste de alteração real exige decisão específica de Mateus sobre o que mudar e como voltar ao estado original. Manter o driver nativo e o Secure Boot.

## Créditos

O leitor local segue a identificação dos canais do [módulo hw.py](https://github.com/thomasmartinoa/nitro-control/blob/373b745895cf58c16dd424c133eaa3bf9d99843d/nitrocontrol/hw.py) e preserva o aviso da licença MIT no próprio arquivo. Nitrofin é um nome de trabalho independente da Acer.
