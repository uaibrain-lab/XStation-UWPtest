# Detroit no Xbox Series S: instalação e coleta de evidências

Pacote gerado pelo workflow **Detroit UWP package** (`.github/workflows/detroit-package.yml`) a partir de um commit da branch `detroit/package-*`. O artefato `detroit-uwp-package` contém:

- `AppPackages/XStation_0.1.<run>.0_x64_Test/XStation_0.1.<run>.0_x64.msix`: host + runtime CUSA08344 + Dozen do mesmo commit;
- `AppPackages/.../Dependencies/x64/Microsoft.VCLibs.x64.14.00.appx`: dependência obrigatória;
- `XStation-Detroit-test.cer`: certificado de teste (novo a cada execução; assunto `CN=PS4Dx12Prototype`);
- `package-sha256.txt`: hashes do pacote, do runtime e do driver, commit e versão;
- `package-contents.txt`: lista de arquivos do `.msix` e resultado da assinatura.

O pacote não contém dados do jogo.

## Instalação (Developer Mode)

1. No Dev Home, anote o endereço do Device Portal (`https://<ip-do-xbox>:11443`) e abra-o no PC.
2. **Home → Add**: envie o `.msix`; marque a opção de pacotes opcionais/dependências e adicione `Microsoft.VCLibs.x64.14.00.appx`. Se o portal pedir certificado, envie o `.cer`.
3. A versão sobe a cada execução do CI (`0.1.<run>.0`), então uma instalação nova atualiza a anterior. Se o portal recusar por troca de certificado, desinstale a versão anterior (os arquivos em `LocalState` são apagados junto: copie-os antes).
4. No Dev Home, selecione **Detroit: Become Human → View details** e mude o tipo de **App** para **Game**. Como App, o processo recebe bem menos memória e GPU.
5. Jogo preparado, em ordem de prioridade: pasta indicada em `LocalState\mounts.txt` (linha `CUSA08344<TAB>caminho`); `LocalState\Games\CUSA08344`; pendrive em `<raiz>\XStation\CUSA08344` (onde o dashboard converte o PKG) ou `<raiz>\CUSA08344`. A pasta precisa ter `GameData` (o PKG convertido). Se ainda não tiver `GameBoot\boot-linked.bin`, a tela mostra **Prepare game**: o app liga `eboot.bin` + `libc.prx` + `libSceFios2.prx`, gera `content.bin`, aceita só o SHA-256 da versão 1.00 e grava `GameBoot` na própria pasta (único lugar escrito no pendrive). Resultado no log: linha `detroit_prepare ok=…`. Uma pasta já preparada no pendrive tem prioridade sobre uma só convertida.

## O que registrar em cada sessão

Antes de começar, anote o hash do commit e a versão (`package-sha256.txt`).

Depois de cada sessão, copie de `LocalState\Titles\CUSA08344` (Device Portal → **File explorer → LocalAppData → <pacote Detroit> → LocalState**):

| Arquivo | O que contém |
|---|---|
| `uwp-host.log` | Eventos do host: `usb_game_scan ...` (drives vistos e pasta usada), `gpu_skipped_work ...` sempre que a contagem muda |
| `tlou-stderr.log` | Log do runtime e do Dozen: linha `dzn: caps SM=... HeapAtomic64=...`, `Skipped GPU work ...`, `Guest translation rejected ...` |
| `tlou-stdout.log` | Saída padrão do runtime |
| `app-memory.csv` | Memória (uso/limite/commit) e FPS de apresentação/únicos ao longo do tempo |
| `stats.txt`, `xbox-renderer-profile.csv` | Estatísticas de quadro e perfil do renderizador |
| `last-exit-reason.txt` | Motivo da última saída (por exemplo, guarda de memória) |
| `native-runtime-crash194.log`, `native-crash194.log`, `runtime-load-exceptions194.log` | Só existem após falhas |

E, para cada capítulo testado, anote: capítulo/cena, o que apareceu errado (com foto ou vídeo do momento), FPS aproximado do HUD, se áudio, cinemáticas, QTEs, vibração e save/load funcionaram, e o horário (para cruzar com os logs).

## Primeiras perguntas a responder

1. A linha `dzn: caps` do `tlou-stderr.log`: o Series S informa SM 6.6 e `HeapAtomic64=1`? Isso decide se os atomics de 64 bits ficam ativos.
2. O HUD mostra `GPU work skipped` em The Hostage? Se sim, quais hashes aparecem em `Skipped GPU work` / `Guest translation rejected`?
3. O jogo chega ao menu, ao primeiro capítulo e ao primeiro save sem `native-*crash*.log`?

Aprovação no CI é evidência de compilação e empacotamento, não de funcionamento no console.

## Pré-carregamento de shaders

Os pipelines usados numa sessão ficam no cache (`LocalState`, sobrevive a atualizações do app; é refeito quando uma versão nova muda o formato dos shaders). Na abertura seguinte eles são compilados antes do jogo: o HUD mostra `Preparing shaders: feitos / total`. No fim o log tem `shader_warmup_complete=true; graphics=…; compute=…; skipped=<entradas velhas>; elapsed_ms=…; reason=…` (reason 0 = cache carregado, 1 = primeira sessão sem cache, 2 = cache incompatível refeito, 3 = cache desligado). A primeira passagem por cada área ainda compila na hora: os shaders do PS4 só aparecem quando o jogo os usa.

## Tela inicial e saves

A tela inicial mostra o estado do jogo (pronto, precisa preparar, não encontrado) e um único botão principal já selecionado: **A** prepara ou inicia. O jogo salva sozinho em `LocalState\Titles\CUSA08344\tlou-bb194-user\savedata`, que é apagado se o app for desinstalado. Com o jogo no pendrive aparecem:

- **Copiar saves para o pendrive** → `<pasta do jogo>\SaveBackup\savedata`. A cópia é feita ao lado e só substitui a anterior quando todos os arquivos chegaram (log `detroit_save_backup ok=…`).
- **Restaurar do pendrive** → pede confirmação; os saves do console não são apagados, ficam em `savedata.before-restore-<data>` (log `detroit_save_restore ok=…`).

Os dois só funcionam antes de apertar Jogar.

## Dependências nativas (2026-12-21)

O 0.1.13.0 não carregou o runtime no console (`tlou-uwp-runtime.dll`, erro 126; o "183" era um `GetLastError` lido tarde demais). O CI tinha montado o pacote com o MSYS2 do dia (SDL3 3.4.22, OpenSSL 4, abseil 2608, x265 224) em vez de `engines/CLANG64-PACKAGES.lock.txt`. Agora:

- `build/msys-pin-lock.ps1` instala as versões exatas do lock antes de compilar e falha se alguma não existir mais no repositório do MSYS2;
- `build/xbox-system-imports.ps1` grava `system-imports.txt` (toda função importada de fora do pacote) e inclui `MSIMG32.dll`/`gdiplus.dll` substitutos que só retornam erro (no console, `libcairo` e `gdk_pixbuf` falham com 126 enquanto `pangowin32`, que usa GDI32/USER32, carrega; só são usados pelos decodificadores SVG/imagem do FFmpeg);
- se o runtime não carregar, o app grava `system-imports-missing.csv` (quem importa, DLL, função) e o log lista o que falta.
- 0.1.16.0 no console: só `SDL3.dll` falhou (127): faltam `USER32!CreateIconFromResourceEx`, `USER32!GetRawInputBuffer` e `IMM32!ImmGetIMEFileNameA`. `build/build-sdl3-xbox.ps1` recompila o SDL3 da versão do lock com `build/xbox-sdl3/xbox_missing_imports.c`, que resolve essas três em tempo de execução (e falha como a API documenta quando não existem).

O artefato `detroit-uwp-package` agora tem só: o `.msix`, `Microsoft.VCLibs.x64.14.00.appx` e o `.cer`. Hashes e a lista de arquivos ficam em `detroit-uwp-package-logs`.
- 0.1.19.0 no console: o runtime carrega e o jogo inicia; `detroit_dozen_probe` mostra `d3d12=1`, `serialize_versioned_root_sig=1`, `dxil_dll=0/126`, `create_instance=-3` (VK_ERROR_INITIALIZATION_FAILED): o Dozen não cria a instância sem o validador DXIL. O pacote agora leva o `dxil.dll` x64 do DXC v1.8.2502 (o mesmo usado em `detroit-dxil.yml`), com a licença em `licenses/dxc`.
- 0.1.20.0 no console: o jogo abre, mostra os menus (3744 quadros apresentados) e cria saves (`Checkpoints`, `Default`); ao entrar no jogo, `driver-diagnostics.log` registra `graphics variant creation failed ... result=0x80070057` e a gravação do command buffer falha (-13, `vk::Result=ErrorUnknown`, STOP). O stream do PSO que falhou (`failed-graphics-variant.stream`) tem `NumRenderTargets=1` com `RTFormats[0]=DXGI_FORMAT_UNKNOWN`, profundidade `D32_FLOAT` e um pixel shader sem saídas; os dois DXIL passam no `dxv`. O Dozen do Detroit deixa de contar slots de cor finais sem formato.

## Shaders do jogo testados fora do console (2026-12-23)

- `engines/CUSA08344/tests/corpus/extract_shaders.py <pasta CUSA08344>` só lê os arquivos do jogo e separa os shaders únicos, inclusive dos blocos compactados `segs` (deflate, pedaços de 64 KB). `run.sh` (Linux/WSL) passa todos pelo tradutor real e pelo `spirv-val`. Shaders e resultados nunca vão para o git.
- Sem abrir os blocos `segs`: 1250 shaders (1214 do `eboot.bin`); 1242 traduzem, todos com SPIR-V válido depois da correção do 0.1.24.0; 8 não traduzem (FP16 + DPP, aparentemente variantes de PS4 Pro; o runtime responde `sceKernelIsNeoMode` = 0).
- Dos 247 shaders que o console usou na sessão do 0.1.20.0, só 131 estão nesses 1250: os outros devem estar nos blocos `segs`. Falta rodar a extração que os abre.
- Pacotes ainda sem teste no console: 0.1.24.0 (principal) e 0.1.23.0 (branch `detroit/package-main-engine`: motor e Dozen da `main`, para comparar).
