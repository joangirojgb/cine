"""Fusionar: valida los veredictos que devuelve Gemini ANTES de guardarlos.

Uso normal: lo llama veredictos.py. También se puede usar a mano con un archivo
de respuestas crudas:  python herramientas/fusionar.py crudo.json

El archivo crudo tiene {"contextos": {id: contexto}, "respuestas": [veredicto, ...]}.
Lo que no cuadra se rechaza (con su motivo) y se reintenta otro día; nunca se guarda.

Reglas de estado (las del encargo, calculadas aquí con los datos, no con Gemini):
- Pocos votos (< 1000) o sin nota      -> En observación (salvo premio gordo).
- Nota baja (< 6,0) con muchos votos   -> Pasa; si la crítica la defiende mucho,
                                          puede ser Probable (nunca Imprescindible).
- Imprescindible pide nota alta (>= 7,5) o un premio gordo.
"""
import json
import os
import re
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from comun import guardar_json, leer_json  # noqa: E402

ARCHIVO = "veredictos.json"
ESTADOS = ["Imprescindible", "Probable", "En observación", "Pasa"]
NOTA_ALTA, NOTA_BAJA, POCOS_VOTOS = 7.5, 6.0, 1000
MAX_RECHAZOS = 3

# Frases de trabajo, dónde verla y comparaciones con el lote: prohibidas en el texto
PROHIBIDAS = [
    "según los datos", "datos proporcionados", "datos disponibles", "json",
    "estado permitido", "estados permitidos", "veredicto", "señal", "apoyos", "permitidos", "perfil de gusto",
    "no se dispone", "no hay información", "no hay datos", "como modelo", "como ia",
    "en este caso", "cabe destacar", "es importante",
    "prime video", "stremio", "netflix", "filmin", "movistar", "disney+", "hbo",
    "en cines", "en salas", "cartelera", "plataforma", "alquil", "streaming",
    "dónde verla", "disponible en", "se puede ver",
    "del lote", "otras películas de", "que las demás", "que el resto",
]


def reglas(ctx):
    """Estados permitidos y el motivo, según la nota principal, votos, premios y crítica."""
    nota = ctx.get("nota") or {}
    valor, votos = nota.get("valor"), nota.get("votos") or 0
    gordo = bool(ctx.get("premio_gordo"))
    defensa = bool(ctx.get("defensa_critica"))
    if valor is None or votos < POCOS_VOTOS:
        if gordo:
            return ESTADOS[:3], "pocos votos, pero con premio gordo"
        return ["En observación"], "sin nota o con pocos votos"
    if valor < NOTA_BAJA:
        if defensa:
            return ["Probable", "Pasa"], "nota baja, pero la crítica la defiende"
        return ["Pasa"], "nota baja con muchos votos"
    if valor >= NOTA_ALTA or gordo:
        return list(ESTADOS), "nota alta" if valor >= NOTA_ALTA else "premio gordo"
    return ESTADOS[1:], "nota media (Imprescindible pide nota alta o premio gordo)"
CONTRASTE = r"\b(aunque|pero|sin embargo|no obstante|si bien|en cambio|mientras|frente a|choca|menos)\b"


# ---------------------------------------------------------------- comprobaciones
def frases(texto):
    partes = re.split(r"(?<=[.!?…])\s+", texto.strip())
    return [p for p in partes if p.strip()]


def numeros_del(texto):
    """Números que aparecen en un texto (admite 7,8 / 7.8 / 120.000 / 1,2 millones)."""
    nums = []
    for m in re.finditer(r"(\d+(?:[.,]\d+)*)(\s*(?:mil(?:lones)?|millón)\b)?", texto):
        crudo, mult = m.group(1), (m.group(2) or "").strip()
        if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", crudo):     # 120.000
            v = float(crudo.replace(".", ""))
        else:
            v = float(crudo.replace(",", "."))
        if mult.startswith("mill"):
            v *= 1_000_000
        elif mult == "mil":
            v *= 1000
        nums.append(v)
    return nums


def numeros_cuadran(texto, conocidos):
    """Cada número del texto debe estar en los datos (los grandes, con ±10 %)."""
    for v in numeros_del(texto):
        if v >= 1000:
            if not any(c >= 1000 and abs(c - v) <= 0.1 * c for c in conocidos):
                return f"el número {v:g} no está en los datos"
        elif not any(abs(c - v) < 0.051 for c in conocidos):
            return f"el número {v:g} no está en los datos"
    return None


def palabras(texto):
    return {w for w in re.findall(r"[a-záéíóúñü]{5,}", texto.lower())}


def tiene_hecho(frase, del_contexto):
    """Un hecho concreto: un número, una cita, un nombre propio o algo sacado de los datos
    (argumento, opinión de SensaCine, premio…: 2+ palabras que estén en los datos)."""
    if re.search(r"\d", frase) or re.search(r"[«\"“]", frase):
        return True
    if any(re.match(r"[A-ZÁÉÍÓÚÑ][\wáéíóúñ'-]+", p) for p in frase.split()[1:]):
        return True
    return len(palabras(frase) & del_contexto) >= 2


def prohibida(texto):
    t = texto.lower()
    return next((p for p in PROHIBIDAS if p in t), None)


def validar(r, ctx):
    """Devuelve (veredicto_limpio, None) o (None, motivo)."""
    estado = (r.get("estado") or "").strip()
    if estado not in ESTADOS:
        return None, f"estado no válido: {estado!r}"
    permitidos, motivo_regla = reglas(ctx)
    if estado not in permitidos:
        return None, f"{estado} no cumple las reglas ({motivo_regla}: {', '.join(permitidos)})"

    nota = (ctx.get("nota") or {}).get("valor")
    dada = r.get("nota")
    if nota is None:
        if dada not in (None, 0):
            return None, f"cita la nota {dada} y la película no tiene nota"
    elif not isinstance(dada, (int, float)) or abs(dada - nota) > 0.051:
        return None, f"la nota {dada} no cuadra con la del JSON ({nota})"

    conocidos = ctx.get("numeros") or []
    resumen = re.sub(r"\s+", " ", (r.get("resumen") or "")).strip()
    fs = frases(resumen)
    if not 2 <= len(fs) <= 3:
        return None, f"el resumen tiene {len(fs)} frases (deben ser 2-3)"
    if len(resumen) > 600:
        return None, "resumen demasiado largo"
    del_contexto = palabras(json.dumps(
        {k: ctx.get(k) for k in ("sinopsis", "sensacine", "premios_festivales_listas",
                                  "directores", "reparto", "generos")}, ensure_ascii=False))
    for f in fs:
        if not tiene_hecho(f, del_contexto):
            return None, f"frase sin hecho concreto: «{f[:60]}»"
    mal = prohibida(resumen)
    if mal:
        return None, f"el resumen dice «{mal}»"
    mal = numeros_cuadran(resumen, conocidos)
    if mal:
        return None, f"resumen: {mal}"

    encaje = re.sub(r"\s+", " ", (r.get("encaje") or "")).strip()
    if not encaje or len(frases(encaje)) > 2 or len(encaje) > 350:
        return None, f"encaje vacío o demasiado largo ({len(frases(encaje))} frases, {len(encaje)} caracteres)"
    mal = prohibida(encaje) or numeros_cuadran(encaje, conocidos)
    if mal:
        return None, f"encaje: {mal}"
    senales = ctx.get("senales") or {}
    usadas = [s for s in (r.get("apoyos") or r.get("senales") or []) if s]
    raras = [s for s in usadas if s not in senales]
    if raras:
        return None, f"señales de encaje inventadas: {raras}"
    apoyo = sorted({p for s in usadas for p in senales[s]["peliculas"]})
    # cuántas películas apoyan el encaje: cada número entero que diga debe ser un recuento real
    cuentas = {senales[s]["n"] for s in usadas} | {len(apoyo)}
    for n in re.findall(r"\d+", re.sub(r"\d+[.,]\d+", "", encaje)):
        if int(n) not in cuentas:
            return None, f"el encaje dice {n} películas y sus gustos citados son {sorted(cuentas)}"
    # si cita gustos a favor y en contra, el texto debe contrastarlos (no vender un «en contra» como apoyo)
    difs = [senales[s]["diferencia"] for s in usadas]
    if any(x > 0.1 for x in difs) and any(x < -0.1 for x in difs) and not re.search(CONTRASTE, encaje.lower()):
        return None, "cita como apoyo un gusto que Joan puntúa por debajo de su media"
    sentido = "sin datos"
    if usadas:
        difs = [senales[s]["diferencia"] for s in usadas]
        media = sum(difs) / len(difs)
        sentido = "a favor" if media > 0.1 else "en contra" if media < -0.1 else "neutro"

    return {
        "estado": estado,
        "resumen": resumen,
        "encaje": encaje,
        "encaje_n": len(apoyo),
        "encaje_sentido": sentido,
        "encaje_senales": [senales[s]["texto"] for s in usadas],
        "nota": ctx.get("nota"),
        "regla": motivo_regla,
    }, None


# ---------------------------------------------------------------- fusión
def fusionar(datos, contextos, respuestas, modelo=""):
    """Mete en `datos` lo que valida; apunta lo rechazado. Devuelve (aceptados, rechazados, avisos)."""
    pelis = datos.setdefault("peliculas", {})
    rech = datos.setdefault("rechazados", {})
    hoy = datetime.now(timezone.utc).date().isoformat()
    aceptados, rechazados, avisos = [], [], []
    respondidas = set()
    for r in respuestas:
        pid = str(r.get("id", ""))
        ctx = contextos.get(pid)
        if not ctx or pid in respondidas:
            continue  # id inventado o repetido: se ignora
        respondidas.add(pid)
        limpio, motivo = validar(r, ctx)
        if limpio:
            previo = pelis.get(pid, {})
            pelis[pid] = {
                "titulo": ctx["titulo"], "anio": ctx.get("anio"), **limpio,
                "firma": ctx["firma"], "fecha": hoy, "modelo": r.get("_modelo", modelo),
                "revision": previo.get("revision", 0) + (1 if previo else 0),
            }
            if previo and previo.get("estado") != limpio["estado"]:
                pelis[pid]["antes"] = previo.get("estado")
            rech.pop(pid, None)
            aceptados.append(pid)
        else:
            e = rech.setdefault(pid, {"titulo": ctx["titulo"], "veces": 0})
            e["veces"] += 1
            e["motivo"] = motivo
            e["fecha"] = hoy
            rechazados.append((pid, motivo))
            if e["veces"] >= MAX_RECHAZOS and not e.get("avisado"):
                e["avisado"] = True
                avisos.append(pid)
    # las que Gemini no devolvió cuentan como rechazo
    for pid, ctx in contextos.items():
        if pid not in respondidas:
            e = rech.setdefault(pid, {"titulo": ctx["titulo"], "veces": 0})
            e["veces"] += 1
            e["motivo"] = "Gemini no la devolvió"
            e["fecha"] = hoy
            rechazados.append((pid, e["motivo"]))
    return aceptados, rechazados, avisos


def resumen(datos):
    pelis = datos.get("peliculas", {})
    cuenta = {e: sum(1 for v in pelis.values() if v["estado"] == e) for e in ESTADOS}
    return {"con_veredicto": len(pelis), **cuenta,
            "rechazados": len(datos.get("rechazados", {}))}


def main():
    if len(sys.argv) < 2:
        print("Uso: python herramientas/fusionar.py crudo.json")
        sys.exit(1)
    with open(sys.argv[1], encoding="utf-8") as f:
        crudo = json.load(f)
    datos = leer_json(ARCHIVO, {"peliculas": {}, "rechazados": {}})
    ok, mal, avisos = fusionar(datos, crudo["contextos"], crudo["respuestas"])
    for pid, motivo in mal:
        print(f"  ✗ {crudo['contextos'][pid]['titulo']}: {motivo}")
    datos["resumen"] = resumen(datos)
    cambio = guardar_json(ARCHIVO, datos)
    print(f"Aceptados {len(ok)}, rechazados {len(mal)} | {'guardado' if cambio else 'sin cambios'}")
    if avisos:
        sys.exit(3)


if __name__ == "__main__":
    main()
