"""Canonical vault keys (D8). The mapping agent maps form fields onto these keys, so keep the
descriptions precise and value-free. Descriptions are in Catalan: the UI shows them and the
mapping agent matches them against Catalan form labels. Extend freely; keys are dotted
lower_snake_case. Keys describe a single individual: dependants and companies are out of scope for now."""

from app.schemas import TaxonomyKey, ValueType

S, D, B, F = ValueType.STRING, ValueType.DATE, ValueType.BOOLEAN, ValueType.FILE

TAXONOMY: list[TaxonomyKey] = [
    TaxonomyKey(key="identity.first_name", description="Nom", value_type=S),
    TaxonomyKey(key="identity.surname_1", description="Primer cognom", value_type=S),
    TaxonomyKey(key="identity.surname_2", description="Segon cognom", value_type=S),
    TaxonomyKey(key="identity.nif", description="Número de DNI/NIF o NIE", value_type=S),
    TaxonomyKey(key="identity.passport", description="Número de passaport", value_type=S),
    TaxonomyKey(key="identity.birth_date", description="Data de naixement", value_type=D),
    TaxonomyKey(key="identity.birth_place", description="Municipi i país de naixement", value_type=S),
    TaxonomyKey(key="identity.nationality", description="Nacionalitat", value_type=S),
    TaxonomyKey(key="identity.sex", description="Sexe que consta al document d'identitat", value_type=S),
    TaxonomyKey(key="contact.email", description="Adreça electrònica de contacte", value_type=S),
    TaxonomyKey(key="contact.phone", description="Telèfon de contacte", value_type=S),
    TaxonomyKey(key="address.street", description="Tipus de via, nom i número", value_type=S),
    TaxonomyKey(key="address.floor_door", description="Pis i porta", value_type=S),
    TaxonomyKey(key="address.postal_code", description="Codi postal", value_type=S),
    TaxonomyKey(key="address.municipality", description="Municipi", value_type=S),
    TaxonomyKey(key="address.province", description="Província", value_type=S),
    TaxonomyKey(key="address.country", description="País", value_type=S),
    TaxonomyKey(key="social_security.number", description="Número d'afiliació a la Seguretat Social (NAF/NUSS)", value_type=S),
    TaxonomyKey(key="health.cip", description="Codi de la targeta sanitària individual (CIP/TSI)", value_type=S),
    TaxonomyKey(key="bank.iban", description="IBAN del compte bancari per a pagaments i devolucions", value_type=S),
    TaxonomyKey(key="work.status", description="Situació laboral (assalariat, autònom, aturat...)", value_type=S),
    TaxonomyKey(key="work.iae_code", description="Codi d'activitat econòmica (IAE/CNAE) per a treball autònom", value_type=S),
    TaxonomyKey(key="family.large_family", description="Té el títol de família nombrosa", value_type=B),
    TaxonomyKey(key="documents.id_scan", description="Còpia escanejada del document d'identitat", value_type=F),
    TaxonomyKey(key="documents.photo", description="Fotografia de mida carnet", value_type=F),
]

BY_KEY = {t.key: t for t in TAXONOMY}
