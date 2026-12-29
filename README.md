# Sites estáticos do GitHub e proxy inverso para aplicações HTTP

Este projeto publica sites estáticos a partir do GitHub num **LXC Debian em Proxmox**, com Kiri ou Docker Compose. O site principal fica em `/`. No mesmo domínio e porta, o Nginx pode servir outro repositório em `/about/` e encaminhar `/loja/` para uma [aplicação da rede local](#proxy).

**É a tua primeira instalação?** Segue os [sete passos para publicar o primeiro site](#primeira-instalacao). Só precisas de um repositório de conteúdos. Podes testar o resultado no LXC antes de configurar um domínio ou um túnel.

**O site é público, mesmo quando o repositório é privado.** Escolhe uma pasta só para o site, por exemplo `./public_html`, e revê o conteúdo antes de encaminhar o domínio. Quem pode alterar a branch publicada pode alterar o site.

| Quero… | Onde consultar |
|---|---|
| Instalar pela primeira vez | [Preparar o LXC](#preparacao) · [Obter a aplicação](#instalacao) · [Configurar o .env](#primeiro-env) · [Confirmar a publicação](#primeira-publicacao) |
| Testar em paralelo ou acrescentar um site | [Ensaio na porta 8090](#ensaio) · [Segundo repositório](#segundo) · [Desativar, reativar ou remover a rota](#gerir-segundo) |
| Atualizar uma instalação existente | [Primeira atualização de uma versão antiga](#migracao) · [GitHub ou ZIP](#upgrade) · [Repor a aplicação anterior](#rollback-upgrade) |
| Configurar rotas | [Ficheiro routes.json](#rotas) · [Ligar uma aplicação por proxy](#proxy) |
| Servir uma aplicação numa subpasta | [Prefixo público](#prefixo-publico) · [Flask](#proxy-flask) · [FastAPI](#proxy-fastapi) · [Testar o encaminhamento](#testar-prefixo) |
| Autorizar o acesso ao GitHub | [Deploy Key só de leitura](#ssh) · [Corrigir uma chave pessoal](#chave-pessoal) |
| Escolher o que publicar | [As 14 variáveis do .env](#configuracao) · [Pasta pública](#publicacao) |
| Confirmar que está a funcionar | [Verificação](#verificacao) · [Cloudflare Tunnel](#tunnel) |
| Gerir o site | [Comandos de gestão](#comandos) · [Arranque e atualizações](#atualizacoes) · [Parar ou desinstalar](#retirar) |
| Mudar de servidor ou resolver um erro | [Chaves e recuperação](#recuperacao) · [Diagnóstico](#diagnostico) |

> **Já tens o site a funcionar?** Para atualizar apenas este guia, substitui só `README.md`. Não extraias o ZIP sobre a instalação ativa. Isso pode substituir o teu `.env` e o `compose.yml` que o gestor gerou. Não é preciso reiniciar o serviço.

<a id="primeira-instalacao"></a>

## 1. Primeira instalação passo a passo

No fim destes sete passos, o site estará disponível em `http://127.0.0.1:8080/` dentro do LXC. O Git-sync vai consultar o GitHub a cada 60 segundos. O exemplo usa Kiri e um repositório fictício chamado `utilizador/meu-site`.

> **Já tens uma instalação neste LXC?** Para testar sem interferir com ela, segue o [ensaio em pasta e porta separadas](#ensaio). Para atualizar a instalação existente, consulta a [migração](#migracao).

<a id="preparacao"></a>

### Passo 1 — Preparar o LXC e verificar a porta

Se ainda precisas de criar o LXC ou instalar o Kiri, começa pelo [guia de preparação do Debian em Proxmox](README_Proxmox_LXC_Debian_Kiri.md) e volta aqui quando `kiri ps` funcionar. Também podes usar Docker Engine com Compose v2.

Executa os comandos **dentro do LXC**, com a conta que vai gerir o site. Usa sempre essa conta para obter os ficheiros e executar `./manage.sh` **sem `sudo`**. Se algum comando falhar, corrige a causa antes de avançar.

```bash
hostname
whoami
kiri ps -a
kiri compose version
python3 --version
ss -ltn 'sport = :8080'
```

Confirma o nome do LXC, a conta, o acesso ao motor, o Compose v2 e Python 3.10 ou superior. Com Docker, substitui os dois comandos `kiri` por `docker ps -a` e `docker compose version`. Se `type docker` indicar um alias para o Kiri, usa `ENGINE=kiri` no passo 4. O gestor invoca o executável diretamente e ignora os aliases da sessão.

Verifica se já há contentores com o prefixo `static-web-static-site-`. Se esse projeto já existir, escolhe outro `PROJECT_NAME` no passo 4. Se `ss` mostrar apenas o cabeçalho, sem linhas `LISTEN`, podes usar a porta `8080`. Se estiver ocupada, escolhe uma porta livre e usa-a em `HTTP_PORT` e nos testes seguintes.

Confirma que tens `tzdata` para os fusos horários, `nano` para editar ficheiros e `curl` para testar o site. Usa `git` para clonar a aplicação ou `wget` e `unzip` para obter o ZIP. Para aceder ao GitHub por SSH, precisas também de `ssh`, `ssh-keygen` e `sha256sum`.

<details>
<summary>Se faltarem ferramentas no Debian ou aparecer «permission denied» no Kiri</summary>

Um administrador do LXC pode instalar os pacotes em falta. O exemplo inclui `iproute2` para o comando `ss`, `openssh-client` para os repositórios por SSH e `cron` para as atualizações de imagens.

```bash
sudo apt update
sudo apt install python3 tzdata ca-certificates wget unzip curl nano openssh-client coreutils git iproute2 cron
```

Se a conta não tiver acesso ao socket do Kiri, o administrador pode autorizá-la uma vez. Substitui `pedrodias` pelo nome indicado por `whoami` na sessão da conta do site.

```bash
sudo kiri host-access pedrodias
```

O acesso ao motor permite executar contentores com privilégios de administrador dentro do LXC. Concede-o apenas a contas de confiança. Volta a entrar na conta do site e repete as verificações.

</details>

O LXC precisa de acesso de saída por HTTPS ao GitHub e aos registos das imagens. Se usares SSH, precisa também de saída TCP para `github.com` na porta 22. O Git-sync dispensa a abertura dessa porta de entrada.

### Passo 2 — Localizar o site no GitHub

Abre no GitHub o repositório que contém o teu site. Seleciona a branch que queres publicar e procura um `index.html` não vazio, em minúsculas. A aplicação publica ficheiros estáticos já gerados. Se o site precisar de compilação, disponibiliza o resultado nessa branch.

| Onde está o ficheiro na branch escolhida? | Valor a usar no passo 4 |
|---|---|
| `public_html/index.html` | `PUBLISH_DIR=./public_html` |
| `index.html` na raiz | `PUBLISH_DIR=./` |
| `docs/site/index.html` | `PUBLISH_DIR=./docs/site` |

Guarda o nome do proprietário, o do repositório, a branch e a pasta. A pasta é relativa à raiz do repositório no GitHub. Se escolheres `./`, confirma que [todos os ficheiros elegíveis podem ser publicados](#publicacao).

<a id="instalacao"></a>

### Passo 3 — Obter a aplicação

Escolhe **uma** das opções. Ambas criam `~/Static_Site_GitHub_Kiri`. Usa uma pasta nova, com um caminho que contenha apenas letras ASCII, algarismos, barras, pontos, hífenes e sublinhados.

**Com Git**, clona a branch `main` da aplicação. Os conteúdos do teu site serão obtidos pelo serviço no passo 6.

```bash
cd ~
git clone --branch main --single-branch https://github.com/jpedrodias/Static_Site_GitHub_Kiri.git
```

<details>
<summary>Em alternativa, descarregar e extrair o ZIP</summary>

Usa o [pacote de instalação](Static_Site_GitHub_Kiri.zip) da branch `main`. O ZIP automático de **Code → Download ZIP** cria uma pasta com outro nome. A opção `-O` substitui um ZIP anterior com o mesmo nome.

```bash
cd ~
wget -O Static_Site_GitHub_Kiri.zip https://raw.githubusercontent.com/jpedrodias/Static_Site_GitHub_Kiri/main/Static_Site_GitHub_Kiri.zip &&
  unzip Static_Site_GitHub_Kiri.zip
```

</details>

Quando a operação terminar com sucesso, entra na pasta e confirma que tens o modelo de configuração e o gestor.

```bash
cd ~/Static_Site_GitHub_Kiri
pwd
ls -l .env_example manage.sh
```

<a id="primeiro-env"></a>

### Passo 4 — Criar e editar o `.env`

A partir daqui executa os comandos na pasta da aplicação. **Configura o `.env` antes de correr o gestor.** Para um único site deixa `routes.json` por criar. Se o `cp` perguntar se queres substituir um `.env` existente, recusa e confirma que estás na pasta nova.

```bash
chmod +x manage.sh config/git-sync/*.sh
cp -i .env_example .env
nano .env
```

Edita as linhas existentes, sem as duplicar. O exemplo usa um repositório público, com `public_html/index.html` na branch `main`. Substitui `utilizador/meu-site` pelos nomes reais e ajusta a branch e a pasta de acordo com o passo 2.

```dotenv
PROJECT_NAME=static-site
GIT_REPO=https://github.com/utilizador/meu-site.git
GIT_BRANCH=main
SYNC_INTERVAL=60s
PUBLISH_DIR=./public_html
HTTP_PORT=8080
BIND_IP=127.0.0.1
SPA_MODE=false
AUTO_UPDATE=true
UPDATE_TIME=03:00
TZ=Europe/Lisbon
UPDATE_POLICY=patch
AUTO_ROLLBACK=true
ENGINE=kiri
```

- **Repositório privado** — Substitui apenas a linha do endereço por `GIT_REPO=git@github.com:utilizador/meu-site.git` com os teus dados. Vais autorizar uma chave no passo 6.
- **Motor** — Se usas Docker, define `ENGINE=docker`. O valor `auto` do modelo dá preferência ao Kiri quando disponível.
- **Acesso** — Para o primeiro teste, o exemplo usa `127.0.0.1`, que limita o acesso ao próprio LXC. O modelo traz `0.0.0.0`, que escuta em todas as interfaces IPv4. O passo 7 explica como testar a partir de outro computador.
- **Tipo de site** — Mantém `SPA_MODE=false` para HTML estático. Usa `true` se a aplicação em JavaScript precisar de receber o `index.html` ao abrir diretamente caminhos como `/contactos`.

Mantém apenas as [14 variáveis](#configuracao), uma por linha, sem aspas nem comentários no fim. No `nano`, prime **Ctrl+O**, **Enter** e **Ctrl+X** para guardar e sair.

### Passo 5 — Validar a configuração e rever o plano

```bash
./manage.sh validate
./manage.sh plan
```

Estes comandos verificam a configuração local e mostram o que será criado. Com os valores do exemplo, o resultado é o seguinte.

```text
Configuração válida. static-site | origens ativas 1 | proxies ativos 0
Projeto static-web-static-site | kiri
main / https://github.com/utilizador/meu-site.git main ./public_html 60s estático anteriores 1 ativa
Criar publish, sync, web
```

Confirma **uma origem ativa** em `/`, o teu repositório, a branch, a pasta e os três serviços. Se algo estiver errado, corrige o `.env` e repete este passo. O acesso ao GitHub será testado no arranque.

### Passo 6 — Iniciar o serviço e autorizar o acesso ao GitHub

```bash
./manage.sh setup
```

O `setup` testa o acesso à branch, obtém as imagens, gera o `compose.yml`, inicia os contentores e verifica a resposta HTTP. O `compose.yml` inicial contém apenas um aviso. O gestor preenche as referências das imagens e as pastas a partir de `config/compose.yml.in`.

**Se usaste HTTPS público**, aguarda o fim do comando e segue para o [passo 7](#primeira-publicacao).

<a id="ssh"></a>

#### Se usaste SSH, autoriza a chave de leitura

Mantém `git@` no início do endereço SSH, independentemente do nome da tua conta. A autenticação usa uma chave do serviço. Não coloques um utilizador pessoal, palavra-passe, token ou chave privada no `.env`.

1. No LXC, quando `setup` ou `add` apresentar a chave, copia **apenas a linha pública que começa por `ssh-ed25519`**. Para um repositório de outra pessoa, envia-lhe só essa linha e pede-lhe os passos 2 a 4.
2. No GitHub, abre a página **do repositório que contém o site**. No separador **Settings** desse repositório, escolhe **Deploy keys → Add deploy key**. O endereço segue o formato `https://github.com/PROPRIETARIO/REPOSITORIO/settings/keys`.
3. Em **Title**, escreve um nome que permita reconhecer o servidor, por exemplo `LXC site do professor`. Em **Key**, cola a linha pública completa.
4. **Deixa a caixa “Allow write access” vazia** e confirma com **Add key**. Vazia, permite apenas leitura. Marcada, permite também enviar alterações para o GitHub. Este serviço só precisa de leitura.
5. Volta à consola do LXC e prime Enter. Se tiveres de esperar pelo administrador, interrompe com Ctrl+C no pedido de autorização. Quando a chave estiver registada, repete o comando que interrompeste, por exemplo `./manage.sh setup` ou `./manage.sh add segundo`. Usa o mesmo endereço SSH para reutilizar a chave.

O administrador pode confirmar a permissão nas **Deploy keys** do repositório. Algumas organizações restringem a criação destas chaves. A autorização de leitura abrange o **repositório inteiro**, mesmo com `PUBLISH_DIR=./public_html`. Se o servidor só puder ler uma parte dos ficheiros, coloca os conteúdos autorizados num repositório separado.

<a id="primeira-publicacao"></a>

### Passo 7 — Confirmar que o primeiro site está publicado

Depois de o `setup` terminar, executa estes comandos no LXC.

```bash
./manage.sh status
curl -I http://127.0.0.1:8080/
curl -fsS http://127.0.0.1:8080/
```

| O que verificar | Resultado esperado |
|---|---|
| Contentores em `status` | `sync` obtém os conteúdos, `publish` prepara a publicação e `web` serve o site. Os três estão em execução. |
| Linha `main` | Rota `/` ativa, com HTTP 200. As revisões recebida e publicada coincidem e o publicador indica `OK`. |
| Primeiro `curl` | A resposta começa por `HTTP/1.1 200 OK`. |
| Segundo `curl` | O HTML contém o título ou outro texto que reconheces no teu `index.html`. |

Se aparecer HTTP 503, pode faltar a primeira publicação. Verifica a pasta e a existência de `index.html`, executa `./manage.sh doctor main` e consulta `./manage.sh logs main`. Sai dos registos com **Ctrl+C**. Se corrigiste o `.env`, [aplica as alterações](#aplicar). Se corrigiste o conteúdo no GitHub, aguarda a sincronização ou pede `./manage.sh sync main` e volta a verificar.

**Para abrir o site noutro computador da rede**, faz estas alterações opcionais.

1. Identifica o IPv4 do LXC na rede local com `ip -br -4 address show scope global`. Restringe o acesso à porta na firewall à rede pretendida.
2. Executa `nano .env`, altera `BIND_IP` para esse IPv4 e guarda o ficheiro.
3. Executa `./manage.sh validate` e `./manage.sh plan`. Se o plano estiver correto, executa `./manage.sh apply`.
4. No navegador, abre `http://192.0.2.10:8080/`, substituindo `192.0.2.10` pelo IP real do LXC. Usa esse IP também nos pedidos `curl` seguintes.

**A primeira instalação está concluída.** Podes ficar com um único site. Para continuar, escolhe o que pretendes fazer.

- [Confirmar a sincronização após um commit](#verificacao) e [verificar o agendamento das imagens](#atualizacoes).
- [Adicionar o segundo repositório](#segundo) na mesma instalação. Mantém a tua porta e segue diretamente para `./manage.sh add segundo`.
- [Ligar uma aplicação HTTP](#proxy) em `/loja/` e [preparar os links da aplicação](#prefixo-publico).
- [Configurar o Cloudflare Tunnel](#tunnel) se quiseres publicar o domínio através de outra máquina.
- [Parar, voltar a iniciar ou desinstalar o serviço](#retirar).

<a id="ensaio"></a>

## 2. Tutorial — publicar dois sites na porta 8090

Começa com um site em `/`. Depois, acrescenta `/outra/` e confirma que cada endereço apresenta o conteúdo certo. Se o site principal já funciona nesta versão, podes ir diretamente ao [passo 4](#segundo) e adaptar a porta e a pasta à tua instalação.

Prepara dois repositórios de teste com páginas fáceis de distinguir. Os nomes, endereços e identificadores de commits abaixo são fictícios. Substitui os endereços GitHub pelos teus.

| ID usado pelo gestor | Endereço no LXC | Repositório de conteúdos | Ficheiro a publicar |
|---|---|---|---|
| `main` | `http://127.0.0.1:8090/` | `utilizador/site-principal` | `public_html/index.html` |
| `segundo` | `http://127.0.0.1:8090/outra/` | `utilizador/site-secundario` | `index.html` na raiz |

### Passo 1 — Preparar uma instalação de teste separada

Depois de [preparar o LXC](#preparacao), entra com a conta que tem acesso ao motor. Se já existir um serviço em produção, mantém a pasta, os ficheiros de configuração, as chaves e o túnel desse serviço intactos. Usa apenas a nova pasta para o ensaio.

```bash
kiri ps -a
ss -ltn 'sport = :8090'
```

Confirma que o projeto `static-web-static-site-teste` e a porta `8090` estão livres. Se necessário, escolhe outro `PROJECT_NAME` e outra porta e ajusta os comandos seguintes. Com Docker, usa `docker ps -a` e define `ENGINE=docker` no passo 2.

Se já tens uma cópia de teste da aplicação, entra nessa pasta e confirma o caminho e a branch com os dois últimos comandos. Caso contrário, clona a aplicação numa pasta nova.

```bash
cd ~
git clone --branch main --single-branch \
  https://github.com/jpedrodias/Static_Site_GitHub_Kiri.git Static_Site_GitHub_Kiri_TESTE
cd ~/Static_Site_GitHub_Kiri_TESTE
pwd
git status --short --branch
```

Antes de continuar, confirma que o caminho termina em `/Static_Site_GitHub_Kiri_TESTE`. O comando acima usa a branch `main` da **aplicação**. A variável `GIT_BRANCH` do passo seguinte escolhe a branch do **site**.

### Passo 2 — Configurar o site principal e escolher o modo SPA

```bash
cp -i .env_example .env
chmod +x manage.sh config/git-sync/*.sh
nano .env
```

Edita as 14 variáveis existentes. Neste primeiro arranque deixa `routes.json` por criar.

```dotenv
PROJECT_NAME=static-site-teste
GIT_REPO=git@github.com:utilizador/site-principal.git
GIT_BRANCH=main
SYNC_INTERVAL=60s
PUBLISH_DIR=./public_html
HTTP_PORT=8090
BIND_IP=127.0.0.1
SPA_MODE=false
AUTO_UPDATE=false
UPDATE_TIME=03:00
TZ=Europe/Lisbon
UPDATE_POLICY=patch
AUTO_ROLLBACK=true
ENGINE=kiri
```

- Se o `index.html` estiver na raiz, usa `PUBLISH_DIR=./` e confirma que todos os ficheiros elegíveis se destinam ao público. Para um repositório público podes usar `GIT_REPO=https://github.com/utilizador/site-principal.git`.
- `BIND_IP=127.0.0.1` limita o acesso ao próprio LXC. Para testar no navegador de outro computador, podes definir `BIND_IP` com o IPv4 do LXC na rede local antes do `setup`. Nesse caso, substitui `127.0.0.1` por esse IP em todos os pedidos, por exemplo `http://192.0.2.10:8090/`. Limita o acesso à rede de teste na firewall. `0.0.0.0` escuta em todas as interfaces IPv4.
- `AUTO_UPDATE=false` deixa o agendamento das imagens desativado durante o ensaio. A sincronização de conteúdos continua a cada 60 segundos.

**Como escolher `SPA_MODE`?** Imagina que alguém abre diretamente `/contactos` e não existe um ficheiro ou diretório com esse nome.

| Tipo de site | Valor | Resultado |
|---|---|---|
| HTML estático com páginas como `/contactos.html` ou âncoras como `/#contactos` | `false` | `/contactos` devolve HTTP 404. Os ficheiros existentes continuam acessíveis. |
| Aplicação de página única (SPA) que interpreta `/contactos` em JavaScript | `true` | O Nginx entrega o `index.html` da origem e a aplicação escolhe a vista. |

Usa `true` apenas quando a aplicação tratar esses caminhos no navegador. Numa SPA em `/outra/`, o pedido `/outra/contactos` recorre ao índice do segundo site. Confirma também o [caminho base dos recursos](#encaminhamento).

### Passo 3 — Validar, autorizar e testar a raiz

```bash
./manage.sh validate
./manage.sh plan
```

Numa instalação nova, com os valores do exemplo, deves obter um resultado semelhante a este.

```text
Configuração válida. static-site-teste | origens ativas 1 | proxies ativos 0
Projeto static-web-static-site-teste | kiri
main / git@github.com:utilizador/site-principal.git main ./public_html 60s estático anteriores 1 ativa
Criar publish, sync, web
```

Confirma o nome do projeto antes de iniciar os três serviços.

```bash
./manage.sh setup
```

Se usares SSH, regista a [Deploy Key de leitura](#ssh) em **site-principal** e prime Enter no LXC. Para HTTPS público, o gestor testa diretamente a leitura da branch. Depois do arranque executa os comandos seguintes.

```bash
./manage.sh status main
curl -I http://127.0.0.1:8090/
```

Confirma HTTP 200. Para veres o HTML no LXC, repete o `curl` sem `-I`. No `status main`, os identificadores da revisão recebida e da publicada devem coincidir. Este excerto mostra uma publicação concluída.

```text
  Recebida 1111111111111111111111111111111111111111 | publicada 1111111111111111111111111111111111111111
  Publicador OK 1111111111111111111111111111111111111111
```

<a id="segundo"></a>

### Passo 4 — Adicionar o segundo repositório pelo assistente

O comando exige um **ID**. Neste exemplo, `segundo` é o nome usado nos comandos e `/outra/` é o caminho usado no navegador. Se executares apenas `./manage.sh add`, aparece `the following arguments are required: id`. Basta repetir o comando com o ID.

> **Antes de adicionar a rota**, verifica com `./manage.sh plan` se há alterações pendentes. Os comandos `add`, `disable`, `enable` e `remove` mostram o plano e aplicam também as edições pendentes do `.env` e de `routes.json`. Para rever a nova rota antes de a ativar, segue a [configuração manual](#rotas).

Na pasta da instalação, executa o comando seguinte num terminal interativo.

```bash
./manage.sh add segundo
```

Escreve apenas a resposta à direita de cada `>` e prime Enter.

```text
Tipo de rota [1 Git / 2 proxy] (1) > 1
Rota HTTP > /outra/
Endereço GitHub > git@github.com:utilizador/site-secundario.git
Branch > main
Pasta pública > ./
```

Se o índice estiver em `public_html/index.html`, responde `./public_html` à última pergunta. Para uma origem pública, podes indicar `https://github.com/utilizador/site-secundario.git`.

**Se o segundo repositório for privado**, o gestor apresenta a respetiva chave pública. Abre **site-secundario → Settings → Deploy keys → Add deploy key**. Cola a linha `ssh-ed25519`, deixa **Allow write access** desmarcado, guarda e prime Enter no LXC. Mantém a chave do primeiro repositório. Se interromperes a autorização, regista a chave e repete `./manage.sh add segundo` com as mesmas respostas.

Quando a operação termina com sucesso, o gestor cria ou atualiza `routes.json`, acrescenta `sync-segundo` e `publish-segundo` e recarrega o Nginx. **Não precisas de repetir `setup` ou `apply`.** O site principal continua definido no `.env`. Neste exemplo o segundo site herda `60s` e `SPA_MODE=false`.

<details>
<summary>Ver a entrada que o assistente guarda em routes.json</summary>

```json
{
  "routes": [
    {
      "path": "/outra/",
      "git_repo": "git@github.com:utilizador/site-secundario.git",
      "git_branch": "main",
      "publish_dir": "./",
      "id": "segundo"
    }
  ]
}
```

</details>

### Passo 5 — Confirmar as duas páginas e os cinco contentores

```bash
./manage.sh routes
./manage.sh status
curl -I http://127.0.0.1:8090/
curl -I http://127.0.0.1:8090/outra/
```

Depois da primeira publicação, `routes` deverá mostrar duas linhas ativas. Exemplo com algumas colunas omitidas para facilitar a leitura.

```text
ID       Rota     Branch  Estado  Intervalo  Publicado     HTTP
main     /        main    ativa   60s        111111111111  200
segundo  /outra/  main    ativa   60s        222222222222  200
```

Em `status` confirma os cinco serviços do projeto — `web`, `sync`, `publish`, `sync-segundo` e `publish-segundo`. Um HTTP 200, por si só, não identifica a página apresentada. Repete os pedidos sem `-I` para comparar os títulos no HTML. Se permitiste o acesso pela rede local, abre os dois endereços no navegador com o IP do LXC e verifica também as imagens e o CSS.

Se `/outra/` responder com HTTP 503, pode ainda estar à espera do primeiro índice válido. Consulta apenas essa origem.

```bash
./manage.sh status segundo
./manage.sh doctor segundo
```

O `doctor` verifica também o acesso ao GitHub. Numa rota funcional, as últimas verificações apresentam este resultado.

```text
OK segundo contentores
OK segundo acesso Git
OK segundo escrita nos dados
OK segundo sincronização
OK segundo publicação
OK segundo HTTP
```

Se houver erros, confirma a branch, a pasta pública e a existência de um `index.html` não vazio. Usa `./manage.sh logs segundo` para acompanhar os registos e Ctrl+C para sair. Depois de corrigires a origem, pede uma nova consulta com `./manage.sh sync segundo` e confirma a revisão com `./manage.sh status segundo`. O pedido de sincronização termina antes da publicação.

<a id="gerir-segundo"></a>

### Passo 6 — Desativar, reativar ou remover a segunda rota

Escolhe a operação pelo efeito pretendido. Para manter os dois sites ativos, termina o ensaio no passo 5.

| Objetivo | Comando | O que acontece a `/outra/` |
|---|---|---|
| Suspender a segunda página | `./manage.sh disable segundo` | Retira os dois contentores e conserva a entrada desativada. O caminho fica reservado e devolve HTTP 404. |
| Voltar a publicar | `./manage.sh enable segundo` | Volta a iniciar os dois serviços com a configuração guardada. Confirma HTTP 200 após a publicação. |
| Remover a rota | `./manage.sh remove segundo` | Elimina a entrada de `routes.json` e liberta o caminho. A raiz volta a tratar o pedido e pode devolver 404, um ficheiro existente ou o índice da sua SPA. |

Depois de cada operação, confirma o resultado com `./manage.sh routes` e repete os dois pedidos HTTP do passo 5. A raiz deve continuar disponível. Se `segundo` aparecer como desativada, usa `enable` para a reativar. Se a removeste, a entrada desaparece da tabela. Para a repor, repete [`./manage.sh add segundo` com as respostas do passo 4](#segundo).

`remove` conserva as cópias locais, as publicações e as chaves. O repositório no GitHub também se mantém. Se o acesso deixar de ser necessário, confirma que nenhuma outra rota usa a mesma chave e revoga a Deploy Key no GitHub. Reserva `uninstall` para retirar a instalação inteira.

<a id="configuracao"></a>

## 3. Referência completa do .env

As 14 linhas são obrigatórias. Usa uma ocorrência de cada nome no formato `NOME=valor`, sem espaços à volta de `=`, aspas ou comentários no fim da linha. As linhas vazias e os comentários em linhas próprias começadas por `#` são permitidos.

O gestor prepara os caminhos e as referências das imagens. Não acrescentes `SITE_ID`, `SSH_DIR`, `SYNC_IMAGE`, `PUBLISH_IMAGE` ou `WEB_IMAGE` ao `.env`.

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

<a id="aplicar"></a>

### Aplicar alterações

Depois da instalação, edita o `.env` para alterar o site principal ou as opções comuns e `routes.json` para alterar os sites adicionais. Executa `./manage.sh validate` e `./manage.sh plan`. Se o plano corresponder ao que pretendes, executa `./manage.sh apply` e confirma o resultado com `./manage.sh routes`.

O `restart` reutiliza a configuração instalada. Os comandos de gestão de chaves e `test-auth` leem os ficheiros editados, mesmo antes de aplicares as alterações.

Para mudar **o nome do projeto ou o motor efetivo**, usa primeiro `./manage.sh uninstall` com a instalação antiga acessível. Depois altera o `.env`, valida e executa o `setup`. Haverá uma interrupção. Mudar o endereço Git, a branch ou a pasta cria uma área de publicação independente. Nessa área, o site precisa de uma primeira publicação válida.

<a id="rotas"></a>

## 4. Configurar rotas manualmente ou pela linha de comandos

A raiz `/` pertence sempre a `main`, o identificador interno da origem no `.env`. A branch Git dessa origem pode ter qualquer nome válido. Para adicionar uma rota com perguntas no terminal, usa o [assistente do passo 4](#segundo).

**Edição manual de `routes.json`** — Se já usaste o assistente, edita o ficheiro existente. Se ainda não tens `routes.json`, podes criá-lo com `cp -i routes.example.json routes.json`. O [modelo](routes.example.json) contém quatro repositórios fictícios e um proxy desativado. Retira as entradas que não vais usar e substitui os valores das restantes.

```bash
nano routes.json
./manage.sh validate
./manage.sh plan
```

Confirma as rotas e os serviços previstos antes de aplicar.

```bash
./manage.sh apply
./manage.sh routes
```

**Adição com opções** — Se ainda não criaste a rota `docs`, podes adicioná-la com um único comando.

```bash
./manage.sh add docs --path /docs/ \
  --git-repo https://github.com/utilizador/documentacao.git \
  --git-branch production --publish-dir ./dist \
  --sync-interval 300s --spa-mode true --keep-previous 3
```

Para guardar a rota inativa, acrescenta `--disabled` ao comando anterior. Uma nova origem SSH pode pedir autorização durante a operação. Os comandos `add`, `enable`, `disable` e `remove` mostram o plano e aplicam imediatamente todas as alterações pendentes.

<a id="proxy"></a>

### Ligar uma loja ou uma API por proxy inverso

Se já tens `/` e `/about/`, podes acrescentar `/loja/` sem mudar o `.env`. O Nginx encaminha os pedidos para uma aplicação que já esteja a correr. A aplicação e a base de dados continuam a ser geridas à parte. Os dois repositórios mantêm os mesmos cinco contentores.

**Antes de ativar**, confirma que queres expor a aplicação a quem pode aceder ao site. A aplicação deve gerir o acesso, as sessões e a autorização. Usa apenas serviços de confiança no mesmo domínio. Limita o acesso direto à porta da aplicação na firewall e mantém a base de dados privada.

Revê as alterações pendentes com `./manage.sh plan`. Se o ID `loja` ainda não existir, substitui o endereço pelo da aplicação e executa estes comandos.

```bash
./manage.sh add loja --type proxy --path /loja/ \
  --upstream http://192.168.1.20:5000
./manage.sh status loja
./manage.sh doctor loja
```

Também podes usar `./manage.sh add loja` e escolher `2`. Para preparar a rota sem a expor, usa `--disabled` ou responde `n` à pergunta de ativação. Se já copiaste o modelo, edita o destino da entrada `loja` e usa `./manage.sh enable loja` depois de rever o plano.

Para configurar manualmente, acrescenta este objeto à lista `routes`, conserva as outras entradas e executa `validate`, `plan` e `apply`.

```json
{
  "id": "loja",
  "type": "proxy",
  "path": "/loja/",
  "upstream": "http://192.168.1.20:5000",
  "strip_prefix": true,
  "enabled": true
}
```

O navegador mantém o domínio público. O pedido `/loja?lang=pt` recebe HTTP 308 para `/loja/?lang=pt`. O caminho mais específico tem prioridade, incluindo dentro de uma rota de proxy. Se a aplicação já serve `/about/` internamente, mantém `strip_prefix: true` e [prepara os links para a subpasta](#prefixo-publico).

| Pedido público | `strip_prefix` | Caminho recebido pela aplicação | `X-Forwarded-Prefix` |
|---|---|---|---|
| `/loja/produtos/42?cor=azul` | `true` (por omissão) | `/produtos/42?cor=azul` | `/loja` |
| `/loja/produtos/42?cor=azul` | `false` | `/loja/produtos/42?cor=azul` | Ausente |

Usa `--strip-prefix false` se a aplicação já trata o caminho completo, incluindo `/loja/`. Neste modo, acrescentar o prefixo outra vez produziria endereços como `/loja/loja/about/`.

**Rede e HTTPS.** A ligação do contentor `web` ao destino usa HTTP sem cifragem. Escolhe uma rede privada de confiança. Na mesma máquina, indica um IPv4 privado do anfitrião acessível ao contentor e configura a aplicação para escutar nessa interface. `127.0.0.1` dentro de `web` refere-se ao próprio contentor. Evita apontar para a porta de entrada da própria instalação. Se usares Cloudflare Tunnel, podes conservar o destino do túnel. O Nginx substitui os cabeçalhos de encaminhamento pelo endereço do par imediato, pelo anfitrião pedido e pelo protocolo que recebeu. Se o TLS terminar antes do Nginx, configura o URL público HTTPS na aplicação e testa os redirecionamentos e cookies.

**Pedidos e disponibilidade.** Os sites Git aceitam GET e HEAD. O proxy admite ainda POST, PUT, PATCH, DELETE e OPTIONS. Os filtros de caminhos ocultos, extensões bloqueadas e segmentos ambíguos continuam ativos. O limite normal do Nginx para o corpo do pedido é 1 MiB. A ligação ao destino dispõe de 3 segundos e o intervalo entre leituras de 60 segundos. Esta versão não suporta WebSockets.

| Operação ou falha | Resultado |
|---|---|
| `./manage.sh disable loja` | Fecha o acesso por esta rota com HTTP 404. A aplicação continua a correr. |
| `./manage.sh enable loja` | Volta a encaminhar os pedidos. |
| `./manage.sh remove loja` | Liberta o caminho para a rota superior. |
| Ligação recusada ou tempo esgotado | Em geral HTTP 502 ou 504 apenas nessa rota. O Nginx volta a tentar no pedido seguinte. |
| `./manage.sh logs loja` | Mostra os registos do Nginx partilhados por todas as rotas. Consulta os registos da aplicação no respetivo servidor. |

`routes`, `status` e `doctor` consultam o caminho público da rota através do Nginx local com um GET sem credenciais, sem seguir redirecionamentos. O tempo em `response_ms` mede a resposta até aos cabeçalhos. Com `web` em execução, respostas 2xx, 3xx, 401 e 403 indicam uma rota ativa. Outros 4xx indicam uma rota degradada, por exemplo uma API sem página inicial. Um erro 5xx ou a falta de resposta indica indisponibilidade. O código `0` significa que a consulta local não conseguiu obter uma resposta HTTP em tempo útil. Confirma também o funcionamento pelo domínio público.

`apply` e as atualizações verificam o redirecionamento local ou o bloqueio no Nginx. Uma aplicação externa parada não impede a manutenção dos sites Git. Os comandos SSH, `sync` e `storage` só admitem IDs de origens Git. `sync-all` ignora proxies.

<a id="prefixo-publico"></a>

### Preparar a aplicação para o prefixo público

**`/about/` e `/loja/about/` podem coexistir.** O primeiro endereço abre o site do repositório `about`. No segundo, o Nginx escolhe a rota `loja` e, com `strip_prefix: true`, entrega `/about/` à aplicação externa. A aplicação pode continuar a definir a rota `/about/` sem ter `/loja` fixo no código.

| Quem | Responsabilidade |
|---|---|
| Administrador | Define `path` e `upstream` em `routes.json`. Para mudar o prefixo, edita `path`, revê `./manage.sh plan` e executa `./manage.sh apply`. |
| Nginx | Retira o prefixo do pedido e substitui qualquer `X-Forwarded-Prefix` enviado pelo cliente pelo prefixo configurado, sem a barra final. Por exemplo, `/servicos/loja/` produz `/servicos/loja`. |
| Aplicação externa | Mantém as rotas internas em `/` e `/about/`. Usa o prefixo recebido em cada pedido para gerar os endereços que devolve ao navegador. |

O cabeçalho `X-Forwarded-Prefix` segue no pedido do Nginx à aplicação. O Nginx preserva o HTML, o CSS e o JavaScript da resposta. Se a loja devolver `href="/about/"`, o navegador pede a página do repositório. Um link como `href="about/"` depende da pasta atual e pode falhar numa página profunda.

Gera os endereços com as funções da aplicação, incluindo imagens, folhas de estilo, scripts, ações de formulários e redirecionamentos. Se a aplicação só funcionar na raiz e não permitir configurar a base pública, considera um subdomínio próprio.

**Confia apenas no Nginx da instalação.** Nos exemplos seguintes, a firewall só permite ligações à porta da aplicação a partir do proxy de confiança. Um cliente com acesso direto à porta poderia forjar o cabeçalho. A validação do formato do prefixo, por si só, não identifica o remetente.

Escolhe **um** dos exemplos. Na máquina da aplicação externa, usa uma pasta de teste separada e ativa um ambiente virtual Python. Em Debian, o comando `venv` requer o pacote `python3-venv`.

```bash
python3 -m venv .venv
. .venv/bin/activate
```

Guarda o ficheiro nessa pasta. Substitui `192.168.1.20` pelo IPv4 privado da máquina e confirma que a porta coincide com `upstream`. Os comandos mantêm a aplicação em primeiro plano. Usa outro terminal para os testes e `Ctrl+C` para terminar. O gestor e os contentores do site mantêm as dependências atuais.

<a id="proxy-flask"></a>

<details>
<summary><strong>Flask com ProxyFix e url_for</strong></summary>

Guarda o exemplo em `loja_flask.py`. O [ProxyFix do Werkzeug](https://werkzeug.palletsprojects.com/en/stable/middleware/proxy_fix/) usa um único valor de `X-Forwarded-Prefix` para definir `SCRIPT_NAME`. O [`url_for` do Flask](https://flask.palletsprojects.com/en/stable/quickstart/#url-building) inclui esse prefixo ao gerar os caminhos durante o pedido.

```python
from flask import Flask, redirect, render_template_string, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=0, x_proto=0, x_prefix=1)


@app.get("/")
def inicio():
    return render_template_string("""
        <a href="{{ url_for('sobre') }}">Sobre a loja</a>
        <form method="post" action="{{ url_for('abrir') }}">
          <button>Abrir</button>
        </form>
    """)


@app.get("/about/")
def sobre():
    return "Sobre a loja"


@app.post("/abrir")
def abrir():
    return redirect(url_for("sobre"), code=303)
```

```bash
python3 -m pip install Flask gunicorn
python3 -m gunicorn --bind 192.168.1.20:5000 loja_flask:app
```

Num modelo Jinja, `{{ url_for('static', filename='estilo.css') }}` gera o caminho da folha de estilo. Para um pedido JavaScript, podes guardar `{{ url_for('sobre') }}` num atributo `data-url` e usar `fetch(elemento.dataset.url)`. Assim, o código também funciona se mudares o prefixo.

</details>

<a id="proxy-fastapi"></a>

<details>
<summary><strong>FastAPI com root_path por pedido e request.url_for</strong></summary>

Guarda o exemplo em `loja_api.py`. O FastAPI usa o [`root_path` do ASGI](https://fastapi.tiangolo.com/advanced/behind-a-proxy/) para localizar a aplicação. O adaptador `app` lê o cabeçalho e reconstrói o caminho público numa cópia do [contexto ASGI do pedido](https://www.starlette.io/middleware/#inspecting-or-modifying-the-request). Arranca `loja_api:app` sem `--root-path` para evitar que o servidor acrescente outro prefixo.

```python
import re

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from starlette.datastructures import Headers

api = FastAPI(openapi_url=None)


async def app(scope, receive, send):
    if scope["type"] == "http":
        valores = Headers(scope=scope).getlist("x-forwarded-prefix")
        if valores:
            prefixo = valores[0]
            if len(valores) != 1 or not re.fullmatch(r"(/[A-Za-z0-9_-]+)+", prefixo):
                erro = PlainTextResponse("Prefixo inválido", status_code=400)
                return await erro(scope, receive, send)
            scope = dict(scope, root_path=prefixo, path=prefixo + scope["path"])
            if scope.get("raw_path") is not None:
                scope["raw_path"] = prefixo.encode("ascii") + scope["raw_path"]
    await api(scope, receive, send)


@api.get("/", response_class=HTMLResponse)
async def inicio(request: Request):
    sobre = request.url_for("sobre").path
    abrir = request.url_for("abrir").path
    return f"""
        <a href="{sobre}">Sobre a loja</a>
        <form method="post" action="{abrir}"><button>Abrir</button></form>
    """


@api.get("/about/", response_class=PlainTextResponse)
async def sobre():
    return "Sobre a loja"


@api.post("/abrir")
async def abrir(request: Request):
    return RedirectResponse(request.url_for("sobre").path, status_code=303)
```

```bash
python3 -m pip install fastapi uvicorn
python3 -m uvicorn loja_api:app --host 192.168.1.20 --port 5000 --no-proxy-headers
```

Neste exemplo o adaptador trata apenas o prefixo. A opção `--no-proxy-headers` desativa o tratamento de IP e protocolo pelo Uvicorn. A aplicação usa caminhos no domínio atual e mantém a documentação interativa desativada.

</details>

<a id="testar-prefixo"></a>

#### Testar os links, o formulário e a mudança de prefixo

1. Na máquina da aplicação, antes de a expor, testa `curl -i http://192.168.1.20:5000/` e `curl -i http://192.168.1.20:5000/about/` com o endereço escolhido. Nos dois exemplos, a página inicial inclui `href="/about/"` e a segunda devolve `Sobre a loja`.
2. Com a rota ativa, substitui o domínio abaixo pelo teu e testa a partir de um cliente. O último comando mostra a resposta ao formulário sem seguir o redirecionamento.

```bash
base=https://www.exemplo.pt
curl -i "$base/about/"
curl -i "$base/loja/"
curl -i "$base/loja/about/"
curl -i --data '' "$base/loja/abrir"
```

3. Confirma que `/about/` continua a servir o repositório. A página da loja deve conter `href="/loja/about/"` e `action="/loja/abrir"`. O terceiro pedido deve devolver `Sobre a loja` e o POST deve responder com HTTP 303 e `Location: /loja/about/`.
4. Numa instalação de teste, muda apenas o `path` de `loja` para `/servicos/loja/`. Executa `./manage.sh validate`, `./manage.sh plan` e `./manage.sh apply`. Depois de o Nginx recarregar a configuração, repete os pedidos com o novo prefixo. O link e o redirecionamento devem passar para `/servicos/loja/about/` sem reiniciar a aplicação. Repõe o caminho inicial e volta a aplicar.

**Confirma o conteúdo da resposta.** Durante a [recarga do Nginx](https://nginx.org/en/docs/control.html#reconfiguration), um pedido ainda pode ser tratado com a configuração anterior. Uma SPA na raiz pode devolver HTTP 200 com a página errada. Se aparecer o site principal, repete o GET numa nova ligação depois da recarga e verifica `./manage.sh routes`.

Se a aplicação usar sessões, confirma no navegador o nome e o caminho do cookie. O Nginx adapta `Path=/` para `Path=/loja/`. Usa nomes distintos para cada aplicação e verifica novamente a sessão depois de mudar de caminho. Os [limites de isolamento no mesmo domínio](#encaminhamento) também se aplicam aos proxies.

### Campos de `routes.json`

| Campo | Regra |
|---|---|
| `id` | Obrigatório e único. Entre 1 e 39 caracteres. Começa por uma letra minúscula ASCII e admite minúsculas, algarismos e hífenes. `main` fica reservado. |
| `path` | Obrigatório, único, com barra inicial. O gestor completa a barra final. Até 512 caracteres. Cada segmento admite letras ASCII, algarismos, hífen e sublinhado. |
| `type` | `git` por omissão, compatível com as instalações anteriores. Usa `proxy` para uma aplicação independente. |
| `enabled` | Booleano JSON, inicialmente `true`. |
| `upstream` | Obrigatório só para proxy. Usa `http://IPv4:porta` com IP de `10.0.0.0/8`, `172.16.0.0/12` ou `192.168.0.0/16` e porta de 1 a 65535. Admite uma barra final. Exclui nomes DNS, credenciais, subpastas, parâmetros e fragmentos. |
| `strip_prefix` | Só para proxy. Booleano JSON, inicialmente `true`. |
| `git_repo` | Obrigatório só para Git. Endereço SSH ou HTTPS público do GitHub, terminado em `.git`, sem credenciais incorporadas. |
| `git_branch` e `publish_dir` | Obrigatórios só para Git. Seguem as regras do `.env`. |
| `sync_interval` | Só para Git. Herda `SYNC_INTERVAL` quando omitido. O mínimo é 10 segundos. |
| `spa_mode` | Só para Git. Booleano JSON. Herda `SPA_MODE` quando omitido. |
| `keep_previous` | Só para Git. Inteiro entre 1 e 30. Conta as publicações anteriores, além da ativa. Herda `defaults.keep_previous`, inicialmente 1. O valor de `defaults` aplica-se também ao site principal. |

O objeto exterior exige a lista `routes`. Aceita ainda `defaults` com a opção de retenção. Todas as entradas são validadas, incluindo as desativadas. Chaves JSON repetidas, campos desconhecidos, caminhos ambíguos e tipos incorretos impedem a aplicação. O ficheiro deve pertencer à conta da instalação, ser regular, ter até 1 MiB e impedir a escrita pelo grupo e pelos restantes utilizadores. Para limitar também a leitura, usa `chmod 600 routes.json`.

Sem `routes.json`, a instalação de origem única mantém os três serviços. Se já existirem rotas adicionais instaladas, a ausência do ficheiro bloqueia a alteração. Restaura-o ou grava explicitamente `{"routes": []}` para remover todas. Os comandos operacionais continuam a usar o estado instalado.

<a id="encaminhamento"></a>

### Encaminhamento e aplicações SPA

| Pedido | Resultado com o exemplo |
|---|---|
| `/about?lang=pt` | HTTP 308 para `/about/?lang=pt`. |
| `/about-us/` | Encaminhamento da raiz. |
| `/projetos/robotica/` | Origem `robotica`, mesmo se a origem `projetos` estiver desativada. |
| `/docs/manual/pt` | Ficheiro existente ou índice de `docs` se a SPA estiver ativa. |
| `/docs/.env` ou `/docs/chave.pem` | HTTP 404, mesmo em SPA. |
| Origem Git ativa sem primeira publicação válida | HTTP 503 para os pedidos de conteúdo dessa rota. |
| Rota desativada | HTTP 404. Os prefixos mais específicos mantêm a sua própria configuração. |
| Rota removida | O caminho fica livre. O site superior poderá voltar a responder, incluindo através da sua SPA. |

Cada origem Git ativa acrescenta `sync-<id>` e `publish-<id>`. O Nginx lê as áreas de publicação através de montagens estáveis e recebe uma nova configuração validada. Quando só muda o caminho ou a política SPA, basta recarregar o Nginx. As cópias Git, as configurações de sincronização e os segredos ficam fora dessas montagens. A remoção e a desativação conservam os dados e as chaves locais. A revogação no GitHub continua a ser manual.

**Prepara o site para a subpasta.** Em `/docs/`, o endereço absoluto `/assets/app.js` pede um recurso à raiz. Usa `/docs/assets/app.js` ou uma referência relativa adequada. Numa rota profunda da SPA, `assets/app.js` pode resolver para outra pasta. Configura o caminho base do compilador e do router, verifica os URLs nos ficheiros CSS, o manifesto e o âmbito dos service workers. O gestor preserva o HTML original.

**Usa o mesmo domínio apenas entre origens de confiança.** Caminhos diferentes partilham a [origem no navegador](https://developer.mozilla.org/en-US/docs/Web/Security/Defenses/Same-origin_policy). JavaScript pode ler respostas de outras rotas e partilhar `localStorage`. A opção `Path` dos cookies limita o envio, mas não garante isolamento. Um [service worker](https://developer.mozilla.org/en-US/docs/Web/API/ServiceWorkerContainer/register) com âmbito na raiz pode controlar páginas de várias rotas. Para entidades independentes usa subdomínios separados, cookies restritos ao anfitrião e instalações apropriadas. O suporte automático a subdomínios fica para uma versão futura.

### Falhas e alterações

O gestor compara o estado desejado com `.state/settings.json`. Antes da ativação, valida o Compose e executa `nginx -t` num contentor temporário sem rede. Ao substituir uma rota funcional por uma nova origem Git, espera até 60 segundos por uma publicação válida. Se falhar, tenta repor a configuração anterior. Uma nova rota com autenticação aceite pode ficar pendente enquanto recebe o primeiro conteúdo. A perda posterior de autorização conserva o último site válido.

`status` distingue uma rota ativa, degradada, pendente, parada, indisponível ou desativada. Uma rota degradada pode responder HTTP 200 enquanto serve o último commit válido. A última consulta bem-sucedida inclui consultas sem alterações. O último erro fica disponível após a recuperação. `status --json` escreve um documento JSON com serviços, imagens, agendamento e rotas. Protege a exportação, pois contém os nomes dos repositórios, as branches e os destinos internos dos proxies.

<a id="migracao"></a>

### Primeira atualização de uma instalação antiga

Entra na pasta da instalação com a conta habitual, sem `sudo`. Se `./manage.sh help` já indicar `check-upgrade`, segue diretamente para [atualizar a aplicação](#upgrade). Caso contrário, usa uma vez o gestor incluído num ZIP novo de confiança. Funciona nas instalações de um ou vários sites que já tenham `.state/settings.json`, `.state/images.json` e o Compose gerado pelo gestor.

1. Confirma o destino com `pwd` e `./manage.sh status`. Guarda uma [cópia de segurança](#recuperacao) e reserva uma janela de manutenção. A primeira migração pode recriar os três contentores iniciais. Mantém a conta, o caminho, o nome do projeto, o motor e as 14 variáveis. Deixa a adição de rotas para depois da atualização.
2. Coloca o novo pacote `Static_Site_GitHub_Kiri.zip` na tua pasta pessoal. Confirma a origem e compara o resultado de `sha256sum ~/Static_Site_GitHub_Kiri.zip` com o valor fornecido por quem distribuiu o pacote, se disponível. **O gestor externo vai executar código deste ZIP.**
3. Na pasta do serviço existente, extrai o pacote para uma pasta temporária e pede a comparação. Mantém a mesma sessão e o mesmo diretório de trabalho.

```bash
pacote="$HOME/Static_Site_GitHub_Kiri.zip"
tmp=$(mktemp -d)
python3 -IB -m zipfile -e "$pacote" "$tmp"
gestor="$tmp/Static_Site_GitHub_Kiri/config/manager/manage.py"
python3 -IB "$gestor" check-upgrade --zip "$pacote"
```

4. Revê os ficheiros a alterar. Na versão de origem única, confirma que o gestor anuncia a migração. Se tudo estiver correto, aplica na mesma pasta.

```bash
python3 -IB "$gestor" upgrade --zip "$pacote"
```

5. Confirma `./manage.sh status`, `./manage.sh routes`, `./manage.sh doctor` e abre os endereços no navegador. Nas próximas atualizações já podes usar `./manage.sh upgrade`. Conserva uma cópia do ZIP para recuperação.

O gestor externo usa a pasta **onde executas o comando** como destino. Evita extrair o ZIP sobre o serviço ou fazer `git pull` na instalação ativa. O `compose.yml` distribuído contém apenas o aviso de instalação. O gestor conserva o Compose em uso até validar o candidato.

### Capacidade e retenção

Uma instalação com N origens Git ativas executa 2 × N + 1 contentores e usa três imagens. Os proxies usam o Nginx existente. A tabela resume um ensaio em Debian 13/WSL com Kiri 0.3.4, Git local, páginas mínimas e revisões estáveis. A memória e o CPU são somas de uma amostra de `kiri stats --no-stream` por cenário. O motor, o sistema operativo, transferências reais e picos durante as publicações exigem margem adicional.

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
3. **web** serve os ficheiros através do Nginx em modo de leitura. Nas rotas estáticas aceita GET e HEAD, sem listagem das pastas. Também pode encaminhar pedidos para [serviços HTTP](#proxy). Se ainda não houver uma publicação válida, o pedido a `/` devolve HTTP 503.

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

Com os valores do primeiro teste, executa no LXC os dois comandos seguintes. Se passaste a usar o IP da rede local ou alteraste `HTTP_PORT`, ajusta o endereço.

```bash
./manage.sh status
curl -I http://127.0.0.1:8080/
```

Confirma que os serviços esperados estão em execução e que a raiz responde com **HTTP 200**. No `status`, compara **Recebida** com **Publicada**. Os dois identificadores devem coincidir após a publicação. O diretório físico tem o prefixo `r-` e o publicador deve indicar `OK`. Um HTTP 200, por si só, também pode corresponder à última versão válida depois de um erro.

Para testar uma alteração, faz um commit com uma pequena mudança visível no `index.html` da branch e da pasta certas. Aguarda a sincronização ou executa `./manage.sh sync`. O comando pede a sincronização e termina antes de a publicação ficar concluída. Consulta novamente o estado e verifica a alteração no site.

### Verificação adicional de segurança: versão do Nginx

Para confirmar a versão do Nginx em execução, usa o gestor na pasta da instalação que queres verificar.

```bash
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
| `routes` | Listar caminhos, tipos, origens, estados e respostas HTTP. Para Git inclui a branch, o intervalo, a data e a revisão. |
| `add ID` | Adicionar e aplicar uma rota. O ID é obrigatório. [`./manage.sh add segundo`](#segundo) abre o assistente. Consulta `add --help` para ver as opções. |
| `enable ID`, `disable ID` | Ativar ou desativar uma rota adicional sem perder a entrada. |
| `remove ID` | Retirar a entrada e libertar o caminho, preservando dados e credenciais. [Comparar com `disable`](#gerir-segundo). |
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
| `check-upgrade` | Comparar os ficheiros da aplicação com o GitHub ou um ZIP de confiança, sem instalar. |
| `upgrade` | Guardar a versão anterior, atualizar a aplicação e verificar os serviços e rotas. Consulta [as opções de origem](#upgrade). |
| `rollback-upgrade` | [Repor a última versão da aplicação](#rollback-upgrade) a partir da cópia local. |
| `uninstall` | Retirar agendamento, contentores e registos de instalação e imagens. Conserva configurações locais, dados, credenciais e imagens. |

Os comandos SSH, `sync` e `storage` só aceitam IDs Git. Sem ID, os comandos SSH e `sync` usam `main`. As consultas sem ID abrangem a instalação. `_scheduled` é reservado ao agendador. A gestão das chaves usa os ficheiros desejados. As operações de serviço usam o estado instalado.

Depois do `setup`, podes validar o Compose com `kiri compose config --quiet` ou `docker compose config --quiet` e iniciar com `kiri compose up -d` ou `docker compose up -d`. Usa a mesma pasta e o mesmo motor. As imagens estão associadas a etiquetas locais geridas pelo projeto. Usa `./manage.sh update` para as atualizar.

<a id="atualizacoes"></a>

## 8. Arranque automático e atualizações

### Confirmar o arranque após um reinício

1. No Proxmox, confirma que o LXC tem **Options → Start at boot** ativo se deve arrancar com o nó.
2. No LXC, verifica se o motor arranca com o sistema. Para Kiri, usa `systemctl is-enabled kiri.service` e `systemctl is-active kiri.service`. Com Docker de sistema, verifica `docker.service`. Em modo rootless, confirma o serviço da conta.
3. Os contentores têm `restart: unless-stopped`. Deixa o site ativo. Se usaste `./manage.sh stop`, volta a iniciar com `./manage.sh start`.
4. No próximo reinício planeado, confirma o HTTP a partir da máquina do túnel antes de iniciares sessão no LXC. Depois corre `./manage.sh status` e verifica a sincronização. O agendamento das imagens tem requisitos separados.

### Conteúdos, aplicação, imagens e sistema operativo

| Componente | Quando muda | Como verificar |
|---|---|---|
| Conteúdo do site | Git-sync consulta o GitHub a cada `60s` por omissão. | `./manage.sh status` e `./manage.sh logs` |
| Imagens de Nginx, Git-sync e Python | Com agendador disponível, diariamente às `03:00` de Lisboa por omissão. | `./manage.sh status` e registos do agendador |
| Gestor, modelos e auxiliares da aplicação | A pedido, com `./manage.sh upgrade`. | `./manage.sh check-upgrade` |
| Debian do LXC, Kiri ou Docker e Proxmox | Gestão separada a cargo do administrador. | Rotina de manutenção do servidor |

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

### Atualizar e reverter as imagens

Uma atualização pode causar uma breve interrupção. O gestor compara o estado anterior e posterior das rotas e dos serviços. As rotas Git que respondiam têm de continuar a servir o respetivo índice. Para os proxies verifica o redirecionamento ou o bloqueio local. Uma rota já indisponível não provoca por si só a reversão. Cada família de imagens é consultada uma vez por ciclo. Com `AUTO_ROLLBACK=true`, tenta repor as imagens anteriores se a substituição falhar. Esta opção também se aplica ao comando manual `./manage.sh update`. Se nenhuma origem Git estiver disponível, a atualização é adiada. Evita limpezas globais que eliminem as etiquetas de recuperação.

Para verificar sem aplicar, usa `./manage.sh check-updates`. Para aplicar, usa `./manage.sh update` e confirma com `./manage.sh status`. Se precisares de repor as imagens, usa `./manage.sh rollback`. Se o problema for uma alteração no **conteúdo da página**, reverte o commit na branch do GitHub e pede `./manage.sh sync`. O rollback das imagens não altera commits nem repõe o `.env`.

<a id="upgrade"></a>

### Atualizar a aplicação a partir do GitHub ou de um ZIP

O comando atua **na instalação inteira**, incluindo todas as origens. O agendamento de imagens continua independente. Em instalações antigas sem estes comandos, faz primeiro a [migração com o gestor externo](#migracao).

Na pasta da instalação, confirma a conta, o projeto, a porta e os sites em execução. Guarda uma cópia de segurança antes de atualizar. Pode haver uma breve interrupção durante a substituição dos contentores.

```bash
pwd
./manage.sh status
./manage.sh check-upgrade
```

Por omissão, o gestor compara a instalação com a branch `main` de [jpedrodias/Static_Site_GitHub_Kiri](https://github.com/jpedrodias/Static_Site_GitHub_Kiri). Obtém o arquivo da branch por HTTPS em `codeload.github.com`. Funciona mesmo quando instalaste a aplicação por ZIP e não existe uma pasta `.git`.

O resultado mostra o SHA-256 do ZIP, os identificadores das duas versões e os ficheiros a criar ou substituir. Os identificadores representam o conteúdo do código. Uma diferença pode ser uma versão mais antiga ou uma personalização local. A comparação dispensa o motor e não executa código do pacote candidato.

**Escolhe apenas uma origem de confiança.** A atualização executa o código escolhido com as permissões da conta que gere o motor. A origem da aplicação é independente de `GIT_REPO` e das Deploy Keys dos sites. As opções são válidas só para a execução atual.

| Origem | Comando de comparação |
|---|---|
| Projeto oficial, branch `main` | `./manage.sh check-upgrade` |
| Outro repositório público compatível | `./manage.sh check-upgrade --repo https://github.com/dono/projeto --branch main` |
| Outra branch de um repositório público | `./manage.sh check-upgrade --repo dono/projeto --branch testes` |
| ZIP local, incluindo o de um projeto privado | `./manage.sh check-upgrade --zip ~/Downloads/versao.zip` |
| ZIP por HTTPS | `./manage.sh check-upgrade --zip https://exemplo.org/versao.zip` |

Para instalar, **repete as mesmas opções** com `upgrade`. Com a origem oficial e a branch predefinida, basta executar o comando seguinte.

```bash
./manage.sh upgrade
```

Para garantir que o ficheiro não mudou entre a comparação e a instalação, acrescenta `--sha256` seguido dos 64 caracteres apresentados. O exemplo seguinte pede o valor na consola. A confirmação do mesmo conteúdo só comprova a origem se obtiveste o valor de uma fonte de confiança.

```bash
read -r -p "SHA-256 do ZIP verificado > " soma
./manage.sh upgrade --zip ~/Downloads/versao.zip --sha256 "$soma"
```

O ZIP pode ter os ficheiros na raiz ou numa única pasta. Deve incluir os módulos de atualização, o gestor, os modelos e os auxiliares desta aplicação. São recusados ficheiros locais de instalação, ligações simbólicas, caminhos perigosos, componentes desconhecidos em `config/` e pacotes incompatíveis. Limites de 16 MiB para a transferência, 8 MiB após descompressão, 1 MiB por ficheiro e 512 entradas.

**O que muda durante a atualização**

1. O gestor exige uma instalação a funcionar, com publicação válida em todas as origens Git ativas. Se houver alterações pendentes no `.env` ou em `routes.json`, revê-as antes de atualizar. Usa `./manage.sh plan` e `./manage.sh apply` apenas se as quiseres aplicar.
2. O gestor guarda o código anterior e os ficheiros gerados que pode alterar. Só instala `manage.sh`, módulos em `config/manager/`, modelos e auxiliares conhecidos. Conserva o `.env`, `routes.json`, conteúdos, chaves e imagens. O histórico Git, a documentação, os testes e o ZIP local ficam como estavam. Numa instalação clonada, o Git poderá indicar ficheiros modificados.
3. O novo gestor valida o Compose e o Nginx, aplica a configuração e confirma os serviços, o índice das origens Git ativas, o HTTP 308 dos proxies sem barra final e o HTTP 404 das rotas desativadas. Se a operação falhar, tenta repor a versão anterior mesmo com `AUTO_ROLLBACK=false`, opção que rege apenas as imagens.
4. No fim, confirma `./manage.sh status`, `./manage.sh routes` e `./manage.sh doctor`. Se a versão já corresponder à origem, o comando termina sem recriar contentores nem substituir a cópia anterior.

<a id="rollback-upgrade"></a>

### Repor a aplicação anterior

```bash
./manage.sh rollback-upgrade
```

Este comando usa a cópia da última atualização bem-sucedida em `.state/upgrade-previous.json`, sem descarregar outro ZIP. Recria os serviços e verifica as rotas. A reposição consome essa cópia. Se a versão antiga não tinha os comandos novos, usa novamente o gestor externo para a atualização seguinte.

Se os ficheiros geridos ou a configuração tiverem mudado entretanto, o gestor bloqueia a reposição para evitar perder alterações. Usa a tua [cópia de segurança](#recuperacao) se precisares de restaurar uma instalação completa. Para repor só as imagens usa `./manage.sh rollback`. Para corrigir conteúdos reverte o commit no repositório do site.

Se houver uma interrupção, conserva `.state/upgrade-pending.json`. O próximo comando que obtenha o bloqueio de gestão tenta repor o estado anterior e pede que revejas a instalação. Se o gestor não arrancar, usa o [gestor externo de confiança](#migracao) na mesma pasta e executa `python3 -IB "$gestor" upgrade --zip "$pacote"` para retomar a recuperação. Em alterações normais das rotas, o registo correspondente é `.state/transaction.json`.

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

<a id="retirar"></a>

### Parar, voltar a iniciar ou desinstalar o serviço

Antes de prosseguir, confirma a pasta com `pwd` e o nome do projeto e a porta com `./manage.sh status`. As operações seguintes afetam **todos os sites dessa instalação**. A raiz `main` é obrigatória. Para retirar só um site adicional, segue as [instruções de gestão da segunda rota](#gerir-segundo).

| Objetivo | Comando | Resultado |
|---|---|---|
| Parar temporariamente | `./manage.sh stop` | Para os contentores e conserva a instalação. |
| Voltar a iniciar | `./manage.sh start` | Inicia os serviços com a configuração instalada. Verifica o resultado com `./manage.sh status`. |
| Desinstalar | `./manage.sh uninstall` | Retira os contentores, o agendamento e os registos de instalação e imagens. Conserva a configuração local, os dados, as credenciais e as imagens. |

Antes de desinstalar, guarda uma cópia do que precisas e retira a rota pública do túnel, se existir. Depois, revoga no GitHub as Deploy Keys que deixaram de ser necessárias. Confirma o resultado no endereço público e verifica qualquer cache que tenhas configurado.

Revogar a chave no GitHub impede futuras leituras com essa chave. **O Nginx pode continuar a servir a última publicação sem acesso ao GitHub.**

<a id="diagnostico"></a>

## 10. Diagnóstico

| Sintoma | O que verificar |
|---|---|
| O instalador exige uma pasta de `root` | Confirma com `pwd` que estás na versão de utilizador, por exemplo `~/Static_Site_GitHub_Kiri`. Usa a conta proprietária dos ficheiros. |
| O Kiri recusa acesso a `/run/kiri/docker.sock` | Testa `kiri ps` com a conta do site. Consulta a secção 1 se faltar a autorização do motor. |
| Há erros de interpolação do Compose ou falta uma variável de imagem | Executa `./manage.sh setup` na pasta correta antes de usar Compose diretamente. |
| O `validate` rejeita o `.env` | Verifica as 14 variáveis, o endereço terminado em `.git`, as linhas duplicadas e os comentários. Remove o endereço de exemplo. |
| `the following arguments are required: id` | Inicia o [assistente](#segundo) com `./manage.sh add segundo`. Indica o caminho `/outra/` quando aparecer `Rota HTTP`. |
| `/outra/` devolve HTTP 404 | Confirma o caminho e o estado com `./manage.sh routes`. Uma rota desativada devolve 404. Se a removeste, a raiz volta a tratar o pedido. [Vê como reativar ou voltar a adicionar a rota](#gerir-segundo). |
| Não aparece `Deploy keys` ou a chave já está registada | Confirma que abriste as definições do repositório, verifica a autorização com o administrador e consulta a [autorização SSH](#ssh). |
| `Permission denied (publickey)` ou `Repository not found` | Confirma proprietário, repositório, chave pública autorizada e acesso SSH de saída. Usa `./manage.sh test-auth` para a raiz ou `./manage.sh test-auth segundo` para a segunda origem já configurada. |
| O GitHub apresenta uma chave de servidor diferente | Compara a chave Ed25519 com as [impressões digitais oficiais](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints) antes de atualizar `config/git-sync/known_hosts`. Mantém ativa a verificação do servidor. |
| O repositório é acessível, mas a branch não existe | Confirma o nome e as maiúsculas de `GIT_BRANCH`. Um repositório vazio precisa de um primeiro commit. |
| O `setup` terminou sem HTTP válido ou aparece 503 | O teste inicial espera cerca de 60 segundos. Os serviços instalados podem continuar a tentar. Verifica a pasta, `index.html` em minúsculas e com conteúdo, `status` e `logs`. |
| O site responde mas mostra uma versão antiga | Compara as revisões e o estado do publicador. Corrige a revisão recusada no GitHub, pede `sync` e volta a testar diretamente no LXC antes de investigar a cache. |
| O proxy responde com 502 ou 504 | Verifica o endereço, a porta, a firewall e o serviço de destino a partir da rede do contentor `web`. Consulta `./manage.sh doctor loja` e `./manage.sh logs loja`. |
| Um link da loja abre o site Git, faltam estilos ou aparece `/loja/loja/` | [Verifica os endereços devolvidos pela aplicação](#testar-prefixo). Confirma que o prefixo é aplicado uma única vez e que `strip_prefix` corresponde às rotas internas. |
| O site abre no LXC, mas o túnel falha | Testa o IP do LXC e a porta a partir da máquina do túnel. Verifica `BIND_IP`, a firewall, o protocolo HTTP e o destino da rota. |
| Erro de escrita nos volumes | Confirma o proprietário da instalação e o UID/GID indicado no `setup`. Com Docker rootless, o UID 0 do contentor corresponde ao utilizador local. O gestor não suporta Docker com `userns-remap`. |
| As imagens não são atualizadas | Confirma o agendador, o acesso da conta ao motor, os registos e o resultado de `./manage.sh check-updates`. O serviço deve estar ativo para aplicar uma atualização. |

### Se tentaste instalar a antiga versão de sistema

Se a versão da pasta `~/static-site` parou antes de arrancar e já configuraste o respetivo `.env`, extrai a versão de utilizador numa **pasta nova** como indicado no [passo 3 da primeira instalação](#instalacao). Em vez de começar a editar de raiz, podes copiar apenas essa configuração para a nova instalação antes do primeiro `setup`.

```bash
cd ~/Static_Site_GitHub_Kiri
cp -i ~/static-site/.env .env
nano .env
./manage.sh validate
./manage.sh plan
./manage.sh setup
```

Confirma que existem as [14 variáveis](#configuracao). A versão de utilizador gera a sua própria chave. Não copies chaves cifradas pela versão de sistema com `systemd-creds`. Se o serviço antigo já estiver ativo, desativa-o antes de reutilizar o nome e a porta ou escolhe um nome e uma porta livres. Se só queres substituir a documentação de um site já ativo, ignora esta migração.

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
