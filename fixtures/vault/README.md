# Instantànies del dipòsit

Continguts de prova del dipòsit de dades per a demostracions i depuració. **Totes les dades són
fictícies**: no hi poseu mai dades personals reals. El dipòsit conté les dades d'una sola persona.

| Instantània | Contrasenya | Ús |
| --- | --- | --- |
| `empty` | (cap: la primera contrasenya que s'escrigui crea el dipòsit) | Primera execució |
| `demo` | `demo` | Persona de demostració; una dada caducada i una a punt de caducar |
| `debug` | `debug` | Casos límit: tots els estats de caducitat, tipus de valor, text llarg i amb caràcters especials, una clau fora de la llista inicial |

Format: `description`, `password` (`null` = dipòsit no creat) i `entries`. Cada entrada és un
`VaultEntryWrite` (`src/backend/app/schemas.py`) amb un camp opcional `expires_in_days`, que es
calcula a partir del dia en què es carrega la instantània perquè "caducada" i "caduca aviat"
continuïn sent certs amb el temps. Les claus segueixen la regla de noms (`espai_de_noms.nom`, en
català i sense caràcters especials, amb un espai de noms de la llista tancada de
`src/backend/app/vault/keys.py`). Les claus de la llista inicial (`seed_keys.py`) ja porten
l'etiqueta i la descripció. Una clau que no hi és ha de portar `label` i, si cal, `description`
a la mateixa entrada: el carregador la defineix amb `origin = snapshot`. Etiquetes i descripcions
descriuen la dada, mai no contenen el valor. No indiqueu `source`: el carregador desa totes les
entrades amb `source = snapshot`.

## Carregar una instantània

Carregar una instantània **esborra el dipòsit local** (`data/app.sqlite`: dades, contrasenya
mestra i registre d'auditoria) i el deixa bloquejat.

- En arrencar: `make dev SNAPSHOT=demo`.
- En qualsevol moment, amb el backend aturat: `make vault-snapshot NAME=demo` (sense `NAME` les
  llista).
- Amb el backend en mode de desenvolupament (`make dev` activa `DEV_MODE`):
  `curl -X POST localhost:8000/api/dev/vault/snapshots/demo`, o el selector de la pestanya del
  dipòsit. `GET /api/dev/vault/snapshots` les llista. Sense `DEV_MODE` aquestes rutes retornen 404.

Per afegir-ne una, deseu un fitxer `<nom>.json` en aquesta carpeta. `make test` valida tots els
fitxers.
