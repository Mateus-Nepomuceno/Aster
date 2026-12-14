# Controles e segurança

O painel continua mostrando leituras sem o serviço de controle. O serviço `asterd` é necessário apenas para os comandos físicos de ventoinha e de perfil térmico; sua autorização depende da política Polkit instalada no computador.

## Perfis térmicos

O Aster solicita um perfil anunciado pelo driver Acer e só atualiza o destaque depois que uma nova leitura confirma o perfil ativo. Se houver erro, timeout ou divergência, a interface informa que a alteração não foi confirmada. O nome do perfil não garante uma temperatura ou rotação específica: o firmware decide como aplicar cada modo.

O perfil térmico Acer e o perfil de energia do sistema são controles diferentes. Um pode estar disponível sem o outro.

## Ventoinhas

Os modos disponíveis dependem do serviço e do hardware: automático, máximo, manual ou curva térmica. Os controles manuais exigem telemetria térmica real, recente e válida. Enquanto uma leitura, comando ou confirmação estiver pendente, o Aster bloqueia novas ações. Falta de sensor, serviço inativo, acesso negado ou estado não confirmado também mantém os comandos bloqueados.

O modo automático devolve o controle ao firmware. Use **Restaurar automático** para solicitá-lo; confira na interface se o estado foi confirmado. Não interprete uma seleção visual como confirmação física.

## Limites

- A GPU dedicada pode suspender-se para economizar energia. O Aster não a acorda nem apresenta uma temperatura antiga como atual.
- Secure Boot e o driver nativo `acer_wmi` devem permanecer ativos. O Aster não usa acesso direto ao controlador embarcado.
- A única combinação de hardware/sistema documentada está em [Compatibilidade](compatibilidade-hardware-os.md). Compatibilidade de leitura não comprova segurança de outros modos de controle nem uso prolongado.
- O instalador de usuário não instala nem inicia o serviço. O serviço é opcional para monitoramento; controles físicos exigem uma instalação administrativa separada.
