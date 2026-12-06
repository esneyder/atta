"""Memoria cultivada (F3 T4, S6; arquitectura §8 K1 y §10; PLAN §6.1 G9 y G12).

The Cultivadora as deterministic code. A person's `feedback-<k>.md` also counts: only its
`PREVENTION: <rule>` lines (J5). `collect(job_dir)` reads every `round-*/review-*.md` and
`round-*/refute*.md` of a job and keeps each `PREVENTION:` line of a review with findings (`CHANGES`, or a `PASS` with
minors) that still has at least one finding the Refutador did not refute (a finding with any UPHELD line
stands, as in next.py; a clean PASS never counts). `Lessons(root)` owns
`<root>/atta/memory/lessons/<slug>.md` (M2 J2): ONE FILE PER LESSON, each a single `## <slug>`
section, parsed and written deterministically, replaced atomically under the lock of
`atta/memory/` (the spine's own writes into a job worktree pass `lock=False`: the worktree is
the spine's alone and a `.lock` file there would dirty it). Every file stays within
MAX_FILE_CHARS (800): the rule is cut to RULE_CHARS, at most MAX_CASES cases, case paths are
saved relative to the repo (an absolute path inside the project loses its prefix) and, when a
file is still too long, variants, paths and old cases are dropped step by step.

The first versions kept every lesson in `atta/memory/lessons.md`, untracked. That legacy file is
still read (its lessons are the base of `load()` until a lesson has a file of its own) and
`migrate_legacy` converts it into per-lesson files (the spine does that inside the job's spine
commit, so it reaches the base through the PR).

A lesson is an evolving topic, not a log (G9): `upsert` finds the most similar existing rule
(token Jaccard ≥ 0.6 after lowercasing, accent folding and stopword removal) and updates it —
new case first, at most 5 cases, `Veces` counts distinct jobs, the rule text stays and a new
phrasing is kept under `Variantes:` (newest first, at most 3) only when it is < 0.9 similar to
every phrasing already there. Otherwise it creates a lesson. `harvest(job_id)` is collect +
upsert for one job and idempotent by itself: it writes only the lessons that change, and when
folding the job's preventions changes nothing (the job already is a case of each lesson, with
those paths) it answers `already` and writes nothing. There is no `.harvested` file any more: a
tracked list of job ids would conflict between parallel jobs, while the lesson files themselves
are the record (and a job that comes back from `build` with new preventions is harvested again).
`relevant(paths, text=)` picks lessons for a prompt within BUDGET_CHARS (G12): only those that
match by path (or by issue-title words), never filler by `Veces` (J4).

Consolidation (S4, G9): the pure functions `stem`, `find_similar` and `near_duplicate_groups` decide
what is "the same lesson" from the rule text alone (no slugs, no file format), so they keep
working if the lessons move to `atta/memory/lessons/<slug>.md` (PLAN §6.4.1, M2). Two rules are the
same lesson when their token Jaccard is ≥ 0.6 or when they share the same *stem* (the first
MAX_SLUG_WORDS tokens, at least MIN_STEM_TOKENS of them) and Jaccard ≥ STEM_SIMILARITY (0.4): the
rule that used to get a `-2` slug is the one with the same stem and a different tail, but a stem
alone (a template head) never merges different rules. The best score wins, so an exact duplicate
keeps its own lesson. Versioning the memory in git is J2.

Ratchet (K1, F3.x T3): `ratchet(open_issue)` calls `open_issue(lesson)` once for every lesson that is
mechanizable (`ast-grep` or `test`), seen in RATCHET_TIMES or more jobs and still without an issue,
and keeps the returned number right away (one atomic write per issue, under the lock) in the
untracked sidecar `<jobs>/.ratchet.json` (J2: never in a tracked lesson file, which would dirty the
main checkout), so a lesson never gets a second issue.

CLI (wired by cli.py): `atta memory` lists the lessons; `atta memory harvest <job>` is a DRY RUN
(J2: tracked lesson files are never written in the main checkout; the spine harvests into the job's
worktree, in its commit). The lock of `Lessons` lives under `<jobs>/.locks/memory/`, never in
`atta/memory/`.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import os
import posixpath
import re
import tempfile
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from fnmatch import fnmatchcase
from pathlib import Path

from .ids import InvalidId, sanitize_id
from .lock import LockTimeout, job_lock
from .paths import project_rel, root_of_job_dir
from .store import _replace
from .timeutil import utcnow

MEMORY_RELPATH = Path("atta") / "memory"
LESSONS_DIR = "lessons"
LESSONS_FILE = "lessons.md"  # the legacy single file (untracked, before J2)
LEGACY_LABEL = "atta/memory/lessons.md"
LESSONS_LABEL = "atta/memory/lessons/"
MIGRATED_SUFFIX = ".migrated"
MAX_FILE_CHARS = 800

MERGE_SIMILARITY = 0.6
STEM_SIMILARITY = 0.4  # a shared stem merges only rules at least this similar
SAME_SIMILARITY = 0.9
MAX_CASES = 5
MAX_VARIANTS = 3
MAX_SLUG_WORDS = 6
MAX_SLUG_CHARS = 60
MIN_STEM_TOKENS = 3
REPEATED_TIMES = 3  # a lesson seen this often should become a check (doctor)
BUDGET_CHARS = 1500
RULE_CHARS = 300
MECHANIZABLE = ("ast-grep", "test", "no")
RATCHET_MECHANIZABLE = ("ast-grep", "test")
RATCHET_TIMES = 2
OK, REFUSED = 0, 2

STOPWORDS = frozenset("""
a al algo como con de del e el en entre es esta este esto la las le les lo los mas mismo muy
no o para pero por que se si sin sobre son su sus un una unas uno unos y ya
an and are as at be by do does each every for from if in into is it its not of on or so than
that the their then this to was were when which while with
""".split())

HEADER = ("# Lecciones de Atta\n\n"
          "Memoria cultivada: la escribe `atta memory harvest` con las `PREVENTION:` de las "
          "revisiones. Una lección por tema; las parecidas se actualizan, no se repiten.\n")

_ROUND = re.compile(r"round-(\d+)\Z")
_REVIEW = re.compile(r"review-(.+)\.md\Z")
_FINDING_AT = re.compile(r"^- \[(blocker|major|minor)\] `?([^\s`]+)`?", re.M)
_REFUTE_LINE = re.compile(r"^- (UPHELD|REFUTED) `?([^\s`]+)`? `?([^\s`]+)`?(?:\s|$)", re.M)
_PREVENTION = re.compile(r"^[ \t]*PREVENTION:[ \t]*(.*)$", re.M)
_LINE_SUFFIX = re.compile(r":\d+(?:[-:]\d+)*\Z")
_QUOTED = re.compile(r"""^(?:(?:checklist|bug-core|ítem|item)[^"“«']*)?["“«'](.+?)["”»']\s*\.?\Z""",
                     re.I)
_SLUG = re.compile(r"[0-9a-z][0-9a-z-]*\Z")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
_FIELD = re.compile(r"(Regla|Variantes|Casos|Veces|Actualizada|Mecanizable|Issue):[ \t]*(.*)\Z")
_ISSUE = re.compile(r"#([1-9][0-9]*)\Z")


class LessonsError(RuntimeError):
    """lessons.md is unreadable or damaged, or the job to harvest does not exist."""


@dataclass
class Lesson:
    slug: str
    rule: str
    cases: list = field(default_factory=list)  # [(job_id, [path, ...])], newest first
    times: int = 1
    updated: str = ""
    mechanizable: str | None = None
    variants: list = field(default_factory=list)
    issue: int | None = None  # the `atta:ratchet` issue opened for it (K1)


# ---------------------------------------------------------------- text helpers

def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text or "")
    return decomposed.encode("ascii", "ignore").decode("ascii").lower()


def tokens(text: str) -> list[str]:
    """Words of `text`, lowercased, accent-folded, without stopwords (order kept)."""
    return [w for w in re.findall(r"[0-9a-z]+", _fold(text)) if w not in STOPWORDS]


def similarity(a: str, b: str) -> float:
    """Jaccard index of the token sets of two rules; 0.0 when either has no tokens."""
    sa, sb = set(tokens(a)), set(tokens(b))
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def stem(rule: str) -> str:
    """First MAX_SLUG_WORDS tokens of `rule` joined by `-`; '' when it has fewer than
    MIN_STEM_TOKENS (too short to say two rules are the same by prefix alone)."""
    words = tokens(rule)[:MAX_SLUG_WORDS]
    return "-".join(words) if len(words) >= MIN_STEM_TOKENS else ""


def rules_match(a: str, b: str) -> float:
    """Jaccard similarity, raised to MERGE_SIMILARITY when the rules share a stem and are at
    least STEM_SIMILARITY alike (a template head alone is not the same rule). Exact text keeps 1.0,
    so it beats a stem-qualified match."""
    score = similarity(a, b)
    sa = stem(a)
    if sa and sa == stem(b) and STEM_SIMILARITY <= score < MERGE_SIMILARITY:
        return MERGE_SIMILARITY
    return score


def find_similar(lessons: list, rule: str):
    """(lesson, score) of the existing lesson that `rule` restates, or (None, 0.0).

    Compares the rule with the rule and the variants of every lesson; the best score wins
    (the first one on ties) and must reach MERGE_SIMILARITY (see rules_match)."""
    best, best_score = None, 0.0
    for lesson in lessons:
        score = max(rules_match(rule, text) for text in [lesson.rule, *lesson.variants])
        if score > best_score:
            best, best_score = lesson, score
    if best_score < MERGE_SIMILARITY:
        return None, 0.0
    return best, best_score


def near_duplicate_groups(lessons: list) -> list[list]:
    """Groups (size ≥ 2, file order) of lessons that restate each other, by rule only."""
    parent = list(range(len(lessons)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, a in enumerate(lessons):
        for j in range(i + 1, len(lessons)):
            if rules_match(a.rule, lessons[j].rule) >= MERGE_SIMILARITY:
                parent[root(j)] = root(i)
    groups: dict[int, list] = {}
    for i, lesson in enumerate(lessons):
        groups.setdefault(root(i), []).append(lesson)
    return [g for g in groups.values() if len(g) > 1]


def _clean(text: str) -> str:
    return " ".join((text or "").split())


def generalize(prevention: str) -> str:
    """The rule of a PREVENTION line: one line, without a `checklist item "…"` wrapper."""
    text = _clean(prevention)
    m = _QUOTED.match(text)
    return _clean(m.group(1)) if m else text


def _mechanizable(rule: str) -> str | None:
    return "ast-grep" if "ast-grep" in _fold(rule) else None


def _slug(rule: str, taken: set[str]) -> str:
    base = "-".join(tokens(rule)[:MAX_SLUG_WORDS])[:MAX_SLUG_CHARS].strip("-") or "leccion"
    slug, n = base, 2
    while slug in taken:
        slug, n = f"{base}-{n}", n + 1
    return slug


def _cap_slug(slug: str) -> str:
    """A slug longer than MAX_SLUG_CHARS becomes `<start>-<hash of the whole slug>` (stable, so
    every caller, and a second migration, finds the same name)."""
    if len(slug) <= MAX_SLUG_CHARS:
        return slug
    digest = hashlib.sha1(slug.encode("utf-8")).hexdigest()[:8]
    return f"{slug[:MAX_SLUG_CHARS - 9].rstrip('-')}-{digest}"


def _norm_path(path: str) -> str:
    return path.replace("\\", "/").strip()


# ---------------------------------------------------------------- collect

def _round_dirs(job_dir: Path) -> list[Path]:
    found = []
    for p in job_dir.iterdir() if job_dir.is_dir() else []:
        m = _ROUND.match(p.name)
        if m and p.is_dir():
            found.append((int(m.group(1)), p))
    return [p for _, p in sorted(found)]


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _refute_reviewer(token: str) -> str:
    """`code`, `review-code.md` or `atta-jardinera-code` → `code` (as next.py reads it)."""
    name = token.strip("`")
    for suffix in ("-retry.md", ".md"):
        if name.endswith(suffix):
            name = name[:-len(suffix)]
            break
    for prefix in ("review-", "atta-jardinera-", "atta-"):
        if name.startswith(prefix):
            name = name[len(prefix):]
            break
    return "security" if name == "soldado" else name


def collect(job_dir: str | Path, root: str | Path | None = None) -> list[dict]:
    """Preventions of one job: [{rule, job, reviewer, paths}] in round and reviewer order,
    then the `PREVENTION:` lines of a person's `feedback-<k>.md` (reviewer `persona`, paths =
    the spec's `FILES:`; J5).

    Skips malformed reviews, reviews without findings (a clean PASS) and reviews whose every
    finding was REFUTED in a
    `refute*.md` of the same round. `paths` are the non-refuted finding paths, without line,
    relative to the project (S2): an absolute path inside `root` or its job worktree
    `<root>/.worktrees/<id>/` loses that prefix. Without `root` it is inferred from a
    `<root>/atta/jobs/<id>` job folder."""
    job_dir = Path(job_dir)
    if root is None:
        root = root_of_job_dir(job_dir)
    jid = job_dir.name
    out = []
    for rd in _round_dirs(job_dir):
        verdicts: dict[tuple[str, str], set[str]] = {}
        for ref in sorted(rd.glob("refute*.md")):
            for m in _REFUTE_LINE.finditer(_read(ref)):
                verdicts.setdefault((_refute_reviewer(m.group(2)), m.group(3)),
                                    set()).add(m.group(1))
        for rev in sorted(rd.glob("review-*.md")):
            name = _REVIEW.match(rev.name)
            text = _read(rev)
            lines = text.splitlines()
            if not name or not lines or lines[0].strip() not in ("VERDICT: CHANGES", "VERDICT: PASS"):
                continue
            reviewer = name.group(1)
            paths = []
            for m in _FINDING_AT.finditer(text):
                if verdicts.get((reviewer, m.group(2))) == {"REFUTED"}:
                    continue
                path = project_rel(_LINE_SUFFIX.sub("", m.group(2)), root)
                if path and path not in paths:
                    paths.append(path)
            if not paths:
                continue
            for m in _PREVENTION.finditer(text):
                rule = generalize(m.group(1))
                if rule:
                    out.append({"rule": rule, "job": jid, "reviewer": reviewer,
                                "paths": list(paths)})
    out.extend(_feedback_preventions(job_dir, root))
    return out


_FEEDBACK = re.compile(r"feedback-\d+\.md\Z")
FEEDBACK_REVIEWER = "persona"


def _feedback_preventions(job_dir: Path, root) -> list[dict]:
    """J5 (S6): `PREVENTION: <rule>` lines of the job's `feedback-<k>.md` (a person's answer
    to `needs-human`), in file order. Same contract as a review: the marker starts the line
    (indentation allowed); free text and bulleted mentions are never lessons. The paths are the `FILES:` of
    the job's spec.md, relative to the project (none without spec or `FILES:`)."""
    from . import scope  # lazy: keeps memory importable without the gate's modules
    try:
        names = sorted(p.name for p in job_dir.iterdir() if _FEEDBACK.match(p.name)) \
            if job_dir.is_dir() else []
    except OSError:
        return []
    names.sort(key=lambda n: int(re.search(r"\d+", n).group()))
    paths = []
    for entry in scope.parse_files(_read(job_dir / "spec.md")) or []:
        path = project_rel(entry, root)
        if path and path not in paths:
            paths.append(path)
    out = []
    for name in names:
        for m in _PREVENTION.finditer(_read(job_dir / name)):
            rule = generalize(m.group(1))
            if rule:
                out.append({"rule": rule, "job": job_dir.name, "reviewer": FEEDBACK_REVIEWER,
                            "paths": list(paths)})
    return out


# ---------------------------------------------------------------- parse / serialize

def _damaged(lineno: int, why: str, label: str = LEGACY_LABEL) -> LessonsError:
    return LessonsError(f"{label} está dañado (línea {lineno}): {why} "
                        "Corrígelo a mano o restáuralo desde git; Atta no lo tocó.")


def _finish(lesson: dict | None, lineno: int, out: list[Lesson],
            label: str = LEGACY_LABEL) -> None:
    if lesson is None:
        return
    for key, name in (("rule", "Regla"), ("times", "Veces"), ("updated", "Actualizada")):
        if lesson.get(key) is None:
            raise _damaged(lineno, f"a la lección «{lesson['slug']}» le falta «{name}:».", label)
    out.append(Lesson(slug=lesson["slug"], rule=lesson["rule"], cases=lesson["cases"],
                      times=lesson["times"], updated=lesson["updated"],
                      mechanizable=lesson.get("mechanizable"), variants=lesson["variants"],
                      issue=lesson.get("issue")))


def parse(text: str, label: str = LEGACY_LABEL) -> list[Lesson]:
    """Lessons of a lessons.md (or one lesson file) text, in file order. Raises LessonsError on
    any damage, naming `label`."""
    out: list[Lesson] = []
    cur: dict | None = None
    seen_fields: set[str] = set()
    target: str | None = None  # "cases" or "variants" while reading a `- ` list
    slugs: set[str] = set()
    lineno = 0
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip()
        if line.startswith("## "):
            _finish(cur, lineno, out, label)
            slug = line[3:].strip()
            if not _SLUG.match(slug):
                raise _damaged(lineno, f"«{slug}» no es un nombre de lección válido.", label)
            if slug in slugs:
                raise _damaged(lineno, f"la lección «{slug}» está repetida.", label)
            slugs.add(slug)
            cur = {"slug": slug, "rule": None, "times": None, "updated": None,
                   "cases": [], "variants": []}
            seen_fields, target = set(), None
            continue
        if cur is None or not line.strip():
            continue  # header before the first lesson, blank lines
        if line.startswith("- "):
            item = line[2:].strip()
            if target == "variants" and item:
                cur["variants"].append(item)
            elif target == "cases" and item:
                job, _, rest = item.partition(":")
                try:
                    job = sanitize_id(job.strip())
                except InvalidId:
                    raise _damaged(lineno, f"el caso «{item}» no empieza con un id de job.", label) \
                        from None
                paths = [p.strip() for p in rest.split(",") if p.strip()]
                cur["cases"].append((job, paths))
            else:
                raise _damaged(lineno, f"la línea «{line}» no pertenece a Casos ni a Variantes.", label)
            continue
        m = _FIELD.match(line)
        if not m:
            raise _damaged(lineno, f"no se entiende la línea «{line}».", label)
        key, value = m.group(1), m.group(2).strip()
        if key in seen_fields:
            raise _damaged(lineno, f"«{key}:» aparece dos veces en «{cur['slug']}».", label)
        seen_fields.add(key)
        target = None
        if key in ("Variantes", "Casos"):
            if value:
                raise _damaged(lineno, f"«{key}:» va sola y sus elementos en líneas «- ».", label)
            target = "variants" if key == "Variantes" else "cases"
        elif key == "Regla":
            if not value:
                raise _damaged(lineno, "«Regla:» está vacía.", label)
            cur["rule"] = value
        elif key == "Veces":
            if not value.isdigit() or int(value) < 1:
                raise _damaged(lineno, f"«Veces: {value}» debe ser un entero mayor que 0.", label)
            cur["times"] = int(value)
        elif key == "Actualizada":
            try:
                ok = bool(_DATE.match(value)) and date.fromisoformat(value) is not None
            except ValueError:
                ok = False
            if not ok:
                raise _damaged(lineno, f"«Actualizada: {value}» debe ser una fecha AAAA-MM-DD.", label)
            cur["updated"] = value
        elif key == "Issue":
            m = _ISSUE.match(value)
            if not m:
                raise _damaged(lineno, f"«Issue: {value}» debe ser un número de issue como «#12».", label)
            cur["issue"] = int(m.group(1))
        else:  # Mecanizable
            if value not in MECHANIZABLE:
                raise _damaged(lineno, f"«Mecanizable: {value}» debe ser "
                                       f"{', '.join(MECHANIZABLE)}.", label)
            cur["mechanizable"] = value
    _finish(cur, lineno + 1, out, label)
    return out


def serialize_one(l: Lesson) -> str:
    """The text of one lesson file: its `## <slug>` section (no header)."""
    lines = [f"## {l.slug}", f"Regla: {_clean(l.rule)}"]
    if l.variants:
        lines += ["Variantes:"] + [f"- {_clean(v)}" for v in l.variants]
    lines.append("Casos:")
    for job, paths in l.cases:
        lines.append(f"- {job}: {', '.join(paths)}" if paths else f"- {job}")
    lines += [f"Veces: {l.times}", f"Actualizada: {l.updated}"]
    if l.mechanizable:
        lines.append(f"Mecanizable: {l.mechanizable}")
    if l.issue:
        lines.append(f"Issue: #{l.issue}")
    return "\n".join(lines) + "\n"


def serialize(lessons: list[Lesson]) -> str:
    """The legacy single-file format (header and every lesson); kept to read old files."""
    return "\n".join([HEADER] + [serialize_one(l) for l in lessons])


def parse_file(text: str, name: str) -> Lesson:
    """The lesson of `atta/memory/lessons/<name>`: exactly one section whose slug is the file
    name. Raises LessonsError naming the file otherwise."""
    label = f"{LESSONS_LABEL}{name}"
    found = parse(text, label)
    if len(found) != 1:
        raise _damaged(1, "debe tener exactamente una lección (`## <nombre>`).", label)
    if f"{found[0].slug}.md" != name:
        raise _damaged(1, f"la lección «{found[0].slug}» debe vivir en {found[0].slug}.md.", label)
    return found[0]


def _write_atomic(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        _replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------- size cap (J2)

PATH_CHARS = 80


def _short(text: str, size: int) -> str:
    return text if len(text) <= size else text[:size - 1].rstrip() + "…"


def _fit(l: Lesson, root=None) -> Lesson:
    """`l` within the file budget, in place: rule ≤ RULE_CHARS, ≤ MAX_CASES cases, paths relative
    to the repo, and — while the file is over MAX_FILE_CHARS — variants, paths and the oldest
    cases dropped step by step (the newest case and the rule always stay)."""
    l.rule = _short(_clean(l.rule), RULE_CHARS)
    cases = []
    for job, paths in l.cases[:MAX_CASES]:
        rel = []
        for p in paths:
            p = project_rel(_norm_path(p), root)
            if p and p not in rel:
                rel.append(p)
        cases.append((job, rel))
    l.cases = cases
    l.variants = l.variants[:MAX_VARIANTS]

    def size() -> int:
        return len(serialize_one(l))

    def variants(n: int, chars: int):
        def step():
            l.variants = [_short(_clean(v), chars) for v in l.variants[:n]]
        return step

    def paths(n: int, chars: int):
        def step():
            l.cases = [(j, [p for p in ps if len(p) <= chars][:n]) for j, ps in l.cases]
        return step

    def keep(n: int):
        def step():
            l.cases = l.cases[:n]
        return step

    for step in (variants(MAX_VARIANTS, 100), paths(4, PATH_CHARS), variants(1, 100),
                 variants(0, 0), keep(3), paths(2, PATH_CHARS), keep(2), paths(1, PATH_CHARS),
                 keep(1), paths(0, 0)):
        if size() <= MAX_FILE_CHARS:
            break
        step()
    return l


# ---------------------------------------------------------------- merge (pure)

def _merge(lessons: list[Lesson], item: dict, today: str) -> str:
    """Fold one prevention into `lessons` in place; 'created' or 'updated'."""
    rule = _short(_clean(item["rule"]), RULE_CHARS)  # as it is stored: no phantom variants
    job = sanitize_id(item["job"])
    paths = [_norm_path(p) for p in item.get("paths") or [] if _norm_path(p)]
    best, _ = find_similar(lessons, rule)
    if best is None:
        lessons.append(Lesson(slug=_slug(rule, {l.slug for l in lessons}), rule=rule,
                              cases=[(job, paths)], times=1, updated=today,
                              mechanizable=_mechanizable(rule)))
        return "created"
    old = next((c for c in best.cases if c[0] == job), None)
    if old is None:
        best.times += 1
        merged = paths
    else:
        best.cases.remove(old)
        merged = paths + [p for p in old[1] if p not in paths]
    best.cases = [(job, merged)] + best.cases[:MAX_CASES - 1]
    if all(similarity(rule, t) < SAME_SIMILARITY for t in [best.rule, *best.variants]):
        best.variants = [rule] + best.variants[:MAX_VARIANTS - 1]
    best.mechanizable = best.mechanizable or _mechanizable(rule)
    best.updated = today
    return "updated"


# ---------------------------------------------------------------- relevance (G12)

def _related(case_path: str, query: str) -> bool:
    c, q = _norm_path(case_path), _norm_path(query)
    if fnmatchcase(c, q) or fnmatchcase(q, c):
        return True
    return posixpath.dirname(c) == posixpath.dirname(q)


def _truncate(text: str, size: int) -> str:
    return text if len(text) <= size else text[:size - 1].rstrip() + "…"


def render(lessons: list[Lesson]) -> str:
    """The prompt block of `lessons`: one line each, rule truncated to RULE_CHARS."""
    return "\n".join(f"- {_truncate(l.rule, RULE_CHARS)} (Veces: {l.times})" for l in lessons)


# ---------------------------------------------------------------- the store

def _state(l: Lesson) -> tuple:
    """Everything of a lesson but its date: what 'changed' means for a re-harvest."""
    return (l.slug, l.rule, tuple((j, tuple(p)) for j, p in l.cases), l.times,
            l.mechanizable, tuple(l.variants), l.issue)


RATCHET_FILE = ".ratchet.json"


class Lessons:
    """The lessons under `<root>/atta/memory/lessons/` (one file each). `lock=False` for the
    spine's writes into a job worktree (see the module docstring). `written` collects the slugs
    this object wrote (the spine adds exactly those files to its commit). `jobs_dir` is where
    the ratchet sidecar lives (default `<root>/atta/jobs`, gitignored)."""

    def __init__(self, root: str | Path, *, lock: bool = True, jobs_dir=None):
        self.root = Path(root)
        self.dir = self.root / MEMORY_RELPATH
        self.lessons_dir = self.dir / LESSONS_DIR
        self.path = self.dir / LESSONS_FILE  # the legacy single file
        self.lock = lock
        self.jobs_dir = jobs_dir
        self.written: list[str] = []

    def sidecar_path(self) -> Path:
        if self.jobs_dir is not None:
            return Path(self.jobs_dir) / RATCHET_FILE
        from . import project  # lazy: project imports the Filtro
        return project.jobs_dir(self.root) / RATCHET_FILE

    def issue_numbers(self) -> dict[str, int]:
        """slug → number of the `atta:ratchet` issue, from the untracked sidecar ({} when it is
        missing or unreadable: the ratchet then finds the issue again by its exact title)."""
        try:
            data = json.loads(self.sidecar_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        return {k: v for k, v in data.items()
                if isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool)}

    def exists(self) -> bool:
        """True when there is anything to read: the legacy file or a lessons folder."""
        return self.path.is_file() or self.lessons_dir.is_dir()

    def path_of(self, slug: str) -> Path:
        return self.lessons_dir / f"{slug}.md"

    def _read_file(self, path: Path) -> str:
        try:
            return path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise LessonsError(f"No se pudo leer {LESSONS_LABEL}{path.name}: {exc}.") from exc

    def load(self, issues: bool = False) -> list[Lesson]:
        """The lessons: those of the legacy lessons.md (if it still exists) first, then the
        per-lesson files in name order; a file replaces the legacy lesson of the same slug.
        [] when there is nothing. `issues=True` also fills `issue` from the ratchet sidecar
        (never when loading to write: the sidecar is not part of the tracked files)."""
        found: dict[str, Lesson] = {}
        for lesson in self.load_legacy():
            found[lesson.slug] = lesson
        try:
            names = sorted(p.name for p in self.lessons_dir.glob("*.md") if p.is_file())
        except OSError as exc:
            raise LessonsError(f"No se pudo leer {LESSONS_LABEL}: {exc}.") from exc
        for name in names:
            lesson = parse_file(self._read_file(self.lessons_dir / name), name)
            found[lesson.slug] = lesson
        if issues:
            numbers = self.issue_numbers()
            for lesson in found.values():
                if lesson.issue is None and lesson.slug in numbers:
                    lesson.issue = numbers[lesson.slug]
        return list(found.values())

    def load_legacy(self) -> list[Lesson]:
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        except (OSError, UnicodeDecodeError) as exc:
            raise LessonsError(f"No se pudo leer {LEGACY_LABEL}: {exc}.") from exc
        lessons = parse(text)
        for lesson in lessons:  # the name its file gets when migrated (never a 300-char file name)
            lesson.slug = _cap_slug(lesson.slug)
        return lessons

    def _guard(self):
        """The lock of the lessons: a file under `<jobs>/.locks/memory/` (gitignored), never
        inside `atta/memory/`, where it would show up untracked in the checkout."""
        if not self.lock:
            return contextlib.nullcontext()
        if self.jobs_dir is not None:
            base = Path(self.jobs_dir)
        else:
            from . import project  # lazy: project imports the Filtro
            base = project.jobs_dir(self.root)
        folder = base / ".locks" / "memory"
        folder.mkdir(parents=True, exist_ok=True)
        return job_lock(folder)

    def _write(self, lesson: Lesson, root) -> None:
        self.lessons_dir.mkdir(parents=True, exist_ok=True)
        _write_atomic(self.path_of(lesson.slug), serialize_one(_fit(lesson, root)))
        if lesson.slug not in self.written:
            self.written.append(lesson.slug)

    @staticmethod
    def _fitted_state(lesson: Lesson, root) -> tuple:
        """The state a lesson would have on disk (after `_fit`): a change that fitting undoes
        is not a change (no file rewritten for a date alone)."""
        return _state(_fit(copy.deepcopy(lesson), root))

    def _snapshot(self, lessons: list[Lesson], root) -> dict:
        return {l.slug: (self._fitted_state(l, root), l.updated) for l in lessons}

    def _settle(self, lessons: list[Lesson], before: dict, root) -> list[Lesson]:
        """Lessons whose fitted state changed; the others get their old date back."""
        changed = []
        for lesson in lessons:
            old = before.get(lesson.slug)
            if old is not None and old[0] == self._fitted_state(lesson, root):
                lesson.updated = old[1]
            else:
                changed.append(lesson)
        return changed

    def upsert(self, lesson: dict, *, now: datetime | None = None) -> str:
        """Fold one prevention ({rule, job, paths}) into its lesson file: 'created' or 'updated'."""
        today = (now or utcnow()).date().isoformat()
        with self._guard():
            lessons = self.load()
            before = self._snapshot(lessons, self.root)
            outcome = _merge(lessons, lesson, today)
            for changed in self._settle(lessons, before, self.root):
                self._write(changed, self.root)
        return outcome

    def harvest(self, job_id: str, *, jobs_dir: str | Path | None = None,
                now: datetime | None = None, collect_root: str | Path | None = None,
                write: bool = True) -> dict:
        """collect + upsert for one job: {created, updated, already}. `write=False` is a dry run:
        the same counts, nothing written and no lock. Only lessons that change
        are written; `already` when folding the job changes nothing (see the module docstring).
        `collect_root` is the project root the job's artifacts and finding paths belong to
        (the main checkout) when `self.root` is a job worktree."""
        jid = sanitize_id(job_id)
        if jobs_dir is None:
            from . import project  # lazy: project imports the Filtro
            jobs_dir = project.jobs_dir(self.root)
        job_dir = Path(jobs_dir) / jid
        if not (job_dir / "job.json").exists():
            raise LessonsError(f"No existe el job {jid}.")
        today = (now or utcnow()).date().isoformat()
        project_root = Path(collect_root) if collect_root is not None else self.root
        with (self._guard() if write else contextlib.nullcontext()):
            lessons = self.load()
            before = self._snapshot(lessons, project_root)
            items = collect(job_dir, project_root)
            for item in items:
                _merge(lessons, item, today)
            changed = self._settle(lessons, before, project_root)
            if write:
                for lesson in changed:
                    self._write(lesson, project_root)
        created = sum(1 for l in changed if l.slug not in before)
        if items and not changed:
            return {"created": 0, "updated": 0, "already": True}
        return {"created": created, "updated": len(changed) - created, "already": False}

    def migrate_legacy(self, legacy: str | Path | None = None, *, root=None) -> list[str]:
        """Convert the legacy single file into one file per lesson here; the slugs written.
        A lesson that already has a file is never overwritten; the legacy file is not touched.
        A slug longer than MAX_SLUG_CHARS gets a short, stable name (its start plus a hash), so
        migrating twice finds the same file. `root` is the project root used to make absolute
        case paths relative."""
        source = Path(legacy) if legacy is not None else self.path
        try:
            text = source.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        except (OSError, UnicodeDecodeError) as exc:
            raise LessonsError(f"No se pudo leer {LEGACY_LABEL}: {exc}.") from exc
        written = []
        with self._guard():
            for lesson in parse(text):
                lesson.slug = _cap_slug(lesson.slug)
                if self.path_of(lesson.slug).exists():
                    continue
                self._write(lesson, root if root is not None else self.root)
                written.append(lesson.slug)
        return written

    def ratchet(self, open_issue) -> list[tuple[str, int]]:
        """Open the `atta:ratchet` issue of every lesson that needs one: [(slug, number)].

        `open_issue(lesson)` returns the issue number; it runs under the lock of atta/memory/ and
        each number is saved before the next lesson, so an error keeps the issues already
        opened and a second run never opens them again. The number goes to the untracked
        sidecar `<jobs>/.ratchet.json`, NEVER into the tracked lesson file: a change there would
        leave the main checkout dirty and stop every later fast-forward (an `Issue:` line that a
        lesson file already has is still honoured). A lost sidecar never duplicates an issue:
        the caller looks for the exact title first (`github.find_issue`)."""
        opened: list[tuple[str, int]] = []
        if not self.lessons_dir.exists() and not self.path.exists():
            return opened  # nothing to ratchet, and no folder (or lock file) is created for it
        with self._guard():
            lessons = self.load(issues=True)
            numbers = self.issue_numbers()
            for lesson in lessons:
                if (lesson.issue is None and lesson.times >= RATCHET_TIMES
                        and lesson.mechanizable in RATCHET_MECHANIZABLE):
                    lesson.issue = int(open_issue(lesson))
                    numbers[lesson.slug] = lesson.issue
                    sidecar = self.sidecar_path()
                    sidecar.parent.mkdir(parents=True, exist_ok=True)
                    _write_atomic(sidecar, json.dumps(numbers, indent=2, sort_keys=True) + "\n")
                    opened.append((lesson.slug, lesson.issue))
        return opened

    def relevant(self, paths: list[str], limit: int = 5,
                 budget: int = BUDGET_CHARS, text: str = "") -> list[Lesson]:
        """Lessons for a prompt: ONLY those whose case paths share a directory or glob with
        `paths` and, when `text` is given (an issue title), those whose rule shares at least two
        of its words (one when `text` has a single word). No filler (J4, S9): a lesson that
        matches neither never enters, however many Veces it has. Path matches first, most Veces
        first; at most `limit`, render() ≤ `budget`."""
        lessons = self.load()

        def key(item):
            index, l = item
            return (-l.times, -int(l.updated.replace("-", "")), index)

        ranked = sorted(enumerate(lessons), key=key)
        related = [l for _, l in ranked
                   if any(_related(p, q) for _, ps in l.cases for p in ps for q in paths)]
        words = set(tokens(text))
        if words:
            need = min(2, len(words))
            related += [l for _, l in ranked if l not in related
                        and len(words & set(tokens(l.rule))) >= need]
        chosen: list[Lesson] = []
        for l in related:
            if len(chosen) >= limit:
                break
            if len(render(chosen + [l])) <= budget:
                chosen.append(l)
        return chosen


# ---------------------------------------------------------------- CLI

def _err(message: str) -> None:
    import sys
    print(message, file=sys.stderr)


def cmd_memory(args, cfg, jobs) -> int:
    store = Lessons(args.root)
    try:
        if getattr(args, "memory_command", None) == "harvest":
            # J2: a dry run. Writing tracked lesson files in the main checkout would leave it
            # dirty and stop every later fast-forward; the lessons travel in the job's spine
            # commit (atta merge / atta handoff).
            result = store.harvest(args.job, jobs_dir=jobs.root, write=False)
            note = ("no se escribió nada: las lecciones viajan en el commit de la espina del PR "
                    "del job (atta merge o atta handoff), no se escriben en el checkout principal.")
            if result["already"]:
                print(f"{args.job}: nada que agregar (ya estaba al día); {note}")
            else:
                print(f"{args.job}: simulación: {result['created']} lecciones nuevas y "
                      f"{result['updated']} actualizadas; {note}")
            return OK
        lessons = sorted(store.load(), key=lambda l: -l.times)
    except (LessonsError, InvalidId, LockTimeout) as exc:
        _err(str(exc))
        return REFUSED
    if not lessons:
        print(f"Todavía no hay lecciones en {LESSONS_LABEL}.")
        return OK
    width = max(len("LECCIÓN"), *(len(l.slug) for l in lessons))
    print(f"{'LECCIÓN':<{width}}  {'VECES':>5}  {'MECANIZABLE':<11}  REGLA")
    for l in lessons:
        print(f"{l.slug:<{width}}  {l.times:>5}  {l.mechanizable or '-':<11}  "
              f"{_truncate(l.rule, 60)}")
    return OK


def register(subparsers) -> None:
    p = subparsers.add_parser(
        "memory", help="Lecciones de la memoria cultivada (atta/memory/lessons/<nombre>.md).",
        description="Sin subcomando lista las lecciones: nombre, veces, si es mecanizable y la "
                    "regla. `harvest <job>` es una SIMULACIÓN: muestra cuántas lecciones nuevas y actualizadas "
                    "darían las PREVENTION: de las revisiones con hallazgos del job que el Refutador "
                    "no refutó, y no escribe nada (escribir en el checkout principal lo dejaría sucio). "
                    "Una lección por archivo (atta/memory/lessons/<nombre>.md, ≤800 caracteres); al "
                    "mergear, la espina las cosecha y las commitea en el PR del job.",
        epilog="Códigos de salida: 0 ok, 2 archivo de lección dañado, job inexistente o id inválido.")
    sub = p.add_subparsers(dest="memory_command", metavar="<subcomando>")
    h = sub.add_parser("harvest", help="Simula la cosecha de las PREVENTION: de un job (no escribe).",
                       description="Muestra qué lecciones agregaría o actualizaría el job; no escribe nada. La cosecha real "
                                   "la hace la espina en el commit del PR (atta merge / atta handoff).")
    h.add_argument("job", help="id del job")
    p.set_defaults(func=cmd_memory)
