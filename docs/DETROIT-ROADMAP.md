# Roadmap — Detroit: Become Human no Xbox Series S

Atualizado em 2026-12-15. Escopo: PS4 CUSA08344 v1.00, aplicativo UWP independente em Developer Mode, usando dump próprio autorizado. Não é um port do executável de PC. Cadeia: GCN → shadPS4 → SPIR-V → Mesa Dozen/NIR → DXIL → D3D12. Não alterar Arara ou os outros títulos nesta fase.

## Definição de concluído

Campanha integral até créditos no Series S, todos os tipos de QTE, áudio audível e sincronizado, cinemáticas, saves persistentes, estabilidade prolongada, ausência de defeitos gráficos relevantes. Meta: saída 1080p, resolução interna sustentável, 30 FPS com p95 de frametime ≤33,3 ms nas cenas-alvo. Sem alegar conclusão com testes CPU, build ou menu. A aprovação de áudio exige som real, não fallback silencioso.

## Caminho crítico e marcos

DET-001 → DET-002 → DET-003/004/005/006 → DET-008/009/010 → DET-013/014 → DET-017 → campanha. DET-007 depende de defeito reproduzido em DET-008; não criar override artificial. Trabalho de código independente pode avançar em paralelo antes da validação em hardware. Um Series S é necessário para o aceite; Series X histórico não substitui essa validação. Se o binário tuned ou Series X não estiver disponível, registrar a lacuna e estabelecer novo baseline no Series S sem afirmar equivalência.

| Marco | ID (prioridade da auditoria) | Pendência / aceite | Estado |
|---|---|---|---|
| M0 | DET-001 P0 | Reconciliar runtime tuned com snapshot, registrar hashes e diff; build limpa, rota The Hostage, 3 boots, 27–30 FPS no X como referência histórica | Aberto: binário tuned e hardware não confirmados |
| M0 | DET-018 P4 | Cinco boots com logs distintos e descarte do mais antigo no sexto | Código e regressão CI aprovados; console pendente |
| M0 | DET-019 P4 | Isolar workarounds de outros títulos; listar imports não resolvidos | Denylist automática removida. Patch de sombras herdado exige BB_SHADOW_FIX=1. Restam imports, outros workarounds e console |
| M0 | DET-020 P4 | Documentação coerente com o mixer e com a validação real | Descrição de áudio corrigida; validação sonora pendente |
| M1 | DET-002 P0 | Telemetria por segundo de memória UWP, FPS, p95/p99, pipelines e staging; 3 boots e rota Chapter 1 por 15 min, frio/quente | Aberto; verificar host existente antes de implementar |
| M1 | DET-015 P3 | Afinidade ciente da topologia, log do retorno ou falha no S/X | Aberto |
| M1/M3 | DET-009 P2 | Medir waveLaneCountMin/Max, Shader Model e validar wave64 no GPU; definir política | Parcial. Cache v74 (consolidação), regressões de IR e storage no lavapipe. Dozen e GPU do Series S pendentes |
| M2 | DET-003 P1 | Investigar c0000374; ≥50 boots sem falha ou causa raiz corrigida e documentada | Hipótese herdada de GoW, não comprovada no Detroit |
| M2 | DET-004 P1 | Não fechar após save normal; 10 saves seguidos, jogo continua | Código corrigido, regressão CI aprovada; console pendente |
| M2 | DET-005 P1 | Save → fechar → reabrir → continuar; matar durante escrita; suspend/resume; exportação e reinstalação documentadas | Correção de criação vazia e truncamento transacional em branch de runtime; regressões CPU aprovadas; ciclo de vida e console pendentes |
| M2 | DET-006 P1 | Audio3d SDL3: música, voz e efeitos audíveis, log SDL stereo, sincronização | Mixer estéreo implementado; hardware pendente |
| M3 | DET-008 P2 | Diferencial PC, ≥10 cenas, classificar divergências em recompilador/Dozen/hardware | Aberto |
| M3 | DET-007 P2 | Overrides específicos do Detroit apenas com defeito reproduzível e captura antes/depois | Condicional a DET-008; hash diferente não é objetivo isolado |
| M3 | DET-010 P2 | Readbacks 1 vs 2 em ≥5 cenas, sem diferenças visíveis (partículas, cabelo, cubemaps) | Aberto |
| M4 | DET-011 P2 | Todos os tipos de QTE e rumble exercitados, mapeamento Xbox documentado | Toque/IMU/rumble testados em simulação; campanha pendente |
| M4 | DET-012 P2 | Identificar API das cinemáticas por imports/execução; sem tela preta, erro A/V <80 ms | Aberto |
| M4 | DET-016 P3 | Reduzir tempo de decodificação H.264 1080p sem artefatos/reordenação | Depende de DET-012 e profiling |
| M5 | DET-013 P3 | Perfil de resolução Series S com p95 ≤33,3 ms em 5 cenas-alvo | Aberto |
| M5 | DET-014 P3 | Cache frio/morno/quente em três passagens, reduzir hitches de compilação | Cache e invalidação implementados; métricas pendentes |
| M6 | DET-017 P3 | 2h contínuas sem crash, crescimento monotônico de memória ou falhas de alocação | Aberto |
| M6 | Final | Todos os capítulos até os créditos, com checkpoints e seleção de capítulo | Não validado |

## Evidências já versionadas

- Audio3d: ec21f855; PCM estéreo, não áudio espacial validado.
- Divergência, wave64/LDS: 3ef3ed7, 06c47b3, 053a18a, c4778e0, 489dfc7. Cache v69 à época. Testes de IR simulados em CPU.
- DET-004: [bcc3dc76](https://github.com/uaibrain-lab/XStation-UWPtest/commit/bcc3dc76bd1fbf0ef54c35d81a50d7ac843c847d), [CI 49383768711](https://github.com/uaibrain-lab/XStation-UWPtest/actions/runs/49383768711).
- DET-018: [00a1291](https://github.com/uaibrain-lab/XStation-UWPtest/commit/00a12912d271e615bc626fb8538fb8b050dbf967), [CI 49384539972](https://github.com/uaibrain-lab/XStation-UWPtest/actions/runs/49384539972).
- DET-019: nesta revisão, remove-se a atribuição automática de BB_NO_CREATE_CS=3eac35c9 somente no entry CUSA08344, preservando override manual; regressão de isolamento adicionada ao CI existente.
- Baseline histórico: [COMPATIBILITY.md](COMPATIBILITY.md) e [BUILD-VALIDATION.json](BUILD-VALIDATION.json). Não equivalem à main atual no console.

- DET-009: análise de produtores de máscaras InverseBallot sem truncamento após 64 instruções; regressão C++ com máscaras nativas, largas, mistas, grafos profundos e Phi cíclico. Validação GPU pendente.

- DET-009: conversões aritméticas de máscara Wave64 não reservam LDS desnecessária; oito casos focais de orçamento e alinhamento. Worklists que realmente comunicam via LDS continuam sujeitos ao limite. GPU pendente.

- DET-009: FindUniformBlocks não volta a permitir coletivas LDS após retorno potencialmente parcial; sete cenários de fluxo de controle testados com ASL simulado. Conservador para retornos em loops. GPU pendente.

- DET-009: guarda de retornos parciais no passe LDS, inclusive merges e iterações anteriores do loop; oito casos ASL simulados. Conservador: possíveis dependências de memória após saída parcial exigem validação GPU.

- DET-009: ReadLane residual emite OpGroupNonUniformShuffle e declara a capacidade correspondente, evitando a restrição de índice de Broadcast. Teste C++ do emissor e coleta de capacidades aprovado; validação GPU e semântica entre waves pendentes.

- DET-009: rastreamento de máscaras InverseBallot por operações bitwise de 32 bits e selects U32/U64 sem confundir o seletor com o valor. Oito casos focais C++ aprovados localmente; GPU pendente.

- DET-009: filtrar operações dependentes de LDS antes da análise de máscaras quando não houver espaço para scratch. Preserva as conversões aritméticas restantes, e ballots rejeitados são classificados como nativos. 11 cenários C++ locais; validação GPU pendente.

- DET-009: Memtime tratado conservadoramente como divergente, pois o backend pode ler relógio por subgrupo; nove assertivas locais em grafo SSA simulado, incluindo Phi de operandos iguais e dependências cíclicas. No fallback de relógio constante a guarda é conservadora. GPU pendente.

- DET-009: atomics LDS tratados como leitura e escrita no passe de barreiras; sincronização antes e depois de acessos conflitantes em blocos elegíveis. 11 casos C++ locais, GDS excluída; impacto GPU pendente.

- DET-009: barreiras de controle LDS existentes encerram a janela de dependências, evitando novas barreiras redundantes; barreiras exclusivamente de memória não substituem o rendezvous. 19 casos C++ locais (11 anteriores e 8 novos), código anterior falha e corrigido passa; impacto GPU pendente.

- DET-009: fallback U16 LDS usa leitura atômica e atualização mascarada AND/OR, preservando metades independentes do mesmo dword. 18 entrelaçamentos de escrita e 3 de leitura simulados em CPU; código anterior perde dados. Não fornece transação única para escritas concorrentes na mesma metade (race do convidado); validação no Series S pendente.

### Alterações consolidadas após DET-010

- DET-009 — Storage U8/U16 usa palavras U32 e atualização atômica mascarada quando falta suporte nativo. A conversão de LDS para storage preserva o índice por largura, a base por workgroup, as barreiras e os operandos de 64 bits. O renderer verifica o tamanho e o mapeamento antes de usar a reserva.
- DET-009 — Novas traduções DS incluem bytes, extensão de sinal e operações atômicas. Sem atomic64, apenas reduções LDS compatíveis e sem retorno observado usam duas metades de 32 bits. Uma operação incompatível ou um módulo rejeitado pode fazer o renderer omitir um draw ou dispatch, com possível perda visual. Falhas de compilação não entram no cache.
- Validação local — 26 testes Python e regressão C++ do tradutor e da IR passaram. O spirv-val aceitou 14 módulos sintéticos para Vulkan 1.2. Em 224 execuções no lavapipe, os bytes lidos coincidiram com a referência. A integração preserva a correção de índices de ae939760 e o teste independente, adaptado à nova função. Cache v74. Faltam CI desta revisão consolidada, build UWP e validação de Dozen/DXIL no Xbox.

## Execução paralela — handoff arquitetural (2026-12-15)

Base comum: `15a9b07c0ac02fa0451af4c69fdda216717898d6`. A divisão evita duplicar trabalho entre Claude e ChatGPT. A branch de runtime é candidata; não representa integração na main nem aceite no Series S. O roadmap arquitetural complementa, não substitui, os marcos DET existentes.

| Lote do handoff | Responsável / estado da frente | Critério restante |
|---|---|---|
| 0 — erros, omissões, captura | Claude: branches gráficas; main já rejeita traduções explicitamente inválidas e remove lista padrão herdada de skips | Captura reproduzível, contabilidade completa, falhas recuperáveis comprovadas |
| 1 — sonda de capacidades | Claude (gráficos); aceite bloqueado até Series S | SM, OPTIONS9/11, wave size, microtestes reais |
| 2 — atomics GCN | Claude: `detroit/buffer-atomic-x2` e ramos descendentes | Testes diferenciais para semântica e retornos; console |
| 3 — Dozen/DXIL | Claude: `detroit/dozen-int64-atomics`; não promover por mera existência de commits | DXIL offline válido, capacidades reais e execução sob disputa |
| 4 — LDS64 | Claude; condicional à sonda | Semântica exata, sem spinlock ou aproximação |
| 5 — spill LDS | Claude | Grid hoje omitido executado com resultado idêntico |
| 6 — diferencial gráfico | Claude: regressões GCN e infraestrutura de DXIL em desenvolvimento | Evidência por backend, não apenas build |
| 7 — desempenho/mídia | Claude: GPU; ChatGPT: identificação de mídia via imports e evidência funcional, sem tuning especulativo | DET-012 primeiro; ganho só com medidas comparáveis no console |
| 8 — imports, saves, serviços | ChatGPT: `detroit/runtime-compatibility`; candidato DET-005 já testado em CPU | Relatório de imports do dump autorizado, estabilidade de save e ciclo de vida; console |

### Frente independente de runtime (ChatGPT)

Branch exclusiva: [detroit/runtime-compatibility](https://github.com/uaibrain-lab/XStation-UWPtest/tree/detroit/runtime-compatibility). Não alterar `graphics/mesa`, `gpu/shadps4`, workflows gráficos, branches do Claude, main, outros títulos ou assets proprietários. Antes de cada alteração, comparar arquivos com os ramos ativos do Claude; se houver sobreposição, mudar de tarefa ou coordenar explicitamente. Não fazer merge/rebase automático na main. [PR #1](https://github.com/uaibrain-lab/XStation-UWPtest/pull/1) em rascunho para coordenação, sem auto-merge. Manter commits pequenos com testes de regressão focais; evitar builds UWP completos até marcos reais.

| Ordem | Trabalho | Aceite / evidência |
|---|---|---|
| R1 (DET-005) | Corrigir perda de criação vazia e truncamento de arquivos de save em abertura transacional | **CPU aprovado:** `test_detroit_save_open.py` falhou antes (arquivo novo ausente) e passou depois. Commit [35621dcd](https://github.com/uaibrain-lab/XStation-UWPtest/commit/35621dcd40d080f51eb898b442e7edb4ef16f39a). Criação vazia exclusiva; truncamento efetivo no fechamento; atualização sem escrita não substitui arquivo; EEXIST/ENOENT; processo interrompido preserva checkpoint e remount limpa temporário. `test_detroit_savedata.py` e `test_detroit_save_metadata.py` também passaram localmente. CI focal aprovado: [49636815826](https://github.com/uaibrain-lab/XStation-UWPtest/actions/runs/49636815826) (3 testes). Windows/UWP e console pendentes. Escopo: aberturas de save graváveis. |
| R2 (DET-005) | Corrigir estado de término/reinicialização e descarte seguro de mounts/sessões; validar metadados, modos e falhas de E/S | **R2a CPU/CI aprovado:** `sceSaveDataTerminate` retorna BUSY com mounts ativos, estado preservado, encerramento válido invalida sessão de memória sem alterar o save persistido. Teste do código real: montagem, reinicialização, exaustão de mounts e concorrência. **R2b CPU/CI aprovado:** modo RDONLY chega ao VFS, operações de escrita e ícone rejeitadas, leitura e remount RW preservados; falhas de sync/rename injetadas sem perder checkpoint. [9f0c3f0](https://github.com/uaibrain-lab/XStation-UWPtest/commit/9f0c3f0a83b2ef5fc769b9ee8f35192aad165e1b), [49708472446](https://github.com/uaibrain-lab/XStation-UWPtest/actions/runs/49708472446) (6 testes). **R2c CPU/CI aprovado:** unmount retorna BUSY enquanto existem descritores ou operações de caminho/close em voo; referências por geração, retry seguro e recuperação de erro. [dc868dc](https://github.com/uaibrain-lab/XStation-UWPtest/commit/dc868dc490cff1c345431c163409686d979c9cd3), [49717642480](https://github.com/uaibrain-lab/XStation-UWPtest/actions/runs/49717642480) (7 testes). Pendentes concorrência close/uso simultâneo do mesmo descritor, falhas de close/flush ainda não cobertas, integridade multi-arquivo, corte de energia e console; sem alterar semântica de SetParam ou flags combinadas de criação. |
| R3 (DET-019) | Gerar `imports-report.json` no fluxo de link/carregamento, discriminando resolvidos, stubs explícitos e não resolvidos | **CPU/CI aprovado:** [6340259](https://github.com/uaibrain-lab/XStation-UWPtest/commit/6340259135a3bfb893de446b9a3e02b2ed40dee8), [49700307800](https://github.com/uaibrain-lab/XStation-UWPtest/actions/runs/49700307800) (5 testes). Proveniência da relocação aplicada, runtime/nativo/stub explícito/trap; fixture sintética red→green, contagem, escapes, modo estrito, publicação determinística. Classificação de stubs não exaustiva; relatório real depende do dump autorizado e do carregamento. |
| R4 (DET-012/016) | Identificar as APIs de vídeo realmente importadas/chamadas; corrigir contrato de envio/recepção/flush se aplicável | Teste de mídia real ou sintético reproduzível, sem perda por backpressure ou reordenação; sem alegar FPS ou A/V real até medir. |
| R5 (DET-005/006/011) | Corrigir falhas independentes nos serviços PS4, áudio, QTE e ciclo de vida que provas locais identifiquem | Regressão funcional red→green por defeito; hardware para validar som, controle e suspend/resume. |
| R6 | Consolidar após coordenação dos ramos | Revisar conflitos, CI, build e staging em marco apropriado; aceite integral exige campanha no console. |

**Matriz de evidência desta frente**: R1/R2a/R2b/R2c SaveData CPU/host Linux e CI aprovados; R3 relocação e relatório em harness CPU/Linux e CI aprovados. Lavapipe, DXIL offline e WARP não aplicáveis a esses defeitos de runtime; Windows/UWP e Series S pendentes. Não equivale a compatibilidade integral de SaveData, imports ou campanha.

**Placar desta frente**: início 30; R1 +1 = 31. Saldo vigente após reconciliação, R2a, R3, R2b e R2c: **21**; após o bônus de R2b, novo grupo com 1 acerto consecutivo e 0 erros. Ver registro de rodadas abaixo. Rodada sem avanço ou mera auditoria: -3; terceiro erro consecutivo: -10 no lugar da penalidade normal; terceiro acerto consecutivo: +6 no lugar do ponto normal; zerar a sequência oposta a cada resultado; a cada terceiro resultado consecutivo, aplicar o valor especial e reiniciar o contador desse grupo. Registrar commit, teste falhando antes/passando depois e limites; não pontuar novamente evidência antiga nem atualização de documentos. Ao chegar a zero, pausar somente esta automação.


### Registro de rodadas independentes

**2026-12-15, 22:16 BRT — R2a (DET-005), avanço funcional comprovado.** Commit [71ae077](https://github.com/uaibrain-lab/XStation-UWPtest/commit/71ae077dfd258eaa5ebd7d08f8e6395860c828f0) na branch exclusiva; CI focal [49691219800](https://github.com/uaibrain-lab/XStation-UWPtest/actions/runs/49691219800), concluído com sucesso (quatro testes). Antes da edição, HEAD 3c0e28e, comparação com sete branches detroit gráficas: nenhuma sobreposição nos três arquivos funcionais. Claude também atualizou o roadmap em lds-float-minmax; esta rodada altera somente a seção da frente independente, preservando seu trabalho na branch respectiva. Sem merge.

- Defeito: antes, terminar SaveData retornava sucesso com mounts ativos e desativava os serviços necessários para desmontá-los. Nova sessão ainda podia acessar o blob de memória anterior. Agora o término ocupado retorna `0x809F0003` (BUSY), conforme a referência moderna (firmware >= 4.00) do [shadPS4](https://github.com/shadps4-emu/shadPS4/blob/cf3bb346bf9d73471e7bb64a8bcafd52f36c3685/src/core/libraries/save_data/savedata.cpp); [código de erro](https://github.com/shadps4-emu/shadPS4/blob/cf3bb346bf9d73471e7bb64a8bcafd52f36c3685/src/core/libraries/save_data/savedata_error.h). A inicialização/término usam o mesmo mutex das operações; pré-check atômico e rechecagem sob o mutex. Término bem-sucedido invalida exclusivamente o estado local da SaveDataMemory; o reset de sessão é política conservadora deste runtime, não comportamento firmware comprovado.
- Regressão `test_detroit_save_lifecycle.py` compila runtime_savedata.c inteiro e as rotinas de produção de montagem/tradução de runtime_file.c. Antes: falha na asserção de BUSY com dois mounts. Depois: BUSY preserva mounts, desmontagem real, terminação sem mounts, leituras/escritas antigas rejeitadas após reinicialização até novo setup, bytes do checkpoint intactos, exaustão real da tabela de mounts sem slot fantasma, chamada de leitura atrasada deterministicamente rejeitada após término e 64 disputas mount/terminate. Os três testes focais anteriores também passaram localmente e no CI.
- Evidência: CPU/Linux e CI aprovado; DXIL/lavapipe/WARP não aplicáveis a SaveData; Windows/UWP e Series S pendentes. Não prova semântica de firmware integral, atomicidade de operações multipartes, unmount com descritores em uso nem suspend/resume do console. Não foram usados jogos/ficheiros proprietários.
- Próximo: R3 relatório de imports com fixture sintética e categorias verificáveis; manter R2b (read-only, handles de arquivos vivos no unmount, falhas durante gravação de múltiplos componentes) no backlog independente.

**2026-12-15 23:18 BRT — R3 (DET-019), avanço funcional comprovado.** Commit [6340259](https://github.com/uaibrain-lab/XStation-UWPtest/commit/6340259135a3bfb893de446b9a3e02b2ed40dee8); CI focal [49700307800](https://github.com/uaibrain-lab/XStation-UWPtest/actions/runs/49700307800), concluído com sucesso (cinco testes). HEAD anterior `9cb0d60733d0541e81d8b365293b2ca929007f15`; comparação com as sete branches detroit gráficas ativas: nenhuma sobreposição nos arquivos funcionais. O roadmap próprio do Claude em lds-float-minmax não foi alterado. PR #1 permanece rascunho. Sem merge ou release.

- Defeito: o carregador aplicava relocações e só escrevia texto sobre imports não ligados, podendo confundir endereço resolvido com API funcional. A função de produção `apply_import_relocations` agora grava `imports-report.json` antes da entrada guest (após inicialização gráfica, salvo CPU-only), sem modificar a prioridade de resolução. Destino: diretório `--user` (padrão `user` com app0; diretório atual sem app0). Registra índice, NID escopado, símbolo, tipo function/data, status `resolved_runtime`, `resolved_native`, `explicit_stub` e `unresolved`, número de relocações, contagens por categoria e imports declarados sem referência. Stubs anotados pelo endereço efetivamente selecionado (Detroit e serviços offline selecionados). Escrita temporária/substituição; falha de publicação avisa e preserva relatório anterior, se houver. O relatório não contém ponteiros.
- Reprodução: `test_detroit_import_report.py` compila a função de relocação do carregador, o escritor JSON e as funções/classificadores de stub de produção com resolvedor de fixture. Antes (HEAD anterior, loop real): falha `AssertionError: loader did not publish imports-report.json`. Depois: todos os asserts aprovados sobre endereços realmente escritos, prioridade runtime sobre nativo, nativo real simulado, dois stubs explícitos, traps de função/dados, NID repetido, tipos mistos, modo estrito, escapes JSON, determinismo e falha de publicação. Quatro regressões SaveData também aprovadas no CPU local e os cinco passos de teste da CI focal aprovados.
- Limites: o resolvedor e as relocações de entrada da fixture são sintéticos; as anotações de stubs não são exaustivas. Um endereço resolvido não comprova funcionamento da API. Sem dump/boot autorizado nem relatório real de CUSA08344; sem build UWP nem log de Series S. DXIL, lavapipe e WARP não aplicáveis ao relatório. Se a inicialização falhar antes da relocação, não haverá relatório novo; verificar log/validade do arquivo antes de interpretar. Sem dados/DRM proprietários.
- Próximo: R2b modos read-only, descritores vivos no unmount ou outra falha de E/S verificável; R4 somente após identificar APIs do título pelo relatório real/artefato autorizado (DET-012), não deduzir vídeo importado de nomes da fixture. R5 serviços independentes se R2b bloqueado; aguardar evidência no console para aceite.

**2026-12-16 00:16 BRT — R2b (DET-005), avanço funcional comprovado.** Commit [9f0c3f0](https://github.com/uaibrain-lab/XStation-UWPtest/commit/9f0c3f0a83b2ef5fc769b9ee8f35192aad165e1b); CI focal [49708472446](https://github.com/uaibrain-lab/XStation-UWPtest/actions/runs/49708472446), concluído com sucesso (seis testes). HEAD anterior `e4a1521ea6bd45e5e8ea70f15f6171bd30b926fe`; comparadas as sete branches gráficas a partir da base comum, nenhuma sobreposição nos arquivos alterados, e HEADs gráficos inalterados antes do push. Histórico: R2a e R3 completos, nenhuma outra rodada em andamento além desta. PR #1 permanece rascunho; sem merge, sem release.

- Defeito: `sceSaveDataMount/Mount2` aceitavam RDONLY, mas só imprimiam “read-only”; o VFS abria cópia gravável, permitindo escrita, truncamento, remoção/renomeação e alteração de ícone. Agora a política é armazenada por mount, passada pelos dois ABIs de SaveData, aplicada na tradução de caminho sob o mesmo mutex de seleção. Open (incluindo create/trunc/append), mkdir/rmdir/unlink, rename nos dois lados, truncate, access W_OK e chmod retornam EROFS no mount RO; descritores não graváveis rejeitam escrita/pwrite/ftruncate com EBADF. `sceSaveDataSaveIcon` retorna BAD_MOUNTED (0x809F000D), conforme [referência shadPS4](https://github.com/shadps4-emu/shadPS4/blob/cf3bb346bf9d73471e7bb64a8bcafd52f36c3685/src/core/libraries/save_data/savedata.cpp) e [códigos](https://github.com/shadps4-emu/shadPS4/blob/cf3bb346bf9d73471e7bb64a8bcafd52f36c3685/src/core/libraries/save_data/savedata_error.h). Política de recuperação deste runtime: inspeção RO não remove temporários órfãos; próxima montagem RW permite cleanup normal. Outras montagens continuam graváveis.
- Reprodução `test_detroit_save_readonly.py`: compila `runtime_file.c` e `runtime_savedata.c` inteiros (stubs apenas para relógio/serviços externos e adaptador de errno; operações reais de disco). Antes no HEAD anterior: assert `runtime_file_open(guest,2,0600)==-EROFS` falhou, processo SIGABRT, exit 1. Depois: leitura de checkpoint, listagem/abertura de diretório, bloqueio de todos os caminhos de mutação listados, retornos Sce/POSIX, ícone intacto, temporário órfão preservado, isolamento de segunda montagem RW, remount no mesmo slot libera gravação e limpa temporário, ABI Mount1 também respeita RO. Falhas injetadas separadamente em fsync/rename de close RW retornam EIO, mantêm checkpoint anterior e não deixam temporário; gravação posterior bem-sucedida troca os bytes. Cinco regressões prévias passaram localmente e os seis passos de teste na CI aprovados.
- Limitações: não resolve descritores/operações ainda vivos durante unmount, semântica de flags combinadas de criação ou atomicidade entre vários arquivos. SetParam não alterado (a referência permite alteração de parâmetros; política não inferida para firmware real). Não foi demonstrada proteção contra caminhos host usados diretamente fora das APIs testadas. CPU/Linux e CI aprovados; DXIL/lavapipe/WARP não aplicáveis. Windows/UWP, dump autorizado, corrida de desmontagem e Series S pendentes. Sem uso de dados/DRM proprietários.
- Próximo: R2c reproduzir descritores de arquivo/diretório e commit em voo que sobrevivem ao unmount; corrigir sem órfãos e sem corrida de remount, com teste de concorrência e falha de close. R4 ainda depende de identificação das APIs efetivas de mídia (DET-012), não especular; R5 alternativa independente.
- Placar: 14 + 6 = 20 (3º acerto do grupo R2a, R3, R2b); zerados contadores de grupo e de erros. Nenhum SHA anterior recontado.

**2026-12-16 01:22 BRT — R2c (DET-005), avanço funcional comprovado.** Commit [dc868dc](https://github.com/uaibrain-lab/XStation-UWPtest/commit/dc868dc490cff1c345431c163409686d979c9cd3); CI focal [49717642480](https://github.com/uaibrain-lab/XStation-UWPtest/actions/runs/49717642480), concluído com sucesso (sete passos de teste). HEAD anterior `1b0af0cb61cdba6c9ee78d9495cc4bba8baa2a3a`; comparadas as sete branches gráficas a partir da base comum sem sobreposição nos arquivos alterados, HEADs gráficos inalterados imediatamente antes do push. Histórico: R2a/R3/R2b completos, nenhuma outra rodada em andamento além desta. PR #1 continua rascunho; sem merge, sem release.

- Defeito: unmount removia a entrada do VFS e liberava o slot com arquivos/diretórios ainda abertos. Também havia janelas entre tradução e open/rename/truncate e entre retirada do descritor e substituição final do checkpoint no close. Assim era possível remontar ou apagar o diretório enquanto uma gravação anterior ainda estava em curso. Correção: adquirir referência da geração do mount sob o mesmo mutex que traduz e verifica permissão; transferir ao descritor na abertura e liberar só após fechar/sincronizar/renomear/limpar. Operações por caminho (stat/chmod, access, mkdir/rmdir/unlink, truncate, os dois lados de rename) mantêm referências até o retorno do host. A referência usa ID, não índice que muda na compactação da tabela, e o VFS não mantém mutex global durante as operações host. Erros de open/rename/truncate/close liberam as referências. Unmount ocupado retorna EBUSY ao SaveData, convertido em `0x809F0003` (BUSY), preserva slot e não dispara callback de save concluído. Política conservadora deste runtime, não semântica de firmware validada.
- Reprodução `test_detroit_save_unmount.py`: compila `runtime_file.c` e `runtime_savedata.c` inteiros com stubs de serviços externos/relógio e wrappers de open/rename/truncate para bloquear deterministicamente operações reais e injetar EIO. Antes: assert `save_umount(point)==ERR_BUSY` falhou com um descritor aberto (SIGABRT; Python exit 1). Depois: BUSY com arquivo e diretório abertos, bloqueio de substituição direta do mount ocupado, callback não disparado, slot protegido de delete/terminate/remount; compactação da tabela com referência viva em outro slot; BUSY antes de open host concluir; BUSY nos dois mounts durante rename; erro de destino e falhas de rename/truncate sem vazamento de referência; BUSY durante a publicação de close com sucesso e EIO injetado, mantendo bytes anteriores na falha e publicando bytes novos no sucesso, unmount e remount após conclusão. Seis regressões anteriores passaram localmente e sete passos de teste focal aprovados na CI.
- Limites: não resolve concorrência de uso e fechamento do mesmo descritor por threads diferentes, APIs que manipulam host path direto sem VFS, falhas de close/dir-fsync não cobertas ou atomicidade multi-arquivo. Teste de Linux em disco temporário sintético, não usa dump/DRM. DXIL/lavapipe/WARP não aplicáveis, Windows/UWP e Xbox Series S pendentes; sem alegações sobre campanha, desempenho ou compatibilidade de firmware.
- Próximo: R2d reproduzir falha de writeback/close ou corrida de close com operação usando o mesmo descritor, se corrigível sem hardware. Se bloqueado ou já coberto, R5 serviços/áudio/QTE com defeito local verificável. R4 exige identificação real DET-012 via relatório/documentação autorizada, não deduzir da fixture. 
- Placar: 20 + 1 = 21; novo grupo com 1 acerto consecutivo, 0 erros; nenhum SHA antigo recontado.

#### Reconciliação do placar

O HEAD não se alterou de 3c0e28e até a rodada R2a. O histórico desta tarefa retornou quatro rodadas anteriores como `no_update` sem resultado ou novo commit; não há evidência de correção funcional nessas rodadas. Pela regra de rodada sem entrega, contabilizadas uma única vez abaixo (não se presume a causa da ausência).

| Data e hora BRT | Resultado | Saldo anterior | Delta | Saldo após | Sequência após (acertos/erros) |
|---|---|---:|---:|---:|---|
| 2026-12-15 18:14 | Sem entrega registrada | 31 | -3 | 28 | 0/1 |
| 2026-12-15 19:12 | Sem entrega registrada | 28 | -3 | 25 | 0/2 |
| 2026-12-15 20:18 | Sem entrega registrada (3º erro) | 25 | -10 | 15 | 0/0 |
| 2026-12-15 21:17 | Sem entrega registrada | 15 | -3 | 12 | 0/1 |
| 2026-12-15 22:16 | R2a: 71ae077; regressão red→green, 4 testes CI | 12 | +1 | **13** | 1/0 |
| 2026-12-15 23:18 | R3: 6340259; regressão red→green, 5 testes CI | 13 | +1 | **14** | 2/0 |
| 2026-12-16 00:16 | R2b: 9f0c3f0; regressão red→green, 6 testes CI (3º acerto) | 14 | +6 | **20** | 0/0 |
| 2026-12-16 01:22 | R2c: dc868dc; regressão red→green, 7 testes CI | 20 | +1 | **21** | 1/0 |

**Saldo vigente: 21 pontos; 1 acerto consecutivo, 0 erros no novo grupo.** R1 não recontado; registro e CI do mesmo SHA não recebem pontos adicionais.

## Matriz de validação e coleta

Em cada teste registrar modelo S/X, CUSA08344 v1.00, commit, hashes de runtime/Dozen/pacote, cache frio/quente, resolução interna/saída, duração/rota, FPS médio, p95/p99, pico e limite de memória, falhas e logs. Medir sem depurador quando relevante para limites de memória. QTEs: botão simples/segurado, mashing, analógico direcional/circular, swipe, inclinação, sacudida, diálogo cronometrado e combinações. Testar save interrompido com cópia de segurança, recuperação, suspend/resume e reinstalação. Sem apagar saves reais. Repetir cenas dinâmicas e medir hitches em 3 passagens.

## Próxima execução

Na frente independente, priorizar R2d (integridade de writeback/close e concorrência do mesmo descritor se reproduzível) e falhas verificáveis dos serviços (R5) sem esperar a conclusão do Claude; para R4, identificar antes as APIs efetivamente importadas/chamadas (DET-012) via relatório real ou evidência autorizada. Cada rodada deve implementar e testar uma correção concreta. Na frente gráfica, manter os critérios abaixo sob responsabilidade do Claude.

Em The Hostage, identificar rejeições de shaders em `vk_pipeline_cache.cpp` (`TranslateModule`) e verificar se exigem atomic64 com retorno observado ou compare-and-swap. Para cada falha, reproduzir a sequência mínima no tradutor e comparar memória e valores retornados com a referência. Exigir zero draws ou dispatches omitidos por essas rejeições na rota fria e quente.

DET-002: verificar a instrumentação existente em source/game_app.cpp e renderer; acrescentar somente o que falta para memória UWP e associação com frametime. DET-015 e DET-019 (imports e demais workarounds) podem avançar enquanto hardware não estiver acessível. Usar testes focais e reservar builds completos para baseline e marcos reais. Ao não restar trabalho útil sem hardware/dump, registrar uma ação concreta para retomada e pausar. Sem prometer prazos ou publicar release. Após Detroit aprovado, seguir a fila sequencial The Last of Us Remastered → God of War (2018), em branches isoladas e apps independentes; nenhuma migração antes do aceite.

