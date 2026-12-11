"""Seed vault keys (D8). The mapping agent maps form fields onto these keys, so keep the
descriptions precise and value-free. Descriptions are in Catalan: the UI shows them and the
mapping agent matches them against Catalan form labels. Key ids follow the naming rules in
`app/vault/keys.py` (Catalan, `namespace.nom`, closed namespaces). This list is only a starting
point: other keys are allowed (#60, design/backend/vault-keys.md). Keys describe a single
individual: dependants and companies are out of scope for now. No `file` keys until files can be
stored (#67)."""

from app.schemas import TaxonomyKey, ValueType

S, D, B = ValueType.STRING, ValueType.DATE, ValueType.BOOLEAN

TAXONOMY: list[TaxonomyKey] = [
    TaxonomyKey(key="identitat.nom", description="Nom", value_type=S),
    TaxonomyKey(key="identitat.primer_cognom", description="Primer cognom", value_type=S),
    TaxonomyKey(key="identitat.segon_cognom", description="Segon cognom", value_type=S),
    TaxonomyKey(key="identitat.nif", description="Número de DNI/NIF o NIE", value_type=S),
    TaxonomyKey(key="identitat.passaport", description="Número de passaport", value_type=S),
    TaxonomyKey(key="identitat.data_naixement", description="Data de naixement", value_type=D),
    TaxonomyKey(key="identitat.lloc_naixement", description="Municipi i país de naixement", value_type=S),
    TaxonomyKey(key="identitat.nacionalitat", description="Nacionalitat", value_type=S),
    TaxonomyKey(key="identitat.sexe", description="Sexe que consta al document d'identitat", value_type=S),
    TaxonomyKey(key="contacte.correu_electronic", description="Adreça electrònica de contacte", value_type=S),
    TaxonomyKey(key="contacte.telefon", description="Telèfon de contacte", value_type=S),
    TaxonomyKey(key="adreca.via", description="Tipus de via, nom i número", value_type=S),
    TaxonomyKey(key="adreca.pis_porta", description="Pis i porta", value_type=S),
    TaxonomyKey(key="adreca.codi_postal", description="Codi postal", value_type=S),
    TaxonomyKey(key="adreca.municipi", description="Municipi", value_type=S),
    TaxonomyKey(key="adreca.provincia", description="Província", value_type=S),
    TaxonomyKey(key="adreca.pais", description="País", value_type=S),
    TaxonomyKey(key="seguretat_social.numero_afiliacio", description="Número d'afiliació a la Seguretat Social (NAF/NUSS)", value_type=S),
    TaxonomyKey(key="salut.cip", description="Codi de la targeta sanitària individual (CIP/TSI)", value_type=S),
    TaxonomyKey(key="banc.iban", description="IBAN del compte bancari per a pagaments i devolucions", value_type=S),
    TaxonomyKey(key="feina.situacio_laboral", description="Situació laboral (assalariat, autònom, aturat...)", value_type=S),
    TaxonomyKey(key="feina.codi_activitat", description="Codi d'activitat econòmica (IAE/CNAE) per a treball autònom", value_type=S),
    TaxonomyKey(key="familia.familia_nombrosa", description="Té el títol de família nombrosa", value_type=B),
]

BY_KEY = {t.key: t for t in TAXONOMY}
