# Superprompt para o AGY — M68 HE Control

Você está continuando um projeto desktop próprio para o teclado FURYCUBE M68 HE, USB `372E:10A3`. O usuário quer um software de instalação real para Windows e Linux, com estrutura de interface fiel ao FURYCUBE HUB que ele mostrou e acabamento visual profissional. O usuário reservou os estilos visuais para você. Trabalhe no repositório `C:\Users\Guilherme\Documents\ChatGPT\Config`; avance até entregar artefatos verificáveis. Responda em português.

## Referências visuais obrigatórias

Abra e compare as cinco capturas fornecidas pelo usuário:

1. `docs/reference/rgb.png` — barra superior, menu lateral, mapa de teclado, painel RGB em duas áreas.
2. `docs/reference/mural.png` — biblioteca de efeitos à esquerda, prévia de teclado central e painel de parâmetros à direita.
3. `docs/reference/advanced-key.png` — teclado persistente e três painéis abaixo.
4. `docs/reference/macro.png` — teclado persistente, ações no cabeçalho e tabela de macros.
5. `docs/reference/parameters.png` — teclado com indicadores por tecla, seleção rápida, abas e três painéis de parâmetros.

O aplicativo original está instalado em `C:\Users\Guilherme\AppData\Local\Programs\FURYCUBE HUB`; seu `resources\app.asar` contém a interface Electron e os módulos `out/renderer/assets`. `tools/inspect_asar.py` permite ler esses arquivos. O usuário autorizou usar capturas e arquivos locais como referência. Não apresente telas fictícias como recursos funcionais. Use marca própria no produto; replique a organização da interface e suas interações úteis.

## Estado implementado

- `src/m68he/qt_gui.py` contém a interface Qt: barra superior, dispositivo/perfil no menu, agrupamento de navegação, teclado ISO/ANSI persistente, páginas RGB, mural, chave básica/avançada, macro, parâmetros, funções, informações, perfis e monitor HID.
- `src/m68he/theme.qss` concentra o estilo. Faça a maior parte do trabalho visual nele e ajuste o layout Qt quando necessário. O programa deve ficar próximo da densidade e hierarquia das capturas, sem copiar imagens do produto original. Atenção a foco, hover, seleção, estados desabilitados, contraste e redimensionamento.
- `src/m68he/protocol.py` e `transport.py` implementam HID. Os comandos de acionamento e Rapid Trigger por tecla fazem escrita seguida de leitura de confirmação. `qt_gui.py` os conecta à página de parâmetros. O monitor mostra TX/RX do nosso processo.
- `src/m68he/layout_iso_pt_br.json` e `layout_ansi.json` são mapas factuais de ID e posição extraídos dos módulos do fabricante. O teclado deste computador é ISO pt-BR, UUID `0x110000000064`, 69 teclas. Confirme rótulos visuais de teclas contra a captura.
- `docs/protocol-research.md` descreve o protocolo, limites e evidências. Leia antes de alterar qualquer comando HID. O usuário pediu uso de REA; o skill `reverse-engineer-anything` foi instalado e uma análise parcial do ASAR foi feita. Há evidências ignoradas em `.analysis/rea-evidence.json`.
- `packaging/windows-installer.iss` cria instalador Inno Setup no Windows. `scripts/build_windows.ps1` gera pasta PyInstaller e `dist/M68HE-Control-Setup.exe`. O instalador foi compilado, executado em modo silencioso e o aplicativo instalado abriu em `C:\Users\Guilherme\AppData\Local\Programs\M68 HE Control`.
- `scripts/build_linux.sh` gera pasta PyInstaller e pacote `.deb`, incluindo `packaging/70-m68he.rules` e `packaging/m68he-control.desktop`. Ainda não foi compilado nem testado em Linux. Para afirmar compatibilidade real, valide em um host Linux com o teclado e ajuste dependências/permissões.
- `README.md` explica execução, instalação e limites. `tests/test_protocol.py` tem três testes que passaram. Uma captura da versão Qt atual está em `.analysis/qt-preview-native2.png` (ignorada pelo Git).

## Tarefas prioritárias

1. Refinar a interface Qt comparando cada página com a captura correspondente: proporções, alinhamento, navegação, mapa de teclas, cartões, abas, tabela, barra superior, espaços e adaptação à janela. A estrutura já existe, mas os estilos ainda são básicos. Não expor controles falsamente ativos.
2. Melhorar a página de parâmetros e a seleção de teclas. A captura tem indicadores sobre keycaps e seleção rápida. Integrar estados de seleção, valores lidos e confirmação de gravação com clareza. Manter gravação apenas nos comandos verificados.
3. Fechar a experiência do instalador Windows: ícone próprio, nome, atalhos, desinstalação, versão e teste de atualização/reinstalação. Gere o instalador final e teste o executável instalado. Se o ícone for criado, não reutilize logo do fabricante sem autorização.
4. Validar o script `.deb` em Linux real, idealmente com o M68 HE conectado. Verifique dependências Qt, `hidraw`, regra udev, entrada do menu, leitura de modelo, acionamento e Rapid Trigger. Registre claramente o que foi testado e o que ficou pendente se não houver host Linux disponível.
5. Atualizar README e documentação com os artefatos finais e limitações; executar os testes relevantes e uma verificação visual do produto instalado.

## Restrições técnicas e honestidade

- Protocolo confirmado no hardware Windows: leitura do modelo, leitura de acionamento `0x93`, escrita `0x13` do **mesmo valor atual** com readback, leitura de Rapid Trigger `0x99`, escrita `0x19` dos **mesmos valores desativados** com readback. Valores alterados/ativados, persistência após reconexão e Linux ainda não foram testados.
- Leitura de brilho `0x84/0x04` e perfil `0x90` retornou eco sem valor. Não habilite escrita de RGB, perfil, remapeamento, macro, zona morta ou firmware só por aparência de interface. Investigue e valide primeiro.
- O monitor do nosso app vê apenas o próprio tráfego HID. `tools/capture_hid.py` pode interceptar chamadas do FURYCUBE HUB com Frida, mas a sessão ociosa observada não produziu escritas. O driver oficial v2 está em `https://he.furycube.com/`; as fontes precisas estão em `docs/protocol-research.md`.
- O pacote Windows é sem assinatura digital. Trate assinatura como requisito de distribuição pública, não como algo já resolvido.
- Se houver ambiguidade entre imitar literalmente a marca e montar um software próprio, mantenha nome e identidade próprios, preservando a estrutura funcional das capturas.

## Comandos

Windows, a partir da raiz:

```powershell
.\scripts\build_windows.ps1
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Linux, a partir da raiz:

```bash
bash scripts/build_linux.sh
```

Ao terminar, forneça links absolutos para instaladores, código e documentação, um resumo preciso dos testes e as lacunas de protocolo que continuam abertas.
