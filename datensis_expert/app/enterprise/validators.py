"""Input validation for the DATENSIS Expert enterprise module."""

import re
from datetime import date


class EnterpriseValidationError(ValueError):
    """Raised when enterprise information is invalid."""


LEGAL_FORMS = {
    "EI",
    "Micro-entreprise",
    "EURL",
    "SARL",
    "SASU",
    "SAS",
    "SA",
    "SCI",
    "Association",
    "Autre",
}


TEXT_FIELDS = {
    "company_name": ("Raison sociale", 200),
    "siret": ("SIRET", 25),
    "legal_form": ("Forme juridique", 50),
    "activity": ("Activité principale", 150),
    "address": ("Adresse", 200),
    "postal_code": ("Code postal", 10),
    "city": ("Ville", 100),
    "country": ("Pays", 80),
    "ape_code": ("Code APE", 10),
}


def clean_text(data, field, label, max_length):
    """Validate and normalize a text field."""

    value = data.get(field, "")

    if not isinstance(value, str):
        raise EnterpriseValidationError(f"Le champ {label} est invalide.")

    value = value.strip()

    if len(value) > max_length:
        raise EnterpriseValidationError(
            f"Le champ {label} ne doit pas dépasser {max_length} caractères."
        )

    return value


def validate_closing_date(day, month):
    """Validate the annual accounting closing date."""

    if day in ("", None) and month in ("", None):
        return None, None

    try:
        if isinstance(day, (bool, float)):
            raise TypeError

        if isinstance(month, (bool, float)):
            raise TypeError

        day = int(day)
        month = int(month)

        date(2000, month, day)

    except (ValueError, TypeError) as exc:
        raise EnterpriseValidationError(
            "La date de clôture de l'exercice est invalide."
        ) from exc

    return day, month


def validate_enterprise(data):
    """Validate enterprise information before saving."""

    result = {
        field: clean_text(data, field, label, max_length)
        for field, (label, max_length) in TEXT_FIELDS.items()
    }

    # SIRET normalization.
    siret = re.sub(r"\s+", "", result["siret"])

    if siret and not re.fullmatch(r"[0-9]{14}", siret):
        raise EnterpriseValidationError(
            "Le SIRET doit contenir exactement 14 chiffres."
        )

    result["siret"] = siret

    # SIREN is derived from the SIRET.
    result["siren"] = siret[:9] if siret else ""

    # Legal form validation.
    legal_form = result["legal_form"]

    if legal_form and legal_form not in LEGAL_FORMS:
        raise EnterpriseValidationError("La forme juridique sélectionnée est invalide.")

    # APE code normalization.
    ape_code = re.sub(
        r"[\s.]",
        "",
        result["ape_code"].upper(),
    )

    if ape_code and not re.fullmatch(r"[0-9]{4}[A-Z]", ape_code):
        raise EnterpriseValidationError(
            "Le code APE doit contenir 4 chiffres et 1 lettre."
        )

    result["ape_code"] = ape_code

    # French postal code validation.
    if (
        result["country"].casefold() == "france"
        and result["postal_code"]
        and not re.fullmatch(r"[0-9]{5}", result["postal_code"])
    ):
        raise EnterpriseValidationError(
            "Le code postal français doit contenir 5 chiffres."
        )

    # Accounting closing date.
    closing_day, closing_month = validate_closing_date(
        data.get("closing_day"),
        data.get("closing_month"),
    )

    result["closing_day"] = closing_day
    result["closing_month"] = closing_month

    return result
