# FURYCUBE M68 HE v2 — Mapa de Comandos RGB, Keymap e Mural (2026-12-06)

Dispositivo: **BY Tech / FURYCUBE M68 HE v2**, USB `372E:10A3`, firmware observado `02 01`, coleção HID `FF60:0061` (interface 2), Output/Input report ID `09` (63 bytes úteis + report ID = 64 bytes; checksum `(255 - ((0x09 + sum(payload[0:62])) % 256)) % 256`).

> Nota de integridade científica: este documento preserva tanto os resultados de Linux de 2026-12-05 quanto os testes Windows e Linux de 2026-12-06, explicando a divergência observada em `06/00` sem apagar evidência anterior.

## 1. Diagnóstico do `06/00` vs `86/00` (Modo personalizado ID 19)

### Sequência oficial verificada no bundle (`vendor-bytech-LsHfqGFv.js` e `RGBLight-BRkYtsrS.js`)
1. Ativar efeito 19: `04/02 [13]` (`changeEffect(Main, 19)`), seguido de `84/01` (`getEffect`).
2. Ler mapa inicial: `86/00` com pares `ID_BE16`, alinhados em lotes de até 11 teclas (`calculateAlignedDataSize(2, 5) = 22` bytes TX → 55 bytes RX).
3. Pintar teclas: debounce de 300 ms → `06/00` com registros `(ID_BE16, R, G, B)` em lotes de até 11 teclas (`calculateAlignedDataSize(5) = 55` bytes TX), imediatamente seguido por `86/00` nos mesmos IDs.
4. **Não existe nenhum comando de commit/flash adicional** em `ILightingService`, `ILightingLegacyService`, `RGBLight-BRkYtsrS.js` ou `session-BzgPUt8a.js`.

### Resolução da divergência Linux (2026-12-05) vs Windows/Linux (2026-12-06)

| Teste executado | Estado inicial do efeito | Comando TX | Eco RX | Readback independente `86/00` | Persistência ao reativar `effect=19` |
| --- | --- | --- | --- | --- | --- |
| Linux 2026-12-05 (`protocol-research.md`) | `effect=2` (Respiração) | `06/00` Esc / lote 3 teclas | Eco idêntico | Retornou cores novas enquanto em `effect=2` | Não testado após reentrar em `effect=19` |
| Windows 2026-12-06 (relatado no superprompt) | `effect=19` (ativo) | `06/00` Esc isolado e 69 teclas em 7 pacotes | Eco idêntico | Permaneceu `(0,165,0)` em Esc | Não alterou `86/00` |
| Linux 2026-12-06 (H1 — 1 tecla e 7 pacotes `total=7, idx=0..6`) | `effect=19` (ativo) | `06/00` Esc `(255,0,0)` / tecla 98 `(0,255,0)` / 4 teclas distantes | Eco idêntico (`00 01 ff 00 00`) | Permaneceu `(0,165,0)` em Esc e `(0,0,0)` na tecla 98 | Não alterou `86/00` |
| Linux 2026-12-06 (H3/H4 — alternância de modo) | `effect=1` (Luz fixa) | `06/00` Esc `(255,0,0)` (1 pacote e 7 pacotes) | Eco idêntico | `86/00` retornou `(255,0,0)` enquanto em `effect=1` | **Ao reativar `effect=19` (`04/02 [13]` ou `04/01 [13,...]`), `86/00` voltou imediatamente para `(0,165,0)`** |

- **Causa raiz resolvida (Linux + captura Frida Windows 2026-12-07):**
  - A falha de persistência de `06/00` no modo personalizado (`effect=19`) observada no Windows (tanto no nosso app quanto no HUB oficial) e no Linux ocorria porque o teclado estava no **Perfil a bordo 0 (`Fn+X`, `90/00 → 0x00`)**, cujo mapa personalizado em flash permanece somente leitura no firmware `02 01` (`Esc=(0,165,0)`).
  - O comando `90/00` (`getProfile`) retorna `data_length=0` com o índice do perfil no byte seguinte (`payload[6]`, `0..2`), razão pela qual `0x00` parecia eco vazio antes. A troca de perfil usa `10/00 [profile_id]` (`0`=Fn+X, `1`=Fn+C, `2`=Fn+V) com verificação via `90/00`.
  - **Nos Perfis 1 (`Fn+C`, `90/00 → 0x01`) e 2 (`Fn+V`, `90/00 → 0x02`), a gravação via `06/00` com `effect=19` ativo foi confirmada em hardware com readback imediato (`matched=True`), persistência após alternar efeito `1 → 19` (`PERSISTED=True`) e persistência após troca de perfil `1 → 0 → 1` (`PERSISTED=True`)**, tanto para tecla unitária quanto para lote de 3 teclas (`1, 30, 43`), com restauração verificada.
  - Na GUI do M68 HE Control, o seletor de Perfis a bordo (`0x90/0x00` e `0x10/0x00`) está integrado na barra lateral (menu rápido) e na aba **Gerenciamento de configurações (Perfis)**. No editor RGB personalizado, quando o teclado está no Perfil 1 (`Fn+X`), a UI avisa automaticamente e oferece botão de 1 clique **"Trocar para Perfil 2 (Fn+C)"**; qualquer divergência de readback continua sendo marcada honestamente como **"Não salvo"**, exibindo separadamente por tecla a cor pretendida e a cor confirmada (`86/00`).

## 2. Keymap e Camadas (`83/p`, `03/p`, `11/p`)

- Fórmula de parâmetro confirmada: `p = (layer & 3) | ((system & 7) << 2)`, com `Windows = 0`, `Mac = 1`.
- Correspondência visual oficial (`session-BzgPUt8a.js`):
  - **Camada padrão** (`layers.default`) → `Normal = 0`
  - **Camada Fn** (`layers.fn`) → `Fn1 = 1`
  - **Camada Fn1** (`layers.fn1`) → `Fn2 = 2`
  - (`Tap = 3` é camada interna, não exibida no seletor de 3 camadas.)
- **Leitura (`83/p`)**: até 9 teclas por pacote (18 bytes TX → 54 bytes RX, 6 bytes por registro `ID_BE16 + code_BE32`). Confirmado nas 69 teclas × 8 parâmetros (4 camadas × Win/Mac) no Linux em 2026-12-06.
- **Escrita (`03/p`)**: mesmos registros de 6 bytes (até 9 teclas/pacote). Confirmado em hardware Linux (2026-12-06) na camada Win Fn2 (`p = 0x02`): Esc ID 1 alterado `00000029 → 0000002A`, confirmado por readback `83/02`, isolamento confirmado em `83/00` (`00000029`) e `83/01` (`00000035`), restaurado para `00000029` e reconfirmado.
- **Redefinir camada (`11/p [01]`)**: implementado com backup JSON automático prévio e diálogo de confirmação explícito (não disparado nos testes automatizados para evitar alterar todas as teclas).
- **Famílias de keycode decodificadas do bundle (`vendor-bytech-LsHfqGFv.js`)**:
  - `0x000000XX`: HID Keyboard/Keypad (incluindo ISO pt-BR: `Ç` `0x33`, `\|/<>` `0x64`, `´\`` `0x2F`, `~^` `0x34`, `/?` `0x87`).
  - `0x00MM0000` / `0x00MMKK00` / `0x00MM00KK`: Modificadores e atalhos combinados.
  - `0x01XXXXXX`: Botões de mouse (`0x01010100`..`0x01050100`).
  - `0x0200XXXX`: Consumer Control (multimídia, navegador, calculadora, brilho da tela).
  - `0x03XXXXXX`: Macros a bordo (`G1..G5`).
  - `0x08XXXXXX`: Controles de iluminação a bordo (efeito, direção, cor, brilho, velocidade — todas as ocorrências da camada Fn1 do M68 HE decodificadas!).
  - `0x0D000000` / `0x0D010000`: Teclas `Fn` e `Fn1`.
  - `0x10KKCCII`: Rapid Fire (`KK` = uso HID, `CC` = repetições, `II` = intervalo em ms).
  - `0x07XXXXXX`, `0x09XXXXXX`, `0x11XXXXXX` e demais códigos desconhecidos: **preservados integralmente em 32 bits como comandos especiais brutos** (`raw_only=True`), nunca truncados a 8 bits nem substituídos automaticamente.

## 3. Mural (`08/01`, `08/02`, `82/0F`, `A1/00`)

- Sonda somente-leitura no hardware Linux (2026-12-06):
  - `82/0F` (`getDeviceFeatures`): retornou 0 bytes (eco vazio).
  - `A1/00` (`getLedBeads` tecla 1): retornou apenas eco `00 01` (sem tabela de LED beads).
- Estratégia oficial selecionada (`Mural--uxkut0c.js`): **`wired-fallback`**:
  - `08/01` (`updateRGB`): pacotes multi-frame fire-and-forget agrupados por cor `[R, G, B, count, id1, ..., idN]`. Em teste com 4 quadrantes (69 teclas), enviou apenas 2 frames HID por quadro.
  - `08/02` (`updateFullKeysRGB`): `[R, G, B]` em 1 frame único quando todas as teclas têm a mesma cor.
- Streaming atua apenas em RAM volátil (não grava em flash); parar o Mural, alternar para o editor RGB, desconectar ou fechar o app restaura o `MainRgb` anterior.
- Confirmação visual presencial dos LEDs físicos durante o streaming Mural permanece pendente de observação pelo usuário (o agente não possui câmera).
