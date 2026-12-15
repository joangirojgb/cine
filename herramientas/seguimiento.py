"""Seguimiento -> datos/seguimiento.json y descartadas.md

Qué películas se siguen: la watchlist de Letterboxd (y, desde la fase 3, las
que traigan el crítico y los festivales: critico.json / fuentes.json).

Para cada una:
  - TMDB (API gratis, clave en el secreto TMDB_API_KEY): títulos en España,
    director, sinopsis, duración, géneros, pósteres de reserva y fechas de
    estreno por país (cines, digital, físico).
  - JustWatch (sin clave): dónde verla en España: Prime Video (enlace https),
    otras plataformas, alquiler/compra (= ya hay copia digital) y cines.

Emparejamiento: título + año + director. Si el año de la otra fuente cae más
de 2 años antes o más de 3 después, es otra película y no se empareja.
Series fuera (decide TMDB + lista series_a_mano de correcciones.json).
Cada película en su propio try; al tercer fallo seguido el script termina con
código 3 una sola vez (falla el workflow y llega un correo).
"""
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from comun import RAIZ, UA, guardar_json, leer_json  # noqa: E402

ARCHIVO = "seguimiento.json"
PAIS = "ES"
MAX_FALLOS = 3
DIAS_EN_CINES = 150          # «en cines» = estrenada en España hace 5 meses o menos
REFRESCO_TMDB_DIAS = 3
JW_URL = "https://apis.justwatch.com/graphql"
TMDB_URL = "https://api.themoviedb.org/3"
TMDB_IMG = "https://image.tmdb.org/t/p/"
JW_IMG = "https://images.justwatch.com"
PRIME = {"amazonprimevideo", "amazonprimevideowithads"}
HOY = datetime.now(timezone.utc).date()

avisos = []


class Bloqueado(Exception):
    pass


# ---------------------------------------------------------------- utilidades
def normalizar(t):
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    t = t.replace("&", " and ")
    t = re.sub(r"\b(the|a|an|el|la|los|las|le|les|il)\b", " ", t)
    return re.sub(r"[^a-z0-9]+", "", t)


def anio_valido(nuestro, suyo):
    """Regla del encargo: como mucho 2 años antes o 3 después."""
    if not nuestro or not suyo:
        return True
    return -2 <= suyo - nuestro <= 3


def directores_coinciden(a, b):
    if not a or not b:
        return True  # sin datos no se puede descartar por director
    na = {normalizar(x) for x in a} - {""}
    nb = {normalizar(x) for x in b} - {""}
    if not na or not nb:
        return True  # nombres en otro alfabeto (小林正樹): no sirven para descartar
    return bool(na & nb)


def https(url):
    if url and url.startswith("http://"):
        return "https://" + url[len("http://"):]
    return url


def fallo(datos, clave, error):
    errores = datos.setdefault("errores", {})
    e = errores.setdefault(clave, {"veces": 0})
    e["veces"] += 1
    e["ultimo"] = str(error)[:200]
    print(f"  ! {clave}: {e['ultimo']} (fallo {e['veces']})")
    if e["veces"] >= MAX_FALLOS and not e.get("avisado"):
        e["avisado"] = True
        avisos.append(clave)


def sin_fallo(datos, clave):
    datos.get("errores", {}).pop(clave, None)


# ---------------------------------------------------------------- TMDB
class TMDB:
    def __init__(self, clave):
        self.clave = clave.strip() if clave else ""
        self.activo = bool(self.clave)
        self.bearer = self.clave.startswith("eyJ")  # token v4 de lectura

    def get(self, ruta, **params):
        if not self.bearer:
            params["api_key"] = self.clave
        url = f"{TMDB_URL}{ruta}?{urllib.parse.urlencode(params)}"
        cab = {"User-Agent": UA, "Accept": "application/json"}
        if self.bearer:
            cab["Authorization"] = f"Bearer {self.clave}"
        for intento in range(3):
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers=cab), timeout=30) as r:
                    datos = json.load(r)
                time.sleep(0.25)
                return datos
            except urllib.error.HTTPError as e:
                # nunca se imprime la URL: lleva la clave
                if e.code == 404:
                    return None
                if e.code in (401, 403):
                    raise RuntimeError(f"TMDB rechaza la clave ({e.code}): revisa el secreto TMDB_API_KEY")
                if e.code == 429:
                    raise Bloqueado("TMDB 429: demasiadas peticiones")
                error = f"TMDB HTTP {e.code} en {ruta}"
            except Exception as e:
                error = f"TMDB {type(e).__name__} en {ruta}"
            time.sleep(3 * (intento + 1))
        raise RuntimeError(error)

    def pelicula(self, tmdb_id):
        return self.get(f"/movie/{tmdb_id}", language="es-ES",
                        append_to_response="release_dates,credits,external_ids,alternative_titles")

    def buscar(self, titulo, anio):
        res = self.get("/search/movie", query=titulo, language="es-ES",
                       **({"year": anio} if anio else {}))
        return (res or {}).get("results", [])

    def es_serie(self, titulo):
        res = self.get("/search/tv", query=titulo) or {}
        return res.get("results", [])


def fechas(det):
    """Fechas de estreno: España por tipo y la primera copia digital/física del mundo."""
    es, digital_mundo = {}, None
    for pais in (det.get("release_dates") or {}).get("results", []):
        for r in pais.get("release_dates", []):
            f = (r.get("release_date") or "")[:10]
            if not f:
                continue
            t = r.get("type")
            if t in (4, 5) and (not digital_mundo or f < digital_mundo):
                digital_mundo = f
            if pais.get("iso_3166_1") != PAIS:
                continue
            campo = {2: "cines", 3: "cines", 4: "digital", 5: "fisico"}.get(t)
            if campo and (campo not in es or f < es[campo]):
                es[campo] = f
    return es, digital_mundo


def datos_tmdb(det):
    directores = [c["name"] for c in (det.get("credits") or {}).get("crew", [])
                  if c.get("job") == "Director"]
    es, digital_mundo = fechas(det)
    anio = int(det["release_date"][:4]) if det.get("release_date") else None
    return {
        "tmdb": det["id"],
        "imdb": (det.get("external_ids") or {}).get("imdb_id") or det.get("imdb_id"),
        "titulo": det.get("title"),
        "titulo_original": det.get("original_title"),
        "anio_tmdb": anio,
        "directores": directores,
        "reparto": [c["name"] for c in (det.get("credits") or {}).get("cast", [])[:8]],
        "sinopsis": det.get("overview") or None,
        "duracion": det.get("runtime") or None,
        "generos": [g["name"] for g in det.get("genres", [])],
        "paises": [p["iso_3166_1"] for p in det.get("production_countries", [])],
        "poster_tmdb": TMDB_IMG + "w500" + det["poster_path"] if det.get("poster_path") else None,
        "fondo_tmdb": TMDB_IMG + "w1280" + det["backdrop_path"] if det.get("backdrop_path") else None,
        "nota_tmdb": det.get("vote_average"),
        "votos_tmdb": det.get("vote_count"),
        "estreno_es": es,
        "digital_mundo": digital_mundo,
    }


# ---------------------------------------------------------------- JustWatch
CAMPOS_JW = """id objectType
content(country:ES,language:"es"){title originalTitle originalReleaseYear fullPath runtime
  shortDescription posterUrl backdrops{backdropUrl} externalIds{imdbId tmdbId}
  credits(role:DIRECTOR){name}}
offers(country:ES,platform:WEB){monetizationType standardWebURL package{clearName technicalName}}"""
Q_BUSCAR = ("query($q:String!){popularTitles(country:ES,first:8,filter:{searchQuery:$q})"
            "{edges{node{" + CAMPOS_JW + "}}}}")
Q_NODO = "query($id:ID!){node(id:$id){... on Movie{" + CAMPOS_JW + "}}}"


def jw(query, variables):
    cuerpo = json.dumps({"query": query, "variables": variables}).encode()
    req = urllib.request.Request(JW_URL, data=cuerpo, headers={
        "Content-Type": "application/json", "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            d = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (403, 429):
            raise Bloqueado(f"JustWatch {e.code}")
        raise
    time.sleep(1)
    if d.get("errors"):
        raise RuntimeError(f"JustWatch: {d['errors'][0].get('message', '')[:120]}")
    return d["data"]


def buscar_jw(peli):
    """Devuelve (nodo, motivo_si_no). Primero por id de TMDB/IMDb, si no título+año+director."""
    vistos = set()
    titulos = [peli.get("titulo_original"), peli.get("titulo"), peli.get("titulo_letterboxd")] + \
        list(peli.get("titulos_alt") or [])
    rechazos = []
    for t in titulos:
        if not t or normalizar(t) in vistos:
            continue
        vistos.add(normalizar(t))
        edges = jw(Q_BUSCAR, {"q": t})["popularTitles"]["edges"]
        for e in edges:
            n = e["node"]
            c = n.get("content") or {}
            ids = c.get("externalIds") or {}
            if n.get("objectType") != "MOVIE":
                continue
            mismo_id = ((peli.get("tmdb") and str(ids.get("tmdbId")) == str(peli["tmdb"])) or
                        (peli.get("imdb") and ids.get("imdbId") == peli["imdb"]))
            anio_ok = anio_valido(peli.get("anio"), c.get("originalReleaseYear"))
            if mismo_id:
                if anio_ok:
                    return n, None
                rechazos.append(f"mismo id pero año {c.get('originalReleaseYear')}")
                continue
            if ids.get("tmdbId") and peli.get("tmdb"):
                continue  # tiene otro id de TMDB: es otra película
            titulo_ok = normalizar(t) in (normalizar(c.get("title")), normalizar(c.get("originalTitle")))
            dir_ok = directores_coinciden(peli.get("directores"), [x["name"] for x in c.get("credits") or []])
            if titulo_ok and anio_ok and dir_ok:
                return n, None
            if titulo_ok and not anio_ok:
                rechazos.append(f"«{c.get('title')}» de {c.get('originalReleaseYear')}: año fuera de rango")
    return None, "; ".join(rechazos) or "JustWatch no la encuentra"


def ofertas(nodo):
    c = nodo.get("content") or {}
    prime, otras, alquiler, cines = None, {}, {}, False
    for o in nodo.get("offers") or []:
        pkg = o.get("package") or {}
        tec, nombre = pkg.get("technicalName"), (pkg.get("clearName") or "").strip()
        url = https(o.get("standardWebURL"))
        tipo = o.get("monetizationType")
        if tipo == "CINEMA":
            cines = True
        elif tipo in ("FLATRATE", "FREE", "ADS"):
            if tec in PRIME:
                if not prime or tec == "amazonprimevideo":
                    prime = url
            else:
                otras.setdefault(nombre, url)
        elif tipo in ("RENT", "BUY"):
            a = alquiler.setdefault(nombre, {"plataforma": nombre, "tipos": [], "url": url})
            t = "alquiler" if tipo == "RENT" else "compra"
            if t not in a["tipos"]:
                a["tipos"].append(t)
    poster = c.get("posterUrl")
    fondo = (c.get("backdrops") or [{}])[0].get("backdropUrl") if c.get("backdrops") else None
    return {
        "justwatch": nodo["id"],
        "justwatch_url": "https://www.justwatch.com" + c["fullPath"] if c.get("fullPath") else None,
        "titulo_jw": c.get("title"),
        "anio_jw": c.get("originalReleaseYear"),
        "sinopsis_jw": c.get("shortDescription"),
        "duracion_jw": c.get("runtime"),
        "poster_jw": JW_IMG + poster.replace("{profile}", "s592").replace("{format}", "jpg") if poster else None,
        "fondo_jw": JW_IMG + fondo.replace("{profile}", "s1440").replace("{format}", "jpg") if fondo else None,
        "prime": prime,
        "otras_plataformas": [{"plataforma": k, "url": v} for k, v in sorted(otras.items())],
        "alquiler_compra": sorted(alquiler.values(), key=lambda x: x["plataforma"]),
        "cines_jw": cines,
    }


# ---------------------------------------------------------------- candidatas
def candidatas(correcciones):
    """Películas a seguir, con su origen: watchlist + crítico + festivales/listas/premios.
    Clave provisional: slug de Letterboxd o «titulo-normalizado-año»."""
    lb = leer_json("letterboxd.json", {"peliculas": {}})
    series = set(correcciones.get("series_a_mano", []))
    salida = {}
    for slug, p in lb["peliculas"].items():
        if not p.get("en_watchlist") or p.get("vista"):
            continue
        salida[slug] = {
            "letterboxd": slug, "titulo_letterboxd": p.get("titulo"), "anio": p.get("anio"),
            "directores": p.get("directores") or [], "tmdb": p.get("tmdb"),
            "imdb": p.get("imdb"), "serie": p.get("serie") or slug in series,
            "origenes": [{"tipo": "watchlist", "peso": 1}],
        }
    # Watchlist manual (fuentes/watchlist-manual.json): entra como watchlist sin pasar por Letterboxd.
    vistas_lb = {(normalizar(p.get("titulo")), p.get("anio")) for p in lb["peliculas"].values() if p.get("vista")}
    por_titulo = {(normalizar(c.get("titulo_letterboxd")), c.get("anio")): k for k, c in salida.items()}
    manuales = []
    ruta = os.path.join(RAIZ, "fuentes", "watchlist-manual.json")
    for e in (json.load(open(ruta, encoding="utf-8")) if os.path.exists(ruta) else []):
        titulo, anio = (e.get("titulo") or "").strip(), e.get("anio")
        if not titulo:
            continue
        origen = {"tipo": "watchlist", "fuente": "manual", "peso": 1}
        if e.get("nota"):
            origen["nota"] = e["nota"]
        clave = f"manual-{normalizar(titulo).replace(' ', '-')}-{anio or 'sin-anio'}"
        cand = {"titulo_letterboxd": titulo, "anio": anio, "directores": [], "origenes": [origen], "manual": True}
        if (normalizar(titulo), anio) in vistas_lb:
            manuales.append((clave, cand, "ya vista en Letterboxd: no entra en la watchlist manual"))
            continue
        k = por_titulo.get((normalizar(titulo), anio))
        if k:  # ya está en la watchlist de Letterboxd: una sola ficha, orígenes juntos
            salida[k]["origenes"].append(origen)
        else:
            salida[clave] = cand
    for archivo in ("critico.json", "fuentes.json"):
        extra = leer_json(archivo, {}).get("seguimiento", {})
        for clave, p in extra.items():
            c = salida.setdefault(clave, {**p, "origenes": []})
            for k in ("tmdb", "imdb", "letterboxd"):
                c[k] = c.get(k) or p.get(k)
            c["origenes"] = c["origenes"] + p.get("origenes", [])
            if clave in series or str(c.get("tmdb")) in series:
                c["serie"] = True
    return salida, lb, manuales


def buscar_tmdb(tmdb, cand):
    """Busca por título (original y alternativos) con la regla de años y el director.
    Sin coincidencia exacta de título, solo vale si el director coincide de verdad."""
    titulos = []
    for t in [cand.get("titulo_letterboxd")] + (cand.get("titulos_alt") or []):
        titulos += [x.strip() for x in (t or "").split(" / ") if x.strip()]
    anio = cand.get("anio")
    probados = set()
    for t in dict.fromkeys(titulos):
        for con_anio in ([True, False] if anio else [False]):
            for r in tmdb.buscar(t, anio if con_anio else None)[:6]:
                if r["id"] in probados:
                    continue
                probados.add(r["id"])
                ra = int(r["release_date"][:4]) if r.get("release_date") else None
                if not anio_valido(anio, ra):
                    continue
                det = tmdb.pelicula(r["id"])
                if not det:
                    continue
                # el título vale si coincide con el de España, el original o uno alternativo
                alt = [a.get("title") for a in (det.get("alternative_titles") or {}).get("titles", [])]
                nombres = {normalizar(x) for x in [r.get("title"), r.get("original_title")] + alt}
                titulo_ok = normalizar(t) in nombres
                dirs = datos_tmdb(det)["directores"]
                na = {normalizar(x) for x in cand.get("directores") or []} - {""}
                nb = {normalizar(x) for x in dirs} - {""}
                if titulo_ok and directores_coinciden(cand.get("directores"), dirs):
                    return det
                if not titulo_ok and na and nb and na & nb:
                    return det
    return None


# ---------------------------------------------------------------- principal
def procesar(clave, cand, anterior, tmdb, corr, datos, descartes):
    corr = corr.get(clave, {})
    if corr.get("ignorar"):
        descartes.append((clave, cand, f"ignorada a mano: {corr['ignorar']}", "fuera"))
        return None
    if cand.get("serie"):
        descartes.append((clave, cand, "es una serie (la app es solo de películas)", "fuera"))
        return None
    if corr.get("tmdb"):
        cand["tmdb"] = corr["tmdb"]
    # lo que TMDB no encontró se reintenta una vez por semana (o al corregirlo a mano)
    cache = datos.setdefault("no_encontradas", {})
    hace_semana = (HOY - timedelta(days=7)).isoformat()
    if clave in cache and cache[clave]["fecha"] > hace_semana and not cand.get("tmdb"):
        descartes.append((clave, cand, cache[clave]["motivo"], "fuera"))
        return None

    p = dict(anterior or {})
    p.update({k: cand[k] for k in ("letterboxd", "titulo_letterboxd", "anio", "origenes") if cand.get(k)})
    p["claves"] = [clave]

    # --- TMDB (se refresca cada pocos días)
    hace = (HOY - timedelta(days=REFRESCO_TMDB_DIAS)).isoformat()
    if tmdb.activo and (not p.get("tmdb_leido") or p["tmdb_leido"] < hace):
        tmdb_id = cand.get("tmdb") or p.get("tmdb")
        det = tmdb.pelicula(tmdb_id) if tmdb_id else buscar_tmdb(tmdb, cand)
        motivo = None
        if det is None:
            titulo = cand.get("titulo_letterboxd") or ""
            motivo = "TMDB no la encuentra como película (título + año + director)"
            if not tmdb_id and tmdb.es_serie(titulo):
                motivo += "; existe una serie con ese título"
        else:
            d = datos_tmdb(det)
            if not anio_valido(cand.get("anio"), d["anio_tmdb"]):
                motivo = f"TMDB da el año {d['anio_tmdb']}: fuera de rango"
        if motivo:
            cache[clave] = {"motivo": motivo, "fecha": HOY.isoformat()}
            descartes.append((clave, cand, motivo, "fuera"))
            return None
        cache.pop(clave, None)
        # TMDB a veces da el nombre en su alfabeto (小林正樹): se usa el de la fuente
        if cand.get("directores") and any(not normalizar(x) for x in d["directores"]):
            d["directores"] = cand["directores"]
        p.update(d)
        p["tmdb_leido"] = HOY.isoformat()
    else:
        for k in ("tmdb", "imdb", "directores"):
            if not p.get(k) and cand.get(k):
                p[k] = cand[k]
        p.setdefault("titulo", cand.get("titulo_letterboxd"))

    # --- JustWatch (cada día)
    nodo, motivo = None, None
    if corr.get("justwatch"):
        nodo = jw(Q_NODO, {"id": corr["justwatch"]}).get("node")
    if not nodo:
        nodo, motivo = buscar_jw({**p, "titulo_letterboxd": cand.get("titulo_letterboxd"),
                                  "titulos_alt": cand.get("titulos_alt"), "anio": cand.get("anio"),
                                  "directores": p.get("directores") or cand.get("directores")})
    if nodo:
        p.update(ofertas(nodo))
        p.pop("sin_justwatch", None)
    else:
        p["sin_justwatch"] = motivo
        descartes.append((clave, cand, motivo, "sin_plataformas"))
        p.setdefault("prime", None)
        p.setdefault("cines_jw", False)
        p.setdefault("otras_plataformas", [])
        p.setdefault("alquiler_compra", [])

    # --- resumen de dónde verla hoy
    es = p.get("estreno_es") or {}
    cines = es.get("cines")
    hoy = HOY.isoformat()
    reciente = cines and (HOY - timedelta(days=DIAS_EN_CINES)).isoformat() <= cines <= hoy
    p["en_cines"] = bool(reciente or (p.get("cines_jw") and (not cines or reciente)))
    p["proximamente_cines"] = cines if cines and cines > hoy else None
    digital_mundo = p.get("digital_mundo")
    p["copia_digital"] = bool(p.get("alquiler_compra") or p.get("prime") or p.get("otras_plataformas")
                              or (digital_mundo and digital_mundo <= hoy)
                              or (es.get("digital") and es["digital"] <= hoy))
    p["stremio"] = (f"https://web.stremio.com/#/detail/movie/{p['imdb']}"
                    if p["copia_digital"] and p.get("imdb") else None)
    p["poster"] = p.get("poster_jw") or p.get("poster_tmdb")
    p["fondo"] = p.get("fondo_jw") or p.get("fondo_tmdb")
    p["sinopsis"] = p.get("sinopsis") or p.get("sinopsis_jw")
    p["duracion"] = p.get("duracion") or p.get("duracion_jw")
    p["donde"] = (["cines"] if p["en_cines"] else []) + (["prime"] if p.get("prime") else []) + \
                 (["digital"] if p["copia_digital"] else [])
    return p


def fusionar(a, b):
    """Dos fuentes que resultan ser la misma película (mismo id de TMDB)."""
    vistos = {json.dumps(o, sort_keys=True) for o in a.get("origenes", [])}
    for o in b.get("origenes", []):
        if json.dumps(o, sort_keys=True) not in vistos:
            a.setdefault("origenes", []).append(o)
    a["claves"] = sorted(set(a.get("claves", [])) | set(b.get("claves", [])))
    a["letterboxd"] = a.get("letterboxd") or b.get("letterboxd")
    return a


def escribir_descartadas(descartes):
    lineas = ["# Películas descartadas o incompletas", "",
              "Lo genera `herramientas/seguimiento.py` en cada ejecución. Para arreglar un caso, "
              "añade una corrección en `herramientas/correcciones.json` (tmdb, justwatch o ignorar).", ""]
    grupos = [("fuera", "## Fuera del seguimiento", "No se han podido identificar o no son películas."),
              ("sin_plataformas", "## En seguimiento pero sin datos de JustWatch",
               "Se siguen igual (con datos de TMDB), pero aún no se sabe dónde verlas en España.")]
    if not descartes:
        lineas.append("Ninguna: todas las películas seguidas se han emparejado bien.")
    for tipo, titulo_g, ayuda in grupos:
        filas = sorted((d for d in descartes if d[3] == tipo), key=lambda x: x[0])
        if not filas:
            continue
        lineas += [titulo_g, "", ayuda, ""]
        for clave, cand, motivo, _ in filas:
            titulo = cand.get("titulo_letterboxd") or cand.get("titulo") or clave
            origen = ", ".join(sorted({o.get("fuente") or o["tipo"] for o in cand.get("origenes", [])}))
            lineas.append(f"- **{titulo}** ({cand.get('anio') or '¿año?'}) · {origen} · `{clave}` · {motivo}")
        lineas.append("")
    texto = "\n".join(lineas).rstrip() + "\n"
    ruta = os.path.join(RAIZ, "descartadas.md")
    if not os.path.exists(ruta) or open(ruta, encoding="utf-8").read() != texto:
        with open(ruta, "w", encoding="utf-8", newline="\n") as f:
            f.write(texto)


def main():
    correcciones = json.load(open(os.path.join(RAIZ, "herramientas", "correcciones.json"), encoding="utf-8"))
    corr = correcciones.get("correcciones", {})
    tmdb = TMDB(os.environ.get("TMDB_API_KEY"))
    if not tmdb.activo:
        print("AVISO: sin TMDB_API_KEY; solo se usa JustWatch")
    datos = leer_json(ARCHIVO, {"peliculas": {}})
    previas = {}
    for k, p in datos["peliculas"].items():
        for c in p.get("claves") or [p.get("letterboxd") or k]:
            previas[c] = (k, p)
    cands, lb, manuales = candidatas(correcciones)
    vistas_tmdb = {str(p["tmdb"]) for p in lb["peliculas"].values() if p.get("vista") and p.get("tmdb")}
    nuevas, descartes = {}, []
    for clave, cand, motivo in manuales:
        descartes.append((clave, cand, motivo, "fuera"))
    bloqueado = False
    print(f"- Películas a seguir: {len(cands)}")
    for clave, cand in cands.items():
        clave_ant, anterior = previas.get(clave, (None, None))
        id_fallo = f"peli:{clave}"
        p = None
        if bloqueado:
            p = anterior  # se conserva lo de ayer
        else:
            try:
                p = procesar(clave, cand, anterior, tmdb, corr, datos, descartes)
                sin_fallo(datos, id_fallo)
            except Bloqueado as e:
                print(f"  {e}: se para y se sigue mañana (se conserva lo guardado)")
                bloqueado = True
                p = anterior
            except Exception as e:
                fallo(datos, id_fallo, e)
                p = anterior
        if not p:
            continue
        # una manual que resulta ser una película ya vista no entra
        if cand.get("manual") and len(cand["origenes"]) == 1 and str(p.get("tmdb")) in vistas_tmdb:
            descartes.append((clave, cand, "ya vista en Letterboxd: no entra en la watchlist manual", "fuera"))
            continue
        k = str(p.get("tmdb") or clave_ant or clave)
        nuevas[k] = fusionar(nuevas[k], p) if k in nuevas else p
    for k, p in nuevas.items():
        p["peso"] = max((o.get("peso", 1) for o in p.get("origenes", [])), default=1)
        p["vista"] = str(p.get("tmdb")) in vistas_tmdb
    # las vistas en Letterboxd que ya no vienen de ninguna fuente se quedan, marcadas
    for k, p in datos["peliculas"].items():
        if k not in nuevas and str(p.get("tmdb")) in vistas_tmdb:
            p["vista"], p["origenes"], p["peso"] = True, [], 0
            nuevas[k] = p
    datos["peliculas"] = dict(sorted(nuevas.items(), key=lambda kv: (kv[1].get("titulo") or "")))
    datos["resumen"] = {
        "seguidas": len(nuevas),
        "vistas": sum(1 for p in nuevas.values() if p.get("vista")),
        "en_cines": sum(1 for p in nuevas.values() if p.get("en_cines")),
        "en_prime": sum(1 for p in nuevas.values() if p.get("prime")),
        "copia_digital": sum(1 for p in nuevas.values() if p.get("copia_digital")),
        "fuera": sum(1 for d in descartes if d[3] == "fuera"),
        "sin_plataformas": sum(1 for d in descartes if d[3] == "sin_plataformas"),
    }
    cambio = guardar_json(ARCHIVO, datos)
    escribir_descartadas(descartes)
    print(f"Resumen: {datos['resumen']} | {'guardado' if cambio else 'sin cambios'}")
    if avisos:
        print("AVISO: fallan 3 veces seguidas:", ", ".join(avisos))
        sys.exit(3)


if __name__ == "__main__":
    main()
