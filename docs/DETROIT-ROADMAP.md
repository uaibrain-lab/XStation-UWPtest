# Roadmap — Detroit: Become Human no Xbox Series S

Atualizado em 2026-12-14. Escopo: PS4 CUSA08344 v1.00, aplicativo UWP independente em Developer Mode, usando dump próprio autorizado. Não é um port do executável de PC. Cadeia: GCN → shadPS4 → SPIR-V → Mesa Dozen/NIR → DXIL → D3D12. Não alterar Arara ou os outros títulos nesta fase.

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
| M2 | DET-005 P1 | Save → fechar → reabrir → continuar; matar durante escrita; suspend/resume; exportação e reinstalação documentadas | Transações e metadados testados em CPU; ciclo de vida pendente |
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

### Lotes da auditoria (2026-12-15, branches `detroit/*` empilhadas, sem console)

Níveis de evidência: **CPU** = tradutor/IR de produção executado em harness; **DXIL** = `spirv2dxil` do overlay + validador `dxv` da Microsoft; **build** = runtime Windows (CLANG64) do CI. Nada abaixo foi executado no Series S.

- Atomics de buffer 64 bits (`ADD/SUB/AND/OR/XOR/CMPSWAP_X2`, retorno GLC, `BUFFER_ATOMIC_SUB`): CPU (22 casos; código anterior rejeita), build.
- Dozen int64 em buffer (somente overlay CUSA08344): DXIL (SM 6.6 aceito pelo dxv; i32 inalterado; SM 6.5 recusa sem abortar), build do driver. O job DXIL encontrou e corrigiu dois defeitos próprios: versão do validador limitando o shader model e falta de `UsedByAtomic64` na PSV0. Recurso exposto só se SM 6.6 + Int64 + `AtomicInt64OnDescriptorHeapResource` + validador ≥ 1.6; caps medidas vão para o log (`dzn: caps ...`). Pendente: leitura dessa linha no Series S.
- Trabalho de GPU descartado: contado na origem (shader rejeitado, pipeline não criado), resumo no log, `BB_STRICT=1` opcional, HUD/log do host via export opcional `xstation_skipped_work` (CSV compartilhado inalterado). CPU, build (export verificado no PE).
- Backports do upstream shadPS4 (1527741), com autoria preservada: 6 opcodes (`S_BFM_B64`, `S_GETREG_B32` com rejeição recuperável, `S_SLEEP`, `BUFFER_WBINVL1[_SC]`, `IMAGE_SAMPLE_D_CL`, `IMAGE_GATHER4_C_L`; CPU, build) e 24 correções de recompilador/`video_core` (build). Seis aplicadas com fuzz foram revertidas por contexto errado ou dependência ausente; ficam fora até haver caso reproduzido.
- `DS_MIN/MAX[_RTN]_F32` por pares de atomics inteiros (D3D12 não tem min/max float atômico): CPU (12 000 intercalações de até 64 lanes, ±0/inf/denormais; mutação detectada). NaN não modelado.
- Correção de build da main: ordem de include em `shared_memory_barrier_pass.cpp` (main quebrada no Windows antes desta série).
- Revisão: o risco apontado na auditoria para `LowerUnobservedReductions` não se confirmou; passe não alterado. `DS_INC_U32` ignora o limite DATA (pré-existente, só diverge com DATA ≠ 0xFFFFFFFF).
- Cache v80.

## Matriz de validação e coleta

Em cada teste registrar modelo S/X, CUSA08344 v1.00, commit, hashes de runtime/Dozen/pacote, cache frio/quente, resolução interna/saída, duração/rota, FPS médio, p95/p99, pico e limite de memória, falhas e logs. Medir sem depurador quando relevante para limites de memória. QTEs: botão simples/segurado, mashing, analógico direcional/circular, swipe, inclinação, sacudida, diálogo cronometrado e combinações. Testar save interrompido com cópia de segurança, recuperação, suspend/resume e reinstalação. Sem apagar saves reais. Repetir cenas dinâmicas e medir hitches em 3 passagens.

## Próxima execução

Em The Hostage, identificar rejeições de shaders em `vk_pipeline_cache.cpp` (`TranslateModule`) e verificar se exigem atomic64 com retorno observado ou compare-and-swap. Para cada falha, reproduzir a sequência mínima no tradutor e comparar memória e valores retornados com a referência. Exigir zero draws ou dispatches omitidos por essas rejeições na rota fria e quente.

DET-002: verificar a instrumentação existente em source/game_app.cpp e renderer; acrescentar somente o que falta para memória UWP e associação com frametime. DET-015 e DET-019 (imports e demais workarounds) podem avançar enquanto hardware não estiver acessível. Usar testes focais e reservar builds completos para baseline e marcos reais. Ao não restar trabalho útil sem hardware/dump, registrar uma ação concreta para retomada e pausar. Sem prometer prazos ou publicar release. Após Detroit aprovado, seguir a fila sequencial The Last of Us Remastered → God of War (2018), em branches isoladas e apps independentes; nenhuma migração antes do aceite.
