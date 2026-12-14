"""Brand voice: short, direct Spanish messages signed by role. Contract tokens stay in English."""

from __future__ import annotations

from . import feedback

# Tokens of the artifact contracts (arquitectura §3). Never translated.
CONTRACT_TOKENS = frozenset({
    "ACCEPT", "REJECT", "NEEDS-INFO", "READY", "REVISE", "DONE", "BLOCKED",
    "PASS", "FAIL", "CHANGES", "APPROVE", "ESCALATE",
})

RISK_ES = {"low": "bajo", "medium": "medio", "high": "alto"}

_NUMBERS_ES = {
    1: "Una", 2: "Dos", 3: "Tres", 4: "Cuatro", 5: "Cinco",
    6: "Seis", 7: "Siete", 8: "Ocho", 9: "Nueve", 10: "Diez",
}


def _risk(risk: str) -> str:
    try:
        return RISK_ES[risk]
    except KeyError:
        raise ValueError(f"Riesgo desconocido: {risk}.") from None


def intake_accepted(issue: int, risk: str) -> str:
    return f"La Exploradora aceptó el issue #{issue} (riesgo {_risk(risk)})."


def intake_accepted_comment(issue: int, risk: str, summary: str | None = None) -> str:
    """The Exploradora's ACCEPT comment on the issue (T11): decision, risk and the scope."""
    text = f"{intake_accepted(issue, risk)} La Guía sigue con la spec."
    if summary:
        text += f"\n\nAlcance: {summary}"
    return text


def intake_rejected(issue: int) -> str:
    return f"La Exploradora descartó el issue #{issue} (REJECT)."


def intake_needs_info(issue: int) -> str:
    return f"La Exploradora necesita más información en el issue #{issue} (NEEDS-INFO)."


def gate_passed() -> str:
    return "El Filtro pasó (PASS)."


def gate_failed(failing: int) -> str:
    if failing == 1:
        return "El Filtro no pasó: 1 test falla."
    return f"El Filtro no pasó: {failing} tests fallan."


def rounds_exhausted(rounds: int) -> str:
    word = _NUMBERS_ES.get(rounds, str(rounds))
    noun = "ronda" if rounds == 1 else "rondas"
    return f"{word} {noun} sin pasar el filtro. Te lo dejamos a ti."


def gate_config_stopped(reason: str | None = None) -> str:
    """T9: the Filtro stopped on a configuration failure (gate → needs-human, no round spent)."""
    text = ("El Filtro se detuvo por configuración: esto lo corrige una persona en el checkout "
            "principal, no la Cortadora, y no gasta ronda.")
    return f"{text} {reason}" if reason else text


def base_red_steps(job_id: str, worktree: str, base_ref: str) -> list[str]:
    """U8: the commands that get a job out of a base stop, in the order that works: advance first
    (a gate that passes while the job is still in needs-human cannot be advanced afterwards), then
    bring the fixed base into the job's branch (the worktree still carries the red base), then
    the Filtro. The worktree path goes in double quotes so the lines paste as they are into bash,
    zsh, cmd and PowerShell, with spaces («AI Generator») or Windows backslashes."""
    wt = f'"{worktree}"'
    return [f"atta advance {job_id} gate",
            f"git -C {wt} fetch origin",
            f"git -C {wt} merge --no-edit {base_ref}",
            f"atta gate {job_id} --worktree {wt} --base {base_ref}"]


def gate_base_stopped(reason: str | None = None, job: dict | None = None,
                      integration_branch: str = "develop") -> str:
    """U8: the Filtro stopped because every failing check also fails on the base the job started
    from (gate → needs-human, no round spent)."""
    text = ("El Filtro se detuvo: la base está en rojo, no el código del job, y no gasta ronda.")
    if reason:
        text += f" {reason}"
    jid = (job or {}).get("id")
    if jid and (job or {}).get("worktree"):
        steps = base_red_steps(jid, job["worktree"], f"origin/{integration_branch}")
        text += (f" Arregla la base en un PR aparte y mézclalo en {integration_branch}; después, "
                 "en este orden: " + "; ".join(f"{n}) `{c}`" for n, c in enumerate(steps, 1))
                 + ".")
    else:
        text += (" Arregla la base en un PR aparte; después corre el Filtro otra vez con "
                 "`atta advance <job> gate`, trae la base arreglada a la rama del job "
                 "(`git merge origin/<rama base>` en su worktree) y `atta gate`.")
    return text


def gate_env_stopped(reason: str | None = None) -> str:
    """S2: the Filtro stopped on the environment (gate → needs-human, no round spent)."""
    text = ("El Filtro se detuvo por el entorno, no por el código del job: un check agotó el "
            "tiempo o su comando no existe aun al reintentar. Revisa la máquina (red, "
            "herramientas, carga) y no gasta ronda.")
    return f"{text} {reason}" if reason else text


def gate_env_retry() -> str:
    """S2: the environment is fine again; the Filtro runs again in the same round."""
    return "El entorno ya está listo: el Filtro vuelve a correr en la misma ronda."


def gate_base_retry() -> str:
    """U8: the person fixed the base; the Filtro runs again in the same round."""
    return "La base ya está arreglada: el Filtro vuelve a correr en la misma ronda."


def gate_config_retry() -> str:
    """T9: the configuration is fixed; the Filtro runs again in the same round."""
    return "La configuración ya está lista: el Filtro vuelve a correr en la misma ronda."


def vigia_revise_cap(revisions: int) -> str:
    """S9: the Vigía's REVISE cap (spec-review → needs-human)."""
    word = _NUMBERS_ES.get(revisions, str(revisions)).lower()
    veces = "vez" if revisions == 1 else "veces"
    return (f"La Vigía pidió cambios al spec {word} {veces} (REVISE) y sigue sin estar listo. "
            "Te lo dejamos a ti: revisa spec-review.md y deja tu feedback con /atta.")


def reina_approved(pr: int) -> str:
    return f"La Reina aprobó el PR #{pr} (APPROVE)."


def reina_escalates(reason: str) -> str:
    return f"La Reina lo deja en tus manos: {reason}"


def review_loop(chain: list) -> str:
    """The needs-human comment when the review keeps breaking the same point. `chain` is one
    (round, finding) per review round, oldest first; a finding is {file, start, end, symbols,
    line} (see next._upheld_findings)."""
    findings = [f for _n, f in chain]
    file = findings[0]["file"]
    shared = set.intersection(*(f["symbols"] for f in findings))
    starts = [f["start"] for f in findings if f["start"] is not None]
    if shared:
        area = ", ".join(f"`{s}`" for s in sorted(shared))
    elif starts:
        top = max(f["end"] for f in findings if f["end"] is not None)
        area = f"línea {min(starts)}" if min(starts) == top else f"líneas {min(starts)}-{top}"
    else:
        area = "el archivo completo"
    lines = "\n".join(f"- Ronda {n}: {f['line']}" for n, f in chain)
    return (f"La revisión sigue rompiendo el mismo punto: `{file}` ({area}). Las últimas "
            f"{len(chain)} rondas de revisión piden cambios mayores confirmados por el "
            f"Refutador ahí:\n\n{lines}\n\nNo abrimos otra ronda de build. ¿Cambiamos de "
            "enfoque? Cuéntanos cómo quieres resolver esto con /atta; tu respuesta devuelve el "
            "trabajo a build con tus indicaciones.\n")


def needs_human_reply() -> str:
    """S5: how the person answers a needs-human job; appended to the Reina's escalation comment."""
    return ("Para responder: comenta aquí o en el issue con la cuenta que opera Atta (cuenta solo "
            "un comentario posterior a este aviso), o usa el cuadro «Responder» del hormiguero o "
            "`atta feedback <job> \"<texto>\"`. " + feedback.APPROVE_HINT)


def merged(pr: int, branch: str) -> str:
    return f"La Reina integró el PR #{pr} en {branch}."


def ratchet_title(slug: str) -> str:
    """Title of the Cultivadora's ratchet issue (K1); also how a lost issue number is found."""
    return f"Ratchet: {slug}"


def ratchet_issue(slug: str, rule: str, times: int, mechanizable: str, cases, queue: str) -> str:
    """Body of the ratchet issue (K1, F3.x S5): it never enters the queue by itself."""
    how = "una regla ast-grep del Filtro" if mechanizable == "ast-grep" else "un test"
    lines = [f"La Cultivadora vio esta lección en {times} jobs y se puede convertir en {how}.",
             "", f"Regla: {rule}", "", "Casos:"]
    lines += [f"- {job}: {', '.join(paths)}" if paths else f"- {job}" for job, paths in cases]
    lines += ["", f"Es la lección `{slug}` de `atta/memory/lessons/{slug}.md`. Este issue no entra en la "
                  f"cola de Atta: si quieres que Atta lo haga, agrégale la label `{queue}`."]
    return "\n".join(lines)


def ratchet_opened(issue: int, slug: str) -> str:
    return f"La Cultivadora abrió el issue #{issue} para convertir la lección {slug} en una regla."


def pr_opened(pr: int, branch: str) -> str:
    """The Cortadora's comment on the issue when `atta publish` opens the PR (T11)."""
    return f"La Cortadora abrió el PR #{pr} contra {branch}."


def merged_issue(pr: int, branch: str, issue: int) -> str:
    """The Reina's closing comment on the issue after the merge (T11)."""
    return f"La Reina mergeó el PR #{pr} a {branch}. El issue #{issue} queda resuelto."


def _risk_or_unknown(risk) -> str:
    return RISK_ES.get(risk, "sin medir") if isinstance(risk, str) else "sin medir"


def handoff_comment(risk, branch: str) -> str:
    """S13: the Reina's comment on the PR when the job's risk is above auto_merge_up_to."""
    r = _risk_or_unknown(risk)
    return (f"La Reina aprobó este PR (riesgo {r}). Atta no mergea solo con riesgo {r} en este "
            f"proyecto: te toca revisarlo y mergearlo en {branch}.")


def handoff_ready(pr: int, risk, branch: str, url: str | None = None) -> str:
    text = (f"El PR #{pr} quedó listo para tu revisión (riesgo {_risk_or_unknown(risk)}): "
            f"revísalo y mergéalo en {branch}.")
    return f"{text} {url}" if url else text


def handoff_resumed(pr: int) -> str:
    """L31: `atta handoff` retakes a handoff that escalated to needs-human."""
    return (f"La Reina retoma el handoff del PR #{pr}: la aprobación sigue vigente y nada "
            "cambió desde el Filtro.")


def waiting_review(pr: int) -> str:
    return f"El PR #{pr} sigue esperando tu revisión."


def sync_diff_review(pr: int, branch: str, paths: list[str]) -> str:
    """K7: a clean sync changed the job's own diff; the reviewers look at it again."""
    return (f"La sincronización con origin/{branch} cambió el diff del PR #{pr} "
            f"({', '.join(paths)}); los revisores lo miran de nuevo.")


def push_lease_rejected(branch: str, expected: str, actual: str | None, local: str) -> str:
    """S3: the leased push of the job's branch failed because origin moved after the fetch."""
    return (f"No empujé {branch}: alguien más empujó a esa rama después de que la espina la "
            f"trajo (esperaba {expected}, en origin hay {actual or 'ninguna punta'}; "
            f"mi rama local está en {local}). No reintento ni piso su trabajo: revísalo.")


def push_foreign_commits(branch: str, pushed: str | None, actual: str, local: str) -> str:
    """S3: origin's job branch has commits the spine did not push; nothing is overwritten."""
    return (f"No empujé {branch}: en origin hay commits que la espina no empujó "
            f"(punta en origin {actual}; lo último que empujé fue {pushed or 'nada registrado'}; "
            f"mi rama local está en {local}). No piso trabajo ajeno: revisa la rama.")


def sync_conflict_build(pr: int, branch: str, files: list[str]) -> str:
    """S4: the sync conflicted; the Cortadora resolves it."""
    return (f"El PR #{pr} tiene conflicto con origin/{branch} en {', '.join(files)}; "
            "la Cortadora lo resuelve.")


def github_conflict_build(pr: int, branch: str, files: list[str] = ()) -> str:
    """S2: GitHub reports the waiting PR CONFLICTING; the Cortadora resolves it. `files` are
    the conflicting paths a trial merge found, when it found any."""
    where = f", en {', '.join(files)}" if files else ""
    return (f"El PR #{pr} está en conflicto con {branch} en GitHub{where}; la Cortadora lo "
            "resuelve.")


def sync_conflict_feedback(branch: str, integration: str, files: list[str], pr: int) -> str:
    """The feedback-<k>.md the spine writes for the Cortadora after a sync conflict (S4, S2):
    the files (or GitHub's CONFLICTING report) and how to resolve it without forcing a push."""
    if files:
        lead = (f"Atta no pudo integrar origin/{integration} en {branch}: hay conflicto en\n\n"
                + "\n".join(f"- {f}" for f in files))
    else:
        lead = f"GitHub marca el PR #{pr} como CONFLICTING con origin/{integration}."
    return (f"# Conflicto al sincronizar con origin/{integration}\n\n{lead}\n\n"
            f"Qué hacer: en el worktree de la rama, corre `git fetch origin` y "
            f"`git merge origin/{integration}` (merge, no rebase: la rama se empuja sin "
            "forzar), resuelve cada conflicto conservando los dos cambios (el de este job y el "
            f"que ya está en {integration}), corre los tests, haz commit del merge y escribe "
            "build.md como siempre.\n")


def human_merged(pr: int, branch: str) -> str:
    """merge.md summary when a person merged the PR (S13)."""
    return f"El PR #{pr} quedó integrado en {branch}."


def human_merged_issue(pr: int, branch: str, issue: int) -> str:
    """The Reina's closing comment on the issue after a person merged the PR (S13)."""
    return f"El PR #{pr} quedó mergeado en {branch}. El issue #{issue} queda resuelto."


def for_transition(job: dict, frm: str, to: str, integration_branch: str = "develop") -> str | None:
    """Message for a key transition, or None when the transition is not announced."""
    if frm == "intake" and to == "spec":
        return intake_accepted(job["issue"], job["intake"]["risk"])
    if to == "needs-info":
        return intake_needs_info(job["issue"])
    if frm == "intake" and to == "rejected":
        return intake_rejected(job["issue"])
    if frm == "gate" and to == "needs-human":
        failure = job.get("gate_failure")
        if isinstance(failure, dict) and failure.get("kind") == "config":
            reason = failure.get("reason")
            return gate_config_stopped(reason if isinstance(reason, str) else None)
        if isinstance(failure, dict) and failure.get("kind") == "base":
            reason = failure.get("reason")
            return gate_base_stopped(reason if isinstance(reason, str) else None, job,
                                     integration_branch)
        if isinstance(failure, dict) and failure.get("kind") == "env":
            reason = failure.get("reason")
            return gate_env_stopped(reason if isinstance(reason, str) else None)
        return rounds_exhausted(job["gate_rounds"])
    if frm == "spec-review" and to == "needs-human":
        return vigia_revise_cap(int(job.get("spec_reviews") or 0))
    if frm == "needs-human" and to == "gate":
        failure = job.get("gate_failure")
        if isinstance(failure, dict) and failure.get("kind") == "base":
            return gate_base_retry()
        if isinstance(failure, dict) and failure.get("kind") == "env":
            return gate_env_retry()
        return gate_config_retry()
    if frm == "approve" and to == "merging":
        return reina_approved(job["pr"])
    if frm == "merging" and to == "merged":
        return merged(job["pr"], integration_branch)
    return None
