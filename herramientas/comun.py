"""Utilidades comunes de los scripts (solo biblioteca estándar)."""
import json
import os
import time
import urllib.request
import urllib.error
from datetime import datetime, timezone

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATOS = os.path.join(RAIZ, "datos")
FUENTES = os.path.join(RAIZ, "fuentes")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")


class Bloqueado(Exception):
    """La web ha respondido 403/429: no se insiste, se busca otra fuente."""


def descargar(url, espera=1.0, intentos=2, ua=UA):
    """Descarga texto. Si la web bloquea (403/429) lanza Bloqueado sin reintentar."""
    ultimo = None
    for i in range(intentos):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": ua})
            with urllib.request.urlopen(req, timeout=30) as r:
                texto = r.read().decode("utf-8", errors="replace")
            time.sleep(espera)
            return texto
        except urllib.error.HTTPError as e:
            if e.code in (403, 429):
                raise Bloqueado(f"{e.code} en {url}")
            ultimo = e
        except Exception as e:  # red, timeout...
            ultimo = e
        time.sleep(3 * (i + 1))
    raise ultimo


def ahora():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def leer_json(nombre, defecto):
    ruta = os.path.join(DATOS, nombre)
    if not os.path.exists(ruta):
        return defecto
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


def guardar_json(nombre, datos):
    """Guarda solo si cambia algo aparte de 'actualizado'. Devuelve True si guardó."""
    anterior = leer_json(nombre, None)
    if anterior is not None:
        a = dict(anterior); a.pop("actualizado", None)
        b = dict(datos); b.pop("actualizado", None)
        if a == b:
            return False
    datos["actualizado"] = ahora()
    os.makedirs(DATOS, exist_ok=True)
    ruta = os.path.join(DATOS, nombre)
    tmp = ruta + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(datos, f, ensure_ascii=False, indent=1, sort_keys=False)
        f.write("\n")
    os.replace(tmp, ruta)
    return True
