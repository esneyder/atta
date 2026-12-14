"""Load and validate `atta/config.json`."""

from __future__ import annotations

import copy
import json
from pathlib import Path

from . import risk

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config.json"

# Default review routing (risk x surfaces); atta/config.json may override the whole table.
DEFAULT_ROUTING = {   'risk': {   'low': {   'spec_review': False,
                           'reviewers': [   {   'reviewer': 'code',
                                                'lenses': ['reliability'],
                                                'tier': 'T1'}]},
                'medium': {   'spec_review': True,
                              'reviewers': [   {   'reviewer': 'code',
                                                   'lenses': ['reliability', 'readability'],
                                                   'tier': 'T2'}]},
                'high': {   'spec_review': True,
                            'reviewers': [   {   'reviewer': 'code',
                                                 'lenses': ['reliability', 'readability'],
                                                 'tier': 'T2'},
                                             {   'reviewer': 'security',
                                                 'lenses': ['security'],
                                                 'tier': 'T3'},
                                             {   'reviewer': 'resilience',
                                                 'lenses': ['resilience'],
                                                 'tier': 'T2'},
                                             # G6: the adversarial Rastreador, high risk only.
                                             {   'reviewer': 'rastreador',
                                                 'lenses': ['adversarial'],
                                                 'tier': 'T3'}]}},
    'surfaces': {   'ui': {   'low': [   {'reviewer': 'ux', 'lenses': ['ux'], 'tier': 'T1'},
                                         {'reviewer': 'ui', 'lenses': ['ui'], 'tier': 'T0'}],
                              'medium': [   {'reviewer': 'ux', 'lenses': ['ux'], 'tier': 'T2'},
                                            {'reviewer': 'ui', 'lenses': ['ui'], 'tier': 'T1'}],
                              'high': [   {'reviewer': 'ux', 'lenses': ['ux'], 'tier': 'T2'},
                                          {'reviewer': 'ui', 'lenses': ['ui'], 'tier': 'T1'}]},
                    'security': {   'low': [   {   'reviewer': 'security',
                                                   'lenses': ['security'],
                                                   'tier': 'T2'}],
                                    'medium': [   {   'reviewer': 'security',
                                                      'lenses': ['security'],
                                                      'tier': 'T2'}],
                                    'high': [   {   'reviewer': 'security',
                                                    'lenses': ['security'],
                                                    'tier': 'T3'}]}}}

DEFAULTS = {
    "integration_branch": "develop",
    "forbidden_branches": ["main", "master"],
    "branch_prefix": "atta/",
    "max_rounds": 3,
    "max_total_rounds": 6,
    # S1: review rounds in a row (a person's answer in between does not break them) that must
    # each end with a confirmed major/blocker finding on the same area to count as a review
    # loop; the job then goes to needs-human instead of another build.
    "review_loop_rounds": 3,
    "concurrency": 3,
    "merge_method": "merge",
    "labels": {
        "queue": "atta",
        "needs_info": "atta:needs-info",
        "needs_human": "atta:needs-human",
    },
    "protected_paths": ["atta/**", ".claude/**", ".pi/**", ".github/workflows/**"],
    "prices_usd_per_mtok": {},
    "routing": DEFAULT_ROUTING,
    # S13: the highest job risk Atta merges by itself; above it the PR waits for a human.
    # `high` keeps today's behaviour for existing projects; `atta init` writes `none` (T13).
    "delivery": {"auto_merge_up_to": "high"},
    # G3 (F3 T2): rules that classify the diff into high-risk categories; a project's table
    # replaces this one whole (see risk.py).
    "risk_rules": risk.DEFAULT_RULES,
    # K8/G5 (F3 T5): the Filtro compares the diff with the spec's FILES: and the findings of
    # the previous round; `enforce` turns those warnings into failures (see scope.py).
    "scope": {"enforce": False, "max_files": 12, "overlap": "wait"},
    # H3: what Atta does when the checks already fail on the base (origin/<integration>)
    # before a job starts: `off`, `warn` (default) or `enforce` (see baseline.py).
    "gate": {"baseline": "warn"},
}
# Optional key of `gate`, not defaulted here (absent = `warn`, so `atta doctor` can tell a config
# that never saw it): `red_base` (`off` | `warn` | `enforce`, P1): the Filtro runs the tests the
# job adds or changes on the base and one of them must fail there (see baseline.red_on_base);
# `warn` leaves a notice and spends no round, `enforce` returns a round to the Cortadora.
# Optional key of `gate`, not defaulted here (absent = no limit): `heavy_slots` (integer >= 1, S3):
# at most that many checks marked `"heavy": true` in checks.json run at once on this machine (a
# file-lock semaphore under `<jobs>/.locks`, shared by every job, the gate and the baseline).
# Optional key of `gate`, not defaulted here (absent = off): `bugfix_red` (`off` | `enforce`, S4);
# with `enforce` the job of a bug-labelled issue must add or change tests that fail on the base
# (see baseline.py and gate.py).
# Optional keys, never defaulted: `journal_comment` (bool, J3; false stops the journal comment
# on the issue of a job that reaches needs-human or rejected; absent = on), `profile` (id of a packaged profile, F2.y T3; absent or null =
# no profile = factory models; see profiles.py and `atta profiles`), `models` (per-runtime tier and role overrides, S12; see
# models.py and `atta models`) and `routing_matrix` (bool; false turns off the stage×risk model
# matrix of F4 T3 and keeps the routing of before; absent means on, and `atta doctor` tells
# a project without the key that the default changed) and `stage_timeouts_s` ({stage: seconds}
# over timeouts.DEFAULT_LIMITS_S, the per-stage limit of a pending agent, F4 T5; absent =
# defaults; only humans write it, the guard blocks agents from editing config.json).

# Labels that may be absent from `labels` and take these defaults (S13). They are kept out of
# DEFAULTS["labels"] so a config's `labels` keeps its F1 shape; read them with `label()`.
OPTIONAL_LABELS = {"needs_review": "atta:needs-review", "ratchet": "atta:ratchet",
                   "bug": "bug"}

# Optional `labels.author_prefix` (T1): prefix of the label that names who asked for a ticket
# (`by:@ana`). Absent = DEFAULT_AUTHOR_PREFIX; an empty text turns the label off. At most 11
# characters, so prefix + a 39-character login fits GitHub's 50-character label limit.
DEFAULT_AUTHOR_PREFIX = "by:@"
MAX_AUTHOR_PREFIX = 11


def author_label(cfg: dict, login: str | None) -> str | None:
    """The label that marks `login` as the author of a ticket, or None (no login or prefix off)."""
    prefix = (cfg.get("labels") or {}).get("author_prefix", DEFAULT_AUTHOR_PREFIX)
    if not login or not isinstance(prefix, str) or not prefix:
        return None
    return prefix + login


MERGE_METHODS = ("merge", "squash", "rebase")
BASELINE_MODES = ("off", "warn", "enforce")
# C3: what a job does when its FILES: meet those of a job with open work (see overlap.py).
OVERLAP_MODES = ("wait", "warn", "off")
BUGFIX_RED_MODES = ("off", "enforce")
RED_BASE_MODES = ("off", "warn", "enforce")
RISK_LEVELS = ("none", "low", "medium", "high")


def label(cfg: dict, key: str) -> str:
    """The label for `key` in cfg["labels"], or its optional default (e.g. needs_review)."""
    value = (cfg.get("labels") or {}).get(key)
    return value if isinstance(value, str) and value else OPTIONAL_LABELS[key]


def auto_merges(cfg: dict, risk: str | None) -> bool:
    """S13: True when Atta merges a job of `risk` by itself (risk ≤ delivery.auto_merge_up_to).
    An unknown risk counts as high; `none` never merges."""
    threshold = (cfg.get("delivery") or {}).get("auto_merge_up_to", "high")
    rank = RISK_LEVELS.index(risk) if risk in RISK_LEVELS[1:] else len(RISK_LEVELS) - 1
    return threshold in RISK_LEVELS and rank <= RISK_LEVELS.index(threshold)
# Object sections whose missing sub-keys take the defaults (a partial `labels` is completed).
_SECTIONS = ("labels", "delivery", "scope", "gate")


class ConfigError(ValueError):
    """config.json is unreadable or violates a rule. `hint` (optional) says how to get out; it
    is part of the message, and `reason` is the message without it (doctor shows it apart)."""

    def __init__(self, reason: str, hint: str | None = None):
        super().__init__(f"{reason} {hint}" if hint else reason)
        self.reason, self.hint = reason, hint


def _err(msg: str) -> ConfigError:
    return ConfigError(f"config.json: {msg}")


def _is_str_list(value) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) and v for v in value)


def branch_aliases(name: str) -> set[str]:
    """Trimmed, case-folded `name` plus every suffix after a `/`.

    `refs/heads/main`, `heads/main`, `origin/main` and `refs/remotes/origin/main` all yield
    `main`, so a forbidden branch cannot be smuggled in through a ref or remote prefix.
    """
    norm = name.strip().casefold()
    parts = norm.split("/")
    return {"/".join(parts[i:]) for i in range(len(parts))} - {""}


def _canonical_branch(name: str) -> str:
    norm = name.strip().casefold()
    for prefix in ("refs/heads/", "heads/"):
        if norm.startswith(prefix):
            return norm[len(prefix):]
    return norm


def is_forbidden_branch(name: str, cfg: dict) -> bool:
    """True when `name` (in any ref/remote spelling or case) names a forbidden branch."""
    forbidden = {_canonical_branch(b) for b in cfg["forbidden_branches"]}
    return bool(branch_aliases(name) & forbidden)


def validate(cfg: dict) -> dict:
    """Raise ConfigError on the first invalid value; return cfg unchanged."""
    for key in ("integration_branch", "branch_prefix"):
        if not isinstance(cfg[key], str) or not cfg[key].strip():
            raise _err(f"{key} debe ser un texto no vacío.")
    for key in ("forbidden_branches", "protected_paths"):
        if not _is_str_list(cfg[key]):
            raise _err(f"{key} debe ser una lista de textos.")
    for key in ("max_rounds", "max_total_rounds", "concurrency"):
        value = cfg[key]
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise _err(f"{key} debe ser un entero mayor que 0.")
    loop = cfg["review_loop_rounds"]
    if isinstance(loop, bool) or not isinstance(loop, int) or loop < 2:
        raise _err("review_loop_rounds debe ser un entero de 2 o más.")
    if not cfg["forbidden_branches"]:
        raise _err("forbidden_branches no puede estar vacía; "
                   "Atta necesita al menos una rama prohibida (p. ej. main).")
    if not cfg["protected_paths"]:
        raise _err("protected_paths no puede estar vacía; el Filtro necesita rutas protegidas.")
    if not cfg["branch_prefix"].endswith("/"):
        raise _err("branch_prefix debe terminar en «/».")
    if cfg["branch_prefix"].strip().casefold().startswith("refs/"):
        raise _err("branch_prefix no puede empezar con «refs/»; usa un prefijo de rama como «atta/».")
    labels = cfg["labels"]
    if not isinstance(labels, dict) or not all(
        isinstance(labels.get(k), str) and labels.get(k) for k in DEFAULTS["labels"]
    ):
        raise _err("labels debe tener queue, needs_info y needs_human como textos.")
    for key in OPTIONAL_LABELS:
        if key in labels and not (isinstance(labels[key], str) and labels[key]):
            raise _err(f"labels.{key} debe ser un texto no vacío.")
    prefix = labels.get("author_prefix", DEFAULT_AUTHOR_PREFIX)
    if not isinstance(prefix, str) or len(prefix) > MAX_AUTHOR_PREFIX:
        raise _err(f"labels.author_prefix debe ser un texto de hasta {MAX_AUTHOR_PREFIX} "
                   "caracteres (vacío apaga la label del autor).")
    if cfg["merge_method"] not in MERGE_METHODS:
        raise _err(f"merge_method «{cfg['merge_method']}» no es válido "
                   f"(usa: {', '.join(MERGE_METHODS)}).")
    delivery = cfg["delivery"]
    if not isinstance(delivery, dict):
        raise _err("delivery debe ser un objeto.")
    if delivery.get("auto_merge_up_to") not in RISK_LEVELS:
        raise _err(f"delivery.auto_merge_up_to «{delivery.get('auto_merge_up_to')}» no es "
                   f"válido (usa: {', '.join(RISK_LEVELS)}).")
    scope = cfg["scope"]
    if not isinstance(scope, dict):
        raise _err("scope debe ser un objeto.")
    if not isinstance(scope.get("enforce"), bool):
        raise _err("scope.enforce debe ser true o false.")
    max_files = scope.get("max_files")
    if isinstance(max_files, bool) or not isinstance(max_files, int) or max_files < 1:
        raise _err("scope.max_files debe ser un entero mayor que 0.")
    if scope.get("overlap", "wait") not in OVERLAP_MODES:
        raise _err(f"scope.overlap «{scope.get('overlap')}» no es válido "
                   f"(usa: {', '.join(OVERLAP_MODES)}).")
    gate = cfg["gate"]
    if not isinstance(gate, dict):
        raise _err("gate debe ser un objeto.")
    if gate.get("baseline") not in BASELINE_MODES:
        raise _err(f"gate.baseline «{gate.get('baseline')}» no es válido "
                   f"(usa: {', '.join(BASELINE_MODES)}).")
    if gate.get("bugfix_red", "off") not in BUGFIX_RED_MODES:
        raise _err(f"gate.bugfix_red «{gate.get('bugfix_red')}» no es válido "
                   f"(usa: {', '.join(BUGFIX_RED_MODES)}).")
    if gate.get("red_base", "warn") not in RED_BASE_MODES:
        raise _err(f"gate.red_base «{gate.get('red_base')}» no es válido "
                   f"(usa: {', '.join(RED_BASE_MODES)}).")
    if "heavy_slots" in gate:
        slots = gate["heavy_slots"]
        if isinstance(slots, bool) or not isinstance(slots, int) or slots < 1:
            raise _err("gate.heavy_slots debe ser un entero mayor que 0.")
    prices = cfg["prices_usd_per_mtok"]
    if not isinstance(prices, dict):
        raise _err("prices_usd_per_mtok debe ser un objeto.")
    for model, price in prices.items():
        if not isinstance(price, dict) or not all(
            isinstance(price.get(k), (int, float)) and not isinstance(price.get(k), bool)
            for k in ("input", "output")
        ):
            raise _err(f"prices_usd_per_mtok[«{model}»] debe tener input y output numéricos.")
    if "risk_rules" in cfg:
        problem = risk.rules_error(cfg["risk_rules"])
        if problem:
            raise _err(problem)
    if "journal_comment" in cfg and not isinstance(cfg["journal_comment"], bool):
        raise _err("journal_comment debe ser true o false.")
    if "routing_matrix" in cfg and not isinstance(cfg["routing_matrix"], bool):
        raise _err("routing_matrix debe ser true o false.")
    if "stage_timeouts_s" in cfg:
        from . import timeouts  # lazy: timeouts.py imports machine
        problem = timeouts.config_error(cfg["stage_timeouts_s"])
        if problem:
            raise _err(problem)
    if cfg.get("profile") is not None:  # S3 (F2.y A3): null is no profile, like no key
        from . import profiles  # lazy: profiles.py reads models.py
        problem = profiles.config_error(cfg["profile"])
        if problem:  # S1 (F2.y A1): still fails closed, but says how to get out
            raise ConfigError(f"config.json: {problem}", profiles.WAY_OUT)
    if "models" in cfg:
        from . import models  # lazy: models.py reads config lazily too
        problem = models.config_error(cfg["models"])
        if problem:
            raise _err(problem)
    branch = cfg["integration_branch"]
    if is_forbidden_branch(branch, cfg):
        raise _err(
            f"integration_branch «{branch}» está en forbidden_branches; "
            "Atta nunca integra en una rama prohibida."
        )
    return cfg


def with_defaults(data: dict) -> dict:
    """Merge user values over DEFAULTS (unknown keys are kept for later features) and validate."""
    if not isinstance(data, dict):
        raise _err("debe ser un objeto JSON.")
    cfg = copy.deepcopy(DEFAULTS)
    cfg.update(copy.deepcopy(data))
    for key in _SECTIONS:
        if isinstance(cfg[key], dict):
            cfg[key] = {**DEFAULTS[key], **cfg[key]}
    return validate(cfg)


def load_config(path: str | Path | None = None) -> dict:
    """Read config.json (default: atta/config.json) and return a validated dict."""
    p = Path(path) if path is not None else CONFIG_PATH
    try:
        text = p.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"No se pudo leer {p}: {exc.strerror or exc}.") from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"config.json no es JSON válido: {exc}") from exc
    return with_defaults(data)
