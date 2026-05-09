# Profit alpha factory external review extract

Source document: `Чтобы_прибыль_потенциально_появилась__системе_нужно_перестать_быть.docx`
Extraction date: 2026-05-09

This file is a lightly normalized extraction of the uploaded DOCX. It preserves the review's substantive theses for auditability; the source upload path is intentionally not recorded.

---

Чтобы прибыль потенциально появилась, системе нужно перестать быть “машиной, которая аккуратно доказывает отсутствие edge” и стать экспериментальной фабрикой alpha + execution edge + evidence gating. Сейчас PR #23 хорошо чинит безопасность и доказательность, но сам PR честно пишет: это observe-only, не live/canary, remote CI checks отсутствуют, а small observe sample не является profitability evidence.

И по sample-отчету там ровно это и видно: cross_venue_ev_available_count = 0, cross_venue_ev_rows = 0, hyperliquid_rows = 0, ev_counterfactual_ev_positive_candidates = 0; автор отчета прямо классифицирует это как data coverage / Hyperliquid-side absence, а не как “нет edge во вселенной”.

## 1. Сначала выбрать реальный способ зарабатывать

Сейчас система размазана между scanner, EV, cross-venue, forecast, semantic diagnostics, replay, governance. Это похоже на лабораторию, где все приборы мигают, но никто не знает, какой именно должен печатать деньги.

Нужно выбрать один primary monetization mode на ближайший этап:

Mode Потенциал Главная проблема

Taker mispricing Быстрее проверить fees + spread + adverse selection сожрут почти всё
Maker / liquidity provision Потенциально лучше после fee/rebate учета Нужны inventory, cancel/replace, queue position, adverse selection
Cross-venue exact arbitrage Самый “чистый” если есть Exact equivalence редкая, latency и settlement mismatch опасны
Forecast alpha Теоретически масштабируемее Нужна настоящая прогнозная модель, OOS доказательство и latency-aware execution
Semantic/rules arbitrage Может быть уникальным edge Трудно валидировать, высокий legal/resolution risk


Мой выбор для следующего этапа: не live taker trading, а offline/observe-only alpha factory, где система ищет одну из двух вещей:

## 1. Повторяемый forecast edge в конкретных категориях.


## 2. Exact-equivalence/cross-venue opportunities с реальной двусторонней executable liquidity.



Taker-only на Polymarket без сильного edge будет страдать от комиссий, spread, latency и selection. Polymarket docs сейчас описывают taker fees on certain markets, maker fees as zero in the fee table, and fee calculation based on shares, fee rate, and p × (1-p); fees vary by category and fee-enabled markets are identified via market info. Это значит: cost model должен быть не “примерно 4 bps”, а market/category/token-specific.

## 2. Исправить главный data coverage провал

Текущий observe sample не дал cross-venue EV не потому, что “edge отсутствует”, а потому что нет Hyperliquid-side rows и нет cross-venue candidate rows.

Минимальный следующий шаг:

Goal: produce non-zero cross-venue rows before talking about EV.

Что сделать:

## 1. Включить/починить Hyperliquid observe path так, чтобы в каждом cycle были:

hyperliquid_observe_row_count > 0;

executable two-sided books;

fresh snapshot timestamps;

deterministic normalized event IDs;

explicit contract class / target / expiry / settlement source.



## 2. Ввести production threshold:

не считать cross-venue diagnostics валидными, пока за окно не собрано хотя бы:

>= 500 normalized Hyperliquid outcome rows;

>= 100 exact-equivalence candidates;

>= 20 EV-complete opportunities;

>= 3 independent days.




## 3. Разделять cross_venue_ev_available_count == 0 на причины:

no Hyperliquid rows;

no exact equivalence;

stale quote;

insufficient notional;

missing fee;

missing capacity;

negative after-cost edge;

true no-edge.




Без этого “0 EV” ничего не значит. Это не результат, это пустая пробирка.

## 3. Построить настоящую alpha factory

Система должна генерировать не “hypotheses”, а families of measurable edge.

Для каждой strategy family нужен такой контракт:

family_id
signal_definition
data_requirements
entry_rule
exit_or_markout_rule
cost_model
capacity_model
known_failure_modes
OOS test
promotion_gate

Пример для forecast alpha:

Gate Requirement

Probability quality Brier/log-loss better than market prior OOS
EV quality positive after fee/spread/adverse/capacity
Repeatability independent cycles + days + markets
Category isolation no borrowing readiness across unrelated categories
Capacity executable notional at intended size
Freshness venue book timestamps, not Gamma updatedAt
Stability LCB > 0 per category, not only global average


Главный принцип: никакой global average не должен открывать canary, если category-level LCB отрицательный или evidence sparse. Иначе один случайный winner будет выглядеть как стратегия. Казино тоже иногда “бьёт рынок”, если смотреть только на один спин.

## 4. Сделать cost model центральным, а не декоративным

Profit появляется только если:

model_edge > taker_fee + spread/slippage + latency/adverse_selection + resolution_risk + capital_cost + error_margin

Нужно:

## 1. Подтянуть fee model из actual market info, а не fallback.


## 2. Разделять:

known zero fee;

missing fee;

fallback fee;

category fee;

token-specific fee.



## 3. Для taker path считать:

fee at price;

half-spread or book-walk slippage;

adverse tick;

book depth at target notional;

quote age;

probability calibration uncertainty.



## 4. Для maker path отдельно считать:

fill probability;

queue position;

adverse selection after fill;

cancel latency;

inventory risk;

maker rebate economics.




Polymarket docs говорят, что makers are not charged fees and taker fees apply on fee-enabled markets, with fee parameters varying by market category. Это делает maker/rebate-aware path потенциально интереснее taker-only, но только после нормального cancel/replace и inventory control.

## 5. Перейти от “find opportunities” к “measure opportunity survival”

Большая ошибка подобных систем: они находят price gap, а потом считают его деньгами. Нет. Gap должен дожить до исполнения.

Нужен pipeline:

raw signal
-> executable quote check
-> intended notional book walk
-> simulated fill
-> markout 5m/30m/2h/24h
-> resolution / closeout PnL
-> OOS split
-> category stability
-> canary eligibility

Для каждого candidate сохранять:

Field Why

quote_ts / received_ts stale/future quote detection
bid/ask levels used replay exactness
intended notional capacity realism
executable notional fill realism
fee source cost trust
adverse selection source not fake zero
category/source no readiness leakage
order identity dedupe/idempotency
markout horizons survival evidence


Текущий PR #23 уже двигается в эту сторону: он добавляет fail-closed economics evidence, durable intent, JSONL hardening, runtime recovery, strict replay/report blockers. Но это всё инфраструктура доверия, а не alpha.

## 6. Увеличить observe window до статистически полезного объёма

Один маленький observe sample с market_limit=50, discovery_limit=500, book_probe_limit=50 не доказывает ничего про прибыль. Сам checked-in report прямо говорит, что это small triage sample, not profitability evidence.

Нужен режим:

## 12–24h observe-only minimum
## 7 days preferred
multiple market regimes
no live submit
full artifact retention

Минимальные thresholds перед tiny canary:

Metric Minimum

cycles 100+
independent days 3+
distinct markets per candidate family 20+
EV-complete candidates 100+
fill-qualified replay rows 100+
positive after-cost rows enough for LCB
category-level LCB > 0
max drawdown proxy bounded
stale/future quote blockers near zero
missing economics blockers zero for promoted rows


И главное: не считать missing evidence как negative/no-edge. Missing evidence это missing evidence. Очень сложная мысль, судя по количеству систем, которые на ней ломаются.

## 7. Сделать “alpha leaderboard”, но без самообмана

Нужен leaderboard не по PnL, а по доказанной повторяемости:

family
category
source
n_candidates
n_fill_qualified
n_resolved
mean_net_ev_bps
median_net_ev_bps
LCB_net_ev_bps
max_drawdown_proxy
capacity_at_size
stale_rate
missing_cost_rate
OOS_win_rate
readiness_label

Правила:

one huge positive trade не допускается как proof;

global positive при category LCB <= 0 не допускается;

stale quotes не учитываются;

fallback fee rows не допускаются в readiness;

exact-equivalence only for cross-venue;

any advisory-only diagnostic cannot become runtime policy.


## 8. Разделить research, paper, canary, live

Сейчас проект умеет много всего, но ему нужна железная лестница зрелости:

Stage 0: Observe research

no orders;

collect data;

find blocker categories;

no readiness claims.


Stage 1: Paper replay

simulate book-walk fills;

markout/resolution;

no capital.


Stage 2: Shadow canary

pretend submit only;

durable intent ledger;

runtime blockers;

compare expected vs observed.


Stage 3: Tiny live canary

отдельный PR;

explicit approval;

tiny cap;

allowlist;

kill switch;

max submits = 1;

max notional tiny;

no retry duplicate;

reconciliation mandatory.


Stage 4: Controlled live

only after OOS positive + canary positive;

category caps;

active exposure caps;

alerting and rollback.


PR #23 должен остаться до Stage 1/2. Не перепрыгивать. Прыжки через safety gates обычно заканчиваются красивыми отчетами и плохими балансами.

## 9. Самый перспективный практический маршрут

Я бы делал так:

Шаг 1. Data coverage sprint

Цель: добиться ненулевых cross-venue rows и Hyperliquid rows.

Acceptance:

hyperliquid_observe_row_count > 0
cross_venue_equivalence_row_count > 0
cross_venue_arbitrage_row_count > 0
cross_venue_ev_row_count > 0

Шаг 2. Economics-complete EV sprint

Цель: ни один candidate не получает positive EV без complete economics.

Acceptance:

positive_after_cost_count counts only rows with:
fee_source != missing/fallback
spread_cost_source != missing
adverse_selection_source != missing
capacity_notional > intended_notional
quote_freshness_ok

Шаг 3. OOS/repeatability sprint

Цель: доказать edge не на одном рынке.

Acceptance:

LCB_net_ev_bps > 0
>= 3 days
>= 20 distinct markets
>= 100 fill-qualified rows
category-level positive, not just global

Шаг 4. Strategy selection

Выбрать 1–2 families:

exact cross-venue only;

or one forecast category with strongest calibration.


Не десять. Две. Люди любят “диверсификацию” до того, как у них появился хотя бы один работающий edge.

Шаг 5. Tiny canary PR

Только после evidence.

Acceptance:

max_notional_per_order <= tiny cap
max_orders_per_cycle = 1
max_daily_loss cap
mandatory reconciliation
durable intent recovery green
kill switch tested
unknown order state blocks new submit

## 10. Главный риск: прибыли может не быть вообще

Это надо проговорить прямо. Prediction markets не обязаны быть inefficient enough for you. Возможные исходы:

Outcome Meaning

No exact cross-venue opportunities Cross-venue thesis dead or needs better venues
Forecast beats market but after-cost negative Model useful, trading not useful
Positive paper but stale/fill-unqualified Execution illusion
Positive one category, tiny capacity Research win, not business
Positive OOS and capacity Candidate for tiny canary


Самая вероятная реальность сейчас: система станет хорошей машиной для доказательства, что большинство apparent edges не торгуемы. Это всё равно полезно. Но прибыль появится только если среди этих discarded edges останется маленький устойчивый subset, который проходит cost/capacity/OOS.

Короткий вывод

Чтобы прибыль потенциально появилась, нужно не “добавить live”, а:

## 1. обеспечить полноценный data coverage, особенно Hyperliquid/cross-venue;


## 2. считать только economics-complete EV;


## 3. доказать OOS/repeatability по дням, рынкам и категориям;


## 4. выбрать 1–2 strategy families, а не всё подряд;


## 5. перейти к tiny canary только отдельным PR и только после доказанного after-cost edge;


## 6. рассмотреть maker/rebate-aware execution, потому что taker-only edge после fees/spread/adverse selection будет редким и хрупким.



Текущее состояние: инфраструктура безопасности становится приличной; инфраструктура прибыли ещё не доказана.
