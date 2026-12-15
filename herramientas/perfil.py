"""datos/letterboxd.json -> datos/perfil.json (perfil de gusto de Joan)

- 'base': los patrones acordados con Joan (grupos de películas elegidos a mano).
  Las medias se recalculan siempre con sus notas reales.
- 'calculado': medias por director, género, país y actor, SOLO si hay 2 o más
  películas con nota (las series no cuentan).
- 'cambios': diferencias con la versión anterior, para enseñárselas a Joan.
"""
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from comun import guardar_json, leer_json  # noqa: E402

MIN_PELIS = 2
UMBRAL = 0.25  # diferencia con la media para contar como «por encima/debajo»

# Patrones acordados (edítalos aquí si Joan corrige algo)
BASE = [
    {"nombre": "Drama histórico/social con peso moral", "tipo": "gusta",
     "peliculas": ["schindlers-list", "american-history-x", "green-book", "la-bola-negra"]},
    {"nombre": "Thriller/misterio con giro o tensión psicológica", "tipo": "gusta",
     "peliculas": ["the-silence-of-the-lambs", "shutter-island", "inception", "memento",
                   "exam", "parasite-2019", "the-autopsy-of-jane-doe", "the-housemaid-2025"]},
    {"nombre": "Crimen/venganza estilizada", "tipo": "gusta",
     "peliculas": ["kill-bill-vol-1", "kill-bill-vol-2", "inglourious-basterds",
                   "the-silence-of-the-lambs"]},
    {"nombre": "Ciencia ficción espectáculo/mundos grandes", "tipo": "no_gusta",
     "nota": "Inception es la excepción: funciona como thriller.",
     "peliculas": ["dune-2021", "dune-part-two", "everything-everywhere-all-at-once",
                   "good-luck-have-fun-dont-die", "inception"]},
    {"nombre": "Terror", "tipo": "mixto",
     "nota": "Funciona el misterio claustrofóbico; no el susto plano ni la adaptación de videojuego.",
     "peliculas": ["the-autopsy-of-jane-doe", "silent-hill"]},
]
REGLAS = [
    "No hay género vetado, pero no recomendar solo películas románticas.",
    "Le gustan: thriller con giro, crimen y drama con fondo.",
    "Se fía por igual de FilmAffinity, Letterboxd e IMDb.",
    "Solo cuenta como patrón lo que se repite en 2+ películas con nota.",
]


def agrupar(pelis, campo):
    grupos = defaultdict(list)
    for slug, p in pelis.items():
        for valor in p.get(campo) or []:
            grupos[valor].append((slug, p["nota"]))
    return grupos


def tabla(grupos, media):
    filas = []
    for nombre, lista in grupos.items():
        if len(lista) < MIN_PELIS:
            continue
        m = sum(n for _, n in lista) / len(lista)
        filas.append({
            "nombre": nombre, "media": round(m, 2), "n": len(lista),
            "diferencia": round(m - media, 2),
            "sentido": "encima" if m - media >= UMBRAL else
                       "debajo" if media - m >= UMBRAL else "en la media",
            "peliculas": sorted(s for s, _ in lista),
        })
    return sorted(filas, key=lambda f: (-f["diferencia"], -f["n"]))


def main():
    lb = leer_json("letterboxd.json", None)
    if not lb or not lb.get("peliculas"):
        print("Sin datos de Letterboxd: no se toca el perfil")
        return
    con_nota = {s: p for s, p in lb["peliculas"].items()
                if p.get("vista") and p.get("nota") and not p.get("serie")}
    media = sum(p["nota"] for p in con_nota.values()) / len(con_nota)

    base = []
    for patron in BASE:
        notas = [(s, con_nota[s]["nota"]) for s in patron["peliculas"] if s in con_nota]
        b = {k: v for k, v in patron.items() if k != "peliculas"}
        b["peliculas"] = [s for s, _ in notas]
        b["n"] = len(notas)
        b["media"] = round(sum(n for _, n in notas) / len(notas), 2) if notas else None
        base.append(b)

    calculado = {
        "directores": tabla(agrupar(con_nota, "directores"), media),
        "generos": tabla(agrupar(con_nota, "generos"), media),
        "paises": tabla(agrupar(con_nota, "paises"), media),
        "actores": tabla(agrupar({s: {**p, "reparto": (p.get("reparto") or [])[:5]}
                                  for s, p in con_nota.items()}, "reparto"), media),
    }

    anterior = leer_json("perfil.json", {})
    cambios = []
    viejos = {(c, f["nombre"]): f for c, fs in anterior.get("calculado", {}).items() for f in fs}
    for cat, filas in calculado.items():
        for f in filas:
            v = viejos.pop((cat, f["nombre"]), None)
            if v is None:
                cambios.append(f"Nuevo patrón ({cat}): {f['nombre']} {f['media']} en {f['n']} películas")
            elif v["media"] != f["media"] or v["n"] != f["n"]:
                cambios.append(f"Cambia ({cat}): {f['nombre']} {v['media']}→{f['media']} "
                               f"({v['n']}→{f['n']} películas)")
    for (cat, nombre), v in viejos.items():
        cambios.append(f"Deja de ser patrón ({cat}): {nombre}")

    perfil = {
        "media": round(media, 2),
        "con_nota": len(con_nota),
        "reglas": REGLAS,
        "base": base,
        "calculado": calculado,
        "cambios": cambios if anterior else ["Primera versión del perfil."],
    }
    if anterior and not cambios:
        perfil["cambios"] = anterior.get("cambios", [])
    cambio = guardar_json("perfil.json", perfil)
    print(f"Perfil: media {perfil['media']} con {len(con_nota)} notas | "
          f"{'guardado' if cambio else 'sin cambios'}")
    for c in cambios:
        print("  ·", c)


if __name__ == "__main__":
    main()
