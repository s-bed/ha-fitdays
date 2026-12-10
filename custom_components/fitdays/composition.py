"""Estimate body composition from a foot-to-foot impedance measurement."""

from datetime import date, datetime

from .const import CONF_BIRTH_DATE, CONF_HEIGHT, CONF_SEX


def estimate(
    weight_kg: float, impedance_ohm: int | None, timestamp: datetime, profile: dict
) -> dict[str, float]:
    """Use the configured profile and return the estimates the inputs support."""
    if (height := profile.get(CONF_HEIGHT)) is None:
        return {}

    metrics = {"bmi": round(weight_kg / (height / 100) ** 2, 1)}
    if not impedance_ohm or CONF_BIRTH_DATE not in profile or CONF_SEX not in profile:
        return metrics

    birth_date = date.fromisoformat(profile[CONF_BIRTH_DATE])
    measured = timestamp.date()
    age = measured.year - birth_date.year
    if (measured.month, measured.day) < (birth_date.month, birth_date.day):
        age -= 1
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


def additional_estimates(capture: dict, profile: dict) -> dict[str, float]:
    """Return a consistent set of estimates if the profile adds any metrics."""
    metrics = estimate(
        capture["weight_kg"],
        capture["impedance_ohm"],
        datetime.fromisoformat(capture["timestamp"]),
        profile,
    )
    return metrics if metrics.keys() - capture["metrics"].keys() else {}
