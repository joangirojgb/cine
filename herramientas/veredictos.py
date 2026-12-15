"""Veredictos diarios -> datos/veredictos.json

Cada día coge las ~25 películas más prioritarias sin veredicto (premios, festivales,
crítico y estrenos primero; lo antiguo de la watchlist después), junta TODO lo que
se sabe de cada una (notas con votos, premios, SensaCine y las señales de encaje con
el perfil de Joan) y pide el veredicto a Gemini (gratis, de 5 en 5 para ahorrar
cupo). Nada se guarda sin pasar por fusionar.py, que rechaza lo que no cuadre.

Notas: IMDb (datasets públicos gratuitos, con nº de votos) es la principal; si
falta, la media de Letterboxd y, si no, TMDB.

Un veredicto nunca es definitivo: si cambian los datos que lo sostienen (nota,
premios, SensaCine o los estados que permiten las reglas) se revisa.

Uso:  python herramientas/veredictos.py            (lo normal, en el workflow)
      python herramientas/veredictos.py --solo ID[,ID…]  (rehacer solo esas películas)
      python herramientas/veredictos.py --prueba   (sin Gemini: enseña qué haría)
"""
import gzip
import io
import json
import os
import re
import sys
import tempfile
import urllib.request
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from comun import UA, guardar_json, leer_json  # noqa: E402
from critico import CupoAgotado, Gemini, normalizar  # noqa: E402
import fusionar  # noqa: E402

POR_DIA = 25
POR_PETICION = 5
IMDB = "https://datasets.imdbws.com/title.ratings.tsv.gz"
GENEROS = {"Drama": "Drama", "Crimen": "Crime", "Suspense": "Thriller", "Misterio": "Mystery",
           "Terror": "Horror", "Acción": "Action", "Comedia": "Comedy", "Aventura": "Adventure",
           "Ciencia ficción": "Science Fiction", "Bélica": "War", "Historia": "History",
           "Romance": "Romance", "Fantasía": "Fantasy", "Animación": "Animation",
           "Música": "Music", "Documental": "Documentary", "Western": "Western"}
PAISES = {"US": "USA", "GB": "UK", "DE": "Germany", "FR": "France", "ES": "Spain",
          "IT": "Italy", "JP": "Japan", "KR": "South Korea", "CA": "Canada", "BE": "Belgium"}
# para escribir: el perfil guarda los nombres en inglés
EN_ES = {**{v: k for k, v in GENEROS.items()},
         "USA": "Estados Unidos", "UK": "Reino Unido", "Germany": "Alemania", "France": "Francia",
         "Spain": "España", "Italy": "Italia", "Japan": "Japón", "South Korea": "Corea del Sur",
         "Canada": "Canadá", "Belgium": "Bélgica"}


def num(v):
    return f"{v:.2f}".rstrip("0").rstrip(".").replace(".", ",") if isinstance(v, float) else str(v)


def numeros(x):
    """Todos los números de los datos (valores numéricos y los que van dentro de textos)."""
    if isinstance(x, bool) or x is None:
        return []
    if isinstance(x, (int, float)):
        return [float(x)]
    if isinstance(x, str):
        return fusionar.numeros_del(x)
    if isinstance(x, dict):
        return [n for v in x.values() for n in numeros(v)]
    return [n for v in x for n in numeros(v)]


# ---------------------------------------------------------------- notas
def notas_imdb(ids):
    """{tt: (nota, votos)} solo de las que hacen falta (archivo público, ~9 MB)."""
    req = urllib.request.Request(IMDB, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=120) as r:
        crudo = r.read()
    res = {}
    with gzip.open(io.BytesIO(crudo), "rt", encoding="utf-8") as f:
        next(f)
        for linea in f:
            tt, nota, votos = linea.rstrip("\n").split("\t")
            if tt in ids:
                res[tt] = (float(nota), int(votos))
    return res


def nota_principal(p, imdb, lb):
    if p.get("imdb") in imdb:
        n, v = imdb[p["imdb"]]
        return {"fuente": "IMDb", "valor": n, "votos": v, "escala": 10}
    if lb and lb.get("media_letterboxd"):
        return {"fuente": "Letterboxd", "valor": round(lb["media_letterboxd"] * 2, 1),
                "votos": lb.get("votos_letterboxd") or 0, "escala": 10,
                "original": f"{num(lb['media_letterboxd'])}/5"}
    if p.get("nota_tmdb"):
        return {"fuente": "TMDB", "valor": round(p["nota_tmdb"], 1), "votos": p.get("votos_tmdb") or 0, "escala": 10}
    return {"fuente": None, "valor": None, "votos": 0}


# ---------------------------------------------------------------- encaje
def senales_base(perfil):
    s = {}
    for i, b in enumerate(perfil.get("base", []), 1):
        texto = (f"Patrón «{b['nombre']}»: Joan da {num(b['media'])} de media en {b['n']} películas"
                 + (f" ({b['nota']})" if b.get("nota") else ""))
        s[f"b{i}"] = {"texto": texto, "n": b["n"], "diferencia": round(b["media"] - perfil["media"], 2),
                      "peliculas": b["peliculas"]}
    return s


def senales_pelicula(p, perfil):
    """Coincidencias con director, reparto, género y país que Joan ya ha puntuado (2+ películas)."""
    calc, s = perfil.get("calculado", {}), {}
    candidatos = [
        ("d", "Director", calc.get("directores", []), p.get("directores") or []),
        ("a", "Actor/actriz", calc.get("actores", []), (p.get("reparto") or [])[:8]),
        ("g", "Género", calc.get("generos", []), [GENEROS.get(g, g) for g in p.get("generos") or []]),
        ("p", "País", calc.get("paises", []), [PAISES.get(c, c) for c in p.get("paises") or []]),
    ]
    for pref, etiqueta, tabla, valores in candidatos:
        for i, t in enumerate(tabla):
            if t["nombre"] in valores and t.get("sentido") != "en la media":
                s[f"{pref}{i}"] = {
                    "texto": (f"{etiqueta} {EN_ES.get(t['nombre'], t['nombre'])}: Joan da {num(t['media'])} de media en "
                              f"{t['n']} películas ({'+' if t['diferencia'] > 0 else ''}{num(t['diferencia'])} "
                              f"sobre su media {num(perfil['media'])})"),
                    "n": t["n"], "diferencia": t["diferencia"], "peliculas": t["peliculas"]}
    return s


# ---------------------------------------------------------------- contexto
def opiniones_critico(p, critico):
    res = []
    for o in p.get("origenes", []):
        if o["tipo"] != "critico":
            continue
        for c in critico.get("videos", {}).get(o["video"], {}).get("peliculas", []):
            if f"{normalizar(c['titulo_original'])}-{c['anio'] or 'x'}" in p.get("claves", []):
                res.append({"tono": c["tono"], "principal": c["principal"],
                            "opinion": c["opinion"], "cita": c["cita"], "fecha": o["fecha"]})
    return res


def contexto(pid, p, imdb, lbx, perfil, critico, base):
    lb = lbx.get(p.get("letterboxd") or "", {})
    nota = nota_principal(p, imdb, lb)
    otras = {}
    if p.get("imdb") in imdb:
        otras["IMDb"] = f"{num(imdb[p['imdb']][0])}/10 ({imdb[p['imdb']][1]} votos)"
    if lb.get("media_letterboxd"):
        otras["Letterboxd"] = f"{num(lb['media_letterboxd'])}/5 ({lb.get('votos_letterboxd') or 0} votos)"
    if p.get("nota_tmdb"):
        otras["TMDB"] = f"{num(p['nota_tmdb'])}/10 ({p.get('votos_tmdb') or 0} votos)"
    origenes = [f"{o['fuente']}: {o['detalle']}" for o in p["origenes"] if o["tipo"] in ("premio", "festival", "lista")]
    gordo = any(o["tipo"] in ("premio", "festival") and o.get("peso", 0) >= 5 for o in p["origenes"])
    sensa = opiniones_critico(p, critico)
    defensa = (any(s["tono"] == "entusiasta" or (s["tono"] == "positivo" and s["principal"]) for s in sensa)
               or any(o.get("peso", 0) >= 4 for o in p["origenes"] if o["tipo"] in ("premio", "festival"))
               or any(o["tipo"] == "lista" for o in p["origenes"]))
    senales = {**senales_pelicula(p, perfil), **base}
    ctx = {
        "id": pid,
        "titulo": p.get("titulo") or p["titulo_letterboxd"],
        "titulo_original": p.get("titulo_original"),
        "anio": p.get("anio_tmdb") or p.get("anio"),
        "directores": p.get("directores") or [],
        "reparto": (p.get("reparto") or [])[:6],
        "generos": p.get("generos") or [],
        "paises": p.get("paises") or [],
        "duracion": p.get("duracion"),
        "sinopsis": (p.get("sinopsis") or p.get("sinopsis_jw") or "")[:350],
        "estreno_es": p.get("estreno_es") or {},
        "nota": nota,
        "notas": otras,
        "premios_festivales_listas": origenes,
        "premio_gordo": gordo,
        "sensacine": sensa,
        "defensa_critica": defensa,
        "en_watchlist": any(o["tipo"] == "watchlist" for o in p["origenes"]),
        "senales": senales,
    }
    ctx["permitidos"], ctx["regla"] = fusionar.reglas(ctx)
    # números que se pueden citar: todos los que aparecen en los datos
    ctx["numeros"] = sorted(set(numeros(ctx["nota"]) + numeros(
        {k: v for k, v in ctx.items() if k not in ("id", "nota")})))
    ctx["firma"] = "|".join([
        ",".join(ctx["permitidos"]), str(round((nota["valor"] or 0) * 2) / 2),
        str(len(sensa)), str(len(origenes)), str(gordo)])
    return ctx


def prioridad(p):
    """Watchlist manual primero; luego premios/festivales/crítico/estrenos; lo antiguo de la watchlist al final."""
    hoy = date.today()
    pt = 10 * p.get("peso", 1)
    cines = (p.get("estreno_es") or {}).get("cines")
    reciente = p.get("en_cines") or p.get("proximamente_cines")
    if cines:
        try:
            d = date.fromisoformat(cines[:10])
            reciente = reciente or hoy - timedelta(days=150) <= d <= hoy + timedelta(days=60)
        except ValueError:
            pass
    pt += 15 if reciente else 0
    pt += 8 if any(o["tipo"] == "critico" for o in p["origenes"]) else 0
    pt += min(4, max(0, ((p.get("anio_tmdb") or p.get("anio") or 1990) - 1990) / 9))
    # las de la watchlist manual van las primeras de la cola
    pt += 1000 if any(o.get("fuente") == "manual" for o in p["origenes"]) else 0
    return pt


# ---------------------------------------------------------------- Gemini
PROMPT = """Eres el crítico de cine personal de Joan (España). Da un veredicto para cada película.

Gusto de Joan: thriller con giro, crimen y drama con fondo; no hay género vetado, pero no le
recomiendes solo películas románticas. Se fía por igual de FilmAffinity, Letterboxd e IMDb.
Su nota media es {media}/5.

Cada película trae sus datos: notas (nota principal con nº de votos), premios/festivales/listas,
lo que dijo SensaCine, «permitidos» (los ÚNICOS estados que puedes elegir, ya calculados con
las reglas) y «gustos_de_joan» (coincidencias con lo que Joan ya ha puntuado, con id y en
cuántas películas se apoyan).

Para cada película devuelve:
- id: el mismo id.
- estado: uno de «permitidos». Mezcla consenso, SensaCine y el encaje con Joan.
- nota: el valor exacto de nota.valor (o null si es null).
- resumen: 2 o 3 frases en español, cada una con un hecho concreto sacado de los datos (nota y
  votos, premio, festival, director, lo que dijo SensaCine, de qué trata). Prohibido: decir dónde
  verla (cines, plataformas), comparar con otras películas del lote, frases de relleno o de
  trabajo («según los datos», «veredicto», «no hay información»). No inventes ni redondees cifras
  que no estén en los datos. Nombres de premios en español (Oso de Oro, León de Oro, Palma de Oro…).
- encaje: 1 frase (máximo 300 caracteres), en segunda persona («te…»), de por qué encaja o no con Joan, diciendo en
  cuántas películas suyas se apoya (usa esos números tal cual; si citas varios gustos, da el
  número de cada uno, nunca los sumes). Un gusto con diferencia negativa NO es un apoyo a
  favor: si lo citas, preséntalo como contra («aunque…»). Si nada aplica, dilo sin inventar.
- apoyos: ids de TODOS los gustos que cita el encaje, a favor y en contra (y ninguno más; los
  patrones «b…» solo si la película encaja claramente en ese patrón).
Escribe como un crítico: nunca uses las palabras «señal», «apoyos», «permitidos», «veredicto»
ni hables de «los datos».

Películas:
{peliculas}"""

ESQUEMA = {
    "type": "OBJECT",
    "properties": {"veredictos": {"type": "ARRAY", "items": {
        "type": "OBJECT",
        "properties": {
            "id": {"type": "STRING"},
            "estado": {"type": "STRING", "enum": fusionar.ESTADOS},
            "nota": {"type": "NUMBER", "nullable": True},
            "resumen": {"type": "STRING"},
            "encaje": {"type": "STRING"},
            "apoyos": {"type": "ARRAY", "items": {"type": "STRING"}},
        },
        "required": ["id", "estado", "nota", "resumen", "encaje", "apoyos"],
    }}},
    "required": ["veredictos"],
}


def para_gemini(ctx):
    quitar = ("numeros", "firma", "defensa_critica", "titulo_original")
    c = {k: v for k, v in ctx.items() if k not in quitar and v not in (None, "", [], {})}
    del c["senales"]
    c["gustos_de_joan"] = {k: v["texto"] for k, v in ctx["senales"].items() if not k.startswith("b")}
    return c


def pedir(gem, lote, perfil, base):
    pelis = json.dumps([para_gemini(c) for c in lote], ensure_ascii=False, indent=0)
    patrones = "\n".join(f"- {k}: {v['texto']}" for k, v in base.items())
    texto = PROMPT.format(media=num(perfil["media"]), peliculas=pelis)
    texto += f"\n\nGustos de Joan comunes a todas (patrones):\n{patrones}"
    cuerpo = {"contents": [{"parts": [{"text": texto}]}],
              "generationConfig": {"temperature": 0.3, "responseMimeType": "application/json",
                                   "responseSchema": ESQUEMA}}
    res, modelo = gem.generar(cuerpo)
    out = res.get("veredictos") or []
    for r in out:
        r["_modelo"] = modelo
    return out, modelo


# ---------------------------------------------------------------- main
def pendientes(seg, datos):
    """Películas que se siguen, sin ver y aún sin veredicto (para --solo, que no mira el resto)."""
    return sum(1 for pid, p in seg.items() if not p.get("vista") and pid not in datos["peliculas"])


def main():
    args = sys.argv[1:]
    prueba = "--prueba" in args
    solo = args[args.index("--solo") + 1].split(",") if "--solo" in args else None

    seg = leer_json("seguimiento.json", {"peliculas": {}})["peliculas"]
    lbx = leer_json("letterboxd.json", {"peliculas": {}})["peliculas"]
    perfil = leer_json("perfil.json", {})
    critico = leer_json("critico.json", {"videos": {}})
    datos = leer_json(fusionar.ARCHIVO, {"peliculas": {}, "rechazados": {}})
    base = senales_base(perfil)

    activas = {pid: p for pid, p in seg.items() if not p.get("vista")}
    if solo:
        faltan = [i for i in solo if i not in seg]
        if faltan:
            sys.exit(f"No existen en seguimiento.json: {', '.join(faltan)}")
        activas = {i: seg[i] for i in solo}
    try:
        imdb = notas_imdb({p["imdb"] for p in activas.values() if p.get("imdb")})
        print(f"- Notas de IMDb: {len(imdb)} de {len(activas)}")
    except Exception as e:  # sin IMDb se sigue con Letterboxd/TMDB
        imdb = {}
        print(f"  IMDb no disponible hoy ({e}); se usan Letterboxd/TMDB")

    ctxs = {pid: contexto(pid, p, imdb, lbx, perfil, critico, base) for pid, p in activas.items()}
    nuevas, revisar = [], []
    for pid, ctx in ctxs.items():
        v = datos["peliculas"].get(pid)
        r = datos.get("rechazados", {}).get(pid, {})
        if r.get("veces", 0) >= fusionar.MAX_RECHAZOS and not solo:
            continue  # rechazada 3 veces: espera a que alguien la mire
        if solo or not v or v["estado"] not in ctx["permitidos"]:
            nuevas.append(pid)
        elif v.get("firma") != ctx["firma"]:
            revisar.append(pid)
    orden = sorted(nuevas, key=lambda i: -prioridad(seg[i])) + \
        sorted(revisar, key=lambda i: -prioridad(seg[i]))
    hoy = orden[:POR_DIA]
    print(f"- Sin veredicto o inválidas: {len(nuevas)} | a revisar: {len(revisar)} | hoy: {len(hoy)}")

    if prueba:
        for pid in hoy:
            c = ctxs[pid]
            print(f"  {prioridad(seg[pid]):5.1f}  {c['titulo'][:40]:40} {c['anio']}  "
                  f"nota {c['nota']['valor']} ({c['nota']['votos']})  → {'/'.join(c['permitidos'])}")
        return

    gem = Gemini(os.environ.get("GEMINI_API_KEY"))
    if not gem.clave:
        print("AVISO: sin GEMINI_API_KEY; no se piden veredictos")
        hoy = []
    else:
        gem.cargar_modelos()
    contextos, respuestas = {}, []
    for i in range(0, len(hoy), POR_PETICION):
        lote = [ctxs[pid] for pid in hoy[i:i + POR_PETICION]]
        try:
            out, modelo = pedir(gem, lote, perfil, base)
        except CupoAgotado as e:
            print(f"  {e}: se sigue otro día")
            break
        except Exception as e:  # este lote se reintenta mañana; los demás siguen
            print(f"  ! lote {i // POR_PETICION + 1}: {str(e)[:150]}")
            continue
        print(f"  lote {i // POR_PETICION + 1}: {len(out)} veredictos ({modelo})")
        contextos.update({c["id"]: c for c in lote})
        respuestas += out

    # crudo -> fusionar (valida y solo entonces guarda)
    crudo = os.path.join(tempfile.gettempdir(), "veredictos_crudo.json")
    with open(crudo, "w", encoding="utf-8") as f:
        json.dump({"contextos": contextos, "respuestas": respuestas}, f, ensure_ascii=False)
    ok, mal, avisos = fusionar.fusionar(datos, contextos, respuestas)
    for pid, motivo in mal:
        print(f"  ✗ {contextos[pid]['titulo']}: {motivo}")
    # fuera las que ya no se siguen
    datos["peliculas"] = {k: v for k, v in datos["peliculas"].items() if k in seg}
    datos["rechazados"] = {k: v for k, v in datos.get("rechazados", {}).items() if k in seg}
    datos["reglas"] = {"nota_alta": fusionar.NOTA_ALTA, "nota_baja": fusionar.NOTA_BAJA,
                       "pocos_votos": fusionar.POCOS_VOTOS, "nota_principal": "IMDb > Letterboxd > TMDB"}
    datos["resumen"] = {**fusionar.resumen(datos),
                        "pendientes": pendientes(seg, datos) if solo else max(0, len(nuevas) - len(ok)),
                       "a_revisar": datos.get("resumen", {}).get("a_revisar", 0) if solo else len(revisar)}
    cambio = guardar_json(fusionar.ARCHIVO, datos)
    print(f"Aceptados {len(ok)}, rechazados {len(mal)} | {datos['resumen']} | "
          f"{'guardado' if cambio else 'sin cambios'}")
    if avisos:
        print("AVISO: rechazadas 3 veces:", ", ".join(avisos))
        sys.exit(3)


if __name__ == "__main__":
    main()
