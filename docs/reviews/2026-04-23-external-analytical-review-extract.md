# External analytical review extract

Source: uploaded `1.docx` extracted to plain text on 2026-04-23.

This file is a lightly normalized text extraction for planning/reference. It is intentionally preserved verbatim enough to retain every thesis from the source review.

---

1. Executive summary

Вердикт в одном абзаце.

Репозиторий хорошо умеет находить потенциально сильные structural и semantic opportunities, но почти не умеет монетизировать их в реальном Polymarket execution. Самая ценная часть системы живет в monitor-only контуре, а live-контур по сути сводится к одиночной GTC-заявке по midpoint, округленному к тику, без нормального order lifecycle, без cancel/replace-машины, без WebSocket/user-channel/heartbeat, без inventory control и без multi-leg execution. Итог неприятный, но ясный: бумажный edge здесь, скорее всего, заметно лучше реального PnL.

Что реально хорошо.

В коде есть сильный structural research layer: complementary bundles, strict-vs-loose ladders, executable-capacity scoring, semantic/rules divergence, resolution risk. Это не игрушка, там есть настоящая аналитическая работа.

Что плохо.

Этот edge намеренно заблокирован от промоута в live, а живые сделки идут из набора простых rule-based гипотез и упрощенного scoring. Модельный контур в основном учится на markout / future reference_price drift, а не на venue-faithful realized PnL и не на реальном исходе рынка.

Экзистенциальный внешний риск.

Репо сидит на legacy py-clob-client, а текущая официальная документация Polymarket уже ведет к CLOB V2 / v2 SDK / pUSD, с миграцией и изменениями order/signing flow. На 23 апреля 2026 это уже не абстрактный риск, а короткий фитиль до несовместимости.

---

2. Как устроен бот

2.1. Общая архитектура

Проект сам себя честно называет не “боевым HFT engine”, а lab/MVP:

pyproject.toml:1-8

Проект называется ai-screener, описание: “Polymarket inefficiency lab MVP”.

Там же зависимость: py-clob-client>=0.34.6,<0.35.

docs/runbooks/mvp-ops.md:135-149

Описаны режимы paper, live_canary dry-run и live_canary real-submit.

Это очень характерно: не полноценный production trader, а контролируемый canary-runner.

docs/plans/2026-04-23-faithful-execution-cost-model-plan.md:5-18

В документе прямым текстом сказано, что главный remaining gap - execution realism.

То есть авторы сами понимают, где у системы тонкое место.

2.2. Pipeline

Главный pipeline идет так:

src/signals/scanner.py:24-33

ingest → parse features → semantic annotation → claim graph → structural relations → hypotheses + structural monitor rows + semantic risk rows.

src/run_cycle.py:47-96

По умолчанию все очень консервативно:

kill_switch=True, max_order_notional=2, bankroll=10, execution_mode="paper", executor_dry_run=True.

И это важная деталь: репо из коробки почти само не верит своему live execution. И, честно говоря, у него есть причины.

---

3. Откуда берется edge

3.1. Настоящий edge №1: structural arbitrage / logical inconsistency detection

Самая сильная часть репо находится в structural-слое:

src/strategies/structural_monitor.py:584-593

_score_from_executable_capacity()

src/strategies/structural_monitor.py:605-621

Построение leg plans для pair/bundle structures

src/strategies/structural_monitor.py:674-690

Перебор admissible complementary bundles

src/strategies/structural_monitor.py:1001-1040

sell_complementary_bundle

src/strategies/structural_monitor.py:1043-1084

sell_rich_buy_cheap

src/strategies/structural_monitor.py:1091-1153

sell_strict_buy_loose для comparator/timeframe/subset ladders

src/strategies/structural_monitor.py:1267-1347

Богатая телеметрия: gap, template, recommended edge, fill ratio, viability reasons, leg assumptions

Это и есть настоящий интеллектуальный капитал репо. Здесь реально есть место для edge: логические несоответствия между связанными рынками, комплементарные наборы, strict/loose relationships.

3.2. Настоящий edge №2: executable structural screening, а не просто “теоретическая цена”

src/strategies/structural_arb_monitor.py:98-105

executable edge = displayed edge - spread - slippage - fee floor

src/strategies/structural_arb_monitor.py:192-328

simulate_structural_pair_fill() считает recommended notional, executable edge, fill confidence, viability, leg assumptions

Это очень хороший знак. Авторы хотя бы понимают, что displayed mispricing ≠ realizable PnL.

3.3. Настоящий edge №3: semantic/rules risk awareness

src/strategies/semantic_risk_monitor.py:28-85

src/semantics/resolution_risk.py:21-58

src/semantics/title_rules_divergence.py:60-85

Код умеет находить:

title/rules divergence

comparator conflicts

temporal mismatches

ambiguous semantics

revised data sensitivity

suspicious resolution-source exposure

Для prediction markets это ценно. Люди очень любят путать “как звучит вопрос” с “как будет резолвиться рынок”. Код хотя бы пытается быть умнее этой привычки.

3.4. Ложный edge: “forecasting”, которое на деле ближе к markout overlay

Вот здесь уже начинается менее приятная часть.

src/forecast/hybrid_model.py:22-38, 65-77

Prediction = market_prior + total_residual

src/forecast/labels.py:54-63, 66-99

realized_probability для labels берется как future journal reference_price, а не resolution outcome

src/validation/feedback.py:39-50, 85-119

markout считается через current_price/reference_price минус фиксированный fee_bps

src/validation/forecast_eval.py:72-86, 107-166

net PnL sim завязан на prediction vs prior и future realized reference_price, а baseline_net_pnl_bps = 0

То есть модельный слой в основном учится не на “истинной вероятности события”, а на локальном будущем price drift / markout.

Это не обязательно бесполезно. Но это не полноценная probability model и точно не то, что обычно хотят слышать под словами “оценка вероятностей”.

---

4. Где стратегия слаба

4.1. Лучший edge найден, но намеренно не торгуется

Это самая важная стратегическая слабость.

src/strategies/structural_monitor.py:1277-1282

Structural rows создаются с "monitor_only": True

src/agents/validation_agent.py:167-174

Любой monitor_only row может перейти только в monitor или reject, не в promote

Значит, самые содержательные structural opportunities никогда не доходят до live execution.

Это уже не “архитектурный нюанс”. Это центральный диагноз системы:

> Исследовательский мозг видит самый ценный edge, но торговый контур его не монетизирует.

Влияние на PnL: очень высокое

Критичность: критическая

Как исправить: превратить structural monitor rows в executable strategy class с multi-leg execution, hedging, sequencing и fail-safe unwind.

4.2. Live-гипотезы заметно слабее structural edge

Live-путь опирается на rule-based hypotheses:

src/signals/hypothesis_engine.py:81-106

_infer_trade_side() - эвристика

src/signals/hypothesis_engine.py:196-323

Семьи гипотез:

oracle_lag_update_lag

spread_dislocation_mean_reversion

cross_market_coupling_divergence

catalyst_to_price_lag_window

orderbook_imbalance_reversion

liquidity_vacuum_dislocation

momentum_exhaustion_reversal

outcome_parity_mispricing

Это полезный heuristic layer, но это не глубокая probability model и не серьезный microstructure engine.

Влияние: live торгует менее качественные идеи, чем умеет находить research-layer

Критичность: высокая

Как исправить: связать promotion/live-trading с structural viability и executable edge, а не только с простыми семействами гипотез.

4.3. Модель оптимизируется под markout, а не под монетизируемый PnL

src/run_cycle.py:113-132

_FAMILY_CONFIDENCE - ручные priors по family

src/run_cycle.py:389-419

confidence строится через score_hypothesis(...)

src/validation/feedback.py и src/forecast/*

target в основном future price drift / markout

Проблема в том, что система может начать любить сигналы, которые двигают reference_price, но не дают исполняемого PnL после spread/slippage/fill path.

Влияние: paper alpha > real alpha

Критичность: высокая

Как исправить: переучить feedback loop на realized trade PnL, fill-adjusted edge и, отдельно, на event resolution для probability-модели.

4.4. Structural sizing найден, но live не использует его

src/strategies/structural_monitor.py:1267-1347

structural контур считает recommended notional и leg assumptions

Но:

src/run_cycle.py:600

в metadata жестко прописывается "order_notional": "2"

src/run_cycle.py:1020, 1044-1049

live execution берет generic notional / single-leg request

То есть умный sizing найден в research-контуре, а в live-контуре выдается практически универсальная мелкая дубинка.

Влияние: недомонетизация edge, плохой scale-up

Критичность: средне-высокая

Как исправить: провести recommended notional / leg budgets из structural layer прямо в execution planner.

---

5. Где код может ломать прибыльность

5.1. Live execution - одиночный submitter, не multi-leg engine

src/live/polymarket_executor.py:67-73

ExecutionRequest содержит один market_id, один token_id, одну side, один notional

src/run_cycle.py:1044-1049

В live request не передается leg plan, только одиночная заявка

Проблема простая: самые ценные structural opportunities многоногие, а live executor умеет только одну ногу.

Влияние: невозможность реализовать лучший edge; если когда-нибудь monitor_only снять “на авось”, появится риск partial-fill catastrophe

Критичность: критическая

Как исправить: отдельный execution planner для multi-leg strategies: sequencing, FAK/FOK where possible, hedge leg ordering, partial-fill unwind policy.

5.2. По умолчанию ордер ставится по midpoint, округленному к тику

src/live/polymarket_submitter.py:551-618

Если limit_price не задан, submitter берет midpoint:

568-570 midpoint как raw price

571 size = notional / price

593 post_only=False

order type factory возвращает только GTC (530-538)

И в live path limit_price вообще не прокидывается:

src/run_cycle.py:1044-1049

То есть live-путь по умолчанию делает не “умное исполнение”, а примерно следующее:

> “Возьмем midpoint, округлим, поставим GTC и посмотрим, что судьба решит”.

Это не execution engine. Это polite suggestion to the order book.

Почему это плохо:

1. midpoint на Polymarket - это в UI часто просто отображаемая цена, а не гарантия исполнимости; при широком spread вообще может отображаться last trade, а не mid.

2. Нет привязки к целевому edge, очереди, глубине, urgency

3. Без cancel/replace такие ордера становятся stale

4. Без post-only/FOK/FAK вы не контролируете execution style, хотя venue это позволяет.

Влияние: stale quotes, miss fills, bad fills, неуправляемый execution style

Критичность: критическая

Как исправить: price selection от best bid/ask + book depth + expected edge; поддержка post-only/GTD/FAK/FOK; time-in-force выбор от strategy regime.

5.3. Нет runtime-логики для cancel/replace/open-order state machine

В live-коде я не нашел полноценного runtime-контура для:

cancel

cancel/replace

heartbeat

market WebSocket

user WebSocket

open-order ledger

Live-файлы сводятся к submit/reconcile:

src/live/safe_adapter.py

src/live/polymarket_executor.py

src/live/polymarket_submitter.py

Но нет слоя “живых ордеров”.

Это критично, потому что текущая venue-механика Polymarket требует нормальной обработки lifecycle: insert statuses, trade statuses, heartbeat, stale quote cancellation, user channel. Официальные best practices прямо рекомендуют WebSocket market data, user channel, inventory skew и отмену stale quotes; heartbeat cancelит open orders примерно через 10 секунд без валидного сигнала.

Влияние: stale exposure, duplicate orders, phantom open orders, сломанный realized PnL

Критичность: критическая

Как исправить: event-sourced order manager + WS market channel + WS user channel + heartbeat watchdog + cancel-all kill switch.

5.4. Live risk layer почти отсутствует

src/live/safe_adapter.py:17-23

Safety config: enabled, kill_switch, allowed_markets, max_order_notional

src/live/safe_adapter.py:31-49

evaluate_live_order() проверяет только:

live enabled

kill switch

allowlist

max notional

finite/positive notional

Нет:

stale-data check

duplicate-order check

inventory cap

event/family exposure cap

no-trade windows

sports/live regime constraints

quote-age limits

resolution-risk block

Влияние: operational and inventory leakage

Критичность: высокая

Как исправить: полноценный live risk manager, а не только статический allowlist с лимитом на $2.

5.5. Reconcile есть, но finality-safe state machine нет

src/live/polymarket_executor.py:272-289

Если reconciliation fails, возвращается submitted=True, status="submitted"

src/live/polymarket_executor.py:291-324

Даже если reconciliation что-то вернул, статус все равно остается по сути generic submitted

То есть у вас есть post-submit проверка, но нет модели состояния уровня:

inserted vs live vs matched vs delayed

matched vs mined vs confirmed vs failed

А venue это различает.

Влияние: ошибка в учете fill/finality, риск повторного submit, неверный PnL accounting

Критичность: высокая

Как исправить: отдельная order/trade lifecycle state machine, realized only on confirmed final state.

5.6. Тесты live-path уже сейчас падают

Я прогнал тесты.

Результат:

298 passed

12 failed

Все падения сосредоточены в live submitter/executor тестах.

Корень проблемы:

src/live/polymarket_submitter.py:304-338

особенно 315-317

Внутри _assert_balance_available() идет импорт py_clob_client.clob_types даже когда используется fake client. Из-за этого тесты с поддельным клиентом валятся на SubmitterRequestError("client_dependency_missing").

Это не просто “тестовая мелочь”. Это показывает, что live-логика негерметична и слишком сильно сцеплена с runtime dependency, даже там, где должна быть тестируема изолированно.

Влияние: низкое доверие к live path, плохая регрессия, высокий риск тихих production-bugов

Критичность: высокая

Как исправить: убрать внутренние runtime imports из бизнес-логики; зависимость на client types инвертировать через protocol/interface.

5.7. Legacy SDK и ручной auth path - миграционный риск

pyproject.toml:1-8

dependency: py-clob-client

src/live/polymarket_submitter.py:387-417

_auth_headers() руками собирает POLY headers / HMAC-подобную подпись

src/live/polymarket_submitter.py:585-593

submit flow still thinks in legacy create/sign/post order style

Сейчас официальная документация уже ведет к CLOB V2 и SDK V2, с изменением collateral и order shape. Это делает ручные legacy-paths особенно хрупкими.

Я не утверждаю, что этот auth path точно сломан сегодня. Но утверждаю следующее:

> ручная подпись + legacy package на фоне venue migration = очень плохая идея

Влияние: от полного отказа до скрытой несовместимости

Критичность: критическая с ближайшим горизонтом

Как исправить: перейти на текущий V2 SDK и убрать самодельный signing/auth из critical path.

5.8. Market data path REST-centric, без real-time discipline

src/clients/polymarket_client.py:56-65

REST client, timeout 5s, retries 3

src/ingest/polymarket_ingestor.py:36-99

На каждый market дергаются trades/market info/book/midpoint/price/spread

Это research-удобно, но для live execution слабовато. Официальные best practices venue рекомендуют использовать WebSocket для market data и user channel для fills, а stale quotes отменять активно.

Влияние: stale snapshots, пропуск микродвижений, плохая quote hygiene

Критичность: высокая

Как исправить: market data plane на WS, REST только для reconciliation и cold-start.

5.9. Bundle summary завязан на first-token bias

src/ingest/polymarket_ingestor.py:73-98

Top-level book/midpoint/price/spread/trades в bundle выставляются по первому token_id (primary_token_id), а не как полноценная агрегация multi-token market.

Дальше:

src/signals/scenario_parser.py:66-95

Есть fallback на averaging token mid/spread, но top-level bias все равно может протечь в downstream.

Влияние: искажения в multi-outcome / multi-token contexts

Критичность: средняя

Как исправить: явное разделение “primary token snapshot” и “bundle aggregate snapshot”; не подсовывать первый токен как будто это market-level truth.

5.10. Комбинаторный рост в subset enumeration

src/strategies/structural_monitor.py:674-690

Перебор admissible complementary bundles идет через комбинации подмножеств. На больших связанных кластерах это может начать расти довольно мерзко.

Влияние: latency / cycle-time blowup, если кластер markets расширится

Критичность: средняя

Как исправить: pruning, clique-size cap, dominance filters, branch-and-bound.

---

6. Топ возможностей для роста PnL

6.1. Возможность №1: превратить structural monitor в исполняемую стратегию

Гипотеза: лучший edge уже найден кодом, но не торгуется

Где видно: structural_monitor.py:1277-1282, validation_agent.py:167-174

Механизм роста прибыли: монетизация complementary / strict-loose / rich-cheap structural dislocations вместо торговли второсортных heuristic signals

Сложность: высокая

Ожидаемый эффект: очень высокий

Риски: partial fills, sequencing risk, multi-leg orchestration complexity

Это самый важный пункт. До тех пор пока structural edge остается monitor-only, репо торгует не свой лучший мозг, а его урезанного младшего брата.

6.2. Возможность №2: заменить midpoint submitter на venue-faithful execution planner

Гипотеза: текущий live submitter слишком примитивен

Где видно: polymarket_submitter.py:551-618, run_cycle.py:1044-1049

Механизм роста прибыли: меньше stale orders, меньше случайного execution style, лучше fill quality

Сложность: средне-высокая

Ожидаемый эффект: высокий

Риски: больше инженерии, нужно нормальное состояние ордеров

Что нужно добавить:

best bid/ask/depth aware pricing

post-only для maker path

FAK/FOK для urgency path

GTD around catalysts

edge threshold after executable costs

Venue это поддерживает, а текущий код почти не использует.

6.3. Возможность №3: order manager с WS/user channel/heartbeat

Гипотеза: operational leakage сейчас убивает больше, чем кажется

Где видно: отсутствие runtime WS/cancel/heartbeat слоя в src/live/*

Механизм роста прибыли: меньше stale exposure, duplicate orders, phantom fills, better fill accounting

Сложность: высокая

Ожидаемый эффект: очень высокий

Риски: немалый рефактор

Официальная venue-дисциплина тут вполне ясна: WebSocket market data, user channel, stale quote cancellation, heartbeat handling.

6.4. Возможность №4: переучить модельный feedback на realized execution и market outcome

Гипотеза: markout-learning сейчас завышает perceived edge

Где видно: forecast/labels.py, validation/feedback.py, forecast_eval.py

Механизм роста прибыли: перестать промоутить сигналы, которые двигают reference_price, но не монетизируются

Сложность: средняя

Ожидаемый эффект: высокий

Риски: метрики сначала “ухудшатся”, потому что станут честнее

Нужно два независимых target family:

1. execution alpha: realized fill-adjusted PnL

2. probability alpha: eventual resolution accuracy

Сейчас это смешано и смещено в сторону markout.

6.5. Возможность №5: настоящий live risk engine

Гипотеза: текущий live safety layer почти декоративный

Где видно: safe_adapter.py:17-49

Механизм роста прибыли: меньше внезапных хвостовых потерь, меньше бессмысленного риска, лучше capital efficiency

Сложность: средняя

Ожидаемый эффект: средне-высокий

Риски: может упасть turnover, но это нормальная цена за то, чтобы не быть идиотом на рынке

Нужно добавить:

per-event caps

per-family caps

inventory skew

correlated exposure control

no-trade windows

stale data block

duplicate-order block

6.6. Возможность №6: миграция на CLOB V2 сейчас, а не “потом”

Гипотеза: legacy stack скоро станет operational liability

Где видно: pyproject.toml, polymarket_submitter.py

Механизм роста прибыли: не прибыль напрямую, а устранение near-term failure mode

Сложность: средняя

Ожидаемый эффект: экзистенциальный

Риски: миграционные баги

Официальные docs уже направляют в V2. Игнорировать это сейчас - отличная стратегия, если цель состоит в том, чтобы очень драматично удивиться через несколько дней.

---

7. Технический debt и риски

7.1. Архитектурный debt

Главный архитектурный разрыв:

> research stack >> execution stack

Research-часть у вас зрелее, чем live-часть на несколько поколений:

structural monitor богатый и аккуратный

fill simulator вполне разумный

semantic/rules checks хорошие

Но live-часть:

single-leg

midpoint-default

no cancel engine

no WS

no heartbeat

no inventory state

no order lifecycle machine

7.2. Модельный debt

Слово “probability” в системе используется шире, чем хотелось бы. По факту значительная часть оценки - это price-relative residual overlay, а не полноценная вероятность исхода.

7.3. Venue-integration debt

Legacy SDK, ручной auth path, отсутствие current execution patterns под venue.

7.4. Testability debt

12 failing live tests - это уже не абстракция.

И хуже того, это именно те тесты, которые должны были бы защищать самый опасный контур.

7.5. Observability debt

Хорошая offline observability есть.

Плохая live observability - тоже есть, к сожалению.

Нет ключевых метрик:

order age

stale quote age

open-order count by market

duplicate submit attempts

reconcile lag

fill finality lag

cancel latency

heartbeat staleness

realized edge vs expected edge

---

8. Приоритизированный roadmap улучшений

P0. Немедленно

1. Миграция на CLOB V2 / актуальный SDK

Причина: ближайший внешнеплатформенный риск.

2. Починить live-test suite до 100% green

Причина: сейчас live-path даже тестово негерметичен.

3. Убрать midpoint-default submit Причина: это слабое и опасное поведение по умолчанию.

4. Запретить real submit без stale-data / duplicate-order / exposure checks

P1. Ближайший спринт

1. WS market data + user channel + heartbeat watchdog

2. Order lifecycle state machine

3. Cancel/replace + cancel-all

4. Inventory/event/family risk limits

5. Перенести structural recommended_notional в execution planner

P2. Следующий слой роста

1. Executable structural multi-leg strategy

2. Fill-aware promotion logic

3. Feedback loop на realized PnL

4. Separate true probability model from markout model

5. Reward-aware maker logic, если захотите идти в более market-making сторону, поскольку текущая venue-экономика различает maker/taker и fee/rebate mechanics.

---

9. Что проверить в первую очередь вручную

9.1. Подтвердить, что structural opportunities реально не торгуются

Откройте артефакты cycle output и проверьте structural rows с highest executable edge.

Сопоставьте их с promotion/live execution.

Почти наверняка они так и остаются monitor-only.

9.2. Прогнать один live-canary цикл и посмотреть реальные submit prices

Проверьте, что ордера действительно уходят по midpoint-rounded price, а не по book-aware logic.

9.3. Проверить, что open orders вообще отслеживаются

Сейчас в коде нет нормальной инфраструктуры open-order lifecycle.

Нужно руками убедиться, что после submit вы реально знаете, что произошло через несколько секунд и минут, а не просто надеетесь.

9.4. Проверить рынок после reconnect / timeout / network flap

Система должна уметь ответить на простой вопрос:

> “Какие ордера сейчас live, какие partial, какие matched, какие умерли?”

Сейчас уверенности в этом нет.

9.5. Проверить актуальную совместимость с текущим CLOB API

С учетом перехода на V2 это нужно делать до любого серьезного live usage.

---

10. Где бот, вероятнее всего, уже сейчас теряет деньги

10.1. Он теряет деньги на упущенной монетизации лучшего edge

Самое сильное, что он умеет, он не торгует.

Это уже PnL leakage, пусть и в форме opportunity cost.

10.2. Если real-submit включен, он теряет деньги на плохом execution

Одиночный midpoint-GTC submit без state machine, без cancel hygiene, без WS - это почти гарантированный способ превратить хорошую идею в посредственный или отрицательный realized PnL.

10.3. Он теряет деньги на ложной уверенности, которую дает markout-based feedback

Система может переоценивать сигналы, которые красиво двигают reference_price, но не выдерживают venue-faithful execution.

10.4. Он теряет деньги на отсутствии live risk discipline

Пока нотионалы маленькие, ущерб маленький.

Но архитектурно это не защита, а временная вежливость.

10.5. Он рискует потерять деньги на legacy integration

На фоне текущего перехода CLOB V2 это один из самых опасных operational risks.

---

Итоговый инвестиционно-технический вывод

Что это за бот на самом деле:

Это качественный Polymarket research engine, особенно сильный в structural/semantic screening, но не зрелый execution engine.

Где здесь edge:

В structural logic и semantic inconsistency detection.

Насколько edge реален:

Достаточно реален, чтобы заслуживать серьезной разработки.

Что ломает прибыльность на практике:

То, что live-путь не умеет этот edge исполнять как следует.

Какие ошибки съедают PnL:

Monitor-only best ideas, midpoint-default submit, отсутствие WS/order state/cancel discipline, markout-biased feedback, слабый live risk layer, legacy venue integration.

Что даст максимальный прирост:

1. executable structural multi-leg trading

2. venue-faithful execution stack

3. order lifecycle/state machine

4. realized-PnL-based feedback

5. V2 migration

Если резюмировать совсем грубо:

репо уже умеет думать лучше, чем умеет торговать.

А на рынке это обычно значит, что самые умные куски кода сидят в отчетах, а деньги утекают через самый скучный файл в src/live/.
