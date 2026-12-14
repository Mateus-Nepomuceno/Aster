# Contribuindo com o Aster

Obrigado por ajudar a melhorar o Aster. Para mudanças maiores, abra uma issue antes de começar; correções pequenas podem vir diretamente em um pull request.

## Fluxo de trabalho

1. Crie uma branch `feature/<nome>` a partir de `develop`.
2. Mantenha cada pull request focado em uma mudança e descreva o comportamento esperado.
3. Abra o pull request contra `develop`. A branch `main` recebe versões estáveis.
4. Use mensagens de commit claras; Conventional Commits é recomendado, por exemplo `fix(ui): alinhar valor da bateria`.

## Testes e segurança

- Prefira testes com dispositivos e dados simulados; não faça escrita física em hardware durante testes automatizados.
- Não use comandos diretos ao controlador embarcado, não desative proteções térmicas ou Secure Boot e não contorne as permissões do sistema.
- Preserve o modo somente leitura quando o serviço de controle não estiver instalado ou ativo.
- Não inclua em código, logs, capturas ou relatórios números de série, UUIDs, nomes de usuário, hostnames, caminhos pessoais, credenciais ou telemetria identificável.
- Diferencie claramente dados simulados de leituras reais e documente os limites dos testes de hardware.

## Compatibilidade

Declare suporte somente para combinações de hardware e sistema operacional que tenham evidência suficiente. Consulte [Compatibilidade de hardware e sistema](docs/compatibilidade-hardware-os.md) e [Controles e segurança](docs/controle-seguro.md) antes de alterar sensores ou comandos físicos.
