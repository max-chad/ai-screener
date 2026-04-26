# External strong-model review extract — ai-screener

Source file: `/root/.hermes/cache/documents/doc_b10318c2ae8d_1.docx` (`1.docx`)
Extraction date: 2026-04-26 UTC

This is a lightly normalized extraction intended to preserve every substantive thesis from the uploaded external review.

---

1. Executive summary

Я смотрел оба архива: сам репозиторий ai-screener-main и evidence bundle ai-screener-observe-evidence-20260426T081413Z. Вердикт: это не production-HFT бот и не готовый money printer, а research/observe screener с зачатками live-canary исполнения. Слово “HFT” тут, мягко говоря, делает карьеру быстрее, чем код.

Инвестиционный вывод: сейчас я бы не выделял live-capital на эту версию, кроме микроскопического canary после исправления P0. Потенциальный edge есть, но он почти весь находится в structural/semantic arbitrage layer и сейчас monitor-only, то есть бот его находит, красиво записывает в журнал, а затем героически не зарабатывает.

Внешний контекст усиливает риск: Polymarket CLOB V2 по документации переходит на новую SDK/структуру ордеров 28 апреля 2026 около 11:00 UTC, legacy py-clob-client должен перестать работать после cutover, а репозиторий сейчас зависит от py-clob-client>=0.34.6,<1 в pyproject.toml:6-8. Документация также говорит, что fees теперь protocol-handled at match time, а параметры комиссии идут через getClobMarketInfo() / fd, не через старую ручную feeRateBps механику. Это не “маленький refactor”, это потенциальный стоп live-торговли через два дня от текущей даты.


Топ P0/P1 findings:


[TABLE]

# | Finding | Где | Влияние

1 | Live submit фактически сломан: limit_price не передается, submitter требует его | src/run_cycle.py:2204-2211, src/live/polymarket_submitter.py:273-293 | Реальные ордера будут блокироваться как limit_price_required. Деньги спасены, прибыль тоже.

2 | Самый реальный edge, structural cross-market arbitrage, принудительно monitor_only | src/strategies/structural_monitor.py:1291-1311, src/agents/validation_agent.py:167-174 | Бот находит потенциально ценные связки, но не исполняет их.

3 | Fee model устарел/опасно занижен для V2/fee-enabled рынков | src/clients/polymarket_constraints.py:85-90, 144-175, src/validation/expected_value.py:401-418 | EV и shadow PnL могут быть фейково положительными.

4 | Batch REST microstructure не является executable alpha | src/ingest/polymarket_ingestor.py:313-376, src/clients/polymarket_client.py:307-339 | Сигналы по orderbook/spread/momentum устаревают до исполнения.

5 | GTC ордера без настоящего lifecycle/cancel/replace опасны | src/live/polymarket_submitter.py:531-539, 627-635, 651-663 | Если включить live без lifecycle, бот может оставить stale quotes и быть picked off.

6 | Risk layer не знает реальных позиций и PnL | src/live/safe_adapter.py:77-171, src/live/order_manager.py:86-127 | Лимиты считаются по attempted exposure в одном цикле, не по реальному inventory.

7 | Shadow PnL слишком оптимистичен | src/validation/shadow_pnl.py:346-366, 697-781 | Fill price = reference price, fee = 0, slippage = 0. Бумага терпит всё, рынок нет.

8 | Evidence показывает: live submissions = 0, forecast probabilities = 0, EV-positive candidates = 0 | derived/cycle_summaries.json, ledgers/decision_journal.jsonl | Текущий deploy не доказывает прибыльность. Он доказывает, что observability умеет писать файлы.

Polymarket по документации поддерживает GTC/GTD/FOK/FAK ордера; GTC resting orders остаются в книге до fill/cancel, post-only нужен, чтобы гарантировать maker execution, а FOK/FAK исполняются немедленно против resting liquidity. Для стратегии это критично: нельзя путать “увидел mispricing” и “успел безопасно исполнить”.

Комиссии Polymarket тоже нельзя моделировать как плоские 4 bps: docs описывают taker fee как fee = C × feeRate × p × (1 - p), makers не платят, takers платят, параметры зависят от рынка и queryable per market. При feeRate=0.04 и цене p=0.5 это 2% от notional, то есть 200 bps, а не 4 bps. Вот так маленькая “константочка” превращает backtest в сказку для взрослых.


2. Как устроен бот


Архитектурно pipeline такой:

Discovery / ingestion

Pull Gamma markets/events через REST: src/clients/polymarket_client.py:228-244.

Для каждого market bundle последовательно тянет trades, CLOB market info, order book, midpoint, price, spread: src/ingest/polymarket_ingestor.py:313-376.

Ошибки API глотаются в _safe_call() и превращаются в default: src/ingest/polymarket_ingestor.py:204-208.

Feature extraction

parse_scenario_snapshot() строит reference_price, spread, dislocation, parity gap, orderbook imbalance, trade pressure, short-term momentum: src/signals/scenario_parser.py:366-446.

Важная проблема: dislocation_bps сравнивает CLOB midpoint с market.outcome_prices[0], а parity gap считает sum(outcome_prices)-1, то есть использует Gamma/outcome prices, не обязательно текущий executable CLOB bid/ask: src/signals/scenario_parser.py:383-388.

Rule-based hypothesis generation

hypothesis_engine генерирует rule families:

spread_dislocation_mean_reversion

orderbook_imbalance_reversion

liquidity_vacuum_dislocation

momentum_exhaustion_reversal

outcome_parity_mispricing

Направление trade выводится простыми правилами: src/signals/hypothesis_engine.py:96-121.

Пороговые правила статические/ручные: src/signals/hypothesis_engine.py:229-352.

Structural monitor

Ищет отношения между рынками: exact/near equivalent, complementary, timeframe ladder, threshold ladder, comparator split, subset/superset: src/strategies/structural_monitor.py:96-105.

Считает structural opportunity, leg plan, pair edge, fill confidence, recommended notional: src/strategies/structural_monitor.py:1291-1361.

Но все эти rows имеют monitor_only=True и пустой trade_side: src/strategies/structural_monitor.py:1291-1295.

Validation/governance

monitor_only не может попасть в promote: src/agents/validation_agent.py:167-174, src/agents/coordinator.py:134-152.

Live safety проверяет enable/kill switch/allowlist/notional/freshness/dedup/exposure: src/live/safe_adapter.py:77-171.

Execution

Defaults безопасные: live off, kill switch on, paper mode, dry-run on: src/run_cycle.py:77-100.

Batch microstructure families прямо помечены как live-ineligible для live_canary: src/run_cycle.py:168-174.

Если live включить, ExecutionRequest собирается без limit_price: src/run_cycle.py:2204-2211.

Submitter требует limit_price: src/live/polymarket_submitter.py:273-293.

Feedback / shadow PnL

Shadow observation записывает simulated fill по reference_price, с нулевой комиссией и slippage: src/validation/shadow_pnl.py:346-366.

Markouts считаются по будущим observed prices, но без реального fill/cost/queue: src/validation/shadow_pnl.py:697-781.


3. Откуда берется edge


3.1. Реальный потенциальный edge: structural cross-market arbitrage

Это самая ценная часть репозитория.

Гипотеза: Polymarket часто имеет несколько рынков, выражающих связанную или почти связанную ставку: same question через разные timeframes, thresholds, complementary outcomes, subset/superset, comparator split. Если цены нарушают логические constraints, можно построить pair/basket trade.

Почему это реально: такие inefficiencies в prediction markets возможны, потому что liquidity fragmented, участники торгуют отдельные questions, а не глобальный claim graph. Это не магия, это арбитраж человеческой невнимательности, древнейший renewable resource.


Где в коде:

Relation families: src/strategies/structural_monitor.py:96-105.

Structural opportunity fields: src/strategies/structural_monitor.py:1291-1361.

Fill simulation для pair: src/strategies/structural_arb_monitor.py:192-328.

Multi-leg fill simulator: src/sim/fill_simulator.py:622-754.

Проблема: этот edge не монетизируется. monitor_only=True, trade_side="", validation caps to monitor. То есть бот видит, но не действует.


3.2. Возможный, но слабый edge: spread/dislocation mean reversion

Гипотеза: если CLOB midpoint сильно расходится с Gamma outcome price или peer-derived reference, можно купить cheap side / продать rich side.


Почему слабый сейчас:

Gamma outcome price может быть stale или не executable.

Spread in bps на low-price contracts взрывается.

Нет гарантии fill по midpoint.

Нет корректной комиссии/market impact.

Evidence: в latest sample встречались rows с reference_price=0.0005, spread_bps=20000. Такие bps выглядят впечатляюще только до момента, когда кто-то вспоминает, что нельзя платить аренду “бипсами на неликвидном хвосте”.


3.3. Возможный, но пока подозрительный edge: orderbook imbalance reversion

Гипотеза: сильный imbalance + spread → mean reversion.


Evidence из shadow observations:

orderbook_imbalance_reversion 30m: n=102, mean -54.38 bps, win rate 8.82%.

2h: n=98, mean -46.51 bps, win rate 13.27%.

Это до реальных fees/slippage/queue. То есть current evidence говорит не “edge”, а “плата за обучение рынка за ваш счёт”.


3.4. Momentum exhaustion / liquidity vacuum


Evidence:

momentum_exhaustion_reversal 30m: mean +79.86 bps, win rate 13.21%.

spread_dislocation_mean_reversion 30m: mean +164.20 bps, win rate 40.54%.

liquidity_vacuum_dislocation 30m: mean +149.39 bps, win rate 42.86%, но sample всего n=7.

Это не production-grade доказательство. Положительный mean при очень низком win rate и огромных min/max часто означает tail artifact, stale price artifact или low-price denominator artifact.


3.5. Forecast/probability model

Сейчас это не полноценная модель вероятности исхода.


Где:

Labels строятся из будущего reference_price, а не из resolved outcome: src/forecast/dataset.py:74-125, src/forecast/labels.py:66-100.

Hybrid model — deterministic residual around market prior с ручными весами: src/forecast/hybrid_model.py:22-38, 65-77, 101-116.

Forecast eval сравнивает prior vs hybrid по future-price labels: src/validation/forecast_eval.py:187-236.


Evidence: во всех 7 cycles:

advisory_forecast_probability_available_count = 0

ev_counterfactual_ev_positive_candidates = 0

Вывод: сейчас forecast layer не является источником monetizable edge.


4. Где стратегия слаба


4.1. Mispricing определяется не через executable prices

parse_scenario_snapshot() считает:

reference_price = midpoint

dislocation_bps = midpoint vs first_outcome_price

outcome_parity_gap_bps = sum(outcome_prices)-1


Где:

src/signals/scenario_parser.py:371-388

Проблема: для торговли важны bid/ask/depth, а не midpoint и не Gamma outcome price. Midpoint — это не fill price. Outcome prices могут быть stale. А parity gap по outcome_prices может быть красивой арифметикой, не executable arbitrage.


Fix: считать opportunity только через executable book:

для buy leg использовать asks;

для sell leg использовать bids;

учитывать depth до target notional;

считать worst-case fill и residual unwind.


4.2. Низкие цены ломают bps-метрики

_spread_to_bps() делит spread на reference price:

src/signals/scenario_parser.py:217-220

При price=0.0005 и spread 0.001 получается 20000 bps. Формально верно, practically useless. На таких хвостах:

tick size огромен относительно цены;

min order может не пройти;

fee/slippage/queue доминируют;

малое движение цены дает гигантский bps.


Fix: ввести absolute probability edge filter:

min price floor, например не торговать ниже 0.02/0.03 без отдельной tail strategy;

edge в probability points, not only bps;

tick-normalized edge;

executable edge after full book walk.


4.3. Trade direction слишком примитивный

_infer_trade_side():

spread dislocation: buy if dislocation < 0 else sell

imbalance: sell if buy-side imbalance > 0 else buy

momentum exhaustion: sell if momentum > 0 else buy


Где:

src/signals/hypothesis_engine.py:96-121

Это может работать как research heuristic, но не как live edge. Нужны:

regime filters;

event proximity;

market category;

liquidity tier;

last-trade recency;

volatility;

resolution-source risk;

conditional orderbook state.


4.4. Нет настоящего entry/exit framework


Сейчас есть “войти”, но нет полноценного:

exit signal;

take profit;

stop loss;

max holding period;

resolution-aware close;

inventory unwind;

portfolio-level hedge.

Shadow PnL считает markouts, но live execution не имеет системной стратегии выхода. Это классическая ловушка: “мы купили, потому что сигнал”, дальше философия и молчание.


4.5. Sell signals не inventory-aware


Submitter для sell проверяет conditional token balance:

src/live/polymarket_submitter.py:386-389

Но strategy свободно генерирует trade_side="sell". Если у вас нет outcome tokens, sell blocked. Это снижает monetization и искажает expected opportunity count.


Fix: signal generation должен знать inventory:

если нет token inventory, sell-side signal либо запрещен, либо превращается в complementary buy, если это экономически эквивалентно и разрешено;

structural arb должен строить executable basket с доступным collateral/token state.


4.6. Модель “вероятности” не является вероятностью события

Labels из future reference price — это short-horizon markout, не true probability. Это может быть полезно, но тогда надо честно называть модель short_horizon_price_model, а не forecast_probability.


Где:

src/forecast/dataset.py:100-123

src/forecast/labels.py:66-100

Impact: бот может купить “undervalued outcome”, когда на самом деле модель предсказывает micro markout, а не terminal probability.


5. Где код может ломать прибыльность


[TABLE]

Проблема | Где именно | Почему это проблема | Влияние на PnL/риск | Критичность | Исправление

limit_price не передается в live request | src/run_cycle.py:2204-2211 | Submitter требует limit_price, иначе limit_price_required | Live submit блокируется. Реальной торговли нет даже при включении live | P0 | Добавить price selection: best bid/ask, adverse tick, max slippage. Передавать limit_price в ExecutionRequest.

Submitter требует limit_price | src/live/polymarket_submitter.py:273-293 | Это правильно для limit order, но upstream не готов | Блокировка всех live orders | P0 | Интегрировать limit price в hypothesis metadata и execution request.

Legacy SDK / CLOB V2 migration risk | pyproject.toml:6-8, src/live/polymarket_submitter.py:531-539, 597-603 | Repo использует py-clob-client, nonce, old order assumptions; docs требуют V2 SDK после cutover | После 28 Apr 2026 live может полностью перестать работать | P0 | Перейти на py-clob-client-v2, убрать nonce/feeRate assumptions, обновить constructor/order args, протестировать V2 preprod.

Fee model устарел | src/clients/polymarket_constraints.py:85-90, 144-175 | Код не парсит V2 fd.r/fd.e/fd.to и feeSchedule; fallback = 4 bps | EV завышается, taker trades выглядят прибыльными “на бумаге” | P0/P1 | Реализовать V2 fee parser; использовать SDK fee-adjusted calculations; хранить fee paid from fills.

get_clob_market_info() потенциально ходит не в актуальный endpoint | src/clients/polymarket_client.py:310-322 | Current docs описывают /clob-markets/{condition_id} и fields mos/mts/fd; код вызывает /markets/{condition} | Может получать неполный/старый payload, терять fees/tick/min size | P1 | Перевести на documented getClobMarketInfo / /clob-markets/{condition_id}.

Не парсятся V2 mos/mts/fd | src/clients/polymarket_constraints.py:60-68, 85-90 | Extractors ждут minimum_tick_size, min_order_size, taker_base_fee | Execution может блокироваться book_unavailable; fee/min size неверны | P1 | Добавить aliases: mts, mos, fd.r, feeSchedule.

REST polling вместо event-driven book | src/ingest/polymarket_ingestor.py:331-340, src/clients/polymarket_client.py:307-339 | Последовательные REST calls по token_id | Quote stale до момента исполнения | P1 | WebSocket market channel, local orderbook, sequence gap handling, quote receive timestamp. Polymarket docs прямо рекомендуют WebSocket вместо REST polling для latency-sensitive MM.

Freshness window = 300 seconds | src/run_cycle.py:168, 2162-2183 | 5 минут для microstructure — это не freshness, это археология | Бот может исполнять stale quotes | P1 | Для live: max age 1-3s для taker, 250-1000ms для maker quote decision; source timestamp = book receive time.

market_snapshot_ts берется из market.updated_at, не из quote receive time | src/ingest/polymarket_ingestor.py:361-363 | Gamma market update не равен CLOB book freshness | Safety gate может пропустить stale book | P1 | Добавить book_received_ts, midpoint_received_ts, trades_received_ts; freshness по каждому source.

Structural edge monitor-only | src/strategies/structural_monitor.py:1291-1295, src/agents/validation_agent.py:167-174 | Самая ценная часть не исполняется | Opportunity cost, нет monetization | P1 | Построить structural executor: multi-leg plan, atomic-ish FAK/FOK, hedge/unwind residuals.

GTC only, post_only=False | src/live/polymarket_submitter.py:531-539, 627-635, 651-663 | GTC может остаться в книге; post_only=False может стать taker | Stale quote risk, fee/adverse selection | P1 | Для taker capture использовать FAK/FOK; для maker использовать post-only + GTD short expiry + cancel/replace.

Нет настоящего cancel/replace loop | src/live/polymarket_executor.py:387-464 | После submit есть immediate reconcile, но нет lifecycle daemon | Открытые ордера могут жить после потери edge | P1 | Persistent order supervisor: user websocket, cancel stale, cancel on regime/position breach, cancelAll on error.

RuntimeControlPlane существует, но не интегрирован как live loop | src/run_cycle.py:2113-2121, src/live/runtime_control_plane.py:80-105 | In-memory control plane в одном cycle не заменяет runtime order manager | Дедуп/heartbeat/cancel guard не работают полноценно | P1 | Запустить отдельный runtime service с persistent state и WebSocket user channel.

OrderManager in-memory only | src/live/order_manager.py:86-127 | После restart все open orders забыты | Duplicate/stale orders, incorrect exposure | P1 | SQLite/Postgres ledger: orders, fills, positions, balances, cancel intents.

Duplicate guard только внутри одного цикла | src/run_cycle.py:2122, 2248-2250 | Следующий cycle может снова поставить тот же ордер | Stack duplicated orders | P1 | Cross-cycle dedup по persistent open orders + client_order_id strategy.

Shadow PnL ignores costs | src/validation/shadow_pnl.py:346-366 | fee_notional=0, spread_slippage_bps=0, fill=reference | Overstates edge | P1 | Применить same fill simulator для всех shadow trades; store executable/blocked/cost-adjusted markouts.

Feedback score слишком чувствителен к mean markout | src/validation/feedback.py:80-90 | 0.5 + mean_markout_bps / 100 быстро saturation; low sample risk | Wrong family promotion/suppression | P2 | Robust stats: median, trimmed mean, bootstrap CI, min N, price buckets.

_safe_call глотает API failures | src/ingest/polymarket_ingestor.py:204-208 | Системный API fail выглядит как пустые данные | Silent data degradation | P2 | Логировать error type/rate; circuit breaker per endpoint.

Momentum может зависеть от порядка trades | src/signals/scenario_parser.py:400-421 | Использует trade_prices[0] и [-1] без явной сортировки по timestamp | Direction может быть reversed | P2 | Сортировать trades по timestamp, ограничить window, reject missing timestamps.

Storage без file locks | src/storage.py:251-256, 466-496 | Concurrent cycles могут interleave/lost-update | Corrupt evidence/feedback/gates | P2 | File lock или SQLite transactional writes.

Governance daily drawdown не подключен к real PnL | src/agents/coordinator.py:300-305 | Drawdown guard есть концептуально, но нет real PnL input | Loss stop может быть фикцией | P1/P2 | Realized/unrealized PnL ledger feeding governance.


6. Топ возможностей для роста PnL


[TABLE]

Возможность | Гипотеза | Механизм роста прибыли | Сложность | Ожидаемый эффект | Риски

Structural multi-leg executor | Самый реальный edge — cross-market logical mispricing | Исполнять pair/basket opportunities с book-walk, FAK/FOK, residual unwind | Высокая | Высокий: unlock текущего monitor-only alpha | Partial fill, stale leg, semantic false equivalence

V2 migration + correct fee engine | Сейчас fee/API layer может быть устаревшим | Correct fee, SDK, order format, pUSD/collateral readiness | Высокая, срочная | Не рост, а условие выживания live | Migration bugs, downtime, endpoint changes

Event-driven market data | REST snapshots слишком медленные | WebSocket local book, sequence gaps, quote timestamp, latency SLO | Средне/высокая | Уменьшит stale execution и false signals | WS disconnects, sequence handling complexity

Real order lifecycle supervisor | GTC без cancel loop токсичен | Cancel/replace, GTD expiry, post-only maker, FAK/FOK taker, cancelAll | Высокая | Сильно снижает tail losses | Cancel failure, race conditions

Cost-adjusted shadow PnL | Current shadow PnL optimistic | Same simulator для shadow, fees/slippage/min size/depth | Средняя | Быстро уберет ложные positive families | Overfitting to simulator

Family-level gating by robust evidence | Evidence уже показывает weak/negative families | Отключить orderbook imbalance до positive CI; bucket by liquidity/price/category | Низкая/средняя | Быстро уменьшит потери | Можно отключить rare true edge

Inventory-aware strategy | Sell signals часто non-executable без tokens | Position ledger, complementary buys, inventory skew | Средняя | Больше executable signals, меньше блокировок | Inventory accumulation

Maker strategy / liquidity rewards | Makers не платят fees; есть rebates in some markets | Two-sided quoting with fair value, inventory skew, post-only | Высокая | Может стать отдельным revenue stream | Adverse selection, competition, reward rules

Resolution-aware forecast model | Future midpoint ≠ terminal probability | Labels by resolved outcomes + news/oracle/source features | Высокая | Улучшит true probability edge | Sparse labels, slow feedback

Semantic claim graph expansion | Fragmented markets create relation edge | Better NLP/claim canonicalization, threshold/timeframe logic | Средняя | Больше structural candidates | False relation = direct loss

Polymarket market-maker docs прямо выделяют практики, которые сейчас должны быть hard requirements: cancel stale quotes, use GTD around events, use WebSocket instead of polling REST, check token balances/inventory, price guards, cancelAll on breaches, and user-channel fill monitoring. Это не “nice to have”, это минимальная гигиена, как мыть руки после работы с CLOB.


7. Technical debt и риски


7.1. Production readiness

Оценка: 3/10.


Плюсы:

Хорошие safety defaults: live off, kill switch on, dry run on.

Есть decision journal, shadow observations, observability artifacts.

Evidence bundle сообщает 590 passed по lint/test/build.

Batch-live-ineligible families заблокированы для live canary: src/run_cycle.py:168-174.


Минусы:

Live execution не проходит из-за limit_price.

Нет persistent order/position ledger.

Нет true fill/PnL model.

Нет full lifecycle service.

V2 migration не готова.


7.2. Quant/research readiness

Оценка: 5/10.


Плюсы:

Structural relation logic интересная.

Есть simulator for pair fills.

Есть shadow markout framework.


Минусы:

Shadow PnL не cost-adjusted.

Forecast labels не terminal outcome.

Low-price artifacts не отфильтрованы.

Нет robust statistical acceptance criteria.


7.3. Observability

Оценка: 6.5/10.


Плюсы:

Evidence bundle содержит cycles, decision journal, shadow observations.

Есть enriched schema: market context, orderbook/probability/EV fields.

Хорошо видно, что live не торговал.


Минусы:

Нет real order/fill/PnL observability.

Нет latency metrics per endpoint/source.

Нет API error histogram, stale quote rate, fill rejection reasons by endpoint.

guard_tripped=True во всех cycles, но не хватает business-level explanation dashboard.


7.4. Testing gaps


Evidence bundle сообщает:

targeted tests: 105 passed

full lint/test/build: 590 passed


Это хорошо, но missing:

exchange integration tests against V2 staging;

property tests for fee formula;

replay tests with historical orderbook updates;

concurrency/storage tests;

partial-fill structural arb tests with race conditions;

kill-switch/cancelAll end-to-end tests;

websocket disconnect/reconnect tests;

PnL reconciliation tests.


8. Приоритизированный roadmap улучшений

P0 — перед любым live capital

CLOB V2 migration

Replace py-clob-client with py-clob-client-v2.

Update order creation fields.

Remove nonce/feeRate assumptions.

Parse fd, mos, mts, feeSchedule.

Test against V2 preprod.

Docs say legacy package stops after April 28 cutover, no backward compatibility.

Fix limit_price pipeline


Add price selection module:

taker buy: best ask + allowed slippage tick;

taker sell: best bid - allowed slippage tick;

maker buy/sell: post-only near fair with inventory skew.

Add limit_price to ExecutionRequest.

Disable or hard-block all microstructure live trades until event-driven data exists

Current block in src/run_cycle.py:168-174 is correct. Keep it.

Correct fee/cost model

Use Polymarket V2 fee formula/SDK.

Store real fee from fills.

Replace flat fallback 4 bps as default gate.

Persistent order/position ledger

SQLite is enough initially.

Tables: orders, fills, positions, balances, cancels, markouts, realized PnL.

P1 — before scaling beyond canary

Order lifecycle service

User WebSocket fill monitoring.

Cancel stale orders.

Cancel all on heartbeat loss, sequence gap, position breach.

GTD expiry for event-risk markets.

Cost-adjusted shadow PnL

Apply fill simulator to every candidate.

Record blocked due min size/depth/fee/slippage.

Bucket by price/liquidity/category/family.

Structural arb execution design

Start only with exact complementary/equivalent pairs.

Require high semantic confidence.

Execute as FAK/FOK where possible.

If leg 1 fills and leg 2 fails, automatic unwind.

Family gating from evidence

Disable orderbook_imbalance_reversion until positive robust CI after costs.

Add min sample thresholds and confidence intervals.

P2 — profitability expansion

Resolution-aware model


Separate:

terminal probability model;

short-horizon markout model;

execution/fill model.

Do not call all three “probability”. The market already has enough confusion without naming debt.

Claim graph expansion

Improve threshold/timeframe/subset logic.

Add contradiction detection.

Add resolution authority compatibility.

Maker/rebate strategy

Only after lifecycle/inventory is solid.

Post-only + inventory skew + cancel stale.

Track reward eligibility separately from trading PnL.


9. Что проверить в первую очередь вручную

CLOB V2 compatibility

pyproject.toml still uses legacy py-clob-client.

Verify whether current live endpoint accepts repo’s order format after 28 Apr 2026.

Fee parsing

Pull live getClobMarketInfo(conditionID).

Confirm fields: fd, feeSchedule, mos, mts.

Compare code-estimated fee vs SDK-estimated/actual fee.

Limit price bug

Create a fake promoted hypothesis in dry-run live_canary.

Confirm execution blocks with limit_price_required.

Then patch and assert payload includes limit_price.

Book freshness

Compare market_snapshot_ts vs actual CLOB book receive time.

Any live decision using Gamma updated_at as quote freshness should be rejected.

Order type behavior

Check whether current strategy wants taker capture or maker quoting.

If taker: use FAK/FOK semantics.

If maker: use post-only/GTD and cancel loop.

Open order recovery

Simulate process restart after submit.

Confirm bot can reconstruct open orders from exchange.

Today, in-memory OrderManager loses state.

Sell-side feasibility

For every trade_side=sell, verify token balance.

If no inventory, convert to equivalent buy if possible or block at signal generation.

Low-price artifacts

Manually inspect candidates with reference_price < 0.02.

Compute absolute edge in probability points and executable depth.

Most will probably vanish. The glamour of 20000 bps is a financial hallucination.

Structural pair sanity

Take top exact-equivalent/complementary pairs.

Verify semantic relation manually.

Walk live book on both legs.

Compute worst-case after fees and partial fill.

Shadow PnL reconciliation


Recompute shadow markouts with:

ask/bid fill;

taker fee;

min order;

full spread;

slippage reserve.

Compare before/after family ranking.


10. Где бот, вероятнее всего, уже сейчас теряет деньги


Тонкий момент: по evidence bundle текущий observe deploy, похоже, не теряет реальные деньги, потому что:

execution mode = paper;

dry-run = true;

live submissions = 0;

live allowed = 0;

promoted only first cycle: 181, but live blocked;

all 7 cycles show executions_submitted = 0.

То есть текущий production observe скорее теряет не капитал, а время, электричество и веру человечества в слово “AI”.


Если же включить live без P0 fixes, наиболее вероятные источники убытков:

Taker fees недооценены

Код использует fallback 4 bps.

Реальные fee-enabled рынки могут иметь fee hundreds of bps around 50% probability.

Это убьет почти любой micro edge.

Orderbook imbalance family уже выглядит отрицательной

30m mean -54.38 bps, win rate 8.82%.

2h mean -46.51 bps, win rate 13.27%.

Это до fees/slippage.

Stale GTC orders

GTC + no lifecycle + post_only false = можно стоять в книге после исчезновения edge.

Это рецепт “быть ликвидностью для того, кто знает больше”.

Low-price / wide-spread artifacts

Evidence содержит candidates с reference_price=0.0005, spread_bps=20000.

Такие signals могут выглядеть огромными в bps, но быть non-executable или dominated by tick/min size.

Shadow PnL фальшиво красив

Fill = reference price.

Fee = 0.

Slippage = 0.

Реальный CLOB так не работает, потому что рынок, в отличие от тестов, не обязан быть вежливым.

Structural opportunities не торгуются

Это не прямой loss, но opportunity cost.

Самый качественный edge сейчас превращается в telemetry.

Sells блокируются без inventory

Strategy emits sell side.

Submitter требует conditional token balance.

Значит часть “opportunities” не executable.

Forecast layer не дает edge

Evidence: forecast probability available = 0.

EV-positive candidates = 0.

Значит текущий decision layer в основном rule/scoring, не model-driven expected value.

Финальный вердикт

Где edge?В structural semantic/cross-market relations. Частично в carefully filtered spread/liquidity dislocations, но это пока не доказано after cost.

Насколько edge реален?Structural edge реален как гипотеза. Microstructure edge на текущей batch REST архитектуре слабый и, вероятно, не executable.

Что ломает прибыльность?Fees, stale quotes, no lifecycle, no inventory, optimistic shadow PnL, low-price bps artifacts, V2 API drift.

Какие ошибки съедают PnL?Главные: missing limit_price, wrong/old fee parsing, GTC without cancel, no persistent order/position state, shadow fill fantasy.

Что даст наибольший прирост?Не “добавить еще AI”, этот традиционный ритуал сожжения бюджета. Самый большой прирост даст: V2 migration, correct fee/fill engine, event-driven book, order lifecycle, structural multi-leg executor, robust shadow PnL gating.
