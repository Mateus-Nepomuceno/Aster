# Validação Independente de Segurança e Qualidade — Ciclo 1

- **Versão / base avaliada**: `0.1.0-dev` (contrato `v1.0`, commit base `8d17506` em `develop`)
- **Branch de validação**: `feature/validacao-seguranca-ciclo-1`
- **Responsável pela validação independente**: Hugo (Qualidade e segurança térmica)
- **Ambiente alvo**: Acer Nitro AN515-58 • Bluefin LTS 10
- **Escopo da rodada atual (1ª rodada — pré-integração)**: contrato (`nitrofin/contrato.py`), provedor simulado (`nitrofin/ficticio.py`), diagnóstico local (`diagnostico/nitrofin.py`), metadados (`pyproject.toml`) e política somente leitura do repositório.
- **Modo de operação no computador real**: estritamente somente leitura. Nenhum serviço foi instalado, nenhum perfil foi alterado, nenhuma ventoinha foi controlada e nenhum arquivo foi gravado fora do worktree ou de diretórios temporários descartados ao final dos testes.

---

## 1. Separação rigorosa das evidências

### 1.1 Observação real (somente leitura no AN515-58 / Bluefin LTS 10)
Verificações executadas diretamente no notebook real sem elevação de privilégios e sem escrita:
- **Sistema imutável**: `findmnt -T /usr` e `findmnt -T /usr/local` confirmaram ambos sob montagem `overlay` com opção `ro,nodev,relatime,seclabel` (`/usr` e `/usr/local` somente leitura).
- **Segurança de boot e kernel**: `mokutil --sb-state` retornou `SecureBoot enabled`; `uname -r` retornou `7.2.11-300.fc45.x86_64`.
- **Leitura real via `python3 -B diagnostico/nitrofin.py`**:
  - Equipamento: `Acer Nitro AN515-58` (sem emissão de serial ou UUID).
  - CPU: `65 °C` e ventoinha `3260 rpm`.
  - GPU: `Temperatura indisponível` (GPU dedicada suspensa, sem exibir `0 °C`) e ventoinha `3750 rpm`.
  - Sistema: `63 °C`.
  - Perfil térmico (Acer): `balanced`; anunciados: `low-power · quiet · balanced · balanced-performance · performance`.
  - RGB de quatro zonas (Linuwu): `não detectado`; Limite de carga: `não detectado`.
  - Nota: medições pontuais oscilam com a carga e não substituem validação contínua; corroboram a amostra inicial de 12/12 registrada no `README.md`.

### 1.2 Resultado simulado (suíte independente em ambiente isolado)
Executado com `python3 -B -m unittest discover -s tests/seguranca -v` (25 testes ativos aprovados; 3 ganchos condicionais da 2ª rodada corretamente pulados até a integração em `develop`), usando árvores `/sys` temporárias descartadas automaticamente via `TemporaryDirectory`:
- Identificação dinâmica de `hwmon` e `platform-profile` com índices altos/variáveis (`hwmon27`, `platform-profile-11`) e sensores distratores ignorados.
- Ausência total de `hwmon/acer`, `platform-profile`, `firmware/acpi`, DMI e bateria sem exceções.
- GPU suspensa (`temp2_input=0` ou arquivo ausente) nunca exibida como `0 °C`; `fan2_input=0` preservado como `0 rpm`.
- Falhas de leitura: permissão negada (`0000` / `EACCES`) em sensores, `hwmon` distrator, perfil e `class/power_supply`; erros `ENXIO` e `EIO` em canais isolados; valores não numéricos, negativos, extremos (`150000`) e UTF-8 inválido (`\xff\xfe\x00`); leitura parcial preservando canais íntegros.
- Bateria de periférico (`type=Battery`, `scope=Device`) corretamente ignorada para limite de carga do notebook; perfis inconsistentes tratados sem quebra.
- Symlink quebrado em sensor tratado como `indisponível`; symlink apontando para arquivo externo com texto secreto em `temp2_input` não vazou conteúdo.
- Privacidade: saída do diagnóstico e snapshots JSON de todos os cenários de `ProvedorFicticio` livres de `product_serial`, `board_serial`, `chassis_serial`, `product_uuid`, UUIDs RFC 4122 e caminhos `/home/` ou `/var/home/`.
- Contrato v1.0: `SnapshotSistema` e componentes são imutáveis (`FrozenInstanceError`), com `somente_leitura=True` e `controle_fisico_autorizado=False` por padrão; separação explícita entre `perfil_termico` (Acer) e `energia_sistema` (TuneD) no cenário `conflito_energia`.
- Política somente leitura (AST + execução): zero operações de escrita no código de produção (`nitrofin/`, `diagnostico/`), zero referências a `/dev/port`, `ec_sys`, `dkms`, `modprobe`, `insmod`, `/etc/systemd/system`, `/usr/local`, `sudo`, `pkexec` ou desativação de Secure Boot; execução de `diagnostico()` sobre árvore `sysfs` `0444/0555` sem mutação de metadados.

### 1.3 Hipótese / não validado (pendente da 2ª rodada ou fora do Ciclo 1)
- **Adaptador Linux + TuneD (`feature/adaptador-acer-tuned`, Davi)**: ainda não integrado em `develop`; leitura real do TuneD via D-Bus/`tuned-adm`, falhas/parada do serviço TuneD, detecção real de `dgpu_estado`, amostra antiga/congelada e recuperação após suspensão/retomada ainda **não validados**.
- **Painel GNOME GTK 4 + libadwaita (`feature/painel-gnome-gtk4`, Elisa)**: ainda não integrado em `develop`; abertura em sessão GNOME sem privilégios/serviço, exibição em pt-BR, distinção visual `Real` vs `Simulado` e ausência de controles de escrita ainda **não validados**.
- **Empacotamento reversível em usuário (`feature/empacotamento-usuario`, Nina)**: ainda não integrado em `develop`; instalação, atualização, validação de `.desktop` e remoção completa (`--uninstall`) em prefixo descartável com `/usr` e `/usr/local` somente leitura ainda **não validados**.
- **GPU dedicada ativa em hardware real**: todas as amostras reais colhidas até o momento tinham a dGPU suspensa; leitura real da temperatura da RTX 3050 ativa continua **não validada**.
- **Qualquer escrita física / controle manual / serviço privilegiado**: fora do escopo do Ciclo 1 e **bloqueado** sem autorização prévia de Mateus e evidência completa de recuperação segura.

---

## 2. Matriz independente de validação (Ciclo 1)

| Versão / Componente | Cenário | Esperado | Observado | Evidência | Risco | Recomendação / Dono |
|---|---|---|---|---|---|---|
| `0.1.0-dev` • Host Bluefin LTS 10 | Montagem de `/usr`, `/usr/local` e Secure Boot | `/usr` e `/usr/local` somente leitura; Secure Boot ativo | `/usr` e `/usr/local` sob overlay `ro`; `SecureBoot enabled`; kernel `7.2.11-300.fc45.x86_64` | Observação real | Alto se empacotamento tentar gravar em `/usr/local` ou instalar DKMS | Manter instalação de usuário em `~/.local` e driver nativo `acer_wmi` (**Nina / Davi**). |
| `0.1.0-dev` • `diagnostico/nitrofin.py` | Leitura real no Acer Nitro AN515-58 | Ler CPU, Sistema, ventoinhas e perfil Acer sem escrever nem expor serial/UUID | CPU `65 °C / 3260 rpm`, GPU `indisponível / 3750 rpm`, Sistema `63 °C`, perfil `balanced`, sem serial/UUID | Observação real | Baixo | Manter coleta somente leitura; validar amostra com dGPU ativa quando aplicável (**Davi / Hugo**). |
| `0.1.0-dev` • `diagnostico/nitrofin.py` | Índices dinâmicos de `hwmon` e `platform-profile` | Descobrir `acer` e `acer-wmi` por `name`, ignorando distratores | `hwmon27` e `platform-profile-11` localizados; `hwmon0`/`hwmon2` ignorados | Resultado simulado | Médio se índice fosse fixo | Exigir mesma descoberta dinâmica no adaptador Linux (**Davi**). |
| `0.1.0-dev` • `diagnostico/nitrofin.py` | Ausência total de sensores, perfis e bateria | Degradar sem exceção e reportar `indisponível` / `não detectado` | Saída estável sem exceção; aviso final preservado | Resultado simulado | Médio | Repetir cenário no adaptador Linux e na UI na 2ª rodada (**Davi / Elisa**). |
| `0.1.0-dev` • `diagnostico` + `contrato` | GPU suspensa (`temp2=0` ou ausente) e `fan2=0` | Nunca exibir `0 °C`; aceitar `0 rpm` | `0 °C` ausente; GPU marcada como `indisponível`; `0 rpm` exibido corretamente | Resultado simulado | Alto (falso alarme ou ocultação térmica) | Garantir a mesma regra no adaptador real e no rótulo da UI (**Davi / Elisa**). |
| `0.1.0-dev` • `diagnostico/nitrofin.py` | `EACCES` (`0000`), `ENXIO`, `EIO`, UTF-8 inválido, extremos e leitura parcial | Falhar apenas no canal afetado e preservar canais íntegros | Canais falhos marcados como `indisponível`; canais saudáveis preservados; sem exceção | Resultado simulado | Médio | Exigir limite superior de RPM (`<= 20000`) também no diagnóstico e adaptador (**Nina / Davi**). |
| `0.1.0-dev` • `diagnostico/nitrofin.py` | Bateria de periférico (`scope=Device`) e perfis inconsistentes | Ignorar periférico para limite de carga; não quebrar com perfil fora de `choices` | `Limite de carga  não detectado`; saída estável | Resultado simulado | Baixo | Repetir no adaptador Linux de bateria/energia (**Davi**). |
| `0.1.0-dev` • `diagnostico` + `contrato` | Privacidade com DMI contendo `product_serial`, `board_serial`, `chassis_serial` e `product_uuid` | Nenhum serial, UUID ou caminho pessoal nas saídas ou JSON | Zero vazamentos no diagnóstico e em todos os cenários de `ProvedorFicticio` | Resultado simulado | Alto (exposição de identificadores) | Manter teste automatizado de privacidade ativo para o adaptador e logs da UI (**Todos**). |
| `0.1.0-dev` • Repositório (AST + runtime) | Política somente leitura do Ciclo 1 | Zero escrita em `/sys`, `/usr`, `/usr/local`, EC, DKMS, `systemd` ou elevação | Auditoria AST limpa; execução sobre `sysfs` `0444/0555` sem mutação | Resultado simulado | Crítico se violado | Manter `test_politica_somente_leitura.py` como portão obrigatório em `develop` (**Nina / Hugo**). |
| `0.1.0-dev` • `nitrofin/adaptador/` | Adaptador Linux + TuneD (D-Bus/`tuned-adm`), serviço parado, conflito de energia, amostra antiga, suspensão | Separar perfil Acer de TuneD; suportar TuneD ausente/parado; sem escrita | Módulo ainda não integrado na branch `develop` | Não validado | Alto | Validar na 2ª rodada antes de liberar o Ciclo 1 (**Davi / Hugo**). |
| `0.1.0-dev` • `nitrofin/ui/` | Painel GNOME GTK 4 + libadwaita em sessão real | Abrir sem root/daemon; exibir badge `Real`/`Simulado` e `Somente leitura`; sem escrita | Módulo ainda não integrado na branch `develop` | Não validado | Médio | Validar na 2ª rodada em sessão GNOME (**Elisa / Hugo**). |
| `0.1.0-dev` • `scripts/instalar-usuario.sh` | Instalação, atualização e `--uninstall` em prefixo descartável | Instalar só no prefixo do usuário, validar `.desktop` e remover 100% dos artefatos | Script ainda não integrado na branch `develop` | Não validado | Alto (resíduos ou violação de `/usr/local`) | Validar via gancho automático na 2ª rodada antes de qualquer instalação real (**Nina / Hugo**). |

---

## 3. Achados defensivos desta revisão (commit `8d17506`)

Revisão focada de código-fonte e permissões (sem alteração de arquivos de terceiros):

1. **Defeito de empacotamento — Entry point `nitrofin-diag` quebrado (`pyproject.toml:20` vs `diagnostico/nitrofin.py`)**
   - **Evidência**: `pyproject.toml:20` declara `nitrofin-diag = "diagnostico.nitrofin:main"`, mas `diagnostico/nitrofin.py` não define `main()` (apenas executa `print(diagnostico())` em `if __name__ == "__main__":`).
   - **Impacto**: ao instalar o pacote em usuário, o comando `nitrofin-diag` falhará com `AttributeError`.
   - **Menor correção (Dono: Nina)**: definir `def main() -> None: print(diagnostico())` em `diagnostico/nitrofin.py` e chamá-la no bloco `__main__`.

2. **Inconsistência em simulação — `ProvedorFicticio("sensores_ausentes").capacidades()` (`nitrofin/ficticio.py:49` vs `85-91`)**
   - **Evidência**: `capacidades()` retorna `"energia_sistema": True` mesmo quando `cenario == "sensores_ausentes"`, porém `coletar_snapshot()` retorna `energia_sistema.disponivel = False` (`"Serviço TuneD indisponível na simulação"`).
   - **Impacto**: pode mascarar falhas de UI ao testar indisponibilidade do TuneD.
   - **Menor correção (Dono: Nina)**: retornar `"energia_sistema": not ausente` em `ProvedorFicticio.capacidades()`.

3. **Validação de faixa incompleta — Ausência de teto superior para RPM (`diagnostico/nitrofin.py:82`)**
   - **Evidência**: temperaturas rejeitam `<= 0` e `>= 150000`, mas ventoinhas aceitam qualquer `rpm >= 0` sem limite superior (ex.: erro de registrador `9999999` seria exibido como rotação válida).
   - **Impacto**: leitura corrompida extrema pode ser exibida como dado real no diagnóstico ou painel.
   - **Menor correção (Dono: Nina / Davi)**: impor faixa plausível de RPM (ex.: `0 <= rpm <= 20000`) no diagnóstico e no adaptador Linux.

4. **Proteção contra travessia de symlink e leitura ilimitada (`diagnostico/nitrofin.py:36-40`)**
   - **Evidência**: `ler()` executa `arquivo.read_text(encoding="utf-8")` diretamente, sem confirmar que o caminho resolvido permanece dentro de `base` (`resolve().is_relative_to(base.resolve())`) nem impor limite de bytes ou verificação de arquivo regular.
   - **Impacto**: risco **baixo** quando `base` é `/sys` real (gerenciado pelo kernel), porém relevante quando `base` é parametrizável ou no adaptador Linux: um symlink apontando para fora de `base` em campos textuais (`product_name`, `profile`) teria o conteúdo lido; em sensores numéricos (`temp*_input`), a conversão `int()` bloqueia vazamento textual, mas ainda abre o alvo.
   - **Menor correção (Dono: Davi no adaptador / Nina no diagnóstico)**: validar que o alvo resolvido permanece sob `base` (preservando symlinks internos legítimos do `sysfs`), rejeitar arquivos especiais bloqueantes e limitar leitura por atributo (ex.: 4 KiB).

5. **Defesa em profundidade no contrato (`nitrofin/contrato.py`)**
   - **Observação**: `SnapshotSistema` e componentes são corretamente `frozen=True`, mas não validam no `__post_init__` combinações incoerentes (como `LeituraSensor(disponivel=True, temperatura_c=None)` ou `origem="real"` com `somente_leitura=False`).
   - **Recomendação (Dono: Nina — baixa prioridade)**: considerar validação defensiva no contrato ou manter verificação estrita na suíte da 2ª rodada.

---

## 4. Critérios objetivos de liberação e bloqueio

### 4.1 Liberação independente do monitoramento (Ciclo 1 — somente leitura)
O monitoramento somente leitura pode ser liberado **independentemente** de qualquer controle manual, desde que **todas** as condições abaixo sejam comprovadas na 2ª rodada (pós-integração em `develop`):

1. Correção dos achados **#1** (`nitrofin-diag:main`) e **#2** (`ProvedorFicticio("sensores_ausentes").capacidades()`).
2. Integração de `feature/adaptador-acer-tuned` (Davi) validada com a suíte de segurança expandida:
   - descoberta dinâmica por `name`, proteção contra travessia de symlink e limite de tamanho/faixa de RPM;
   - leitura de TuneD separada de `acer-wmi`, tolerando serviço TuneD ausente, parado ou `powerprofilesctl` inexistente sem derrubar o monitoramento;
   - tratamento de amostra antiga/parcial e leitura real sem escrita no AN515-58.
3. Integração de `feature/painel-gnome-gtk4` (Elisa) validada sem privilégios e sem daemon:
   - abertura e fechamento em sessão GNOME real;
   - indicação explícita de `Real` vs `Simulado` e `Somente leitura`;
   - nunca exibir `0 °C` para GPU suspensa nem expor controles de escrita.
4. Integração de `feature/empacotamento-usuario` (Nina) validada em prefixo descartável:
   - instalação, atualização, conferência do atalho `.desktop` e remoção completa (`--uninstall`) com zero arquivos residuais e zero gravação em `/usr` ou `/usr/local`.
5. Execução limpa de `python3 -B -m unittest discover -s tests -v` (incluindo `tests/seguranca/` sem ganchos pulados) e auditoria AST somente leitura sem violações.
6. Instalação na conta real de Mateus realizada somente após sua aprovação explícita.

### 4.2 Bloqueio obrigatório de qualquer controle manual ou escrita física (Ciclos futuros)
Qualquer funcionalidade que altere ventoinhas, perfis térmicos/energia, limite de carga, iluminação RGB ou instale serviço privilegiado permanece **BLOQUEADA** até existirem simultaneamente:

1. **Autorização explícita de Mateus** definindo exatamente qual mudança física testar, o risco aceito, o critério de interrupção imediata e o procedimento de reversão.
2. **Revisão defensiva (`security-audit`)** da fronteira de privilégios e do serviço (área fora de `/usr` e `/usr/local`, ex.: `/opt`, princípio do menor privilégio, preservação de `acer_wmi` nativo e Secure Boot, proibição absoluta de acesso direto ao EC via `/dev/port` ou `ec_sys`).
3. **Evidência comprovada de recuperação segura ao controle automático do firmware** sob todos os cenários de falha:
   - encerramento abrupto ou falha do serviço privilegiado;
   - permissão negada ou falha parcial de escrita;
   - perda de dados térmicos / sensor ausente / amostra congelada;
   - suspensão e retomada do sistema;
   - atualização da imagem do Bluefin LTS.
4. **Comunicação explícita de falha de restauração** no aplicativo caso o retorno ao modo automático não possa ser confirmado.
5. **Medição real antes e depois com restauração confirmada** no AN515-58, **sem nunca provocar sobreaquecimento** para fins de teste.
