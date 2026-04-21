from __future__ import annotations

import re
from dataclasses import dataclass

_ACTION_GROUP_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("win", re.compile(r"\b(win|wins|won|victory|victorious|elected|re-elected|reelected)\b")),
    ("nominate", re.compile(r"\b(nominate|nominates|nominee|nomination|nominated)\b")),
    ("leave", re.compile(r"\b(resign|resigns|resigned|resignation|withdraw|withdraws|withdrew|step down|steps down|leave office|removed|ousted)\b")),
    ("cut", re.compile(r"\b(cut|cuts|lower|lowers|reduce|reduces|reduced)\b")),
    ("hold", re.compile(r"\b(hold|holds|held|unchanged|maintain|maintains|maintained)\b")),
    ("hike", re.compile(r"\b(hike|hikes|raise|raises|raised|increase|increases|increased)\b")),
    ("approve", re.compile(r"\b(approve|approves|approved|pass|passes|passed|enact|enacts|enacted|signed)\b")),
)

_COMPARATOR_GROUP_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("gte", re.compile(r"\b(at least|no less than|not below)\b")),
    ("gt", re.compile(r"\b(above|over|exceed|exceeds|greater than|more than)\b")),
    ("lte", re.compile(r"\b(at most|no more than|not above)\b")),
    ("lt", re.compile(r"\b(below|under|less than|fewer than)\b")),
)

_MONTH_PATTERN = re.compile(
    r"\b(january|february|march|april|may|june|july|august|september|october|november|december|"
    r"jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\b"
)
_CONTEXT_MONTH_PATTERN = re.compile(
    r"\b(in|by|before|after|during|through|until|on)\s+"
    r"(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\b"
)
_CONTEXT_MONTH_DAY_PATTERN = re.compile(
    r"\b(in|by|before|after|during|through|until|on)\s+"
    r"(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\s+"
    r"(\d{1,2})(?:st|nd|rd|th)?\b"
)
_MONTH_YEAR_PATTERN = re.compile(
    r"\b(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\s+((?:19|20)\d{2})\b"
)
_MONTH_DAY_YEAR_PATTERN = re.compile(
    r"\b(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\s+\d{1,2}(?:st|nd|rd|th)?(?:,)?\s+((?:19|20)\d{2})\b"
)
_MONTH_TO_NUMBER = {
    "january": 1,
    "jan": 1,
    "february": 2,
    "feb": 2,
    "march": 3,
    "mar": 3,
    "april": 4,
    "apr": 4,
    "may": 5,
    "june": 6,
    "jun": 6,
    "july": 7,
    "jul": 7,
    "august": 8,
    "aug": 8,
    "september": 9,
    "sep": 9,
    "sept": 9,
    "october": 10,
    "oct": 10,
    "november": 11,
    "nov": 11,
    "december": 12,
    "dec": 12,
}
_YEAR_PATTERN = re.compile(r"\b(?:19|20)\d{2}\b")
_TIME_PATTERN = re.compile(r"\b\d{1,2}:\d{2}(?:\s*(?:am|pm))?\b")
_NUMBER_PATTERN = re.compile(r"(?<!\w)[+-]?\d[\d,]*(?:\.\d+)?%?\b")
_BY_MONTH_YEAR_PATTERN = re.compile(
    r"\bby\s+(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\s+((?:19|20)\d{2})\b"
)
_BEFORE_MONTH_FIRST_PATTERN = re.compile(
    r"\bbefore\s+(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\s+1(?:st)?(?:,)?\s+((?:19|20)\d{2})\b"
)
_CONFLICTING_ACTION_GROUPS: dict[str, set[str]] = {
    "win": {"leave"},
    "nominate": {"leave"},
    "leave": {"win", "nominate", "approve"},
    "cut": {"hold", "hike"},
    "hold": {"cut", "hike"},
    "hike": {"cut", "hold"},
    "approve": {"leave"},
}


@dataclass(slots=True, frozen=True)
class TitleRulesDivergenceAssessment:
    score: float
    flags: tuple[str, ...]
    blocked: bool


def _normalize_text(value: object) -> str:
    return str(value or "").strip().lower()


def _collect_groups(text: str, patterns: tuple[tuple[str, re.Pattern[str]], ...]) -> set[str]:
    return {name for name, pattern in patterns if pattern.search(text)}


def _extract_months(text: str) -> set[int]:
    matches = list(_MONTH_YEAR_PATTERN.findall(text)) + list(_MONTH_DAY_YEAR_PATTERN.findall(text))
    contextual = _CONTEXT_MONTH_PATTERN.findall(text)
    contextual_days = _CONTEXT_MONTH_DAY_PATTERN.findall(text)
    months = {_MONTH_TO_NUMBER[month] for month, _ in matches}
    months.update(_MONTH_TO_NUMBER[month] for _, month in contextual)
    months.update(_MONTH_TO_NUMBER[month] for _, month, _ in contextual_days)
    return months


def _extract_operator_month_markers(text: str) -> set[tuple[str, int]]:
    markers = {(operator, _MONTH_TO_NUMBER[month]) for operator, month in _CONTEXT_MONTH_PATTERN.findall(text)}
    markers.update((operator, _MONTH_TO_NUMBER[month]) for operator, month, _ in _CONTEXT_MONTH_DAY_PATTERN.findall(text))
    return markers


def _extract_operator_month_day_markers(text: str) -> set[tuple[str, int, int]]:
    return {
        (operator, _MONTH_TO_NUMBER[month], int(day))
        for operator, month, day in _CONTEXT_MONTH_DAY_PATTERN.findall(text)
    }


def _extract_years(text: str) -> set[int]:
    years = {int(year) for _, year in _MONTH_YEAR_PATTERN.findall(text)}
    years.update(int(year) for _, year in _MONTH_DAY_YEAR_PATTERN.findall(text))
    if years:
        return years
    return {int(match) for match in _YEAR_PATTERN.findall(text)}


def _strip_date_expressions(text: str) -> str:
    without_times = _TIME_PATTERN.sub(" ", text)
    without_contextual_month_day = _CONTEXT_MONTH_DAY_PATTERN.sub(" ", without_times)
    without_month_day_year = _MONTH_DAY_YEAR_PATTERN.sub(" ", without_contextual_month_day)
    return _MONTH_YEAR_PATTERN.sub(" ", without_month_day_year)


def _extract_equivalent_month_deadlines(text: str) -> set[tuple[int, int]]:
    deadlines: set[tuple[int, int]] = set()
    for month, year in _BY_MONTH_YEAR_PATTERN.findall(text):
        deadlines.add((_MONTH_TO_NUMBER[month], int(year)))
    for month, year_text in _BEFORE_MONTH_FIRST_PATTERN.findall(text):
        month_number = _MONTH_TO_NUMBER[month]
        year = int(year_text)
        if month_number == 1:
            deadlines.add((12, year - 1))
        else:
            deadlines.add((month_number - 1, year))
    return deadlines


def _extract_numeric_thresholds(text: str) -> set[str]:
    values: set[str] = set()
    stripped = _strip_date_expressions(text)
    for raw in _NUMBER_PATTERN.findall(stripped):
        token = raw.rstrip("%").replace(",", "")
        if _YEAR_PATTERN.fullmatch(token):
            continue
        try:
            values.add(f"{float(token):g}")
        except ValueError:
            continue
    return values


def assess_title_rules_divergence(*, question: str = "", rules_text: str = "") -> TitleRulesDivergenceAssessment:
    normalized_question = _normalize_text(question)
    normalized_rules = _normalize_text(rules_text)
    if not normalized_question or not normalized_rules:
        return TitleRulesDivergenceAssessment(score=0.0, flags=(), blocked=False)

    flags: list[str] = []
    score = 0.0

    question_actions = _collect_groups(normalized_question, _ACTION_GROUP_PATTERNS)
    rules_actions = _collect_groups(normalized_rules, _ACTION_GROUP_PATTERNS)
    conflicting_action_combo = any(
        other in _CONFLICTING_ACTION_GROUPS.get(action, set())
        for action in question_actions
        for other in rules_actions
        if action != other
    )
    if question_actions and rules_actions and (
        question_actions.isdisjoint(rules_actions) or conflicting_action_combo
    ):
        flags.append("title_rules_action_mismatch")
        score += 0.4

    question_comparators = _collect_groups(normalized_question, _COMPARATOR_GROUP_PATTERNS)
    rules_comparators = _collect_groups(normalized_rules, _COMPARATOR_GROUP_PATTERNS)
    if question_comparators and rules_comparators and question_comparators.isdisjoint(rules_comparators):
        flags.append("title_rules_comparator_mismatch")
        score += 0.2

    question_months = _extract_months(normalized_question)
    rules_months = _extract_months(normalized_rules)
    question_years = _extract_years(normalized_question)
    rules_years = _extract_years(normalized_rules)
    question_operator_months = _extract_operator_month_markers(normalized_question)
    rules_operator_months = _extract_operator_month_markers(normalized_rules)
    question_operator_month_days = _extract_operator_month_day_markers(normalized_question)
    rules_operator_month_days = _extract_operator_month_day_markers(normalized_rules)
    question_deadlines = _extract_equivalent_month_deadlines(normalized_question)
    rules_deadlines = _extract_equivalent_month_deadlines(normalized_rules)
    if question_operator_month_days and rules_operator_month_days:
        if question_operator_month_days != rules_operator_month_days:
            flags.append("title_rules_timeframe_mismatch")
            score += 0.25
    elif question_deadlines and rules_deadlines:
        if question_deadlines != rules_deadlines:
            flags.append("title_rules_timeframe_mismatch")
            score += 0.25
    elif question_operator_months and rules_operator_months:
        if question_operator_months != rules_operator_months:
            flags.append("title_rules_timeframe_mismatch")
            score += 0.25
    elif (
        (not question_operator_month_days and rules_operator_month_days)
        or (not question_deadlines and rules_deadlines)
        or (not question_operator_months and rules_operator_months)
        or (not question_months and rules_months)
    ):
        flags.append("title_rules_timeframe_mismatch")
        score += 0.25
    elif (question_months and rules_months and question_months != rules_months) or (
        question_years and rules_years and question_years != rules_years
    ):
        flags.append("title_rules_timeframe_mismatch")
        score += 0.25

    question_numbers = _extract_numeric_thresholds(normalized_question)
    rules_numbers = _extract_numeric_thresholds(normalized_rules)
    if question_numbers and rules_numbers and question_numbers != rules_numbers:
        flags.append("title_rules_numeric_mismatch")
        score += 0.25

    blocked = (
        ("title_rules_action_mismatch" in flags and any(flag in flags for flag in ("title_rules_timeframe_mismatch", "title_rules_numeric_mismatch", "title_rules_comparator_mismatch")))
        or ("title_rules_comparator_mismatch" in flags and "title_rules_numeric_mismatch" in flags)
        or score >= 0.75
    )

    return TitleRulesDivergenceAssessment(
        score=min(1.0, max(0.0, score)),
        flags=tuple(flags),
        blocked=blocked,
    )
