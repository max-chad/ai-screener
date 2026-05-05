# Аудит ai-screener для Polymarket

## Executive summary

Система из приложенного ZIP — это не “готовый альфа-движок”, а большой исследовательский контур вокруг одного цикла `run_cycle`, который собирает рынки, строит эвристические сигналы, накладывает валидационные оверлеи, пишет decision journal, ведёт shadow-наблюдения и готовит диагностические отчёты. Точка входа — `src/run_cycle.py`, а реальная торговля в коде предусмотрена только как строго ограниченный `live_canary`, причём по умолчанию отключена. В текущем состоянии основная ценность системы — наблюдение, диагностика и генерация кандидатов, а не доказанная монетизируемая торговля. По коду это видно в `src/run_cycle.py:76-133`, `src/run_cycle.py:2836-3410`, `src/live/polymarket_executor.py:39-64, 176-464`. По артефактам — ещё сильнее: в последнем цикле `ai-screener-observe/artifacts/cycle-1777721833.json` система просмотрела 74 309 рынков, собрала 1 458 usable bundles, сгенерировала 960 кандидатов и не промотнула ни одного: `promoted=0`, `monitored=0`, `rejected=960`. Диагностический отчёт `ai-screener-observe/diagnostics/monetization-report-latest.json` одновременно говорит `live_canary_allowed=false`, `candidate_live_canary_segments=0`, а `action_plan.next_action="continue_observe_only_evidence_collection"`.

Главный вывод: **в текущем виде система не даёт достаточных доказательств, что она умеет стабильно находить и тем более исполнять монетизируемую рыночную альфу на Polymarket**. Самая опасная проблема не в баге Python как таковом, а в том, что слой “доказательства прибыльности” построен на слишком мягкой модели исполнения: shadow-наблюдения создаются как будто вход происходит по `reference_price` без комиссий, без спреда, без проскальзывания и без вероятности неполного исполнения. Это видно прямо в `src/validation/shadow_pnl.py:300-366`, где `simulated_fill_price = reference_price`, `executable_notional = requested_notional`, `fee_notional = 0.0`, `spread_slippage_bps = 0.0`. Следовательно, даже если downstream-отчёты выглядят “разумно”, они пока не подтверждают исполнимую экономику стратегии.

Вторая критическая проблема — **неправильный уровень моделирования данных**. Официальная модель Polymarket устроена так, что базовой торгуемой сущностью является бинарный market с парой CLOB token IDs для `Yes`/`No`; рынки и события следует брать через Gamma API, а orderbook/price/spread — через публичные CLOB read endpoints. Для больших выборок Polymarket рекомендует keyset pagination, а для real-time orderbook — WebSocket market channel, а не массовый polling. В коде же discovery идёт через `GET /markets` и `GET /events` с `offset`, а не через keyset; текущий production-run вообще идёт в `book_only` режиме, где из rich-данных остаётся только книга заявок, без trades и market_info. Это создаёт риск пропусков/дубликатов при широком сканировании и одновременно обедняет фичи настолько, что часть альфа-гипотез становится либо шумом, либо вообще невалидной. citeturn0search8turn1search20turn1search21turn1search0turn1search18

Третья критическая проблема — **несоответствие между “что код называет альфой” и “что реально можно монетизировать”**. В коде зашиты в основном эвристики типа `spread_dislocation_mean_reversion`, `orderbook_imbalance_reversion`, `liquidity_vacuum_dislocation`, `momentum_exhaustion_reversal`, а также structural/semantic monitors. Но собственный последний monetization-report системы не допускает live-canary ни для одного сегмента; лучший сегмент там один — `family:momentum_exhaustion_reversal` — и даже он отмечен не как доказанная стратегия, а как `positive_horizon_watch` с блокерами на уровне lower confidence bound и наблюдательной статистики, без допуска к live. Более того, тот же отчёт прямо рекомендует deprioritize/kill для `orderbook_imbalance_reversion`, `spread_dislocation_mean_reversion` и `liquidity_vacuum_dislocation`. Это очень сильный внутренний сигнал, что текущие главные heuristic-семейства либо шумные, либо переоценены даже собственной диагностикой системы.

Итоговая оценка пригодности:
- **для поиска идей и наблюдения** — да, система уже полезна;
- **для доказательства рыночной альфы** — пока нет;
- **для автоисполнения на реальные деньги** — в текущем виде нет, и включать live без переписывания P0-слоёв было бы опасно.

## Карта репозитория

Ниже — фактическая карта проекта по распакованному ZIP, без домыслов.

| Область | Ключевые файлы | Что делают |
|---|---|---|
| Точка входа и orchestration | `src/run_cycle.py`, `src/app.py`, `src/config.py` | Один большой runtime-cycle: ingestion → signals → validation → governance → storage → reporting |
| Клиент Polymarket | `src/clients/polymarket_client.py`, `src/clients/polymarket_constraints.py` | Gamma/CLOB/Data API, парсинг market schema, book/midpoint/price/spread/trades, нормализация ограничений рынка |
| Ingestion | `src/ingest/polymarket_ingestor.py` | Discovery рынков через `/markets` и `/events`, dedupe, сбор market bundles, wide-mode/book-only mode |
| Фичи и сигналы | `src/signals/scenario_parser.py`, `src/signals/features.py`, `src/signals/hypothesis_engine.py`, `src/signals/scanner.py` | Преобразуют bundle в feature snapshot и дальше в rule-based hypotheses |
| Стратегии / monitors | `src/strategies/structural_monitor.py`, `src/strategies/structural_arb_monitor.py`, `src/strategies/semantic_risk_monitor.py` | Structural relation mining, pair/bundle assessments, semantic monitors |
| Валидация и economics | `src/validation/feedback.py`, `src/validation/expected_value.py`, `src/validation/shadow_pnl.py`, `src/validation/profitability_scorecards.py`, `src/validation/forecast_eval.py` | Оценка score, advisory EV, shadow markouts, family scorecards, forecast overlays |
| Execution / live | `src/live/polymarket_executor.py`, `src/live/polymarket_submitter.py`, `src/live/*adapter*`, `src/live/runtime_control_plane.py` | Paper/live-canary, submit/reconcile, guardrails, cancel/cancel_all abstractions |
| Reporting | `src/reporting/cycle_artifacts.py`, `src/reporting/monetization_report.py`, `src/reporting/probability_feature_snapshot.py` | Агрегация артефактов, monetization report, probability snapshot |
| Tests | `tests/...` | Тесты есть по ingestion, live, reporting, strategies, validation, но я их не исполнял, поэтому не утверждаю pass/fail |
| Infra / docs | `ansible/`, `docs/`, `deploy/` | Развёртывание и внутренние design notes |

Практически всё критичное поведение зашито в `src/run_cycle.py`, который уже разросся примерно до 4 700 строк и содержит не только orchestration, но и большие куски аналитики, диагностики и итогового summary. Это архитектурный запах сам по себе: воспроизводимость и локальная проверяемость падают, потому что логика размазана по одному гигантскому runtime-файлу.

По зависимостям репозиторий минималистичен: в `pyproject.toml` обязательная runtime-зависимость только `py-clob-client>=0.34.6,<1`, а семантический pipeline активируется опционально через extras `semantic` (`dspy`, `openai`, `anthropic`). Это хорошо для воспроизводимости, но означает и другое: большая часть альфа-логики не опирается на внешние статистические библиотеки, а реализована вручную в виде rule-based логики.

По данным и артефактам архив наблюдений очень большой: мета-summary `ai-screener-observe-archive-meta-20260502T114848Z/summary.txt` указывает исходный runtime-dir размером **5.9G** и **206** файлов, плюс сам тар содержит артефакты циклов, `decision_journal.jsonl`, `shadow_trade_observations.jsonl`, diagnostics и tiny-rung. Отдельно важно, что `runtime-git.txt` показывает runtime-коммит `b3ec8bf27944f1290690153eb58ca04fd6df3695`; поскольку ZIP не содержит git-метаданных, **полную идентичность между приложенным ZIP и runtime-кодом, который породил исторические артефакты, подтвердить нельзя**. Это первая существенная неопределённость аудита.

## Как система сейчас ищет альфу

На высоком уровне текущая логика такова.

Сначала `run_single_cycle` в `src/run_cycle.py:2836-2969` создаёт `JsonlStorage`, `PolymarketClient`, `PolymarketIngestor` и `InefficiencyScanner`, а потом вызывает `scanner.scan(limit=..., discovery_limit=..., book_probe_limit=...)`. Если заданы `discovery_limit`/`book_probe_limit`, ingestion переключается в wide-mode и работает через `_ingest_wide_target` (`src/ingest/polymarket_ingestor.py:673-826`), где discovery идёт широко, а для market bundle используется `_collect_market_bundle_book_only` (`src/ingest/polymarket_ingestor.py:457-491`). Иными словами, **в текущем production-observe режиме система часто читает только книги заявок, без trades и без market_info**, что подтверждает последний артефакт `cycle-1777721833.json`: `collection_mode="book_only"`, `endpoint_call_counts={"get_book": 4000}`.

Дальше `scanner.scan` в `src/signals/scanner.py:148-258` делает цепочку:
`ingest → parse_market_features → annotate_feature_semantics → annotate_claim_graph → annotate_structural_relations → generate_hypotheses → generate_structural_monitor_rows → generate_semantic_risk_monitor_rows`.
То есть система смешивает в одном output:
- **торговые rule-based hypotheses**;
- **structural monitors** по логическим отношениям между рынками;
- **semantic risk monitors** по неоднозначности правил и заголовков.

Фичи строятся в `src/signals/scenario_parser.py:366-446`. Основные признаки:
- `reference_price`;
- `spread_bps`;
- `dislocation_bps`;
- `cross_market_gap_bps`;
- `catalyst_lag_seconds`, `catalyst_price_move_bps`;
- `orderbook_imbalance_ratio`;
- `liquidity_score`;
- `trade_pressure_ratio`;
- `short_term_momentum_bps`;
- `outcome_parity_gap_bps`.

Важно, что bundle-модель агрегирует market-level данные, но downstream-решение обычно принимается для **одного “primary token”**. Это видно в `PolymarketIngestor._market_bundle_from_token_data` (`src/ingest/polymarket_ingestor.py:366-400`): даже если `token_data` содержит оба outcome-token’а, наружу bundle выносит только один `token_id`, один `book`, один `midpoint`, один `price`, один `spread` — выбранные из `first`. Это не означает, что второй токен полностью потерян, но означает, что первичная торговая репрезентация рынка асимметрична и outcome-specific logic дальше работает не на полноценной YES/NO-модели, а на одном выбранном токене.

Сами “альфа-гипотезы” прошиты в `src/signals/hypothesis_engine.py:226-418`. Там порождаются семьи:
- `oracle_lag_update_lag`
- `spread_dislocation_mean_reversion`
- `cross_market_coupling_divergence`
- `catalyst_to_price_lag_window`
- `orderbook_imbalance_reversion`
- `liquidity_vacuum_dislocation`
- `momentum_exhaustion_reversal`
- `outcome_parity_mispricing`

Это не модели, а **пороговые правила**. Например:
- spread/dislocation сигнал появляется, если `spread_bps >= spread_min` и `abs(dislocation_bps) >= dislocation_min`;
- imbalance — если `abs(orderbook_imbalance_ratio) >= imbalance_min`;
- momentum reversal — если одновременно высоки `short_term_momentum_bps` и `trade_pressure_ratio`;
- parity mispricing — если `abs(outcome_parity_gap_bps) >= 30`.

Дальше confidence строится как смесь:
- фиксированного family prior;
- `signal_strength`;
- history-based feedback summary по family;
- history-based feedback summary по market.

Это делается через `score_hypothesis` в `src/validation/feedback.py:163-184` и далее переносится в `Hypothesis` через `_build_hypotheses` в `src/run_cycle.py:2283-2458`.

Потом hypothesis проходят:
- semantic/forecast overlay в `src/agents/validation_agent.py:78-205`;
- regime + drift throttling в `src/agents/coordinator.py:98-152, 264-285`;
- governance в `src/agents/coordinator.py:287-320`;
- live safety / live execution gate в `src/agents/coordinator.py:321-386` и `src/live/polymarket_executor.py:176-464`.

Что это значит по сути:
- система умеет **искать кандидатов**;
- умеет **их ранжировать**;
- умеет **вносить safeties и блокировки**;
- но доказательство альфы остаётся **advisory**, а не исполнимым.

Это видно и по артефактам. Последний цикл показывает 960 кандидатов, но `promoted=0`. `runtime_shadow_forecast_tier_counts={"mixed": 960}` и `runtime_shadow_promotion_block_reason_counts={"forecast_global_shadow_not_accepted": 40}` в `cycle-1777721833.json` показывают, что forecast-shadow gating сработал как дополнительный предохранитель.

## Главные проблемы

Ниже — ключевые проблемы, которые я считаю high-confidence.

| ID | Проблема | Категория | Доказательство | Почему опасно | Приоритет |
|---|---|---|---|---|---|
| P0-1 | Shadow PnL моделирует вход без fees/spread/slippage/fill risk | Монетизационная / статистическая | `src/validation/shadow_pnl.py:300-366` | Даёт ложную видимость прибыльности и не доказывает исполнимую альфу | P0 |
| P0-2 | Runtime сейчас observe-only: live не готов и фактически не используется | Продуктовая / execution | `src/run_cycle.py:76-133`; `ai-screener-observe/diagnostics/monetization-report-latest.json` | Пользователь может переоценить зрелость системы как трейдинговой | P0 |
| P0-3 | Wide-mode/book-only обрезает trades и market_info | Данные / логика | `src/ingest/polymarket_ingestor.py:673-826`; `cycle-1777721833.json` | Делает части сигналов бессодержательными и убирает fee/tick/min-order контекст | P0 |
| P0-4 | Репрезентация рынка схлопывается к одному primary token | Логическая / data-model | `src/ingest/polymarket_ingestor.py:366-400`; `src/signals/scenario_parser.py:366-446` | YES/NO-асимметрия, риск пропуска второй стороны рынка, неверные выводы по parity и side selection | P0 |
| P1-1 | Offset-pagination на больших живых выборках вместо keyset | Фактическая / ingestion | `src/clients/polymarket_client.py:228-305`; `src/ingest/polymarket_ingestor.py:271-299` | Риск пропусков, дубликатов, нестабильных широких прогонов | P1 |
| P1-2 | Многие сигналы — чисто threshold-based heuristics без строгого baseline | Статистическая | `src/signals/hypothesis_engine.py:226-418` | Высокий риск переобучения под eyeballing и слабая переносимость | P1 |
| P1-3 | Feedback summary использует текущий snapshot как “current price” для старых journal entries | Статистическая / логическая | `src/validation/feedback.py:97-140` | Горизонты смешиваются, family/market scores становятся трудноинтерпретируемыми | P1 |
| P1-4 | Spread и related metrics масштабируются относительно цены, что взрывает bps на penny-contracts | Логическая | `src/signals/scenario_parser.py:217-220`; sample `decision_journal.jsonl` с `reference_price=0.0185` | Скрипт тянется к сверхдешёвым контрактам с искусственно огромными `spread_bps` | P1 |
| P2-1 | `run_cycle.py` — монолитный runtime-файл | Архитектурная | `src/run_cycle.py` | Сложно тестировать, воспроизводить и безопасно менять | P2 |
| P2-2 | Смешаны research, advisory EV, shadow evidence и execution control | Архитектурная | `src/run_cycle.py`, `src/validation/*`, `src/live/*` | Трудно доказать, какая цифра что означает и где её можно использовать | P2 |
| P2-3 | Historical evidence содержит смешанные схемы и неполный контекст | Данные | `shadow_trade_observations.jsonl` head rows со `schema_version=1` и пустыми context fields | Портит scorecards и снижает качество ретроспективной аналитики | P2 |

Самая важная проблема — `P0-1`. Формально shadow layer существует и записывает markouts по горизонтам 5m/30m/2h/24h. Но вход создаётся как мгновенно исполненный по reference/mid цене и затем сравнивается с будущей ценой. Для non-structural семей это слишком мягкая модель исполнения. Для structural семей код уже умеет считать executable edge и fill simulation через `src/strategies/structural_arb_monitor.py:192-328` и `src/sim/fill_simulator.py:622-754`, но даже там `build_shadow_trade_observation` не переносит реальную costed entry-механику в shadow ledger. То есть runtime уже умеет симулировать execution-aware structural pair, но слой наблюдений это почти игнорирует.

Второй по силе вывод — `P0-3`. Последний продакшен-цикл работал в `book_only` режиме. Это значит:
- `trades=[]`;
- `market_info={}`;
- fee/tick/min-order/seconds_delay фактически теряются;
- momentum/trade-pressure/catalyst-like логика либо обнуляется, либо деградирует в шум.

Это не гипотеза, а прямое следствие кода `_collect_market_bundle_book_only` и факта `collection_mode="book_only"` в последнем артефакте.

Третий по силе вывод — `P0-4`. Официально у Polymarket один market несёт пару token IDs для бинарных outcome-token’ов. Если торговая логика строится вокруг одного primary token, а часть метаданных остаётся market-level, то система неизбежно становится уязвимой к YES/NO-асимметриям, особенно когда речь идёт о parity, дешёвых NO-контрактах, глубине книги и side inference. citeturn0search2turn1search13

## Сверка с документацией Polymarket

Есть и совпадения, и расхождения с официальной документацией.

Сначала то, что совпадает. Официальная документация Polymarket разделяет Gamma API, Data API и CLOB API; Gamma и Data публичные, read-endpoints CLOB тоже публичные, а authenticated нужны только для order management. В коде это отражено корректно: `PolymarketClient` читает Gamma/CLOB/Data без auth, а live-submitter использует отдельный auth-path через `py-clob-client`/adapter layer. Также Polymarket документирует, что торговля идёт через limit orders, а “market orders” реализуются как marketable limit orders; код `src/live/polymarket_executor.py` и `src/live/polymarket_submitter.py` работает именно с limit-price semantics. citeturn0search14turn1search8turn0search11turn1search17

Теперь то, что не совпадает или явно отстаёт.

Во-первых, для широкого получения активных рынков Polymarket рекомендует идти через `events?active=true&closed=false`, а для стабильного широкого paging — keyset pagination через `/events/keyset` и `/markets/keyset`; docs прямо говорят использовать `next_cursor`, а на keyset-route `offset` отклоняется. В коде discovery всё ещё основан на `offset`-style вызовах `get_markets(limit, offset)` и `get_events(limit, offset)`, а pagination в `PolymarketIngestor._iter_gamma_pages` просто увеличивает offset шагом page_size. На малых объёмах это может работать, но на живом активном universe из десятков тысяч рынков это заметный ingestion-risk. citeturn0search8turn1search20turn1search21

Во-вторых, Polymarket для live orderbook-data рекомендует WebSocket market channel, а не массивный polling REST-книг, особенно если цель — real-time orderbook/trade activity. Последний наблюдаемый цикл системы сделал `get_book` **4 000 раз** и при этом не показал никакой активной live-execution активности. Это архитектурно несовместимо с latency-sensitive монетизацией вроде stale book sniping, short-lived imbalance capture или market making. Для таких классов альфы текущий ingest-слой слишком медленный и слишком батчевый. citeturn1search1turn1search5turn1search18

В-третьих, docs по rate limits говорят, что ограничения реализованы через Cloudflare-throttling и работают на sliding windows. В коде есть общий retry/backoff, но это очень лёгкая защита: `timeout_seconds=5`, `max_attempts=3`, `backoff_seconds=0.05` в `src/clients/polymarket_client.py:71-116`. Для батчей масштаба последних циклов это слабовато и может давать смесь задержек, недоборов и staleness без явной деградационной telemetries на уровне per-endpoint freshness. citeturn1search0

В-четвёртых, docs подчёркивают, что market — бинарный tradable unit с двумя ERC1155 token IDs, а цены на Polymarket — вероятности. Это усиливает замечание к data model: текущая pipeline-репрезентация “один market → один primary token → один reference/book” не соответствует наиболее безопасному outcome-aware способу обработки CLOB-данных. Для анализа исполнимости это принципиально. citeturn0search2turn1search13turn0search21

В-пятых, docs по fees говорят, что taker-fees считаются в USDC и симметричны вокруг 50% вероятности; код в `estimate_taker_fee_quote` использует формулу `fee_bps = fee_rate_bps * (1 - price)` при наличии base fee, что выглядит совместимым с fee symmetry на уровне bps относительно notional. Здесь я не вижу явного конфликта. Но проблема в другом: даже если fee-formula directionally correct, **shadow evidence её почти не использует**. citeturn0search3turn0search17

Отдельно по resolution. Документация Polymarket указывает, что resolution идёт через entity["organization","UMA","oracle protocol"] Optimistic Oracle. В коде семантические и rule-based поля про ambiguity/rules/rules_hash присутствуют, что правильно по духу, но фактического полноценного resolution-aware PnL в приложенных runtime-артефактах я не увидел: historical scoring сейчас в основном markout-based, а не final-outcome-based. citeturn1search2

## Анализ данных и результатов

Архив результатов содержит очень много материала. По мета-summary:
- исходный runtime-dir: **5.9G**;
- файлов: **206** в source-dir;
- в tar-листинге — 117 cycle-artifacts, крупный `decision_journal.jsonl`, `shadow_trade_observations.jsonl`, diagnostics, tiny-rung и многочисленные stdout markers.

По stream-counts:
- `decision_journal.jsonl`: **333 716** строк;
- `shadow_trade_observations.jsonl`: **25 281** строк.

Это большой объём, но важнее его качество, а не размер.

Первое, что бросается в глаза: **качество evidence-слоя неоднородно**. В head `shadow_trade_observations.jsonl` присутствуют записи со `schema_version=1`, с пустыми `market_title`, `question`, `best_bid`, `best_ask`, `spread_bps`, `book_depth_notional` и пр., но при этом с наполненными markout-полями. Это значит, что исторический shadow-store содержит смесь поколений схемы и часть записей плохо пригодна для последующей attribution-аналитики.

Второе: **последний runtime-срез сам по себе не демонстрирует живую монетизируемость**. В `cycle-1777721833.json`:
- `scanned_hypotheses = 960`;
- `proposed = 960`;
- `promoted = 0`;
- `monitored = 0`;
- `rejected = 960`;
- `collection_mode = "book_only"`;
- `endpoint_call_counts = {"get_book": 4000}`;
- `monetization_policy = "paper_shadow_scorecard_only"`.

То есть именно тот срез, который ближе всего к текущему состоянию системы на **2026-05-02**, следует трактовать как **observe-only diagnostic run**, а не как успешный поисковик исполнимой альфы.

Третье: собственные monetization diagnostics системы довольно честны и в целом совпадают с аудитом. `monetization-report-latest.json` и `monetization-report-latest.md` показывают:
- `candidate_live_canary_segments = 0`;
- `live_canary_allowed = false`;
- `next_action = continue_observe_only_evidence_collection`;
- deprioritize/kill для `orderbook_imbalance_reversion`, `spread_dislocation_mean_reversion`, `liquidity_vacuum_dislocation`;
- единственный относительно позитивный сегмент — `family:momentum_exhaustion_reversal`, причём только как `positive_horizon_watch`, а не допускаемая лайв-стратегия.

Это означает, что даже внутренняя аналитика проекта пока **не подтверждает** текущие основные семейства как готовую альфу.

Четвёртое: true execution realism по данным отсутствует. Да, для structural family в коде есть более богатый execution simulator. Но bulk evidence-слой на 25k shadow observations не переносит туда fees/spread/slippage/fill uncertainty. Поэтому положительные markouts в shadow-store нельзя автоматически трактовать как tradable PnL.

Пятое: я **не нашёл убедительных доказательств классического look-ahead bias в online-scan пути**. Скрипт действительно запрашивает текущие активные рынки (`active=true`, `closed=false`) и не выглядит так, будто подмешивает resolved markets в runtime-discovery. Это хороший знак. Но я нашёл другое: `summarize_feedback` в `src/validation/feedback.py:97-140` оценивает старые journal entries через “текущий” snapshot-price из текущего scan-set. Это не прямой look-ahead, но это **горизонтно-несогласованный feedback**, который легко искажает family/market scores.

Шестое: есть явный skew в сторону экстремальных low-price contracts. Уже первые строки `decision_journal.jsonl` показывают promoted candidates с `reference_price` около `0.0185` и `0.0375`. В сочетании с формулой `spread_bps = spread / reference_price * 10000` это делает сверхдешёвые контракты систематически более “сигнальными”, даже если в абсолютных центах там ничего особенного не происходит. Это очень похоже на источник ложной альфы в spread/dislocation семействах.

## Оценка реальной монетизируемости и точки роста

Если отделить красивую аналитическую обвязку от реальной торговли, текущая система выглядит так.

**Что может быть реальным источником монетизации в принципе.**  
Наиболее правдоподобная ветка — не одиночные “mean reversion” эвристики, а **structural inconsistencies**:
- exact / near-equivalent markets;
- strict-vs-loose threshold ladders;
- complementary bundles over 100%;
- event-level logical inconsistencies.

Это потому, что structural edge хотя бы теоретически имеет экономический механизм: рынок допускает логически несовместимые цены, а значит потенциальная прибыль следует из внутренней несогласованности цен. В коде именно эта ветка имеет наиболее зрелый execution-aware контур: `src/strategies/structural_monitor.py:894-1179`, `src/strategies/structural_arb_monitor.py:192-328`, `src/sim/fill_simulator.py:622-754`. Но в текущем runtime-артефакте structural rows почти не surfaced, а monetization evidence по ним в приложенных diagnostics не доминирует. Поэтому это пока **лучшая стратегическая гипотеза**, а не доказанный доходный модуль.

**Что выглядит слабо монетизируемым в текущем виде.**  
`orderbook_imbalance_reversion`, `spread_dislocation_mean_reversion`, `liquidity_vacuum_dislocation` сейчас выглядят как самые вероятные жертвы ложной альфы. Причины:
- сигнал возникает из book/mid heuristics, а не из outcome-resolved logic;
- экономическая оценка в shadow-store слишком мягкая;
- внутренний monetization-report сам предлагает deprioritize/kill;
- latest runtime работает в `book_only`, что ещё сильнее обедняет сигнал.

**Что выглядит потенциально интересным, но ещё не доказанным.**  
`momentum_exhaustion_reversal` — единственный сегмент, который в latest monetization-report оказался `positive_horizon_watch`. Но это ещё не допуск к лайву. Это означает только одно: стоит собирать по нему больше evidence, причём уже в execution-aware постановке:
- отдельный fill-adjusted paper PnL;
- строгие горизонты жизни сигнала;
- survival analysis “сколько минут edge живёт”;
- latency sensitivity.

**Что точно нельзя обещать.**  
Нельзя обещать:
- устойчивую доходность;
- работоспособность latency/stale-book стратегии;
- market-making readiness;
- прибыльность без большой переработки evidence-слоя.

### Быстрые исправления

| Что сделать | Почему важно | Эффект | Сложность |
|---|---|---:|---:|
| Переписать shadow-entry на costed entry вместо `reference_price` | Убирает главный источник ложной прибыльности | Очень высокий | Средняя |
| Ввести явный `fill_adjusted_pnl` рядом с существующим shadow markout | Разделит “идею” и “исполнимость” | Очень высокий | Средняя |
| Запретить использовать `book_only` для семейств, которым нужны trades/market_info | Иначе часть сигналов бессодержательна | Высокий | Низкая |
| Добавить outcome-aware representation: отдельные feature rows по token_id/outcome | Убирает YES/NO-асимметрию | Очень высокий | Средняя |
| Перейти на keyset-paging для discovery | Снижает ingestion-noise | Высокий | Низкая |

### Среднесрочные улучшения

| Что сделать | Почему важно | Эффект |
|---|---|---|
| Разделить ingestion / alpha research / validation evidence / execution в отдельные модули и persistent datasets | Сейчас это слишком связано через `run_cycle.py` | Высокий |
| Построить event-driven historical replay с bid/ask/depth snapshots | Нужен настоящий backtest, а не soft shadow ledger | Очень высокий |
| Перевести latency-sensitive части на WebSocket orderbook/trades | Иначе real-time edge не поймать | Высокий |
| Ввести publication-grade scorecards: calibration, confidence intervals, drawdown, capacity | Сейчас evidence advisory и частично мягкое | Высокий |

### Стратегические возможности

Самая реалистичная monetization-линия сейчас — **не full auto-trading, а human-in-the-loop structural alerting**:
- feed по cross-market/structural inconsistencies;
- ranked watchlist с fill-aware score;
- ручное подтверждение трейдера;
- затем paper/live canary на очень узком allowlist.

Отдельная продуктовая возможность — **paid analytics dashboard / alert API**, а не немедленная торговля собственным капиталом. Это особенно логично, потому что current diagnostics уже умеют сегментировать кандидатов и строить operator reports, но ещё не доказывают готовность к автоматическому исполнению.

## Дорожная карта, изменения в коде, метрики и приоритеты

### Дорожная карта

**На 1 неделю**

Главная цель — убрать ложную экономику из evidence-слоя.

1. Переписать `src/validation/shadow_pnl.py:300-366` так, чтобы `ShadowTradeObservation` строился не из `reference_price`, а из:
   - best executable bid/ask;
   - expected fill price;
   - fee estimate;
   - spread/slippage reserve;
   - fill probability / partial fill.

2. В `src/ingest/polymarket_ingestor.py` ввести явный policy:
   - если family требует trades/market_info, `book_only` запрещён;
   - в summary и artifacts писать, какие семьи были “degraded by data mode”.

3. В `src/clients/polymarket_client.py` и `src/ingest/polymarket_ingestor.py` перевести discovery на keyset pagination.

4. В `src/signals/scenario_parser.py` и последующих слоях ввести outcome-aware row model:
   - один feature row на каждый `token_id`;
   - явная привязка outcome-name ↔ token_id.

**На 1 месяц**

Главная цель — получить честное out-of-sample evidence.

1. Построить dataset исторических snapshots:
   - market_id, token_id, timestamp;
   - best bid/ask;
   - depth ladder;
   - last trades;
   - fees/tick/min size;
   - final markout / resolution outcome.

2. Вынести alpha families в независимые research modules с одинаковым интерфейсом:
   - `generate_candidates(snapshot)`  
   - `simulate_execution(candidate, snapshot)`  
   - `score_candidate(candidate, evidence)`

3. Перезапустить scorecards уже на fill-adjusted PnL:
   - family-level;
   - subsegment-level;
   - market-level.

**На 3 месяца**

Главная цель — решить, есть ли хоть одна исполнимая стратегия.

1. Если structural family подтверждается:
   - делать узкий live-canary на конкретные structural templates.
2. Если momentum family подтверждается:
   - переводить сбор данных на WebSocket и считать signal half-life.
3. Если ни одна family не проходит после costed replay:
   - прекращать auto-trading ambition и оставлять систему как analytics/alert product.

### Конкретные изменения в коде

| Файл / модуль | Что изменить |
|---|---|
| `src/validation/shadow_pnl.py` | Перенести execution-aware entry pricing, fees, spread, slippage, partial fills в shadow ledger |
| `src/ingest/polymarket_ingestor.py` | Keyset pagination; separate full/book-only datasets; явные degradation flags |
| `src/clients/polymarket_client.py` | Поддержка `/events/keyset`, `/markets/keyset`; улучшенный retry/rate telemetry |
| `src/signals/scenario_parser.py` | Делать feature extraction по token, а не по одному primary token |
| `src/signals/hypothesis_engine.py` | Снизить зависимость от raw threshold heuristics; добавить execution-aware gating |
| `src/validation/feedback.py` | Перестать использовать arbitrary “current snapshot” как универсальный feedback target |
| `src/strategies/structural_monitor.py` | Сконцентрировать structural families и вынести их в отдельный research path |
| `src/run_cycle.py` | Разрезать монолит на orchestration + diagnostics + evidence collection |
| `src/reporting/monetization_report.py` | Строить отчёты только на fill-adjusted evidence и labelled confidence bounds |

### Метрики, которые обязательно добавить

Сейчас системе нужны не просто “score” и “edge_bps”, а метрики, разделяющие идею и исполнимость.

| Метрика | Зачем |
|---|---|
| `paper_trading_pnl_gross` | Показать идею без издержек |
| `paper_trading_pnl_fill_adjusted` | Показать исполнимую идею |
| `ev_after_spread` | Отсечь сигналы, которые живут только на mid/reference |
| `ev_after_fees` | Отсечь мнимую прибыльность |
| `ev_after_fees_slippage_latency` | Минимальный realistic baseline |
| `fill_probability` | Без него нет монетизации |
| `partial_fill_rate` | Для low-depth рынков критично |
| `signal_half_life_seconds` | Нужен для latency-sensitive семей |
| `capacity_notional_realistic` | Иначе можно найти edge на $2 и не заметить, что стратегия не масштабируется |
| `hit_rate_by_horizon` | Для 5m/30m/2h/24h |
| `mean_net_markout_bps` + CI | Нужны доверительные интервалы |
| `Sharpe_like_by_day` | Для портфельной пригодности |
| `max_drawdown` | Для операционной безопасности |
| `Brier score` / calibration curve | Если probability-free families начнут опираться на probability outputs |
| `resolution_pnl` | Финальная правда по resolved markets |

### Финальный список приоритетов

| ID | Проблема или возможность | Категория | Доказательство | Влияние на прибыль / надёжность | Сложность | Риск, если не исправить | Рекомендуемое действие | Приоритет |
|---|---|---|---|---|---:|---|---|---|
| P0-1 | Shadow evidence без costs/fills | Монетизация / статистика | `src/validation/shadow_pnl.py:300-366` | Критическое | Средняя | Ложная альфа, ложная монетизация | Полностью переписать entry-модель | P0 |
| P0-2 | Observe-only выдаётся слишком “богатой” системой | Продукт / execution | latest diagnostics + defaults | Критическое | Низкая | Ошибочное включение live | Жёстко маркировать runtime как observe-only до доказательства | P0 |
| P0-3 | Book-only runtime обрезает нужные фичи | Данные / логика | `polymarket_ingestor.py:673-826`; latest artifact | Очень высокое | Низкая | Сигналы на неполных данных | Data-mode gating по семьям | P0 |
| P0-4 | Один primary token вместо полноценной YES/NO-модели | Логика / fact model | `polymarket_ingestor.py:366-400` | Очень высокое | Средняя | Неверные outcome-level выводы | Перейти на token-level rows | P0 |
| P1-1 | Offset pagination вместо keyset | Ingestion / factual | `polymarket_client.py:228-305` | Высокое | Низкая | Пропуски, дубли, нестабильный universe | Перейти на keyset | P1 |
| P1-2 | Threshold heuristics без строгого baseline | Статистика | `hypothesis_engine.py:226-418` | Высокое | Средняя | Шум будет выглядеть как edge | Ввести research baselines и OOS replay | P1 |
| P1-3 | Feedback summary с mixed horizons | Статистика | `feedback.py:97-140` | Высокое | Средняя | Неверный family/market prior | Делать horizon-consistent feedback | P1 |
| P1-4 | Penny-price bias через relative spread bps | Логика | `scenario_parser.py:217-220`; journal samples | Высокое | Низкая | Ложные spread-сигналы | Нормализовать spread иначе | P1 |
| P2-1 | Монолитный `run_cycle.py` | Архитектура | `src/run_cycle.py` | Среднее | Высокая | Трудные изменения и регрессии | Разрезать на сервисные слои | P2 |
| P2-2 | Mixed-schema historical evidence | Данные | `shadow_trade_observations.jsonl` head rows | Среднее | Средняя | Плохая аналитика и scorecards | Миграция/нормализация historical store | P2 |
| P2-3 | Нет resolution-grade profitability truth-set | Аналитика | archive + code | Среднее | Средняя | Риск жить только на markouts | Собирать resolved-outcome PnL | P2 |
| P3-1 | Внутренний analytics/reporting product | Монетизация | `src/reporting/*` + diagnostics | Полезное | Средняя | Потеря product upside | Развить alert/dashboard путь | P3 |

### Неопределённости и что нужно дополнительно проверить

Есть несколько выводов, которые я сознательно **не считаю полностью доказанными**.

1. **Паритет ZIP ↔ runtime code.**  
   Архив наблюдений указывает runtime commit `b3ec8bf...`, а ZIP приложен без git history. Поэтому возможны небольшие расхождения между кодом, который я прочитал, и кодом, который породил исторические cycle-artifacts.

2. **Точный raw-path для некоторых CLOB market-info endpoints.**  
   Код использует `get_clob_market_info` с fallback на другой маршрут. По high-level docs это выглядит правдоподобно, но для окончательного verdict по конкретному REST-path лучше сверить низкоуровневый API reference построчно.

3. **Насколько `Gamma outcomePrices` совпадают с executable/display prices в API schema.**  
   Документация явно говорит, что на платформе displayed price — midpoint, а при широком спреде может показываться last trade. Если `outcomePrices` в Gamma ведут себя аналогично, то некоторые dislocation-сигналы могут быть артефактом сравнения разных ценовых конвенций. Это требует отдельной schema-level верификации. citeturn0search21

4. **Есть ли хотя бы один subsegment, который survives после full costed replay.**  
   Внутренний monetization-report показывает только advisory-positive watch для `momentum_exhaustion_reversal`, но не доказанную live-годность. Чтобы сделать окончательный verdict, нужен честный fill-adjusted replay.

5. **Степень реального ущерба от offset pagination в конкретном продакшен-run.**  
   Архитектурно это неправильный выбор для такого масштаба, но конкретную долю пропусков/дублей я по приложенным артефактам не измерял.

Финальный вывод в одной фразе: **скрипт можно превратить в полезную систему поиска рыночных возможностей на Polymarket, но только если сначала перестроить data model на token-level, заменить soft shadow economics на execution-aware evidence и перестать принимать advisory markouts за доказанную торговую альфу.**