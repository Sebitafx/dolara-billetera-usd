"""Ejecutar desde cualquier directorio con python security/run.py."""
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
from html import escape
import json
from pathlib import Path
from uuid import uuid4
from xml.etree import ElementTree as ET

from checks import ROOT, api_tests, command, pure_tests, static_source, trivy

REPORTS = ROOT / "reports/security"
POLICY = json.loads((ROOT / "security/policy.json").read_bytes())
CONTROLS = {
    "api": ("Autorización, sesiones e integridad del saldo", api_tests),
    "dominio": ("Reglas de depósito y aritmética USD", pure_tests),
    "codigo": ("Construcciones dinámicas y confianza explícita en TypeScript", static_source),
    "secretos": ("Posibles credenciales en archivos locales", lambda: trivy("secret", ".")),
    "iac": ("Configuración declarada de contenedores e infraestructura", lambda: trivy("misconfig", ".")),
    "sca-backend": ("Dependencias npm del backend", lambda: trivy("vuln", "backend/package-lock.json")),
    "sca-frontend": ("Dependencias npm del frontend", lambda: trivy("vuln", "frontend/package-lock.json")),
}
LIMITS = ("Pendientes de evaluación: imágenes construidas, configuración efectiva del clúster, "
          "permisos efectivos de AWS, historial Git, interfaz en navegador y revisión manual de penetración.")


def now():
    return datetime.now(timezone.utc)


def write(path, content):
    if not isinstance(content, str):
        content = json.dumps(content, ensure_ascii=False, indent=2) + "\n"
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(content, encoding="utf-8")
    temp.replace(path)


def revision():
    paths = command(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"]).stdout
    digest = sha256()
    for name in sorted(set(paths.split(b"\0")) - {b""}):
        path = ROOT / name.decode("utf-8")
        digest.update(name + b"\0")
        digest.update(sha256(path.read_bytes()).digest() if path.is_file() else b"missing")
    return {"commit": command(["git", "rev-parse", "HEAD"]).stdout.decode().strip(),
            "cambios_locales": bool(command(["git", "status", "--porcelain"]).stdout),
            "sha256_arbol_git_y_no_ignorados": digest.hexdigest()}


def previous():
    for path in sorted(REPORTS.glob("*/report.json"), reverse=True):
        try:
            data = json.loads(path.read_bytes())
            if data["completo"] and data["politica"] == POLICY:
                return data
        except (OSError, KeyError, ValueError):
            continue
    return None


def location(f):
    loc = f["file"]
    if f.get("line"):
        loc += f":{f['line']}"
    if f.get("package"):
        loc += f" · {f['package']}@{f['version']} ({f['scope']})"
    return loc


def findings_report(folder, checks):
    priority = {"CRITICAL": 0, "HIGH": 1, "CONTROL": 2, "MEDIUM": 3, "LOW": 4}
    ordered = sorted(((c["id"], f) for c in checks for f in c["hallazgos"]),
                     key=lambda pair: (priority.get(pair[1]["severity"], 5), pair[0], pair[1]["file"], pair[1]["id"]))
    lines = ["# Hallazgos abiertos para revisión", "",
             "Cada entrada corresponde a una detección en una ubicación. Un aviso puede figurar en ambos lockfiles.",
             "La severidad proviene de la herramienta. La exposición en producción y la aplicabilidad requieren revisión.",
             "", f"Detecciones registradas: **{len(ordered)}**.", ""]
    cards = []
    for key, f in ordered:
        lines.extend([f"### {f['severity']} · {f['id']} · {f['title']}", "",
                      f"- Ubicación: {location(f)}",
                      f"- Estado: {f.get('status', 'Pendiente de revisión.')}",
                      f"- Acción propuesta: {f['action']}", f"- [Evidencia del control]({key}.json)", ""])
        ref = f.get("advisory") or ""
        link = ""
        if ref.startswith("https://"):
            lines.extend([f"[Referencia del analizador]({f['advisory']})", ""])
            link = f" · <a href='{escape(ref, quote=True)}'>Aviso técnico</a>"
        cards.append(f"<article><h3>{escape(f['severity'])} · {escape(f['id'])}</h3>"
                     f"<p>{escape(f['title'])}</p><code>{escape(location(f))}</code>"
                     f"<p>{escape(f.get('status', 'Pendiente de revisión.'))} {escape(f['action'])}</p>"
                     f"<a href='{key}.json'>Evidencia</a>{link}</article>")
    write(folder / "hallazgos.md", "\n".join(lines))
    write(folder / "hallazgos.html", "<!doctype html><html lang='es'><meta charset='utf-8'>"
          "<meta name='viewport' content='width=device-width, initial-scale=1'><title>Hallazgos abiertos</title>"
          "<style>body{font:16px/1.5 system-ui;max-width:60rem;margin:2rem auto;padding:0 1rem;color:#17283a}"
          "article{padding:.5rem 0;border-top:1px solid #ccc}code{overflow-wrap:anywhere}</style>"
          "<a href='report.html'>Resumen de la ejecución</a><h1>Hallazgos abiertos</h1>"
          f"<p>{len(ordered)} detecciones por ubicación, ordenadas por severidad. La exposición en producción "
          "y la aplicabilidad requieren revisión.</p>" + "".join(cards) + "</html>")


def detail_lines(check):
    lines = [f"# {check['nombre']}", "", f"Resultado: **{check['estado']}** · {check['fin']}", ""]
    if check.get("error"):
        lines.append(check["error"])
    for case in check["evidencia"].get("casos", []):
        lines.append(f"- {case['estado']} · {case['caso']} ({case['duracion_ms']} ms)")
    for f in check["hallazgos"]:
        lines.extend(["", f"- **{f['severity']} · {f['id']}** · {location(f)} · {f['title']}  ", f"  {f['action']}"])
    return lines + ["", f"[Evidencia estructurada]({check['id']}.json)", ""]


def test_evidence(folder, check):
    cases = check["evidencia"].get("casos", [])
    if cases:
        suite = ET.Element("testsuite", name=check["nombre"], tests=str(len(cases)),
                           failures=str(sum(c["estado"] == "failed" for c in cases)),
                           skipped=str(sum(c["estado"] not in ("failed", "passed") for c in cases)))
        for c in cases:
            item = ET.SubElement(suite, "testcase", classname=c["file"], name=c["caso"],
                                 time=str((c["duracion_ms"] or 0) / 1000))
            if c["estado"] != "passed":
                ET.SubElement(item, "failure" if c["estado"] == "failed" else "skipped", message=c["estado"])
        write(folder / f"{check['id']}.junit.xml", ET.tostring(suite, encoding="unicode"))


def report(folder, data, prior):
    checks = data["controles"]
    done = {c["id"] for c in checks if c["estado"] != "ERROR"}
    required = set(POLICY["controles_obligatorios"])
    data["cobertura"] = f"{len(done & required)}/{len(required)}"
    counts = Counter(f["severity"] for c in checks for f in c["hallazgos"])
    data["por_severidad"] = dict(counts)
    blocked = required - done or any(c["estado"] == "BLOQUEA" for c in checks)
    data["resultado"] = ("BLOQUEADO" if blocked else "APROBADO") if data["completo"] else "EN CURSO"
    trend = "Primera ejecución completa con esta política."
    if prior:
        delta = sum(counts.values()) - sum(prior["por_severidad"].values())
        trend = f"Frente a {prior['ejecucion']}: {delta:+d} detecciones (incluye repeticiones por ubicación)."
        if prior["cobertura"] != data["cobertura"]:
            trend += " La cobertura de ambas ejecuciones difiere."
    data["comparacion"] = trend
    summary = [f"# Seguridad local de la billetera USD", "", f"**{data['resultado']}** · {data['ejecucion']}",
               "", f"Controles evaluados: {data['cobertura']}. Revisión: `{data['revision']['commit'][:12]}`"
               + (" con cambios locales." if data["revision"]["cambios_locales"] else "."),
               "", f"Detecciones: {sum(counts.values())}. " + " · ".join(f"{k}: {v}" for k,v in sorted(counts.items())),
               "", trend, "", "| Control | Estado | Detecciones | Evidencia |", "|---|---|---:|---|"]
    rows = []
    html_details = []
    for c in checks:
        key = c["id"]
        n = len(c["hallazgos"])
        summary.append(f"| {c['nombre']} | {c['estado']} | {n} | [Detalle]({key}.md) |")
        rows.append(f"<tr><td>{escape(c['nombre'])}</td><td>{c['estado']}</td><td>{n}</td>"
                    f"<td><a href='{key}.json'>JSON</a></td></tr>")
        items = "".join(f"<li>{escape(case['caso'])} · {escape(case['estado'])}</li>"
                        for case in c["evidencia"].get("casos", []))
        if c.get("error"):
            items += f"<li>{escape(c['error'])}</li>"
        if n:
            items += f"<li>{n} detecciones. <a href='hallazgos.html'>Consultar hallazgos</a></li>"
        html_details.append(f"<details><summary>{escape(c['nombre'])}</summary><ul>{items}</ul>"
                            f"<a href='{key}.json'>Evidencia técnica</a></details>")
    summary.extend(["", LIMITS, "", "[Hallazgos abiertos, ordenados por severidad](hallazgos.md) · "
                    "[Informe HTML](report.html) · [Informe JSON](report.json)", ""])
    findings_report(folder, checks)
    write(folder / "report.md", "\n".join(summary))
    write(folder / "report.html", "<!doctype html><html lang='es'><meta charset='utf-8'>"
          "<meta name='viewport' content='width=device-width, initial-scale=1'><title>Seguridad local · USD</title>"
          "<style>body{font:16px/1.55 system-ui;max-width:68rem;margin:2rem auto;padding:0 1rem;color:#17283a}"
          "table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #ccc;text-align:left;padding:.4rem}"
          "details{padding:.5rem 0}summary{cursor:pointer}li{overflow-wrap:anywhere}</style>"
          "<h1>Seguridad local de la billetera USD</h1>"
          f"<p><b>{data['resultado']}</b> · {data['ejecucion']} · Controles evaluados: {data['cobertura']}</p>"
          f"<p>Revisión {data['revision']['commit'][:12]} · "
          f"{'con cambios locales' if data['revision']['cambios_locales'] else 'árbol limpio'}</p>"
          f"<p>{escape(summary[6])}</p><p>{escape(trend)}</p>"
          "<p><a href='hallazgos.html'>Hallazgos abiertos por severidad</a></p>"
          "<table><tr><th>Control</th><th>Estado</th><th>Detecciones</th><th>Evidencia</th></tr>"
          + "".join(rows) + "</table><h2>Detalle por prueba</h2>" + "".join(html_details)
          + f"<p>{escape(LIMITS)}</p><a href='report.json'>Descargar JSON</a></html>")
    write(folder / "report.json", data)


def main():
    if set(CONTROLS) != set(POLICY["controles_obligatorios"]):
        raise ValueError("Los controles registrados difieren de la política.")
    start = now()
    run_id = start.strftime("%Y%m%dT%H%M%S%fZ") + "-" + uuid4().hex[:8]
    folder = REPORTS / run_id
    folder.mkdir(parents=True)
    prior = previous()
    data = {"ejecucion": run_id, "inicio": start.isoformat(), "revision": revision(), "politica": POLICY,
            "completo": False, "controles": [], "pendientes": LIMITS}
    report(folder, data, prior)
    for key, (name, run) in CONTROLS.items():
        check = {"id": key, "nombre": name, "inicio": now().isoformat(), "evidencia": {}, "hallazgos": []}
        try:
            info, findings = run()
            check.update(evidencia=info, hallazgos=findings)
            blocked = any(f["severity"] in POLICY["severidades_bloqueantes"] for f in findings)
            blocked |= bool(key == "secretos" and findings and POLICY["bloquear_posibles_secretos"])
            check["estado"] = "BLOQUEA" if blocked else "OBSERVACIONES" if findings else "APROBADO"
        except Exception as exc:
            check["estado"] = "ERROR"
            # Los errores esperados de los adaptadores son sanitizados. Nunca persistir stdout/stderr.
            check["error"] = str(exc) if type(exc) in (RuntimeError, ValueError) else type(exc).__name__
        check["fin"] = now().isoformat()
        test_evidence(folder, check)
        write(folder / f"{key}.json", check)
        write(folder / f"{key}.md", "\n".join(detail_lines(check)))
        data["controles"].append(check)
        report(folder, data, prior)
        print(f"{key}: {check['estado']} ({len(check['hallazgos'])})", flush=True)
    data.update(completo=True, fin=now().isoformat())
    report(folder, data, prior)
    print(folder / "report.html", flush=True)
    return 0 if data["resultado"] == "APROBADO" else 2 if any(c["estado"] == "ERROR" for c in data["controles"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
