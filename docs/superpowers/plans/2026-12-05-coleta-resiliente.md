# Coleta resiliente a bloqueio de runners Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fazer a coleta mensal sobreviver ao bloqueio intermitente que `repositorio.dados.gov.br` aplica a runners Azure, tornar a causa de cada falha visível no log e avisar por issue quando todas as tentativas falharem.

**Architecture:** Três camadas independentes. (1) Dentro do processo, `_request` passa a esperar minutos entre tentativas em erros transitórios. (2) O CLI classifica cada falha num vocabulário fixo (`timeout`, `refused`, …) e grava os desfechos por fonte em `$GITHUB_OUTPUT`. (3) Um novo job `followup` no `pages.yml` lê esses desfechos: se alguma fonte falhou e ainda há tentativas, redispara o workflow (novo runner, novo IP, possivelmente AWS); na última tentativa, abre ou atualiza uma issue; em sucesso completo, fecha a issue aberta.

**Tech Stack:** Python 3.13 stdlib (`unittest`, `urllib`), GitHub Actions (workflows em JSON), `gh` CLI.

**Spec:** Diagnóstico desta sessão (PRs [#46](https://github.com/tiagoguerreirodev/monitorar-vacancias-perito-pf/pull/46) e [#47](https://github.com/tiagoguerreirodev/monitorar-vacancias-perito-pf/pull/47), fechados) e as decisões do responsável listadas em Global Constraints.

## Causa raiz (evidência)

- Falhas nacionais de 28/11, 04/12 e 05/12 ocorreram todas em runners **Azure** (AS8075). As execuções em AWS sempre funcionaram.
- Num diagnóstico com 8 jobs: **2 de 4 jobs Azure** receberam `ConnectionRefusedError` ou `TimeoutError` no índice do arquivo, minutos depois de sondas bem-sucedidas no mesmo runner. **0 de 4 jobs AWS** falharam.
- Código, dados, Python pinado, TLS e a fonte oficial estão corretos. O log não mostrava a causa porque `_source_diagnostic` usa um vocabulário fixo sem o tipo de erro.
- O retry atual (3 tentativas, espera de 0,1 s e 0,2 s) não sobrevive a um bloqueio TCP. O cron roda uma única vez por mês e não há repescagem.

## Global Constraints

- O cron permanece `{"cron": "0 9 28 * *", "timezone": "America/Sao_Paulo"}`, sem nenhum horário extra (decisão do responsável).
- Estratégia escolhida: backoff maior dentro do processo e reexecução em novo runner. Sem runner self-hosted e sem proxy.
- Alerta escolhido: issue automática. O site continua sendo publicado com dado parcial.
- Julho/2025 entra no histórico normalmente. Nenhuma mudança de código é necessária para isso: o teste `test_authentic_national_backfill_matches_all_fifteen_months_and_keeps_july_gap` usa fixtures e continua válido.
- O log do operador nunca interpola texto não confiável (exceções, URLs, corpo de resposta). O tipo de falha sai de um conjunto fechado, e o código HTTP só como inteiro.
- Os steps do `pages.yml` continuam sem `if` e sem `continue-on-error` (invariante de `tests/test_workflows.py`). Condicionais ficam no nível de job.
- Erros de validação ou formato (ODS inválido, conflito de recurso, HTTP 4xx exceto 429) continuam sem retry.

## Decisões tomadas pelo autor do plano — confirmar na revisão

1. Backoff: **4 tentativas** com esperas de **15 s, 60 s e 120 s**. O pior caso é cerca de 3,3 min por requisição bloqueada, dentro do `timeout-minutes: 30`.
2. Reexecução: no máximo **3 execuções** por ciclo (a original e mais duas redisparadas).
3. Issue: título fixo `Coleta automática falhou`, label `needs-triage`. Uma única issue aberta por vez: novas falhas viram comentários.
4. A issue é **fechada automaticamente**, com comentário, na primeira execução com `publication=complete`.
5. Reexecução também quando **só a UF** falhar, porque o alerta cobre as duas fontes.

## Review Focus

- **Bloqueio que persiste nas 3 execuções:** deve abrir a issue uma vez e não redisparar uma 4ª vez. Coberto na Task 3 (`test_followup_stops_after_third_attempt_and_reports`).
- **Refresh que falha por motivo não ligado à fonte** (push rejeitado, teste quebrado): `needs.refresh.result != 'success'` deve redisparar e, na 3ª vez, abrir a issue, nunca entrar em laço. Task 3.
- **Ambas as fontes falham** (o CLI sai com código 1): os desfechos ainda precisam chegar ao `followup`. O CLI grava `$GITHUB_OUTPUT` antes de sair. Task 2 (`test_github_output_written_even_when_all_feeds_fail`).
- **Execução agendada sem `inputs`:** a tentativa deve valer 1. Task 3 (`test_attempt_defaults_to_one_for_schedule`).
- **Exceção sem causa de rede** (ex.: `ValueError` de formato): a classificação deve ser `invalid`, nunca vazia. Task 1.

---

### Task 1: Backoff longo e classificação de falha

**Files:**
- Modify: `perito_dashboard/_refresh.py:51-68` (`_source_diagnostic`), `perito_dashboard/_refresh.py:90-101` (`_request`)
- Test: `tests/test_history.py:270-310`, `tests/test_command.py:72`

**Interfaces:**
- Produces: `RETRY_DELAYS: tuple[int, ...] = (15, 60, 120)` (módulo `_refresh`). O número de tentativas é `len(RETRY_DELAYS) + 1`.
- Produces: `_failure_kind(exc: BaseException) -> str`, que percorre `__cause__`/`__context__` e devolve um destes valores: `http_<código>`, `timeout`, `refused`, `reset`, `dns`, `tls`, `network`, `invalid`.
- Produces: diagnóstico nacional no formato `national: source_unavailable_or_invalid (kind=<kind>); check official archive availability and ODS format; failed feed data/check unchanged (unavailable on first absence)`.

- [ ] **Step 1: Atualizar os testes de retry para o novo contrato.** Em `test_transient_network_failures_recover_through_complete_refresh` e `test_exhausted_retries_permanent_http_and_partial_download_keep_last_good`, envolver os refreshes com `patch('perito_dashboard._refresh.time.sleep') as sleep`. Trocar `"after 3 attempt"` por `"after 4 attempt"` e `[TimeoutError("timed out")] * 3` por `* 4`. Acrescentar, depois do caso exaurido: `self.assertEqual([c.args[0] for c in sleep.call_args_list[-3:]], [15, 60, 120])`. Manter o 404 com `"after 1 attempt.*404"` e sem nenhuma chamada a `sleep`.
- [ ] **Step 2: Adicionar `test_failure_kind_classifies_without_untrusted_text`** em `tests/test_history.py`, com as asserções:
  - `ValueError` com `__cause__ = URLError(ConnectionRefusedError())` → `"refused"`;
  - `URLError(TimeoutError())` → `"timeout"`;
  - `TimeoutError()` → `"timeout"`;
  - `URLError(socket.gaierror())` → `"dns"`;
  - `URLError(ssl.SSLCertVerificationError())` → `"tls"`;
  - `HTTPError(url, 503, …)` → `"http_503"`;
  - `ConnectionResetError()` → `"reset"`;
  - `ValueError("Invalid spreadsheet …")` → `"invalid"`.
- [ ] **Step 3: Atualizar `tests/test_command.py:72`** para `self.assertIn('national: source_unavailable_or_invalid (kind=timeout); check ', result.stderr)`. Esse subprocesso faz `urlopen` levantar `TimeoutError` e passa a esperar de verdade: definir `PERITO_RETRY_DELAYS=0,0,0` no `env` do subprocesso (ver o Step 5).
- [ ] **Step 4: Rodar e confirmar a falha.** `python3 -m unittest tests.test_history tests.test_command -v` deve terminar em FAIL: "after 4 attempt" não encontrado, `_failure_kind` não definido e o texto `(kind=timeout)` ausente.
- [ ] **Step 5: Implementar.** Em `_request`, usar `for attempt, delay in enumerate((*RETRY_DELAYS, None), 1)`. Os erros transitórios continuam os mesmos (rede, timeout, `IncompleteRead`, HTTP 429/5xx) e `time.sleep(delay)` entre tentativas. `RETRY_DELAYS` pode ser substituída pela variável de ambiente `PERITO_RETRY_DELAYS` (inteiros ≥ 0 separados por vírgula, com exatamente 3 valores; qualquer outro valor levanta `ValueError`), lida uma única vez no import. `_failure_kind` segue a ordem `HTTPError` → `ssl.SSLError` → `socket.gaierror` → `TimeoutError`/`socket.timeout` → `ConnectionRefusedError` → `ConnectionResetError`/`ConnectionAbortedError` → `URLError`/`OSError` (`network`) → `invalid`. `_source_diagnostic('national', exc)` passa a incluir ` (kind=<kind>)`. Para a UF, manter o código atual e acrescentar ` (kind=<kind>)` só quando o kind for de rede.
- [ ] **Step 6: Rodar a suíte inteira.** `python3 -m unittest discover -v` deve terminar em OK. Se outro teste esperava o texto antigo do diagnóstico, ajustar só a string esperada.
- [ ] **Step 7: Commit** com a mensagem `fix(refresh): ride out runner blocking with long backoff and classified diagnostics`.

### Task 2: Desfechos do CLI para o Actions

**Files:**
- Modify: `perito_dashboard/__main__.py`, `perito_dashboard/_refresh.py` (expor os kinds)
- Test: `tests/test_command.py`

**Interfaces:**
- Consumes: `_failure_kind` (Task 1).
- Produces: a flag `--github-output PATH` no CLI. Quando presente, o CLI acrescenta ao arquivo as linhas `national=<updated|unchanged|failed>`, `uf=<updated|unchanged|failed|blocked>`, `publication=<complete|partial|none>`, `national_kind=<kind|>` e `uf_kind=<kind|>`, **também quando sai com código 1** (nesse caso `publication=none`).
- Produces: `refresh_and_build` continua devolvendo o mesmo dict. `_SourceFailure` ganha o atributo `outcomes: dict[str, str]` e o resultado de sucesso ganha a chave `kinds: dict[str, str]`. A chave `kinds` não entra no resumo impresso.

- [ ] **Step 1: Escrever `test_github_output_written_even_when_all_feeds_fail`.** Reaproveitar o programa do teste da linha 60, acrescentando `'--github-output', out` ao `sys.argv`. Asserções: `returncode == 1`, o conteúdo do arquivo contém as linhas `national=failed`, `national_kind=timeout`, `uf=failed` e `publication=none`, e `ARCHIVE_URL` não aparece no arquivo.
- [ ] **Step 2: Escrever `test_github_output_reports_partial_success_kinds`** com `ScriptedArchive` válido e `UnavailableUF`, chamando `main()` com `--github-output`. Esperado: `national=updated`, `uf=failed`, `publication=partial` e `national_kind=`.
- [ ] **Step 3: Rodar e confirmar a falha.** `python3 -m unittest tests.test_command -v` deve falhar com "unrecognized arguments: --github-output".
- [ ] **Step 4: Implementar a flag**, escrevendo o arquivo num bloco `finally` em `main()`.
- [ ] **Step 5: Rodar a suíte inteira** com `python3 -m unittest discover -v`. Esperado: OK.
- [ ] **Step 6: Commit** com a mensagem `feat(cli): export per-feed outcomes and failure kinds to Actions`.

### Task 3: Job `followup` — reexecução em novo runner e issue

**Files:**
- Modify: `.github/workflows/pages.yml`
- Create: `.github/scripts/followup.sh`
- Test: `tests/test_workflows.py`

**Interfaces:**
- Consumes: as linhas de `$GITHUB_OUTPUT` da Task 2, expostas como `jobs.refresh.outputs.{national,uf,publication,national_kind,uf_kind}`.
- Produces: a entrada `workflow_dispatch.inputs.attempt` (`type: number`, `default: 1`, `required: false`) e o job `followup`.

- [ ] **Step 1: Atualizar `test_only_serialized_trusted_monthly_or_manual_runs_build_and_deploy`:**
  - `config["on"]["schedule"]` continua idêntico;
  - `config["on"]["workflow_dispatch"] == {"inputs": {"attempt": {"type": "number", "default": 1, "required": False}}}`;
  - `set(config["jobs"]) == {"refresh", "deploy", "followup"}`;
  - `commands[:3]` com o 3º comando igual a `python3 -m perito_dashboard --data-dir data --site-dir site --github-output "$GITHUB_OUTPUT"`;
  - o step do CLI tem `id == "collect"`;
  - `refresh["outputs"]` inclui `national`, `uf`, `publication`, `national_kind` e `uf_kind`, apontando para `steps.collect.outputs.*`;
  - o laço que proíbe `if` e `continue-on-error` em steps passa a cobrir também o `followup`.
- [ ] **Step 2: Escrever `test_followup_is_always_run_least_privilege_and_bounded`:**
  - `followup["needs"] == ["refresh", "deploy"]`;
  - `followup["if"]` começa com `${{ always() && github.repository == 'tiagoguerreirodev/monitorar-vacancias-perito-pf' && github.ref == 'refs/heads/main'`;
  - `followup["permissions"] == {"contents": "read", "actions": "write", "issues": "write"}`;
  - `followup["runs-on"] == "ubuntu-24.04"`;
  - `timeout-minutes <= 5`;
  - o único step `run` é `bash .github/scripts/followup.sh`;
  - o `env` desse step contém `ATTEMPT: "${{ inputs.attempt || 1 }}"`, `REFRESH_RESULT: "${{ needs.refresh.result }}"`, `PUBLICATION: "${{ needs.refresh.outputs.publication }}"`, `NATIONAL_KIND` e `UF_KIND` (ambos de `needs.refresh.outputs`), `GH_TOKEN: "${{ secrets.GITHUB_TOKEN }}"` e `MAX_ATTEMPTS: "3"`.
- [ ] **Step 3: Escrever os testes executáveis de `followup.sh`**, no padrão dos testes de `persist-data.sh` (`tests/test_workflows.py:209-290`), com um `gh` falso no `PATH` que registra os argumentos num arquivo:
  - `test_attempt_defaults_to_one_for_schedule`: `ATTEMPT=1`, `REFRESH_RESULT=success`, `PUBLICATION=partial` → o `gh` recebe `workflow run pages.yml --ref main -f attempt=2` e nenhum `issue`;
  - `test_followup_redispatches_when_refresh_job_failed`: `REFRESH_RESULT=failure`, `PUBLICATION=` e `ATTEMPT=2` → `-f attempt=3`;
  - `test_followup_stops_after_third_attempt_and_reports`: `ATTEMPT=3`, `PUBLICATION=partial`, `NATIONAL_KIND=refused`, sem issue aberta → nenhum `workflow run`, um `issue create --title "Coleta automática falhou" --label needs-triage`, e o corpo contém `national: refused` e o link `$GITHUB_SERVER_URL/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID`;
  - `test_followup_comments_existing_issue_instead_of_duplicating`: o `gh issue list` falso devolve `12` → `issue comment 12`, sem `create`;
  - `test_followup_closes_issue_after_complete_success`: `REFRESH_RESULT=success`, `PUBLICATION=complete` e a issue `12` aberta → `issue comment 12` seguido de `issue close 12`, sem `workflow run`;
  - `test_followup_rejects_non_numeric_attempt`: `ATTEMPT=x` → código de saída diferente de 0 e nenhuma chamada ao `gh`.
- [ ] **Step 4: Rodar e confirmar a falha.** `python3 -m unittest tests.test_workflows -v` deve terminar em FAIL: job `followup` ausente e script inexistente.
- [ ] **Step 5: Implementar.**
  - **`pages.yml`:** adicionar o input `attempt`, o `id: collect` com `--github-output "$GITHUB_OUTPUT"`, os outputs do `refresh` e o job `followup` (checkout pinado igual ao do `refresh`, com `persist-credentials: false`, e depois o script).
  - **`followup.sh`:** `set -euo pipefail`; validar `ATTEMPT` com `^[1-9][0-9]*$`. A falha é `REFRESH_RESULT != success` ou `PUBLICATION != complete`.
    - Se houve falha e `ATTEMPT < MAX_ATTEMPTS`: `gh workflow run pages.yml --ref main -f attempt=$((ATTEMPT+1))`.
    - Se houve falha na última tentativa: procurar uma issue aberta com `gh issue list --state open --search 'in:title "Coleta automática falhou"' --json number --jq '.[0].number // empty'`, então comentar nela ou criar uma.
    - Se não houve falha e existe issue aberta: comentar e fechar.
    - O corpo usa só os kinds (vocabulário fixo) e o link da execução.
  - **Fato de plataforma a confirmar na revisão:** eventos `workflow_dispatch` disparados com `GITHUB_TOKEN` criam novas execuções (exceção documentada à regra de não-recursão). A concorrência `pages-main` sem cancelamento já serializa as execuções.
- [ ] **Step 6: Rodar a suíte inteira** com `python3 -m unittest discover -v`. Esperado: OK.
- [ ] **Step 7: Atualizar `docs/operations.md`** com uma seção curta "Falha de coleta": o que é `kind`, a reexecução automática (até 3 execuções), a issue `Coleta automática falhou` e o bloqueio intermitente a runners Azure como causa conhecida.
- [ ] **Step 8: Commit** com a mensagem `feat(pages): retry on a fresh runner and report exhausted collection by issue`.

### Task 4: Verificação ao vivo (mantenedor)

- [ ] **Step 1:** Abrir o PR, aguardar o `Validate` verde e fazer o merge (decisão do responsável).
- [ ] **Step 2:** Disparar `Refresh and deploy Pages` manualmente. No log, cada falha deve mostrar `(kind=…)`. Se houver falha, uma nova execução com `attempt=2` deve aparecer sozinha.
- [ ] **Step 3:** Confirmar que `data/history.json` passou a ter `2025-07` e `2026-10` e que o site publicado mostra esses meses.
