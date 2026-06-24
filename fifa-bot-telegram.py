#!/usr/bin/env -S uv run --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["anthropic>=0.40", "requests>=2.32"]
# ///
"""
Daily World Cup bot — Telegram channel (official Bot API).

Pulls hard data from authoritative sources (football-data.org for results, fixtures and
standings; Unidad Editorial feed for top scorers; YouTube for highlight links), lets Claude
write and format the message, then publishes it via the Telegram Bot API.

NOTE: the prompt and the published message are intentionally in Spanish, because the bot posts
to a Spanish-language channel. The code, comments and docs are in English.

Required environment variables:
    TELEGRAM_BOT_TOKEN   bot token (from @BotFather)
    TELEGRAM_CHAT_ID     destination chat id(s), comma-separated (user id or @channel)
    ANTHROPIC_API_KEY    your Anthropic API key
    FOOTBALL_DATA_KEY    football-data.org API key (results, fixtures, standings)
    YOUTUBE_API_KEY      (optional) YouTube Data API v3 key for highlight links
    FIFA_BOT_MODEL       (optional) model; defaults to claude-sonnet-4-6
    FIFA_BOT_TODAY       (optional) YYYY-MM-DD to render a past edition (for testing)
"""
import os
import re
import sys
import unicodedata
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests
import anthropic

MODEL = os.environ.get("FIFA_BOT_MODEL", "claude-sonnet-4-6")
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
# One or more comma-separated destinations: user ids or channels (@channel or -100...).
CHAT_IDS = [c.strip() for c in os.environ.get("TELEGRAM_CHAT_ID", "").split(",") if c.strip()]

if not TOKEN:
    sys.exit("ERROR: missing TELEGRAM_BOT_TOKEN.")
if not CHAT_IDS:
    sys.exit("ERROR: missing TELEGRAM_CHAT_ID.")

# Reference date. Defaults to today; FIFA_BOT_TODAY=YYYY-MM-DD renders a past edition.
_override = os.environ.get("FIFA_BOT_TODAY", "").strip()
if _override:
    _base = datetime.strptime(_override, "%Y-%m-%d")
else:
    _base = datetime.now(ZoneInfo("Europe/Madrid"))
today_str = _base.strftime("%A %d de %B de %Y")  # model rewrites it as a proper Spanish date

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"


def fetch_scorers_text(tiers=3, per_tier=10):
    """Authoritative top-scorers table (Marca / Unidad Editorial feed), grouped by goal
    count. Returns a text block to inject into the prompt, or None on failure."""
    try:
        r = requests.get(
            "https://api.unidadeditorial.es/sports/v1/player-total-rank"
            "/sport/01/tournament/0117/season/2025/sort/goals",
            params={"site": 2}, headers={"User-Agent": UA}, timeout=15)
        rank = r.json().get("data", {}).get("rank", [])
    except Exception:
        return None
    groups = {}
    for p in rank:
        g = p.get("goals", 0)
        if g and p.get("knownName"):
            groups.setdefault(g, []).append(f"{p['knownName']} ({p.get('teamName', '')})")
    if not groups:
        return None
    lines = []
    for g in sorted(groups, reverse=True)[:tiers]:
        names = groups[g]
        shown = ", ".join(names[:per_tier])
        if len(names) > per_tier:
            shown += ", entre otros"
        lines.append(f"{g} goles: {shown}")
    return "\n".join(lines)


_scorers = fetch_scorers_text()
if _scorers:
    SCORERS_SRC = ("Goleadores: usa EXACTAMENTE estos datos verificados (NO busques por tu "
                   "cuenta ni cambies los números), agrupados por número de goles. Formatéalos "
                   "según la plantilla del final añadiendo la bandera de cada país:\n" + _scorers)
else:
    SCORERS_SRC = ("Goleadores: la tabla de máximos goleadores ACTUALIZADA a hoy, después de los "
                   "partidos de ayer. Verifica al líder y su número con DOS fuentes; no uses tablas "
                   "de hace días. Ordena de más a menos goles.")


def fetch_matches():
    """Real World Cup matches from football-data.org (complete, verified source).
    Returns (yesterday, today) as text with scores and kickoff times, or (None, None) on
    failure. Team names come in English (the model translates them)."""
    key = os.environ.get("FOOTBALL_DATA_KEY", "").strip()
    if not key:
        return None, None
    # A "matchday" runs from the afternoon to the next early morning (the World Cup is in the
    # Americas, so kickoffs land in CEST afternoon/evening and the early hours). We shift the
    # boundary from midnight to noon: a match belongs to the matchday of (kickoff - 12h). That
    # groups an afternoon and the following early-morning matches into the same day.
    madrid = ZoneInfo("Europe/Madrid")
    base = datetime.now(madrid)
    today, yesterday = base.date(), base.date() - timedelta(days=1)
    dfrom = (base - timedelta(days=1)).strftime("%Y-%m-%d")
    dto = (base + timedelta(days=1)).strftime("%Y-%m-%d")
    try:
        r = requests.get("https://api.football-data.org/v4/competitions/WC/matches",
                         params={"dateFrom": dfrom, "dateTo": dto},
                         headers={"X-Auth-Token": key}, timeout=20)
        ms = r.json().get("matches", [])
    except Exception:
        return None, None
    yest_list, today_list = [], []
    for m in ms:
        try:
            dt = datetime.fromisoformat(m["utcDate"].replace("Z", "+00:00")).astimezone(madrid)
        except Exception:
            continue
        home = (m.get("homeTeam") or {}).get("name")
        away = (m.get("awayTeam") or {}).get("name")
        ft = (m.get("score") or {}).get("fullTime") or {}
        hs, as_ = ft.get("home"), ft.get("away")
        if not home or not away:
            continue
        matchday = (dt - timedelta(hours=12)).date()  # frontera del día a mediodía, no medianoche
        played = m.get("status") == "FINISHED" and hs is not None and as_ is not None
        if matchday == yesterday and played:
            yest_list.append(f"{home} {hs}-{as_} {away}")
        elif matchday == today:
            hhmm = dt.strftime("%H:%M")
            today_list.append(f"{home} {hs}-{as_} {away} (jugado)" if played
                              else f"{home} vs {away} ({hhmm} CEST)")
    return ("\n".join(yest_list) or None), ("\n".join(today_list) or None)


def fetch_standings():
    """Real standings for every group from football-data.org. Returns a text block (one line
    per group) or None on failure. Team names come in English (the model translates them)."""
    key = os.environ.get("FOOTBALL_DATA_KEY", "").strip()
    if not key:
        return None
    try:
        r = requests.get("https://api.football-data.org/v4/competitions/WC/standings",
                         headers={"X-Auth-Token": key}, timeout=20)
        st = r.json().get("standings", [])
    except Exception:
        return None
    lines = []
    for s in st:
        rows = s.get("table", [])
        if not rows:
            continue
        cells = []
        for row in rows:
            name = (row.get("team") or {}).get("name", "")
            gd = row.get("goalDifference", 0)
            cells.append(f"{row.get('position')}º {name} ({row.get('points')} pts, {gd:+d})")
        lines.append(f"{s.get('group', '')}: " + ", ".join(cells))
    return "\n".join(lines) or None


_standings = fetch_standings()
if _standings:
    STANDINGS_SRC = ("Clasificación REAL y actual de los grupos (úsala para la posición de España y "
                     "para cualquier comentario de clasificación; NO la deduzcas de memoria; traduce "
                     "los nombres al español):\n" + _standings)
else:
    STANDINGS_SRC = ("Consulta la clasificación real de cada grupo en una fuente antes de comentar "
                     "posiciones o quién se clasifica; no la deduzcas de memoria.")

_yesterday, _today = fetch_matches()
if _yesterday:
    YESTERDAY_SRC = ("Resultados de AYER (lista COMPLETA y verificada; no añadas ni quites partidos, no "
                     "cambies marcadores). Traduce los nombres al español (p.ej. New Zealand -> Nueva "
                     "Zelanda). Un dato real de color por partido:\n" + _yesterday)
else:
    YESTERDAY_SRC = "Resultados de AYER: partidos terminados con marcador final (confirmado por búsqueda) y un dato breve."
if _today:
    TODAY_SRC = ("Partidos de HOY (lista COMPLETA y verificada; no añadas ni quites partidos). Traduce "
                 "los nombres al español. Los marcados '(jugado)' ya terminaron; el resto, con su hora "
                 "CEST:\n" + _today)
else:
    TODAY_SRC = "Partidos de HOY: enfrentamientos con hora de inicio en CEST y fase/grupo."

# The prompt is in Spanish on purpose: it produces the Spanish message published to the channel.
PROMPT = """Eres un bot que prepara el resumen diario del Mundial de fútbol en curso. Hoy es __TODAY__ (hora de Madrid, CEST).

Busca en la web y verifica con al menos dos fuentes (web oficial FIFA y un medio deportivo grande):
1. ESPAÑA: día, hora en CEST y rival de su próximo partido, su posición actual en el grupo, y (con una búsqueda específica) una anécdota o curiosidad RECIENTE (últimas 24-48 h) del entorno de la Selección (entrenamiento, rueda de prensa, ambiente, logística, lesiones, declaraciones) en prensa deportiva fiable (Marca, AS, RFEF, Mundo Deportivo, Sport).
2. __YESTERDAY_SRC__
3. __TODAY_SRC__
4. __SCORERS_SRC__
5. __STANDINGS_SRC__

Reglas de datos:
- Marcadores y partidos: vienen de una fuente completa y verificada. Úsalos tal cual, no inventes ni cambies ningún resultado ni hora, y no añadas partidos que no estén en las listas.
- La info de clasificación (quién está eliminado o clasificado, qué necesita cada selección) es lo más interesante: inclúyela basándote SOLO en la clasificación real proporcionada arriba y en los partidos ya listados, nunca en memoria. Si la situación es matemáticamente clara (ya eliminado o ya clasificado por puntos), dilo con seguridad. Si depende de combinaciones o desempates, mantente general ("se juega el pase en la última jornada") sin afirmar detalles que no se deduzcan de los datos dados.
- Si un partido está EN JUEGO ahora mismo (en directo, sin resultado final), NO des marcador parcial ni hables de fuentes ni de incertidumbre. Trátalo como un partido más: di que está en juego y añade un comentario breve de qué se juega cada selección, igual que con los de hoy.
- Si de un bloque entero no hay datos fiables, omítelo sin más.
- Goleadores: es el dato que más cambia y donde más errores se cometen. El 🥇 es UN solo jugador, el máximo goleador actual con su cifra real de hoy; si dudas del número exacto, verifícalo otra vez antes de escribirlo. Nunca pongas un grupo de jugadores en el 🥇 ni mezcles cifras de días distintos.
- Bloque de España: dos frases factuales + un cotilleo opcional. Frase 1: cuándo juega su próximo partido (día de la semana y hora CEST) y contra quién. Frase 2: su posición en el grupo ("Va primera del Grupo H"). En estas dos NO añadas puntos, ni qué necesita, ni cómo llega el rival, ni paréntesis con la madrugada: solo el día y la hora. Todo verificado en calendario y clasificación reales. Si juega hoy, di "hoy a las...". Si España ya está eliminada, una sola frase ("España quedó eliminada en la fase de grupos.").
- Cotilleo de España (tercera línea): haz una BÚSQUEDA ESPECÍFICA de noticias recientes (últimas 24-48 h) de la concentración española y añade una o dos frases con color sobre algo REAL: un detalle del entrenamiento, una frase de rueda de prensa, una pista de alineación, una lesión, una curiosidad, el ambiente o la logística. Durante el Mundial casi siempre hay algo en la prensa deportiva (Marca, AS, RFEF, Mundo Deportivo, Sport), así que esfuérzate en encontrarlo: omitir esta línea es la excepción, no lo normal. El color sale de detalles reales: no inventes ni exageres. Estilo reportado y natural, NUNCA en primera persona ("La Selección tuvo que...", no "He visto..."). Solo omite la línea si, tras buscar, de verdad no hay nada reciente y fiable.
- Usa el nombre completo del país (Estados Unidos, no EE.UU.; Países Bajos, no Holanda). Esto es importante para emparejar después el resumen en vídeo.
- No incluyas enlaces de ningún tipo. Los enlaces a los resúmenes se añaden después automáticamente.

FORMATO EXACTO (Telegram HTML). Sigue esta plantilla al pie de la letra: misma estructura, mismos emojis, mismas líneas divisorias. Solo cambia los datos.

⚽ <b>Resumen diario Mundial 2026</b>
{Fecha de hoy, ej: Sábado 20 de junio de 2026}

🇪🇸 <b>España</b>
Juega el {día} a las {hora} CEST contra {rival}. Va {posición, ej: primera} del Grupo {X}.
{Cotilleo opcional: 1-2 frases reales con color sobre el entorno de la Selección. Omite esta línea si no hay anécdota fiable y reciente.}

───────────────────
🗓 <b>Ayer ({día y fecha de ayer, ej: viernes 19 de junio})</b>
───────────────────

{bandera1}🆚{bandera2} <b>{Equipo1} {marcador} {Equipo2}</b>
Grupo {X}. {Comentario de 1-2 frases con un detalle concreto: goleador, contexto o qué implica en la clasificación. Tono natural y con color.}

({repite el bloque por cada partido de ayer})

───────────────────
📅 <b>Hoy ({día y fecha de hoy})</b>
───────────────────

{bandera1}🆚{bandera2} <b>{Equipo1} vs {Equipo2}</b>
Grupo {X}. {hora} CEST. {Comentario de 1-2 frases: cómo llega cada selección y qué se juega.}

({repite el bloque por cada partido de hoy})

───────────────────
🥾 <b>Tabla de goleadores</b>
───────────────────

🥇 {Máximo goleador: un solo jugador} {bandera} · {N} goles — {detalle breve}
🥈 Con {N-1} goles: {lista de nombres con su bandera}
🥉 Con {N-2} goles: {lista de nombres con su bandera}

Reglas de formato:
- Usa <b>...</b> SOLO donde aparece en la plantilla: título, los tres encabezados de sección y el nombre de cada enfrentamiento. Nada más en negrita.
- Cada sección lleva una línea divisoria (─ repetido) ARRIBA y otra ABAJO de su encabezado, como en la plantilla.
- Aparte de <b>, no uses otro HTML, ni markdown, ni asteriscos. No uses los caracteres &, < o > en el texto normal (escribe "y" en vez de "&").
- Banderas y emojis como en la plantilla. Sin guiones largos. Redacción cuidada, no telegráfica.
- El mensaje completo NO debe superar los 3500 caracteres. Comentario de 1 frase por partido (2 cortas como máximo). Prioriza concisión sobre exhaustividad.
- Escribe "Turquía" (en español), no "Türkiye".

CRÍTICO: no narres tu proceso ni escribas una sola palabra de explicación. Tu respuesta debe EMPEZAR directamente por la línea ===MENSAJE=== (sin nada antes) y TERMINAR con ===FIN===. Entre medias, solo el mensaje.
===MENSAJE===
(aquí el mensaje)
===FIN===""".replace("__TODAY__", today_str).replace("__SCORERS_SRC__", SCORERS_SRC) \
    .replace("__YESTERDAY_SRC__", YESTERDAY_SRC).replace("__TODAY_SRC__", TODAY_SRC) \
    .replace("__STANDINGS_SRC__", STANDINGS_SRC)

client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from the environment
resp = client.messages.create(
    model=MODEL,
    max_tokens=4000,
    tools=[{"type": "web_search_20250305", "name": "web_search", "max_uses": 14}],
    messages=[{"role": "user", "content": PROMPT}],
)

full = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()
# Robust extraction: drop any preamble before ===MENSAJE=== and tolerate a missing ===FIN===
# (e.g. if the model ran out of tokens). If there is no start marker, send nothing.
if "===MENSAJE===" in full:
    message = full.split("===MENSAJE===", 1)[1].split("===FIN===", 1)[0].strip()
else:
    message = ""

if not message:
    sys.exit("ERROR: the model did not return a message in the expected format. Nothing sent.")


# --- DAZN highlight links (discovery + validation in Python) ---
# For each of yesterday's matches we look up its highlight on YouTube and validate it is a
# real DAZN video of the right match (DAZN author, "highlights" title, both teams present).
# Primary path: official YouTube API (YOUTUBE_API_KEY). Fallback: scraping + oEmbed.
# A URL is never invented and never blocks sending: if anything fails, the match goes linkless.
YT_API_KEY = os.environ.get("YOUTUBE_API_KEY", "").strip()
SOCS = "CAISEwgDEgk0ODE3Nzk3MjQaAmVuIAEaBgiA_LyaBg"  # cookie to bypass the consent wall
# UA is defined above (next to fetch_scorers_text).


def _norm(s):
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()


def _tokens(team):
    return [t for t in re.split(r"[^a-z]+", _norm(team)) if len(t) >= 4]


def _api_search(query):
    """Candidates via the official YouTube API: list of {id, title, author}."""
    if not YT_API_KEY:
        return []
    try:
        r = requests.get("https://www.googleapis.com/youtube/v3/search",
                         params={"key": YT_API_KEY, "part": "snippet", "q": query,
                                 "type": "video", "maxResults": 8}, timeout=15)
        if r.status_code != 200:
            return []
        out = []
        for it in r.json().get("items", []):
            vid = it.get("id", {}).get("videoId")
            sn = it.get("snippet", {})
            if vid:
                out.append({"id": vid, "title": sn.get("title", ""),
                            "author": sn.get("channelTitle", "")})
        return out
    except Exception:
        return []


_oembed_cache = {}


def _oembed(video_id):
    if video_id in _oembed_cache:
        return _oembed_cache[video_id]
    data = None
    try:
        r = requests.get("https://www.youtube.com/oembed",
                         params={"url": f"https://www.youtube.com/watch?v={video_id}",
                                 "format": "json"}, timeout=10)
        if r.status_code == 200:
            data = r.json()
    except Exception:
        data = None
    _oembed_cache[video_id] = data
    return data


def _scrape_search(query):
    """Keyless fallback: video IDs from the search HTML, enriched via oEmbed."""
    ids, seen = [], set()
    try:
        r = requests.get("https://www.youtube.com/results",
                         params={"search_query": query},
                         headers={"Cookie": f"SOCS={SOCS}", "Accept-Language": "es",
                                  "User-Agent": UA}, timeout=15)
        for vid in re.findall(r'"videoId":"([A-Za-z0-9_-]{11})"', r.text):
            if vid not in seen:
                seen.add(vid)
                ids.append(vid)
    except Exception:
        return []
    out = []
    for vid in ids[:8]:
        data = _oembed(vid)
        if data:
            out.append({"id": vid, "title": data.get("title", ""),
                        "author": data.get("author_name", "")})
    return out


def _score(text):
    """Normalized score 'x-y' found in the text, or None."""
    m = re.search(r"(\d{1,2})\s*[-–—]\s*(\d{1,2})", text)
    return f"{m.group(1)}-{m.group(2)}" if m else None


def find_highlight(team1, team2, score=None):
    """URL of the match's DAZN highlight, or None. Accepts a DAZN highlight candidate if it
    mentions both teams, OR mentions one and the score matches (covers spelling variants like
    Iraq/Irak, Curazao/Curaçao). Uses the API; falls back to the scraper."""
    t1, t2 = _tokens(team1), _tokens(team2)
    if not t1 or not t2:
        return None
    query = f"{team1} vs {team2} resumen y goles Copa Mundial 2026 DAZN"
    cands = _api_search(query) or _scrape_search(query)
    for c in cands:
        author, title = _norm(c["author"]), _norm(c["title"])
        if "dazn" not in author or not ("resumen" in title or "highlights" in title):
            continue
        has1, has2 = any(t in title for t in t1), any(t in title for t in t2)
        score_ok = score is not None and _score(title) == score
        if (has1 and has2) or ((has1 or has2) and score_ok):
            return f"https://www.youtube.com/watch?v={c['id']}"
    return None


def add_highlights(text):
    """For each finished-match block (bold 'Team1 x-y Team2'), append the 📺 line with the
    highlight link if one is found."""
    added = 0
    out = []
    for block in text.split("\n\n"):
        # Score: digits with a dash, tolerating spaces and en/em dashes (2-0, 4 - 0, 1–1).
        m = re.search(r"<b>(.+?)\s+(\d{1,2})\s*[-–—]\s*(\d{1,2})\s+(.+?)</b>", block)
        if m:
            url = find_highlight(m.group(1), m.group(4), f"{m.group(2)}-{m.group(3)}")
            if url:
                block = f'{block}\n📺 <a href="{url}">Resumen y goles</a>'
                added += 1
        out.append(block)
    return "\n\n".join(out), added


message, links_added = add_highlights(message)
print(f"Highlight links added: {links_added}")


def send(chat_id, text, parse_mode=None):
    payload = {"chat_id": chat_id, "text": text, "disable_web_page_preview": True}
    if parse_mode:
        payload["parse_mode"] = parse_mode
    return requests.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage", json=payload, timeout=30)


def split_message(text, limit=4000):
    """Split the message into chunks <= limit on blank lines (without breaking <b>...</b>,
    which always stays on a single line)."""
    parts, cur = [], ""
    for block in text.split("\n\n"):
        if cur and len(cur) + len(block) + 2 > limit:
            parts.append(cur)
            cur = block
        else:
            cur = f"{cur}\n\n{block}" if cur else block
    if cur:
        parts.append(cur)
    return parts


ok = 0
parts = split_message(message)
for cid in CHAT_IDS:
    delivered = True
    for part in parts:
        r = send(cid, part, "HTML")
        if r.status_code == 400:
            # Fallback: if Telegram rejects the HTML, send that chunk as plain text.
            r = send(cid, re.sub(r"</?b>", "", part))
        if not r.ok:
            delivered = False
            print(f"Warning: failed sending to {cid}: {r.status_code} {r.text[:200]}")
    if delivered:
        ok += 1

print(f"Sent to {ok}/{len(CHAT_IDS)} destination(s) in {len(parts)} message(s).")
if ok == 0:
    sys.exit("ERROR: not delivered to any destination.")
print(message)
