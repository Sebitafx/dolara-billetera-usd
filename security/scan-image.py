"""Genera evidencia de una imagen exportada. Uso desde la EC2 en remote-release.sh."""
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
import tarfile


def evaluate(raw, blocked):
    if raw.get("SchemaVersion") != 2 or raw.get("ArtifactType") != "container_image":
        raise ValueError("formato de imagen inesperado")
    results = raw.get("Results") or []
    if not any(r.get("Class") == "os-pkgs" and r.get("Packages") for r in results):
        raise ValueError("imagen sin inventario de paquetes del sistema")
    findings = []
    for target in results:
        for v in target.get("Vulnerabilities") or []:
            findings.append({"id": v["VulnerabilityID"], "severity": v["Severity"],
                             "package": v["PkgName"], "version": v["InstalledVersion"],
                             "fixed": v.get("FixedVersion"), "target": target["Target"]})
    state = "BLOQUEADO" if any(v["severity"] in blocked for v in findings) else "APROBADO"
    return {"estado": state, "por_severidad": dict(Counter(v["severity"] for v in findings)), "hallazgos": findings}


def main():
    image, commit, digest, report = sys.argv[1:]
    tag = f"billetera-usd-{image}:{commit}"
    data = {"imagen": tag, "commit": commit, "sha256_tar": digest, "inicio": datetime.now(timezone.utc).isoformat()}
    try:
        policy = json.loads(Path("policy.json").read_bytes())
        with tarfile.open(image + "-image.tar") as archive:
            manifest = json.load(archive.extractfile("manifest.json"))
        if len(manifest) != 1 or manifest[0].get("RepoTags") != [tag]:
            raise ValueError("la imagen exportada no corresponde a la etiqueta del commit")
        scan = subprocess.run(["./trivy", "image", "--input", image + "-image.tar", "--offline-scan",
                               "--scanners", "vuln", "--disable-telemetry", "--skip-version-check",
                               "--list-all-pkgs", "--parallel", "1", "--timeout", "10m", "--no-progress",
                               "--format", "json"], capture_output=True, check=True, timeout=630)
        data.update(evaluate(json.loads(scan.stdout), policy["severidades_bloqueantes"]))
        data["trivy"] = subprocess.check_output(["./trivy", "--version"], text=True).strip()
    except (OSError, subprocess.SubprocessError, KeyError, ValueError, tarfile.TarError) as exc:
        data.update(estado="ERROR", error=str(exc) if type(exc) is ValueError else type(exc).__name__)
    data["fin"] = datetime.now(timezone.utc).isoformat()
    Path(report).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{tag}: {data['estado']}", flush=True)
    return {"APROBADO": 0, "BLOQUEADO": 1, "ERROR": 2}[data["estado"]]


if __name__ == "__main__":
    raise SystemExit(main())
