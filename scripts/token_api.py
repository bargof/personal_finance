"""
Crea el token con el que la app móvil entra a la API.

    python scripts/token_api.py            lo crea si falta y lo copia
    python scripts/token_api.py --nuevo    lo cambia por otro
    python scripts/token_api.py --mostrar  además lo imprime

Vive en `.env`, que git ignora. Cambiarlo deja fuera a los teléfonos que
usen el anterior: es lo que hay que hacer si se pierde uno.
"""

from __future__ import annotations

import argparse
import os
import secrets
import shutil
import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
CLAVE = "API_TOKEN"


def leer(env: Path) -> str:
    """El token guardado, o vacío si no hay."""
    if not env.exists():
        return ""
    for linea in env.read_text(encoding="utf-8").splitlines():
        nombre, _, valor = linea.partition("=")
        if nombre.strip() == CLAVE:
            return valor.strip()
    return ""


def guardar(env: Path, token: str) -> None:
    """Escribe el token sin tocar las demás líneas, legible sólo por el dueño."""
    lineas = env.read_text(encoding="utf-8").splitlines() if env.exists() else []
    lineas = [li for li in lineas if li.partition("=")[0].strip() != CLAVE]
    lineas.append(f"{CLAVE}={token}")
    temporal = env.with_name(env.name + ".tmp")
    descriptor = os.open(temporal, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as archivo:
        archivo.write("\n".join(lineas) + "\n")
    temporal.replace(env)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--nuevo", action="store_true", help="Cambia el token.")
    parser.add_argument("--mostrar", action="store_true", help="Lo imprime.")
    parser.add_argument("--asegurar", action="store_true", help="Sólo si falta.")
    parser.add_argument("--env", type=Path, default=RAIZ / ".env")
    args = parser.parse_args()

    token = leer(args.env)
    if args.nuevo or not token:
        token = secrets.token_urlsafe(32)
        guardar(args.env, token)
        print(f"Token nuevo guardado en {args.env}")
    if args.asegurar:
        return
    if args.mostrar:
        print(token)
    if shutil.which("pbcopy"):
        subprocess.run(["pbcopy"], input=token.encode(), check=True)
        print("Copiado: pégalo en la app, en Conexión.")


if __name__ == "__main__":
    main()
