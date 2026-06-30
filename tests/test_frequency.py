from __future__ import annotations

import unittest

from desktop_app import default_session_export_name
from predictors.frequency import predict_frequency


def event(main_stat: str, subs: list[str | None], hit: str, event_type: str = "fill") -> dict:
    return {
        "main_stat": main_stat,
        "subs_before": subs,
        "hit_affix": hit,
        "event_type": event_type,
    }


class FrequencyPredictionTests(unittest.TestCase):
    def test_session_export_name_uses_session_id(self) -> None:
        self.assertEqual(default_session_export_name("20260701-001", "xlsx"), "20260701-001-装备强化记录.xlsx")

    def test_small_sample_uses_uniform_baseline(self) -> None:
        events = [event("生命", ["攻击", None, None, None], "暴击%")]

        result = predict_frequency(events, ["暴击%", "爆伤%"], "生命", ["攻击", None, None, None], "fill")

        self.assertEqual(result.source, "uniform")
        self.assertEqual(result.predictions, [("暴击%", 0.5), ("爆伤%", 0.5)])

    def test_global_frequency_respects_mask(self) -> None:
        events = [event("生命", ["攻击", None, None, None], "暴击%") for _ in range(20)]
        events += [event("生命", ["攻击", None, None, None], "爆伤%") for _ in range(10)]
        events += [event("生命", ["攻击", None, None, None], "防御") for _ in range(5)]

        result = predict_frequency(events, ["暴击%", "爆伤%"], "生命", ["攻击", None, None, None], "fill")

        self.assertEqual(result.source, "global_frequency")
        self.assertNotIn("防御", [affix for affix, _ in result.predictions])
        self.assertAlmostEqual(sum(probability for _, probability in result.predictions), 1.0)

    def test_conditional_frequency_is_preferred_after_threshold(self) -> None:
        matching = [event("生命", ["攻击", None, None, None], "爆伤%") for _ in range(8)]
        non_matching = [event("防御", ["攻击", None, None, None], "暴击%") for _ in range(100)]

        result = predict_frequency(
            matching + non_matching,
            ["暴击%", "爆伤%"],
            "生命",
            ["攻击", None, None, None],
            "fill",
        )

        self.assertEqual(result.source, "conditional_frequency_exact")
        self.assertEqual(result.predictions[0], ("爆伤%", 1.0))


if __name__ == "__main__":
    unittest.main()
