"""Letterboxd -> datos/letterboxd.json

Fuentes (todas públicas):
  1. Exportación de Letterboxd en fuentes/ (ratings.csv y, si están, watched.csv,
     watchlist.csv, diary.csv): carga el histórico completo.
  2. RSS del diario (https://letterboxd.com/USUARIO/rss/): lo nuevo cada día
     (solo trae las 50 últimas entradas).
  3. Watchlist pública (páginas /USUARIO/watchlist/).
  4. Ficha de cada película (/film/SLUG/): director, reparto, géneros, país,
     duración, media y votos de Letterboxd, IMDb y TMDB.

Regla de oro: si una fuente falla o viene vacía, NO se borra nada guardado.
Cada película va en su propio try; un fallo se reintenta en la siguiente
ejecución y al tercer fallo el script termina con código 3 (falla el workflow
y GitHub manda un correo) una sola vez.
"""
import csv
import html
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from comun import FUENTES, UA, Bloqueado, descargar, guardar_json, leer_json  # noqa: E402

USUARIO = "xoanxi"
BASE = "https://letterboxd.com"
ARCHIVO = "letterboxd.json"
MAX_FALLOS = 3
REFRESCO_DIAS = 30        # cada cuánto se refresca la media de una ficha ya leída
MAX_REFRESCOS = 10        # fichas antiguas refrescadas por ejecución
SERIES_A_MANO = {"fullmetal-alchemist-brotherhood"}  # series: fuera del seguimiento
NS = {"letterboxd": "https://letterboxd.com", "tmdb": "https://themoviedb.org"}

avisos = []  # fallos que llegan a MAX_FALLOS en esta ejecución


# ---------------------------------------------------------------- utilidades
def apuntar_fallo(datos, clave, error):
    errores = datos.setdefault("errores", {})
    e = errores.setdefault(clave, {"veces": 0})
    e["veces"] += 1
    e["ultimo"] = str(error)[:200]
    print(f"  ! {clave}: {error} (fallo {e['veces']})")
    if e["veces"] >= MAX_FALLOS and not e.get("avisado"):
        e["avisado"] = True
        avisos.append(clave)


def limpiar_fallo(datos, clave):
    datos.get("errores", {}).pop(clave, None)


class _SinRedireccion(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def slug_de_enlace(uri, datos):
    """boxd.it/xxxx -> slug de la película (se guarda para no repetir)."""
    enlaces = datos.setdefault("enlaces", {})
    if uri in enlaces:
        return enlaces[uri]
    opener = urllib.request.build_opener(_SinRedireccion)
    req = urllib.request.Request(uri, method="HEAD", headers={"User-Agent": UA})
    destino = None
    try:
        opener.open(req, timeout=30)
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308):
            destino = e.headers.get("Location", "")
        elif e.code in (403, 429):
            raise Bloqueado(f"{e.code} en {uri}")
        else:
            raise
    m = re.search(r"/film/([^/]+)/", destino or "")
    if not m:
        raise ValueError(f"no se pudo resolver {uri}")
    enlaces[uri] = m.group(1)
    return m.group(1)


def pelicula(datos, slug):
    p = datos["peliculas"].setdefault(slug, {
        "titulo": None, "anio": None, "url": f"{BASE}/film/{slug}/",
        "vista": False, "nota": None, "fecha": None, "en_watchlist": False,
    })
    # una vez marcada como serie (a mano o por la ficha) se queda marcada
    p["serie"] = bool(p.get("serie")) or slug in SERIES_A_MANO
    return p


def a_nota(valor):
    try:
        v = float(valor)
        return v if 0 < v <= 5 else None
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- fuentes
def leer_exportacion(datos):
    """CSV de la exportación de Letterboxd, si están en fuentes/."""
    archivos = [("watched.csv", "vista"), ("diary.csv", "vista"),
                ("ratings.csv", "nota"), ("watchlist.csv", "watchlist")]
    vistos = 0
    for nombre, tipo in archivos:
        ruta = os.path.join(FUENTES, nombre)
        if not os.path.exists(ruta):
            continue
        with open(ruta, encoding="utf-8-sig") as f:
            filas = list(csv.DictReader(f))
        print(f"- {nombre}: {len(filas)} filas")
        for fila in filas:
            uri = fila.get("Letterboxd URI", "").strip()
            try:
                slug = slug_de_enlace(uri, datos)
            except Exception as e:
                apuntar_fallo(datos, f"enlace:{uri}", e)
                continue
            limpiar_fallo(datos, f"enlace:{uri}")
            p = pelicula(datos, slug)
            p["titulo"] = p["titulo"] or fila.get("Name")
            p["anio"] = p["anio"] or (int(fila["Year"]) if fila.get("Year") else None)
            fecha = fila.get("Watched Date") or fila.get("Date")
            if tipo == "watchlist":
                # la exportación puede ser vieja: solo se usa si aún no sabemos nada
                if "watchlist_web" not in datos:
                    p["en_watchlist"] = not p["vista"]
                continue
            p["vista"] = True
            p["en_watchlist"] = False
            if tipo == "nota" and a_nota(fila.get("Rating")):
                p["nota"] = a_nota(fila["Rating"])
            if fecha and (not p["fecha"] or fecha > p["fecha"]):
                p["fecha"] = fecha
            vistos += 1
    return vistos


def leer_rss(datos):
    """Diario por RSS. Devuelve nº de entradas leídas (0 si falla)."""
    try:
        xml = descargar(f"{BASE}/{USUARIO}/rss/")
        raiz = ET.fromstring(xml)
    except Exception as e:
        apuntar_fallo(datos, "fuente:rss", e)
        return 0
    limpiar_fallo(datos, "fuente:rss")
    n = 0
    for item in raiz.iter("item"):
        guid = (item.findtext("guid") or "")
        if not (guid.startswith("letterboxd-review") or guid.startswith("letterboxd-watch")):
            continue  # listas u otras cosas
        enlace = item.findtext("link") or ""
        m = re.search(r"/film/([^/]+)/", enlace)
        if not m:
            continue
        slug = m.group(1)
        p = pelicula(datos, slug)
        p["titulo"] = p["titulo"] or item.findtext("letterboxd:filmTitle", namespaces=NS)
        anio = item.findtext("letterboxd:filmYear", namespaces=NS)
        p["anio"] = p["anio"] or (int(anio) if anio else None)
        p["vista"] = True
        p["en_watchlist"] = False
        nota = a_nota(item.findtext("letterboxd:memberRating", namespaces=NS))
        if nota:
            p["nota"] = nota
        fecha = item.findtext("letterboxd:watchedDate", namespaces=NS)
        if fecha and (not p["fecha"] or fecha > p["fecha"]):
            p["fecha"] = fecha
        tmdb = item.findtext("tmdb:movieId", namespaces=NS)
        if tmdb:
            p["tmdb"] = int(tmdb)
        n += 1
    print(f"- RSS: {n} entradas")
    return n


def leer_watchlist(datos):
    """Watchlist pública. Si falla o viene vacía, no se toca lo guardado."""
    slugs = {}
    pagina = 1
    try:
        while pagina <= 30:
            url = f"{BASE}/{USUARIO}/watchlist/" + (f"page/{pagina}/" if pagina > 1 else "")
            h = descargar(url)
            encontrados = re.findall(
                r'data-item-slug="([^"]+)"[^>]*?data-item-name="([^"]*)"|'
                r'data-item-name="([^"]*)"[^>]*?data-item-slug="([^"]+)"', h)
            nuevos = 0
            for a, b, c, d in encontrados:
                slug, nombre = (a, b) if a else (d, c)
                if slug not in slugs:
                    slugs[slug] = html.unescape(nombre)
                    nuevos += 1
            if not nuevos or f"/watchlist/page/{pagina + 1}/" not in h:
                break
            pagina += 1
    except Exception as e:
        apuntar_fallo(datos, "fuente:watchlist", e)
        return None
    limpiar_fallo(datos, "fuente:watchlist")
    if not slugs:
        print("- Watchlist vacía: no se toca lo guardado")
        return None
    for slug, nombre in slugs.items():
        p = pelicula(datos, slug)
        m = re.match(r"(.*) \((\d{4})\)$", nombre)
        if m:
            p["titulo"] = p["titulo"] or m.group(1)
            p["anio"] = p["anio"] or int(m.group(2))
        if not p["vista"]:
            p["en_watchlist"] = True
    # las que ya no están en la watchlist se quedan guardadas, solo cambia la marca
    for slug, p in datos["peliculas"].items():
        if p.get("en_watchlist") and slug not in slugs:
            p["en_watchlist"] = False
    datos["watchlist_web"] = sorted(slugs)
    print(f"- Watchlist: {len(slugs)} películas")
    return len(slugs)


def leer_ficha(slug):
    h = descargar(f"{BASE}/film/{slug}/")
    m = re.search(r'<script type="application/ld\+json">\s*(?:/\*.*?\*/)?\s*(\{.*?\})\s*'
                  r'(?:/\*.*?\*/)?\s*</script>', h, re.S)
    if not m:
        raise ValueError("ficha sin datos estructurados")
    d = json.loads(m.group(1))
    titulo = re.search(r'og:title" content="([^"]*)"', h)
    ficha = {}
    if titulo:
        t = html.unescape(titulo.group(1))
        mt = re.match(r"(.*) \((\d{4})\)$", t)
        if mt:
            ficha["titulo"], ficha["anio"] = mt.group(1), int(mt.group(2))
        else:
            ficha["titulo"] = t
    ficha["directores"] = [x["name"] for x in d.get("director", [])]
    ficha["reparto"] = [x["name"] for x in d.get("actor", [])][:10]
    ficha["generos"] = d.get("genre", [])
    ficha["paises"] = [x["name"] for x in d.get("countryOfOrigin", [])]
    dur = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?", d.get("duration", "") or "")
    if dur and (dur.group(1) or dur.group(2)):
        ficha["duracion"] = int(dur.group(1) or 0) * 60 + int(dur.group(2) or 0)
    ag = d.get("aggregateRating") or {}
    ficha["media_letterboxd"] = ag.get("ratingValue")
    ficha["votos_letterboxd"] = ag.get("ratingCount")
    imdb = re.search(r"imdb\.com/title/(tt\d+)", h)
    tmdb = re.search(r"themoviedb\.org/(movie|tv)/(\d+)", h)
    ficha["imdb"] = imdb.group(1) if imdb else None
    if tmdb:
        ficha["tmdb"] = int(tmdb.group(2))
        if tmdb.group(1) == "tv":
            ficha["serie"] = True
    ficha["ficha"] = datetime.now(timezone.utc).date().isoformat()
    return ficha


def completar_fichas(datos):
    hoy = datetime.now(timezone.utc).date()
    limite = (hoy - timedelta(days=REFRESCO_DIAS)).isoformat()
    pendientes = [s for s, p in datos["peliculas"].items() if not p.get("ficha")]
    viejas = sorted((p["ficha"], s) for s, p in datos["peliculas"].items()
                    if p.get("ficha") and p["ficha"] < limite)
    pendientes += [s for _, s in viejas[:MAX_REFRESCOS]]
    print(f"- Fichas por leer: {len(pendientes)}")
    for slug in pendientes:
        clave = f"ficha:{slug}"
        if datos.get("errores", {}).get(clave, {}).get("avisado"):
            continue  # ya avisado: no se insiste cada día
        try:
            ficha = leer_ficha(slug)
        except Bloqueado as e:
            apuntar_fallo(datos, clave, e)
            print("  Letterboxd bloquea: se para y se sigue otro día")
            return
        except Exception as e:
            apuntar_fallo(datos, clave, e)
            continue
        limpiar_fallo(datos, clave)
        p = datos["peliculas"][slug]
        serie = ficha.pop("serie", False)
        for k, v in ficha.items():
            if v not in (None, [], ""):
                p[k] = v
        p["serie"] = p.get("serie") or serie


def resumen(datos):
    pel = [p for p in datos["peliculas"].values()]
    vistas = [p for p in pel if p["vista"]]
    notas = [p["nota"] for p in vistas if p.get("nota")]
    return {
        "vistas": len(vistas),
        "con_nota": len(notas),
        "watchlist": sum(1 for p in pel if p.get("en_watchlist")),
        "media": round(sum(notas) / len(notas), 2) if notas else None,
    }


def main():
    datos = leer_json(ARCHIVO, {"usuario": USUARIO, "peliculas": {}})
    antes = len(datos["peliculas"])
    leer_exportacion(datos)
    leer_rss(datos)
    leer_watchlist(datos)
    completar_fichas(datos)
    # seguridad: nunca menos películas que antes
    assert len(datos["peliculas"]) >= antes, "se han perdido películas: no se guarda"
    datos["resumen"] = resumen(datos)
    datos["peliculas"] = dict(sorted(datos["peliculas"].items()))
    cambio = guardar_json(ARCHIVO, datos)
    print(f"Resumen: {datos['resumen']} | {'guardado' if cambio else 'sin cambios'}")
    if avisos:
        print("AVISO: fallan 3 veces seguidas:", ", ".join(avisos))
        sys.exit(3)


if __name__ == "__main__":
    main()
