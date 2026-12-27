# Sites estáticos a partir de um ou vários repositórios GitHub

Guia para um **LXC Debian em Proxmox**, com Kiri ou Docker Compose. O utilizador que tem acesso ao motor gere o site com `./manage.sh`. O repositório principal é servido em `/`. Cada rota adicional pode ter o seu próprio repositório, branch, pasta, intervalo e modo SPA, no mesmo domínio e porta. O Cloudflare Tunnel continua na máquina onde já está instalado.

**O site é público, mesmo quando o repositório é privado.** Escolhe uma pasta só para o site, por exemplo `./public_html`, e revê o conteúdo antes de encaminhar o domínio. Quem pode alterar a branch publicada pode alterar o site.

| Quero… | Onde consultar |
|---|---|
| Adicionar repositórios e migrar | [Rotas, isolamento e migração](#rotas) |
| Instalar ou usar a versão anterior | [Preparação](#preparacao) · [Instalação](#instalacao) |
| Autorizar o acesso ao GitHub | [Deploy Key só de leitura](#ssh) · [Corrigir uma chave pessoal](#chave-pessoal) |
| Escolher o que publicar | [As 14 variáveis do .env](#configuracao) · [Pasta pública](#publicacao) |
| Confirmar que está a funcionar | [Verificação](#verificacao) · [Cloudflare Tunnel](#tunnel) |
| Gerir o site | [Comandos de gestão](#comandos) · [Arranque e atualizações](#atualizacoes) |
| Mudar de servidor ou resolver um erro | [Chaves e recuperação](#recuperacao) · [Diagnóstico](#diagnostico) |

> **Já tens o site a funcionar?** Para atualizar apenas este guia, substitui só `README.md`. Não extraias o ZIP sobre a instalação ativa. Isso pode substituir o teu `.env` e o `compose.yml` que o gestor gerou. Não é preciso reiniciar o serviço.

<a id="preparacao"></a>

## 1. Preparar o LXC

O ponto de partida é um LXC Debian já criado, com um motor de contentores funcional e Compose v2. Salvo indicação em contrário, executa os comandos **dentro do LXC**. O projeto não instala o motor, não altera a configuração do Proxmox e não cria um túnel.

Usa a mesma conta para extrair, configurar e gerir o projeto, por exemplo `pedrodias`. Com Kiri, verifica primeiro o acesso dessa conta.

```bash
whoami
kiri ps
kiri compose version
python3 --version
```

Em Docker Engine, usa `docker ps` e `docker compose version`. Se usas `alias docker=kiri`, confirma com `type docker` e escolhe `ENGINE=kiri`. O gestor invoca o executável diretamente e não lê os aliases da sessão.

### Se aparecer «permission denied» no socket do Kiri

Se a conta ainda não tem autorização, um administrador do LXC pode concedê-la uma vez com o comando seguinte. Substitui `pedrodias` se a conta for outra. Se o acesso já funcionar, salta este passo.

```bash
sudo kiri host-access pedrodias
```

Volta a testar `kiri ps` nessa conta. Se necessário, termina a sessão e volta a entrar. O acesso ao motor Kiri permite executar contentores com privilégios de administrador dentro do LXC. Concede-o apenas a contas de confiança. **Executa o `manage.sh` sem `sudo`.**

### Dependências

- Python 3.10 ou superior, com os dados de fusos horários de `tzdata`.
- `wget` para descarregar o ZIP, `unzip` para extrair, `curl` para os testes HTTP e um editor, por exemplo `nano`.
- Para SSH, `ssh`, `ssh-keygen` e `sha256sum`. O Git local é recomendado. Se faltar, o teste de acesso usa o Git da imagem Git-sync.
- Para atualizações automáticas das imagens, um serviço cron ativo com `crontab` disponível para a conta ou um gestor systemd de utilizador. A sincronização de conteúdos funciona sem estes agendadores.
- Acesso de saída ao GitHub e aos registos das imagens por HTTPS. O endereço SSH requer também saída TCP para `github.com` na porta 22. Não precisas de abrir a porta 22 de entrada para o Git-sync.

Se faltarem ferramentas num Debian recente, o administrador pode instalar as necessárias. O exemplo inclui cron para o agendamento.

```bash
sudo apt update
sudo apt install python3 tzdata ca-certificates wget unzip curl nano openssh-client coreutils git cron
```

<a id="instalacao"></a>

## 2. Instalar

### Nova instalação

Escolhe uma das duas opções abaixo. Ambas criam a pasta `~/Static_Site_GitHub_Kiri`. Usa uma pasta de destino nova. O caminho da instalação deve usar apenas letras ASCII, algarismos, barras, pontos, hífen e sublinhado, sem espaços.

**Opção A — ZIP**

Descarrega o ficheiro [Static_Site_GitHub_Kiri.zip](Static_Site_GitHub_Kiri.zip) deste repositório para a pasta pessoal da conta. Este pacote contém a pasta `Static_Site_GitHub_Kiri/`. Usa este ficheiro; o ZIP automático do botão **Code → Download ZIP** do GitHub acrescenta o nome da branch à pasta.

Para descarregar a versão da branch `main` com `wget` e extrair:

```bash
cd ~
wget -O Static_Site_GitHub_Kiri.zip https://raw.githubusercontent.com/jpedrodias/Static_Site_GitHub_Kiri/main/Static_Site_GitHub_Kiri.zip

unzip Static_Site_GitHub_Kiri.zip
```

A opção `-O` guarda o ZIP com o nome do repositório, substituindo um ZIP anterior com esse nome. O `&&` executa a extração apenas se o download terminar com sucesso.

**Opção B — Git clone**

```bash
cd ~
git clone https://github.com/jpedrodias/Static_Site_GitHub_Kiri.git
```

**Configuração comum às duas opções**

```bash
cd ~/Static_Site_GitHub_Kiri
cp -i .env_example .env
chmod +x manage.sh config/git-sync/*.sh
nano .env
```

Edita as linhas existentes. O repositório de exemplo incluído de origem é recusado de propósito. Substitui o proprietário, o nome do repositório e, se necessário, a branch e a pasta. Mantém as outras linhas.

**Exemplo A. Repositório privado por SSH com `public_html/index.html`**

```dotenv
GIT_REPO=git@github.com:professor/website.git
GIT_BRANCH=main
PUBLISH_DIR=./public_html
```

**Exemplo B. Repositório público por HTTPS com `index.html` na raiz**

```dotenv
GIT_REPO=https://github.com/professor/website.git
GIT_BRANCH=main
PUBLISH_DIR=./
```

Guarda o ficheiro e executa os comandos pela ordem indicada. Se um falhar, corrige a causa antes de avançar.

```bash
./manage.sh validate
./manage.sh setup
```

O `validate` confirma a sintaxe local do `.env` e do `routes.json` opcional. O `setup` verifica o motor, testa a leitura da branch, prepara os diretórios, obtém as imagens iniciais, gera o Compose, inicia os contentores e verifica o HTTP. Se usares SSH, segue a [autorização no GitHub](#ssh) quando aparecer a chave. Com HTTPS público, passa à [verificação](#verificacao).

**O primeiro arranque faz-se com `./manage.sh setup`.** O `compose.yml` inicial contém um aviso. O modelo dos serviços está em `config/compose.yml.in`. O gestor preenche as referências das imagens e as pastas. Não acrescentes `SITE_ID`, `SSH_DIR`, `SYNC_IMAGE`, `PUBLISH_IMAGE` ou `WEB_IMAGE` ao `.env`.

### Se tentaste instalar a antiga versão de sistema

Se a versão da pasta `~/static-site` parou antes de arrancar e já configuraste o respetivo `.env`, extrai a versão de utilizador numa **pasta nova** como indicado acima. Em vez de começar a editar de raiz, podes copiar apenas essa configuração para a nova instalação antes do primeiro `setup`.

```bash
cd ~/Static_Site_GitHub_Kiri
cp -i ~/static-site/.env .env
nano .env
./manage.sh validate
./manage.sh setup
```

Confirma que existem as 14 variáveis documentadas abaixo. A versão de utilizador gera a sua própria chave. Não copies chaves cifradas pela versão de sistema com `systemd-creds`. Se o serviço antigo já estiver ativo, desativa-o antes de reutilizar o nome e a porta ou escolhe um nome e uma porta livres. Se só queres substituir a documentação de um site já ativo, ignora esta migração.

<a id="ssh"></a>

## 3. Autorizar um repositório privado no GitHub

Mantém `git@` no início do endereço SSH, independentemente do nome da tua conta. A autenticação usa uma chave do serviço. Não coloques um utilizador pessoal, palavra-passe, token ou chave privada no `.env`.

1. No LXC, quando o `setup` apresentar a chave, copia **apenas a linha pública que começa por `ssh-ed25519`**. Para um repositório de outra pessoa, envia-lhe só essa linha e pede-lhe os passos 2 a 4.
2. No GitHub, abre a página **do repositório que contém o site**. No separador **Settings** desse repositório, escolhe **Deploy keys → Add deploy key**. O endereço segue o formato `https://github.com/PROPRIETARIO/REPOSITORIO/settings/keys`.
3. Em **Title**, escreve um nome que permita reconhecer o servidor, por exemplo `LXC site do professor`. Em **Key**, cola a linha pública completa.
4. **Deixa a caixa “Allow write access” vazia** e confirma com **Add key**. Vazia, permite apenas leitura. Marcada, permite também enviar alterações para o GitHub. Este serviço só precisa de leitura.
5. Volta à consola do LXC e prime Enter. Se tiveres de esperar pelo administrador, interrompe com Ctrl+C e volta a executar `./manage.sh setup` após a autorização. O gestor reutiliza a chave existente.

O administrador pode confirmar a permissão nas **Deploy keys** do repositório. Algumas organizações restringem a criação destas chaves. A autorização de leitura abrange o **repositório inteiro**, mesmo com `PUBLISH_DIR=./public_html`. Se o servidor só puder ler uma parte dos ficheiros, coloca os conteúdos autorizados num repositório separado.

<a id="chave-pessoal"></a>

### Se adicionaste a chave em «SSH and GPG keys» ou aparece «Key already in use»

A área **Fotografia de perfil → Settings → SSH and GPG keys** associa uma chave de autenticação à tua conta pessoal. Uma chave de acesso ao serviço deve ficar nas **Deploy keys do repositório**.

1. Confirma que o `.env` aponta para o repositório correto. Mostra a chave pública do serviço e calcula a sua impressão digital para a comparares com a entrada no GitHub.

   ```bash
   ./manage.sh public-key
   ./manage.sh public-key | ssh-keygen -lf -
   ```

2. Se a chave coincidir e for exclusiva do serviço, remove **apenas essa entrada** da conta pessoal. Durante a transferência da chave o Git-sync pode falhar temporariamente. A última publicação válida continua disponível. Se não conseguires identificar a entrada ou se a chave estiver em uso noutro local, recorre à [rotação de chave](#recuperacao).
3. Adiciona a mesma chave pública às **Deploy keys** do repositório, sem marcar **Allow write access**. Volta a verificar a leitura.

   ```bash
   ./manage.sh test-auth
   ```

4. Se a instalação já estiver ativa, pede `./manage.sh sync` e consulta `./manage.sh status`. Se interrompeste a primeira instalação, termina com `./manage.sh setup`.

**Não apagues `secrets/` para revogar uma autorização.** Apagar a chave local pode impedir futuras sincronizações e mantém o registo no GitHub. O comando `test-auth` usa `git ls-remote` para consultar a branch. Um teste bem-sucedido confirma a leitura, mas não permite concluir se a escrita está desativada. Confirma essa permissão na página do repositório.

<a id="configuracao"></a>

## 4. Referência completa do .env

As 14 linhas são obrigatórias. Usa uma ocorrência de cada nome no formato `NOME=valor`, sem espaços à volta de `=`, aspas ou comentários no fim da linha. As linhas vazias e os comentários em linhas próprias começadas por `#` são permitidos.

| Variável | Valor de origem | Como escolher |
|---|---|---|
| `PROJECT_NAME` | `static-site` | De 1 a 39 caracteres. Começa por uma letra minúscula e usa minúsculas ASCII, algarismos e hífen. O nome Compose recebe o prefixo `static-web-`. |
| `GIT_REPO` | `git@github.com:proprietario/projeto.git` | Substituição obrigatória. Usa SSH com Deploy Key ou HTTPS público. Inclui o sufixo `.git`. |
| `GIT_BRANCH` | `main` | Nome da branch existente, por exemplo `main` ou `release/site`. Não uses um URL, uma tag ou o prefixo `refs/heads/`. |
| `SYNC_INTERVAL` | `60s` | Intervalo entre consultas ao GitHub. Inteiro positivo seguido de `s`, `m` ou `h`, com um mínimo de 10 segundos. Exemplos válidos incluem `30s`, `5m` e `1h`. |
| `PUBLISH_DIR` | `./public_html` | Pasta relativa à raiz do repositório. Usa `./` para publicar a raiz. A pasta deve conter `index.html`. |
| `HTTP_PORT` | `8080` | Porta TCP livre no LXC, de 1 a 65535. O Nginx escuta em 8080 dentro do contentor. Portas baixas podem exigir permissões adicionais. |
| `BIND_IP` | `0.0.0.0` | IPv4 local do LXC onde o motor publica a porta. O valor inicial escuta em todas as interfaces IPv4. |
| `SPA_MODE` | `false` | Com `true`, caminhos inexistentes podem devolver `index.html`, útil para aplicações com rotas no navegador. Com `false`, a resposta normal é 404. |
| `AUTO_UPDATE` | `true` | `true` pede o agendamento diário das imagens. `false` desativa esse agendamento. A consulta ao GitHub continua. |
| `UPDATE_TIME` | `03:00` | Hora diária no formato de 24 horas `HH:MM`, interpretada no fuso de `TZ`. |
| `TZ` | `Europe/Lisbon` | Nome válido da base de fusos horários, por exemplo `Europe/Lisbon` ou `UTC`. |
| `UPDATE_POLICY` | `patch` | Seleção de versões de imagens. Aceita `patch`, `minor` e `stable`. Ver secção 8. |
| `AUTO_ROLLBACK` | `true` | Com `true`, o gestor tenta recuperar as imagens anteriores quando a aplicação de uma atualização falha. Com `false`, pode ser necessária intervenção manual. |
| `ENGINE` | `auto` | `auto` escolhe `kiri` se encontrar o executável e, caso contrário, `docker`. Podes indicar diretamente `kiri` ou `docker`. |

### Aplicar alterações

Para alterar a branch, a pasta, a porta, a frequência ou outra opção normal, edita o `.env`, corre `./manage.sh validate` e depois `./manage.sh setup`. O `restart` reutiliza os parâmetros instalados. Os comandos de chaves e `test-auth` leem o `.env` atual. Até ao novo `setup`, o serviço pode continuar a usar o repositório anterior.

Para mudar **o nome do projeto ou o motor efetivo**, usa primeiro `./manage.sh uninstall` com a instalação antiga acessível. Depois altera o `.env`, valida e executa o `setup`. Haverá uma interrupção. Mudar o endereço Git, a branch ou a pasta cria uma área de publicação independente. Nessa área, o site precisa de uma primeira publicação válida.

<a id="rotas"></a>

## Vários repositórios na mesma porta

A raiz `/` pertence sempre a `main`, o identificador interno da origem no `.env`. A branch Git dessa origem pode ter qualquer nome válido. O ficheiro [routes.example.json](routes.example.json) contém quatro rotas fictícias. Copia-o apenas se precisares de origens adicionais e edita os endereços antes de aplicar.

```bash
cp -i routes.example.json routes.json
nano routes.json
./manage.sh validate
./manage.sh plan
./manage.sh apply
./manage.sh routes
```

Também podes começar sem ficheiro e usar o assistente `./manage.sh add docs`. Para automatizar a mesma operação, indica todos os campos obrigatórios.

```bash
./manage.sh add docs --path /docs/ \
  --git-repo https://github.com/utilizador/documentacao.git \
  --git-branch production --publish-dir ./dist \
  --sync-interval 300s --spa-mode true --keep-previous 3
```

Escolhe uma das duas formas para cada rota. `add`, `enable`, `disable` e `remove` mostram o plano e aplicam imediatamente o conjunto de alterações, incluindo eventuais edições pendentes no `.env` e em `routes.json`. Usa a edição manual seguida de `plan` se quiseres rever o resultado antes de o aplicar. `add --disabled` guarda uma rota inativa. Uma rota privada nova pode pedir autorização SSH durante a operação.

| Campo | Regra |
|---|---|
| `id` | Obrigatório e único. Entre 1 e 39 caracteres. Começa por uma letra minúscula ASCII e admite minúsculas, algarismos e hífenes. `main` fica reservado. |
| `path` | Obrigatório, único, com barra inicial. O gestor completa a barra final. Até 512 caracteres. Cada segmento admite letras ASCII, algarismos, hífen e sublinhado. |
| `git_repo` | Obrigatório. Endereço SSH ou HTTPS público do GitHub, terminado em `.git`, sem credenciais incorporadas. |
| `git_branch` e `publish_dir` | Obrigatórios. Seguem as regras do `.env`. Ambos são explícitos para evitar uma seleção acidental. |
| `enabled` | Booleano JSON, inicialmente `true`. |
| `sync_interval` | Herda `SYNC_INTERVAL` quando omitido. O mínimo é 10 segundos. |
| `spa_mode` | Booleano JSON. Herda `SPA_MODE` quando omitido. |
| `keep_previous` | Inteiro entre 1 e 30. Conta as publicações anteriores, além da ativa. Herda `defaults.keep_previous`, inicialmente 1. O valor de `defaults` aplica-se também ao site principal. |

O objeto exterior exige a lista `routes`. Aceita ainda `defaults` com a opção de retenção. Todas as entradas são validadas, incluindo as desativadas. Chaves JSON repetidas, campos desconhecidos, caminhos ambíguos e tipos incorretos impedem a aplicação. O ficheiro deve pertencer à conta da instalação, ser regular, ter até 1 MiB e impedir a escrita pelo grupo e pelos restantes utilizadores. Para limitar também a leitura, usa `chmod 600 routes.json`.

Sem `routes.json`, a instalação de origem única mantém os três serviços. Se já existirem rotas adicionais instaladas, a ausência do ficheiro bloqueia a alteração. Restaura-o ou grava explicitamente `{"routes": []}` para remover todas. Os comandos operacionais continuam a usar o estado instalado.

### Encaminhamento e aplicações SPA

| Pedido | Resultado com o exemplo |
|---|---|
| `/about?lang=pt` | HTTP 308 para `/about/?lang=pt`. |
| `/about-us/` | Encaminhamento da raiz. |
| `/projetos/robotica/` | Origem `robotica`, mesmo se a origem `projetos` estiver desativada. |
| `/docs/manual/pt` | Ficheiro existente ou índice de `docs` se a SPA estiver ativa. |
| `/docs/.env` ou `/docs/chave.pem` | HTTP 404, mesmo em SPA. |
| Rota ativa sem primeira publicação válida | HTTP 503 para os pedidos de conteúdo dessa rota. |
| Rota desativada | HTTP 404. Os prefixos mais específicos mantêm a sua própria configuração. |
| Rota removida | O caminho fica livre. O site superior poderá voltar a responder, incluindo através da sua SPA. |

Cada origem ativa acrescenta `sync-<id>` e `publish-<id>`. O Nginx lê as áreas de publicação através de montagens estáveis e recebe uma nova configuração validada. Quando só muda o caminho ou a política SPA, basta recarregar o Nginx. As cópias Git, as configurações de sincronização e os segredos ficam fora dessas montagens. A remoção e a desativação conservam os dados e as chaves locais. A revogação no GitHub continua a ser manual.

**Prepara o site para a subpasta.** Em `/docs/`, o endereço absoluto `/assets/app.js` pede um recurso à raiz. Usa `/docs/assets/app.js` ou uma referência relativa adequada. Numa rota profunda da SPA, `assets/app.js` pode resolver para outra pasta. Configura o caminho base do compilador e do router, verifica os URLs nos ficheiros CSS, o manifesto e o âmbito dos service workers. O gestor preserva o HTML original.

**Usa o mesmo domínio apenas entre origens de confiança.** Caminhos diferentes partilham a [origem no navegador](https://developer.mozilla.org/en-US/docs/Web/Security/Defenses/Same-origin_policy). JavaScript pode ler respostas de outras rotas e partilhar `localStorage`. A opção `Path` dos cookies limita o envio, mas não garante isolamento. Um [service worker](https://developer.mozilla.org/en-US/docs/Web/API/ServiceWorkerContainer/register) com âmbito na raiz pode controlar páginas de várias rotas. Para entidades independentes usa subdomínios separados, cookies restritos ao anfitrião e instalações apropriadas. O suporte automático a subdomínios fica para uma versão futura.

### Falhas e alterações

O gestor compara o estado desejado com `.state/settings.json`. Antes da ativação, valida o Compose e executa `nginx -t` num contentor temporário sem rede. Para trocar a origem de uma rota funcional, espera até 60 segundos por uma publicação válida. Se falhar, tenta repor a configuração anterior. Uma nova rota com autenticação aceite pode ficar pendente enquanto recebe o primeiro conteúdo. A perda posterior de autorização conserva o último site válido.

`status` distingue uma rota ativa, degradada, pendente, parada, indisponível ou desativada. Uma rota degradada pode responder HTTP 200 enquanto serve o último commit válido. A última consulta bem-sucedida inclui consultas sem alterações. O último erro fica disponível após a recuperação. `status --json` escreve um documento JSON com serviços, imagens, agendamento e rotas. Protege a exportação, pois contém os nomes dos repositórios e das branches.

### Migrar uma instalação desta aplicação

1. Guarda a versão em uso, o `.env`, o Compose gerado, `config/`, `.state/`, `repo/` e as credenciais como descrito na secção 9. Reserva uma janela de manutenção para a primeira migração.
2. Extrai a nova versão para uma pasta de preparação. Na instalação existente, atualiza `manage.sh`, os módulos em `config/manager/`, os modelos `.in` e os auxiliares em `config/git-sync/`. Preserva os ficheiros gerados, o `compose.yml` instalado, os dados, o caminho absoluto e a conta. Não extraias o ZIP sobre a instalação ativa.
3. Confirma os modos com `chmod +x manage.sh config/git-sync/*.sh`. Mantém as 14 variáveis existentes. Começa sem rotas adicionais.
4. Executa `./manage.sh validate`, `./manage.sh plan` e `./manage.sh apply`. O gestor reconhece o estado antigo e conserva os identificadores de dados e chaves do site principal. A primeira alteração das montagens pode recriar os três contentores.
5. Confirma `./manage.sh status`, `./manage.sh doctor`, o HTTP e o conteúdo da raiz. Só depois acrescenta as novas rotas.

Se houver uma interrupção durante a aplicação, o gestor guarda um registo em `.state/transaction.json`. O próximo comando de gestão que use o bloqueio tenta recuperar os ficheiros e serviços anteriores. Corrige os ficheiros desejados antes de repetir `apply`. Se a recuperação automática falhar, repõe a cópia completa da versão anterior no mesmo caminho, com a mesma conta e as respetivas imagens locais. A recuperação da configuração é independente de `rollback`, que atua nas imagens.

### Capacidade e retenção

Uma instalação com N origens ativas executa 2 × N + 1 contentores e usa três imagens. A tabela resume um ensaio em Debian 13/WSL com Kiri 0.3.4, Git local, páginas mínimas e revisões estáveis. A memória e o CPU são somas de uma amostra de `kiri stats --no-stream` por cenário. O motor, o sistema operativo, transferências reais e picos durante as publicações exigem margem adicional.

| Origens | Contentores | RAM observada | CPU observado | Consultas Git por hora a 60 s |
|---:|---:|---:|---:|---:|
| 1 | 3 | 18,4 MiB | 0,00% | 60 |
| 5 | 11 | 83,2 MiB | 0,00% | 300 |
| 10 | 21 | 164,1 MiB | 0,06% | 600 |
| 20 | 41 | 321,5 MiB | 0,48% | 1 200 |

As consultas são uma projeção nominal. Cada consulta pode envolver várias ligações. Aumenta os intervalos das origens menos alteradas. Para cada origem, reserva espaço para Git, a publicação ativa, as anteriores e a próxima cópia temporária. Com retenção 1 e páginas de 100 MiB por origem, 20 origens podem ocupar cerca de 6 000 MiB só em publicações durante cópias simultâneas. `storage` mostra os blocos ocupados pelas áreas atuais. As origens antigas ou removidas podem continuar a consumir disco. A redução da retenção pode eliminar versões anteriores logo no arranque do publicador. Mantém cópias de segurança separadas.

<a id="publicacao"></a>

## 5. Escolher a pasta pública e localizar os ficheiros

O valor de `PUBLISH_DIR` começa na raiz do **repositório GitHub**. A pasta local `repo/` pertence ao gestor.

| Ficheiro no repositório | Valor no .env | Endereço no site |
|---|---|---|
| `index.html` | `PUBLISH_DIR=./` | `/` |
| `public_html/index.html` | `PUBLISH_DIR=./public_html` | `/` |
| `public_html/css/estilo.css` | `PUBLISH_DIR=./public_html` | `/css/estilo.css` |
| `docs/site/index.html` | `PUBLISH_DIR=./docs/site` | `/` |

Não acrescentes `./repo/` à pasta. Cada componente do caminho começa por uma letra ASCII, algarismo ou sublinhado. A seguir, admite também pontos e hífenes. São rejeitados caminhos absolutos, `..`, espaços e padrões como `*`.

### O que acontece depois de um commit

1. **sync** consulta a branch a cada `SYNC_INTERVAL`. O Git-sync mantém uma cópia superficial, com profundidade 1. Para uma subpasta, usa *sparse checkout* e o filtro `blob:none` para reduzir os dados transferidos. O Git continua a receber metadados. O volume transferido pode incluir dados para além dos ficheiros publicados.
2. **publish** lê a revisão sem acesso à rede, copia os ficheiros permitidos para uma pasta temporária e verifica se existe um `index.html` não vazio. Só depois muda a ligação `current` de uma só vez. Uma revisão recusada mantém a última publicação válida da mesma configuração.
3. **web** serve os ficheiros através do Nginx em modo de leitura. Aceita GET e HEAD, sem listagem das pastas. Se ainda não houver uma publicação válida, o pedido a `/` devolve HTTP 503.

O intervalo de 60 segundos é o tempo entre consultas. A transferência, a validação e a cache do navegador ou do Cloudflare podem atrasar a alteração visível. O serviço não compila aplicações, não executa PHP, não expande Git LFS nem inicializa submódulos. Publica os ficheiros estáticos já gerados.

### O que pode ficar público

O publicador exclui nomes começados por ponto, incluindo `.git`, `.env` e `.well-known`, bem como vários nomes e extensões sensíveis. Exemplos incluem `secrets`, `compose.yml`, `Dockerfile`, `*.key`, `*.pem`, `*.sql`, `*.log` e `*.bak`. Consulta `DENIED` e `BAD_EXT` em `config/manager/publish.py` para a lista completa.

Uma ligação simbólica ou um ficheiro especial na seleção a copiar, uma chave privada detetada no conteúdo ou um `index.html` ausente ou vazio bloqueiam essa revisão. **Documentos, dados JSON, scripts e outros ficheiros normais podem ficar públicos.** Estes filtros não detetam todos os segredos. Escolhe uma pasta exclusivamente pública e revê os ficheiros antes de os publicar.

### Estrutura no LXC

| Caminho | Conteúdo |
|---|---|
| `./.env`, `./routes.json` opcional e `./manage.sh` | Configuração editável e comando de gestão. |
| `./compose.yml` | Ficheiro gerado. Não edites manualmente. |
| `./config/` | Modelos do Nginx e Compose, programas de gestão e ficheiros auxiliares de SSH e Git-sync. |
| `./repo/<site>/git/work/current` | Ligação à revisão recebida pelo Git-sync. |
| `./repo/<site>/web/current` | Ligação à versão validada que o Nginx serve. |
| `./repo/sources/<origem>/git/` | Cópia Git de uma origem adicional. |
| `./repo/published/<origem>/` | Publicação independente de uma origem adicional. |
| `./.state/nginx/nginx.conf` | Configuração ativa do Nginx, montada em modo de leitura. |
| `./.state/sources/<origem>/` | Seleção de ficheiros e identidade de execução por origem. |
| `./secrets/<repo>/` | Chave privada cifrada e chave pública do repositório SSH. |
| `~/.local/share/static-web/<instalacao>/unlock.bin` | Segredo local de desbloqueio da chave, fora do projeto. |
| `./.state/` | Parâmetros instalados, referências de imagens, informação de agendamento e estado de gestão. |

Os identificadores entre `< >` são gerados automaticamente. O do site depende do endereço, da branch e da pasta. O da chave depende do endereço. O do desbloqueio depende do caminho absoluto da instalação e do endereço Git. Usa `./manage.sh status` para ver o caminho dos dados ativos. Não guardes ficheiros teus em `repo/`. Reserva espaço para a cópia Git, as duas publicações mais recentes e a próxima cópia temporária.

<a id="verificacao"></a>

## 6. Confirmar o funcionamento

Com os valores iniciais de rede, executa no LXC os dois comandos seguintes. Se alteraste `BIND_IP` ou `HTTP_PORT`, ajusta o endereço.

```bash
./manage.sh status
curl -I http://127.0.0.1:8080/
```

Confirma que os serviços esperados estão em execução e que a raiz responde com **HTTP 200**. No `status`, compara **Recebida** com **Publicada**. Os dois identificadores devem coincidir após a publicação. O diretório físico tem o prefixo `r-` e o publicador deve indicar `OK`. Um HTTP 200, por si só, também pode corresponder à última versão válida depois de um erro.

Para testar uma alteração, faz um commit com uma pequena mudança visível no `index.html` da branch e da pasta certas. Aguarda a sincronização ou executa `./manage.sh sync`. O comando pede a sincronização e termina antes de a publicação ficar concluída. Consulta novamente o estado e verifica a alteração no site.

### Verificação adicional de segurança: versão do Nginx

Confirma a versão do Nginx que está efetivamente a correr no contentor, incluindo após uma atualização das imagens. Na pasta da instalação, usa o gestor:

```bash
cd ~/Static_Site_GitHub_Kiri
./manage.sh check-nginx
```

O comando usa o motor e o projeto guardados pelo `setup` e requer o serviço `web` em execução. O resultado tem o formato `nginx version: nginx/X.Y.Z`. Registar a versão ajuda a acompanhar as atualizações; a versão, por si só, não garante a ausência de vulnerabilidades. Para executar a atualização das imagens segundo a política configurada no `.env`, usa `./manage.sh update` e volta a verificar a versão. Uma atualização da imagem pode manter a versão do Nginx e atualizar outros componentes.

<a id="tunnel"></a>

### Cloudflare Tunnel noutra máquina

1. Na máquina que executa `cloudflared`, testa a ligação ao LXC. Troca o endereço de exemplo pelo IP real do LXC e ajusta a porta.

   ```bash
   curl -I http://192.0.2.10:8080/
   ```

2. No túnel existente, cria ou ajusta a rota da aplicação publicada. Associa o hostname público ao serviço do tipo **HTTP** com destino `http://192.0.2.10:8080`, usando o IP real.
3. Testa o endereço público por HTTPS e compara com o conteúdo servido pelo LXC. Se só o domínio mostrar uma versão antiga, verifica as regras de cache do Cloudflare.

Na máquina do túnel, `localhost` aponta para a própria máquina. No LXC, `BIND_IP=127.0.0.1` impede o acesso direto a partir do outro servidor. Para restringir a origem, usa uma regra na firewall do Proxmox ou da rede que permita a porta do site apenas ao endereço do servidor do túnel. O `BIND_IP` escolhe o endereço **local** onde o serviço escuta. Não introduzas aí o IP remoto do túnel.

<a id="comandos"></a>

## 7. Todos os comandos de gestão

Executa estes comandos na pasta da instalação, com a mesma conta. Em operações demoradas, espera que termine a operação em curso antes de iniciar outra.

| Comando após `./manage.sh` | Resultado |
|---|---|
| `help` ou sem argumentos | Apresentar a ajuda. |
| `validate` | Validar a configuração desejada sem rede. |
| `plan` | Prever serviços a criar, alterar e retirar, sem escrever ficheiros. |
| `setup` | Instalar ou reaplicar a configuração e verificar o arranque. |
| `apply` | Aplicar as alterações necessárias, com validação e recuperação. |
| `routes` | Listar os caminhos, repositórios, branches, intervalos, estados, datas e revisões. |
| `add ID` | Adicionar e aplicar. Consulta `add --help` para uso sem interação. |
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
| `logs [ID]` | Seguir os registos desde as últimas 100 linhas por serviço. Com ID acompanha o par da origem. Usa Ctrl+C para terminar. |
| `sync [ID]` | Pedir uma sincronização imediata, sem esperar pela publicação. |
| `sync-all` | Pedir a sincronização de todas as origens ativas. |
| `check-updates` | Descarregar e comparar as imagens sem substituir os contentores. |
| `update` | Atualizar as imagens do projeto. |
| `rollback` | Repor o conjunto anterior de imagens. |
| `uninstall` | Retirar agendamento, contentores e registos de instalação e imagens. Conserva configurações locais, dados, credenciais e imagens. |

Sem ID, os comandos SSH e `sync` usam `main`. As consultas sem ID abrangem a instalação. `_scheduled` é reservado ao agendador. A gestão das chaves usa os ficheiros desejados. As operações de serviço usam o estado instalado.

Depois do `setup`, podes validar o Compose com `kiri compose config --quiet` ou `docker compose config --quiet` e iniciar com `kiri compose up -d` ou `docker compose up -d`. Usa a mesma pasta e o mesmo motor. As imagens estão associadas a etiquetas locais geridas pelo projeto. Usa `./manage.sh update` para as atualizar.

<a id="atualizacoes"></a>

## 8. Arranque automático e atualizações

### Confirmar o arranque após um reinício

1. No Proxmox, confirma que o LXC tem **Options → Start at boot** ativo se deve arrancar com o nó.
2. No LXC, verifica se o motor arranca com o sistema. Para Kiri, usa `systemctl is-enabled kiri.service` e `systemctl is-active kiri.service`. Com Docker de sistema, verifica `docker.service`. Em modo rootless, confirma o serviço da conta.
3. Os contentores têm `restart: unless-stopped`. Deixa o site ativo. Se usaste `./manage.sh stop`, volta a iniciar com `./manage.sh start`.
4. No próximo reinício planeado, confirma o HTTP a partir da máquina do túnel antes de iniciares sessão no LXC. Depois corre `./manage.sh status` e verifica a sincronização. O agendamento das imagens tem requisitos separados.

### Conteúdos, imagens e sistema operativo

| Componente | Quando muda | Como verificar |
|---|---|---|
| Conteúdo do site | Git-sync consulta o GitHub a cada `60s` por omissão. | `./manage.sh status` e `./manage.sh logs` |
| Imagens de Nginx, Git-sync e Python | Com agendador disponível, diariamente às `03:00` de Lisboa por omissão. | `./manage.sh status` e registos do agendador |
| Debian do LXC, Kiri ou Docker, Proxmox e scripts do projeto | Gestão separada a cargo do administrador. | Rotina de manutenção do servidor |

O processo usa imagens publicadas pelos fornecedores. Não executa APT nos contentores nem garante que todas as falhas de segurança já tenham correção na série selecionada. Revê periodicamente o suporte das séries. As imagens iniciais são `nginx:1.30-trixie`, `registry.k8s.io/git-sync/git-sync:v4.8.1` e `python:3.13-slim-trixie`.

| `UPDATE_POLICY` | Nginx | Git-sync |
|---|---|---|
| `patch` | Novas imagens da mesma série, inicialmente 1.30. | Correções da mesma série, inicialmente 4.8.x. |
| `minor` | Série estável mais recente dentro da mesma versão principal. | Versões estáveis dentro da mesma versão principal. |
| `stable` | Pode avançar para outra versão principal estável. | Pode avançar para outra versão principal estável. |

O Python mantém a etiqueta `3.13-slim-trixie` nas três políticas. O gestor consulta as versões do Git-sync na API do GitHub e, quando aplicável, as do Nginx no catálogo oficial de imagens. Um erro de acesso a um fornecedor pode deixar a verificação incompleta mesmo que outra imagem tenha sido atualizada.

### Confirmar se o agendamento está mesmo ativo

Com `AUTO_UPDATE=true`, consulta o fim de `./manage.sh status`. A opção no `.env`, por si só, não garante que um agendador esteja disponível.

- **cron** é a primeira opção numa instalação nova. A tarefa da conta corre a cada cinco minutos e, depois da hora definida, faz uma verificação diária. Confirma a tarefa com `crontab -l`. Consulta `tail -n 100 .state/updates.log` depois de a tarefa correr. O cron precisa de encontrar o mesmo executável e ter acesso ao motor sem depender de aliases.
- **user** indica um temporizador systemd da conta. Usa `systemctl --user list-timers --all` e `loginctl show-user "$USER" -p Linger`. Para o nome de projeto inicial, consulta `journalctl --user -u static-web-static-site-user-update.service -n 100 --no-pager`. Para outro nome, a unidade segue o formato `static-web-<PROJECT_NAME>-user-update.service`. Se depender da sessão, o administrador pode ativar a persistência da conta com `sudo loginctl enable-linger pedrodias`, ajustando o utilizador.
- **Sem agendador** significa que o site e a sincronização de conteúdos podem funcionar, mas as imagens não serão atualizadas automaticamente. Disponibiliza cron ou systemd de utilizador, repete `./manage.sh setup` e confirma com `./manage.sh status`. Entretanto, podes usar `./manage.sh update`.

### Atualizar e reverter

Uma atualização pode causar uma breve interrupção. O gestor compara o estado anterior e posterior das rotas e dos serviços. As rotas que respondiam têm de continuar a servir o respetivo índice. Uma rota já indisponível não provoca por si só a reversão. Cada família de imagens é consultada uma vez por ciclo. Com `AUTO_ROLLBACK=true`, tenta repor as imagens anteriores se a substituição falhar. Esta opção também se aplica ao comando manual `./manage.sh update`. Se nenhuma rota estiver disponível, a atualização é adiada. Evita limpezas globais que eliminem as etiquetas de recuperação.

Para verificar sem aplicar, usa `./manage.sh check-updates`. Para aplicar, usa `./manage.sh update` e confirma com `./manage.sh status`. Se precisares de repor as imagens, usa `./manage.sh rollback`. Se o problema for uma alteração no **conteúdo da página**, reverte o commit na branch do GitHub e pede `./manage.sh sync`. O rollback das imagens não altera commits nem repõe o `.env`.

<a id="recuperacao"></a>

## 9. Chaves, cópias de segurança e recuperação

### Onde ficam as credenciais

O gestor gera uma chave Ed25519 cifrada em `secrets/<repo>/deploy_key`. A chave pública é `deploy_key.pub`. O segredo de 64 bytes que permite o desbloqueio automático fica em `~/.local/share/static-web/<instalacao>/unlock.bin`, com permissões `0600`. O auxiliar `config/git-sync/askpass.sh` fornece a frase de desbloqueio ao OpenSSH quando necessário.

A chave privada e a frase de desbloqueio não são escritas em claro no `.env` ou no Compose. Cada Git-sync privado recebe em modo de leitura apenas as duas pastas da sua credencial. Cada repositório privado tem o seu próprio par. Se duas rotas usarem o mesmo endereço SSH, partilham a chave desse repositório e a rotação afeta ambas. Nenhum recebe o socket do motor. A conta que gere o serviço e quem controla o motor podem ter acesso às credenciais. Protege os dois locais e as respetivas cópias de segurança.

### Substituir a chave sem apagar a anterior

1. Confirma o endereço SSH em `.env`. Guarda a impressão digital da chave atual com `./manage.sh public-key | ssh-keygen -lf -`.
2. Corre `./manage.sh rotate-key`. Copia a **nova linha apresentada pelo comando**. Enquanto a operação está pendente, `public-key` ainda mostra a chave ativa.
3. Adiciona a nova chave às Deploy keys do repositório, com a escrita desmarcada. Mantém a antiga por enquanto. Prime Enter no LXC. Se interromperes, repete `./manage.sh rotate-key` para retomar.
4. Depois da validação, confirma com `./manage.sh test-auth`, pede `./manage.sh sync` e verifica `./manage.sh logs`. Se a instalação ainda não estiver concluída, executa `./manage.sh setup`.
5. Quando confirmares que a nova chave funciona, remove a entrada antiga no GitHub. Se houver suspeita de exposição de uma credencial, revoga-a de imediato, mesmo que a sincronização fique temporariamente interrompida.

### Fazer uma cópia e restaurar

- Guarda o ZIP da versão em uso, o `.env`, o `routes.json` se existir, eventuais personalizações e os dados de que precisas. Não publiques uma cópia da instalação ativa no GitHub. Para manter a última publicação e o histórico local de gestão, inclui `repo/` e `.state/`. Se precisares de uma cópia consistente, usa uma janela de manutenção e `./manage.sh stop` antes da cópia. Volta a iniciar com `./manage.sh start`.
- Para reutilizar a mesma chave SSH, guarda em segurança a pasta `secrets/` e, separadamente, o segredo correspondente de `~/.local/share/static-web/`. Preserva o proprietário e as permissões. Nunca envies estes ficheiros à pessoa que gere o repositório.
- Se o mesmo LXC e as imagens locais ainda existirem, restaura os ficheiros nos caminhos originais com a mesma conta. Confirma a configuração, o acesso e o estado. Depois de uma reposição, volta a verificar o agendamento.
- Num LXC novo ou com outro caminho, a opção mais simples é extrair o ZIP para uma pasta nova, restaurar o `.env` e o `routes.json` se existir, correr `validate` e `setup` e autorizar uma nova Deploy Key. O Git-sync volta a obter o conteúdo. Evita reutilizar `.state/images.json` noutro motor, pois as referências podem não existir aí. Depois de testar, atualiza o destino do túnel, se for necessário, e revoga a chave antiga.
- Se perderes o ficheiro `unlock.bin`, restaura a cópia correspondente ou usa `./manage.sh rotate-key` e autoriza a nova chave. O desbloqueio depende do caminho da instalação. Mover apenas a pasta do projeto não transfere o segredo.

### Retirar o site

Para uma pausa, usa `./manage.sh stop`. Para desativar definitivamente, retira a rota pública no túnel, corre `./manage.sh uninstall` e revoga a Deploy Key no GitHub. Confirma o resultado no endereço público e verifica qualquer cache que tenhas configurado. O gestor conserva os dados locais e as credenciais. Decide o que deves arquivar antes de remover ficheiros.

Revogar a chave no GitHub impede futuras leituras com essa chave. **O Nginx pode continuar a servir a última publicação sem acesso ao GitHub.**

<a id="diagnostico"></a>

## 10. Diagnóstico

| Sintoma | O que verificar |
|---|---|
| O instalador exige uma pasta de `root` | Confirma com `pwd` que estás na versão de utilizador, por exemplo `~/Static_Site_GitHub_Kiri`. Usa a conta proprietária dos ficheiros. |
| O Kiri recusa acesso a `/run/kiri/docker.sock` | Testa `kiri ps` com a conta do site. Consulta a secção 1 se faltar a autorização do motor. |
| Há erros de interpolação do Compose ou falta uma variável de imagem | Executa `./manage.sh setup` na pasta correta antes de usar Compose diretamente. |
| O `validate` rejeita o `.env` | Verifica as 14 variáveis, o endereço terminado em `.git`, as linhas duplicadas e os comentários. Remove o endereço de exemplo. |
| Não aparece `Deploy keys` ou a chave já está registada | Confirma que abriste as definições do repositório, verifica a autorização com o administrador e consulta a secção 3. |
| `Permission denied (publickey)` ou `Repository not found` | Confirma proprietário, repositório, chave pública autorizada e acesso SSH de saída. Executa `./manage.sh test-auth`. |
| O GitHub apresenta uma chave de servidor diferente | Compara a chave Ed25519 com as [impressões digitais oficiais](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints) antes de atualizar `config/git-sync/known_hosts`. Mantém ativa a verificação do servidor. |
| O repositório é acessível, mas a branch não existe | Confirma o nome e as maiúsculas de `GIT_BRANCH`. Um repositório vazio precisa de um primeiro commit. |
| O `setup` terminou sem HTTP válido ou aparece 503 | O teste inicial espera cerca de 60 segundos. Os serviços instalados podem continuar a tentar. Verifica a pasta, `index.html` em minúsculas e com conteúdo, `status` e `logs`. |
| O site responde mas mostra uma versão antiga | Compara as revisões e o estado do publicador. Corrige a revisão recusada no GitHub, pede `sync` e volta a testar diretamente no LXC antes de investigar a cache. |
| O site abre no LXC, mas o túnel falha | Testa o IP do LXC e a porta a partir da máquina do túnel. Verifica `BIND_IP`, a firewall, o protocolo HTTP e o destino da rota. |
| Erro de escrita nos volumes | Confirma o proprietário da instalação e o UID/GID indicado no `setup`. Com Docker rootless, o UID 0 do contentor corresponde ao utilizador local. O gestor não suporta Docker com `userns-remap`. |
| As imagens não são atualizadas | Confirma o agendador, o acesso da conta ao motor, os registos e o resultado de `./manage.sh check-updates`. O serviço deve estar ativo para aplicar uma atualização. |

### Testes locais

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

### Referências

- [Kiri em Linux e permissões da conta](https://docs.runkiri.com/linux/) · [Linha de comandos do Kiri](https://docs.runkiri.com/cli/)
- [Deploy keys do GitHub](https://docs.github.com/en/authentication/connecting-to-github-with-ssh/managing-deploy-keys) · [Chave já utilizada](https://docs.github.com/en/authentication/troubleshooting-ssh/error-key-already-in-use) · [Rever as chaves da conta](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/reviewing-your-ssh-keys)
- [Git-sync](https://github.com/kubernetes/git-sync) · [Nginx](https://hub.docker.com/_/nginx) · [Políticas de reinício do Docker](https://docs.docker.com/engine/containers/start-containers-automatically/)
- [Cloudflare Tunnel e aplicações públicas](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/routing-to-tunnel/) · [Gestão das sessões com loginctl no Debian](https://manpages.debian.org/trixie/systemd/loginctl.1.en.html)
