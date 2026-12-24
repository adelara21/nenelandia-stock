#!/usr/bin/env python3
"""Avisa si UN proveedor lleva dias sin mover su stock (feed parado).

Por que existe (23-dic-2026): Cambrass dejo de actualizar su FTP y su URL del
10 al 23 de diciembre. Los ficheros se descargaban bien, asi que nada fallaba,
y como Bimbidreams si cambiaba, el aviso de Odoo (que mira el fichero entero)
no salto. Se vendio stock que ya no existia.

Como funciona: compara las versiones guardadas de docs/stock.csv en el
historial de git, separando los EAN de cada proveedor con su maestro. Si el
ultimo cambio de un proveedor es de hace mas de DIAS_MAX dias, termina con
error y GitHub manda su correo de fallo.

NO toca el stock: corre despues de publicar, en un trabajo aparte.
"""

import csv
import datetime
import glob
import io
import json
import os
import subprocess
import sys

DIAS_MAX = 4
FICHERO = "docs/stock.csv"


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True,
                          encoding="utf-8").stdout


def leer_stock(commit):
    filas = csv.reader(io.StringIO(git("show", f"{commit}:{FICHERO}")), delimiter=";")
    return {f[0]: f[1] for f in filas if len(f) > 1}


def leer_maestros():
    out = {}
    for ruta in sorted(glob.glob("masters/*.json")):
        with open(ruta, encoding="utf-8") as f:
            out[os.path.splitext(os.path.basename(ruta))[0]] = set(json.load(f))
    return out


def ha_cambiado(antes, despues, eans):
    """True si algun EAN del proveedor cambia de stock o aparece nuevo.
    Los que se caen del fichero NO cuentan: los suelta nuestro propio limite
    de 60 dias aunque el feed este parado."""
    return any(antes.get(e) != despues[e] for e in eans if e in despues)


def ultimos_cambios(commits, maestros):
    """{proveedor: fecha del ultimo cambio}. commits: [(sha, fecha)], del mas
    nuevo al mas viejo. Sin ningun cambio en el historial -> el mas viejo."""
    fechas = {}
    despues = leer_stock(commits[0][0])
    for (_, fecha), (sha_antes, _) in zip(commits, commits[1:]):
        if len(fechas) == len(maestros):
            break
        antes = leer_stock(sha_antes)
        for nombre, eans in maestros.items():
            if nombre not in fechas and ha_cambiado(antes, despues, eans):
                fechas[nombre] = fecha
        despues = antes
    return {n: fechas.get(n, commits[-1][1]) for n in maestros}


def main():
    ahora = datetime.datetime.now(datetime.timezone.utc)
    commits = []
    for linea in git("log", "--format=%H %cI", "--", FICHERO).splitlines():
        sha, fecha = linea.split()
        commits.append((sha, datetime.datetime.fromisoformat(fecha)))
    maestros = leer_maestros()
    if len(commits) < 2 or not maestros:
        sys.exit("ERROR: no hay historial o maestros para comparar.")

    # Un EAN que sirven los dos no dice cual de ellos se ha movido
    propios = {n: s.difference(*(o for m, o in maestros.items() if m != n))
               for n, s in maestros.items()}

    parados = []
    for nombre, fecha in ultimos_cambios(commits, propios).items():
        dias = (ahora - fecha).total_seconds() / 86400
        print(f"[{nombre}] ultimo cambio de stock: {fecha:%d-%m-%Y} "
              f"(hace {dias:.1f} dias)")
        if dias > DIAS_MAX:
            parados.append(f"{nombre.upper()} lleva {int(dias)} dias sin mover su stock "
                           f"(ultimo cambio: {fecha:%d-%m-%Y}). Preguntar al proveedor "
                           f"si su fichero esta parado o si estan cerrados.")
    # URL complementaria caida: se publica con su ultima lectura buena, pero
    # esos articulos (y solo esos) llevan stock congelado. Ver leer_extra().
    for ruta in sorted(glob.glob("estado/*_url.json")):
        with open(ruta, encoding="utf-8") as f:
            estado = json.load(f)
        if estado["falla_desde"]:
            nombre = os.path.basename(ruta)[:-len("_url.json")].upper()
            parados.append(f"La URL de {nombre} falla desde el {estado['falla_desde']}. "
                           f"{len(estado['stock'])} articulos que no vienen en el FTP siguen "
                           f"con el stock del {estado['leido']}. Lo demas se ha actualizado bien.")
    for texto in parados:
        print(f"::error title=Stock de proveedor parado::{texto}")
    sys.exit(1 if parados else 0)


if __name__ == "__main__":
    main()
