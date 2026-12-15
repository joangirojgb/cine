"""Crítico SensaCine -> datos/critico.json

- Vídeos: RSS público de YouTube del canal SensaCine España (@sensacineSPAIN).
  Lista «solo vídeos largos» (UULF…) y, de reserva, el RSS normal quitando shorts.
- YouTube bloquea transcripciones y audio desde servidores, así que se usa la API
  GRATIS de Gemini, que acepta el enlace de YouTube y «ve» el vídeo.
- Cupo gratis pequeño: se recorre una cadena de modelos gratuitos; cuando un
  modelo agota su cupo del día se pasa al siguiente y, si se acaban todos, se para
  (lo pendiente se hace otro día).
- Nunca se repite un vídeo: los hechos o fallidos quedan apuntados para siempre.
- Las películas comentadas entran en el seguimiento (bloque «seguimiento»).
"""
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from comun import UA, guardar_json, leer_json  # noqa: E402

ARCHIVO = "critico.json"
CANAL = "UCJYVHccXMzmaYeqDglwtRdA"   # SensaCine España
FEEDS = [f"https://www.youtube.com/feeds/videos.xml?playlist_id=UULF{CANAL[2:]}",
         f"https://www.youtube.com/feeds/videos.xml?channel_id={CANAL}"]
API = "https://generativelanguage.googleapis.com/v1beta"
MAX_VIDEOS_POR_EJECUCION = 15
MAX_FALLOS = 3
# Orden de preferencia; se añaden detrás otros «flash» gratuitos que ofrezca la API
PREFERIDOS = ["gemini-3-flash", "gemini-2.5-flash", "gemini-3-flash-lite",
              "gemini-2.5-flash-lite", "gemini-2.0-flash", "gemini-2.0-flash-lite"]
EXCLUIR = ("tts", "image", "live", "audio", "embedding", "native", "exp", "computer")
TONOS = ["entusiasta", "positivo", "mixto", "negativo", "muy negativo"]
NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}

avisos = []


class CupoAgotado(Exception):
    pass


def normalizar(t):
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


# ---------------------------------------------------------------- YouTube
def leer_feeds():
    videos, errores = {}, []
    for url in FEEDS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as r:
                raiz = ET.fromstring(r.read())
        except Exception as e:
            errores.append(f"{url[-40:]}: {e}")
            continue
        for e in raiz.findall("a:entry", NS):
            vid = e.findtext("yt:videoId", namespaces=NS)
            enlace = e.find("a:link", NS).get("href", "")
            titulo = e.findtext("a:title", namespaces=NS) or ""
            if "/shorts/" in enlace or "#short" in titulo.lower():
                continue  # sin shorts
            videos.setdefault(vid, {
                "titulo": titulo,
                "fecha": e.findtext("a:published", namespaces=NS),
                "url": f"https://www.youtube.com/watch?v={vid}",
            })
    return videos, errores


# ---------------------------------------------------------------- Gemini
class Gemini:
    def __init__(self, clave):
        self.clave = (clave or "").strip()
        self.agotados = set()
        self.modelos = []

    def peticion(self, ruta, cuerpo=None):
        req = urllib.request.Request(
            f"{API}/{ruta}", data=json.dumps(cuerpo).encode() if cuerpo else None,
            headers={"x-goog-api-key": self.clave, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.load(r)

    def cargar_modelos(self):
        disponibles = []
        token = ""
        while True:
            res = self.peticion(f"models?pageSize=200{'&pageToken=' + token if token else ''}")
            for m in res.get("models", []):
                nombre = m["name"].split("/", 1)[1]
                if "generateContent" in m.get("supportedGenerationMethods", []):
                    disponibles.append(nombre)
            token = res.get("nextPageToken")
            if not token:
                break
        cadena = [m for m in PREFERIDOS if m in disponibles]
        extra = sorted((m for m in disponibles if "flash" in m and m not in cadena
                        and not any(x in m for x in EXCLUIR)), reverse=True)
        self.modelos = (cadena + extra)[:8]
        print(f"- Modelos en cadena: {', '.join(self.modelos) or 'ninguno'}")

    def analizar(self, video):
        """Devuelve (resultado, modelo). Lanza CupoAgotado si no queda cupo en ninguno."""
        cuerpo = {
            "contents": [{"parts": [
                {"fileData": {"fileUri": video["url"], "mimeType": "video/*"},
                 "videoMetadata": {"fps": 0.2}},
                {"text": PROMPT.format(titulo=video["titulo"], fecha=video["fecha"][:10])},
            ]}],
            "generationConfig": {
                "temperature": 0.2,
                "responseMimeType": "application/json",
                "responseSchema": ESQUEMA,
                "mediaResolution": "MEDIA_RESOLUTION_LOW",
            },
        }
        return self.generar(cuerpo)

    def generar(self, cuerpo):
        """Pide `cuerpo` recorriendo la cadena de modelos. Devuelve (json, modelo)."""
        ultimo = None
        for modelo in self.modelos:
            if modelo in self.agotados:
                continue
            for intento in range(2):
                try:
                    res = self.peticion(f"models/{modelo}:generateContent", cuerpo)
                    texto = "".join(p.get("text", "") for p in
                                    res["candidates"][0]["content"]["parts"])
                    return json.loads(texto), modelo
                except urllib.error.HTTPError as e:
                    detalle = e.read().decode("utf-8", "replace")
                    if e.code == 429:
                        espera = re.search(r'"retryDelay":\s*"(\d+)', detalle)
                        if "PerDay" not in detalle and espera and intento == 0 and int(espera.group(1)) <= 90:
                            time.sleep(int(espera.group(1)) + 2)  # límite por minuto: esperar
                            continue
                        print(f"  cupo agotado en {modelo}")
                        self.agotados.add(modelo)
                        break
                    if e.code in (404, 403) and "model" in detalle.lower():
                        self.agotados.add(modelo)  # modelo no disponible gratis
                        break
                    if e.code >= 500:
                        time.sleep(10)
                        ultimo = RuntimeError(f"Gemini {e.code} en {modelo}")
                        continue
                    msg = re.search(r'"message":\s*"([^"]+)', detalle)
                    raise RuntimeError(f"Gemini {e.code}: {msg.group(1) if msg else detalle[:150]}")
                except (KeyError, IndexError, json.JSONDecodeError) as e:
                    ultimo = RuntimeError(f"respuesta rara de {modelo}: {type(e).__name__}")
                    break
        if ultimo and len(self.agotados) < len(self.modelos):
            raise ultimo
        raise CupoAgotado("cupo gratuito de Gemini agotado en todos los modelos")


PROMPT = """Eres un asistente que resume vídeos del canal de cine SensaCine (España).
Vídeo: «{titulo}», publicado el {fecha}.

Mira el vídeo y devuelve SOLO las PELÍCULAS (no series) de las que se habla con alguna
opinión de SensaCine. Para cada una:
- titulo_original: título original de la película.
- titulo_es: título con el que se estrena en España.
- anio: año de estreno (número) o null si no lo sabes.
- director: nombre del director o directores, o "" si no lo sabes.
- principal: true si es la película de la que trata el vídeo; false si solo se menciona.
- opinion: lo que opina SensaCine, en UNA línea en español (máx. 160 caracteres), con un hecho concreto.
- tono: uno de {tonos}.
- cita: una frase LITERAL dicha en el vídeo sobre esa película (máx. 25 palabras).
Si el vídeo no habla de ninguna película con opinión (p. ej. solo series o noticias), devuelve peliculas vacía.
No inventes: si algo no se dice en el vídeo, no lo pongas.""".replace("{tonos}", ", ".join(TONOS))

ESQUEMA = {
    "type": "OBJECT",
    "properties": {
        "tipo_video": {"type": "STRING", "enum": ["critica", "ranking", "analisis", "noticias", "otro"]},
        "peliculas": {"type": "ARRAY", "items": {
            "type": "OBJECT",
            "properties": {
                "titulo_original": {"type": "STRING"},
                "titulo_es": {"type": "STRING"},
                "anio": {"type": "INTEGER", "nullable": True},
                "director": {"type": "STRING"},
                "principal": {"type": "BOOLEAN"},
                "opinion": {"type": "STRING"},
                "tono": {"type": "STRING", "enum": TONOS},
                "cita": {"type": "STRING"},
            },
            "required": ["titulo_original", "titulo_es", "anio", "director", "principal",
                         "opinion", "tono", "cita"],
        }},
    },
    "required": ["tipo_video", "peliculas"],
}


def validar(res):
    """Se queda solo con lo que cuadra; lo demás se descarta."""
    buenas = []
    for p in res.get("peliculas") or []:
        titulo = (p.get("titulo_original") or p.get("titulo_es") or "").strip()
        if not titulo or p.get("tono") not in TONOS or not (p.get("opinion") or "").strip():
            continue
        anio = p.get("anio")
        if not isinstance(anio, int) or not 1890 <= anio <= datetime.now().year + 2:
            anio = None
        buenas.append({
            "titulo_original": titulo,
            "titulo_es": (p.get("titulo_es") or titulo).strip(),
            "anio": anio,
            "director": (p.get("director") or "").strip(),
            "principal": bool(p.get("principal")),
            "opinion": p["opinion"].strip()[:220],
            "tono": p["tono"],
            "cita": (p.get("cita") or "").strip()[:300],
        })
    # sin duplicados dentro del mismo vídeo
    vistas, unicas = set(), []
    for p in buenas:
        k = normalizar(p["titulo_original"])
        if k not in vistas:
            vistas.add(k)
            unicas.append(p)
    return {"tipo_video": res.get("tipo_video", "otro"), "peliculas": unicas}


def bloque_seguimiento(videos):
    """Películas del crítico para la lista de seguimiento, con su peso."""
    seg = {}
    for vid, v in sorted(videos.items(), key=lambda kv: kv[1]["fecha"]):
        if v.get("estado") != "hecho":
            continue
        for p in v.get("peliculas", []):
            clave = f"{normalizar(p['titulo_original'])}-{p['anio'] or 'x'}"
            buena = p["tono"] in ("entusiasta", "positivo")
            peso = 3 if p["principal"] and buena else 2 if p["principal"] else 1
            s = seg.setdefault(clave, {
                "titulo_letterboxd": p["titulo_original"], "titulos_alt": [p["titulo_es"]],
                "anio": p["anio"], "directores": [x.strip() for x in re.split(r",| y | and ", p["director"]) if x.strip()],
                "origenes": [],
            })
            s["origenes"].append({"tipo": "critico", "video": vid, "fecha": v["fecha"][:10],
                                  "tono": p["tono"], "principal": p["principal"], "peso": peso})
    return seg


def main():
    datos = leer_json(ARCHIVO, {"canal": "SensaCine España (@sensacineSPAIN)", "videos": {}})
    videos = datos["videos"]
    nuevos, errores_feed = leer_feeds()
    if errores_feed:
        print("  RSS:", "; ".join(errores_feed))
    if not nuevos and errores_feed:
        e = datos.setdefault("errores", {}).setdefault("fuente:youtube", {"veces": 0})
        e["veces"] += 1
        if e["veces"] >= MAX_FALLOS and not e.get("avisado"):
            e["avisado"] = True
            avisos.append("fuente:youtube")
    else:
        datos.get("errores", {}).pop("fuente:youtube", None)
    for vid, v in nuevos.items():
        if vid not in videos:  # nunca se pisa ni se repite un vídeo ya apuntado
            videos[vid] = {**v, "estado": "pendiente"}
    print(f"- Vídeos en el RSS (sin shorts): {len(nuevos)} | pendientes: "
          f"{sum(1 for v in videos.values() if v['estado'] == 'pendiente')}")

    gem = Gemini(os.environ.get("GEMINI_API_KEY"))
    if not gem.clave:
        print("AVISO: sin GEMINI_API_KEY; no se analizan vídeos")
    else:
        gem.cargar_modelos()
        pendientes = sorted((vid for vid, v in videos.items() if v["estado"] == "pendiente"),
                            key=lambda vid: videos[vid]["fecha"], reverse=True)
        hechos = 0
        for vid in pendientes[:MAX_VIDEOS_POR_EJECUCION]:
            v = videos[vid]
            try:
                res, modelo = gem.analizar(v)
            except CupoAgotado as e:
                print(f"  {e}: se sigue otro día")
                break
            except Exception as e:
                v["fallos"] = v.get("fallos", 0) + 1
                v["ultimo_error"] = str(e)[:200]
                print(f"  ! {vid}: {v['ultimo_error']} (fallo {v['fallos']})")
                if v["fallos"] >= MAX_FALLOS:
                    v["estado"] = "fallido"  # no se vuelve a intentar nunca
                    avisos.append(f"video:{vid}")
                continue
            r = validar(res)
            v.update(r)
            v.pop("ultimo_error", None)
            v["estado"] = "hecho"
            v["modelo"] = modelo
            v["procesado"] = datetime.now(timezone.utc).date().isoformat()
            hechos += 1
            print(f"  ✓ {v['titulo'][:60]} → {len(r['peliculas'])} películas ({modelo})")
        print(f"- Analizados hoy: {hechos}")

    datos["videos"] = dict(sorted(videos.items(), key=lambda kv: kv[1]["fecha"], reverse=True))
    datos["seguimiento"] = bloque_seguimiento(videos)
    datos["resumen"] = {
        "videos": len(videos),
        "hechos": sum(1 for v in videos.values() if v["estado"] == "hecho"),
        "pendientes": sum(1 for v in videos.values() if v["estado"] == "pendiente"),
        "fallidos": sum(1 for v in videos.values() if v["estado"] == "fallido"),
        "peliculas": len(datos["seguimiento"]),
    }
    cambio = guardar_json(ARCHIVO, datos)
    print(f"Resumen: {datos['resumen']} | {'guardado' if cambio else 'sin cambios'}")
    if avisos:
        print("AVISO: fallan 3 veces:", ", ".join(avisos))
        sys.exit(3)


if __name__ == "__main__":
    main()
