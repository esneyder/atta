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

    d = clone(G, 38, "exportar-costo-csv", "Exportar el costo por job a CSV", "needs-info")
    (d / "intake.md").write_text(
        "# Intake\nDECISION: NEEDS-INFO\n\n## Summary\nFalta saber el alcance.\n\n"
        "## Questions\n- ¿El CSV incluye los jobs cerrados o solo los activos?\n")
    clone("36-cifrar-tokens-de-sesion", 39, "redondeo-carrito",
          "Corregir el redondeo del total en el carrito", "awaiting-merge",
          pr=52, pr_url="https://github.com/colonia/tienda/pull/52")
    d = clone(G, 43, "hostil",
              "Título hostil <img src=x onerror=alert(1)> y <script>alert(2)</script>", "spec")
    (d / "spec.md").write_text(
        "# Spec <script>window.__pwn=1</script>\n\n"
        "<img src=x onerror=\"window.__pwn=2\"> texto\n\n"
        "[clic](javascript:window.__pwn=3) y [ok](https://example.org/x)\n\n"
        "**negrita** `<b>codigo</b>`\n\n```\n<script>window.__pwn=4</script>\n```\n")
    clone("36-cifrar-tokens-de-sesion", 53, "politica-reintentos",
          "Revisar la política de reintentos del conductor", "needs-human")
    (dst / ".work").mkdir(exist_ok=True)
    (scratch / "gh.json").write_text(json.dumps({"user": "ana", "issues": {}}))
    return dst
