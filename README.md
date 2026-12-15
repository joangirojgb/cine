# Cine

App personal de cine para el móvil: qué ver hoy, qué se estrena y todo lo que sigo, con un veredicto para cada película.

- **App:** https://joangirojgb.github.io/cine/
- Es una PWA estática (`index.html`, `app.js`, `app.css`, `sw.js`, `manifest.webmanifest`, `iconos/`) que **solo lee los JSON de `datos/`**. Nunca llama a APIs.
- El «servidor» son workflows de GitHub Actions con cron que ejecutan los scripts de `herramientas/` y hacen commit de `datos/` solo si algo cambia.
- Lo único que guarda el móvil (en `localStorage`): las películas que marcas como vistas, tus notas con estrellas, las propuestas de Hoy de los últimos días (para no repetir) y tu última visita.
- Coste 0: GitHub Pages, Actions, TMDB, JustWatch y el cupo gratis de Gemini.

## La app

- **Hoy:** 4 propuestas en tarjetas verticales tipo póster que se pasan deslizando de lado (tocar una abre su ficha); cambian cada día pero no al recargar, sin repetir en 5 días, máximo 2 por canal, al menos una de la watchlist y otra de descubrimiento. Debajo: Clásicos para ti (películas de hace 25 años o más —o de listas Sight and Sound/Cahiers y premios gordos de esa época— que puedes ver hoy en Prime Video o Stremio, sin las vistas y que encajan con tu gusto; si no hay ninguna, la fila no sale), Al cine, En casa, Próximamente, En observación y el Radar (lo que llegó ayer u hoy a cines, Prime Video o digital).
- **Agenda:** calendario del mes con el cartel de la mejor película de cada día y cuántas hay de cada tipo (C = en cines, D = en digital); al tocar un día salen sus tarjetas en dos apartados, «En cines (N)» y «En digital (N)», con la cuenta atrás. La salida en físico no sale en Agenda, solo en la ficha.
- **Todas:** rejilla de 3 carteles por páginas, buscador (encuentra también las ya vistas) y filtros con «Ver N películas». El botón **Mis notas** enseña tus notas y deja copiarlas como texto, compartirlas o descargarlas en JSON para pasarlas a Letterboxd a mano.
- **Ficha:** sube desde abajo y se cierra deslizando hacia abajo o con la X.
- **Valoración con estrellas:** al tocar «Ya la he visto» sale «¿Qué te ha parecido?» con 5 estrellas en medias (de 0,5 a 5; la mitad izquierda de una estrella es media). «Guardar nota» la guarda; «Ahora no» la deja vista sin nota. En la ficha, «Tu nota» con «Cambiar nota» y «Quitar nota» (quitarla no desmarca la vista), o «Poner nota» si está vista sin nota. Las notas se guardan **solo en el móvil**: no se suben al repo ni a Letterboxd, y se pierden si borras los datos de Safari (expórtalas antes con «Mis notas»).
- Las ya vistas (en Letterboxd o marcadas con «Ya la he visto») salen de las listas.

## Watchlist manual

Para seguir películas sin añadirlas en Letterboxd, edita `fuentes/watchlist-manual.json` (en GitHub: abre el archivo → lápiz → Commit changes):

```json
[
  {"titulo": "El padrino", "anio": 1972, "nota": "me la recomendó Josito"}
]
```

- El workflow Seguimiento la lee cada día (o lánzalo a mano) y la busca en TMDB y JustWatch igual que la watchlist de Letterboxd; sale en Hoy como watchlist y en Todas con dónde verla. La ficha dice «En tu watchlist (añadida a mano)» con tu nota.
- El título tiene que coincidir con el de TMDB (en español, el original o uno alternativo) y el año con margen de ±2/3 años. Si no hay coincidencia fiable no se inventa nada: va a `descartadas.md` con el motivo.
- Si ya está en Letterboxd o en otra fuente, queda una sola ficha con los orígenes juntos. Si ya la has visto en Letterboxd, no entra y queda anotada en `descartadas.md`.
- Las manuales van primero en la cola diaria de Veredictos.
- Para quitarla, bórrala del archivo: desaparece en la siguiente ejecución del Seguimiento.

## Workflows (hora UTC; en España es +1 en invierno y +2 en verano)

| Workflow | Cuándo | Qué hace | Escribe |
|---|---|---|---|
| Fuentes | lunes 04:30 | Festivales y premios (Wikipedia) y listas de la crítica (Letterboxd) | `datos/fuentes.json` |
| Critico SensaCine | cada día 05:00 y 17:00 | Vídeos nuevos de SensaCine por RSS; Gemini «ve» cada vídeo y saca películas, opinión, tono y cita | `datos/critico.json` |
| Letterboxd | cada día 05:15 | Notas y watchlist (RSS y páginas públicas) y recalcula el perfil de gusto | `datos/letterboxd.json`, `datos/perfil.json` |
| Seguimiento | cada día 05:45 | Junta todo en una lista (watchlist de Letterboxd, watchlist manual, crítico y fuentes); JustWatch (plataformas) y TMDB (fechas en España, pósteres) | `datos/seguimiento.json`, `descartadas.md` |
| Veredictos | cada día 06:30 | Pide a Gemini el veredicto de las ~25 más prioritarias sin veredicto; `fusionar.py` valida antes de guardar | `datos/veredictos.json` |

Todos se pueden lanzar a mano: pestaña **Actions** del repo → el workflow → **Run workflow**. Veredictos admite el campo `solo` con ids de TMDB separados por comas para rehacer solo esas.

Si algo falla 3 veces seguidas, el workflow falla y GitHub te manda un correo.

## Secretos

Van en **Settings → Secrets and variables → Actions** del repo, nunca en el código ni en un commit:

- `TMDB_API_KEY`: clave gratuita de la API de TMDB (la usa Seguimiento).
- `GEMINI_API_KEY`: clave gratuita de Google AI Studio (la usan Crítico y Veredictos).

Si alguna vez una clave acaba en un commit: revócala en su web, crea otra y cámbiala en los secretos.

## Instalarla en el iPhone

1. Abre https://joangirojgb.github.io/cine/ en **Safari** (no en Chrome).
2. Botón **Compartir** → **Añadir a pantalla de inicio** → **Añadir**.
3. Ábrela desde el icono (la C con el punto ámbar). Funciona solo en vertical y sin conexión enseña lo último que cargó.

En Android: Chrome → menú ⋮ → **Instalar aplicación**.

## Si algo falla

- **La app no enseña lo último:** ciérrala del todo y vuelve a abrirla (al volver tras 15 minutos o en otro día ya se recarga sola). Si sigue igual, en Ajustes → Safari → Avanzado → Datos de sitios web, borra `joangirojgb.github.io` y ábrela otra vez (se pierden las vistas marcadas a mano).
- **Los datos no se actualizan:** mira la pestaña **Actions**. Si un workflow está en rojo, abre la ejecución y lee el paso que falla. Lo normal:
  - *Gemini 429 / cupo:* se acabó el cupo gratis del día; sigue solo al día siguiente.
  - *Gemini o TMDB 401/403:* la clave caducó o se revocó; crea otra y cámbiala en los secretos.
  - *Letterboxd 403:* Letterboxd bloquea servidores a ratos; no se borra nada y se reintenta al día siguiente.
  - Tras 60 días sin commits GitHub pausa los cron: entra en Actions y pulsa **Enable workflow**.
- **Una película mal emparejada o que no aparece:** mírala en `descartadas.md` y corrígela en `herramientas/correcciones.json`.
- **Un veredicto raro:** lanza Veredictos a mano con `solo` = su id de TMDB.
- **Un póster no carga:** la app lo reintenta una vez y, si sigue fallando, enseña el título; suele arreglarse en la siguiente actualización.
- **Cambié la app y no se ve:** sube `VERSION` en `sw.js` y el `?v=` de `app.js` y `app.css` en `index.html` (también en la lista `BASE` de `sw.js`).

## Para desarrollar

- Ver la app en local: `python -m http.server 8765` y abrir http://localhost:8765.
- Iconos: `python herramientas/iconos.py` (necesita `pip install Pillow`).
- FilmAffinity bloquea servidores: la app enlaza a su búsqueda en vez de enseñar su nota.
