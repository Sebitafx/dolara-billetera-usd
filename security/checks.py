"""Controles locales. Las salidas de procesos pueden contener secretos y nunca se publican."""
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TRIVY = Path(os.environ.get("LOCALAPPDATA", "")) / "BilleteraSecurity/trivy-0.77.0/trivy.exe"
SKIP_DIRS = [".git", "reports/security", "**/node_modules", "**/dist", "**/.angular", "**/__pycache__"]


def command(args, *, cwd=ROOT, env=None, timeout=420, allowed=(0,), quiet=False):
    try:
        output = subprocess.DEVNULL if quiet else subprocess.PIPE
        result = subprocess.run(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                stdout=output, stderr=output, timeout=timeout)
    except FileNotFoundError:
        raise RuntimeError(f"Falta el ejecutable {Path(args[0]).name}.") from None
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{Path(args[0]).name} superó {timeout} segundos.") from None
    if result.returncode not in allowed:
        raise RuntimeError(f"{Path(args[0]).name} ({args[1]}) terminó con código {result.returncode}.")
    return result


def static_source():
    data = json.loads(command(["node", "security/check-source.cjs"]).stdout)
    return {"archivos": data["files"], "reglas": data["rules"]}, data["findings"]


def npm_scopes(target):
    scopes = {}
    for path, pkg in json.loads((ROOT / target).read_bytes())["packages"].items():
        if "node_modules/" in path:
            name = pkg.get("name") or path.rsplit("node_modules/", 1)[1]
            kind = "desarrollo" if pkg.get("dev") else "instalación normal"
            scopes.setdefault((name, pkg.get("version")), set()).add(kind)
    return scopes


def trivy(scanner, target):
    binary = str(TRIVY) if TRIVY.is_file() else "trivy"
    args = [binary, "fs", "--scanners", scanner, "--format", "json", "--no-progress",
            "--offline-scan", "--disable-telemetry", "--skip-version-check", "--skip-check-update"]
    for directory in SKIP_DIRS:
        args.extend(["--skip-dirs", directory])
    if scanner == "vuln":
        args.append("--include-dev-deps")
    if scanner == "misconfig":
        args.extend(["--include-non-failures", "--skip-files", "**/*.dockerignore"])
    result = command([*args, target])
    raw = json.loads(result.stdout)
    if raw.get("SchemaVersion") != 2 or raw.get("ArtifactType") not in {"filesystem", "repository"}:
        raise ValueError("Formato de Trivy inesperado.")
    diagnostics = result.stderr.decode(errors="replace")
    if any(word in diagnostics.lower() for word in ("failed to parse", "permission denied", "access is denied")):
        raise ValueError("Trivy informó un error de acceso o análisis en el alcance.")
    findings = []
    evaluated = {}
    scopes = npm_scopes(target) if scanner == "vuln" else {}
    for item in raw.get("Results") or []:
        file = item["Target"].replace("\\", "/")
        if scanner == "vuln" and item.get("Type") == "npm":
            evaluated[file] = len(item.get("Packages") or [])
            for v in item.get("Vulnerabilities") or []:
                findings.append(dict(id=v["VulnerabilityID"], severity=v["Severity"], file=target,
                                     package=v["PkgName"], version=v["InstalledVersion"], title=v.get("Title") or v["VulnerabilityID"],
                                     scope=", ".join(sorted(scopes.get((v["PkgName"], v["InstalledVersion"]), {"sin clasificar"}))),
                                     advisory=v.get("PrimaryURL"), status="Versión afectada según el catálogo. Aplicabilidad pendiente.",
                                     action=("Actualizar a " + v["FixedVersion"]) if v.get("FixedVersion") else "Revisar el aviso del proveedor."))
        if scanner == "misconfig" and item.get("MisconfSummary"):
            evaluated[file] = item["MisconfSummary"]
            for m in item.get("Misconfigurations") or []:
                if m["Status"] == "FAIL":
                    findings.append(dict(id=m["ID"], severity=m["Severity"], file=file,
                                         line=m.get("CauseMetadata", {}).get("StartLine"), title=m["Title"],
                                         advisory=m.get("PrimaryURL"), status="Detectado en plantilla. Validación operativa pendiente.",
                                         action=m.get("Resolution") or "Revisar la configuración."))
        if scanner == "secret":
            for s in item.get("Secrets") or []:
                findings.append(dict(id=s["RuleID"], severity=s["Severity"], file=file, line=s.get("StartLine"),
                                     title="Patrón de posible credencial", action="Validar en privado y rotar si es auténtica."))
    if scanner == "vuln" and not any(evaluated.values()):
        raise ValueError("Trivy no identificó paquetes npm en el lockfile.")
    if scanner == "misconfig" and not {"backend/Dockerfile", "frontend/Dockerfile", "k8s/backend.yaml",
                                        "k8s/frontend.yaml", "k8s/mcp.yaml", "k8s/postgres.yaml"} <= evaluated.keys():
        raise ValueError("Faltan manifiestos o Dockerfiles esperados en la evaluación.")
    info = {"herramienta": command([binary, "--version"]).stdout.decode(errors="replace").strip(),
            "objetivo": target, "resultados_por_archivo": evaluated}
    if scanner == "misconfig":
        info["alcance"] = "Manifiestos renderizables y valores estáticos. Los parámetros de despliegue reales quedan pendientes."
    if scanner == "secret":
        info["alcance"] = "Árbol de trabajo local, exclusiones de artefactos y filtros integrados de Trivy. Sin historial Git."
    return info, findings


def regressions(suites, env):
    with tempfile.TemporaryDirectory(prefix="billetera-vitest-") as tmp:
        output = Path(tmp) / "result.json"
        proc = command(["node", "node_modules/vitest/vitest.mjs", "run", *suites, "--reporter=json",
                        "--outputFile", str(output)], cwd=ROOT / "backend", env=env, allowed=(0, 1), timeout=150)
        if not output.exists():
            raise RuntimeError("Vitest no produjo el reporte. Verificar las dependencias instaladas del backend.")
        data = json.loads(output.read_bytes())
        cases = [{"file": Path(s["name"]).relative_to(ROOT).as_posix(), "caso": a["title"], "estado": a["status"],
                  "duracion_ms": a.get("duration")} for s in data["testResults"] for a in s["assertionResults"]]
        expected = {"backend/" + name for name in suites}
        if {c["file"] for c in cases} != expected:
            raise RuntimeError("Vitest no produjo casos para todas las suites solicitadas.")
        failed = [dict(id="REGRESION", severity="CONTROL", file=c["file"], title=c["caso"],
                       action="Revisar la aserción y repetir en el clúster temporal.") for c in cases if c["estado"] != "passed"]
        if (proc.returncode or not data["success"]) and not failed:
            raise RuntimeError("Vitest informó un error de inicialización, ejecución o cierre de suite.")
        return {"casos": cases}, failed


def pure_tests():
    return regressions(["tests/domain.test.ts", "tests/money.test.ts"], os.environ.copy())


def api_tests():
    # La suite vacía tablas. Siempre inicia su propio clúster, con contraseña aleatoria.
    ctl = shutil.which("pg_ctl")
    if not ctl:
        raise RuntimeError("Falta PostgreSQL con pgcrypto y pg_ctl en PATH.")
    initdb = str(Path(ctl).with_name("initdb" + Path(ctl).suffix))
    with tempfile.TemporaryDirectory(prefix="billetera-pg-") as tmp:
        data = Path(tmp) / "data"
        password = secrets.token_hex(32)
        pw = Path(tmp) / "pw"
        pw.write_text(password + "\n", encoding="ascii")
        command([initdb, "-D", str(data), "-U", "wallet_test", "-A", "scram-sha-256", "--pwfile", str(pw),
                 "--encoding=UTF8", "--locale=C"], timeout=90)
        pw.unlink()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        try:
            options = f"-h 127.0.0.1 -p {port}"
            if os.name == "posix":
                options += " -c unix_socket_directories=''"
            command([ctl, "-D", str(data), "-l", str(Path(tmp) / "pg.log"), "-w", "-t", "30",
                     "-o", options, "start"], timeout=45, quiet=True)
            env = {**os.environ, "DATABASE_URL": f"postgresql://wallet_test:{password}@127.0.0.1:{port}/postgres",
                   "NODE_ENV": "test", "VITEST": "true", "USE_FAKES": "true", "DOTENV_CONFIG_PATH": os.devnull,
                   "FX_PROVIDER_URL": "http://127.0.0.1:1", "SANDBOX_MODE": "false"}
            env["AUTH_MODE"] = "required"
            env["PIN_PEPPER"] = secrets.token_hex(32)
            return regressions(["tests/security.test.ts", "tests/security-headers.test.ts"], env)
        finally:
            if (data / "postmaster.pid").exists():
                command([ctl, "-D", str(data), "-w", "-t", "30", "-m", "fast", "stop"], timeout=45, quiet=True)
