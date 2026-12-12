"""Load the GenCat procedures catalogue into the catalogue DB.

Run: `uv run python -m app.catalogue.ingest` (from src/backend).

The catalogue is loaded offline from the bundle in `app/catalogue/data/` (see its README): the
procedures of the dataset already grouped into procedure → modalities → steps → channels, with
cleaned text. `fetch_rows` and `group_rows` (download and group the raw Socrata rows here) are
not implemented yet; the bundle is produced by the pipeline of the tramits-assistant repository.

Dataset facts (checked 2026-12-11):
- Socrata endpoint, ~32.5k rows; ~15.4k with `idioma == 'ca'`, ~2,400 distinct `id`.
- One row per (procedure, modality, step): group by `id`, then `modalitat_titol`, then `pas_id`.
- `categories` and `perfils` are '|'-separated. `categories` is not one path: it lists every topic
  of the procedure, each followed by its subtopics ('Per temes|Indústria i energia|Indústria|
  Recerca i innovació|Innovació'). The bundle keeps that order without the root label.
- URL columns come as {"url": "..."} objects.
- Downloadable forms: `canal_presencial_formulari_2` (mostly PDFs, ~527 ca rows).
"""

import json
from collections.abc import Iterable, Iterator
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from app.schemas import (
    Channel,
    Modality,
    ProcedureDetail,
    ProcedureForm,
    RelatedProcedure,
    Step,
)

PAGE_SIZE = 50_000
LANGUAGE = "ca"
BUNDLE_DIR = Path(__file__).resolve().parent / "data"
SUMMARY_CHARS = 240

# Channel keys of the bundle → Channel.kind
CHANNEL_KINDS = {
    "internet": "internet",
    "presencial": "presencial",
    "videoatencio": "videoatencio",
    "telefonic": "telefonic",
    "correu_electronic": "email",
    "correu_postal": "postal",
    "movil": "mobil",
}


def fetch_rows(dataset_url: str, language: str = LANGUAGE) -> Iterator[dict[str, Any]]:
    """Page through the Socrata API (`$limit`/`$offset`/`$where=idioma='ca'`) and yield raw rows.
    Cache the raw download under DATA_DIR so re-ingesting works offline."""
    raise NotImplementedError


def group_rows(rows: Iterable[dict[str, Any]]) -> list[ProcedureDetail]:
    """Group raw rows into procedures → modalities → steps, mapping columns to schema fields.
    Deduplicate channels; parse the four `pas_terminiN_*` deadline pairs; split category paths."""
    raise NotImplementedError


# --- bundle ---------------------------------------------------------------------------------


def read_bundle(bundle_dir: Path = BUNDLE_DIR) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Cleaned records and the map older edition id → latest edition id."""
    records = json.loads((bundle_dir / f"tramits_{LANGUAGE}.json").read_text(encoding="utf-8"))
    series_path = bundle_dir / f"series_{LANGUAGE}.json"
    latest = {}
    if series_path.exists():
        latest = json.loads(series_path.read_text(encoding="utf-8")).get("latest_edition", {})
    return records, latest


def read_relations(bundle_dir: Path = BUNDLE_DIR) -> dict[str, list[dict[str, Any]]]:
    """Reliable relations per procedure id (relacions_<lang>.json); empty when the file is absent."""
    path = bundle_dir / f"relacions_{LANGUAGE}.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8")).get("relations", {})


def direct_form_url(url: str) -> str:
    """web.gencat.cat/redirect?uri=/shared/... → web.gencat.cat/shared/...: the redirect service now
    sends these links to the procedure search page, while the path itself still serves the file."""
    parts = urlsplit(url)
    if parts.netloc == "web.gencat.cat" and parts.path == "/redirect":
        uri = parse_qs(parts.query).get("uri", [""])[0]
        if uri.startswith("/") and not uri.startswith("//"):
            return f"https://web.gencat.cat{uri}"
    return url


_DOCUMENTS = ("pdf", "docx", "xlsx")


def _is_document(url: str) -> bool:
    from app.catalogue.flows import guess_form_format

    return guess_form_format(url or "") in _DOCUMENTS


def _file_name(url: str) -> str:
    return unquote(urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1])


def forms_of(modalities: list[Modality]) -> list[ProcedureForm]:
    """Document forms (PDF, Word, Excel) linked from the steps' channels, once each. Online
    channels that link a file to download (e.g. 23596's .../A1316.docx) count too, named after
    the file: the dataset gives them no title."""
    from app.catalogue.flows import guess_form_format

    out: dict[str, ProcedureForm] = {}
    for m in modalities:
        for step in m.steps:
            for ch in step.channels:
                link = ch.form_url or (ch.url if ch.kind == "internet" else None) or ""
                fmt = guess_form_format(link)
                url = direct_form_url(link)
                if url and fmt in _DOCUMENTS and url not in out:
                    out[url] = ProcedureForm(
                        title=ch.form_title or (_file_name(url) if not ch.form_url else "") or "Formulari",
                        url=url,
                        format=fmt,
                        modality=m.title,
                    )
    return list(out.values())


def merge_steps(steps: list[Step]) -> list[Step]:
    """The dataset repeats a step once per channel or document, under the same `pas` (23596 has
    20 rows for 4 steps): one step per id, with all its channels, in first-seen order."""
    out: dict[str, Step] = {}
    for s in steps:
        m = out.get(s.id)
        if m is None:
            out[s.id] = s.model_copy(deep=True)
            continue
        m.title = m.title or s.title
        for f in ("description", "notice"):
            a, b = getattr(m, f), getattr(s, f)
            if b and b not in a:
                setattr(m, f, f"{a}\n\n{b}" if a else b)
        m.deadlines += [d for d in s.deadlines if d not in m.deadlines]
        m.channels += s.channels
    return list(out.values())


def normalise(detail: ProcedureDetail) -> ProcedureDetail:
    """Steps merged by id, document links counted as forms and kept out of the online links.
    Applied on ingest and when a stored procedure is read, so catalogues ingested before this
    are right without a new ingest."""
    modalities = [m.model_copy(update={"steps": merge_steps(m.steps)}) for m in detail.modalities]
    return detail.model_copy(update={
        "modalities": modalities,
        "forms": forms_of(modalities),
        "online_urls": [u for u in detail.online_urls if not _is_document(u)],
    })


def related_of(
    items: list[dict[str, Any]], titles: dict[str, tuple[str, str | None]]
) -> list[RelatedProcedure]:
    """Bundle relations of one procedure; title and URL of catalogue ones come from the catalogue."""
    out = []
    for r in items:
        known = titles.get(str(r["id"]))
        out.append(
            RelatedProcedure(
                id=str(r["id"]),
                title=known[0] if known else r.get("title") or "",
                url=known[1] if known else r.get("url"),
                kind=r["kind"],
                source=r["source"],
                evidence=r.get("evidence") or "",
                in_catalogue=known is not None,
            )
        )
    return out


def category_paths(categories: list[str], topics: list[str]) -> list[list[str]]:
    """['Treball', 'Cooperatives', 'Salut'] with topics ['Treball', 'Salut'] →
    [['Treball', 'Cooperatives'], ['Salut']]: each subtopic hangs from the topic before it."""
    paths: list[list[str]] = []
    current: str | None = None
    has_child = False
    for c in categories:
        if c in topics:
            if current is not None and not has_child:
                paths.append([current])
            current, has_child = c, False
        else:
            paths.append([current, c] if current else [c])
            has_child = True
    if current is not None and not has_child:
        paths.append([current])
    return paths


def summary_of(text: str, limit: int = SUMMARY_CHARS) -> str:
    """First line of the description, cut at a word boundary."""
    first = (text or "").strip().split("\n", 1)[0]
    if len(first) <= limit:
        return first
    return first[:limit].rsplit(" ", 1)[0] + "…"


def _date(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def _channel(key: str, c: dict[str, Any]) -> Channel | None:
    kind = CHANNEL_KINDS.get(key)
    if kind is None:
        return None
    return Channel(
        kind=kind,
        description=c.get("descripcio") or "",
        notice=c.get("avis") or "",
        url=c.get("plataforma_departamental_url") or c.get("plataforma_corporativa_url") or None,
        form_title=c.get("document_titol") or None,
        form_url=c.get("document_url") or None,
    )


# Catalogue `estat_termini` → TermInfo.term_status (#139). Anything else means no application period.
TERM_STATUS = {"obert": "open", "proper": "upcoming", "tancat": "closed", "sense_termini": "no_term"}


def term_status_of(rec: dict[str, Any]) -> str:
    return TERM_STATUS.get(str(rec.get("estat_termini") or "").strip().lower(), "no_term")


def to_detail(rec: dict[str, Any]) -> ProcedureDetail:
    """Map one bundle record to the API schema. Modality ids are their 1-based order; step ids
    are '<modality>.<pas>'. `other_documentation` holds the dataset's `modalitat_altres_informacions`
    (headed by its title when it has one)."""
    modalities = []
    for mi, m in enumerate(rec.get("modalitats") or [], 1):
        steps = []
        for p in m.get("passos") or []:
            channels = [ch for k, c in (p.get("canals") or {}).items() if (ch := _channel(k, c))]
            steps.append(Step(
                id=f"{mi}.{p.get('pas') or len(steps) + 1}",
                title=p.get("titol") or "",
                description=p.get("descripcio") or "",
                notice=p.get("avis") or "",
                deadlines=[(_date(t.get("inici")), _date(t.get("fi"))) for t in p.get("terminis") or []],
                channels=channels,
            ))
        extra = m.get("informacio_addicional") or ""
        if extra and m.get("informacio_addicional_titol"):
            extra = m["informacio_addicional_titol"] + "\n" + extra
        modalities.append(Modality(
            id=str(mi),
            title=m.get("titol") or "",
            deadlines=m.get("terminis") or "",
            fees=m.get("taxes") or "",
            documentation=m.get("documentacio") or "",
            other_documentation=extra,
            requirements=m.get("requisits") or "",
            plain_language=bool(m.get("comunicacio_clara")),
            steps=steps,
        ))
    urls = [u for u in [rec.get("url"), *(rec.get("urls_tramitacio") or [])] if u]
    return normalise(ProcedureDetail(
        id=str(rec["id"]),
        title=rec.get("titol") or "",
        summary=summary_of(rec.get("que_es") or ""),
        categories=category_paths(rec.get("categories") or [], rec.get("temes") or []),
        profiles=[p for p in rec.get("perfils") or [] if p],
        online=bool(rec.get("per_internet")),
        organism=(rec.get("organisme") or {}).get("nom") or "",
        description=rec.get("que_es") or "",
        audience=rec.get("a_qui_va_dirigit") or "",
        source_urls=list(dict.fromkeys(urls)),
        modalities=modalities,
        url=rec.get("url") or None,
        online_urls=list(dict.fromkeys(u for u in rec.get("urls_tramitacio") or [] if u)),
        forms=forms_of(modalities),
        term_status=term_status_of(rec),
        next_opening=_date(rec.get("proxima_obertura")),
    ))


# --- load -----------------------------------------------------------------------------------


def load(procedures: list[ProcedureDetail], extra: dict[str, dict[str, str]] | None = None) -> None:
    """Replace the catalogue tables and rebuild the search indexes (see search.build_index).
    `extra` maps a procedure id to columns that are not part of ProcedureDetail (`tipus`,
    `latest_edition`). Cached flows are kept."""
    from app.catalogue.models import Procedure
    from app.db import CatalogueSession, catalogue_engine

    extra = extra or {}
    table = Procedure.__table__
    table.drop(catalogue_engine, checkfirst=True)  # also picks up column changes
    table.create(catalogue_engine)
    with CatalogueSession() as db:
        for p in procedures:
            x = extra.get(p.id, {})
            db.add(Procedure(
                id=p.id,
                title=p.title,
                summary=p.summary,
                categories=p.categories,
                profiles=p.profiles,
                online=p.online,
                organism=p.organism,
                tipus=x.get("tipus", ""),
                latest_edition=x.get("latest_edition") or p.id,
                term_status=p.term_status,
                next_opening=p.next_opening.isoformat() if p.next_opening else None,
                detail=p.model_dump(mode="json"),
            ))
        db.commit()
    try:
        from app.catalogue import search

        search.build_index()
    except NotImplementedError:
        pass


def load_bundle(bundle_dir: Path = BUNDLE_DIR) -> int:
    """Load the bundled catalogue. Returns the number of procedures."""
    records, latest = read_bundle(bundle_dir)
    procedures = [to_detail(r) for r in records]
    relations = read_relations(bundle_dir)
    titles = {p.id: (p.title, p.url) for p in procedures}
    for p in procedures:
        p.related = related_of(relations.get(p.id, []), titles)
    extra = {
        str(r["id"]): {"tipus": r.get("tipus") or "", "latest_edition": latest.get(str(r["id"]), "")}
        for r in records
    }
    load(procedures, extra)
    return len(procedures)


def ensure_current() -> bool:
    """Reload the bundle when an existing catalogue DB predates the current columns (e.g. #139's
    `term_status`): `create_all` never adds columns, and the values come from the bundle. Runs at
    startup (db.init_db). Returns whether it reloaded."""
    from sqlalchemy import inspect, text

    from app.catalogue.models import Procedure
    from app.db import catalogue_engine

    insp = inspect(catalogue_engine)
    if not insp.has_table(Procedure.__tablename__):
        return False
    have = {c["name"] for c in insp.get_columns(Procedure.__tablename__)}
    if set(Procedure.__table__.columns.keys()) <= have:
        return False
    with catalogue_engine.connect() as conn:
        empty = not conn.execute(text("SELECT 1 FROM procedures LIMIT 1")).first()
    if empty or not (BUNDLE_DIR / f"tramits_{LANGUAGE}.json").exists():
        Procedure.__table__.drop(catalogue_engine)
        Procedure.__table__.create(catalogue_engine)
        return False
    load_bundle()
    return True


def main() -> None:
    from app.db import init_db

    init_db()
    n = load_bundle()
    print(f"Loaded {n} procedures into the catalogue DB.")


if __name__ == "__main__":
    main()
