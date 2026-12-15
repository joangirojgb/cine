"use strict";
// Cine · PWA que solo lee los JSON de datos/. Lo único local: vistas marcadas, historial de Hoy y última visita.

const $ = (s, el = document) => el.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const norm = s => String(s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
const ls = {
  get(k, d) { try { return JSON.parse(localStorage.getItem("cine." + k)) ?? d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem("cine." + k, JSON.stringify(v)); } catch {} },
};

// ---------- Fechas ----------
const ymd = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const aFecha = s => { const [y, m, d] = s.slice(0, 10).split("-").map(Number); return new Date(y, m - 1, d); };
const sumar = (s, n) => { const d = aFecha(s); d.setDate(d.getDate() + n); return ymd(d); };
const dias = (a, b) => Math.round((aFecha(b) - aFecha(a)) / 864e5);
const HOY = ymd(new Date());
const AYER = sumar(HOY, -1);
const MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"];
const fechaLarga = s => { const d = aFecha(s); return `${d.getDate()} de ${MESES[d.getMonth()]} de ${d.getFullYear()}`; };
const fechaCorta = s => { const d = aFecha(s); return `${d.getDate()} ${MESES[d.getMonth()].slice(0, 3)}`; };
const cuenta = s => { const n = dias(HOY, s); return n === 0 ? "Hoy" : n === 1 ? "Mañana" : n === -1 ? "Ayer" : n > 0 ? `Dentro de ${n} días` : `Hace ${-n} días`; };
const duracion = m => m ? (m >= 60 ? `${Math.floor(m / 60)} h ${m % 60 ? (m % 60) + " min" : ""}`.trim() : `${m} min`) : "";
const coma = n => String(n).replace(".", ",");

// ---------- Estado ----------
const E = { pelis: [], porId: new Map(), critico: {}, tab: "hoy", fichaId: null,
  vistasLocal: new Set(ls.get("vistas", [])),
  notas: ls.get("notas", {}),
  todas: { q: "", pagina: 0, f: { veredicto: [], donde: [], genero: [], duracion: [], nota: [], anio: [] } },
  agenda: { mes: HOY.slice(0, 7), dia: HOY } };

const CANAL = {
  cines: { etq: "En cines", boton: "Buscar sesiones" },
  prime: { etq: "En Prime Video", boton: "Ver en Prime Video" },
  stremio: { etq: "Buscar en Stremio", boton: "Ver en Stremio" },
};
const ESTADOS = ["Imprescindible", "Probable", "En observación", "Pasa"];
const clsVer = e => "v-" + norm(e).replace(/ /g, "-");

// ---------- Datos ----------
async function json(n) {
  const r = await fetch(`datos/${n}.json`, { cache: "no-cache" });
  if (!r.ok) throw new Error(n + " " + r.status);
  return r.json();
}

async function cargar() {
  const [seg, ver, cri, lb, per] = await Promise.all(["seguimiento", "veredictos", "critico", "letterboxd", "perfil"].map(n => json(n).catch(() => ({}))));
  const lbPorTmdb = new Map();
  for (const p of Object.values(lb.peliculas || {})) if (p.tmdb) lbPorTmdb.set(String(p.tmdb), p);
  E.critico = cri.videos || {};
  const vers = ver.peliculas || {};
  for (const [id, s] of Object.entries(seg.peliculas || {})) {
    try { E.pelis.push(pelicula(id, s, vers[id], lbPorTmdb.get(String(s.tmdb || id)))); } catch (e) { console.warn("Película con datos raros", id, e); }
  }
  for (const f of E.pelis) E.porId.set(f.id, f);
  E.actualizado = seg.actualizado;
  E.perfil = per || {};
}

function pelicula(id, s, v, lb) {
  const est = s.estreno_es || {};
  const cinesReal = !!(s.en_cines && est.cines && dias(est.cines, HOY) >= 0 && dias(est.cines, HOY) <= 153);
  const canal = cinesReal ? "cines" : s.prime ? "prime" : (s.stremio && s.copia_digital) ? "stremio" : null;
  let nota = null;
  if (v?.nota?.valor) nota = { valor: v.nota.valor, votos: v.nota.votos, fuente: v.nota.fuente };
  else if (s.nota_tmdb && (s.votos_tmdb || 0) >= 50) nota = { valor: Math.round(s.nota_tmdb * 10) / 10, votos: s.votos_tmdb, fuente: "TMDB" };
  const f = {
    id, s, v: v || null, lb: lb || null, canal, cinesReal,
    titulo: s.titulo || s.titulo_letterboxd, original: s.titulo_original, anio: s.anio || s.anio_tmdb,
    directores: s.directores || [], generos: s.generos || [], duracion: s.duracion || s.duracion_jw,
    poster: s.poster || s.poster_tmdb || s.poster_jw, poster2: [s.poster_tmdb, s.poster_jw].find(u => u && u !== s.poster),
    fondo: s.fondo || s.fondo_tmdb || s.fondo_jw || s.poster,
    estado: v?.estado || null, nota, watchlist: (s.origenes || []).some(o => o.tipo === "watchlist"),
    vistaLb: !!(s.vista || lb?.vista),
  };
  f.busca = norm([f.titulo, f.original, s.titulo_letterboxd, s.titulo_jw, ...f.directores].join(" "));
  f.puntos = puntos(f);
  return f;
}
const vista = f => f.vistaLb || E.vistasLocal.has(f.id);

function puntos(f) {
  const w = { "Imprescindible": 4, "Probable": 2.5, "En observación": 1.2, "Pasa": 0.05 }[f.estado] ?? 1;
  const año = new Date().getFullYear();
  const reciente = f.anio >= año - 1 ? 1.5 : f.anio >= año - 3 ? 1.15 : 1;
  const nota = f.nota ? 0.5 + Math.max(0, f.nota.valor - 5) / 4 : 0.8;
  return w * reciente * nota * (1 + (f.s.peso || 0) / 10);
}

// ---------- Hoy: 4 propuestas estables por fecha ----------
function semilla(str) { let h = 2166136261; for (const c of str) h = Math.imul(h ^ c.charCodeAt(0), 16777619); return h >>> 0; }
function azar(seed) { return () => { seed |= 0; seed = seed + 0x6D2B79F5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
const candidata = f => !vista(f) && f.canal && f.estado !== "Pasa";

function elegir(fecha, fuera, fijas = []) {
  const r = azar(semilla("cine" + fecha));
  const orden = E.pelis.filter(f => candidata(f) && !fuera.has(f.id))
    .map(f => ({ f, k: Math.pow(r() || 1e-9, 1 / f.puntos) })).sort((a, b) => b.k - a.k).map(x => x.f);
  const out = [...fijas];
  const porCanal = c => out.filter(f => f.canal === c).length;
  const cabe = f => !out.includes(f) && porCanal(f.canal) < 2;
  const una = cond => { if (!out.some(cond)) { const f = orden.find(f => cond(f) && cabe(f)); if (f && out.length < 4) out.push(f); } };
  una(f => f.watchlist);
  una(f => !f.watchlist);
  for (const f of orden) { if (out.length >= 4) break; if (cabe(f)) out.push(f); }
  const pos = new Map(orden.map((f, i) => [f, i]));
  return out.sort((a, b) => (pos.get(a) ?? -1) - (pos.get(b) ?? -1));
}

function propuestasHoy() {
  const hist = ls.get("hoy", {});
  // Días anteriores: lo que se enseñó de verdad en este móvil o, si no hay, lo que tocaba con la misma semilla.
  const dia = {};
  for (let n = 12; n >= 1; n--) {
    const d = sumar(HOY, -n);
    if (hist[d]) { dia[d] = hist[d]; continue; }
    const fuera = new Set([1, 2, 3, 4, 5].flatMap(k => dia[sumar(d, -k)] || []));
    dia[d] = elegir(d, fuera).map(f => f.id);
  }
  const fuera = new Set([1, 2, 3, 4, 5].flatMap(k => dia[sumar(HOY, -k)] || []));
  const fijas = (hist[HOY] || []).map(id => E.porId.get(id)).filter(f => f && candidata(f));
  const hoy = fijas.length === 4 ? fijas : elegir(HOY, fuera, fijas);
  const nuevo = { [HOY]: hoy.map(f => f.id) };
  for (const [d, ids] of Object.entries(hist)) if (dias(d, HOY) <= 6 && d !== HOY) nuevo[d] = ids;
  ls.set("hoy", nuevo);
  return hoy;
}

// ---------- Clásicos para ti ----------
const AÑO = new Date().getFullYear();
const GEN_ES = { War: "Bélica", Crime: "Crimen", Drama: "Drama", History: "Historia", Thriller: "Suspense", Horror: "Terror", Mystery: "Misterio",
  Action: "Acción", Comedy: "Comedia", "Science Fiction": "Ciencia ficción", Adventure: "Aventura", Romance: "Romance", Fantasy: "Fantasía",
  Animation: "Animación", Family: "Familia", Music: "Música", Western: "Western", Documentary: "Documental" };
const PAIS = { USA: ["US", "EE. UU."], UK: ["GB", "Reino Unido"], Germany: ["DE", "Alemania"], France: ["FR", "Francia"], Italy: ["IT", "Italia"],
  Spain: ["ES", "España"], Japan: ["JP", "Japón"], "South Korea": ["KR", "Corea del Sur"], Canada: ["CA", "Canadá"], Belgium: ["BE", "Bélgica"] };

// Encaje con el perfil de gusto (perfil.json): suma de lo que Joan puntúa por encima o por debajo de su media.
function gusto(f) {
  if (f._gusto) return f._gusto;
  const c = E.perfil?.calculado || {}, media = E.perfil?.media;
  const senales = [], pelis = new Set();
  let total = 0;
  const mira = (lista, tipo, nombre, coincide) => {
    for (const x of lista || []) {
      if (!x.diferencia || !coincide(x)) continue;
      total += x.diferencia;
      (x.peliculas || []).forEach(p => pelis.add(p));
      senales.push(`${tipo} ${nombre(x)}: das ${coma(x.media)} de media en ${x.n} películas (${x.diferencia > 0 ? "+" : ""}${coma(x.diferencia)} sobre tu media ${coma(media)})`);
    }
  };
  mira(c.directores, "Director", x => x.nombre, x => f.directores.includes(x.nombre));
  mira(c.generos, "Género", x => GEN_ES[x.nombre] || x.nombre, x => f.generos.includes(GEN_ES[x.nombre] || x.nombre));
  mira(c.paises, "País", x => PAIS[x.nombre]?.[1] || x.nombre, x => (f.s.paises || []).includes(PAIS[x.nombre]?.[0] || x.nombre));
  mira(c.actores, "Actor", x => x.nombre, x => (f.s.reparto || []).includes(x.nombre));
  return (f._gusto = { total, n: pelis.size, senales });
}

const historico = fuente => { const y = (String(fuente).match(/\b(19|20)\d{2}\b/) || [])[0]; return !y || Number(y) <= AÑO - 25; };
const esClasico = f => (f.anio && f.anio <= AÑO - 25) || (f.s.origenes || []).some(o =>
  ((o.tipo === "lista" && /sight and sound|cahiers/i.test(o.fuente || "")) || (o.tipo === "premio" && o.peso >= 5)) && historico(o.fuente));
const enCasaHoy = f => !!(f.s.prime || (f.s.stremio && f.s.copia_digital));
const encaja = f => {
  if (f.estado === "Pasa" || f.v?.encaje_sentido === "en contra") return false;
  if (f.v) return true;
  const g = gusto(f).total;
  return g > 0 || (f.watchlist && g >= 0);
};
function clasicos() {
  const rango = f => ({ Imprescindible: 3, Probable: 2 })[f.estado] ?? 1;
  return E.pelis.filter(f => !vista(f) && esClasico(f) && enCasaHoy(f) && encaja(f))
    .sort((a, b) => rango(b) - rango(a) || gusto(b).total - gusto(a).total || b.puntos - a.puntos);
}

function porque(f) {
  if (f.v?.encaje) return f.v.encaje;
  const o = (f.s.origenes || []).find(o => o.tipo !== "watchlist" && o.tipo !== "critico");
  if (o) return [o.fuente, o.detalle].filter(Boolean).join(" · ");
  if (f.watchlist) return "Está en tu watchlist de Letterboxd.";
  return f.s.sinopsis || f.s.sinopsis_jw || "";
}

// Radar: llegó ayer u hoy a cines, a Prime Video o a digital.
function radar() {
  const visto = ls.get("prime_visto", null);
  const prime = E.pelis.filter(f => f.s.prime).map(f => f.id);
  const reg = visto || Object.fromEntries(prime.map(id => [id, "antes"]));
  for (const id of prime) if (!reg[id]) reg[id] = HOY;
  ls.set("prime_visto", reg);
  const out = [];
  for (const f of E.pelis) {
    if (vista(f)) continue;
    const e = f.s.estreno_es || {};
    const reciente = d => d === HOY || d === AYER;
    if (reciente(e.cines)) out.push({ f, txt: "Llega a cines", d: e.cines });
    else if (reciente(e.digital) || reciente(f.s.digital_mundo)) out.push({ f, txt: "Llega a digital", d: reciente(e.digital) ? e.digital : f.s.digital_mundo });
    if (reciente(reg[f.id])) out.push({ f, txt: "Llega a Prime Video", d: reg[f.id] });
  }
  return out.sort((a, b) => b.f.puntos - a.f.puntos);
}

// ---------- Piezas ----------
function poster(f, marca) {
  const src = f.poster;
  return `<div class="poster">${src ? `<img loading="lazy" decoding="async" alt="" src="${esc(src)}" data-alt="${esc(f.poster2 || "")}" data-t="${esc(f.titulo)}">` : `<span class="sin">${esc(f.titulo)}</span>`}${marca ? `<span class="marca">${esc(marca)}</span>` : ""}</div>`;
}

// Póster que falla: fuera de la caché, un reintento y, si vuelve a fallar, el título.
document.addEventListener("error", async ev => {
  const img = ev.target;
  if (!(img instanceof HTMLImageElement) || !img.dataset.t) return;
  const url = img.src;
  try { const c = await caches.open("cine-posters"); await c.delete(url); } catch {}
  if (!img.dataset.reintento) {
    img.dataset.reintento = "1";
    img.src = img.dataset.alt || url + (url.includes("?") ? "&" : "?") + "r=1";
  } else {
    const s = document.createElement("span"); s.className = "sin"; s.textContent = img.dataset.t; img.replaceWith(s);
  }
}, true);

const meta = f => [f.directores.slice(0, 2).join(", "), f.anio, duracion(f.duracion)].filter(Boolean).join(" · ");
const etqVer = f => f.estado ? `<span class="veredicto ${clsVer(f.estado)}">${esc(f.estado)}</span>` : "";

function fila(titulo, lista, nota) {
  if (!lista.length) return "";
  return `<section class="seccion"><h2>${esc(titulo)}<span>${nota ?? lista.length}</span></h2><div class="fila">${
    lista.slice(0, 24).map(f => `<button data-ficha="${f.id}">${poster(f)}<div class="pie">${esc(f.titulo)}</div></button>`).join("")}</div></section>`;
}

// ---------- Vistas ----------
function pintarHoy() {
  const hoy = propuestasHoy();
  const libres = E.pelis.filter(f => !vista(f)).sort((a, b) => b.puntos - a.puntos);
  const r = radar();
  const d = aFecha(HOY);
  $("#vista").innerHTML = `
    <header class="cabecera"><h1>Hoy</h1><small>${d.getDate()} de ${MESES[d.getMonth()]}</small></header>
    <div class="propuestas">${hoy.length ? hoy.map(f => `
      <button class="propuesta" data-ficha="${f.id}">
        ${f.poster || f.fondo ? `<img class="fondo" alt="" src="${esc(f.poster || f.fondo)}" data-alt="${esc(f.poster2 || (f.poster ? f.fondo : "") || "")}" data-t="${esc(f.titulo)}">` : ""}
        <div class="cuerpo">
          <div class="linea-etq"><span class="etiqueta">${esc(CANAL[f.canal].etq)}</span>${etqVer(f)}</div>
          <h3>${esc(f.titulo)}</h3>
          <div class="meta">${esc(meta(f))}</div>
          <p class="porque">${esc(porque(f))}</p>
        </div>
      </button>`).join("") : `<p class="vacio">No hay nada disponible para hoy.</p>`}
    </div>
    ${fila("Clásicos para ti", clasicos())}
    ${fila("Al cine", libres.filter(f => f.canal === "cines" && f.estado !== "Pasa"))}
    ${fila("En casa", libres.filter(f => (f.canal === "prime" || f.canal === "stremio") && f.estado && f.estado !== "Pasa"))}
    ${fila("Próximamente", libres.filter(f => proximaFecha(f)).sort((a, b) => proximaFecha(a).localeCompare(proximaFecha(b))))}
    ${fila("En observación", libres.filter(f => f.estado === "En observación"))}
    <section class="seccion"><h2>Radar<span>ayer y hoy</span></h2>
      <div class="radar">${r.length ? r.slice(0, 12).map(x => `
        <button data-ficha="${x.f.id}">${poster(x.f)}<div><b>${esc(x.f.titulo)}</b><small>${esc(x.txt)} · ${esc(cuenta(x.d))}</small></div></button>`).join("")
        : `<p class="vacio">Nada nuevo ayer ni hoy en cines, Prime Video o digital.</p>`}</div>
    </section>`;
}

function proximaFecha(f) {
  const e = f.s.estreno_es || {};
  const c = [e.cines, f.s.proximamente_cines].filter(d => d && d > HOY).sort()[0];
  return c || null;
}

// Agenda
function eventos() {
  const m = new Map();
  const add = (d, f, tipo) => { if (!d) return; const k = d.slice(0, 10); if (!m.has(k)) m.set(k, []); if (!m.get(k).some(x => x.f === f && x.tipo === tipo)) m.get(k).push({ f, tipo }); };
  for (const f of E.pelis) {
    if (vista(f)) continue;
    const e = f.s.estreno_es || {};
    // El físico no sale en Agenda: solo en la ficha.
    add(e.cines || f.s.proximamente_cines, f, "cines");
    if (f.s.proximamente_cines && f.s.proximamente_cines !== e.cines) add(f.s.proximamente_cines, f, "cines");
    add(e.digital || f.s.digital_mundo, f, "digital");
  }
  for (const l of m.values()) l.sort((a, b) => b.f.puntos - a.f.puntos);
  return m;
}

function pintarAgenda() {
  const ev = eventos();
  const [y, mo] = E.agenda.mes.split("-").map(Number);
  const primero = new Date(y, mo - 1, 1);
  const hueco = (primero.getDay() + 6) % 7;
  const nDias = new Date(y, mo, 0).getDate();
  let celdas = "";
  for (let i = 0; i < hueco; i++) celdas += `<div class="dia fuera"></div>`;
  for (let d = 1; d <= nDias; d++) {
    const k = `${E.agenda.mes}-${String(d).padStart(2, "0")}`;
    const l = ev.get(k) || [];
    const top = l[0]?.f;
    celdas += `<button class="dia${k === HOY ? " hoy" : ""}${k === E.agenda.dia ? " elegido" : ""}" data-dia="${k}">
      ${top?.poster ? `<img loading="lazy" alt="" src="${esc(top.poster)}" data-t="${esc(top.titulo)}">` : ""}
      <span class="n">${d}</span>${l.length ? `<span class="cuentas">${["cines", "digital"].map(t => { const n = l.filter(x => x.tipo === t).length; return n ? `<span class="mas">${t === "cines" ? "C" : "D"}${n}</span>` : ""; }).join("")}</span>` : ""}</button>`;
  }
  const sel = ev.get(E.agenda.dia) || [];
  $("#vista").innerHTML = `
    <header class="cabecera"><h1>Agenda</h1></header>
    <div class="mes"><h2>${MESES[mo - 1]} ${y}</h2><div><button data-mes="-1" aria-label="Mes anterior">‹</button><button data-mes="1" aria-label="Mes siguiente">›</button></div></div>
    <div class="dias-sem">${["L", "M", "X", "J", "V", "S", "D"].map(x => `<span>${x}</span>`).join("")}</div>
    <div class="calendario">${celdas}</div>
    <p class="leyenda">C = en cines · D = en digital</p>
    <div class="lista-dia"><h3>${esc(fechaLarga(E.agenda.dia))}</h3>
      ${sel.length ? [["cines", "En cines"], ["digital", "En digital"]].map(([t, nombre]) => {
        const l = sel.filter(x => x.tipo === t);
        return l.length ? `<h4 class="apartado">${nombre} (${l.length})</h4>` + l.map(({ f }) => `
        <button class="tarjeta" data-ficha="${f.id}">${poster(f)}<div><b>${esc(f.titulo)}</b>
          <small>${t === "cines" ? "Estreno en cines" : "Llega a digital"}${f.estado ? " · " + esc(f.estado) : ""}</small><small>${esc(meta(f))}</small>
          <div class="cuenta">${esc(cuenta(E.agenda.dia))}</div></div></button>`).join("") : "";
      }).join("") : `<p class="vacio">Nada este día.</p>`}
    </div>`;
}

// Todas
const FILTROS = {
  veredicto: { t: "Veredicto", ops: [...ESTADOS, "Sin veredicto"], ok: (f, o) => (f.estado || "Sin veredicto") === o },
  donde: { t: "Dónde verla", ops: ["En cines", "Prime Video", "Stremio", "Sin plataforma"],
    ok: (f, o) => ({ "En cines": f.canal === "cines", "Prime Video": !!f.s.prime, "Stremio": f.canal === "stremio", "Sin plataforma": !f.canal })[o] },
  genero: { t: "Género", ops: null, ok: (f, o) => f.generos.includes(o) },
  duracion: { t: "Duración", ops: ["Menos de 100 min", "100–130 min", "Más de 130 min"],
    ok: (f, o) => f.duracion && (o[0] === "M" && o[1] === "e" ? f.duracion < 100 : o[0] === "1" ? f.duracion >= 100 && f.duracion <= 130 : f.duracion > 130) },
  nota: { t: "Nota", ops: ["7,5 o más", "7 o más", "6 o más"], ok: (f, o) => f.nota && f.nota.valor >= parseFloat(o.replace(",", ".")) },
  anio: { t: "Año", ops: null, ok: (f, o) => o === "Anteriores" ? f.anio < 2020 : String(f.anio) === o },
};
function opsDe(g) {
  if (g === "genero") { const c = {}; for (const f of E.pelis) for (const x of f.generos) c[x] = (c[x] || 0) + 1; return Object.keys(c).sort((a, b) => c[b] - c[a]).slice(0, 14); }
  if (g === "anio") { const y = new Date().getFullYear(); return [y + 1, y, y - 1, y - 2, y - 3, y - 4, y - 5].filter(a => a >= 2020).map(String).concat("Anteriores"); }
  return FILTROS[g].ops;
}
function filtrar(f = E.todas.f, q = E.todas.q) {
  const nq = norm(q);
  return E.pelis.filter(p => {
    if (nq) { if (!nq.split(" ").every(w => p.busca.includes(w))) return false; }
    else if (vista(p)) return false;
    for (const [g, sel] of Object.entries(f)) if (sel.length && !sel.some(o => FILTROS[g].ok(p, o))) return false;
    return true;
  }).sort((a, b) => b.puntos - a.puntos);
}
const nFiltros = () => Object.values(E.todas.f).reduce((n, s) => n + s.length, 0);
const POR_PAGINA = 30;

function pintarTodas() {
  const q = E.todas.q;
  $("#vista").innerHTML = `
    <header class="cabecera"><h1>Todas</h1></header>
    <div class="buscar"><input id="q" type="search" placeholder="Título o director" value="${esc(q)}" autocomplete="off" autocorrect="off" enterkeyhint="search">
      <button id="abrir-filtros" class="${nFiltros() ? "activo" : ""}">Filtros${nFiltros() ? " · " + nFiltros() : ""}</button><button id="mis-notas">Mis notas</button></div>
    <div id="resultado"></div>`;
  pintarRejilla();
  let t;
  $("#q").addEventListener("input", e => { clearTimeout(t); t = setTimeout(() => { E.todas.q = e.target.value; E.todas.pagina = 0; pintarRejilla(); }, 300); });
}
function pintarRejilla() {
  const l = filtrar();
  const paginas = Math.max(1, Math.ceil(l.length / POR_PAGINA));
  E.todas.pagina = Math.min(E.todas.pagina, paginas - 1);
  const p = E.todas.pagina;
  $("#resultado").innerHTML = l.length ? `
    <div class="rejilla">${l.slice(p * POR_PAGINA, (p + 1) * POR_PAGINA).map(f => `<button data-ficha="${f.id}">${poster(f, vista(f) ? "Vista" : "")}</button>`).join("")}</div>
    ${paginas > 1 ? `<div class="paginas"><button data-pag="-1" ${p === 0 ? "disabled" : ""}>Anterior</button><span>${p + 1} de ${paginas}</span><button data-pag="1" ${p >= paginas - 1 ? "disabled" : ""}>Siguiente</button></div>` : ""}`
    : `<p class="vacio">Ninguna película con esa búsqueda.</p>`;
}

// ---------- Hojas (ficha y filtros) ----------
function abrirHoja(el, html) {
  el.innerHTML = `<div class="asa"></div><button class="cerrar" data-cerrar aria-label="Cerrar"><svg viewBox="0 0 14 14"><path d="M2 2l10 10M12 2 2 12"/></svg></button>${html}`;
  el.hidden = false; $("#velo").hidden = false;
  el.scrollTop = 0;
  requestAnimationFrame(() => requestAnimationFrame(() => el.classList.add("abierta")));
  document.body.style.overflow = "hidden";
}
function cerrarHoja(el) {
  if (el.hidden) return;
  el.classList.remove("abierta");
  el.style.transform = "";
  if (el.id === "ficha") E.fichaId = null;
  setTimeout(() => { el.hidden = true; if ($("#ficha").hidden && $("#filtros").hidden) { $("#velo").hidden = true; document.body.style.overflow = ""; } }, 300);
}
// Cerrar deslizando hacia abajo desde arriba del todo.
for (const el of [$("#ficha"), $("#filtros")]) {
  let y0 = null, dy = 0, t0 = 0;
  el.addEventListener("touchstart", e => { if (el.scrollTop <= 0) { y0 = e.touches[0].clientY; dy = 0; t0 = Date.now(); } else y0 = null; }, { passive: true });
  el.addEventListener("touchmove", e => {
    if (y0 === null) return;
    dy = e.touches[0].clientY - y0;
    if (dy > 0 && el.scrollTop <= 0) { el.classList.add("arrastrando"); el.style.transform = `translateY(${dy}px)`; if (e.cancelable) e.preventDefault(); }
    else if (dy < 0) { y0 = null; el.classList.remove("arrastrando"); el.style.transform = ""; }
  }, { passive: false });
  el.addEventListener("touchend", () => {
    if (y0 === null) return;
    el.classList.remove("arrastrando");
    const rapido = dy / Math.max(1, Date.now() - t0) > 0.6;
    if (dy > 120 || (dy > 40 && rapido)) cerrarHoja(el); else el.style.transform = "";
    y0 = null;
  });
}

function dijoSensaCine(f) {
  const t = [f.titulo, f.original, f.s.titulo_letterboxd, f.s.titulo_jw].filter(Boolean).map(norm);
  const out = [];
  for (const o of f.s.origenes || []) {
    if (o.tipo !== "critico") continue;
    const vid = E.critico[o.video];
    const ps = vid?.peliculas || [];
    const p = ps.find(p => t.includes(norm(p.titulo_es)) || t.includes(norm(p.titulo_original)))
      || ps.find(p => p.anio === f.anio && !!p.principal === !!o.principal && ps.filter(q => q.anio === f.anio).length === 1);
    if (p) out.push({ p, vid, o });
  }
  return out;
}

function urlBoton(f) {
  if (f.canal === "cines") return "https://www.google.com/search?q=" + encodeURIComponent(`${f.titulo} cines sesiones`);
  if (f.canal === "prime") return f.s.prime;
  if (f.canal === "stremio") return f.s.stremio;
  return null;
}
const https = u => u ? String(u).replace(/^http:\/\//i, "https://") : u;

function abrirFicha(id) {
  const f = E.porId.get(id);
  if (!f) return;
  E.fichaId = id;
  const v = f.v, s = f.s, e = s.estreno_es || {};
  const visto = vista(f);
  const sc = dijoSensaCine(f);
  const lbUrl = s.letterboxd || f.lb?.url || `https://letterboxd.com/tmdb/${s.tmdb || id}/`;
  const imdbUrl = s.imdb ? `https://www.imdb.com/title/${s.imdb}/` : `https://www.imdb.com/find/?q=${encodeURIComponent(f.titulo)}`;
  const faUrl = `https://www.filmaffinity.com/es/search.php?stext=${encodeURIComponent(f.original || f.titulo)}`;
  const imdbNota = v?.nota?.fuente === "IMDb" ? v.nota : null;
  const fechas = [["Cines", e.cines || s.proximamente_cines], ["Digital", e.digital || s.digital_mundo], ["Físico", e.fisico]].filter(x => x[1]);
  const otras = [...(s.otras_plataformas || []).map(p => ({ n: p.plataforma, u: p.url })),
    ...(s.alquiler_compra || []).map(p => ({ n: `${p.plataforma} (${(p.tipos || []).join(" o ")})`, u: p.url }))].filter(x => x.u);
  const u = https(urlBoton(f));
  abrirHoja($("#ficha"), `
    <div class="ficha-fondo" style="${f.fondo ? `background-image:url('${esc(f.fondo)}')` : ""}"></div>
    <div class="ficha-cuerpo">
      <div class="linea-etq">${f.canal ? `<span class="etiqueta">${esc(CANAL[f.canal].etq)}</span>` : ""}${etqVer(f)}</div>
      <h1 style="margin-top:8px">${esc(f.titulo)}</h1>
      ${f.original && norm(f.original) !== norm(f.titulo) ? `<p class="original">${esc(f.original)}</p>` : ""}
      <p class="meta">${esc(meta(f))}${f.generos.length ? " · " + esc(f.generos.slice(0, 3).join(", ")) : ""}</p>
      <p class="resumen">${esc(v?.resumen || s.sinopsis || s.sinopsis_jw || "")}</p>
      <div class="botones">
        ${u ? `<a class="principal" href="${esc(u)}" target="_blank" rel="noopener">${esc(CANAL[f.canal].boton)}</a>` : `<p class="aviso">Todavía no está en cines ni en tus plataformas.</p>`}
        <button class="secundario${visto ? " marcada" : ""}" data-vista="${f.id}" ${f.vistaLb ? "disabled" : ""}>${f.vistaLb ? "Vista en Letterboxd" : visto ? "Vista · deshacer" : "Ya la he visto"}</button>
      </div>
      ${visto ? bloqueNota(f) : ""}
      ${sc.length ? `<div class="bloque"><h2>Lo que dijo SensaCine</h2>${sc.map(({ p, vid }) => `
        <p>${esc(p.opinion)}</p>${p.cita ? `<p class="cita">«${esc(p.cita)}»</p>` : ""}
        <p style="margin-top:6px"><a class="etiqueta" href="${esc(https(vid.url))}" target="_blank" rel="noopener">Ver el vídeo · ${esc(fechaCorta(vid.fecha))}</a></p>`).join("")}</div>` : ""}
      <div class="bloque"><h2>Notas</h2><div class="notas">
        <a href="${esc(faUrl)}" target="_blank" rel="noopener"><small>FilmAffinity</small><b>—</b><small>Buscar</small></a>
        <a href="${esc(https(lbUrl))}" target="_blank" rel="noopener"><small>Letterboxd</small><b>${f.lb?.media_letterboxd ? coma(f.lb.media_letterboxd.toFixed(1)) : "—"}</b><small>${f.lb?.votos_letterboxd ? f.lb.votos_letterboxd.toLocaleString("es-ES") + " votos" : "Abrir"}</small></a>
        <a href="${esc(imdbUrl)}" target="_blank" rel="noopener"><small>IMDb</small><b>${imdbNota ? coma(imdbNota.valor) : f.nota?.fuente === "TMDB" ? "—" : "—"}</b><small>${imdbNota ? imdbNota.votos.toLocaleString("es-ES") + " votos" : f.nota?.fuente === "TMDB" ? "TMDB " + coma(f.nota.valor) : "Abrir"}</small></a>
      </div></div>
      ${v?.encaje ? `<div class="bloque"><h2>Por qué a ti</h2><p>${esc(v.encaje)}</p>${v.encaje_senales?.length ? `<ul style="margin-top:10px">${v.encaje_senales.map(x => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}</div>`
        : gusto(f).senales.length ? `<div class="bloque"><h2>Por qué a ti</h2><p>Según tu perfil de gusto, en ${gusto(f).n} películas con nota:</p><ul style="margin-top:10px">${gusto(f).senales.map(x => `<li>${esc(x)}</li>`).join("")}</ul></div>` : ""}
      ${fechas.length ? `<div class="bloque"><h2>Fechas en España</h2><dl class="datos">${fechas.map(([k, d]) => `<dt>${k}</dt><dd>${esc(fechaLarga(d))} · ${esc(cuenta(d))}</dd>`).join("")}</dl></div>` : ""}
      ${otras.length ? `<div class="bloque"><h2>Otras opciones</h2><div class="enlaces">${otras.map(o => `<a href="${esc(https(o.u))}" target="_blank" rel="noopener">${esc(o.n)}</a>`).join("")}</div></div>` : ""}
      <div class="bloque"><h2>Por qué está en la lista</h2><ul>${(s.origenes || []).map(o => `<li>${esc(origen(o))}</li>`).join("")}</ul></div>
      ${(s.reparto || []).length ? `<div class="bloque"><h2>Reparto</h2><p>${esc(s.reparto.slice(0, 10).join(", "))}</p></div>` : ""}
    </div>`);
}
function origen(o) {
  if (o.tipo === "watchlist" && o.fuente === "manual") return "En tu watchlist (añadida a mano)" + (o.nota ? " · " + o.nota : "");
  if (o.tipo === "watchlist") return "En tu watchlist de Letterboxd";
  if (o.tipo === "critico") return `SensaCine habló de ella${o.fecha ? " el " + fechaLarga(o.fecha) : ""}${o.tono ? " · tono " + o.tono : ""}`;
  return [o.fuente, o.detalle].filter(Boolean).join(" · ");
}

function abrirFiltros() {
  const borrador = JSON.parse(JSON.stringify(E.todas.f));
  const pintar = () => {
    const n = filtrar(borrador).length;
    abrirHoja($("#filtros"), `<div class="filtros-cuerpo"><h1>Filtros</h1>
      ${Object.keys(FILTROS).map(g => `<div class="grupo"><h2>${FILTROS[g].t}</h2><div class="chips">${opsDe(g).map(o =>
        `<button data-g="${g}" data-o="${esc(o)}" aria-pressed="${borrador[g].includes(o)}">${esc(o)}</button>`).join("")}</div></div>`).join("")}
      <div class="filtros-pie"><button class="secundario" data-limpiar>Limpiar</button><button class="principal" data-aplicar>Ver ${n} películas</button></div></div>`);
  };
  pintar();
  const el = $("#filtros");
  el.onclick = e => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.g) {
      const l = borrador[b.dataset.g], o = b.dataset.o, i = l.indexOf(o);
      i >= 0 ? l.splice(i, 1) : l.push(o);
      b.setAttribute("aria-pressed", i < 0);
      $("[data-aplicar]", el).textContent = `Ver ${filtrar(borrador).length} películas`;
    } else if ("limpiar" in b.dataset) { for (const k in borrador) borrador[k] = []; el.querySelectorAll("[aria-pressed]").forEach(x => x.setAttribute("aria-pressed", "false")); $("[data-aplicar]", el).textContent = `Ver ${filtrar(borrador).length} películas`; }
    else if ("aplicar" in b.dataset) { E.todas.f = borrador; E.todas.pagina = 0; cerrarHoja(el); pintarTodas(); }
  };
}

// ---------- Tu nota (solo en este móvil) ----------
function estrellas(n, cls = "") {
  return `<span class="estrellas ${cls}" aria-label="${coma(n)} de 5">${[1, 2, 3, 4, 5].map(i =>
    `<span class="estrella"><span class="llena" style="width:${Math.max(0, Math.min(1, n - i + 1)) * 100}%">★</span>★</span>`).join("")}</span>`;
}
function bloqueNota(f) {
  const n = E.notas[f.id];
  return `<div class="bloque tu-nota"><h2>Tu nota</h2>${n
    ? `<div class="nota-fila">${estrellas(n.nota)}<b>${coma(n.nota)}</b></div>
       <div class="acciones"><button class="secundario" data-valorar="${f.id}">Cambiar nota</button><button class="secundario" data-quitar-nota="${f.id}">Quitar nota</button></div>`
    : `<p class="aviso" style="text-align:left">Vista, sin nota.</p><div class="acciones"><button class="secundario" data-valorar="${f.id}">Poner nota</button></div>`}</div>`;
}
function refrescarFicha(id) {
  const y = $("#ficha").scrollTop;
  abrirFicha(id); $("#ficha").classList.add("abierta"); $("#ficha").scrollTop = y;
  ({ hoy: pintarHoy, agenda: pintarAgenda, todas: pintarRejilla })[E.tab]();
}
function abrirValorar(id) {
  const f = E.porId.get(id);
  let valor = E.notas[id]?.nota || 0;
  const el = $("#filtros");
  abrirHoja(el, `<div class="filtros-cuerpo valorar"><h1>¿Qué te ha parecido?</h1><p class="aviso" style="text-align:left">${esc(f.titulo)}</p>
    <div class="selector" role="slider" aria-valuemin="0.5" aria-valuemax="5">${estrellas(valor, "grandes")}</div>
    <p class="valor">${valor ? coma(valor) + " de 5" : "Toca las estrellas (medias en la mitad izquierda)"}</p>
    <div class="filtros-pie"><button class="secundario" data-ahora-no>Ahora no</button><button class="principal" data-guardar ${valor ? "" : "disabled"}>Guardar nota</button></div></div>`);
  const pinta = () => {
    $(".selector", el).innerHTML = estrellas(valor, "grandes");
    $(".valor", el).textContent = coma(valor) + " de 5";
    $("[data-guardar]", el).disabled = !valor;
  };
  el.onclick = e => {
    const st = e.target.closest(".selector .estrella");
    if (st) {
      const i = [...st.parentNode.children].indexOf(st);
      const r = st.getBoundingClientRect();
      valor = i + (e.clientX - r.left < r.width / 2 ? 0.5 : 1);
      return pinta();
    }
    const b = e.target.closest("button"); if (!b) return;
    if ("ahoraNo" in b.dataset) return cerrarHoja(el);
    if ("guardar" in b.dataset && valor) {
      E.notas[id] = { nota: valor, fecha: ymd(new Date()), titulo: f.titulo, original: f.original || null, anio: f.anio || null,
        imdb: f.s.imdb || null, tmdb: f.s.tmdb || Number(id) || null, letterboxd: f.lb?.url || (f.s.letterboxd ? `https://letterboxd.com/film/${f.s.letterboxd}/` : `https://letterboxd.com/tmdb/${f.s.tmdb || id}/`) };
      ls.set("notas", E.notas);
      cerrarHoja(el);
      if (E.fichaId === id) refrescarFicha(id);
    }
  };
}

// Mis notas: para pasarlas a Letterboxd a mano.
function notasLista() {
  return Object.entries(E.notas).map(([id, n]) => ({ id, ...n, titulo: E.porId.get(id)?.titulo || n.titulo }))
    .sort((a, b) => (b.fecha || "").localeCompare(a.fecha || ""));
}
const notasTexto = () => notasLista().map(n => `${n.titulo}${n.anio ? ` (${n.anio})` : ""} — ${coma(n.nota)}/5${n.fecha ? ` — vista el ${fechaLarga(n.fecha)}` : ""}`).join("\n");
const notasJSON = () => JSON.stringify(notasLista().map(n => ({ titulo: n.titulo, titulo_original: n.original || null, anio: n.anio || null, nota: n.nota,
  fecha: n.fecha || null, imdb: n.imdb || null, tmdb: n.tmdb || null, letterboxd: n.letterboxd || null })), null, 2);
async function copiar(t) {
  try { await navigator.clipboard.writeText(t); return true; } catch {}
  const a = document.createElement("textarea"); a.value = t; a.setAttribute("readonly", ""); a.style.position = "fixed"; a.style.opacity = "0";
  document.body.appendChild(a); a.select(); const ok = document.execCommand("copy"); a.remove(); return ok;
}
function abrirMisNotas() {
  const l = notasLista();
  const el = $("#filtros");
  abrirHoja(el, `<div class="filtros-cuerpo"><h1>Mis notas</h1><p class="aviso" style="text-align:left">Guardadas solo en este móvil. Pásalas a Letterboxd a mano.</p>
    ${l.length ? `<ul class="mis-notas">${l.map(n => `<li><button data-ficha-nota="${n.id}"><b>${esc(n.titulo)}</b><small>${n.anio || ""}${n.fecha ? " · " + esc(fechaCorta(n.fecha)) : ""}</small></button>${estrellas(n.nota)}<span>${coma(n.nota)}</span></li>`).join("")}</ul>
      <div class="acciones"><button class="secundario" data-copiar>Copiar texto</button><button class="secundario" data-compartir>Compartir</button><button class="secundario" data-descargar>Descargar JSON</button></div>
      <p class="aviso" id="hecho"></p>`
    : `<p class="vacio">Aún no has puesto ninguna nota. Marca una película como vista y valórala.</p>`}</div>`);
  const aviso = t => { const p = $("#hecho", el); if (p) p.textContent = t; };
  el.onclick = async e => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.fichaNota) { cerrarHoja(el); if (E.porId.has(b.dataset.fichaNota)) abrirFicha(b.dataset.fichaNota); return; }
    if ("copiar" in b.dataset) aviso(await copiar(notasTexto()) ? "Texto copiado." : "No se pudo copiar.");
    if ("compartir" in b.dataset) {
      if (navigator.share) { try { await navigator.share({ title: "Mis notas de cine", text: notasTexto() }); } catch {} }
      else aviso(await copiar(notasTexto()) ? "Este navegador no comparte: texto copiado." : "No se pudo compartir.");
    }
    if ("descargar" in b.dataset) {
      const url = URL.createObjectURL(new Blob([notasJSON()], { type: "application/json" }));
      const a = document.createElement("a"); a.href = url; a.download = `mis-notas-cine-${HOY}.json`;
      document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 5000);
      aviso("JSON descargado.");
    }
  };
}

// ---------- Navegación y eventos ----------
function ir(tab) {
  E.tab = tab;
  document.querySelectorAll(".pestanas button").forEach(b => b.setAttribute("aria-selected", b.dataset.tab === tab));
  ({ hoy: pintarHoy, agenda: pintarAgenda, todas: pintarTodas })[tab]();
  window.scrollTo(0, 0);
}

let deslizando = 0;
document.addEventListener("scroll", e => { if (e.target.classList?.contains("propuestas")) deslizando = Date.now(); }, true);
document.addEventListener("click", e => {
  const b = e.target.closest("button, [data-ficha]");
  if (!b) return;
  if (b.closest(".propuestas") && Date.now() - deslizando < 120) return;
  if (b.dataset.tab) return ir(b.dataset.tab);
  if (b.dataset.ficha) return abrirFicha(b.dataset.ficha);
  if ("cerrar" in b.dataset) return cerrarHoja(b.closest(".hoja"));
  if (b.dataset.vista) {
    const id = b.dataset.vista;
    const marcar = !E.vistasLocal.has(id);
    marcar ? E.vistasLocal.add(id) : E.vistasLocal.delete(id);
    ls.set("vistas", [...E.vistasLocal]);
    refrescarFicha(id);
    if (marcar) abrirValorar(id);
    return;
  }
  if (b.dataset.valorar) return abrirValorar(b.dataset.valorar);
  if (b.dataset.quitarNota) { delete E.notas[b.dataset.quitarNota]; ls.set("notas", E.notas); return refrescarFicha(b.dataset.quitarNota); }
  if (b.id === "mis-notas") return abrirMisNotas();
  if (b.dataset.dia) { E.agenda.dia = b.dataset.dia; return pintarAgenda(); }
  if (b.dataset.mes) {
    const [y, m] = E.agenda.mes.split("-").map(Number);
    const d = new Date(y, m - 1 + Number(b.dataset.mes), 1);
    E.agenda.mes = ymd(d).slice(0, 7);
    E.agenda.dia = E.agenda.mes === HOY.slice(0, 7) ? HOY : E.agenda.mes + "-01";
    return pintarAgenda();
  }
  if (b.dataset.pag) { E.todas.pagina += Number(b.dataset.pag); pintarRejilla(); window.scrollTo(0, 0); return; }
  if (b.id === "abrir-filtros") return abrirFiltros();
});
$("#velo").addEventListener("click", () => { cerrarHoja($("#ficha")); cerrarHoja($("#filtros")); });

// Sin zoom: iOS ignora user-scalable=no.
for (const ev of ["gesturestart", "gesturechange", "gestureend"]) document.addEventListener(ev, e => e.preventDefault(), { passive: false });

// Al volver de segundo plano tras 15 min o en otro día, recarga (salvo con la ficha abierta).
let oculto = 0;
document.addEventListener("visibilitychange", () => {
  if (document.hidden) { oculto = Date.now(); ls.set("visita", new Date().toISOString()); return; }
  if (oculto && (Date.now() - oculto > 15 * 60e3 || ymd(new Date()) !== HOY) && !E.fichaId) location.reload();
});

if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});

cargar().then(() => {
  ls.set("visita", new Date().toISOString());
  if (!E.pelis.length) { $("#vista").innerHTML = `<p class="vacio">No se pudieron leer los datos. Comprueba la conexión y vuelve a abrir la app.</p>`; return; }
  ir("hoy");
}).catch(err => { console.error(err); $("#vista").innerHTML = `<p class="vacio">No se pudieron leer los datos.</p>`; });
