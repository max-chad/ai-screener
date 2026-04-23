# External analytical review appendix extract

Source: uploaded `Поправлю_один_факт_из_прошлого_ответа__чтобы_не_изображать_из_себя.docx` extracted to plain text on 2026-04-23.

This file preserves the second-part analytical appendix and fact correction as source material for planning/reference. It is intentionally kept close to the source so no thesis is lost before synthesis.

---

Поправлю один факт из прошлого ответа, чтобы не изображать из себя брокера с амнезией. По текущей официальной документации Polymarket, cutover на CLOB V2 запланирован на 28 апреля 2026 около 11:00 UTC, после go-live обратной совместимости не будет, collateral меняется на pUSD, а открытые ордера во время cutover будут wiped. То есть migration-риск абсолютно реален, просто он не “уже вчера”, а буквально на носу. 

Ниже обещанный appendix. Самое жесткое наблюдение заранее: репо не HFT-бот. Это batch screener с canary-submitter’ом. Рынок, к сожалению, не вознаграждает за красивые названия файлов.

A. Severity-ranked bug list с path:line

1. S0. Архитектура убивает любые microstructure/HFT-гипотезы по определению

Где:
deploy/systemd/ai-screener-cycle.timer:2-9
src/run_cycle.py:47-55, 830
src/signals/hypothesis_engine.py:216-323
src/ingest/polymarket_ingestor.py:45-62
src/clients/polymarket_client.py:61-64, 83-98

Почему это проблема:
Таймер запускает цикл раз в 5 минут. При этом live-families включают чисто микро- и квазимикроструктурные штуки:
spread_dislocation_mean_reversion, orderbook_imbalance_reversion, liquidity_vacuum_dislocation, momentum_exhaustion_reversal.
Одновременно collect_market_bundle() для типичного 2-token market делает примерно:

get_trades

get_clob_market_info

для каждого token: get_book, get_midpoint, get_price, get_spread

Это около 10 REST-чтений на рынок. При market_limit=50 у вас уже сотни последовательных GET на цикл.

Как влияет на PnL/риск:
Любая гипотеза, основанная на orderbook imbalance, краткосрочном momentum или liquidity vacuum, к моменту submit уже тухлая.
Это не latency edge. Это batch-processing с претензией на microstructure vocabulary.

Критичность: критическая.

Как исправить:
Есть только два честных варианта:

либо выключить microstructure families в batch-mode,

либо строить отдельный event-driven WS/live engine.

Минимальный быстрый фикс: в batch/live-canary оставить только более медленные family вроде oracle_lag_update_lag, cross_market_coupling_divergence, catalyst_to_price_lag_window, outcome_parity_mispricing.

---

2. S0. Resting-order path в live-контуре операционно сломан

Где:
src/live/polymarket_submitter.py:530-538, 551-618
src/live/polymarket_executor.py:272-324
src/live/ в целом: нет heartbeat / market WS / user WS / cancel / open-order manager
deploy/systemd/ai-screener-cycle.timer:2-9

Почему это проблема:
Submitter умеет только GTC.
Он шлет post_only=False.
В коде нет:

heartbeat

user-channel fills

market-channel quotes

cancel/replace

cancel-all

open-order ledger

По официальным docs, GTC/GTD это resting orders, post-only нужен для гарантированного maker-behavior, live orderbook/fills надо вести через WebSocket market + user channels, а без валидного heartbeat open orders авто-отменяются примерно через 10 секунд с буфером до 5 секунд. Docs еще и прямо советуют cancel stale quotes и use GTD for events. 

Как влияет на PnL/риск:
Если venue ведет себя по docs, ваш supposedly-resting GTC order живет максимум около 10-15 секунд, а цикл у вас раз в 300 секунд. То есть duty cycle в книге примерно 3-5%. Для maker/rebate/reward-механики это почти ноль.
Если же later кто-то добавит heartbeat, но так и не добавит open-order dedupe/cancel, то следующий цикл начнет насыпать новые client-order-id и получит stacking/duplicate exposure.

Критичность: критическая.

Как исправить:
Нужен настоящий order-management слой:

heartbeat watchdog

market WS + user WS

cancel/replace

cancel-all kill switch

open-order registry

GTD/post-only default для resting path

---

3. S0. Лучший edge найден, но намеренно не допускается до live

Где:
src/strategies/structural_monitor.py:1267-1305
src/agents/validation_agent.py:167-174
src/live/polymarket_executor.py:67-73
src/run_cycle.py:1044-1049

Почему это проблема:
Structural monitor строит действительно ценные opportunities с leg_plan, executable telemetry, recommended notional и relation-aware logic. Но они помечаются как monitor_only=True, а validation agent специально режет их до monitor/reject.
Даже если бы вы сняли этот флаг, live executor принимает только одну ногу: market_id, token_id, side, notional.

Как влияет на PnL/риск:
Главный edge репо остается на бумаге.
Самая сильная часть research stack не монетизируется вообще.

Критичность: критическая.

Как исправить:
Ввести ExecutionPlan / multi-leg request:

несколько leg-ов

sequencing

hedge ordering

partial-fill unwind policy

promote structural rows в live только через этот planner

---

4. S0. Cost model в feedback/forecast занижает реальную taker-стоимость на порядок и больше

Где:
src/run_cycle.py:60
src/validation/feedback.py:39-50, 85-119
src/validation/forecast_eval.py:72-86, 107-154
src/live/polymarket_submitter.py:328-333

Почему это проблема:
В feedback и forecast-eval cost задан как flat 4 bps.

feedback_fee_bps: float = 4.0

_markout_bps(..., fee_bps) просто вычитает константу

forecast_eval(... cost_bps=4.0) делает то же самое в симуляции

Но реальная fee model у Polymarket другая: maker fee = 0, taker fee зависит от категории рынка и считается как
fee = C × feeRate × p × (1 - p).
В пересчете на traded notional это примерно feeRate × (1 - p). Для politics/finance/mentions/tech при feeRate = 0.04 это около:

200 bps на notional при p = 0.50

40 bps при p = 0.90

Код вычитает 4 bps. То есть near-mid он систематически недооценивает taker cost примерно в 10x-50x. И buy-side pre-check в submitter вообще требует только notional, без fee buffer. 

Как влияет на PnL/риск:
Это прямой источник fake alpha.

feedback summary завышает качество family/market

dynamic allowlist начинает любить то, что не переживает реальные fees

forecast acceptance становится слишком мягким

live buy sizing optimistic

Критичность: критическая.

Как исправить:
Один shared fee helper для:

feedback

forecast_eval

live submit pre-check

execution simulator

Он должен учитывать:

market category

maker/taker role

price level

fee-enabled vs fee-free market

explicit fee buffer для marketable buy

---

5. S1. Execution planner отсутствует, midpoint fallback управляет сделкой вместо стратегии

Где:
src/run_cycle.py:1044-1049
src/live/polymarket_submitter.py:566-593
docs/plans/2026-04-23-faithful-execution-cost-model-plan.md:79-82

Почему это проблема:
run_cycle не прокидывает limit_price.
Значит, submitter делает следующее:

берет midpoint

round-to-tick

считает size = notional / price

создает GTC order

отправляет post_only=False

Во внутреннем плане, кстати, прямо написано, что structural opportunities надо трактовать taker-first, через FOK/FAK, пока не существует maker strategy. А живой submitter умеет только GTC.
Официальные docs поддерживают GTC/GTD/FAK/FOK и post-only, с GTD expiration через now + 60 + N. 

Как влияет на PnL/риск:
Исчезает стратегия исполнения как таковая.

intended edge не связан с конкретной ценой входа

нет slippage guard

нет time-in-force discipline

симуляция и live расходятся по execution style

Критичность: высокая.

Как исправить:
ExecutionRequest должен включать:

limit_price

order_type

post_only

expiration_ts

strategy_family

expected_edge_bps

И submitter должен fail-closed, если planner не дал цену.

---

6. S1. Live path красный в тестах, и причина неприятно приземленная

Где:
src/live/polymarket_submitter.py:304-317

Что нашлось:
Я прогнал pytest. Результат:

298 passed

12 failed

Все 12 падений сидят в live submitter/executor тестах.

Почему это проблема:
_assert_balance_available() делает runtime-import py_clob_client.clob_types даже тогда, когда используется injected fake client.
Если пакета нет, функция падает на client_dependency_missing раньше, чем доходят проверки:

balance insufficient

conditional balance insufficient

order size below minimum

limit-price behavior

nonce behavior

retry behavior

То есть реальный dangerous path у вас в CI частично не проверяется.

Как влияет на PnL/риск:
Низкое доверие к live-коду.
Это не обязательно продовый дефект, если пакет установлен, но это очень плохой сигнал для контура, который и так самый рискованный.

Критичность: высокая.

Как исправить:
Убрать жесткий import из бизнес-логики.
Сделать BalanceParamFactory с fallback на простой protocol/object/dict при injected client.

---

7. S1. Inventory/risk hook есть, но в runtime он мертвый

Где:
src/live/polymarket_executor.py:142, 226
src/run_cycle.py:1079-1083
src/live/safe_adapter.py:17-49

Почему это проблема:
В executor предусмотрен balance_checker, но run_cycle его не передает.
Фактический live risk сейчас сводится к:

enabled

kill switch

allowlist

max order notional

Нет:

per-event cap

per-family cap

net inventory cap

existing open-order exposure

stale-data block

duplicate-order block

pre-catalyst no-trade window

Официальные market-maker docs рекомендуют size limits, price guards, kill switch и монитор fills через user channel. Здесь из этого по-настоящему есть только kill switch-пародия и лимит на крошечный notional. 

Как влияет на PnL/риск:
Сейчас вред сдерживается только тем, что бот торгует как испуганный хомяк:
max_order_notional=2, allocation_bankroll=10, executor_max_live_notional_per_cycle=5 в src/run_cycle.py:55, 61, 81-82.
Это маскирует проблему, а не решает ее.

Критичность: высокая.

Как исправить:
Нужен RiskManager, который читает:

текущие позиции

open orders

exposure by event/family

last data freshness

semantic risk flags

---

8. S1. “Probability model” у вас в значительной степени markout-model

Где:
src/forecast/hybrid_model.py:65-77, 135-156
src/forecast/labels.py:54-63, 66-99
src/validation/forecast_eval.py:72-86, 137-154

Почему это проблема:
realized_probability в labels строится из future journal reference_price, а не из final event resolution.
Hybrid model предсказывает market_prior + residual.
Forecast acceptance требует, чтобы hybrid был лучше baseline по brier/logloss и имел положительный simulated net pnl, причем baseline net pnl захардкожен в 0.0.

Как влияет на PnL/риск:
Система учится на “куда сдвинется price later”, а не на:

истину события

realized fill-adjusted PnL

Это полезно для markout research, но вредно, если вы называете это probability model и пускаете в runtime promotion.

Критичность: высокая.

Как исправить:
Разделить две задачи:

resolution_model для истинной вероятности события

execution_model для short-horizon monetizable edge

И не смешивать их метрики в одном acceptance-gate.

---

9. S1. Legacy integration сидит на очень коротком фитиле

Где:
pyproject.toml:1-8
src/live/polymarket_submitter.py:387-417, 480-527

Почему это проблема:
Репо пинит py-clob-client>=0.34.6,<0.35 и руками собирает auth/signature flow.
При этом актуальные docs уже ведут разработчиков в CLOB V2, официальный v2 client, новый collateral и новый order/signing flow. Docs еще отдельно говорят, что manual order prep сложен, и рекомендуют использовать официальный SDK. 

Как влияет на PnL/риск:
Очень близкий operational risk:

несовместимость после cutover

silent integration bugs

поломка order submission

неожиданное поведение around collateral and order fields

Критичность: высокая.

Как исправить:
Мигрировать до любых серьезных live-тестов.

---

10. S2. Multi-token bundles текут через first-token bias

Где:
src/ingest/polymarket_ingestor.py:73-98
src/signals/scenario_parser.py:66-95

Почему это проблема:
Top-level book/midpoint/price/spread/trades в bundle берутся из первого доступного token, а не из честной multi-token aggregation. Потом parser частично компенсирует это fallback-логикой, но не везде.

Как влияет на PnL/риск:
Искажение feature snapshot на multi-outcome / multi-token markets.

Критичность: средняя.

Как исправить:
Разделить:

primary_token_snapshot

bundle_aggregate_snapshot

И downstream-код заставить явно выбирать, что он использует.

---

B. PnL leakage map

1. Самая большая утечка уже сейчас: лучший edge не торгуется

Structural layer умеет находить реально ценные вещи, но live path их не исполняет.
Это не “может быть”. Это прямой opportunity cost.

2. Самая опасная бумажная прибыль: feedback/forecast cost model

Flat 4 bps при реальных taker-costs, которые near-mid легко превращаются в десятки и сотни bps, делает backtest/selection излишне оптимистичными. Это, вероятно, главный источник “бот выглядит прибыльным на бумаге”. 

3. Самая неприятная live-утечка: resting-order path без heartbeat/WS/cancel

Если current live path вообще что-то делает, он делает это очень коротко, плохо отслеживая собственную жизнь.
Maker/reward-логика в таком виде не существует как операционная реальность. Docs ожидают совсем другую дисциплину. 

4. Модельная утечка: markout вместо truth

Система награждает то, что двигает subsequent reference price, а не то, что лучше оценивает вероятность исхода или дает честный fill-adjusted PnL.

5. Near-term outage leakage: V2 cutover

Это не про alpha. Это про то, будет ли бот вообще торговать через несколько дней. 

---

C. Diff-level plan по рефакторингу

P0. Сразу, до любого real-submit

1. Отключить microstructure families в batch-mode.
В src/run_cycle.py или перед promotion-gate добавить жесткий denylist для:

spread_dislocation_mean_reversion

orderbook_imbalance_reversion

liquidity_vacuum_dislocation

momentum_exhaustion_reversal

2. Починить live tests.
В src/live/polymarket_submitter.py:

вынести создание balance params в отдельную функцию

убрать hard import из _assert_balance_available()

дать injected/fake client работать без py_clob_client

3. Убрать midpoint fallback.
ExecutionRequest без limit_price или ExecutionPlan должен блокироваться, а не “угадывать” цену через midpoint.

4. Заменить flat 4bps на venue-faithful cost helper.
Один helper должен использоваться в:

feedback.py

forecast_eval.py

polymarket_submitter.py

later risk_manager.py

P1. Следующий инженерный слой

5. Ввести OrderSpec / ExecutionPlan.
Новые поля:

limit_price

order_type

post_only

expiration_ts

expected_edge_bps

marketable: bool

strategy_family

6. Создать src/live/order_manager.py.
Он должен хранить:

OrderIntent

OpenOrder

FillEvent

CancelIntent

И уметь:

sync_open_orders()

dedupe_equivalent_order()

cancel_replace()

cancel_all_on_error()

7. Создать src/live/market_stream.py.
Подключить:

market WS

user WS

heartbeat loop

P2. Монетизация лучшего edge

8. Добавить multi-leg execution.
ExecutionRequest → ExecutionPlan с несколькими legs.
Structural monitor rows перестают быть monitor_only, но только после этого.

9. Развести modeling stack на два контура.

resolution_labels.py

markout_labels.py

И отдельно:

evaluate_resolution_model

evaluate_execution_model

10. Мигрировать на CLOB V2 / current SDK.
Это надо делать уже сейчас, не “после рефактора”, потому что календарь у людей существует, к сожалению. Docs прямо говорят мигрировать до cutover и использовать текущие SDK. 

---

D. Какие тесты написать первыми

1. Красный live-контур починить до green

test_submitter_with_injected_client_factory_does_not_require_py_clob_client

test_buy_balance_insufficient_branch_reachable_without_runtime_sdk_import

test_order_size_below_minimum_branch_reachable_without_runtime_sdk_import

2. PnL integrity tests

test_feedback_uses_dynamic_taker_fee_curve_not_flat_bps

test_forecast_eval_uses_market_specific_costs

test_buy_balance_check_includes_fee_buffer_when_order_is_marketable

3. Execution correctness tests

test_executor_rejects_missing_limit_price_without_execution_plan

test_submitter_supports_gtd_expiration

test_batch_mode_disables_microstructure_families

4. State management tests

test_missing_heartbeat_blocks_resting_order_mode

test_reconnect_sync_prevents_equivalent_resubmit

test_open_order_dedupe_by_market_token_side_price_band

test_cancel_replace_updates_local_order_state

5. Structural monetization tests

test_structural_plan_with_two_legs_executes_or_blocks_atomically

test_partial_fill_unwind_policy_applies_residual_penalty

test_monitor_only_structural_rows_can_promote_only_with_multileg_executor_available

6. Modeling split tests

test_resolution_labels_use_final_outcome_not_future_reference_price

test_markout_labels_remain_separate_from_resolution_labels

test_promotion_gate_consumes_execution_model_not_resolution_model_for_short_horizon_trades

7. Migration smoke tests

test_v2_sdk_create_and_post_order_smoke

test_v2_order_fields_match_current_docs

test_cutover_config_uses_current_collateral_and_auth_path

---

Bottom line

Если резать без сантиментов, то приоритеты такие:

Самый быстрый рост качества без большого рефактора:

1. выключить быстрые microstructure families в batch-mode

2. починить live tests

3. убрать midpoint fallback

4. заменить flat 4bps на реальную fee curve

Самый большой рост PnL потом:

1. multi-leg structural execution

2. order manager + WS + heartbeat

3. split между resolution model и execution model

Самый вероятный текущий диагноз:

research stack умнее, чем execution stack,

cost model слишком добрый к себе,

live-path не умеет либо удерживать quotes, либо контролировать их жизнь,

а лучшее, что бот находит, он вообще не торгует.

Самый прибыльный первый спринт здесь не “сделать бот быстрее”. Самый прибыльный спринт здесь: перестать измерять неправду как alpha и перестать исполнять идеи способом, для которого код не предназначен.
