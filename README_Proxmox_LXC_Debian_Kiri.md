# Proxmox VE · Preparar um LXC Debian com Kiri

Este guia prepara o LXC para gerir contentores com a conta `user_admin`. No final, essa conta consegue executar `kiri ps`, `docker ps` e `docker compose version` sem `sudo`. A instalação do site está no [README principal](README.md).

**Se já usas `pedrodias` e queres manter essa conta**, substitui `user_admin` por `pedrodias` em todos os comandos e salta o `adduser`. Não precisas de criar uma segunda conta nem de mover a instalação existente.

| Onde trabalhar | O que fazer |
|---|---|
| Interface web do Proxmox VE | Criar ou verificar o LXC e o arranque automático. |
| Consola do Debian, como `root` | Atualizar o Debian, preparar a conta, instalar o Kiri e conceder acesso. |
| Sessão Bash de `user_admin` dentro do LXC | Testar o Kiri, configurar o alias e gerir o site. |

> Executa os comandos APT na consola **do LXC Debian**. Confirma o nome da máquina com `hostname` antes de começar. A shell do nó Proxmox administra o próprio servidor de virtualização.

## 1. Preparar o contentor no Proxmox VE

Para uma instalação nova, escolhe **Create CT** no nó pretendido. Se o modelo ainda não estiver disponível, descarrega-o em **Storage → CT Templates → Templates** num armazenamento que aceite modelos de contentores.

| Opção | Configuração sugerida |
|---|---|
| **Template** | Debian 13 Standard (Trixie), para a arquitetura do servidor. |
| **General → Unprivileged container** | Ativar ao criar o LXC. |
| **Options → Features → Nesting** | Ativar para executar contentores dentro do LXC. Esta opção também expõe partes de `procfs` e `sysfs` do anfitrião. |
| **Network** | Escolher a bridge e a VLAN da rede pretendida. Usar um IP fixo ou uma reserva DHCP, com gateway e DNS funcionais. |
| **Options → Start at boot** | Ativar para que o LXC arranque com o nó Proxmox. |

Se o LXC já existe, verifica estas opções sem o recriar. Depois de alterar **Nesting**, faz uma paragem e um novo arranque do LXC numa janela de manutenção. Mantém as restantes opções de segurança se o serviço já funciona.

No cenário deste projeto, a máquina do Cloudflare Tunnel precisa de alcançar o IP do LXC na porta TCP do site, por omissão `8080`. O LXC precisa de saída HTTPS para obter pacotes, imagens e atualizações. Para um repositório por SSH, precisa também de saída TCP para `github.com` na porta `22`.

### Dimensionar uma instalação com várias rotas

O Nginx usa uma única porta TCP, mesmo com várias origens. No Cloudflare Tunnel basta encaminhar o domínio para a porta do LXC. Cada origem Git ativa acrescenta dois contentores ao Nginx comum. Uma [rota de proxy](README.md#proxy) reutiliza esse Nginx. Com 1, 5, 10 e 20 origens são 3, 11, 21 e 41 contentores. Verifica a capacidade do armazenamento, os limites de memória e o número de processos permitidos no LXC.

Num ensaio com 20 origens pequenas em Debian/WSL, os 41 contentores somaram cerca de 322 MiB em repouso. Reserva margem para o motor, o Debian, os downloads e a cópia simultânea dos sites. Os [resultados e limites do ensaio](README.md#rotas) servem de referência inicial. Confirma os valores reais com `kiri stats --no-stream`, `df -h` e `./manage.sh storage`. Antes de reduzir recursos, observa um ciclo de publicação e atualização das imagens.

## 2. Atualizar o Debian como root

Abre **LXC → Console**, entra como `root` e verifica o ambiente.

```bash
hostname
whoami
cat /etc/os-release
ps -p 1 -o comm=
```

Confirma o nome do LXC, a conta `root`, o Debian e o processo `systemd`. Executa cada bloco apenas se o anterior tiver terminado sem erros.

### Atualização inicial de um LXC novo

```bash
apt update -y && apt upgrade -y && apt full-upgrade -y && apt dist-upgrade -y && apt autoclean -y && apt autoremove -y
```

O `&&` interrompe a sequência se um comando falhar. Na ferramenta `apt`, `full-upgrade` e `dist-upgrade` pedem a mesma operação. A sequência acima conserva os dois passos do procedimento original.

**Num LXC já em produção**, faz uma cópia de segurança antes da manutenção e revê as remoções propostas. Podes usar a forma curta seguinte **em vez do bloco anterior**. O `full-upgrade` pode remover pacotes para resolver dependências. O `autoremove` propõe remover dependências que deixaram de ser necessárias.

```bash
apt update && apt full-upgrade && apt autoclean && apt autoremove
```

## 3. Criar a conta de administração

Ainda como `root` no Debian, instala o `sudo`.

```bash
apt install sudo -y
```

Para uma conta nova, executa o comando seguinte e define a palavra-passe quando for pedida. Os campos de informação pessoal podem ficar vazios.

```bash
sudo adduser user_admin
```

Adiciona a conta ao grupo `sudo` e confirma a atribuição. A opção `-aG` conserva os outros grupos.

```bash
sudo usermod -aG sudo user_admin
id user_admin
```

Esta conta pode administrar o Debian do LXC. Se já tinha uma sessão aberta, volta a iniciar sessão depois de concluíres a atribuição de permissões do Kiri, na secção 6.

## 4. Verificar o ping sem privilégios

Este teste é opcional para o Kiri. Em instalações Debian mínimas, o executável `ping` e as ferramentas `getcap` e `setcap` podem estar em falta.

```bash
apt install -y iputils-ping libcap2-bin
getcap /bin/ping
sudo -u user_admin /bin/ping -c 1 127.0.0.1
```

Se o teste funcionar, avança para a secção 5. Se o `ping` falhar por falta de permissão para criar o socket e ainda não tiver `cap_net_raw`, aplica a capacidade ao executável e repete o teste.

```bash
sudo setcap cap_net_raw+p /bin/ping
getcap /bin/ping
sudo -u user_admin /bin/ping -c 1 127.0.0.1
```

O ajuste afeta o ficheiro `ping` e aplica-se aos utilizadores que o executam. Não concede acesso ao socket do Kiri. Se o LXC recusar o `setcap`, mantém o isolamento do LXC e prossegue com a instalação. O teste em `127.0.0.1` verifica apenas o funcionamento local.

## 5. Instalar o Kiri pelo repositório APT oficial

Continua como `root` dentro do Debian. O pacote completo `kiri` inclui o motor, a interface de linha de comandos e o Compose. Não é preciso instalar o Docker Engine para este projeto.

### 5.1. Preparar o acesso HTTPS

```bash
apt update
apt install -y ca-certificates curl
```

### 5.2. Instalar a chave pública do repositório

```bash
install -d -m 0755 /etc/apt/keyrings

curl -fsSL https://download.runkiri.com/kiri-archive-key.asc \
  -o /etc/apt/keyrings/kiri.asc

chmod 0644 /etc/apt/keyrings/kiri.asc
```

Se o `curl` devolver erro, corrige a ligação e repete a transferência antes de continuar. Esta chave pública permite ao APT validar o repositório do Kiri. A chave SSH de acesso ao GitHub é configurada separadamente pelo gestor do site.

### 5.3. Registar o repositório e instalar o pacote

```bash
echo "deb [signed-by=/etc/apt/keyrings/kiri.asc] https://download.runkiri.com stable main" \
  > /etc/apt/sources.list.d/kiri.list

apt update
apt install -y kiri
```

Confirma que o `apt update` terminou sem erros de assinatura e que o pacote instalado vem do repositório pretendido.

```bash
apt-cache policy kiri
```

## 6. Dar acesso ao Kiri à conta user_admin

Como `root`, executa uma vez dentro do LXC.

```bash
kiri host-access user_admin
```

O comando adiciona a conta ao grupo `kiri`, ativa o arranque de `kiri.service`, inicia o serviço e dá acesso ao socket `/run/kiri/docker.sock`. A partir de uma conta que já tenha `sudo`, o comando equivalente é `sudo kiri host-access user_admin`.

**Concede este acesso apenas a administradores de confiança.** Quem controla o motor pode executar contentores como `root` e montar ficheiros do LXC. Não abras o socket a todos os utilizadores.

```bash
systemctl is-enabled kiri.service
systemctl is-active kiri.service
id user_admin
ls -l /run/kiri/docker.sock
```

Espera-se `enabled`, `active` e os grupos `sudo` e `kiri` na conta. Se o serviço falhar, consulta o diagnóstico no fim deste guia.

## 7. Entrar na conta user_admin e testar o motor

Abre uma nova sessão como `user_admin`. Se ainda estiveres na consola como `root`, podes mudar de conta com o comando seguinte.

```bash
su - user_admin
```

A partir deste ponto, executa os comandos como **user_admin**, sem `sudo`.

```bash
whoami
echo "$HOME"
id -nG
kiri ps
kiri compose version
kiri run --rm hello-world
```

Confirma que o nome é `user_admin` e que a pasta pessoal é `/home/user_admin`, salvo personalização. Uma lista vazia em `kiri ps` é normal numa instalação nova. O último comando descarrega uma imagem de teste, executa um contentor e remove esse contentor quando terminar.

## 8. Criar o alias docker no Bash de user_admin

Confirma que estás na conta correta antes de alterar `~/.bashrc`. O bloco seguinte acrescenta a linha apenas se ainda não existir e aplica a alteração à sessão Bash atual.

```bash
grep -qxF "alias docker='kiri'" ~/.bashrc || \
  echo "alias docker='kiri'" >> ~/.bashrc
source ~/.bashrc
```

Testa os comandos numa nova linha da mesma consola.

```bash
type docker
docker ps
docker compose version
```

O `type docker` deve indicar que `docker` é um alias de `kiri`. O alias atua na sessão Bash interativa dessa conta e pode ocultar outro comando `docker` já instalado. Os scripts e as tarefas cron usam os executáveis diretamente.

## 9. Passar à instalação do site

Continua como `user_admin`. Segue o [README principal do serviço](README.md#preparacao) para instalar as dependências do gestor e preparar o repositório. No `.env` do projeto podes escolher explicitamente o motor.

```dotenv
ENGINE=kiri
```

Depois de extrair o projeto e configurar o `.env`, faz o primeiro arranque na pasta da instalação.

```bash
cd ~/Static_Site_GitHub_Kiri
./manage.sh validate
./manage.sh setup
./manage.sh status
```

Se o site já funciona e apenas acrescentaste este guia, não precisas de repetir o `setup`. O `apt upgrade` do LXC passa a poder atualizar o pacote Kiri. Uma atualização do motor pode interromper os contentores por instantes. O comando `./manage.sh update` trata das imagens do site, independentemente da manutenção do Debian.

### Adicionar repositórios na mesma instalação

Para uma instalação antiga sem `check-upgrade`, usa o [gestor externo do ZIP](README.md#migracao), preservando o `.env` e o caminho da pasta. Nas restantes instalações, compara a versão com `./manage.sh check-upgrade` e consulta o [procedimento de atualização da aplicação](README.md#upgrade). O acesso ao GitHub requer saída HTTPS para `codeload.github.com`. Também podes usar um ZIP local de confiança. Reserva uma janela de manutenção e confirma todos os sites depois da atualização.

```bash
cp -i routes.example.json routes.json
chmod 600 routes.json
nano routes.json
./manage.sh validate
./manage.sh plan
./manage.sh apply
./manage.sh routes
./manage.sh doctor
```

Autoriza uma Deploy Key de leitura para cada repositório privado. Testa cada rota no LXC e na máquina do túnel, incluindo um ficheiro CSS ou JavaScript. Depois de um reinício planeado, confirma o acesso antes de iniciares sessão, a execução de cada par de serviços, o estado das rotas e o agendamento. Os contentores têm `restart: unless-stopped`. Uma origem Git sem publicação válida devolve HTTP 503 sem bloquear os restantes sites.

Se usares um proxy, permite a ligação TCP de `web` ao IPv4 privado e à porta HTTP da aplicação. No próprio LXC, usa o endereço de uma interface acessível ao contentor. O endereço `127.0.0.1` dentro do contentor pertence ao próprio Nginx. Restringe a porta da aplicação na firewall e testa `./manage.sh doctor loja` e o acesso pelo domínio público. A aplicação e a base de dados precisam de arranque e manutenção próprios.

O exemplo de configuração agenda as imagens às **03h00** em `Europe/Lisbon`. O procedimento opcional da secção seguinte usa as **04h00** para os pacotes do Debian. Mantém uma margem entre as tarefas e confirma os horários reais da instalação. O Git-sync consulta cada origem segundo o intervalo dessa rota.

## 10. Atualizar o Debian diariamente às 04h00 (opcional)

Executa estes passos como **root na consola do LXC Debian**. O script verifica se está num LXC e recusa a execução no anfitrião Proxmox. O LXC partilha o kernel do anfitrião, pelo que comparar `uname -r` com `/lib/modules` poderia provocar reinícios diários desnecessários.

O agendamento atualiza os pacotes APT, incluindo o Kiri se houver uma atualização disponível. O código e as imagens do site continuam a ser geridos separadamente. Reserva uma janela de manutenção e confirma que tens uma cópia de segurança e que o site volta a arrancar após um reinício.

### 10.1. Instalar o script

Instala as dependências e confirma que o último comando devolve `lxc`. Se devolver outro valor, interrompe a instalação e verifica se estás na consola do contentor.

```bash
apt-get update && apt-get install -y cron util-linux logrotate
date '+%F %T %Z %z'
systemd-detect-virt --container
```

O cron usa a hora local do contentor. Se necessário, configura a hora de Portugal continental antes de ativar a tarefa.

```bash
timedatectl set-timezone Europe/Lisbon
date
```

**Se já tens o ficheiro `updates.sh`**, revê o conteúdo e executa `install -o root -g root -m 0750 updates.sh /usr/local/sbin/updates.sh` na pasta onde o guardaste. Avança para a secção 10.2.

**Se tens apenas este guia**, copia o bloco completo para o terminal, incluindo a última linha. Este procedimento substitui uma eventual versão anterior do script. Guarda primeiro uma cópia se o tiveres personalizado.

```bash
install -o root -g root -m 0750 /dev/null /usr/local/sbin/updates.sh && cat > /usr/local/sbin/updates.sh <<'FIM_SCRIPT'
#!/bin/bash
set -Eeuo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
export DEBIAN_FRONTEND=noninteractive
umask 027

if (( EUID != 0 )) || [[ "$(systemd-detect-virt --container)" != lxc ]]; then
    echo "Executar apenas como root dentro do LXC." >&2
    exit 1
fi

case "$*" in
    autoreboot=true) reboot=true ;;
    autoreboot=false|"") reboot=false ;;
    *) echo "Uso: $0 [autoreboot=true|autoreboot=false]" >&2; exit 2 ;;
esac

exec >>/var/log/lxc-updates.log 2>&1
log() {
    echo "[$(date -Is)] $*"
}
trap 'rc=$?; log "ERRO na linha $LINENO (código $rc). Manutenção interrompida."; exit "$rc"' ERR

exec 9>/run/lxc-updates.lock
if ! flock -n 9; then
    log "Já existe uma execução em curso."
    exit 1
fi

log "Início em $(hostname) | autoreboot=$reboot"
apt-get -o APT::Update::Error-Mode=any update
apt-get -o DPkg::Lock::Timeout=300 -o Dpkg::Options::=--force-confdef \
    -o Dpkg::Options::=--force-confold -y --no-remove dist-upgrade
apt-get autoclean

if [[ ! -f /run/reboot-required ]]; then
    log "Sem pedido de reinício."
elif [[ $reboot == true ]]; then
    log "A agendar o reinício do LXC para daqui a um minuto."
    shutdown -r +1 "Manutenção do Debian concluída"
else
    log "Reinício solicitado, mas o reinício automático está desativado."
fi
log "Fim da manutenção."
FIM_SCRIPT
```

Para editar o ficheiro manualmente, usa `nano /usr/local/sbin/updates.sh`. Guarda com **Ctrl + O**, confirma com **Enter** e sai com **Ctrl + X**.

### 10.2. Fazer a primeira atualização sem reinício automático

Confirma as permissões e valida a sintaxe. Corrige eventuais erros antes de continuar.

```bash
chown root:root /usr/local/sbin/updates.sh
chmod 0750 /usr/local/sbin/updates.sh
bash -n /usr/local/sbin/updates.sh
```

Este teste **instala efetivamente as atualizações**. Os serviços podem reiniciar durante a instalação.

```bash
/usr/local/sbin/updates.sh autoreboot=false
echo "Código de saída: $?"
tail -n 60 /var/log/lxc-updates.log
```

Confirma que o código é zero. O script atualiza os índices, executa o equivalente a `full-upgrade` com remoções bloqueadas e limpa a cache com `autoclean`. Se o APT precisar de remover pacotes, revê a proposta com `apt-get -s dist-upgrade` e segue a secção 2 para manutenção manual. Também se reserva o `autoremove` para revisão manual.

### 10.3. Agendar a execução diária

```bash
cat > /etc/cron.d/lxc-updates <<'CRON'
0 4 * * * root /usr/local/sbin/updates.sh autoreboot=true
CRON
chown root:root /etc/cron.d/lxc-updates
chmod 0644 /etc/cron.d/lxc-updates
systemctl enable --now cron
systemctl restart cron
systemctl status cron --no-pager
```

Confirma que aparece `active (running)`. Não dupliques a tarefa em `crontab -e`. A linha inclui o utilizador `root` porque está em `/etc/cron.d/`. Usa apenas este agendamento. O LXC tem de estar ligado às 04h00. O script impede execuções simultâneas e interrompe a manutenção em caso de erro.

Com `autoreboot=true`, após uma execução bem-sucedida, o script agenda o reinício do LXC para daí a um minuto se existir `/run/reboot-required`, mesmo que o pedido seja anterior. O marcador depende dos pacotes e pode não abranger todas as situações. Para cancelar durante esse minuto, executa `shutdown -c`.

### 10.4. Rodar os registos e verificar a execução

```bash
cat > /etc/logrotate.d/lxc-updates <<'ROTATE'
/var/log/lxc-updates.log {
    weekly
    rotate 8
    compress
    delaycompress
    missingok
    notifempty
    create 0640 root root
}
ROTATE
chown root:root /etc/logrotate.d/lxc-updates
chmod 0644 /etc/logrotate.d/lxc-updates
chmod 0640 /var/log/lxc-updates.log
journalctl -u cron --since today --no-pager | grep lxc-updates
tail -n 60 /var/log/lxc-updates.log
```

A entrada no diário do cron só é esperada após a primeira execução agendada. Para manter as atualizações sem reinício automático, troca `autoreboot=true` por `autoreboot=false` em `/etc/cron.d/lxc-updates`. Para desativar a tarefa, remove apenas esse ficheiro com `rm /etc/cron.d/lxc-updates`.

### 10.5. Comandos de manutenção

| Objetivo | Comando |
|---|---|
| Consultar o horário | `cat /etc/cron.d/lxc-updates` |
| Alterar o horário | `nano /etc/cron.d/lxc-updates` |
| Consultar o registo completo atual | `cat /var/log/lxc-updates.log` |
| Acompanhar a execução até premir Ctrl + C | `tail -f /var/log/lxc-updates.log` |
| Atualizar sem reinício automático | `/usr/local/sbin/updates.sh autoreboot=false` |
| Atualizar e permitir o reinício se solicitado | `/usr/local/sbin/updates.sh autoreboot=true` |
| Cancelar o reinício pendente | `shutdown -c` |

## Diagnóstico rápido

| Sintoma | O que verificar |
|---|---|
| `permission denied` em `/run/kiri/docker.sock` | Na conta em uso, confirma `whoami` e `id -nG`. Se necessário, o administrador repete `kiri host-access user_admin` como `root` no LXC. Abre uma nova sessão da conta. |
| `kiri.service` inativo ou falha ao executar um contentor | Como `root` no LXC, consulta `systemctl status kiri.service --no-pager` e `journalctl -u kiri.service -n 80 --no-pager`. Verifica **Nesting** e a mensagem concreta do motor. |
| `apt` não encontra `kiri` | Verifica `/etc/apt/sources.list.d/kiri.list`, a chave em `/etc/apt/keyrings/kiri.asc`, o DNS e o resultado de `apt update`. Mantém ativa a verificação de assinaturas. |
| `kiri ps` funciona, mas `hello-world` falha no download | Verifica a resolução DNS e a saída HTTPS do LXC para o registo de imagens. |
| `docker` não aponta para o Kiri | Confirma `type docker`, a conta e a shell em uso. Em Bash, repete `source ~/.bashrc`. Para o gestor do site, confirma `ENGINE=kiri`. |
| O site não regressa após um reinício | Verifica o arranque do LXC no Proxmox, o estado de `kiri.service` no Debian e o resultado de `./manage.sh status` na conta do site. Se o tinhas parado manualmente, usa `./manage.sh start`. |

## Referências

- [Proxmox VE · Contentores LXC e opções de arranque](https://github.com/proxmox/pve-docs/blob/master/pct.adoc)
- [Debian · Gestão de pacotes com APT](https://manpages.debian.org/trixie/apt/apt.8.en.html) e [atualizações completas](https://www.debian.org/doc/manuals/debian-handbook/sect.apt-get.en.html)
- [Debian · Grupos de utilizadores](https://manpages.debian.org/trixie/passwd/usermod.8.en.html), [ping](https://manpages.debian.org/trixie/iputils-ping/ping.8.en.html) e [setcap](https://manpages.debian.org/trixie/libcap2-bin/setcap.8.en.html)
- [Kiri · Linux, repositório APT, serviço e permissões](https://docs.runkiri.com/linux/)
- [Debian · Bash, aliases e ficheiros de arranque](https://manpages.debian.org/trixie/bash/bash.1.en.html)

- [Debian · Pedidos de reinício](https://www.debian.org/doc/debian-policy/ch-opersys.html#signaling-that-a-reboot-is-required)
