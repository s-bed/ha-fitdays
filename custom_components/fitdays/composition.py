"""Estimate body composition from a foot-to-foot impedance measurement."""

from datetime import date, datetime
from struct import pack, unpack

from .const import (
    CONF_BIRTH_DATE,
    CONF_FITDAYS_MODE,
    CONF_HEIGHT,
    CONF_SEX,
    FITDAYS_N1,
    GARMIN_BODY_FAT_MAX,
)


def _age_at(timestamp: datetime, birth_date_text: str) -> int:
    birth_date = date.fromisoformat(birth_date_text)
    measured = timestamp.date()
    return measured.year - birth_date.year - (
        (measured.month, measured.day) < (birth_date.month, birth_date.day)
    )


def estimate(
    weight_kg: float, impedance_ohm: int | None, timestamp: datetime, profile: dict
) -> dict[str, float]:
    """Use the configured profile and return the estimates the inputs support."""
    if (height := profile.get(CONF_HEIGHT)) is None:
        return {}

    metrics = {"bmi": round(weight_kg / (height / 100) ** 2, 1)}
    if not impedance_ohm or CONF_BIRTH_DATE not in profile or CONF_SEX not in profile:
        return metrics

    age = _age_at(timestamp, profile[CONF_BIRTH_DATE])
    if age < 18:
        return metrics

    # Wu et al. (2015), equation 2, doi:10.1186/s12937-015-0041-0.
    fat_free_mass = (
        13.055
        + 0.204 * weight_kg
        + 0.394 * height**2 / impedance_ohm
        - 0.136 * age
        + 8.125 * (profile[CONF_SEX] == "male")
    )
    if 0 < fat_free_mass < weight_kg:
        fat_mass = weight_kg - fat_free_mass
        metrics.update(
            percent_fat=round(100 * fat_mass / weight_kg, 1),
            fat_mass=round(fat_mass, 2),
            fat_free_mass=round(fat_free_mass, 2),
        )
    return metrics


def _float32(value: float) -> float:
    return unpack("<f", pack("<f", value))[0]


def _fitdays_tenth(value: float) -> float:
    """Match the SDK's single-precision rounding, including its half-tenth rule."""
    tenth = _float32((_float32(value) % 1) * 10)
    return round(int(value) + (int(tenth) + (tenth % 1 > 0.5)) / 10, 1)


def fitdays_n1_body_fat(
    weight: float, height: int, age: int, impedance: int, sex: str, mode: str
) -> float:
    """Reproduce the ICOMON SDK's N1 body-fat result for wire algorithm 0x03."""
    bmi = _float32(_fitdays_tenth(weight / (height / 100) ** 2))
    if sex == "male":
        percent = 0.103 * age + 1.524 * bmi - 21.992 - 500 / impedance
        bmi_divisor, fat_divisor = 3.0, 3.5
    else:
        percent = 0.097 * age + 1.545 * bmi - 12.689 - 500 / impedance
        bmi_divisor, fat_divisor = 2.4, 3.0
    minimum = _float32(5.1)
    percent = _float32(percent)
    body_fat = percent if 5 <= percent < 70 else minimum
    if mode == "athlete":
        body_fat = max(_float32(body_fat / fat_divisor + bmi / bmi_divisor), minimum)
    return _fitdays_tenth(body_fat)


def profile_changes(capture: dict, profile: dict) -> dict:
    """Calculate new fields from the current profile for this capture."""
    weight = capture["weight_kg"]
    impedance = capture["impedance_ohm"]
    timestamp = datetime.fromisoformat(capture["timestamp"])
    metrics = estimate(weight, impedance, timestamp, profile)
    changes = {}
    if metrics.keys() - capture["metrics"].keys():
        changes["metrics"] = metrics

    mode = profile.get(CONF_FITDAYS_MODE)
    # An explicit N1 selection lets older captures use it before the wire code was saved.
    if (
        mode in {"standard", "athlete"}
        and capture.get("algorithm_code", FITDAYS_N1) == FITDAYS_N1
        and capture.get("fitdays_body_fat_source") != "app"
        and impedance
        and all(key in profile for key in (CONF_HEIGHT, CONF_BIRTH_DATE, CONF_SEX))
        and (age := _age_at(timestamp, profile[CONF_BIRTH_DATE])) >= 18
    ):
        height = int(profile[CONF_HEIGHT] + 0.5)
        percent = fitdays_n1_body_fat(weight, height, age, impedance, profile[CONF_SEX], mode)
        if percent <= GARMIN_BODY_FAT_MAX and (
            capture.get("fitdays_percent_fat") != percent
            or capture.get("fitdays_body_fat_source") != mode
        ):
            changes.update(fitdays_percent_fat=percent, fitdays_body_fat_source=mode)
    return changes


def capture_metrics(capture: dict) -> dict[str, float]:
    """Use the app's body fat for display and derive both masses from that value."""
    metrics = capture["metrics"]
    if (percent_fat := capture.get("fitdays_percent_fat")) is None:
        return metrics

    weight = capture["weight_kg"]
    fat_mass = weight * percent_fat / 100
    return {
        **metrics,
        "percent_fat": percent_fat,
        "fat_mass": round(fat_mass, 2),
        "fat_free_mass": round(weight - fat_mass, 2),
    }
