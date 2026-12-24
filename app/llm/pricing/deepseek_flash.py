"""deepseek-flash prices. Peak is 01:00-04:00 and 06:00-10:00 UTC on working days in China."""

from decimal import Decimal

from app.llm.pricing.peak_off_peak import PeakOffPeak, Rate


def _rate(off_peak: str, peak: str) -> Rate:
    return Rate(Decimal(off_peak), Decimal(peak))


DEEPSEEK_FLASH_PRICING = PeakOffPeak(
    cache_hit=_rate("0.003", "0.006"),
    cache_miss=_rate("0.15", "0.30"),
    output=_rate("0.60", "1.20"),
    source="https://api-docs.deepseek.com/quick_start/pricing/",
    checked="2026-12-24",
)
