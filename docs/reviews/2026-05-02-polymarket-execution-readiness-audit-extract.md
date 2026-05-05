# Polymarket execution-readiness audit extract

Date: 2026-05-02
Source file: uploaded DOCX `## 1.docx`

This is a lightly normalized extraction of the uploaded DOCX. It is preserved to keep the new review auditable and to avoid losing any substantive thesis while merging it with the existing PR #20 plan.

---

## 1. Executive summary

**Главный вывод:** текущий проект — это скорее исследовательско-наблюдательный screener с хорошей системой safety-gates, но **пока не доказанная торговая система для стабильного поиска исполнимой альфы на Polymarket**.

Система умеет массово собирать рынки, строить эвристические сигналы, вести decision journal, shadow-observations и блокировать live-торговлю. Это сильная сторона. Но найдено несколько **P0-проблем**, из-за которых скрипт может генерировать ложную альфу:

| Вывод                                                                        | Evidence                                                                                                                                                                                                                             |
| ---------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Live-торговля фактически отключена, и это правильно                          | `src/run_cycle.py:L75-L134`: `enable_live=False`, `kill_switch=True`, `execution_mode="paper"`, `executor_dry_run=True`. В journal: `live_allowed=0` по 333,716 решениям.                                                            |
| Реальной исполнимой доходности в артефактах не доказано                      | `shadow_trade_observations.jsonl`: `fee_notional=0` по 25,281 строкам; для 16,710 валидных наблюдений `simulated_fill_price == entry_price`, `spread_slippage_bps=0`. Код: `src/validation/shadow_pnl.py:L300-L366`.                 |
| Основные rule-family исторически выглядят отрицательно                       | latest monetization report: `orderbook_imbalance`, `spread_dislocation`, `liquidity_vacuum` помечены как kill/sink; 30m net markout примерно `-440`, `-736`, `-1500` bps соответственно.                                             |
| Единственный слабый кандидат — `momentum_exhaustion_reversal`, но не доказан | n≈107 по 30m, mean markout ≈ `+68 bps`, но есть blockers: lower-confidence, median, live-readiness, fill/cost/capacity.                                                                                                              |
| Несколько ошибок API/schema могут ломать цены                                | `get_midpoint()` читает `mid`, а официальная документация `/midpoint` возвращает `mid_price`; `get_price()` отправляет `side="buy"`, а документация задаёт enum `BUY/SELL`. ([Polymarket Documentation][1])                          |
| Execution layer устарел относительно Polymarket CLOB V2                      | repo зависит от `py-clob-client>=0.34.6,<1`, а Polymarket changelog требует CLOB V2 clients и сообщает, что V1 compatibility в production отсутствует. `src/live/polymarket_submitter.py:L481-L528`. ([Polymarket Documentation][2]) |

**Вердикт:** систему можно превратить в полезный Polymarket research stack, но перед монетизацией нужно исправить data/execution correctness, построить настоящий fill-adjusted backtest и доказать positive net EV out-of-sample. Сейчас включать live trading нельзя.

---

## 2. Карта репозитория

### Целостность и состав загруженных данных

Архив исторических артефактов собран из 7 частей. Хэши частей и финального `.tar.zst` совпали с `SHA256SUMS.txt`; финальный hash: `90572e2ee699378b6cb79b92108745f9fe86276a226b254421e3a980be7836c8`.

Распакованный tar заявлен примерно на **6.23 GB**. Ключевые исторические файлы:

| Файл / группа                                     |          Размер / объём | Назначение                                                                  |
| ------------------------------------------------- | ----------------------: | --------------------------------------------------------------------------- |
| `ai-screener-observe/decision_journal.jsonl`      | ~2.24 GB, 333,716 строк | Основной журнал решений                                                     |
| `decision_journal.jsonl.corrupt-20260430T122121Z` |                ~1.89 GB | Старый/повреждённый journal, отдельно не использовался как источник выводов |
| `shadow_trade_observations.jsonl`                 |    ~85 MB, 25,281 строк | Shadow-observations и markouts                                              |
| `artifacts/*.json`                                |     117 файлов, ~2.0 GB | Cycle artifacts                                                             |
| `diagnostics/*`                                   |               17 файлов | Runtime/systemd/git/config snapshots                                        |
| `config-snapshots/*`                              |               11 файлов | История конфигов                                                            |

### Структура проекта

| Область                    | Ключевые файлы                                                                                        | Роль                                                                               |
| -------------------------- | ----------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------- |
| Entrypoint / orchestration | `src/run_cycle.py`                                                                                    | Запуск одного цикла, сбор рынков, генерация гипотез, validation, journal/artifacts |
| Polymarket client          | `src/clients/polymarket_client.py`                                                                    | Gamma/CLOB REST client                                                             |
| Market constraints         | `src/clients/polymarket_constraints.py`                                                               | Tick size, min order, fee/slippage helpers                                         |
| Ingestion                  | `src/ingest/polymarket_ingestor.py`                                                                   | Сбор market bundle, book-only/full режимы                                          |
| Signals                    | `src/signals/scenario_parser.py`, `src/signals/hypothesis_engine.py`                                  | Расчёт признаков и rule-based hypotheses                                           |
| Validation / scoring       | `src/validation/feedback.py`, `src/agents/validation_agent.py`, `src/agents/coordinator.py`           | Score, thresholds, governance, promotion/rejection                                 |
| EV diagnostics             | `src/validation/expected_value.py`                                                                    | Advisory-only EV diagnostics                                                       |
| Shadow PnL                 | `src/validation/shadow_pnl.py`                                                                        | Shadow observations и markout updates                                              |
| Live/execution             | `src/live/polymarket_submitter.py`, `src/live/polymarket_executor.py`, `src/live/legacy_transport.py` | Order submission / dry-run / live gates                                            |
| Forecast                   | `src/forecast/*`                                                                                      | Probability features, labels, scorecards                                           |
| Reporting                  | `src/reporting/*`                                                                                     | Cycle artifacts, monetization reports, snapshots                                   |
| Tests                      | `tests/*`                                                                                             | Есть, но full test run упёрся в окружение/зависимость `py_clob_client`             |

### Зависимости

`pyproject.toml:L1-L8`:

```toml
name = "ai-screener"
description = "Polymarket inefficiency lab MVP"
requires-python = ">=3.11"
dependencies = [
"py-clob-client>=0.34.6,<1",
...
]
```

Это важно: текущая зависимость на legacy `py-clob-client`, тогда как официальная документация Polymarket в changelog требует миграции на CLOB V2 clients (`py-clob-client-v2`) и говорит, что V1 compatibility в production отсутствует. ([Polymarket Documentation][2])

### Поток данных

```text
Gamma markets/events
↓
CLOB book / trades / market info / midpoint / price
↓
PolymarketIngestor → market bundle
↓
scenario_parser → MarketFeature
↓
hypothesis_engine → rule hypotheses
↓
feedback scoring + validation agent + governance
↓
decision_journal.jsonl / cycle artifacts / shadow observations
↓
paper/shadow reports
↓
live executor: currently blocked by config/safety gates
```

---

## 3. Как система сейчас ищет альфу

### Высокоуровневая логика

Система ищет не одну конкретную модельную альфу, а набор эвристических “inefficiency families”:

| Family                              | Идея                                                             | Где реализовано                                                                          |
| ----------------------------------- | ---------------------------------------------------------------- | ---------------------------------------------------------------------------------------- |
| `spread_dislocation_mean_reversion` | Большой spread + расхождение CLOB midpoint с Gamma outcome price | `src/signals/hypothesis_engine.py:L226-L365`, `src/signals/scenario_parser.py:L371-L398` |
| `orderbook_imbalance_reversion`     | Дисбаланс bid/ask depth                                          | `src/signals/scenario_parser.py:L390-L398`                                               |
| `liquidity_vacuum_dislocation`      | Низкая ликвидность + ценовая аномалия                            | `src/signals/hypothesis_engine.py:L226-L365`                                             |
| `momentum_exhaustion_reversal`      | Потенциальная усталость momentum/trade pressure                  | `src/signals/hypothesis_engine.py:L226-L365`                                             |
| `outcome_parity_mispricing`         | Сумма outcome prices отклоняется от 1                            | `src/signals/scenario_parser.py:L387-L388`                                               |
| semantic monitors                   | Риск title/rules/source divergence и resolution ambiguity        | `src/strategies/*`, `src/agents/*`                                                       |

### Как считается сигнал

Текущая схема:

1. `PolymarketClient` получает рынки/events из Gamma и CLOB order books.
2. `PolymarketIngestor` строит market bundle.
3. `scenario_parser` считает:

* `midpoint`;
* `spread_bps`;
* `dislocation_bps`;
* `outcome_parity_gap_bps`;
* orderbook depth;
* imbalance;
* liquidity score.
4. `hypothesis_engine` применяет rule thresholds.
5. `run_cycle.py` добавляет hardcoded family confidence:

* `_FAMILY_CONFIDENCE` в `src/run_cycle.py:L150-L169`.
6. `score_hypothesis()` считает score как weighted combination prior/signal/feedback:

* `src/validation/feedback.py:L163-L184`.
7. `ValidationAgent` и `Coordinator` решают `promote / monitor / reject`:

* `src/agents/validation_agent.py:L153-L206`;
* `src/agents/coordinator.py:L217-L340`.
8. Live execution gated:

* `src/run_cycle.py:L75-L134`;
* `src/live/polymarket_executor.py:L204-L229`.

### Что система **не делает** надёжно сейчас

| Проверка            | Текущее состояние                                                                            |
| ------------------- | -------------------------------------------------------------------------------------------- |
| Real fills          | Нет. Shadow fill = entry price.                                                              |
| Fees                | В shadow observations fees всегда 0; fee model не синхронизирован с официальной формулой.    |
| Slippage/depth walk | Нет полноценной fill simulation.                                                             |
| Tick/min order V2   | Парсинг неполный: не учитывает official abbreviated fields `mos`, `mts`, `mbf`, `tbf`, `fd`. |
| Probability model   | В latest cycle `advisory_forecast_probability_available=0`, missing=960.                     |
| Out-of-sample proof | Нет достаточного evidence; latest report блокирует global forecast/shadow.                   |
| Real execution      | Нет: `live_allowed=0`, `executions_submitted=0`.                                             |

---

## 4. Главные проблемы

| ID    | Приоритет | Категория                 | Проблема                                                                                                | Evidence                                                                                                                              | Чем опасно                                                                | Исправление                                                                       |
| ----- | --------: | ------------------------- | ------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------- | --------------------------------------------------------------------------------- |
| P0-01 |        P0 | Фактическая / execution   | Legacy CLOB client несовместим с CLOB V2                                                                | `pyproject.toml:L6-L8`, `src/live/polymarket_submitter.py:L481-L528`; docs требуют V2 client, V1 production compatibility отсутствует | Live orders могут не подписываться/не приниматься/исполняться некорректно | Мигрировать на `py-clob-client-v2`, переписать signer/order types                 |
| P0-02 |        P0 | API/schema                | `/midpoint` читается как `mid`, docs возвращают `mid_price`                                             | `src/clients/polymarket_client.py:L353-L355`; official `/midpoint` returns `mid_price`                                                | Midpoint может стать 0/fallback → ложные dislocations                     | Читать `mid_price`, fallback `mid`, логировать schema miss                        |
| P0-03 |        P0 | API/schema                | `/price` вызывается `side="buy"`, docs enum `BUY/SELL`                                                  | `src/clients/polymarket_client.py:L357-L359`; ingestor full mode передаёт `"buy"`                                                     | Цена может быть не той стороной или API fallback/ошибка                   | Использовать uppercase, side-aware semantics                                      |
| P0-04 |        P0 | Логика данных             | `dislocation_bps` сравнивает selected token price с `outcome_prices[0]`                                 | `src/signals/scenario_parser.py:L383-L385`                                                                                            | Смешивание YES/NO/outcomes → ложная альфа                                 | Маппить `token_id → outcome label/index → outcome price`                          |
| P0-05 |        P0 | Логика order book         | One-sided book получает fake midpoint и `spread=0`                                                      | `src/ingest/polymarket_ingestor.py:L219-L229`; journal: 33,478 `zero_spread_one_sided_book`                                           | Сигнал выглядит исполнимым без второй стороны стакана                     | Для one-sided book: `midpoint=None`, `spread=None/inf`, запретить обычные signals |
| P0-06 |        P0 | Статистика / monetization | Shadow PnL не моделирует fill, fee, slippage                                                            | `src/validation/shadow_pnl.py:L300-L366`; 25,281 rows fee=0                                                                           | Бумажная прибыль может полностью исчезнуть                                | Реальный orderbook-walk simulator + fees + min order + stale checks               |
| P0-07 |        P0 | Fees                      | Fee model не соответствует official formula и не читает V2 fields                                       | `src/clients/polymarket_constraints.py:L60-L89`, `L144-L175`; docs formula `fee=C×feeRate×p×(1-p)`                                    | Недооценка издержек, false net EV                                         | Парсить `tbf/fd/feesEnabled/feeSchedule`, unit tests по docs                      |
| P0-08 |        P0 | Robustness                | `_safe_call` глотает все ошибки и возвращает default                                                    | `src/ingest/polymarket_ingestor.py:L253-L257`                                                                                         | API/schema failure превращается в “нормальные” нули                       | Возвращать typed error, data_quality flags, fail closed                           |
| P1-09 |        P1 | Data schema               | `parse_market()` дропает `active/closed/archived/enableOrderBook/acceptingOrders/feesEnabled/liquidity` | `src/clients/polymarket_client.py:L118-L203`                                                                                          | Можно анализировать non-tradable/stale markets                            | Хранить полный market metadata                                                    |
| P1-10 |        P1 | Логика                    | Outcome parity считается по Gamma `outcome_prices`, не executable CLOB quotes                           | `src/signals/scenario_parser.py:L387-L388`                                                                                            | Parity edge не является торгуемым edge                                    | Считать parity через CLOB bid/ask по всем tokens                                  |
| P1-11 |        P1 | Статистика                | Score не является calibrated probability/EV                                                             | `src/validation/feedback.py:L163-L184`; latest: forecast probability missing=960                                                      | “Высокий score” ≠ положительный EV                                        | Promotion только через net EV + confidence interval                               |
| P1-12 |        P1 | Sampling                  | Candidate discovery budget exhausted, много дублей                                                      | latest artifact: duplicate market count 47,416; usable bundles 1,458 vs target 2,000                                                  | Bias, повторные ложные паттерны, потеря coverage                          | Дедуп, stratified sampling, persistent universe                                   |
| P1-13 |        P1 | Статистика                | Большинство family scorecards harmful/rejected                                                          | latest monetization report: accepted segments=0, harmful=15                                                                           | Текущие эвристики могут системно терять                                   | Kill/suppress families до пересчёта на clean data                                 |
| P2-14 |        P2 | Testing                   | Full tests не воспроизводятся из-за `py_clob_client` / env                                              | pytest timeout + missing dependency                                                                                                   | Риск regression                                                           | Offline fixtures + contract tests + CI                                            |
| P2-15 |        P2 | API ops                   | Нет полноценной rate-limit/stale telemetry                                                              | `_request_json`: `src/clients/polymarket_client.py:L94-L116`                                                                          | Hidden partial failures                                                   | Endpoint metrics, retries with budget, stale age                                  |
| P2-16 |        P2 | Data ops                  | Journal/artifacts тяжёлые, есть corrupt journal                                                         | archive manifest                                                                                                                      | Трудно воспроизводить исследования                                        | Compaction, parquet, schema versioning                                            |
| P3-17 |        P3 | Product                   | Нет root README / operator runbook                                                                      | repo top-level                                                                                                                        | Сложнее эксплуатация                                                      | README + architecture/runbook                                                     |

---

## 5. Сверка с документацией Polymarket

### Что соответствует

| Тема                                | Статус                                                                                                    |
| ----------------------------------- | --------------------------------------------------------------------------------------------------------- |
| Использование Gamma markets/events  | В целом разумно для discovery, но нужно хранить больше полей                                              |
| Использование CLOB `/book`          | Присутствует: `src/clients/polymarket_client.py:L307-L308`                                                |
| Разделение observe/paper/live       | Есть, live заблокирован safety gates                                                                      |
| Учет market rules/resolution source | Частично есть: `parse_market()` сохраняет `rules` и `resolution_source`, semantic monitors это используют |

Официальная документация указывает, что market data содержит массивы outcomes/prices, которые маппятся 1-к-1, а CLOB tradability определяется `enableOrderBook=true`. Это должно быть явно сохранено в market schema и использоваться при фильтрации. ([Polymarket Documentation][3])

### Несоответствия и риски

| Область                    | Документация Polymarket                                                                                    | Реализация                                                                   | Риск                     |
| -------------------------- | ---------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------- | ------------------------ |
| CLOB V2 client             | Changelog требует миграции на `py-clob-client-v2`; V1 production compatibility отсутствует                 | `py-clob-client>=0.34.6,<1`, legacy imports/signing                          | P0 для live execution    |
| `/midpoint` schema         | `/midpoint` возвращает `mid_price`                                                                         | Код читает `mid`                                                             | P0 для full-mode pricing |
| `/price` side              | API enum `BUY/SELL`; trading docs различают buy/pay и sell/receive                                         | Код передаёт lowercase `"buy"`                                               | P0/P1                    |
| Order book midpoint/spread | Midpoint = average best bid/ask; spread = best ask - best bid                                              | One-sided book → midpoint=ask/bid, spread=0                                  | P0 false execution       |
| Fees                       | Fee set at match time; formula `fee=C×feeRate×p×(1-p)`; only takers pay                                    | Fee estimate через simplified bps, shadow fee=0                              | P0 false net EV          |
| CLOB market info fields    | Docs описывают `mos`, `mts`, `mbf`, `tbf`, `fd`, `oas`                                                     | constraints parser не читает эти abbreviated fields                          | P0/P1                    |
| Order creation             | Orders are limit orders; SDK handles EIP-712; order types GTC/GTD/FOK/FAK; buy spends dollars, sell shares | Legacy submitter builds old order with `nonce`                               | P0 live incompatibility  |
| Resolution                 | Docs требуют читать market rules; UMA resolution, source/end/edge cases                                    | Rules сохраняются, но resolution ambiguity не связан жёстко с EV/risk sizing | P1                       |

Подтверждения из официальной документации: CLOB order book, midpoint/spread и side-aware price semantics описаны в orderbook docs; `/midpoint` отдельно возвращает `mid_price`; fee formula и taker fee behavior описаны в fee docs; CLOB market info fields описаны в market-info docs; order creation и V2 migration — в official docs/changelog. ([Polymarket Documentation][4])

### Детальный список API/schema фиксов

| Файл                                            | Что изменить                                                                                                                                                   |
| ----------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `src/clients/polymarket_client.py:L353-L355`    | `return float(payload.get("mid_price") ?? payload.get("mid") ?? 0)` + schema warning                                                                           |
| `src/clients/polymarket_client.py:L357-L359`    | Normalize `side.upper()`, validate enum `{BUY, SELL}`                                                                                                          |
| `src/clients/polymarket_client.py:L118-L203`    | Не дропать `active`, `closed`, `archived`, `enableOrderBook`, `acceptingOrders`, `feesEnabled`, `liquidity`, `volume24hr`, `openInterest`, raw outcome mapping |
| `src/clients/polymarket_constraints.py:L60-L89` | Добавить parsing `mos`, `mts`, `mbf`, `tbf`, `fd`, `oas`                                                                                                       |
| `src/live/polymarket_submitter.py:L481-L665`    | Миграция на CLOB V2 SDK/order structures                                                                                                                       |

---

## 6. Анализ данных и результатов

### Decision journal

Полностью разобран `decision_journal.jsonl`:

| Метрика             |                                  Значение |
| ------------------- | ----------------------------------------: |
| Rows                |                                   333,716 |
| Cycles              |                                       127 |
| Time range UTC      | 2026-04-26 05:11:38 → 2026-05-02 11:37:13 |
| Decisions: reject   |                                   318,171 |
| Decisions: monitor  |                                    15,332 |
| Decisions: promote  |                                       213 |
| `live_allowed=True` |                                         0 |
| Unique markets      |                                    16,878 |
| Unique tokens       |                                    16,896 |

Распределение family:

| Family                                    |    Rows | Promote | Monitor |                Reject |
| ----------------------------------------- | ------: | ------: | ------: | --------------------: |
| `orderbook_imbalance_reversion`           | 104,454 |     104 |   3,757 |               100,593 |
| `spread_dislocation_mean_reversion`       |  65,428 |      22 |   4,610 |                60,796 |
| `liquidity_vacuum_dislocation`            |  64,887 |      35 |   2,507 |                62,345 |
| `semantic_title_rules_divergence_monitor` |  52,059 |       0 |   часть | mostly reject/monitor |
| `semantic_resolution_risk_monitor`        |  42,321 |       0 |   часть | mostly reject/monitor |
| `momentum_exhaustion_reversal`            |   4,547 |      52 |      65 |                 4,430 |
| `outcome_parity_mispricing`               |      20 |       0 |       0 |                    20 |

### Data anomalies

| Аномалия                               | Количество | Почему важно                                                         |
| -------------------------------------- | ---------: | -------------------------------------------------------------------- |
| `zero_spread_one_sided_book`           |     33,478 | Сигнал может выглядеть “бесплатным”, хотя второй стороны стакана нет |
| `best_bid_nonpositive`                 |     34,723 | Невалидная/пустая bid-side liquidity                                 |
| `best_ask_nonpositive`                 |      5,016 | Невалидная/пустая ask-side liquidity                                 |
| `mid_price_nonpositive`                |      1,679 | Pricing failure или one-sided/stale book                             |
| `book_depth_nonpositive`               |      1,679 | Нет реальной исполнимой глубины                                      |
| `missing_trade_side`                   |     94,400 | Нельзя строить execution EV                                          |
| `late_resolution_source_exposure_true` |    155,706 | Большой semantic/resolution risk                                     |
| `spread_bps_inconsistent_gt5`          |         61 | Расхождения расчёта spread                                           |
| `best_bid > best_ask`                  |          3 | Crossed/inverted book или parsing error                              |

### Spread / liquidity distribution

| Поле                  |    p25 |  median |     p75 |      p95 |
| --------------------- | -----: | ------: | ------: | -------: |
| `reference_price`     | ~0.006 | ~0.0505 |  ~0.295 |    ~0.88 |
| `spread_bps`          |   ~488 |  ~2,769 |  ~8,333 |  ~18,182 |
| `book_depth_notional` | ~$50.8 | ~$211.8 | ~$1,565 | ~$26,220 |
| `liquidity_score`     | ~0.051 |  ~0.216 |     1.0 |      1.0 |

**Интерпретация:** много сигналов приходится на дешёвые/тонкие рынки с огромным spread в bps. Это типичный источник “бумажной альфы”: price dislocation выглядит крупно, но после crossing spread, slippage и min order может быть неисполняема.

### Shadow observations

| Метрика                               |      Значение |
| ------------------------------------- | ------------: |
| Rows                                  |        25,281 |
| Observed                              |        16,710 |
| Blocked                               |         8,571 |
| Markout updated                       |           870 |
| Real resolution PnL fields            | не обнаружены |
| `fee_notional=0`                      |        25,281 |
| `spread_slippage_bps=0`               |        18,119 |
| `simulated_fill_price == entry_price` |        16,710 |

Blocked reasons:

| Reason                    | Count |
| ------------------------- | ----: |
| `reference_price_too_low` | 5,701 |
| `missing_trade_side`      | 4,244 |
| `invalid_reference_price` |    16 |

Markout summary:

| Horizon | Observed | Median bps |    p25 |  p75 | Комментарий             |
| ------- | -------: | ---------: | -----: | ---: | ----------------------- |
| 5m      |        0 |          — |      — |    — | Все stale/pending       |
| 30m     |      631 |       ~-30 |  ~-450 |    0 | В среднем неубедительно |
| 2h      |      644 |      ~-166 |  ~-909 |    0 | Отрицательно            |
| 24h     |       57 |      ~-243 | ~-1842 | ~694 | Малая выборка           |

### Latest cycle artifact

Последний доступный цикл:

| Поле                           |         Значение |
| ------------------------------ | ---------------: |
| `collection_mode`              |      `book_only` |
| Endpoint calls                 | `get_book: 4000` |
| Scanned / proposed / decisions |  960 / 960 / 960 |
| Promoted / monitored           |            0 / 0 |
| Rejected                       |              960 |
| Forecast probability available |                0 |
| Forecast probability missing   |              960 |
| EV-positive candidates         |                0 |
| Global shadow accepted         |            false |
| Forecast accepted segments     |                0 |
| Forecast harmful segments      |               15 |

Это хороший safety результат: система сама не считает текущие сигналы достаточно надёжными.

---

## 7. Оценка реальной монетизируемости

### Текущая пригодность

| Направление                     | Оценка                                                                            |
| ------------------------------- | --------------------------------------------------------------------------------- |
| Immediate live trading          | Нет. P0 blockers.                                                                 |
| Paper/shadow research           | Да, но shadow PnL нужно переписать.                                               |
| Human-in-the-loop alerts        | Возможно, после schema/fill fixes.                                                |
| Fully automated alpha execution | Пока нет доказательств.                                                           |
| Analytics product               | Потенциально да, если продавать risk-scored diagnostics, а не “guaranteed alpha”. |

### По family

| Family                              | Evidence                                                                                            | Вывод                              |
| ----------------------------------- | --------------------------------------------------------------------------------------------------- | ---------------------------------- |
| `spread_dislocation_mean_reversion` | Отрицательный latest monetization report; логика dislocation может быть сломана `outcome_prices[0]` | Сейчас скорее мусор/ложная альфа   |
| `orderbook_imbalance_reversion`     | Много сигналов, но negative markout; one-sided/crossed book anomalies                               | Suppress до clean data             |
| `liquidity_vacuum_dislocation`      | Очень отрицательный markout; тонкая ликвидность                                                     | Kill/sink                          |
| `outcome_parity_mispricing`         | Только 20 rows, все reject; считается по Gamma prices                                               | Нельзя считать trading edge        |
| semantic monitors                   | Полезны как risk filters, не как standalone alpha                                                   | Оставить как veto/risk layer       |
| `momentum_exhaustion_reversal`      | Лучший weak candidate: n≈107, 30m mean ≈ +68 bps                                                    | Watchlist, нужен fill-adjusted OOS |

### Почему текущая “альфа” может быть ложной

1. **Reference price может быть не тем outcome.**
`dislocation_bps` берёт `outcome_prices[0]`, а не цену outcome, соответствующего `token_id`: `src/signals/scenario_parser.py:L383-L385`. Official market data говорит, что outcomes/prices массивы маппятся 1-к-1; значит код должен сохранять и использовать этот mapping. ([Polymarket Documentation][3])

2. **One-sided book превращается в нулевой spread.**
`src/ingest/polymarket_ingestor.py:L219-L229`. Это особенно опасно для low-liquidity markets.

3. **Shadow PnL не списывает реальные издержки.**
`fee_notional=0`, `spread_slippage_bps=0`, fill price = entry price. Это не trading simulation.

4. **Fees не синхронизированы с Polymarket.**
Official fee formula зависит от notional/shares, fee rate и price term `p×(1-p)`; only takers pay. ([Polymarket Documentation][5])

5. **Execution stack legacy.**
Даже если сигнал есть, live layer сейчас не готов к CLOB V2. ([Polymarket Documentation][2])

### Реалистичный near-term монетизационный путь

Самый реалистичный путь сейчас:

```text
observe-only screener
→ clean executable quote simulator
→ paper trading with fill-adjusted PnL
→ human-in-the-loop alerts for 1–2 narrow families
→ small live canary after OOS proof
```

Автоматическая торговля всей текущей корзиной сигналов — плохая идея.

---

## 8. Точки роста

### 8.1 Быстрые исправления

| Что сделать                             | Почему важно                   | Эффект        | Сложность | Файлы                                                                 |
| --------------------------------------- | ------------------------------ | ------------- | --------- | --------------------------------------------------------------------- |
| Исправить `/midpoint`: `mid_price`      | Убирает ложные нули/fallback   | Высокий       | Низкая    | `src/clients/polymarket_client.py`                                    |
| Uppercase `BUY/SELL`                    | Корректный CLOB price endpoint | Высокий       | Низкая    | `src/clients/polymarket_client.py`                                    |
| Запретить zero-spread one-sided signals | Убирает 33k+ ложных случаев    | Высокий       | Низкая    | `src/ingest/polymarket_ingestor.py`, `src/signals/scenario_parser.py` |
| Сохранять `token_id → outcome` mapping  | Убирает YES/NO смешивание      | Очень высокий | Средняя   | client/ingestor/parser                                                |
| Не глотать API errors                   | Fail closed вместо false data  | Высокий       | Средняя   | `src/ingest/polymarket_ingestor.py`                                   |
| Ввести data_quality flags               | Быстро отделяет плохие сигналы | Высокий       | Низкая    | parser/artifacts                                                      |

### 8.2 Среднесрочные улучшения

| Что сделать                        | Почему важно                          | Как проверить                               |
| ---------------------------------- | ------------------------------------- | ------------------------------------------- |
| Реальный orderbook-walk simulator  | Нужен fill-adjusted PnL               | Unit tests на synthetic books + replay      |
| Переписать fee model               | Net EV без fees бессмысленен          | Tests по official formula                   |
| EV gate вместо score-only gate     | Score ≠ alpha                         | No promotion без `net_ev_after_costs > 0`   |
| Stratified OOS backtest            | Избежать cherry-picking               | Train/test split по времени и market family |
| Persistent market universe         | Уменьшить survivorship/candidate bias | Coverage metrics и duplicate rate           |
| Parquet storage вместо giant JSONL | Аналитика и воспроизводимость         | Query speed, schema validation              |

### 8.3 Стратегические возможности

| Возможность                  | Потенциал               | Условия                                                          |
| ---------------------------- | ----------------------- | ---------------------------------------------------------------- |
| Cross-market inconsistencies | Средний/высокий         | Нужен event graph, outcome ontology, executable quotes           |
| YES/NO parity                | Средний                 | Только через live CLOB bid/ask по обоим tokens, не Gamma prices  |
| Stale books / latency        | Возможно                | Нужны websocket timestamps, quote age, latency budget            |
| Human-in-loop alerting       | Реалистично             | Risk-scored feed, rules summary, liquidity/cost display          |
| Market making / LP           | Сложно, но возможно     | CLOB V2, inventory risk, maker economics, cancellation logic     |
| Paid analytics dashboard     | Реалистично как продукт | Не требует proof of automated alpha, но требует data correctness |

---

## 9. Дорожная карта

### 1 неделя: stop false alpha

| День | Работа                                                     |
| ---- | ---------------------------------------------------------- |
| 1    | Исправить `mid_price`, `BUY/SELL`, schema warnings         |
| 2    | One-sided book handling: no midpoint/spread=0; fail closed |
| 3    | Token/outcome mapping и dislocation fix                    |
| 4    | Data-quality flags в journal/artifacts                     |
| 5    | Basic orderbook-walk simulator                             |
| 6    | Fee parser + tests по official formula                     |
| 7    | Пересчёт shadow observations на clean executable basis     |

**Критерий успеха:** число zero-spread one-sided signals должно стать 0 в торгуемых candidates; promotion невозможен без valid executable quote.

### 1 месяц: доказательство/опровержение alpha

| Направление   | Deliverable                                                 |
| ------------- | ----------------------------------------------------------- |
| Backtest      | Fill-adjusted replay на 2–4 неделях данных                  |
| Paper trading | Real-time paper fills with quote age, depth, fees           |
| Forecast      | Probability model coverage >70% для selected family         |
| Segmentation  | Kill/suppress плохих families; focus на 1–2 narrow segments |
| Reporting     | Segment scorecard: mean/median/CI/drawdown/capacity         |

**Критерий успеха:** хотя бы один segment имеет positive net PnL OOS с confidence interval, не только mean.

### 3 месяца: canary / product

| Направление       | Deliverable                                                |
| ----------------- | ---------------------------------------------------------- |
| CLOB V2 execution | V2 SDK, FOK/FAK/GTD, cancellation, order lifecycle         |
| Risk management   | Position limits, event exposure, resolution ambiguity veto |
| Live canary       | Очень малый notional, only one proven segment              |
| Product layer     | Alert feed/dashboard с liquidity/cost/risk explanations    |
| Monitoring        | Data freshness, API errors, markout, realized fill PnL     |

**Критерий успеха:** live canary не хуже paper expectation после costs, без unresolved operational failures.

---

## 10. Конкретные изменения в коде

### P0 patches

#### `src/clients/polymarket_client.py`

1. Исправить midpoint:

```python
def get_midpoint(self, token_id: str) -> float:
payload = self._request_json(
"GET",
f"{self.clob_url}/midpoint",
params={"token_id": token_id},
)
value = payload.get("mid_price", payload.get("mid"))
if value is None:
raise SchemaMismatchError("midpoint response missing mid_price")
return float(value)
```

2. Исправить price side:

```python
def get_price(self, token_id: str, side: str = "BUY") -> float:
normalized_side = side.upper()
if normalized_side not in {"BUY", "SELL"}:
raise ValueError(f"Invalid CLOB side: {side}")
payload = self._request_json(
"GET",
f"{self.clob_url}/price",
params={"token_id": token_id, "side": normalized_side},
)
return float(payload.get("price", 0.0))
```

3. В `parse_market()` сохранять:

* `active`;
* `closed`;
* `archived`;
* `enableOrderBook`;
* `acceptingOrders`;
* `feesEnabled`;
* `liquidity`;
* `volume24hr`;
* `openInterest`;
* raw `outcomes`, `outcomePrices`, `clobTokenIds`;
* explicit `token_outcome_map`.

#### `src/ingest/polymarket_ingestor.py`

Текущий проблемный участок: `_derive_book_prices()` `L219-L229`.

Нужно:

```python
if not bids or not asks:
return {
"best_bid": best_bid,
"best_ask": best_ask,
"midpoint": None,
"spread": None,
"is_two_sided": False,
"executable_quote_valid": False,
}
```

И запретить обычные alpha families, если `executable_quote_valid=False`.

#### `src/signals/scenario_parser.py`

Проблема: `dislocation_bps` через `outcome_prices[0]`.

Нужно:

```python
reference_outcome_price = token_outcome_map[token_id].gamma_price
```

Если mapping отсутствует — signal должен быть `data_invalid`, не fallback на index 0.

#### `src/clients/polymarket_constraints.py`

Добавить parsing official CLOB market fields:

```python
minimum_order_size = payload.get("minimum_order_size") or payload.get("mos")
minimum_tick_size = payload.get("minimum_tick_size") or payload.get("mts")
maker_base_fee = payload.get("maker_base_fee") or payload.get("mbf")
taker_base_fee = payload.get("taker_base_fee") or payload.get("tbf")
fee_decimal = payload.get("fee_decimal") or payload.get("fd")
```

Fee calculation должен использовать official fee semantics. Сейчас `estimate_polymarket_fee()` `L144-L175` недостаточно надёжен.

#### `src/validation/shadow_pnl.py`

Текущий код `L300-L366` создаёт observation без реального fill.

Нужно заменить на:

```text
requested order
→ side-aware executable price
→ walk book until notional/size filled
→ fill_ratio
→ avg_fill_price
→ fee
→ spread/slippage bps
→ quote_age_ms
→ markout only if fill_ratio >= threshold
```

#### `src/live/polymarket_submitter.py`

Текущий code path `L481-L528`, `L556-L665` нужно переписать под CLOB V2:

* заменить imports на official V2 SDK;
* удалить legacy `nonce` order construction;
* явно поддержать `GTC/GTD/FOK/FAK`;
* проверить tick/min order перед submit;
* добавить post-only / crossing behavior;
* добавить order lifecycle reconciliation.

Polymarket docs описывают order creation как limit orders с V2 SDK signing, order types и side-specific semantics buy/sell. ([Polymarket Documentation][6])

---

## 11. Метрики для дальнейшей проверки

### Trading-quality metrics

| Метрика                         | Формула / смысл                             |
| ------------------------------- | ------------------------------------------- |
| `fill_adjusted_pnl`             | PnL после simulated/actual fills            |
| `net_ev_after_costs`            | EV после spread + slippage + fees           |
| `fill_ratio`                    | filled size / requested size                |
| `capacity_notional_p10/p50/p90` | сколько можно исполнить без разрушения edge |
| `quote_age_ms`                  | возраст стакана на момент решения           |
| `edge_decay_5m/30m/2h`          | как быстро исчезает signal                  |
| `realized_vs_expected_pnl`      | calibration execution layer                 |
| `max_drawdown`                  | риск стратегии                              |
| `hit_rate_after_costs`          | доля profitable trades после costs          |
| `tail_loss_p95/p99`             | риск tail events                            |

### Forecast-quality metrics

| Метрика                 | Зачем                                         |
| ----------------------- | --------------------------------------------- |
| Brier score             | Calibration вероятностей                      |
| Log loss                | Penalizes overconfident wrong forecasts       |
| Calibration curve       | Проверяет, что 70% probability ≈ 70% outcomes |
| Segment-level CI        | Не принимать mean без uncertainty             |
| OOS split by time       | Борьба с leakage/cherry-picking               |
| Resolution-aware labels | Не смешивать unresolved/ambiguous markets     |

### Market/data-quality metrics

| Метрика                              | Зачем                                           |
| ------------------------------------ | ----------------------------------------------- |
| `two_sided_book_rate`                | Сколько markets реально имеют bid+ask           |
| `tradable_market_rate`               | `enableOrderBook && acceptingOrders && !closed` |
| `schema_miss_rate`                   | API/schema regressions                          |
| `duplicate_market_rate`              | Discovery quality                               |
| `stale_book_rate`                    | Latency/data freshness                          |
| `one_sided_zero_spread_count`        | Должно быть 0 после фикса                       |
| `token_outcome_mapping_missing_rate` | Должно быть почти 0                             |
| `resolution_ambiguity_score`         | Risk veto/sizing                                |

---

## 12. Финальный список приоритетов

| ID | Проблема / возможность                 | Категория                | Доказательство                       | Влияние              | Сложность | Риск, если не исправить        | Действие                  | Priority |
| -- | -------------------------------------- | ------------------------ | ------------------------------------ | -------------------- | --------- | ------------------------------ | ------------------------- | -------- |
| 01 | CLOB V2 incompatibility                | Execution                | `py-clob-client<1`, legacy submitter | Очень высокое        | Средняя   | Live orders broken / loss risk | Миграция на V2 SDK        | P0       |
| 02 | Wrong `/midpoint` key                  | API/schema               | `get_midpoint()` читает `mid`        | Высокое              | Низкая    | False prices                   | Читать `mid_price`        | P0       |
| 03 | Lowercase `/price` side                | API/schema               | `side="buy"`                         | Высокое              | Низкая    | Wrong/missing executable price | Normalize `BUY/SELL`      | P0       |
| 04 | Wrong token/outcome mapping            | Logic                    | `outcome_prices[0]`                  | Очень высокое        | Средняя   | YES/NO false alpha             | Explicit token map        | P0       |
| 05 | One-sided book spread=0                | Logic                    | 33,478 anomalies                     | Очень высокое        | Низкая    | Fake free edge                 | Fail closed               | P0       |
| 06 | Shadow PnL has no real costs           | Statistical/monetization | fee=0 all rows                       | Очень высокое        | Средняя   | False profitability            | Fill simulator            | P0       |
| 07 | Fee model incomplete/wrong             | Fees                     | constraints parser misses V2 fields  | Высокое              | Средняя   | Net EV overstated              | Official fee parser/tests | P0       |
| 08 | API errors swallowed                   | Robustness               | `_safe_call` catches all             | Высокое              | Средняя   | Silent stale/default data      | Typed errors + flags      | P0       |
| 09 | Missing tradability metadata           | Data                     | `parse_market()` drops key fields    | Высокое              | Низкая    | Non-tradable signals           | Persist full fields       | P1       |
| 10 | Gamma parity not executable            | Logic                    | parity from `outcome_prices`         | Среднее              | Средняя   | False parity arb               | CLOB bid/ask parity       | P1       |
| 11 | Score not EV                           | Statistical              | hardcoded priors + feedback score    | Высокое              | Средняя   | High score but negative EV     | EV gate                   | P1       |
| 12 | Harmful broad families                 | Strategy                 | latest: harmful=15, accepted=0       | Высокое              | Низкая    | Repeated bad signals           | Suppress/kill             | P1       |
| 13 | Discovery duplicates/budget exhaustion | Data ops                 | 47,416 duplicate markets             | Среднее              | Средняя   | Coverage bias                  | Dedup universe            | P1       |
| 14 | No true OOS proof                      | Statistical              | no robust accepted segment           | Высокое              | Средняя   | Overfitting                    | Time-split OOS            | P1       |
| 15 | Momentum weak candidate                | Opportunity              | +68 bps 30m mean, n≈107              | Потенциально среднее | Средняя   | Missed narrow edge             | Focused paper canary      | P1       |
| 16 | JSONL storage too heavy                | Data ops                 | 2.24 GB journal + corrupt copy       | Среднее              | Средняя   | Slow research                  | Parquet/compaction        | P2       |
| 17 | Rate-limit/stale telemetry weak        | Ops                      | `_request_json` basic retries        | Среднее              | Средняя   | Hidden data degradation        | Metrics/retry budgets     | P2       |
| 18 | Tests not reproducible                 | Engineering              | missing `py_clob_client` env         | Среднее              | Средняя   | Regression                     | Fixtures + CI             | P2       |
| 19 | Operator docs missing                  | Product/ops              | no root README                       | Низкое               | Низкая    | Poor handover                  | README/runbook            | P3       |

---

## 13. Неопределенности и что нужно дополнительно проверить

| Неопределенность                           | Что известно                                                                            | Что нужно сделать                                                                  |
| ------------------------------------------ | --------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------- |
| Все ли cycle artifacts полностью разобраны | Полностью разобраны journal/shadow/latest diagnostics; архив содержит 117 artifact JSON | Для финальной валидации прогнать batch parser по всем artifact JSON в parquet      |
| Реальные outcomes/resolution PnL           | В shadow observations не найдено полноценного resolution PnL                            | Добавить resolved-market labels и settlement-aware PnL                             |
| Momentum edge                              | Есть слабый положительный watch-сигнал, но без costs/fills/CI                           | Focused OOS paper canary после P0 fixes                                            |
| Fee units для конкретных markets           | Код не хранит достаточно fee metadata                                                   | Сохранять `feesEnabled`, `feeSchedule`, CLOB market info и тестировать на fixtures |
| API latency/staleness                      | Quote age не используется как hard gate                                                 | Добавить timestamps/ws snapshot age                                                |
| Cross-market opportunities                 | Текущая система почти не строит event/outcome ontology                                  | Нужен graph of related markets + semantic normalization                            |
| Market resolution ambiguity                | Semantic monitors есть, но не интегрированы в sizing/EV строго                          | Resolution-risk veto и position sizing                                             |
| Capacity                                   | Текущий `executable_notional` в shadow не реален                                        | Book-walk capacity p10/p50/p90                                                     |

---

### Итог

Сейчас проект полезен как **наблюдательная лаборатория**, но не как production alpha engine. Самое ценное в нём — pipeline, journaling, safety gates и попытка делать feedback loops. Самое опасное — то, что некоторые сигналы могут выглядеть убедительно из-за ошибок маппинга, one-sided books, неправильных API fields и shadow PnL без издержек.

**Первый приоритет:** не искать новые стратегии, а убрать источники ложной альфы. После P0-фиксов стоит пересчитать все результаты. Если после этого `momentum_exhaustion_reversal` сохранит положительный fill-adjusted OOS edge с нормальной capacity и drawdown, его можно рассматривать как первый кандидат для controlled paper canary.

[1]: https://docs.polymarket.com/api-reference/data/get-midpoint-price "Get midpoint price - Polymarket Documentation"
[2]: https://docs.polymarket.com/changelog "Polymarket Changelog - Polymarket Documentation"
[3]: https://docs.polymarket.com/market-data/overview "Overview - Polymarket Documentation"
[4]: https://docs.polymarket.com/trading/orderbook "Orderbook - Polymarket Documentation"
[5]: https://docs.polymarket.com/trading/fees "Fees - Polymarket Documentation"
[6]: https://docs.polymarket.com/trading/orders/create "Create Order - Polymarket Documentation"
