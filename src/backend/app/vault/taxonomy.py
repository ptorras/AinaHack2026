"""Canonical vault keys (D8). The mapping agent maps form fields onto these keys, so keep the
descriptions precise and value-free. Extend freely; keys are dotted lower_snake_case.
Subjects (`self`, `child:N`, `partner`, `company:N`) are separate from keys."""

from app.schemas import TaxonomyKey, ValueType

S, D, B, F = ValueType.STRING, ValueType.DATE, ValueType.BOOLEAN, ValueType.FILE

TAXONOMY: list[TaxonomyKey] = [
    TaxonomyKey(key="identity.first_name", description="Given name(s) / Nom", value_type=S),
    TaxonomyKey(key="identity.surname_1", description="First surname / Primer cognom", value_type=S),
    TaxonomyKey(key="identity.surname_2", description="Second surname / Segon cognom", value_type=S),
    TaxonomyKey(key="identity.nif", description="Spanish ID number (DNI/NIF) or NIE", value_type=S),
    TaxonomyKey(key="identity.passport", description="Passport number", value_type=S),
    TaxonomyKey(key="identity.birth_date", description="Date of birth", value_type=D),
    TaxonomyKey(key="identity.birth_place", description="Municipality/country of birth", value_type=S),
    TaxonomyKey(key="identity.nationality", description="Nationality", value_type=S),
    TaxonomyKey(key="identity.sex", description="Sex as stated on official ID", value_type=S),
    TaxonomyKey(key="contact.email", description="Contact email address", value_type=S),
    TaxonomyKey(key="contact.phone", description="Contact phone number", value_type=S),
    TaxonomyKey(key="address.street", description="Street type, name and number", value_type=S),
    TaxonomyKey(key="address.floor_door", description="Floor and door", value_type=S),
    TaxonomyKey(key="address.postal_code", description="Postal code", value_type=S),
    TaxonomyKey(key="address.municipality", description="Municipality", value_type=S),
    TaxonomyKey(key="address.province", description="Province", value_type=S),
    TaxonomyKey(key="address.country", description="Country", value_type=S),
    TaxonomyKey(key="social_security.number", description="Social security affiliation number (NAF/NUSS)", value_type=S),
    TaxonomyKey(key="health.cip", description="Catalan health card code (CIP/TSI)", value_type=S),
    TaxonomyKey(key="bank.iban", description="Bank account IBAN for payments/refunds", value_type=S),
    TaxonomyKey(key="work.status", description="Employment status (employee, self-employed, unemployed...)", value_type=S),
    TaxonomyKey(key="work.iae_code", description="Economic activity code (IAE/CNAE) for self-employment", value_type=S),
    TaxonomyKey(key="family.large_family", description="Holds a large-family (família nombrosa) title", value_type=B),
    TaxonomyKey(key="company.name", description="Legal name of the company/entity", value_type=S),
    TaxonomyKey(key="company.nif", description="Company tax ID (NIF)", value_type=S),
    TaxonomyKey(key="documents.id_scan", description="Scan of the identity document", value_type=F),
    TaxonomyKey(key="documents.photo", description="Passport-style photograph", value_type=F),
]

BY_KEY = {t.key: t for t in TAXONOMY}
