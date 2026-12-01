from datetime import date

from test_mai_calendar.config_models import Config
from test_mai_calendar.dates import civil_context


def test_short_lunar_labels_for_first_day_normal_day_and_leap_month():
    config = Config()
    first = civil_context(date(2026, 12, 9), config)
    assert first["lunar_short"] == "冬月"
    normal = civil_context(date(2026, 11, 28), config)
    assert normal["lunar_short"] == "二十"
    assert normal["lunar_month_day"] == "十月二十"
    leap = civil_context(date(2025, 7, 25), config)
    assert leap["lunar_short"] == "闰六月"
