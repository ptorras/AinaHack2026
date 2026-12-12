"""Seed vault key definitions (#60, design/backend/vault-keys.md §1). Loaded into `vault_keys`
at startup (catalog.seed); after that they are ordinary keys with `origin = seed`, and the user
can add others. A seed row the user edited keeps the user's text.

Labels are short Catalan names for the UI; descriptions are one precise Catalan sentence that the
agents match against; aliases are other names for the same data, in Catalan and Spanish (the
mapping agent's exact-match table and the search index, design/backend/search.md). None of them
may contain a value (lint.py). Keys describe a single individual: dependants and companies are
out of scope. No `file` keys until files can be stored (#67).
"""

from dataclasses import dataclass, field

from app.schemas import ValueType

S, D, B = ValueType.STRING, ValueType.DATE, ValueType.BOOLEAN


@dataclass(frozen=True)
class KeySeed:
    key: str
    label: str
    description: str
    value_type: ValueType = S
    aliases: tuple[str, ...] = field(default_factory=tuple)


SEED_KEYS: list[KeySeed] = [
    KeySeed("identitat.nom", "Nom", "Nom de pila de la persona, tal com consta al document d'identitat.",
            aliases=("nom de pila", "nombre")),
    KeySeed("identitat.primer_cognom", "Primer cognom", "Primer cognom de la persona.",
            aliases=("cognom 1", "cognom1", "primer apellido", "apellido 1")),
    KeySeed("identitat.segon_cognom", "Segon cognom", "Segon cognom de la persona, si en té.",
            aliases=("cognom 2", "cognom2", "segundo apellido", "apellido 2")),
    KeySeed("identitat.nif", "DNI/NIF o NIE",
            "Número del document nacional d'identitat (DNI/NIF) o, per a persones estrangeres, del NIE.",
            aliases=("dni", "nif", "nie", "dni/nie", "dni/nif", "nif/nie", "dni/nif/nie",
                     "document d'identitat", "documento de identidad")),
    KeySeed("identitat.passaport", "Passaport", "Número del passaport.",
            aliases=("número de passaport", "pasaporte", "número de pasaporte")),
    KeySeed("identitat.data_naixement", "Data de naixement", "Data de naixement de la persona.", D,
            aliases=("data naixement", "fecha de nacimiento")),
    KeySeed("identitat.lloc_naixement", "Lloc de naixement", "Municipi i país on va néixer la persona.",
            aliases=("lugar de nacimiento", "municipi de naixement")),
    KeySeed("identitat.nacionalitat", "Nacionalitat", "Nacionalitat de la persona.",
            aliases=("nacionalidad",)),
    KeySeed("identitat.sexe", "Sexe", "Sexe que consta al document d'identitat.",
            aliases=("sexo",)),
    KeySeed("contacte.correu_electronic", "Correu electrònic", "Adreça de correu electrònic de contacte.",
            aliases=("email", "e-mail", "correu electronic", "adreça electrònica", "correo electrónico")),
    KeySeed("contacte.telefon", "Telèfon", "Número de telèfon de contacte.",
            aliases=("telèfon de contacte", "telèfon mòbil", "mòbil", "teléfono", "teléfono de contacto")),
    KeySeed("adreca.via", "Adreça", "Tipus de via, nom del carrer i número del domicili.",
            aliases=("adreça", "domicili", "domicilio", "dirección", "carrer", "via")),
    KeySeed("adreca.pis_porta", "Pis i porta", "Pis i porta del domicili.",
            aliases=("pis", "piso", "planta i porta")),
    KeySeed("adreca.codi_postal", "Codi postal", "Codi postal del domicili.",
            aliases=("cp", "c.p.", "código postal")),
    KeySeed("adreca.municipi", "Municipi", "Municipi del domicili.",
            aliases=("localitat", "població", "municipio", "localidad", "población")),
    KeySeed("adreca.provincia", "Província", "Província del domicili.",
            aliases=("provincia",)),
    KeySeed("adreca.pais", "País", "País del domicili.",
            aliases=("pais",)),
    KeySeed("seguretat_social.numero_afiliacio", "Número d'afiliació a la Seguretat Social",
            "Número d'afiliació a la Seguretat Social (NAF/NUSS).",
            aliases=("naf", "nuss", "número de la seguretat social", "número de afiliación")),
    KeySeed("salut.cip", "Codi de la targeta sanitària",
            "Codi d'identificació personal de la targeta sanitària individual (CIP/TSI).",
            aliases=("cip", "tsi", "targeta sanitària", "tarjeta sanitaria")),
    KeySeed("banc.iban", "IBAN", "IBAN del compte bancari per a pagaments i devolucions.",
            aliases=("compte bancari", "número de compte", "cuenta bancaria")),
    KeySeed("feina.situacio_laboral", "Situació laboral",
            "Situació laboral de la persona (assalariada, autònoma, aturada...).",
            aliases=("situación laboral",)),
    KeySeed("feina.codi_activitat", "Codi d'activitat econòmica",
            "Codi d'activitat econòmica (IAE/CNAE) del treball per compte propi.",
            aliases=("iae", "cnae", "epígraf iae")),
    KeySeed("familia.familia_nombrosa", "Família nombrosa", "Si la persona té el títol de família nombrosa.", B,
            aliases=("títol de família nombrosa", "familia numerosa")),
]

BY_KEY = {k.key: k for k in SEED_KEYS}
