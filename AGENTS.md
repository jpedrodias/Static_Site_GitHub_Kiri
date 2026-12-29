# Static_Site_GitHub_Kiri — guia de desenvolvimento

O projeto publica sites estáticos já gerados a partir de um ou vários repositórios GitHub. Uma instalação num LXC Debian, com Kiri ou Docker Compose, serve um único domínio e porta. O Nginx distribui os pedidos por caminhos e também pode encaminhá-los para aplicações HTTP da rede local. O [README](README.md) explica a instalação e a [preparação do LXC](README_Proxmox_LXC_Debian_Kiri.md) cobre o anfitrião.

**Este ficheiro é público e versionado.** Mantém-no na raiz do repositório da aplicação. Desenvolve numa branch dedicada e numa cópia isolada. Antes de editar, confirma `git status --short --branch`. Nunca uses a instalação de produção para testes. Conserva as configurações locais do administrador.

## Arquitetura e ficheiros

- `manage.sh` chama `config/manager/manage.py` com Python 3.10+ em modo isolado. O gestor interpreta os comandos, verifica a conta e serializa as operações com um bloqueio em `.state/`.
- `project.py` valida as 14 variáveis, resolve o motor e os identificadores de dados, gere UID/GID, chaves e testes de leitura Git. Cada objeto de origem tem intervalos, diretórios e permissões próprios. O projeto principal separa `sites` (Git) de `proxies`. `routes` reúne ambos e `enabled_sites` só inclui Git.
- `routes.py` lê o JSON opcional, aplica as heranças, altera a lista e distingue a configuração desejada da instalada. Reconhece o estado antigo sem `_format`. O formato 2 conserva os campos globais, o motor efetivo e `_routes`.
- `render.py` expande o bloco por origem em `config/compose.yml.in` e as localizações em `config/nginx/nginx.conf.in`. Gera os ficheiros por origem em `.state/sources/<sid>/` e a configuração comum em `.state/nginx/nginx.conf`.
- `deployment.py` calcula o plano, valida os candidatos, aplica serviços selecionados, recarrega o Nginx e tenta recuperar após falhas. `.state/transaction.json` identifica uma operação por concluir e `.state/previous.json` conserva os ficheiros anteriores. Não os publiques.
- `publish.py` é executado em cada publicador, sem rede e sem dependências dos restantes módulos. Copia a seleção, valida-a e altera a ligação `current` atomicamente. Respeita a retenção, incluindo após reinício.
- `diagnostics.py` consulta as revisões, datas, falhas, permissões, processos, espaço ocupado e respostas HTTP. A exportação JSON é destinada à administração local.
- `images.py` fixa as três imagens por projeto, verifica todas as rotas e serviços e gere a reversão. `schedule.py` gere cron ou systemd de utilizador, com uma tarefa por instalação.
- `releases.py` compara distribuições públicas do GitHub e pacotes ZIP locais ou HTTPS. Mantém a lista de ficheiros de execução sincronizada com `tools/package.py`. A comparação não executa código do candidato.
- `upgrade.py` substitui a aplicação sob o bloqueio de gestão e usa um processo novo para a ativar. A pasta de trabalho é o destino quando se usa o gestor externo de uma distribuição de confiança. Preserva `.state/upgrade-pending.json` e `.state/upgrade-previous.json` para recuperação. Estes ficheiros privados incluem código e configuração gerada.
- `config/git-sync/askpass.sh` fornece a frase ao OpenSSH. `known_hosts` fixa a identidade do GitHub. `observe.sh` mantém o Git-sync em primeiro plano e transforma eventos de sucesso ou erro em marcas locais sem reenviar a saída Git bruta.
- `tools/package.py` constrói o ZIP a partir de uma lista explícita. O `compose.yml` de distribuição contém apenas o aviso de instalação. O gestor substitui-o na instalação ativa.
- `tests/` contém os testes descritos no fim deste guia. Mantém `manage.sh` e os auxiliares shell com finais de linha LF e permissão de execução na distribuição.

## Uma ou várias origens

Sem `routes.json` há três serviços. `sync` e `publish` processam a origem principal `main` em `/`. O serviço `web` lê `repo/<sid>/web/` através de `/srv/site/`. Os identificadores antigos são preservados. A cópia Git fica em `repo/<sid>/git/`. O identificador depende do endereço, da branch e da pasta.

Cada entrada Git adicional ativa cria `sync-<id>` e `publish-<id>`. O identificador de dados adicional também inclui o ID da rota. As cópias Git residem em `repo/sources/<sid>/git/`. As publicações ficam em `repo/published/<sid>/` e o Nginx lê a árvore de publicações em `/srv/routes/`. Os serviços de escrita de cada origem só montam a sua área. Mantém as credenciais e cópias Git fora das montagens web. O Nginx é o único serviço que publica uma porta.

### Encaminhamento

O prefixo mais específico termina em barra. `/about` redireciona com HTTP 308 para `/about/` e preserva os parâmetros. `/about-us/` é independente. `/projetos/robotica/` tem prioridade sobre `/projetos/`. Mantém os filtros de caminhos ocultos, extensões e segmentos ambíguos em todas as rotas. Nas rotas Git o Nginx só aceita GET e HEAD, restringe ligações simbólicas, usa gzip, desativa ETag e conserva os cabeçalhos de segurança e revalidação.

Um proxy admite também POST, PUT, PATCH, DELETE e OPTIONS. Só acrescenta localizações ao Nginx. Nunca cria serviços, ficheiros por origem, volumes ou chaves. A aplicação externa gere o seu ciclo de vida, a autenticação e os dados. Ao encaminhar, substitui os cabeçalhos de confiança e ignora `X-Accel-Redirect`. O Nginx ajusta o `Path=/` dos cookies ao prefixo público.

Uma SPA só recorre ao índice da sua origem. Não reescrevas o HTML automaticamente. Configura o caminho base do site para os recursos e rotas profundas. Conteúdo de repositórios privados também fica público. JavaScript, cookies, `localStorage` e service workers podem afetar outras rotas da mesma origem. Se os responsáveis não confiarem entre si, recomenda domínios ou subdomínios separados e cookies restritos ao anfitrião.

| Situação | Comportamento |
|---|---|
| Proxy com destino indisponível | Em geral HTTP 502 ou 504 nessa rota. O pedido seguinte volta a tentar. |
| Primeira publicação pendente | HTTP 503 nessa origem. |
| Falha posterior de Git ou publicação | Mantém a última publicação válida. |
| Rota desativada | HTTP 404. Subrotas ativas continuam a funcionar. |
| Rota removida | Volta a aplicar-se a rota superior. Dados e chaves são conservados. |
| Caminho inexistente numa rota Git funcional | HTTP 404 ou índice da própria SPA para pedidos elegíveis. |
| HTTP 404 devolvido pela aplicação externa | Preserva a resposta da aplicação. Não uses o índice da SPA da rota superior. |

### Prefixo público e responsabilidades do proxy

Segue os [exemplos de integração do README](README.md#prefixo-publico). Reserva `/` para a origem Git principal. O administrador associa cada serviço ao seu caminho público em `routes.json`. O Nginx escolhe a rota antes de retirar o prefixo. Assim, `/about/` pode servir outro repositório e `/loja/about/` pode chegar à rota interna `/about/` da loja.

| Configuração de `/loja/` | Pedido ao destino para `/loja/about/?lang=pt` | `X-Forwarded-Prefix` |
|---|---|---|
| `strip_prefix: true` (por omissão) | `/about/?lang=pt` | `/loja` |
| `strip_prefix: false` | `/loja/about/?lang=pt` | Ausente |

- **Nginx.** Mantém esta lógica em `config/manager/render.py`. Substitui ou elimina o cabeçalho recebido do cliente conforme o modo. Preserva os parâmetros. O prefixo inclui todos os segmentos, sem barra final. Evita reescrever HTML, CSS ou JavaScript. O encaminhamento de um pedido e a criação dos links da resposta são operações distintas.
- **Aplicação externa.** Com remoção do prefixo, lê-o em cada pedido proveniente do proxy de confiança. Usa a raiz quando o cabeçalho estiver ausente. Gera links, endereços de recursos, pedidos JavaScript, ações de formulários e redirecionamentos através da base pública. Com o caminho completo, a aplicação já trata o prefixo. Evita duplicá-lo.
- **Integração.** Em [Flask](README.md#proxy-flask), `ProxyFix` com `x_prefix=1` define `SCRIPT_NAME` para `url_for`. Em [FastAPI](README.md#proxy-fastapi), o adaptador do exemplo define `root_path` e recompõe o caminho no contexto ASGI de cada pedido para `request.url_for`. Não guardes a base numa variável global. Mantém estas dependências na aplicação externa.
- **Confiança.** Limita o acesso direto ao destino ao proxy autorizado. O cliente pode forjar cabeçalhos se contornar o Nginx. Distingue o prefixo do protocolo público quando o TLS termina num túnel. Verifica os caminhos dos cookies de sessão e usa nomes distintos por aplicação.

#### Instrução reutilizável para desenvolver uma aplicação externa

> Prepara a aplicação para funcionar em `/` e sob um prefixo variável enviado pelo Nginx em `X-Forwarded-Prefix`. Mantém as rotas internas independentes do nome da pasta. Aceita o cabeçalho apenas do proxy de confiança. Gera todos os endereços públicos com o prefixo uma única vez. Testa a aplicação sem prefixo, em `/loja/` e em `/servicos/loja/`, incluindo recursos, formulário, redirecionamento e sessão. Indica como arrancar o serviço e verificar a integração.

### Configuração

O ambiente previsto é Linux, tipicamente Debian num LXC Proxmox, com Python 3.10 ou superior, dados de fusos horários e Compose v2. Usa a conta proprietária da instalação com acesso ao motor, sem `sudo`. O gestor invoca Kiri ou Docker diretamente, ajusta UID/GID para Docker *rootless* e recusa `userns-remap`.

O `.env` exige as 14 variáveis abaixo, uma por linha no formato `NOME=valor`, sem duplicados, aspas ou comentários no fim. A tabela reproduz os valores do modelo.

| Variável | Valor no modelo | Efeito |
| --- | --- | --- |
| `PROJECT_NAME` | `static-site` | Forma o nome Compose `static-web-<nome>`. Aceita até 39 caracteres e começa por uma minúscula. |
| `GIT_REPO` | `git@github.com:proprietario/projeto.git` | Substituição obrigatória. Aceita `git@github.com:dono/site.git` ou `https://github.com/dono/site.git` sem credenciais. |
| `GIT_BRANCH` | `main` | Nome da branch de conteúdos, sem o prefixo `refs/heads/`. |
| `SYNC_INTERVAL` | `60s` | Intervalo entre consultas ao GitHub, com mínimo de 10 segundos. Aceita `s`, `m` ou `h`. |
| `PUBLISH_DIR` | `./public_html` | Pasta relativa ao repositório de conteúdos. `./` seleciona a raiz. |
| `HTTP_PORT` | `8080` | Porta do anfitrião entre 1 e 65535. |
| `BIND_IP` | `0.0.0.0` | Endereço IPv4 local. O exemplo escuta em todas as interfaces IPv4. |
| `SPA_MODE` | `false` | Ativa ou desativa o recurso a `index.html` para rotas do navegador. |
| `AUTO_UPDATE` | `true` | Solicita o agendamento das imagens. A sincronização Git funciona de forma independente. |
| `UPDATE_TIME` | `03:00` | Hora diária local, no formato `HH:MM`. |
| `TZ` | `Europe/Lisbon` | Fuso horário usado pelo agendador. |
| `UPDATE_POLICY` | `patch` | Define quais as versões elegíveis de Nginx e Git-sync. |
| `AUTO_ROLLBACK` | `true` | Pede a reposição das imagens anteriores se a aplicação de uma atualização falhar. |
| `ENGINE` | `auto` | Prefere `kiri` quando disponível e usa `docker` como alternativa. Aceita a escolha explícita de um dos dois. |

O ficheiro [routes.example.json](routes.example.json) é fictício. O ficheiro local `routes.json` contém uma lista `routes`. Cada entrada exige `id` e `path`. O `type` por omissão é `git` e exige `git_repo`, `git_branch` e `publish_dir`. O ID é único, segue o formato de `PROJECT_NAME` e reserva `main`. Cada caminho tem barra inicial e segmentos ASCII com letras, números, hífen ou sublinhado. A normalização acrescenta a barra final antes de validar duplicados. Rejeita opções desconhecidas, tipos errados, propriedades repetidas e caminhos perigosos, incluindo nas entradas desativadas.

Uma entrada `type: "proxy"` exige `upstream` em `http://IPv4:porta`, com IPv4 privado RFC 1918 e porta explícita. Só admite uma barra opcional depois da porta. `strip_prefix` começa em `true`, retira o prefixo público e envia `X-Forwarded-Prefix`. Com `false` mantém o caminho e omite o cabeçalho. Recusa a mistura de parâmetros de Git e proxy.

`enabled` começa em `true` para os dois tipos. Nas rotas Git, `sync_interval` e `spa_mode` herdam os valores do `.env`. A retenção `keep_previous` varia de 1 a 30 versões anteriores, além da ativa. O objeto opcional `defaults` aceita `keep_previous` e define o valor geral, incluindo para a raiz. Cada rota Git adicional pode substituí-lo. O valor inicial é 1. Se desaparecer o ficheiro de uma instalação com rotas adicionais, a aplicação recusa a mudança. Usa explicitamente `{"routes": []}` para retirar todas.

### Sincronização, publicação e recuperação

O Git-sync usa a referência de branch completa, profundidade 1 e submódulos desativados. Para subpastas aplica seleção parcial e `blob:none`. A marca `git/synced` sinaliza a primeira atualização ou uma mudança. `git/sync-ok` inclui consultas sem alterações. `git/sync-error` conserva o último diagnóstico resumido. Após uma mudança de versão do Git-sync, verifica os eventos tratados em `observe.sh`, incluindo o caso sem novos commits.

A revisão recebida é o destino de `git/work/current`. O publicador percorre os componentes com descritores e sem seguir ligações. Mantém os filtros `DENIED`, `BAD_EXT`, ficheiros ocultos e assinaturas de chaves. Uma ligação simbólica, ficheiro especial, alteração durante a cópia ou índice vazio invalida a revisão. Os filtros não detetam todos os segredos. Exige uma pasta destinada à publicação. A troca para `r-<commit>` usa `os.replace`, mantendo a versão anterior para pedidos em curso. O publicador escreve `.status` e `.last-error`. Uma resposta 200 pode corresponder a uma versão anterior.

A configuração desejada vem do `.env` e de `routes.json`. Usa `validate` e `plan` antes de `apply`. A gestão de chaves consulta os ficheiros desejados. `start`, `restart`, `status`, as atualizações e os restantes comandos operacionais usam a instalação guardada. A primeira migração pode recriar os três serviços. A alteração de projeto ou motor efetivo continua a exigir `uninstall` prévio. Nunca substituas o Compose gerado pelo aviso de distribuição durante a migração.

A validação dos candidatos usa `compose config --quiet` e `nginx -t`. A troca de uma rota funcional por uma nova origem Git aguarda uma publicação válida antes da mudança de encaminhamento. Para os proxies, a aplicação e as atualizações verificam o HTTP 308 ou 404 sem barra final no Nginx. A disponibilidade do destino é consultada separadamente por `routes`, `status` e `doctor`. Não exijas `index.html` nem processos de sincronização para um proxy. O gestor tenta repor os ficheiros e os serviços anteriores se a aplicação falhar. Após interrupção abrupta, o próximo comando com bloqueio verifica o registo pendente. Conserva cópias separadas das configurações, credenciais, dados e estado para recuperação manual.

## Acesso, isolamento e recuperação

- **Autenticação.** HTTPS público dispensa credenciais. Para SSH, o gestor gera ou reutiliza uma chave Ed25519 cifrada em `secrets/<repo>/`. Regista apenas a chave pública nas *Deploy keys* do repositório de conteúdos, com a escrita desativada. `test-auth` confirma a leitura com `git ls-remote`. Verifica a permissão de escrita no GitHub.
- **Chaves.** A localização do segredo `~/.local/share/static-web/<instalação>/unlock.bin` depende do caminho absoluto da instalação e do endereço Git. Na rotação, o gestor testa a nova chave antes de a ativar. Confirma a sincronização antes de revogar a anterior no GitHub.
- **Contentores.** Todos os serviços usam raiz só de leitura, `cap_drop: [ALL]`, `no-new-privileges`, espaço temporário em memória e `restart: unless-stopped`. Só os sincronizadores SSH recebem os volumes das respetivas credenciais. O mesmo endereço SSH reutiliza a chave. Mantém o Nginx separado da cópia Git, das chaves e do estado do gestor.
- **Recuperação.** Guarda a configuração e a versão do projeto. Preserva `repo/` e `.state/` se precisares dos dados locais. Guarda as chaves e o segredo de desbloqueio separadamente. Ao mudar de máquina ou caminho, verifica as imagens disponíveis e considera autorizar outra chave.

## Atualizações das imagens e segurança

O Git-sync atualiza os conteúdos. O gestor renova as imagens dos três serviços e pode incorporar correções de segurança dos fornecedores. Uma atualização bem-sucedida não garante que todas as vulnerabilidades tenham sido corrigidas. A manutenção do Debian, do Proxmox, do motor e dos scripts da aplicação cabe ao administrador. O arranque do LXC e do motor, a firewall, o domínio, o HTTPS externo e um eventual Cloudflare Tunnel também são geridos fora do projeto.

### Agendamento

Com `AUTO_UPDATE=true`, uma instalação nova tenta primeiro o cron da conta e depois um temporizador systemd de utilizador. O cron chama o comando interno `_scheduled` a cada cinco minutos. O temporizador usa a hora e o fuso indicados. Após a hora prevista, o cron só avança uma vez por dia. Ambos os mecanismos registam a data em `.state/last-check` antes de confirmar o sucesso. Uma tentativa falhada pode exigir intervenção manual nesse dia.

Consulta `.state/updates.log` com cron ou o diário da unidade `static-web-<PROJECT_NAME>-user-update.service` com systemd. Neste último caso, confirma se o temporizador se mantém após o fim da sessão. Sem agendador, o site e a sincronização de conteúdos continuam a funcionar.

### Seleção e recuperação de versões

| Serviço | Imagem inicial | Regra de seleção |
| --- | --- | --- |
| `sync` | `registry.k8s.io/git-sync/git-sync:v4.8.1` | Consulta as versões finais no GitHub. `patch` mantém a série, `minor` mantém a versão principal e `stable` permite mudar de versão principal. |
| `publish` | `python:3.13-slim-trixie` | Conserva esta etiqueta nas três políticas. Uma nova imagem pode manter a mesma etiqueta. |
| `web` | `nginx:1.30-trixie` | `patch` mantém a etiqueta. `minor` e `stable` consultam a série estável de Trixie no catálogo oficial. Só `stable` permite mudar de versão principal. |

1. O gestor descarrega e inspeciona cada imagem, compara o identificador e cria uma etiqueta local por projeto. O Compose usa essas referências sem compilar nem descarregar imagens por iniciativa própria. Uma consulta pode falhar enquanto outras imagens são atualizadas.
2. Se houver alterações, `update` e a tarefa agendada comparam o estado anterior e posterior de todas as rotas. Quando nenhuma origem Git responde, adiam a atualização. Exigem duas verificações consecutivas dos serviços anteriormente ativos e das origens Git antes funcionais, com índice válido e marcas recentes dos serviços alterados quando aplicável. Uma rota previamente indisponível não desencadeia só por si um rollback. Pode haver uma breve interrupção.
3. Após uma atualização, o gestor mantém os conjuntos `current` e `previous` em `.state/images.json`. Com `AUTO_ROLLBACK=true`, tenta restaurar as imagens anteriores se a substituição ou a verificação falhar, incluindo no `update` manual. A limpeza de etiquetas antigas limita-se ao projeto.

**Para recuperar imagens**, usa `rollback` com o serviço ativo e um conjunto anterior disponível. **Para recuperar conteúdo**, reverte o commit problemático na branch do site e pede uma sincronização. O primeiro procedimento deixa o histórico Git e o `.env` intactos.

## Referência de comandos

| Comando após `./manage.sh` | Resultado |
|---|---|
| `help` ou sem argumentos | Apresentar a ajuda. |
| `validate` | Validar a configuração desejada sem rede. |
| `plan` | Prever serviços a criar, alterar e retirar, sem escrever ficheiros. |
| `setup` | Instalar ou reaplicar a configuração e verificar o arranque. |
| `apply` | Aplicar as alterações necessárias, com validação e recuperação. |
| `routes` | Listar caminhos, tipos, origens, estados e respostas HTTP. Para Git inclui a branch, o intervalo, a data e a revisão. |
| `add ID` | Adicionar e aplicar. Para um proxy usa `--type proxy --path /loja/ --upstream http://192.168.1.20:5000`. Consulta `add --help` para uso sem interação. |
| `enable ID`, `disable ID` | Ativar ou desativar uma rota adicional sem perder a entrada. |
| `remove ID` | Retirar a entrada e libertar o caminho, preservando dados e credenciais. |
| `generate-key [ID]` | Criar ou reutilizar a chave cifrada e mostrar a parte pública. |
| `public-key [ID]` | Mostrar a chave pública existente. |
| `test-auth [ID]` | Confirmar acesso de leitura à branch. |
| `rotate-key [ID]` | Testar e ativar uma nova chave após autorização. |
| `start`, `stop`, `restart` | Iniciar, parar ou reiniciar a instalação, usando os parâmetros instalados. |
| `status [ID] [--json]` | Consultar serviços, imagens, revisões, falhas, HTTP e agendamento. |
| `doctor [ID]` | Diagnosticar configuração, motor, Nginx, agendamento, permissões, espaço, Git, publicação e HTTP. Contacta as origens ativas e termina com erro se houver problemas. |
| `storage [ID]` | Mostrar o espaço ocupado por Git e pelas publicações. |
| `check-nginx` | Mostrar a versão instalada no contentor ativo. |
| `logs [ID]` | Seguir os registos desde as últimas 100 linhas por serviço. Com ID Git acompanha o par da origem. Com ID de proxy acompanha o Nginx partilhado. Usa Ctrl+C para terminar. |
| `sync [ID]` | Pedir uma sincronização imediata, sem esperar pela publicação. |
| `sync-all` | Pedir a sincronização de todas as origens Git ativas. |
| `check-updates` | Descarregar e comparar as imagens sem substituir os contentores. |
| `update` | Atualizar as imagens do projeto. |
| `rollback` | Repor o conjunto anterior de imagens. |
| `check-upgrade` | Comparar a aplicação com a branch pública ou o ZIP selecionado, sem aplicar. |
| `upgrade` | Guardar a versão anterior da aplicação, aplicar e verificar serviços e rotas. Aceita `--repo` e `--branch` ou `--zip`, além de `--sha256`. |
| `rollback-upgrade` | Repor a aplicação anterior se os ficheiros geridos e a configuração continuarem compatíveis com a cópia. |
| `uninstall` | Retirar agendamento, contentores e registos de instalação e imagens. Conserva configurações locais, dados, credenciais e imagens. |

Os comandos SSH, `sync` e `storage` só aceitam IDs Git. Sem ID, os comandos SSH e `sync` usam `main`. As consultas sem ID abrangem a instalação. `_scheduled` é reservado ao agendador. A gestão das chaves usa os ficheiros desejados. As operações de serviço usam o estado instalado.

## Testes e regras de desenvolvimento

Usa uma cópia de desenvolvimento em Linux. Os testes unitários usam dados fictícios e pastas temporárias. A descoberta também executa verificações de Compose e Nginx quando encontra os executáveis necessários. Se o ficheiro de tipos MIME estiver noutro local, indica o caminho com `NGINX_MIME`.

```bash
python3 -B tests/test_service.py
python3 -B -m unittest discover -s tests -v
git diff --check
```

Para integração, usa exclusivamente um motor de testes isolado. Disponibiliza previamente as três imagens iniciais, Python, Git, OpenSSH e outra versão de Nginx para o ensaio de reversão. O teste utiliza um nome aleatório, uma porta de loopback livre, `AUTO_UPDATE=false` e repositórios temporários. Substitui o acesso remoto por cópias Git locais. A autorização real de uma Deploy Key no GitHub e o arranque do LXC precisam de validação separada.

```bash
KIRI_TEST_ENGINE=docker KIRI_TEST_NGINX=nginx:1.30.8-trixie python3 -B -m unittest discover -s tests -v
KIRI_TEST_ENGINE=kiri KIRI_TEST_NGINX=nginx:1.30.8-trixie python3 -B -m unittest discover -s tests -v
```

A distribuição é criada a partir de uma pasta de desenvolvimento com o Compose inicial, através de `python3 -B tools/package.py`. Verifica o ZIP e inclui apenas os ficheiros públicos enumerados no programa.

- `test_service.py` cobre publicação, filtros, retenção, versões e rollback simulado. `test_routes.py` cobre validação, isolamento, herança e a geração de Compose com 1, 5, 10 e 20 origens.
- `test_deployment.py` cobre migração, alterações incrementais, falhas prévias, recuperação e imagens. `test_diagnostics.py` verifica as marcas e a contagem em disco.
- `test_upgrade.py` valida as origens e os ZIP, a comparação sem instalação, a migração com gestor externo e a recuperação da aplicação. Usa HTTP local e executáveis de teste para os dois motores.
- `test_integration.py` usa Nginx e uma aplicação HTTP em portas efémeras de loopback para testar também prefixos, métodos, cabeçalhos, isolamento, falhas e recuperação do proxy. `test_engine.py` cria projetos descartáveis para testar os serviços reais, sincronização, falhas, recuperação, reinícios e troca de imagens.
- Ao alterar a gestão do prefixo, [testa também os endereços devolvidos pela aplicação](README.md#testar-prefixo). Confirma que um `X-Forwarded-Prefix` enviado pelo cliente é substituído ou omitido, que `/about/` continua no Git e que o POST da loja redireciona dentro da loja. Muda o `path` numa instalação de teste e repete sem reiniciar a aplicação externa. Entre recargas sucessivas, aguarda a saída dos processos anteriores do Nginx no ensaio local e verifica o conteúdo. A SPA da raiz também pode responder com HTTP 200.
- Atualiza os modelos, testes e guias em português europeu quando mudares a configuração. Preserva as 14 variáveis atuais, os comandos sem argumentos adicionais, os nomes dos serviços principais, os dados instalados, as chaves e a compatibilidade Kiri/Docker.
- Em alterações de segurança, confirma que cada volume e segredo está limitado ao serviço necessário e que o Nginx não consegue expor ficheiros privados. Testa uma sequência válida, inválida e novamente válida.
- Revê `git diff` e `git status --short`. Mantém `.env`, `routes.json`, `.state/`, `secrets/`, `repo/` e os ficheiros gerados fora da distribuição e do Git. Inclui os novos ficheiros públicos na lista do empacotador. Regista os testes executados e os limites de validação.

## Limitações e propostas futuras

O serviço recebe conteúdos estáticos prontos. Não compila aplicações, executa PHP, expande Git LFS nem inicializa submódulos. As imagens, os conteúdos Git e o sistema operativo têm ciclos separados. O administrador gere a rede, TLS externo, firewall, túnel, arranque do LXC e manutenção de Debian, Proxmox e do motor.

São propostas para uma fase posterior a reversão individual de conteúdos, a suspensão da sincronização, páginas de erro, cache por rota, cópias e restauro assistidos e notificações por correio eletrónico. Subdomínios, webhooks, administração web protegida, métricas e integrações externas continuam em estudo.
