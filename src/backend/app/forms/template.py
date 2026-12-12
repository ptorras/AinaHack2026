"""Templates over vault keys for composite form fields (#74, design/backend/forms.md §Templates).

A template is literal text with slots: `{key}`, `{key?}` (optional) and filters, e.g.
`{identitat.primer_cognom} {identitat.segon_cognom?}` or `{identitat.data_naixement|day}`.
The mapping agent writes templates from key names only; the backend renders them after consent,
with deterministic code. Nothing in a template is ever executed: the parser is hand-written and
the filters are a fixed list.

    parse(t)                        -> Template (keys, AST); TemplateError if malformed
    validate(t, known_keys)         -> Template; TemplateError for unknown keys or filters
    render(t, values, today)        -> str, or None if a required key has no usable value

`values` maps key → plaintext as stored in the vault (dates as ISO `YYYY-MM-DD`, booleans as
`true`/`false`). A filter that cannot apply (a date that does not parse, an IBAN that is not
Spanish, a value with no `map` match) makes that slot unusable, like a missing key.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from datetime import date

TODAY = "today"
_KEY = re.compile(r"[a-z][a-z0-9_]*\.[a-z0-9_]+")


class TemplateError(ValueError):
    """The template is malformed or names a key or filter that does not exist."""


@dataclass(frozen=True)
class Filter:
    name: str
    args: tuple[str, ...] = ()


@dataclass(frozen=True)
class Slot:
    key: str
    optional: bool = False
    filters: tuple[Filter, ...] = ()


Part = str | Slot


@dataclass(frozen=True)
class Template:
    source: str
    parts: tuple[Part, ...]

    @property
    def slots(self) -> list[Slot]:
        return [p for p in self.parts if isinstance(p, Slot)]

    @property
    def keys(self) -> list[str]:
        """Vault keys used, in order of first use. `today` is not a key."""
        return list(dict.fromkeys(s.key for s in self.slots if s.key != TODAY))

    @property
    def required_keys(self) -> list[str]:
        """Keys whose absence makes the whole field missing."""
        req = {s.key for s in self.slots if not s.optional}
        return [k for k in self.keys if k in req]

    @property
    def is_boolean(self) -> bool:
        """A single slot ending in a boolean filter: usable for a checkbox."""
        return (
            len(self.slots) == 1
            and all(isinstance(p, Slot) or not p.strip() for p in self.parts)
            and bool(self.slots[0].filters)
            and self.slots[0].filters[-1].name in _BOOLEAN_FILTERS
        )

    @property
    def single_key(self) -> str | None:
        """The key if the template is just `{key}` (no filters, no text): a plain mapping."""
        if len(self.parts) == 1 and isinstance(s := self.parts[0], Slot) and not s.filters and s.key != TODAY:
            return s.key
        return None


# --- parsing --------------------------------------------------------------------------------


def parse(source: str) -> Template:
    """Literal text and `{...}` slots. `{{` and `}}` are literal braces."""
    parts: list[Part] = []
    text: list[str] = []
    i, n = 0, len(source)
    while i < n:
        c = source[i]
        if c == "{" and source.startswith("{{", i):
            text.append("{")
            i += 2
        elif c == "}" and source.startswith("}}", i):
            text.append("}")
            i += 2
        elif c == "{":
            end = source.find("}", i)
            if end < 0:
                raise TemplateError(f"Falta '}}' a la posició {i}")
            if text:
                parts.append("".join(text))
                text = []
            parts.append(_parse_slot(source[i + 1 : end]))
            i = end + 1
        elif c == "}":
            raise TemplateError(f"'}}' sense '{{' a la posició {i}")
        else:
            text.append(c)
            i += 1
    if text:
        parts.append("".join(text))
    if not any(isinstance(p, Slot) for p in parts):
        raise TemplateError("La plantilla no fa servir cap clau")
    return Template(source, tuple(parts))


def _parse_slot(body: str) -> Slot:
    head, *filters = [s.strip() for s in body.split("|")]
    optional = head.endswith("?")
    key = head[:-1].strip() if optional else head
    if key != TODAY and not _KEY.fullmatch(key):
        raise TemplateError(f"Clau no vàlida: {key!r}")
    parsed = []
    for f in filters:
        # Arguments are ':'-separated (slice:0:4), so no argument can contain ':' or '|'.
        name, *args = f.split(":")
        parsed.append(Filter(name.strip(), tuple(args)))
    return Slot(key, optional, tuple(parsed))


# --- validation -----------------------------------------------------------------------------


def validate(source: str | Template, known_keys: Collection[str]) -> Template:
    """Parse and check every key and filter. Raises TemplateError naming the first problem."""
    t = parse(source) if isinstance(source, str) else source
    for s in t.slots:
        if s.key != TODAY and s.key not in known_keys:
            raise TemplateError(f"Clau desconeguda: {s.key}")
        for f in s.filters:
            spec = _FILTERS.get(f.name)
            if spec is None:
                raise TemplateError(f"Filtre desconegut: {f.name}")
            check, _ = spec
            check(f.args)
    return t


def _no_args(args: tuple[str, ...]) -> None:
    if args:
        raise TemplateError("Aquest filtre no té arguments")


def _check_slice(args: tuple[str, ...]) -> None:
    if len(args) != 2 or not all(re.fullmatch(r"-?\d*", a) for a in args):
        raise TemplateError("slice necessita dos enters: slice:a:b")


_DATE_DIRECTIVES = set("dmYy")


def _check_date(args: tuple[str, ...]) -> None:
    if len(args) != 1 or not args[0]:
        raise TemplateError("date necessita un format: date:%d/%m/%Y")
    for m in re.finditer(r"%(.)", args[0]):
        if m.group(1) not in _DATE_DIRECTIVES:
            raise TemplateError(f"Format de data no admès: %{m.group(1)} (només %d %m %Y %y)")


def _check_map(args: tuple[str, ...]) -> None:
    if len(args) != 1 or not _map_pairs(args[0]):
        raise TemplateError("map necessita parelles: map:M=Home,F=Dona")


_IBAN_PARTS = {"country": (0, 2), "check": (2, 4), "entity": (4, 8), "office": (8, 12), "dc": (12, 14), "account": (14, 24)}


def _check_iban(args: tuple[str, ...]) -> None:
    if len(args) != 1 or args[0] not in _IBAN_PARTS:
        raise TemplateError(f"iban necessita una part: {', '.join(_IBAN_PARTS)}")


_PIS_PORTA_PARTS = ("pis", "porta")


def _check_pis_porta(args: tuple[str, ...]) -> None:
    if len(args) != 1 or args[0] not in _PIS_PORTA_PARTS:
        raise TemplateError("pis_porta necessita una part: pis, porta")


# --- rendering ------------------------------------------------------------------------------


class _Unusable(Exception):
    """A filter cannot apply to this value: the slot counts as missing."""


def render(source: str | Template, values: Mapping[str, str], today: date | None = None) -> str | None:
    """The field's value. None when a required slot has no usable value or nothing is left."""
    t = parse(source) if isinstance(source, str) else source
    today = today or date.today()
    out: list[str] = []
    dropped = False
    for p in t.parts:
        if isinstance(p, str):
            out.append(p)
            continue
        raw = today.isoformat() if p.key == TODAY else values.get(p.key)
        try:
            if raw is None or not str(raw).strip():
                raise _Unusable
            v = str(raw)
            for f in p.filters:
                v = _FILTERS[f.name][1](v, f.args, today)
            if not v:
                raise _Unusable
        except _Unusable:
            if not p.optional:
                return None
            dropped = True
            continue
        out.append(v)
    text = "".join(out)
    text = _tidy(text) if dropped else text
    return text if text.strip() else None


def _tidy(text: str) -> str:
    """Separators left around a dropped optional part: doubled spaces, ` ,`, `, ,`, trailing ones."""
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\s+([,;.)])", r"\1", text)
    text = re.sub(r"\(\s+", "(", text)
    text = re.sub(r"([,;/-])(\s*[,;/-])+", r"\1", text)
    text = re.sub(r"\(\s*\)", "", text)
    return text.strip().strip(",;/-").strip()


def _fold(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn").casefold().strip()


def _parse_date(v: str) -> date:
    v = v.strip()
    for pat, order in ((r"(\d{4})-(\d{1,2})-(\d{1,2})", "ymd"), (r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", "dmy")):
        if m := re.fullmatch(pat, v):
            parts = dict(zip(order, map(int, m.groups()), strict=True))
            try:
                return date(parts["y"], parts["m"], parts["d"])
            except ValueError:
                break
    raise _Unusable


def _age(born: date, today: date) -> int:
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def _slice(v: str, args: tuple[str, ...], _: date) -> str:
    a, b = (int(x) if x else None for x in args)
    return v[a:b]


def _date(v: str, args: tuple[str, ...], _: date) -> str:
    d = _parse_date(v)
    return args[0].replace("%d", f"{d.day:02d}").replace("%m", f"{d.month:02d}").replace(
        "%Y", f"{d.year:04d}"
    ).replace("%y", f"{d.year % 100:02d}")


def _map_pairs(arg: str) -> dict[str, str]:
    pairs = {}
    for item in arg.split(","):
        if "=" not in item:
            return {}
        k, v = item.split("=", 1)
        if not k.strip() or not v.strip():
            return {}
        pairs[_fold(k)] = v.strip()
    return pairs


def map_targets(arg: str) -> list[str]:
    """The form-side values of a `map:` argument (A=X,B=Y → [X, Y])."""
    return list(_map_pairs(arg).values())


def _map(v: str, args: tuple[str, ...], _: date) -> str:
    out = _map_pairs(args[0]).get(_fold(v))
    if out is None:
        raise _Unusable
    return out


_NIE = re.compile(r"[XYZ]\d{7}[A-Z]")
_DNI = re.compile(r"\d{8}[A-Z]")


def _doc_type(v: str, _a: tuple[str, ...], _t: date) -> str:
    s = re.sub(r"[\s.-]", "", v).upper()
    if _DNI.fullmatch(s):
        return "DNI"
    if _NIE.fullmatch(s):
        return "NIE"
    raise _Unusable


def _iban(v: str, args: tuple[str, ...], _: date) -> str:
    s = re.sub(r"\s", "", v).upper()
    if not re.fullmatch(r"ES\d{22}", s):
        raise _Unusable  # the parts are defined for Spanish IBANs only
    a, b = _IBAN_PARTS[args[0]]
    return s[a:b]


def _pis_porta(v: str, args: tuple[str, ...], _: date) -> str:
    """"3r 2a" → pis "3r", porta "2a": split at the first space or comma (#173). A value
    with one part ("Àtic") is the floor only."""
    parts = re.split(r"[\s,]+", v.strip(" ,"), maxsplit=1)
    i = _PIS_PORTA_PARTS.index(args[0])
    if i >= len(parts) or not parts[i]:
        raise _Unusable
    return parts[i]


def _digits(v: str, *_: object) -> str:
    return re.sub(r"\D", "", v)


_Apply = Callable[[str, tuple[str, ...], date], str]


def _simple(fn: Callable[[str], str]) -> _Apply:
    return lambda v, _a, _t: fn(v)


_FILTERS: dict[str, tuple[Callable[[tuple[str, ...]], None], _Apply]] = {
    # text
    "upper": (_no_args, _simple(str.upper)),
    "lower": (_no_args, _simple(str.lower)),
    "title": (_no_args, _simple(str.title)),
    "strip": (_no_args, _simple(str.strip)),
    "digits": (_no_args, _digits),
    "nospace": (_no_args, _simple(lambda v: re.sub(r"\s", "", v))),
    "slice": (_check_slice, _slice),
    # date
    "date": (_check_date, _date),
    "day": (_no_args, lambda v, _a, _t: f"{_parse_date(v).day:02d}"),
    "month": (_no_args, lambda v, _a, _t: f"{_parse_date(v).month:02d}"),
    "year": (_no_args, lambda v, _a, _t: f"{_parse_date(v).year:04d}"),
    "age": (_no_args, lambda v, _a, t: str(_age(_parse_date(v), t))),
    "is_adult": (_no_args, lambda v, _a, t: "true" if _age(_parse_date(v), t) >= 18 else "false"),
    # map
    "map": (_check_map, _map),
    "doc_type": (_no_args, _doc_type),
    # IBAN
    "iban": (_check_iban, _iban),
    # floor and door, stored together (adreca.pis_porta)
    "pis_porta": (_check_pis_porta, _pis_porta),
}
_BOOLEAN_FILTERS = {"is_adult"}

FILTER_NAMES = tuple(_FILTERS)
