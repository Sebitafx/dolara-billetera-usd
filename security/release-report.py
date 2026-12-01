"""Consolida los dos informes vinculados al manifiesto que generó GitHub."""
import json
from pathlib import Path
import sys


def main(folder, commit, execution):
    hashes = {}
    for line in (folder / "SHA256SUMS").read_text(encoding="ascii").splitlines():
        digest, name = line.split()
        hashes[name] = digest
    rows = []
    approved = True
    for image in ("backend", "frontend"):
        file = folder / (image + ".json")
        counts = {}
        details = "Sin informe válido"
        status = "ERROR"
        if file.is_file():
            try:
                data = json.loads(file.read_bytes())
                matches = (data["commit"] == commit and data["imagen"] == f"billetera-usd-{image}:{commit}"
                           and data["sha256_tar"] == hashes[image + "-image.tar"])
                if matches and data["estado"] in ("BLOQUEADO", "APROBADO", "ERROR"):
                    status = data["estado"]
                    counts = data.get("por_severidad", {})
                    details = f"[Detalle]({file.name})"
            except (KeyError, ValueError, TypeError):
                pass
        approved &= status == "APROBADO"
        columns = [str(counts.get(s, 0)) if status != "ERROR" else "—"
                   for s in ("CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN")]
        rows.append("| " + " | ".join([image, status, *columns, details]) + " |")
    state = "APROBADO" if approved else "BLOQUEADO"
    lines = ["# Verificación de imágenes de la billetera USD", "", f"**{state}** · {execution}", "",
             f"Commit de referencia: `{commit}`.", "",
             "| Imagen | Estado | Críticas | Altas | Medias | Bajas | Sin clasificar | Evidencia |",
             "|---|---|---:|---:|---:|---:|---:|---|", *rows, "",
             "Los recuentos corresponden a avisos por paquete y ubicación dentro de cada imagen Linux/AMD64.",
             "Las huellas de los archivos evaluados están en [SHA256SUMS](SHA256SUMS).", ""]
    (folder / "resumen.md").write_text("\n".join(lines), encoding="utf-8")
    return 0 if approved else 1


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1]), sys.argv[2], sys.argv[3]))
