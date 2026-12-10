# FURYCUBE M68HE v2: protocolo HID e acesso no Linux e Windows

Pesquisa e validação em 2026-12-05. Escopo: o teclado conectado neste trabalho aparece como **BY Tech M68 HE**, USB `VID 372E / PID 10A3` (rev `0102`, serial `03003200133931334E545243`). Os identificadores e descritores marcados como “observado” vêm da enumeração e testes locais feitos neste computador (Windows e Linux); o formato dos comandos vem do JavaScript publicado pelo fabricante e do pacote local `FURYCUBE HUB/resources/app.asar`. Não se deve aplicar este protocolo a outro modelo só pelo nome comercial.

## Driver correto

- A [página oficial do M68HE v2](https://www.furycube.com/zh-hans/pages/m68he-v2) aponta para o [driver WebHID `he.furycube.com`](https://he.furycube.com/). O [bundle de marca desse driver](https://he.furycube.com/assets/brand-Cg84hHlK.js) contém `hidFilters: [{productId:0x10a3}, ...]` para FURYCUBE, que corresponde ao PID observado. O mesmo bundle inclui a marca “By Tech”.
- A [página oficial do M30HE/M68HE anterior](https://www.furycube.com/ko/pages/m30) aponta para `driver.furycube.com`, que filtra principalmente `VID 0x19F5` e `VID 0x0C45` e não contém `372E:10A3`.

## Transporte e descritores

- **Observado localmente (Windows e Linux):** interface HID 2, coleção `usagePage FF60 / usage 0061`, Output/Input report ID `09`, 63 bytes de carga útil após o report ID (64 bytes no buffer HIDAPI). Outra coleção `FF00 / 0001` oferece Feature report ID `03` com 63 bytes, sem uso verificado pelo driver.
- O [código do driver v2](https://he.furycube.com/assets/vendor-bytech-B_YZLyGH.js) (e o bundle local `.analysis/app/vendor-bytech-LsHfqGFv.js`) escolhe o report ID do primeiro `outputReports[0].reportId` (`0x09`) e envia via `sendReport`/`inputreport` (nunca `sendFeatureReport` no modo com fio).

| Deslocamento na carga útil | Campo |
| --- | --- |
| 0 | ID do comando |
| 1 | parâmetro |
| 2 | zero para comando comum; em outras operações pode ter finalidade especial |
| 3 | total de pacotes (mínimo 1) |
| 4 | índice do pacote, começando em 0 |
| 5 | comprimento dos dados deste pacote |
| 6–61 | dados, completados com zeros |
| 62 | checksum |

Fórmula de checksum verificada:
`checksum = (255 - ((0x09 + soma(payload[0:62])) mod 256)) mod 256`.

## Comandos identificados e confirmados

Todos os bytes abaixo são **cargas úteis de 63 bytes** para Output report ID `09`, completadas com zeros até o byte 61 e finalizadas com o checksum no byte 62.

| Ação | Bytes iniciais da carga útil | Resposta esperada / observada | Grau de confirmação |
| --- | --- | --- | --- |
| **Ler RGB principal (serviço legado `ILightingLegacyService.getEffect`)** | `84 01 00 01 00 00` | 7 bytes: `efeito índice R G B brilho velocidade` (opcionalmente 8º byte `direction`). Inicial observado: `02 07 00 00 00 0F 01` | **Confirmado em hardware (Windows e Linux)** |
| **Gravar RGB principal (serviço legado `ILightingLegacyService.setEffect`)** | `04 01 00 01 00 07 efeito índice R G B brilho velocidade` | Confirmação + leitura `84/01` correspondente | **Confirmado em hardware (Windows e Linux)** |
| Ler brilho pelo serviço novo (`84/04`) / gravar (`04/04`) | `84 04 00 01 00 00` | Retorna eco sem dados neste teclado. **Não usar `84/04` ou `04/04`** | Eco sem dados (descartado) |
| Ler cor por tecla do modo personalizado (`ILightingLegacyService.getCustomMainLight`) | `86 00 00 01 00 (2*N) [id_hi id_lo]*N` (`N <= 11`) | 5 bytes por tecla (`id_hi id_lo R G B`, até 55 bytes/pacote). Leitura das 69 teclas confirmada em 7 lotes no Linux | **Confirmado em hardware (Linux — 69 teclas)** |
| Gravar cor por tecla do modo personalizado (`ILightingLegacyService.setCustomMainLight`) | `06 00 00 01 00 (5*N) [id_hi id_lo R G B]*N` (`N <= 11`) | Eco dos bytes gravados + readback idêntico em `86/00` (testado unitário `#FFFFFF`/`#000000` na tecla 1 e lote de 3 teclas `1, 98, 99` + restauração) | **Confirmado em hardware com readback (Linux)** |
| Ativar Modo personalizado (`effect = 19`) | `04 01 00 01 00 07 13 00 FF FF FF brilho 01` | Readback `84/01` normaliza `color_index = 7` e `speed = 0`, preservando `effect = 19` e `brilho` (`20 → 18`) | **Confirmado em hardware com readback (Linux)** |
| Streaming em tempo real / Mural (`updateRGB`, `updateFullKeysRGB`, `updateLedBeadColors`) | `08 01 ...`, `08 02 r g b`, `08 04 ...` | Observado apenas em `.analysis/app/vendor-bytech-LsHfqGFv.js` | **Observado apenas no driver** (não testado; Mural opera somente em prévia visual local) |
| Verificar suporte de iluminação (`checkLightingSupported`) | `82 09 00 01 00 00` | No Linux retornou 0 bytes de dados | Eco sem dados |
| Ler perfil atual | `90 00 00 01 00 00` | Retornou eco sem dados neste teclado | Eco sem dados |
| Ler UUID do dispositivo | `82 01 00 01 00 06 00 00 00 00 00 00` | 6 bytes big endian: `11 00 00 00 00 64` (ISO pt-BR, 69 teclas) | **Confirmado em hardware (Windows e Linux)** |
| Ler versão de firmware | `82 02 00 01 00 02 00 00` | 2 bytes: `02 01` | **Confirmado em hardware (Windows e Linux)** |
| Ler atuação da tecla (`0x93`) | `93 00 00 01 00 02 id_hi id_lo` | 5 bytes: `id_hi id_lo travel_hi travel_lo 00` | **Confirmado em hardware (Windows e Linux — 69 teclas)** |
| Ajustar atuação da tecla (`0x13`) | `13 00 00 01 00 05 id_hi id_lo travel_hi travel_lo 00` | Confirmação + leitura `0x93` | **Confirmado com readback** (valor atual na tecla Esc) |
| Ler Rapid Trigger (`0x99`) | `99 00 00 01 00 02 id_hi id_lo` | 8 bytes: `id_hi id_lo enabled press_hi press_lo release_hi release_lo 00` | **Confirmado em hardware (Windows e Linux — 69 teclas)** |
| Ajustar Rapid Trigger (`0x19`) | `19 00 00 01 00 08 id_hi id_lo enabled press_hi press_lo release_hi release_lo 00` | Confirmação + leitura `0x99` | **Confirmado com readback** (estado desativado na tecla Esc) |
| Ler precisão de deslocamento | `82 08 00 01 00 00` | No Linux retornou 0 bytes de dados; escala mantida em `0,01 mm/unidade` | Eco sem dados |

## Matriz de recursos RGB

| Recurso RGB | Comando / Evidência | Status no M68 HE | Comportamento no app |
| --- | --- | --- | --- |
| Efeitos padrão (IDs 0–18) | `84/01` e `04/01` (`ILightingLegacyService` em `vendor-bytech-LsHfqGFv.js`; lista `Ee` em `lighting-C1mV-a8N.js`) | **Confirmado por leitura/escrita HID (Windows e Linux)** para efeitos `0` (Desligado), `1` (Luz fixa) e `2` (Respiração); IDs `3–18` seguem o mesmo registro e limites do driver, mas não foram todos exercitados individualmente | Seletor ativo para IDs 0–18 com gravação + readback |
| Ligado / Desligado (`effect = 0`) | `04/01` com `effect=0` (`Off`) | **Confirmado por leitura/escrita HID no Linux** (`00 00 ff 00 00 0f 01`) | Botão **Desligado** no seletor de efeitos |
| Cor fixa (`color_index = 0`, `R G B`) e paleta rápida | `04/01` com `color_index=0`; no driver (`lighting-C1mV-a8N.js`), `Re = isMixColor => isMixColor ? 7 : 0` | **Confirmado por leitura/escrita HID (Windows e Linux)** com vermelho `#FF0000` e restauração `#000000` | 7 swatches rápidos, seletor HSV interativo e diálogo de cor |
| Cor aleatória / mista (`color_index = 7`) | `04/01` com `color_index=7` | **Confirmado por leitura/escrita HID (Windows e Linux)**. O firmware preserva os canais RGB anteriores ao gravar índice 7; `set_main_rgb` faz staging com índice 0 quando necessário | Toggle **Cor aleatória** |
| Índices preset `1–6` | `MainRgb.color_index` 1–6 | **Observado apenas no protocolo/driver**; não editáveis como cor fixa | Preservados se já vierem do teclado; rejeitados se tentar sobrescrever RGB sem mudar para índice 0 |
| Brilho (`0–20`) | Byte 5 do registro `84/01` e `04/01` | **Confirmado por leitura/escrita HID (Windows e Linux)** (`15→14→15`) | Slider + spinbox `0–20` |
| Velocidade (`1–4`) | Byte 6 do registro `84/01` e `04/01` | **Confirmado por leitura/escrita HID (Windows e Linux)** (`1→2→1`) | Slider + spinbox `1–4` (desabilitado em `Desligado` e `Luz fixa`) |
| Modo personalizado por tecla (ID 19) | `04/01` (`effect=19`), `86/00` (`getCustomMainLight`) e `06/00` (`setCustomMainLight`) em `vendor-bytech-LsHfqGFv.js` | **Confirmado por leitura/escrita HID no Linux**: ativação de `ID 19` + brilho (`20→18`), leitura das 69 teclas em lotes de 11, escrita unitária (`#FFFFFF`, `#000000`) e escrita em lote (`1, 98, 99`) com readback e restauração exata. Peculiaridades observadas: (1) ao gravar `effect=19`, o firmware normaliza `color_index=7` e `speed=0` na leitura `84/01`; (2) entrar em `effect=19` carrega o mapa personalizado salvo em flash para o buffer de leitura `86/00` | Protocolo pronto para integração na UI (atualmente ainda bloqueado como somente leitura até implementação da tela de pintura por tecla) |
| Seleção de área (Luz lateral / Logo) | `Ht(Side)=6`, `Ht(Logo)=11`, `checkLightingSupported` (`82/09` retornou vazio) | **Não confirmado** neste modelo | Apenas **Luz principal** habilitada |
| Mural (imagens/vídeos em tempo real) | `08/01`, `08/02`, `08/04` em `vendor-bytech-LsHfqGFv.js` | **Observado apenas no driver** (não validado) | Degradação explícita: apenas prévia visual local, sem envio HID |

## Testes realizados no hardware real

### Windows (`C:\Users\Guilherme\Documents\ChatGPT\Config`)
- Leitura inicial `0x84/0x01`: `02 07 00 00 00 0F 01` (Respiração, índice 7, RGB `000000`, brilho 15, velocidade 1).
- Gravações reversíveis com readback: brilho `15→14→15`, velocidade `1→2→1`, efeito `2→1→2`, cor fixa vermelha (`01 00 FF 00 00 ...`) e restauração exata do estado inicial (`02 07 00 00 00 0F 01`).
- Validação de leitura, atuação `0x93/0x13` (mesmo valor) e Rapid Trigger `0x99/0x19` (mesmo valor desativado) na tecla Esc.

### Linux (`Ubuntu 24.04`, backend `hidraw` em `/dev/hidraw7`)
- **Backend obrigatório no Linux (`hidraw` vs. `libusb`):** o wheel `hidapi` expõe `hid` (`libusb`, que retorna `usage_page=0` e ignora regras `hidraw`) e `hidraw` (kernel). O transporte usa `import hidraw as hid` no Linux, encontrando exclusivamente a coleção `FF60:0061` da interface 2 sem interferir nas interfaces de digitação.
- **Permissões `udev`/`hidraw`:** regra instalada em `packaging/70-m68he.rules` (`/lib/udev/rules.d/70-m68he.rules` via `.deb` e `/etc/udev/rules.d/99-furycube-m68he-hidraw.rules` no host):
  ```udev
  KERNEL=="hidraw*", SUBSYSTEM=="hidraw", ATTRS{idVendor}=="372e", ATTRS{idProduct}=="10a3", MODE="0660", GROUP="plugdev", TAG+="uaccess"
  ```
- **Leituras confirmadas no Linux:** UUID `0x110000000064` (ISO pt-BR, 69 teclas), firmware `02 01`, 69 teclas de atuação/RT (`0x93`/`0x99`), RGB principal `0x84/0x01` (`02 07 00 00 00 0F 01`) e leitura pontual `0x86/0x00` na tecla 1 (`00 01 84 00 FF`).
- **Escritas RGB com readback confirmadas no Linux (protocolo + CLI + GUI ponta a ponta):**
  - Brilho `15→14→15` (`02 07 00 00 00 0E 01` → `02 07 00 00 00 0F 01`)
  - Velocidade `1→2→1` (`02 07 00 00 00 0F 02` → `02 07 00 00 00 0F 01`)
  - Efeito `2→1 (Luz fixa)` → cor fixa vermelha `#FF0000` (`01 00 FF 00 00 0F 01`)
  - Efeito `0 (Desligado)` (`00 00 FF 00 00 0F 01`)
  - Na interface Qt: aplicação de `Luz fixa`, `#FF0000`, brilho `14` com confirmação visual de readback (`01 00 FF 00 00 0E 01`) e restauração exata via staging (`02 00 00 00 00 0F 01` → `02 07 00 00 00 0F 01`).
- **Validação do Modo personalizado por tecla (`ID 19` / `0x86/0x00` / `0x06/0x00`) no Linux (2026-12-05):**
  - Evidência no driver oficial: `ILightingLegacyService` em `.analysis/app/vendor-bytech-LsHfqGFv.js` (`getCustomMainLight` = `134/0`, `setCustomMainLight` = `6/0`, alinhamento `calculateAlignedDataSize(2, 5)` e `calculateAlignedDataSize(5)` = máx. 11 teclas por pacote de 63 bytes); UI em `.analysis/app/lighting-C1mV-a8N.js` (`props: ['color', 'brightness']`) e `.analysis/app/RGBLight-BRkYtsrS.js` (lê `getCustomMainLight` somente quando `effect === CustomMode`).
  - Leitura das **69/69 teclas** em lotes de 11 via `0x86/0x00` confirmada (22 bytes TX → 55 bytes RX por lote).
  - Escrita unitária na tecla `Esc` (ID 1) via `0x06/0x00`: `#FFFFFF` (`00 01 ff ff ff`) e `#000000` apagada (`00 01 00 00 00`), ambos confirmados por readback `0x86/0x00` e restaurados.
  - Ativação de `effect=19` via `0x04/0x01`: readback `0x84/01` retornou `effect=19, color_index=7, color=(255,255,255), brightness=20, speed=0`; ajuste de brilho `20→18` confirmado (`brightness=18, speed=0`); efeito anterior restaurado com exatidão.
  - Escrita em lote de 3 teclas (`1, 98, 99` = `#FF0000`, `#00FF00`, `#0000FF`) via `0x06/0x00` (15 bytes): eco de 15 bytes + readback idêntico em `0x86/0x00` e restauração exata.
  - Peculiaridades do firmware observadas:
    1. Em `effect=19`, o firmware normaliza `color_index` para `7` e `speed` para `0` (o validador de readback de `set_main_rgb` deve aceitar `speed=0` e `color_index=7` quando `effect == 19`).
    2. Ler `0x86/0x00` **após** ativar `effect=19` carrega o mapa personalizado real da flash no buffer de leitura (ex.: 39 teclas `#000000` + teclas coloridas estáticas, estável mesmo durante efeitos animados posteriores).
- **Pendências de verificação física:** observação visual direta dos LEDs pelo usuário (o agente não possui câmera) e persistência após desconectar/reconectar fisicamente o cabo USB do teclado. Todos os 19 efeitos (`0–18`) não foram testados individualmente no hardware; apenas os citados acima foram exercitados.

## Adendo 2026-12-06 — Divergência `06/00`, Keymap (`83/p`/`03/p`) e Mural (`08/01`/`08/02`)

Ver detalhamento completo em [`docs/M68HE-RGB-KEYMAP-MURAL-COMMANDS.md`](M68HE-RGB-KEYMAP-MURAL-COMMANDS.md).

- **Divergência `06/00` vs `86/00` reproduzida no Linux (2026-12-06):**
  - Os testes Linux de 2026-12-05 (acima) ocorreram com `effect=2` ativo, estado em que `06/00` grava num buffer volátil lido por `86/00`, mas reativar `effect=19` (`04/02 [13]` ou `04/01 [13,...]`) recarrega o mapa da flash (`Esc = (0,165,0)`).
  - Com `effect=19` já ativo (tanto no Windows quanto no Linux), `06/00` ecoa os bytes enviados mas não altera `86/00` (nem em 1 pacote nem em 7 pacotes `total=7`). O editor RGB agora usa máquina de estados por época/geração e marca divergências de readback honestamente como **Não salvo**, preservando o rascunho com opções de **Tentar novamente**, **Descartar rascunho** e **Diagnóstico**.
- **Keymap (`83/p` leitura, `03/p` escrita, `11/p [01]` redefinição) — Confirmado em hardware Linux (2026-12-06):**
  - Leitura das 69 teclas × 8 parâmetros (4 camadas internas × Windows/Mac) confirmada.
  - Escrita reversível com readback confirmada na camada Win Fn2 (`p=0x02`): Esc ID 1 `00000029 → 0000002A → 00000029`, preservando `83/00` (`00000029`) e `83/01` (`00000035`) inalterados.
- **Mural (`08/01` agrupado por cor e `08/02` uniforme) — Integrado via `wired-fallback` (2026-12-06):**
  - `82/0F` (`getDeviceFeatures`) retornou vazio e `A1/00` (`getLedBeads`) retornou apenas eco → estratégia oficial `wired-fallback` selecionada.
  - Streaming de 4 quadrantes (2 pacotes HID em `08/01`) e cor uniforme (1 pacote em `08/02`) validados em transporte com restauração confirmada do `MainRgb` anterior; confirmação visual dos LEDs físicos fica para observação do usuário.


## 2026-12-10 — Retenção do streaming após animação de conexão

**Estado: diagnóstico; retorno óptico rápido não resolvido.** O usuário confirmou o atraso tanto em Luz fixa (1) quanto em Arco-íris (3). A troca manual instantânea ocorre depois que o RGB nativo já voltou, não durante o intervalo escuro. No hardware conectado, `82/01` identificou UUID `0x110000000064` e `82/02` retornou `02 01` (v1.2).

Os registros do aplicativo mostraram confirmação de `MainRgb` em 50–56 ms, brilho 20/20, sem comprovar saída óptica. Reduzir o fade, eliminar o fade, alternar efeito, e escrever um registro temporário desligado não resolveram o atraso observado. Um quadro branco final apenas produziu um clarão; foi removido. As alternâncias extras também foram removidas.

### Evidência estática no firmware publicado v1.4 (não instalado)

Origem: catálogo público `https://hubx.pro/api/v1/firmware/fetch?device_uuid=0x110000000064&type=EXE&current_version=0x0000`, pacote `V1.4_RX195UK版(M68 HE系列)_0.01_B08_8K_ARGB_32K_20260730.zip`, MD5 `b2fc9943b45b2139cd728c0feca84fd4`, verificado antes de extrair. O executável autoextraível foi aberto como ZIP, sem execução. `firmware.bin` tem 164480 bytes, com vetor da aplicação no deslocamento `0x8000`, endereço `0x08010000`. Nenhum firmware foi gravado.

- `0x080226f8`: rotina chamada pelo dispatcher de `08`; acumula os pacotes e interpreta parâmetros 1 (RGB por tecla) e 2 (RGB uniforme). Chama a limpeza de buffers `0x08011208` e sinaliza quadro pronto pelo bit `0x80000000` em `0x2000005c`.
- `0x08021f5c`: consome o quadro pronto e envia os valores ao framebuffer físico. Em `0x08021fb0–0x08021fb4`, arma o contador de `0x20000098` com `0x1f4` = 500.
- `0x080215ac–0x080215ba`: se há quadro pronto **ou** contador diferente de zero, permanece no caminho de streaming e pula o dispatcher dos efeitos nativos.
- `0x08017f86–0x08017f9c`: decrementa o contador e solicita reinicialização do efeito nativo quando chega a zero.
- `0x08022510`: SysTick configurado em SystemCoreClock/2000. `0x0801c762–0x0801c766`: tarefa `0x08017ef8`, que contém o decremento, registrada a cada 20 ticks. A retenção deduzida neste binário é 500 × 20 / 2000 = **5 segundos após o último quadro**.
- Na análise das referências ao contador neste binário, não foi encontrado um comando HID de efeito/brilho que o zere. Isso não prova inexistência de uma rota não identificada. O firmware instalado v1.2 não foi extraído nem analisado; a mesma duração exata nele ainda precisa de medição óptica.

O driver WebHID oficial também separa `updateRGB`/`updateFullKeysRGB` (`08/01`, `08/02`) de `setEffect`/`changeEffect`. A limpeza de saída do Mural mapeia as teclas para preto; não identifica uma liberação imediata do streaming. Fontes consultadas: `https://he.furycube.com/assets/vendor-bytech-B_YZLyGH.js` e `https://he.furycube.com/assets/Mural-DBL1bbAR.js`.

**Restrição do usuário:** manter a animação física. Não substituir por animação apenas na interface, não inserir outra cor para mascarar a espera e não tratar readback como comprovação óptica. Próximo avanço exige encontrar uma rota de liberação válida para este firmware ou outra implementação física que preserve as configurações; não enviar opcodes desconhecidos como correção presumida.
