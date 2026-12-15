"""Festivales, premios y listas de la crítica -> datos/fuentes.json (semanal)

- Festivales (Cannes, Venecia, Berlín, San Sebastián): competición y palmarés,
  desde la API pública de Wikipedia. Año actual y anterior.
- Premios (Óscar y Goya): nominadas y ganadora a mejor película.
- Listas de la crítica (Sight and Sound, Cahiers…): listas públicas de Letterboxd.
Todo entra en la misma lista de seguimiento con su «peso»
(premio gordo > otros premios > listas/nominaciones > competición).
Si una fuente falla o viene vacía, se conserva lo que había de esa fuente.
"""
import html
import json
import os
import re
import sys
import urllib.parse
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from comun import RAIZ, descargar, guardar_json, leer_json  # noqa: E402
from letterboxd import leer_ficha  # noqa: E402

ARCHIVO = "fuentes.json"
WIKI = "https://en.wikipedia.org/w/api.php?"
UA_WIKI = "CinePersonal/1.0 (proyecto personal sin animo de lucro; python-urllib)"
MAX_FALLOS = 3
AHORA = datetime.now(timezone.utc)
avisos = []


# ---------------------------------------------------------------- utilidades
def normalizar(t):
    import unicodedata
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def ordinal(n):
    suf = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suf}"


def limpiar(t):
    t = re.sub(r"<ref[^>]*/>|<ref.*?</ref>", "", t, flags=re.S)
    t = re.sub(r"<small>.*?</small>", "", t, flags=re.S)
    t = re.sub(r"\{\{(?:lang|langx|transl)\|[^|}]*\|([^}]*)\}\}", r"\1", t, flags=re.I)
    t = re.sub(r"\{\{ill\|([^|}]*)[^}]*\}\}", r"\1", t, flags=re.I)
    t = re.sub(r"\{\{(?:hlist|flatlist)\|([^}]*)\}\}", lambda m: ", ".join(m.group(1).split("|")), t, flags=re.I)
    t = re.sub(r"\{\{[^{}]*\}\}", "", t)
    t = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", t)
    t = t.replace("'''", "").replace("''", "")
    t = re.sub(r"<[^>]+>", "", t)
    return re.sub(r"\s+", " ", html.unescape(t)).strip(" ,;‡*")


def cursivas(linea):
    linea = linea.replace("'''", "")
    return [limpiar(x) for x in re.findall(r"''(?!')(.+?)''", linea) if limpiar(x)]


def nombres(celda):
    """Directores de una celda: separa por comas, 'and', '&', <br>."""
    texto = limpiar(re.sub(r"<br\s*/?>", ", ", celda))
    return [x.strip() for x in re.split(r",| and | & ", texto) if x.strip()]


def wikitexto(pagina):
    url = WIKI + urllib.parse.urlencode({"action": "parse", "page": pagina, "prop": "wikitext",
                                        "format": "json", "formatversion": 2, "redirects": 1})
    # Wikipedia pide que los scripts se identifiquen como tales (no como navegador)
    d = json.loads(descargar(url, espera=3.0, ua=UA_WIKI))
    if "error" in d:
        return None  # la página no existe (aún)
    return d["parse"]["wikitext"]


def secciones(w):
    """[(nivel, titulo, inicio_contenido, fin)]"""
    cab = [(len(m.group(1)), limpiar(m.group(2)), m.start(), m.end())
           for m in re.finditer(r"^(={2,5})\s*(.+?)\s*\1\s*$", w, re.M)]
    salida = []
    for i, (nivel, titulo, ini, fin) in enumerate(cab):
        final = len(w)
        for n2, _, ini2, _ in cab[i + 1:]:
            if n2 <= nivel:
                final = ini2
                break
        salida.append((nivel, titulo, fin, final))
    return salida


def buscar_seccion(w, padres, hijas, excluir=("short", "out of", "jury", "juries")):
    """Primera subsección cuyo título contiene alguna de 'hijas' dentro de un padre."""
    secs = secciones(w)
    for nivel, titulo, ini, fin in secs:
        if nivel == 2 and any(p in titulo.lower() for p in padres):
            for n2, t2, i2, f2 in secs:
                if i2 > ini and f2 <= fin and n2 > 2 and any(h in t2.lower() for h in hijas) \
                        and not any(x in t2.lower() for x in excluir):
                    return w[i2:f2]
            return w[ini:fin]
    return None


# ---------------------------------------------------------------- Wikipedia
def competicion(w):
    texto = buscar_seccion(w, ("official selection", "official section", "sections"),
                           ("competition", "official selection", "venezia"))
    if not texto:
        return []
    tabla = texto[texto.find("{|"):]
    tabla = tabla[:tabla.find("\n|}")] if "\n|}" in tabla else tabla
    cabeceras = [limpiar(x).lower() for x in re.findall(r"^!(?:[^|\n]*\|)?([^\n]*)", tabla, re.M)]
    col_dir = next((i for i, c in enumerate(cabeceras) if "director" in c), 2)
    pelis = []
    for fila in re.split(r"\n\|-[^\n]*", tabla)[1:]:
        fila = fila.strip()
        if not fila.startswith("|"):
            continue
        celdas = [c for c in re.split(r"\n\||\|\|", "\n" + fila) if c.strip() or c == ""][1:]
        celdas = [re.sub(r"^\s*(?:colspan|rowspan|style|scope)[^|]*\|", lambda m: m.group(0) if "[[" in m.group(0) else "", c) for c in celdas]
        if not celdas:
            continue
        if re.search(r"colspan\s*=\s*\"?2", fila.split("\n")[0]):
            celdas.insert(1, "")
        titulo = (cursivas(celdas[0]) or [limpiar(celdas[0])])[0]
        if not titulo:
            continue
        original = limpiar(celdas[1]) if len(celdas) > 1 else ""
        directores = nombres(celdas[col_dir]) if len(celdas) > col_dir else []
        pelis.append({"titulo": titulo, "titulo_original": original or titulo, "directores": directores})
    return pelis


def palmares(w, premio_gordo):
    texto = buscar_seccion(w, ("official awards", "awards"),
                           ("main competition", "in competition", "competition", "official selection"),
                           excluir=("short", "other", "honorary", "non-official"))
    if not texto:
        return []
    premios, premio_actual = [], ""
    for linea in texto.split("\n"):
        if not linea.startswith("*"):
            continue
        cuerpo = linea.lstrip("*").strip()
        if not linea.startswith("**"):
            premio_actual = limpiar(cuerpo.split(":")[0]) if ":" in cuerpo else premio_actual
        for titulo in cursivas(cuerpo.split(":", 1)[1] if ":" in cuerpo and not linea.startswith("**") else cuerpo):
            premios.append({"premio": premio_actual, "titulo": titulo,
                            "gordo": premio_gordo.lower() in premio_actual.lower()})
    return premios


def mejor_pelicula(w, categoria):
    i = w.find(f"|{categoria}]]}}}}")
    if i < 0:
        return []
    texto = w[i:]
    fin = re.search(r"\{\{Award category|\n\|\}|\n\|\s", texto[10:])
    texto = texto[: fin.start() + 10] if fin else texto
    salida = []
    for linea in texto.split("\n"):
        if not linea.startswith("*"):
            continue
        titulos = cursivas(linea)
        if titulos:
            gana = not linea.startswith("**")
            salida.append({"titulo": titulos[0], "ganadora": gana})
    return salida


# ---------------------------------------------------------------- Letterboxd
def lista_letterboxd(url, maximo):
    pelis, pagina = [], 1
    while len(pelis) < maximo and pagina <= 10:
        h = descargar(url + (f"page/{pagina}/" if pagina > 1 else ""))
        items = re.findall(r'data-item-name="([^"]*)"[^>]*?data-item-slug="([^"]+)"|'
                           r'data-item-slug="([^"]+)"[^>]*?data-item-name="([^"]*)"', h)
        if not items:
            break
        for a, b, c, d in items:
            nombre, slug = (a, b) if b else (d, c)
            if any(p["slug"] == slug for p in pelis):
                continue
            m = re.match(r"(.*) \((\d{4})\)$", html.unescape(nombre))
            pelis.append({"slug": slug, "titulo": m.group(1) if m else html.unescape(nombre),
                          "anio": int(m.group(2)) if m else None, "puesto": len(pelis) + 1})
        if f"/page/{pagina + 1}/" not in h:
            break
        pagina += 1
    return pelis[:maximo]


# ---------------------------------------------------------------- principal
def fallo(datos, clave, e):
    err = datos.setdefault("errores", {}).setdefault(clave, {"veces": 0})
    err["veces"] += 1
    err["ultimo"] = str(e)[:200]
    print(f"  ! {clave}: {err['ultimo']} (fallo {err['veces']})")
    if err["veces"] >= MAX_FALLOS and not err.get("avisado"):
        err["avisado"] = True
        avisos.append(clave)


def main():
    cfg = json.load(open(os.path.join(RAIZ, "herramientas", "fuentes_config.json"), encoding="utf-8"))
    pesos = cfg["pesos"]
    datos = leer_json(ARCHIVO, {"festivales": {}, "premios": {}, "listas": {}, "fichas": {}})
    anios = [AHORA.year, AHORA.year - 1]

    for f in cfg["festivales"]:
        for anio in anios:
            clave = f"{f['nombre']} {anio}"
            pagina = f["pagina"].format(anio=anio, ordinal=ordinal(anio - f.get("base", 0)))
            try:
                w = wikitexto(pagina)
                if w is None:
                    continue
                comp, palm = competicion(w), palmares(w, f["premio_gordo"])
                if not comp:
                    raise ValueError("no se encuentra la competición")
            except Exception as e:
                fallo(datos, f"festival:{clave}", e)
                continue
            datos.get("errores", {}).pop(f"festival:{clave}", None)
            datos["festivales"][clave] = {"festival": f["nombre"], "anio": anio, "pagina": pagina,
                                          "competicion": comp, "premios": palm}
            print(f"- {clave}: {len(comp)} en competición, {len(palm)} premios")

    for p in cfg["premios"]:
        for anio in anios:
            clave = f"{p['nombre']} {anio}"
            pagina = p["pagina"].format(anio=anio, ordinal=ordinal(anio - p.get("base", 0)))
            try:
                w = wikitexto(pagina)
                if w is None:
                    continue
                pelis = mejor_pelicula(w, p["categoria"])
                if not pelis:
                    continue  # ceremonia aún sin nominadas
            except Exception as e:
                fallo(datos, f"premio:{clave}", e)
                continue
            datos.get("errores", {}).pop(f"premio:{clave}", None)
            datos["premios"][clave] = {"premio": p["nombre"], "anio": anio, "pagina": pagina,
                                       "categoria": p["categoria"], "peliculas": pelis}
            print(f"- {clave}: {len(pelis)} nominadas")

    for lista in cfg["listas"]:
        try:
            pelis = lista_letterboxd(lista["url"], lista.get("max", 50))
            if not pelis:
                raise ValueError("lista vacía")
        except Exception as e:
            fallo(datos, f"lista:{lista['nombre']}", e)
            continue
        datos.get("errores", {}).pop(f"lista:{lista['nombre']}", None)
        datos["listas"][lista["nombre"]] = {"url": lista["url"], "peliculas": pelis}
        print(f"- {lista['nombre']}: {len(pelis)} películas")

    # fichas de Letterboxd de las películas de listas (id de TMDB y director), una sola vez
    for lista in datos["listas"].values():
        for p in lista["peliculas"]:
            if p["slug"] in datos["fichas"]:
                continue
            try:
                f = leer_ficha(p["slug"])
                datos["fichas"][p["slug"]] = {k: f.get(k) for k in ("tmdb", "imdb", "directores", "serie")}
            except Exception as e:
                print(f"  ! ficha {p['slug']}: {e}")
                break  # Letterboxd lento o bloqueando: se sigue la semana que viene

    # bloque de seguimiento
    seg = {}

    def anadir(clave, base, origen):
        s = seg.setdefault(clave, {**base, "origenes": []})
        for k, v in base.items():  # completa lo que falte (p. ej. el id de TMDB de una lista)
            if v and not s.get(k):
                s[k] = v
        s["origenes"].append(origen)

    for clave_f, fest in datos["festivales"].items():
        ganadoras = {normalizar(p["titulo"]): p for p in fest["premios"]}
        for p in fest["competicion"]:
            premio = ganadoras.get(normalizar(p["titulo"]))
            if premio:
                origen = {"tipo": "festival", "fuente": clave_f, "detalle": premio["premio"],
                          "peso": pesos["premio_gordo"] if premio["gordo"] else pesos["premio"]}
            else:
                origen = {"tipo": "festival", "fuente": clave_f, "detalle": "Competición oficial",
                          "peso": pesos["competicion"]}
            anadir(f"{normalizar(p['titulo'])}-{fest['anio']}",
                   {"titulo_letterboxd": p["titulo"], "titulos_alt": [p["titulo_original"]],
                    "anio": fest["anio"], "directores": p["directores"]}, origen)
    for clave_p, prem in datos["premios"].items():
        for p in prem["peliculas"]:
            anio = prem["anio"] - 1  # la ceremonia premia películas del año anterior
            detalle = f"{'Ganadora' if p['ganadora'] else 'Nominada'}: mejor película"
            anadir(f"{normalizar(p['titulo'])}-{anio}",
                   {"titulo_letterboxd": p["titulo"], "titulos_alt": [], "anio": anio, "directores": []},
                   {"tipo": "premio", "fuente": clave_p, "detalle": detalle,
                    "peso": pesos["premio_gordo"] if p["ganadora"] else pesos["nominacion"]})
    for nombre, lista in datos["listas"].items():
        for p in lista["peliculas"]:
            ficha = datos["fichas"].get(p["slug"], {})
            if ficha.get("serie"):
                continue
            anadir(p["slug"], {"titulo_letterboxd": p["titulo"], "titulos_alt": [], "anio": p["anio"],
                               "directores": ficha.get("directores") or [], "tmdb": ficha.get("tmdb"),
                               "imdb": ficha.get("imdb"), "letterboxd": p["slug"]},
                   {"tipo": "lista", "fuente": nombre, "detalle": f"Puesto {p['puesto']}",
                    "peso": pesos["lista"]})
    datos["seguimiento"] = seg
    datos["resumen"] = {"festivales": len(datos["festivales"]), "premios": len(datos["premios"]),
                        "listas": len(datos["listas"]), "peliculas": len(seg)}
    cambio = guardar_json(ARCHIVO, datos)
    print(f"Resumen: {datos['resumen']} | {'guardado' if cambio else 'sin cambios'}")
    if avisos:
        print("AVISO: fallan 3 veces:", ", ".join(avisos))
        sys.exit(3)


if __name__ == "__main__":
    main()
