from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class PredictionResult:
    predictions: list[tuple[str, float]]
    source: str
    completed_samples: int


def predict_frequency(
    events: Iterable[dict],
    allowed: list[str],
    main_stat: str,
    subs_before: list[str | None],
    event_type: str,
    *,
    min_exact_group: int = 8,
    min_group: int = 5,
) -> PredictionResult:
    completed = [event for event in events if event.get("hit_affix")]
    if not allowed:
        return PredictionResult([], "uniform", len(completed))

    if len(completed) < 20:
        return PredictionResult(uniform_predictions(allowed), "uniform", len(completed))

    if len(completed) >= 100:
        exact_counts = counts_for_key(completed, exact_group_key(main_stat, event_type, subs_before))
        if sum(exact_counts.values()) >= min_exact_group:
            return PredictionResult(masked_predictions(exact_counts, allowed), "conditional_frequency_exact", len(completed))

        group_counts = counts_for_key(completed, coarse_group_key(main_stat, event_type, subs_before))
        if sum(group_counts.values()) >= min_group:
            return PredictionResult(masked_predictions(group_counts, allowed), "conditional_frequency", len(completed))

        event_type_counts = counts_for_key(completed, event_type_group_key(event_type, subs_before))
        if sum(event_type_counts.values()) >= min_group:
            return PredictionResult(masked_predictions(event_type_counts, allowed), "event_type_frequency", len(completed))

    global_counts = Counter(event["hit_affix"] for event in completed)
    return PredictionResult(masked_predictions(global_counts, allowed), "global_frequency", len(completed))


def exact_group_key(main_stat: str, event_type: str, subs_before: list[str | None]) -> tuple:
    subs = tuple(sorted(item for item in subs_before if item))
    return main_stat, event_type, len(subs), subs


def coarse_group_key(main_stat: str, event_type: str, subs_before: list[str | None]) -> tuple:
    sub_count = len([item for item in subs_before if item])
    return main_stat, event_type, sub_count


def event_type_group_key(event_type: str, subs_before: list[str | None]) -> tuple:
    sub_count = len([item for item in subs_before if item])
    return event_type, sub_count


def event_key(event: dict, key_size: int) -> tuple:
    subs_before = event.get("subs_before") or []
    if key_size == 4:
        return exact_group_key(event["main_stat"], event["event_type"], subs_before)
    if key_size == 3:
        return coarse_group_key(event["main_stat"], event["event_type"], subs_before)
    return event_type_group_key(event["event_type"], subs_before)


def counts_for_key(events: list[dict], target_key: tuple) -> Counter:
    grouped: dict[tuple, Counter] = defaultdict(Counter)
    key_size = len(target_key)
    for event in events:
        grouped[event_key(event, key_size)][event["hit_affix"]] += 1
    return grouped[target_key]


def masked_predictions(counts: Counter, allowed: list[str]) -> list[tuple[str, float]]:
    allowed_counts = {affix: counts.get(affix, 0) for affix in allowed}
    total = sum(allowed_counts.values())
    if total <= 0:
        return uniform_predictions(allowed)
    return sorted(
        [(affix, count / total) for affix, count in allowed_counts.items()],
        key=lambda item: (-item[1], item[0]),
    )


def uniform_predictions(allowed: list[str]) -> list[tuple[str, float]]:
    probability = 1 / len(allowed)
    return [(affix, probability) for affix in allowed]
