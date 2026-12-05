"""Producto del día en el canal de Telegram de Franquicia 400."""

from datetime import datetime, timedelta, timezone
import html
import urllib.parse
import json
import math
import os
from pathlib import Path
import time

import requests

import ml_prices
from amazon_prices import fresh_shipping_date


SITE = "https://ofertas.knunet.com"
ART = timezone(timedelta(hours=-3))
POST_HOURS = (12, 20)
STORES = {"US": "Amazon.com", "ES": "Amazon.es"}
DISCLOSURE = "Links de afiliado: si comprás, Amazon o Mercado Libre nos pagan una comisión y a vos te sale lo mismo."


def is_configured():
    return bool(os.environ.get("TELEGRAM_BOT_TOKEN", "").strip() and os.environ.get("TELEGRAM_CHAT_ID", "").strip())


def load_state(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"lastDate": None, "posted": []}


def save_state(path, state):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _valid_number(value):
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value) and value > 0


def _has_amazon_estimate(product):
    """Exige un estimado vigente en ARS calculado con las mismas condiciones que el sitio (`amazonArs`)."""
    return _valid_number(product.get("amazonArs"))


def is_comparable(product, now=None):
    """Misma regla que isComparable en src/lib/data.ts: verificado, con ASIN, precio en ML y estimado de Amazon."""
    asin = product.get("asin")
    ml = product.get("ml")
    today = (now or datetime.now(timezone.utc)).astimezone(ART).date()
    usd = product.get("amazonUsd")
    return bool(
        product.get("verified") is True
        and bool(product.get("image"))
        and isinstance(asin, str)
        and asin.strip()
        and isinstance(ml, dict)
        and _valid_number(ml.get("price"))
        and ml.get("checked") == today.isoformat()
        and _has_amazon_estimate(product)
        and _valid_number(usd) and 100 <= usd <= 400
        and product.get("amazonSource") == "amazon"
        and product.get("amazonChecked") == today.isoformat()
        and product.get("shipsToArToday") is not False
        # REGLA 0 (03/11): sin envío gratis a Argentina confirmado no se publica, igual que en el sitio.
        and (product.get("shipsToAr") or {}).get("freeShipping") is True
        and fresh_shipping_date((product.get("shipsToAr") or {}).get("checked"), today)
    )


def pick(catalog, posted, now=None):
    """El próximo producto comparable que no salió todavía; con foto primero. Al agotarse, vuelve a empezar."""
    candidates = [p for p in catalog if is_comparable(p, now)]
    fresh = [p for p in candidates if p["slug"] not in posted] or candidates
    fresh.sort(key=lambda p: p.get("image") is None)
    return fresh[0] if fresh else None


def _verdict_for_product(product):
    ml = product.get("ml")
    ml_price = ml.get("price") if isinstance(ml, dict) else None
    amazon_ars = product.get("amazonArs")
    if _valid_number(ml_price) and _valid_number(amazon_ars):
        free_shipping = (product.get("shipsToAr") or {}).get("freeShipping")
        return ml_prices.verdict_from_ars(ml_price, amazon_ars, free_shipping)
    return product.get("verdict") if product.get("verdict") in ("amazon", "ml") else "ml"


# 13/11: UTMs comunes de la difusión automática: utm_medium=social, campaña fija por tipo de pieza y el detalle
# (slug o id del Reel) en utm_content, para sumar por campaña en Umami. Antes: utm_medium=canal (hasta el 13/11).
def utm_url(path, source, campaign, content):
    query = urllib.parse.urlencode({"utm_source": source, "utm_medium": "social", "utm_campaign": campaign,
                                    "utm_content": content})
    return f"{SITE}{path}?{query}"


def caption(product):
    url = utm_url(f"/productos/{product['slug']}/", "telegram", "producto-diario", product["slug"])
    ml = product.get("ml")
    lines = [f"<b>{html.escape(product['name'])}</b>", html.escape(product["summary"]), ""]
    if ml:
        precio = f"${ml['price']:,.0f}".replace(",", ".")
        lines.append(f"En Argentina: <b>{precio}</b> en Mercado Libre.")
        verdict = _verdict_for_product(product)
        if verdict == "amazon":
            lines.append(f"Traerlo de {STORES.get(product['store'], 'Amazon')} sale menos puesto en tu casa.")
        elif verdict == "sin_envio":
            lines.append("Traerlo de Amazon saldría menos, pero no confirmamos el envío a Argentina.")
        else:
            lines.append("Traerlo de Amazon no te ahorra: conviene comprarlo acá, llega en días.")
    else:
        lines.append(f"En {STORES.get(product['store'], 'Amazon')}. Mirá cuánto te sale puesto en tu casa:")
    lines += ["Comparación completa y links:", url, "", f"<i>{DISCLOSURE}</i>"]
    return "\n".join(lines)


def photo_url(product):
    """JPEG público de la foto. 20/11: 37 de 160 publicados no tenían /products/<slug>.jpg (sólo .webp) y el
    sendPhoto de samsung-t9 dio 400 el 19/11 20:01; para esos se usa la vista previa /og/<slug>.jpg del build."""
    jpg = SITE + product["image"].replace(".webp", ".jpg")
    try:
        if requests.head(jpg, timeout=10, allow_redirects=True).status_code == 200:
            return jpg
    except requests.RequestException:
        pass
    og = f"{SITE}/og/{product['slug']}.jpg"
    print(f"TELEGRAM_FOTO_OG {product['slug']} sin {jpg}", flush=True)
    return og


def _download(url):
    """Bytes del JPEG para subirlo a Telegram. 04/12: la Yeti GX dio 400 «failed to get HTTP URL content» en cada
    turno de 12:01 a 23:01 con /og/logitech-g-yeti-gx.jpg respondiendo 200 (JPEG 1200x630) a curl; subir el archivo
    evita que Telegram tenga que bajarlo. Si no se puede bajar, se cae a mandar la URL como antes."""
    try:
        resp = requests.get(url, timeout=20)
        tipo = resp.headers.get("content-type", "")
        if resp.status_code == 200 and tipo.startswith("image/") and resp.content:
            return resp.content
        motivo = f"{resp.status_code} {tipo}"
    except requests.RequestException as exc:
        motivo = type(exc).__name__
    print(f"TELEGRAM_FOTO_SIN_DESCARGA {url} {motivo}; se manda la URL", flush=True)
    return None


_sleep = time.sleep
# 27/11: el 27/11 12:01:06 un ConnectionResetError(104) dejó el turno de las 12 sin salir hasta el ciclo siguiente.
# Se reintenta lo que seguro no llegó: corte de conexión, ConnectTimeout y 5xx. ReadTimeout no (el mensaje pudo
# haber salido y se duplicaría) ni 4xx (error de validación, reintentar da lo mismo).
RETRY_WAITS = (2, 5)


def _post(url, data, files=None):
    for attempt, wait in enumerate(RETRY_WAITS + (None,), start=1):
        try:
            resp = requests.post(url, data=data, files=files, timeout=60)
        except requests.exceptions.ReadTimeout:
            raise
        except (requests.exceptions.ConnectionError, requests.exceptions.ConnectTimeout) as exc:
            if wait is None:
                raise
            print(f"TELEGRAM_REINTENTO {attempt}/{len(RETRY_WAITS) + 1} {type(exc).__name__} espera={wait}s", flush=True)
            _sleep(wait)
            continue
        if not resp.ok:
            # 20/11: el 400 del 19/11 20:01 no dejó la descripción de Telegram en el log.
            print(f"TELEGRAM_RESPUESTA {resp.status_code} {resp.text[:300]}", flush=True)
            if resp.status_code >= 500 and wait is not None:
                print(f"TELEGRAM_REINTENTO {attempt}/{len(RETRY_WAITS) + 1} HTTP{resp.status_code} espera={wait}s",
                      flush=True)
                _sleep(wait)
                continue
        resp.raise_for_status()
        return resp


def send(product):
    token = os.environ["TELEGRAM_BOT_TOKEN"].strip()
    chat = os.environ["TELEGRAM_CHAT_ID"].strip()
    text = caption(product)
    # 20/11: el 19/11 21:01 sendPhoto dio ReadTimeout con 20 s; Telegram baja la foto antes de responder.
    if product.get("image"):
        url = photo_url(product)
        data = {"chat_id": chat, "caption": text, "parse_mode": "HTML"}
        photo = _download(url)
        if photo is None:
            data["photo"] = url
            _post(f"https://api.telegram.org/bot{token}/sendPhoto", data)
        else:
            _post(f"https://api.telegram.org/bot{token}/sendPhoto", data,
                  files={"photo": (url.rsplit("/", 1)[-1], photo, "image/jpeg")})
    else:
        _post(f"https://api.telegram.org/bot{token}/sendMessage",
              {"chat_id": chat, "text": text, "parse_mode": "HTML"})


def maybe_post(catalog, state_path, now=None, publicados=None):
    """Publica un producto en cada horario de POST_HOURS (Argentina). Devuelve el slug publicado o None.

    publicados: slugs con situacion «publicado» en output/publicacion.json. 04/12 12:01: salió la Yeti GX, un alta
    confirmada a las 07:31 que no se desplegó (ALTA_SIN_DEPLOY 07:35); el sitio no tenía su foto y sendPhoto dio 400.
    publicacion.json se escribe después de DEPLOY_OK, así que «publicado» quiere decir que la ficha está en el sitio.
    None sólo lo usan los tests que no prueban este filtro; worker.run_once siempre lo pasa."""
    if not is_configured():
        return None
    if publicados is not None:
        fuera = sorted(p["slug"] for p in catalog if p.get("slug") not in publicados and is_comparable(p, now))
        if fuera:
            print(f"TELEGRAM_NO_PUBLICADOS {len(fuera)} {','.join(fuera[:10])}", flush=True)
        catalog = [p for p in catalog if p.get("slug") in publicados]
    now = (now or datetime.now(timezone.utc)).astimezone(ART)
    today = now.date().isoformat()
    slots = [h for h in POST_HOURS if now.hour >= h]
    if not slots:
        return None
    slot = f"{today}T{slots[-1]:02d}"
    state = load_state(state_path)
    pending = state.get("attempt")
    if pending:
        # Sin un identificador confirmado no podemos verificar el envío: consumimos ese turno.
        print(f"TELEGRAM_INCIERTO {pending['slug']}", flush=True)
        state["lastSlot"] = max(state.get("lastSlot", ""), pending["slot"])
        state["attempt"] = None
        save_state(state_path, state)
    # Estado viejo (sólo lastDate): el turno de las 12 de ese día ya salió.
    last = state.get("lastSlot") or (f"{state['lastDate']}T{POST_HOURS[0]:02d}" if state.get("lastDate") else "")
    if last >= slot:
        return None
    product = pick(catalog, state.get("posted", []), now)
    if product is None:
        # 11/11: el 10/11 el turno de las 12 salió a las 15:01 sin una línea en el log que dijera por qué.
        print(f"TELEGRAM_SIN_COMPARABLES slot={slot} catalogo={len(catalog)}", flush=True)
        return None
    state["attempt"] = {"estado": "intentando", "slug": product["slug"], "slot": slot}
    save_state(state_path, state)
    print(f"intentando {product['slug']} {slot}", flush=True)
    try:
        send(product)
    except (TimeoutError, requests.exceptions.ReadTimeout):
        raise  # el mensaje pudo haber salido: queda como intento incierto y no se repite
    except Exception:
        # Error claro de la API o sin conexión: no salió, se borra el intento y se reintenta en el ciclo siguiente.
        state["attempt"] = None
        save_state(state_path, state)
        raise
    state["attempt"] = None
    state["lastDate"] = today
    state["lastSlot"] = slot
    state["posted"] = (state.get("posted", []) + [product["slug"]])[-200:]
    save_state(state_path, state)
    print(f"Telegram: publicado {product['slug']}.", flush=True)
    return product["slug"]
