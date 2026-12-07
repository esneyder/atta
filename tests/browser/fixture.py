"""Builds the jobs directory the browser checks run against (stdlib only)."""
import datetime
import json
import shutil
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "tests" / "fixtures" / "jobs"
G = "37-filtrar-facturas-por-cliente"


def build(scratch):
    """Copy the shared fixture jobs and add the ones the UI checks need.

    Returns the jobs dir; also writes an empty fakegh state next to it.
    """
    scratch = Path(scratch)
    dst = scratch / "jobs"
    shutil.copytree(SRC, dst)
    now = datetime.datetime.now(datetime.timezone.utc)

    def iso(d):
        return d.strftime("%Y-%m-%dT%H:%M:%SZ")

    def clone(base, issue, slug, title, stage, **upd):
        jid = f"{issue}-{slug}"
        shutil.copytree(SRC / base, dst / jid)
        p = dst / jid / "job.json"
        j = json.loads(p.read_text())
        j.update(id=jid, issue=issue, title=title, stage=stage, branch=f"atta/{jid}",
                 issue_url=f"https://github.com/colonia/tienda/issues/{issue}",
                 pr=upd.pop("pr", None), pr_url=upd.pop("pr_url", None),
                 stage_since=iso(now - datetime.timedelta(minutes=3)),
                 started=iso(now - datetime.timedelta(minutes=45)), ended=None)
        j.update(upd)
        p.write_text(json.dumps(j, indent=2) + "\n")
        return dst / jid

    d = clone(G, 38, "exportar-costo-csv", "Exportar el costo por job a CSV", "needs-info",
          author="Zoe")
    (d / "intake.md").write_text(
        "# Intake\nDECISION: NEEDS-INFO\n\n## Summary\nFalta saber el alcance.\n\n"
        "## Questions\n- ¿El CSV incluye los jobs cerrados o solo los activos?\n")
    clone("36-cifrar-tokens-de-sesion", 39, "redondeo-carrito",
          "Corregir el redondeo del total en el carrito", "awaiting-merge",
          pr=52, pr_url="https://github.com/colonia/tienda/pull/52", author="Zoe")
    d = clone(G, 43, "hostil",
              "Título hostil <img src=x onerror=alert(1)> y <script>alert(2)</script>", "spec",
              author="<img src=x onerror=window.__pwn=9>")
    (d / "spec.md").write_text(
        "# Spec <script>window.__pwn=1</script>\n\n"
        "<img src=x onerror=\"window.__pwn=2\"> texto\n\n"
        "[clic](javascript:window.__pwn=3) y [ok](https://example.org/x)\n\n"
        "**negrita** `<b>codigo</b>`\n\n```\n<script>window.__pwn=4</script>\n```\n")
    clone("36-cifrar-tokens-de-sesion", 53, "politica-reintentos",
          "Revisar la política de reintentos del conductor", "needs-human", author="ana")

    # T3 (S2): the first needs-human fixture job belongs to «ana» (the shared fixture has no authors).
    p36 = dst / "36-cifrar-tokens-de-sesion" / "job.json"
    j36 = json.loads(p36.read_text())
    j36["author"] = "ana"
    p36.write_text(json.dumps(j36, indent=2) + "\n")

    # T7 (S9): needs-human jobs, one per cause the panel checks. Their events say which stage sent
    # them to a person; the artifacts are written now, after that entry, so they count.
    def human(issue, slug, title, origin, files, **upd):
        d = clone(G, issue, slug, title, "needs-human", **upd)
        lines = [{"ts": iso(now - datetime.timedelta(minutes=20)), "job": d.name, "from": "x",
                  "to": origin},
                 {"ts": iso(now - datetime.timedelta(minutes=3)), "job": d.name, "from": origin,
                  "to": "needs-human"}]
        (d / "events.jsonl").write_text("\n".join(json.dumps(e) for e in lines) + "\n")
        for rel, text in files.items():
            (d / rel).parent.mkdir(parents=True, exist_ok=True)
            (d / rel).write_text(text, encoding="utf-8")
        return d

    human(61, "merge-fallo", "Fusionar la exportación a PDF", "merging", {
        "merge.md": "MERGE: FAIL\n\n## Summary\n\nEl merge falló: hay conflicto en "
                    "export/pdf.py y la rama quedó atrás de develop.\n",
        "decision-1.md": "APPROVE\n\n## Summary\n\nTodo en orden.\n"}, pr=61,
          pr_url="https://github.com/colonia/tienda/pull/61")
    human(62, "rondas-agotadas", "Validar el tamaño de los adjuntos", "gate", {
        "round-3/checks.md": "GATE: FAIL\nCOMMIT: 9f3c1aa\nKIND: code\n\n## Summary\n\n"
                             "Fallan 2 tests: test_adjuntos_grandes y test_adjuntos_vacios.\n"},
          gate_rounds=3, total_rounds=3, max_total_rounds=6)
    human(63, "filtro-config", "Agregar el filtro por fechas", "gate", {
        "round-1/checks.md": "GATE: FAIL\nCOMMIT: 4d2e7b0\nKIND: config\n\n## Summary\n\n"
                             "El check «tests» no existe en checks.json.\n"},
          gate_failure={"kind": "config", "reason": "El check «tests» no existe en checks.json."})
    human(64, "rechazar-esto", "Migrar el esquema de sesiones", "approve", {
        "decision.md": "ESCALATE\n\n## Summary\n\nLa Reina lo deja en tus manos: hay una "
                       "migración.\n\n## Why\n\n- migrations/004.sql altera la tabla sesiones.\n"
                       "\n## Question\n\n¿Aplicamos la migración en producción esta semana?\n"})
    (dst / ".work").mkdir(exist_ok=True)
    (scratch / "gh.json").write_text(json.dumps({"user": "ana", "issues": {}}))
    return dst
