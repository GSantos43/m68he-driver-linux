# M68 HE Control

Aplicativo desktop local (Qt / Python / HID) para configurar e diagnosticar o teclado **FURYCUBE / BY Tech M68 HE** (`USB 372E:10A3`) no **Linux** e no **Windows**.

## Recursos atuais (v0.9.0)

- **Tela inicial "Bem-vindo! Driver de PC" com fundo fluido monocromático**:
  - Gradientes preto e cinza, animados de forma sutil e com custo baixo de CPU; o fundo pausa automaticamente quando oculto e mantém os controles de **Movimento reduzido** / **Desligar fundo**.
  - O mesmo gradiente pode ser escolhido como fonte **Gradiente fluido** no Mural.
- **Chave básica e camadas funcionais (`0x83/p`, `0x03/p`, `0x11/p`) — NOVO na v0.9.0**:
  - Seletor de **Camada padrão** (`Normal=0`), **Camada Fn** (`Fn1=1`) e **Camada Fn1** (`Fn2=2`) + seletor **Windows / Mac** (`p = (layer & 3) | ((system & 7) << 2)`), teste de tecla e redefinição de camada (`0x11/p [01]`) com backup JSON automático e confirmação.
  - Catálogo pesquisável com todas as categorias (**Chave completa**, **Chave básica** incluindo ISO pt-BR `Ç`/`<`/acentos/`Fn`, **Mouse**, **Editar**, **Navegação**, **Windows**, **Eficiência**, **Sistema**, **Multimídia**, **Iluminação**), seleção por clique, arrastar para a tecla física ou teclado, construtor **Rapid Fire (`0x10`)** e preservação integral em 32 bits de códigos especiais não documentados (`0x07`, `0x09`, `0x11`).
- **Mural reativo a imagem, GIF, vídeo, captura de tela e gradiente fluido (`0x08/01` e `0x08/02`) — NOVO na v0.9.0**:
  - Galeria pessoal **My effects** local (sem nuvem), presets (incluindo **Quadrantes** de calibração), captura de tela com diálogo de escolha/permissão, fonte **Gradiente fluido** compartilhada e salvamento de setups locais em JSON.
  - Canvas central com overlay do teclado recortável (4 alças, arrastar, zoom, girar 90°), média de área em 320×180, controle de brilho, realce de cor, estratégia `wired-fallback` com fila de tamanho 1, deduplicação de frames, estatísticas de FPS/enviados/ignorados/descartados e restauração automática do `MainRgb` ao parar, desconectar ou fechar.
- **Editor de Modo Personalizado por tecla (ID 19) com máquina de estados honesta**:
  - Operações serializadas com controle de época/geração, leitura inicial `0x86/0x00` obrigatória antes de gravar, lotes de até 11 teclas em `0x06/0x00` e preservação do `dirty set` até confirmação independente em `0x86/0x00`.
  - Quando o firmware `02 01` ecoa `0x06/0x00` sem alterar `0x86/0x00` (em efeito 19 ativo), a UI exibe honestamente **Não salvo**, mantém o rascunho visível e oferece **Tentar novamente**, **Descartar rascunho** e **Diagnóstico** por ID (veja [`docs/M68HE-RGB-KEYMAP-MURAL-COMMANDS.md`](docs/M68HE-RGB-KEYMAP-MURAL-COMMANDS.md)).
- **Foco nos LEDs físicos (`0x08/0x01`) + interação avançada no mapa (`KeyboardView`)**:
  - **Foco físico em RAM (`0x08/0x01`)**: ao selecionar teclas nas telas de configuração (*Parâmetros*, *Chave básica*, *Chave avançada*, *Macro*), envia atualização em RAM (`updateRGB`) acendendo as selecionadas em branco e apagando as demais sem regravar a flash, restaurando o efeito anterior ao desmarcar ou trocar de página. O mapa visual do software permanece sempre aceso normalmente.
  - **Seleção múltipla por rastro com o mouse segurado**: segurar e arrastar o mouse sobre o mapa traça um rastro suave e seleciona apenas as teclas por onde o cursor passa (`Shift` soma à seleção e `Ctrl` soma ou remove por rastro).
  - **Feedback ao vivo do teclado físico**: ao pressionar qualquer tecla física não selecionada, a tecla pisca/acende no componente; enquanto mantida pressionada, a animação se sustenta com pulso suave e apaga gradualmente ao soltar.
- **Barra de título própria (sem barra do sistema) e animações em todos os temas**:
  - Janela sem bordas do sistema (`FramelessWindowHint`) com barra superior própria unificada nos 4 temas: navegação por histórico (`←` / `→` / `Alt+←` / `Alt+→`), botão animado de recolher/expandir barra lateral (`Ctrl+B`), menus próprios (`Arquivo`, `Editar`, `Exibir`, `Ajuda`), arraste/maximização nativa e controles `─`, `□`, `×` à direita, além de redimensionamento pelas bordas da janela.
  - Animações suaves em todos os temas: `ToggleSwitch` com deslizamento e interpolação de cor animados (`OutCubic`), troca de páginas em `AnimatedStackedWidget` com `fade-out` + `fade-in` e `translate`, retração animada da barra lateral e transição suave do indicador de curso magnético (`SwitchDepthWidget`).
- **Tela de Temas com 4 temas completos e logo M68 Control**:
  - Página dedicada **Temas** em **Personalização → Temas** (grade 2×2 com `ThemeMockupPreview`), aplicação instantânea ao clicar no cartão/botão e persistência automática entre sessões (`~/.config/m68he-control/settings.json` no Linux e `%APPDATA%\M68HE-Control\settings.json` no Windows).
  - **Shadcn Light** (`src/m68he/theme_shadcn_light.qss`) e **Shadcn Dark** (`src/m68he/theme_shadcn_dark.qss`): baseados nos 17 designs do Figma (`Logo · M68 Control` + 8 telas claras + 8 telas escuras), trazendo o monograma geométrico **M68 Control** (`src/m68he/assets/m68-logo-mark.svg`), cabeçalho dedicado do menu lateral com cartão de status do dispositivo e seletor de perfil, superfícies monocromáticas (`#FFFFFF`/`#FAFAFA`/`#E5E5E5` no claro e `#0A0A0A`/`#141414`/`#262626` no escuro), botões primários de alto contraste (`#171717` / `#FAFAFA`) e indicadores em verde pastel (`#4A9E6B` / `#A7E8BD`).
  - **iOS Dark** (`src/m68he/theme_ios.qss`): baseado nos 8 designs iOS/macOS do Figma (`#000000`, `#1C1C1E`/`#2C2C2E`, pílulas arredondadas e azul `#0091FF`).
  - **Obsidian Dark** (`src/m68he/theme.qss`): tema padrão técnico com destaque esmeralda `#3DDC97`.
  - Suporte via CLI `--theme shadcn_light|shadcn_dark|ios|obsidian`.
- **Identidade visual própria e interface Qt refinada**: ícone vetorial/raster próprio (`src/m68he/assets/m68he-control.svg`, `.png` e `packaging/m68he-control.ico`), barra superior com status de conexão e layout detectado, menu lateral com ícones e organização fiel às telas de referência (RGB, Mural, Chave básica/avançada, Macro, Parâmetros, Temas, Funções, Visão geral, Perfis e Monitor HID).
- **Iluminação RGB principal (`0x84/0x01` / `0x04/0x01`) — NOVO na v0.3.0**:
  - Serviço dedicado separado da UI (`src/m68he/lighting.py`), compartilhando `protocol.py` e `transport.py` entre Linux e Windows.
  - Execução HID em thread dedicada (`HidWorker`), sem travar o thread visual durante conexão, leitura ou gravação.
  - Seletor dos efeitos padrão (`0–18`, incluindo `Desligado`, `Luz fixa` e `Respiração`), `Modo personalizado (19)` exibido como somente leitura, toggle **Cor aleatória** (índice 7 com staging automático de canais RGB), 7 swatches de cor fixa (índice 0), seletor HSV interativo + diálogo de cor, brilho (`0–20`) e velocidade (`1–4`).
  - Aplicação ao vivo no clique/arraste para efeitos, cores, cor aleatória, brilho e velocidade (com debounce suave nos controles deslizantes); **Aplicar ao teclado** confirma e fixa o novo estado de referência, e **Restaurar lido** reverte UI e hardware para a última leitura confirmada. Nenhuma escrita automática ao abrir ou alternar de página; preservação dos valores ao trocar de tela.
- **Mapa de teclado interativo (ISO pt-BR 69 teclas / ANSI 68 teclas)**: legendas conferidas contra o teclado físico ISO pt-BR, indicadores por tecla (profundidade de acionamento lida do teclado e emblema de Rapid Trigger), seleção individual ou múltipla (`Ctrl+clique` / `Shift+clique`) e painel **Seleção rápida** (`Selecionar tudo`, `Seleção reversa`, `Desmarcar`, `WASD`, `Teclas de seta` e `Ler todas as teclas`).
- **Acionamento por tecla (`0x93` / `0x13`) e Rapid Trigger (`0x99` / `0x19`)**: leitura individual ou em lote de todas as 69 teclas em segundo plano, visualizador interativo de curso do switch magnético (`0,10–3,40 mm`), controles sincronizados e escrita seguida de leitura de confirmação (*readback*).
- **Diagnóstico real**:
  - **Visão geral do dispositivo**: produto, fabricante, VID:PID, revisão USB, serial, caminho HID (`hidraw` no Linux), UUID/variante e bytes de firmware (`0x82/0x02`).
  - **Teste de teclas avançado**: captura local em tempo real de eventos `Key down` / `Key up`.
  - **Monitor HID**: registro TX/RX em tempo real do tráfego HID deste processo no relatório `0x09` (64 bytes), com contador e cópia para a área de transferência.

## Escopo validado vs. limitações abertas

| Recurso | Status | Observação |
| --- | --- | --- |
| Descoberta HID segura (`FF60:0061`, interface 2) | **Confirmado (Windows e Linux)** | Usa `hidraw` no Linux (`/dev/hidraw*`), sem abrir interfaces de digitação |
| Leitura de UUID/variante (`0x82/0x01`) e firmware (`0x82/0x02`) | **Confirmado (Windows e Linux)** | ISO pt-BR `0x110000000064`, firmware `02 01` |
| **RGB principal (`0x84/0x01` leitura e `0x04/0x01` escrita + readback)** | **Confirmado por HID (Windows e Linux)** | Testado brilho `15→14→15`, velocidade `1→2→1`, efeitos `0` (Desligado), `1` (Luz fixa), `2` (Respiração), cor fixa `#FF0000` e restauração exata `02 07 00 00 00 0F 01`. Nem todos os 19 efeitos foram testados individualmente; confirmação visual dos LEDs e persistência após reconexão física ficam para verificação presencial |
| Perfis a bordo (`0x90/0x00` leitura e `0x10/0x00` troca) | **Confirmado por HID (Linux)** | Leitura e troca entre Perfil 1 (`Fn+X` / `0`), Perfil 2 (`Fn+C` / `1`) e Perfil 3 (`Fn+V` / `2`) confirmadas com readback (CLI `m68he profile`, `m68he profile-set` e seletor na GUI) |
| Modo personalizado por tecla (`ID 19` / `0x86/0x00` / `0x06/0x00`) | **Confirmado com persistência em flash nos Perfis 2 e 3 (`Fn+C` / `Fn+V`)** | Gravação de 1 tecla e lote de 3 teclas + persistência após alternar efeito `1→19` e troca de perfil `1→0→1` confirmadas no hardware. No Perfil 1 (`Fn+X`), o firmware `02 01` mantém somente leitura; a GUI avisa automaticamente com botão de 1 clique para trocar para o Perfil 2 (`Fn+C`) e exibe cor pretendida vs. confirmada separadamente |
| Mural (imagem/GIF/vídeo/tela/fluido via `0x08/0x01`, `0x08/0x02`) | **Prévia + transporte RAM validados (observação física pendente)** | Estratégia oficial `wired-fallback` selecionada via `0x82/0x0F`; transmissão `0x08/0x01` (4 quadrantes em 2 pacotes) e `0x08/0x02` (uniforme em 1 pacote) + restauração exata de `MainRgb` confirmadas no transporte Linux; confirmação visual presencial dos LEDs pendente pelo usuário |
| Remapeamento básico e camadas (`0x83/p`, `0x03/p`, `0x11/p`) | **Confirmado por HID (Windows e Linux)** | Leitura 69 teclas × camadas (`Normal=0`, `Fn1=1`, `Fn2=2`) + escrita reversível com readback e isolamento entre camadas (`Esc` em Win Fn2 `0x02`: `00000029 → 0000002A → 00000029`), preservando códigos especiais (`0x07`, `0x09`, `0x11`) integralmente em 32 bits. `0x11/p` só executa com backup JSON automático e confirmação explícita |
| Leitura de acionamento (`0x93`) e Rapid Trigger (`0x99`) | **Confirmado (Windows e Linux)** | Leitura das 69 teclas confirmada no Linux |
| Escrita com readback de acionamento (`0x13`) e RT (`0x19`) | **Parcialmente confirmado (Windows e Linux)** | Verificado com os valores atuais na tecla Esc; valores alterados, RT ativado e persistência após reconexão ainda exigem teste dedicado |
| Serviço de brilho novo (`0x84/0x04`) | **Eco sem dados (não usado)** | Retorna eco vazio neste firmware; `0x04/0x04` nunca é enviado |
| Chaves avançadas (MPT/SOCD/DKS/MT), macros a bordo, zona morta, eixo/calibração | **Bloqueado (protocolo pendente)** | Sem controles falsamente ativos |
| Atualização de firmware | **Fora de escopo** | O aplicativo não realiza gravação de firmware por segurança |

Detalhes técnicos completos e matriz RGB estão em [`docs/protocol-research.md`](docs/protocol-research.md).

## Executar a partir do código

Requer Python 3.10+.

### Linux

Após baixar o repositório, abra um terminal na pasta e execute:

```bash
./iniciar.sh
```

O carregamento aparece dentro da própria janela do aplicativo, com o mesmo
cabeçalho da tela inicial. Os recursos visuais são baixados e verificados sem
travar a interface. Ao concluir, a mesma janela muda para a tela inicial. Se a
preparação falhar, a tela oferece **Tentar novamente**. Fechar a janela interrompe
a preparação.

Em uma instalação zerada, o Python e a base gráfica precisam estar disponíveis
antes de qualquer janela poder abrir. O inicializador prepara essa base no
terminal (incluindo pip e `libxcb-cursor0` local no Debian/Ubuntu, se necessário).
Depois disso, os demais recursos são preparados na tela do aplicativo. A primeira
execução precisa de internet e Python 3.10+. O aplicativo não instala pacotes
no sistema nem requer `sudo` para baixar suas bibliotecas. Outras bibliotecas
gráficas podem ser necessárias conforme a distribuição.

Detalhes da preparação dentro do aplicativo ficam em
`~/.cache/m68he-control/startup.log` (ou em `$XDG_CACHE_HOME`).

Para desenvolvimento, após executar o inicializador ao menos uma vez:

```bash
./iniciar.sh --dev
```

Para permitir acesso ao `/dev/hidraw*` sem `sudo`, instale a regra [`packaging/70-m68he.rules`](packaging/70-m68he.rules) (já incluída no pacote `.deb`):

```bash
sudo cp packaging/70-m68he.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=hidraw
```

### Windows

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\m68he-gui.exe
```

## Diagnóstico via CLI

```bash
m68he list
m68he model
m68he firmware
m68he rgb
m68he brightness
m68he rgb-set --effect 1 --color FF0000 --brightness 14
m68he rgb-set --effect 2 --random-color --brightness 15 --speed 1
m68he travel
m68he rapid
m68he monitor --seconds 10
```

O monitor gráfico exibe apenas o tráfego HID **do próprio processo** (não intercepta o FURYCUBE HUB). Feche o FURYCUBE HUB antes de abrir o M68 HE Control para evitar disputa pela interface HID.

## Instaladores e empacotamento

Cada plataforma deve ser empacotada em seu próprio sistema operacional.

### Linux (`.deb`) — compilado e testado

Baixe o [instalador 0.9.1 nos Releases](https://github.com/GSantos43/m68he-driver-linux/releases/tag/v0.9.1). Os instaladores são distribuídos nos Releases; a pasta `dist/` contém apenas os artefatos gerados localmente.

Para gerar o pacote a partir do código:

```bash
bash scripts/build_linux.sh
```

Gera `dist/m68he-control_0.9.5_amd64.deb` contendo:
- Aplicativo autocontido em `/opt/m68he-control/M68HE-Control` e comando `/usr/bin/m68he-control`
- Regra udev `/lib/udev/rules.d/70-m68he.rules` com recarga automática em `postinst`/`postrm`
- Entrada de menu `/usr/share/applications/m68he-control.desktop` (validada com `desktop-file-validate`)
- Ícones próprios em `/usr/share/icons/hicolor/256x256/apps/m68he-control.png` e `scalable/apps/m68he-control.svg`

Para instalar no Debian/Ubuntu:

```bash
sudo apt install ./dist/m68he-control_0.9.5_amd64.deb
```

### Windows (Inno Setup)

Compile diretamente no Windows com:

```powershell
.\scripts\build_windows.ps1
```

Gera `dist/M68HE-Control` e `dist/M68HE-Control-Setup.exe` (v0.9.0, **sem assinatura digital** — assinatura de código é requisito antes de distribuição pública; build do instalador `.exe` deve ser executado e testado em máquina Windows).

## Testes automatizados

```bash
# Linux
.venv/bin/python -m unittest discover -s tests -v

# Windows
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

### Fundos web experimentais (HTML, JavaScript, Paper, Spline e Unicorn)

O Wave Mesh da tela inicial usa Qt WebEngine. Essa dependência já é instalada
automaticamente pelo projeto e é incluída no pacote `.deb` Linux; não é preciso
instalar um extra separado.

No menu **Exibir → Configurar fundo web / HTML** ou no Mural, abra o editor de fundo. Cole HTML ou JavaScript
(módulo), escolha um arquivo local, informe uma URL HTTPS `.splinecode` ou o ID
publicado de uma cena Unicorn. O exemplo inicial usa Paper Shaders por CDN.
Pré-visualize e selecione **Usar na tela inicial** ou **Usar no Mural**. A janela
de prévia precisa permanecer aberta e visível enquanto alimenta o Mural; ao fechá-la,
o Mural volta ao preset Aurora. A captura é configurável de 1 a 30 FPS (10 por padrão).
O menu **Exibir → Restaurar fundo padrão** volta ao Wave Mesh local. Cenas web não são
salvas nos setups do Mural; mantenha o arquivo de origem para reutilização.
Ao escolher **Usar na tela inicial**, a cena é salva nas preferências locais e
restaurada nas próximas aberturas. Restaurar o fundo padrão remove essa preferência.
O tipo **Wave Mesh** disponibiliza a variante noturna do fundo de ondas de pontos,
renderizada localmente; o movimento do cursor desloca as ondas e um clique na área
livre do fundo cria uma ondulação. A prévia também pode ser usada como fonte do Mural.

O conteúdo web executa JavaScript e pode acessar a rede: use apenas conteúdo
confiável. Recursos remotos exigem acesso à internet; compatibilidade depende de
WebGL, da GPU, da disponibilidade dos serviços e das permissões da cena. A carga
HTML concluída não garante que scripts e imagens externos tenham sido carregados.
O código React/JSX precisa ser compilado para JavaScript de navegador antes do uso.

### Perfis mapeados locais

O seletor **Selecionar perfil mapeado…** no drawer aplica um perfil salvo ao slot a bordo atualmente ativo. Em **Gerenciamento de configurações → Perfis mapeados**, use **Criar do teclado** para nomear e salvar as alturas de ativação de todas as teclas e os mapeamentos das camadas Padrão, Fn e Fn1 para Windows e Mac. A altura é global por tecla, conforme o protocolo do teclado.

Em **Gerenciamento de configurações → Perfis mapeados**, selecione um perfil para editar o nome, a altura de cada tecla e os mapeamentos por banco e camada. **Windows / Linux** compartilha o banco Windows do firmware; **Mac** tem seu próprio banco. Use **Salvar perfil** para guardar a edição local ou **Salvar e aplicar** para gravar no teclado. A página também oferece duplicação e exclusão com confirmação dentro da tela. Os dropdowns, a busca, os campos e os controles de altura são próprios do aplicativo e acompanham os quatro temas. Rascunhos precisam ser salvos ou descartados antes de trocar de perfil.

Os perfis ficam em `~/.config/m68he-control/profiles/` (ou `$XDG_CONFIG_HOME/m68he-control/profiles/`). A aplicação valida o layout, salva o estado anterior em `profile-restore-backup.json` e confirma as gravações por leitura. Se houver falha, tenta restaurar esse backup e informa se a restauração ficou incompleta. Perfis locais não incluem RGB, macros ou Rapid Trigger.

No editor, **Teclado visual** reutiliza o mesmo componente e a geometria ISO/ANSI do restante do aplicativo. Selecione a tecla física e clique no botão branco com ícone de teclado para escolher sua função no teclado completo; a função atual fica destacada em branco. A busca aceita símbolos como `|`. No Linux/X11, as legendas são lidas do layout ativo do sistema ao abrir o perfil/seletor, incluindo o resultado com Shift. Quando essa leitura não estiver disponível, o seletor conserva as legendas de referência do aplicativo.

**Aplicar às 3 camadas** é opcional e altera apenas as três camadas do banco selecionado. **Salvar e aplicar** grava o perfil no teclado, de modo que as atribuições passam a funcionar também fora do M68 Control. O layout ativo do sistema operacional ainda determina os caracteres produzidos; trocar esse layout pode mudar os símbolos de uma mesma tecla.

### Fundos visuais por perfil

No editor, **Fundo do perfil** oferece **Sem fundo**, **Coding / Matrix** e **Foco / Gradiente suave**. A escolha tem prévia imediata em toda a interface do M68 Control, incluindo drawer, cabeçalhos e páginas e é guardada pelo botão **Salvar perfil**. Ao selecionar novamente o perfil, sua aparência é restaurada. Duplicar um perfil ou atualizar suas configurações a partir do teclado preserva o fundo.

Matrix usa caracteres verdes em queda lenta, com baixa opacidade e renderização local Qt a até 60 FPS, sem rede ou WebEngine. **Movimento reduzido** mantém a composição estática; a preferência geral de movimento reduzido também é respeitada. Uma única animação compartilhada mantém a continuidade ao navegar e redimensionar a janela, sem reiniciar as colunas. A animação pausa na tela inicial e quando a janela é minimizada. As cores se adaptam aos quatro temas. O fundo é uma preferência local do aplicativo e não altera o RGB nem os mapeamentos do teclado.

Ao capturar ou ativar um perfil, um loading centralizado sobre o fundo desfocado bloqueia novas alterações. O loading permanece durante as leituras, o backup e as gravações com verificação. Se ocorrer falha, o loading fecha e o resultado, incluindo a tentativa de restauração do backup, aparece na área de status do aplicativo.

### Perfis por idioma de entrada

**Layout de entrada** associa um perfil a Português (Brasil/ABNT2), Português (Portugal), Inglês (EUA), Inglês internacional ou Inglês (Reino Unido). O layout atual detectado também é oferecido quando for uma variante adicional. É possível ter dois perfis chamados **Coding**: o seletor mostra o idioma ao lado do nome. O idioma de entrada é independente da geometria física ISO/ANSI e dos bancos Windows/Linux e Mac do teclado.

O drawer e o editor mostram o layout ativo do sistema. A prévia dos símbolos segue o layout associado ao perfil, sem mudar o idioma do sistema operacional. Quando houver diferença, o editor informa. Para trocar o idioma de entrada, use o seletor de idiomas do próprio sistema.

A opção **Ativar ao detectar este layout** é desligada por padrão. Quando habilitada e salva, o aplicativo monitora a troca de layout e aplica o único perfil automático correspondente ao teclado conectado, com loading, backup e verificação. A troca aguarda operações em andamento e rascunhos não salvos; perfis automáticos duplicados para o mesmo layout exigem seleção manual. Uma falha não causa tentativas repetidas a cada segundo. É necessário manter o aplicativo em execução.

A detecção nesta instalação Linux/X11 usa o grupo XKB realmente ativo e preserva as variantes. Em Wayland, onde o XWayland pode informar um layout incorreto, a detecção automática fica indisponível e os perfis continuam selecionáveis manualmente.

### Referência inicial, restauração e marcações

As configurações do perfil entram com fade-in e deslocamento vertical curto. O efeito respeita movimento reduzido e é desativado ao terminar, sem manter uma composição gráfica permanente sobre o formulário.

Cada perfil preserva uma referência inicial imutável de alturas e mapeamentos em todos os bancos e camadas. **Restaurar padrões** oferece confirmação dentro da tela e restaura essa referência no rascunho; **Salvar e aplicar** continua sendo necessário para gravar no teclado. Nome, fundo e idioma de entrada são preservados. Atualizar ou salvar o perfil não substitui sua referência; duplicar copia também os padrões.

No teclado do editor, **verde claro** identifica teclas com altura ou mapeamento diferente da referência para a camada atual, inclusive alterações já salvas. No seletor de funções, **amarelo claro** identifica a função inicial daquela tecla, que pode ser restaurada por clique ou pelo botão **Restaurar função padrão**. Branco continua identificando a função atual; quando atual e padrão coincidem, a tecla fica amarela com um pequeno indicador branco.

A referência é a configuração inicial do perfil, não um mapa de fábrica inferido. Perfis antigos sem referência usam a configuração anteriormente salva como ponto inicial, explicitado na legenda do editor. Não há reset de fábrica automático nem gravações HID para descobrir os padrões.

### Loading de aplicação do perfil

A ativação usa uma adaptação Qt do [loader de PhilibertGentien](https://uiverse.io/PhilibertGentien/smart-pug-99), com traço animado e pequenos deslocamentos em ciclo de quatro segundos. O degradê utiliza os verdes da paleta do aplicativo. Não há card, barra ou texto visível; o loading e o fundo desfocado entram e saem juntos por fade. A animação pausa quando oculta ou minimizada e respeita movimento reduzido. A atribuição MIT está em `src/m68he/assets/uiverse-path-loader.LICENSE.txt`.

### Abas da tecla no editor de perfil

A antiga linha de controles foi substituída pelas abas **Ativação** e **Função**. Ativação reutiliza o mesmo `SwitchDepthWidget` da tela de parâmetros, com visualização do switch, controle numérico próprio e slider de 0,10 a 3,40 mm sincronizados. Função usa o ícone de teclado no título da aba e o botão branco para abrir o teclado de atribuições, mantendo a busca e a função padrão em amarelo. As alterações continuam locais até **Salvar e aplicar**.

### Atalhos globais e bandeja

No editor de perfil, clique em **Atalho global**, pressione uma combinação como **Ctrl+Alt+1** e salve o perfil. **Limpar atalho** remove a combinação após salvar. Os atalhos funcionam em outras aplicações e com a janela oculta na sessão Linux X11; combinações repetidas entre perfis são rejeitadas e conflitos com outros aplicativos são reportados no status. O teclado precisa estar conectado. Operações em andamento e rascunhos pendentes continuam protegidos.

Fechar a janela mantém o aplicativo e o monitoramento em segundo plano quando há uma bandeja disponível. Clique esquerdo no ícone abre **Open M68HE** e **Quit**. **Open M68HE** restaura a janela; **Quit** encerra a comunicação com o teclado e libera os atalhos. O tooltip mostra o último perfil aplicado e notificações informam o resultado enquanto a janela está oculta. Sem bandeja disponível, o fechamento mantém o comportamento de encerrar. Sessões Wayland ainda não têm suporte a atalhos globais nesta implementação.

Durante a aplicação de perfis, o ícone da bandeja é substituído pelo loading verde animado e retorna ao ícone normal ao concluir ou falhar. Isso funciona sem foco e com a janela oculta; nesse caso, o aplicativo não captura o fundo nem abre a janela para mostrar o overlay.

A abertura usa uma única janela nativa recortada inicialmente em um card de 120 × 120. O card cresce até o tamanho da aplicação; então o logo desaparece e o fundo revela o conteúdo. A transição não aplica `QGraphicsOpacityEffect` sobre o WebEngine, evitando a composição duplicada do fundo.


### Importar e exportar perfis

Em **Gerenciamento de configurações → Perfis mapeados**, use **Importar** para abrir um JSON ou **Exportar** para salvar o perfil selecionado com o seletor nativo do sistema. A exportação utiliza a versão salva; salve ou descarte rascunhos antes de transferir. O arquivo `.m68profile.json` contém alturas, os dois bancos e suas três camadas, padrões de restauração, layout de entrada, fundo e atalho global.

A importação valida estrutura, versão, valores e compatibilidade com o conjunto de teclas mostrado no aplicativo. Também aceita o JSON local antigo de um perfil. Cada importação cria uma identidade nova; nomes repetidos recebem o sufixo “importado”. Um atalho já utilizado é removido da cópia e informado no status. A ativação automática por layout é desabilitada na cópia importada para evitar aplicação inesperada. Nenhum comando é enviado ao teclado ao importar; selecione **Salvar e aplicar** para gravar o perfil quando desejar. A exportação confirma a substituição de arquivos existentes e não permite sobrescrever o armazenamento interno de perfis. O limite de importação é 2 MB.
