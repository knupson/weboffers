"""Alta en dos fases: pares validados quedan pendientes del envío gratis a AR.

Sólo tools/confirmar_altas.py los promueve con evidencia de Chrome del día y
precio USD 100–400. No modifica las altas existentes ni publica pendientes.
"""
from datetime import datetime, timedelta, timezone
import json
import io
import os
from pathlib import Path
import sys
import time
from urllib.parse import urlsplit

import requests
from PIL import Image

import amazon_prices
from catalog import load_catalog, read_catalog
import ml_prices
import publish
import publicacion
from alta_state import read_json, rejected_asins, duplicate, update_state
from refresh_lock import locked_refresh
from article_log import alta_line
from buscar_log import BuscarLog, line, BuscarStop, check_stop

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools import discover_products as discovery, match_candidates as matching
from tools.apply_candidates import validate_and_build_entries
from tools.fetch_photos import to_webp, ALLOWED_HOSTS
from tools import crecer_desde_ml
from tools.identifier_gate import strong_identifier_match

ART = timezone(timedelta(hours=-3))


class PacedScraper:
    """Cuenta también reintentos y categorías; corta antes de agotar el presupuesto."""
    def __init__(self, limit, journal=None, progress=None):
        self.limit = max(0, limit)
        self.pages = 0
        self.valid = 0
        self.failures = 0
        self.journal, self.progress = journal, progress

    def pause(self, seconds):
        check_stop()
        deadline = os.getenv("BUSCAR_DEADLINE")
        if deadline:
            seconds = min(seconds, max(0, float(deadline) - time.time()))
        time.sleep(seconds)
        check_stop()

    def get(self, url, **kwargs):
        for attempt in range(2):
            check_stop()
            if self.pages >= self.limit:
                raise discovery.PageBudgetExhausted()
            if self.pages:
                self.pause(amazon_prices.PAUSE_SECONDS)
            amazon_prices.charge_pages(1)
            self.pages += 1
            try:
                response = requests.get(url, **kwargs)
                response.raise_for_status()
                payload = response.json() or {}
                if isinstance(payload, dict) and not payload.get("error") and any(isinstance(payload.get(k), list) for k in ("items", "results", "categories")):
                    lists = [payload[k] for k in ("items", "results", "categories") if isinstance(payload.get(k), list)]
                    if any(not isinstance(item, dict) for items in lists for item in items):
                        raise ValueError("Lista del scraper con elementos inválidos")
                    count = sum(map(len, lists))
                    self.valid += bool(count)
                    self.failures += not bool(count)
                    self.page_line(url, kwargs, attempt, "valida" if count else "vacia", count)
                    return response
                raise ValueError("Respuesta sin listas de resultados")
            except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError) as exc:
                self.failures += 1
                self.page_line(url, kwargs, attempt, type(exc).__name__, 0, str(exc))
                if attempt:
                    raise
            if attempt == 0:
                self.pause(amazon_prices.BACKOFF_SECONDS)
        self.failures += 1
        return response

    def page_line(self, url, kwargs, attempt, status, count, reason=""):
        line("AMAZON_PAGINA", n=self.pages, url=url, params=kwargs.get("params"),
             estado=status, motivo=reason or "respuesta_valida", intento=attempt + 1, items=count,
             pausa_s=amazon_prices.BACKOFF_SECONDS if status not in ("valida", "vacia") and not attempt else 0)
        if self.journal:
            self.journal.append("pagina", str(self.pages), status, reason or "respuesta_valida",
                                url=url, params=kwargs.get("params"), items=count, attempt=attempt + 1)
        if self.progress:
            self.progress()


# 17/11: las fotos van sobre fondo oscuro en el carrusel, las historias y el Reel; brand/reel/recorte.py borra el
# fondo blanco conectado con el borde y aborta si el borde no queda transparente. Mismo criterio que recorte.py
# (ALFA_TRANSPARENTE, CLARO, CROMA, MIN_BORDE): un píxel del borde es fondo si es transparente o blanco neutro.
# Con pictures[0] a ciegas entraron fotos en caja o de ambiente (37 de public/products/ no se podían recortar el
# 17/11, entre ellas el aviso de la app LEGO Builder publicado como foto del 71869).
FOTO_ALFA_TRANSPARENTE = 16
FOTO_CLARO = 250
FOTO_CROMA = 12
FOTO_MIN_BORDE = 0.80
# 17/11, medido con 17 fotos de las 8 fichas corregidas (6 buenas, 11 malas, clasificadas a ojo): una caja, un recuadro
# o una infografía es un bloque no blanco que llena casi todo su rectángulo. Con 0,85 se frenaron 3 de las 11 malas
# (infografía Godox 0,96, caja gt3 0,87, collage 71860 0,98) y ninguna buena (la más alta, 0,65). Las otras 8 malas
# (caja pegada al producto, texto o flechas finas) no se distinguen así.
FOTO_MAX_LLENADO = 0.85
FOTO_LLENADO_LADO = 300  # se mide sobre una miniatura
FOTO_LLENADO_CLARO = 235
FOTO_LLENADO_CROMA = 15
FOTO_LLENADO_BLOQUE = 0.05  # sólo cuentan los bloques cuyo rectángulo ocupa más del 5 % de la foto


class FotoSinFondoLimpio(ValueError):
    """La ficha de ML tiene fotos, pero ninguna tiene el borde transparente o blanco: el alta va a revisión."""


def borde_limpio(data):
    """Fracción del borde que recorte.py deja transparente (transparente o blanco neutro)."""
    with Image.open(io.BytesIO(data)) as img:
        img = img.convert("RGBA")
        w, h = img.size
        px = img.load()
    borde = {(x, y) for x in range(w) for y in (0, h - 1)} | {(x, y) for y in range(h) for x in (0, w - 1)}

    def fondo(r, g, b, a):
        return a <= FOTO_ALFA_TRANSPARENTE or (min(r, g, b) >= FOTO_CLARO and max(r, g, b) - min(r, g, b) <= FOTO_CROMA)
    return sum(fondo(*px[p]) for p in borde) / len(borde)


def llenado_rectangular(data):
    """Máximo, entre los bloques no blancos grandes, de píxeles del bloque / área de su rectángulo (1 = caja llena)."""
    with Image.open(io.BytesIO(data)) as img:
        img = img.convert("RGB")
        img.thumbnail((FOTO_LLENADO_LADO, FOTO_LLENADO_LADO))
        w, h = img.size
        px = img.load()
    fg = bytearray(w * h)
    for y in range(h):
        for x in range(w):
            r, g, b = px[x, y]
            fg[y * w + x] = not (min(r, g, b) >= FOTO_LLENADO_CLARO and max(r, g, b) - min(r, g, b) <= FOTO_LLENADO_CROMA)
    seen = bytearray(w * h)
    mejor = 0.0
    for inicio in range(w * h):
        if not fg[inicio] or seen[inicio]:
            continue
        seen[inicio] = 1
        pila, pixeles = [inicio], 0
        x0 = x1 = inicio % w
        y0 = y1 = inicio // w
        while pila:
            i = pila.pop()
            pixeles += 1
            x, y = i % w, i // w
            x0, x1, y0, y1 = min(x0, x), max(x1, x), min(y0, y), max(y1, y)
            for j in ((i + 1) if x + 1 < w else -1, (i - 1) if x else -1, (i + w) if y + 1 < h else -1, (i - w) if y else -1):
                if j >= 0 and fg[j] and not seen[j]:
                    seen[j] = 1
                    pila.append(j)
        area = (x1 - x0 + 1) * (y1 - y0 + 1)
        if area > FOTO_LLENADO_BLOQUE * w * h:
            mejor = max(mejor, pixeles / area)
    return mejor


def fetch_photo(entry, output, primero=None):
    """Recorre las fotos de la ficha de ML en orden y guarda la primera con fondo limpio o recortable.

    29/11: «primero» es una foto elegida a mano (fila de revisión con fotoUrl, otra ficha de ML del mismo
    producto) para cuando la ficha sólo tiene fotos con caja. Se prueba antes, con el mismo filtro y host."""
    product = ml_prices.get_json(f"/products/{entry['ml']['catalogId']}")
    ml_prices.pause()
    urls = []
    for picture in ([{"url": primero}] if primero else []) + (product.get("pictures") or []):
        parsed = urlsplit(picture.get("url") or "")
        if parsed.scheme == "https" and parsed.netloc in ALLOWED_HOSTS:
            urls.append(picture["url"])
    if not urls:
        return False
    probadas = []
    for url in urls:
        response = requests.get(url, timeout=30)
        response.raise_for_status()
        data = to_webp(response.content)
        fraccion = borde_limpio(data)
        if fraccion < FOTO_MIN_BORDE:
            probadas.append(f"{url}=borde:{fraccion:.2f}")
            continue
        llenado = llenado_rectangular(data)
        if llenado >= FOTO_MAX_LLENADO:
            probadas.append(f"{url}=caja:{llenado:.2f}")
            continue
        dest = Path(output) / "products" / f"{entry['slug']}.webp"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        with Image.open(io.BytesIO(data)) as image:
            image = image.convert("RGBA")
            fondo = Image.new("RGB", image.size, "white")
            fondo.paste(image, mask=image.split()[3])
            fondo.save(dest.with_suffix(".jpg"), "JPEG", quality=90)
        entry.update(image=f"/products/{entry['slug']}.webp", imageSource=url)
        return True
    raise FotoSinFondoLimpio(f"ninguna de {len(urls)} fotos con borde limpio y sin caja: " + " ".join(probadas))


def mismo_producto(row, existente):
    """Misma marca, algún código de modelo en común y misma capacidad (o ninguna informada)."""
    nombre_a = " ".join(filter(None, [row.get("name"), row.get("amazonTitle")]))
    nombre_b = " ".join(filter(None, [existente.get("name"), existente.get("amazonTitle")]))
    if not nombre_a or not nombre_b:
        return False
    if matching.brand_key(row.get("brand") or "") != matching.brand_key(existente.get("brand") or ""):
        return False
    if not (matching.model_tokens(nombre_a) & matching.model_tokens(nombre_b)):
        return False
    cap_a, cap_b = matching.quantities(nombre_a).get("gb", set()), matching.quantities(nombre_b).get("gb", set())
    return not cap_a or not cap_b or max(cap_a) == max(cap_b)


def add_accepted(catalog, matches, output, today, journal=None):
    """Valida, obtiene la foto y persiste pendientes; nunca escribe catalog-auto."""
    output = Path(output)
    return update_state(catalog, output / "altas.json",
                        lambda: _add_accepted(catalog, matches, output, today, journal=journal))


def add_doubtful(catalog, row, output, today, journal=None):
    """10/11: un par dudoso del matcheo va a la cola de revisión (proceso 3 de Alejandro, 09/11: «Verificación
    "manual" de productos dudosos»). Antes quedaba sólo en match-results.json y dudosos_nvidia.py, que lee
    altas-revision.json, nunca lo veía (08/11: 77 dudosos sin revisar)."""
    output = Path(output)
    return update_state(catalog, output / "altas.json",
                        lambda: _add_doubtful(catalog, row, output, today, journal=journal))


def _add_doubtful(catalog, row, output, today, journal=None):
    review_path = output / "altas-revision.json"
    cutoff = (datetime.fromisoformat(today) - timedelta(days=14)).date().isoformat()
    review = {(r["asin"], r["catalogId"]): r
              for r in read_json(review_path, []) if r.get("revisionDesde", "") >= cutoff}
    pending_path = output / "altas-pendientes.json"
    pending = read_catalog(pending_path) if pending_path.exists() else []
    usd = row.get("amazonPriceUsd")
    reason = pending_rejection(row, catalog + read_json(output / "catalog-auto.json", []) + pending,
                               rejected_asins(output, today))
    if reason:
        status = ("descartado", reason)
        print(alta_line(row, "descartado", reason, {"precio": usd}), flush=True)
    else:
        key = (row["asin"], row["catalogId"])
        review[key] = {**row, "amazonIds": row.get("amazonIds") or {}, "mlIds": row.get("mlIds") or {},
                       "motivoRevision": "dudoso_matcheo", "dudas": row.get("reason") or "",
                       "revisionDesde": review.get(key, {}).get("revisionDesde", today)}
        publish.write_atomic(review_path, list(review.values()))
        status = ("revision", "dudoso_matcheo")
        print(alta_line(row, "revision", "dudoso_matcheo", {"precio": usd}), flush=True)
    if journal:
        journal.append("alta", row.get("asin"), status[0], status[1], row=row)
    return status


def pending_rejection(row, catalog, rejected):
    """Controles comunes al descubrimiento y a la aprobación manual."""
    usd = row.get("amazonPriceUsd")
    if row.get("asin") in rejected:
        return "rechazado_14_dias"
    if duplicate(row, catalog):
        return "duplicado"
    if any(mismo_producto(row, p) for p in catalog if p.get("verified") is not False):
        return "modelo_duplicado"
    if not matching.positive_number(usd) or not 100 <= usd <= 400:
        return "precio_fuera_de_rango"
    if discovery.is_excluded_title(row.get("amazonTitle")) or discovery.is_excluded_title(row.get("name")):
        return "titulo_excluido"
    return None


def build_pending(row, catalog, output, today):
    """Construye la misma entrada y foto para ambas vías de alta."""
    entry = validate_and_build_entries(catalog, [row], today=today)[0]
    manual = row.get("fotoUrl")
    if not (fetch_photo(entry, output, primero=manual) if manual else fetch_photo(entry, output)):
        return None
    entry["pendienteDesde"] = today
    return entry


def _add_accepted(catalog, matches, output, today, journal=None):
    pending_path = output / "altas-pendientes.json"
    pending = read_catalog(pending_path) if pending_path.exists() else []
    review_path = output / "altas-revision.json"
    cutoff = (datetime.fromisoformat(today) - timedelta(days=14)).date().isoformat()
    # Conservar la primera fecha: redescubrir un par no renueva su vencimiento.
    review = {(row["asin"], row["catalogId"]): row
              for row in read_json(review_path, []) if row.get("revisionDesde", "") >= cutoff}
    # Releer el automático bajo el bloqueo: Chrome pudo promover durante el descubrimiento.
    catalog = catalog + read_json(output / "catalog-auto.json", []) + pending
    rejected = rejected_asins(output, today)
    added, failures = [], []

    def decide(row):
        usd = row.get("amazonPriceUsd")
        reason = pending_rejection(row, catalog + added, rejected)
        if reason:
            print(alta_line(row, "descartado", reason, {"precio": usd}), flush=True)
            return "descartado", reason
        key = (row["asin"], row["catalogId"])
        if key in review or not strong_identifier_match(row):
            review[key] = {**row, "amazonIds": row.get("amazonIds") or {},
                           "mlIds": row.get("mlIds") or {},
                           "motivoRevision": "sin_identificador_fuerte",
                           "revisionDesde": review.get(key, {}).get("revisionDesde", today)}
            publish.write_atomic(review_path, list(review.values()))
            print(alta_line(row, "revision", "sin_identificador_fuerte", {"precio": usd}), flush=True)
            return "revision", "sin_identificador_fuerte"
        try:
            entry = build_pending(row, catalog + added, output, today)
        except FotoSinFondoLimpio as exc:
            key = (row["asin"], row["catalogId"])
            review[key] = {**row, "amazonIds": row.get("amazonIds") or {},
                           "mlIds": row.get("mlIds") or {},
                           "motivoRevision": "foto_sin_fondo_limpio", "dudas": str(exc),
                           "revisionDesde": review.get(key, {}).get("revisionDesde", today)}
            publish.write_atomic(review_path, list(review.values()))
            print(alta_line(row, "revision", "foto_sin_fondo_limpio", {"precio": usd, "text": str(exc)}), flush=True)
            return "revision", "foto_sin_fondo_limpio"
        if entry is None:
            failures.append({"slug": row["slug"], "motivo": "sin_foto"})
            print(alta_line(row, "descartado", "sin_foto", {"precio": usd}), flush=True)
            return "descartado", "sin_foto"
        added.append(entry)
        publish.write_atomic(pending_path, pending + added)
        print(alta_line(row, "pendiente_envio", item={"precio": usd}), flush=True)
        return "pendiente_envio", "validado"

    for row in matches["accepted"]:
        try:
            status, reason = decide(row)
        except Exception as exc:
            failures.append({"slug": row.get("slug"), "motivo": type(exc).__name__})
            status, reason = "descartado", type(exc).__name__
            print(alta_line(row, status, reason, {"text": str(exc)}), flush=True)
        if journal:
            journal.append("alta", row.get("asin"), status, reason, row=row)
    publish.write_atomic(pending_path, pending + added)
    publish.write_atomic(review_path, list(review.values()))
    return added, failures


@locked_refresh
def maybe_grow(catalog_path, output, now=None, mep=None, force=False):
    """Diario durable por ítem; el bloqueo permite reconocer un running abandonado."""
    now = (now or datetime.now(timezone.utc)).astimezone(ART)
    output = Path(output)
    state_path = output / "catalog-auto-state.json"
    state = read_json(state_path, {})
    today = now.date().isoformat()
    journal = BuscarLog(output, today)
    if state.get("status") == "running":
        line("CATALOGO_INTERRUMPIDO", ultimoCatalogId=state.get("ultimoCatalogId"), at=state.get("at"))
        journal.append("corrida", state.get("slot", today), "interrumpida", "running_con_lock_libre", previous=state.copy())
        state.update(status="interrupted", interruptedAt=now.isoformat())
        publish.write_atomic(state_path, state)
    if not force and state.get("slot") == today and state.get("status") == "ok":
        return False
    year, week, _ = (now - timedelta(days=1)).isocalendar()
    state.update(slot=today, week=f"{year}-W{week:02d}", status="running", at=now.isoformat())
    added, failures, scraper = [], [], None
    total = 0
    fatal = False

    review_rows = read_json(output / "altas-revision.json", [])
    review_keys = {(row.get("asin"), row.get("catalogId")) for row in review_rows}
    revision_count = len(review_keys)

    def progress():
        state.update(pages=scraper.pages if scraper else len(journal.resolved("pagina")),
                     added=journal.counts[("alta", "pendiente_envio")],
                     resolvedMl=len(journal.resolved("ml")),
                     ultimoCatalogId=state.get("ultimoCatalogId"),
                     revision=revision_count)
        publish.write_atomic(state_path, state)

    progress()
    try:
        if not ml_prices.is_configured() or not matching.positive_number(mep):
            raise ValueError("Faltan credenciales de ML o cotización MEP.")
        catalog = load_catalog(catalog_path, output / "catalog-auto.json")
        pending = read_json(output / "altas-pendientes.json", [])
        amazon_prices.configure_budget(output / "amazon-prices.json", today)
        tope = os.getenv("CATALOG_AUTO_MAX_PAGES")
        scraper = PacedScraper(int(tope) if tope else 10**9, journal=journal, progress=progress)
        # Métricas de esta invocación: reanudar no arrastra fallas previas.
        existing_asins = {p.get("asin") for p in catalog + pending} | rejected_asins(output, today)
        existing_asins.update(item["asin"] for item in publicacion.cargar(output).values()
                              if item["situacion"] == "no_revisar" and item["hasta"] > today)
        decided = journal.resolved("match")
        matches = {"accepted": [], "doubtful": [], "rejected": []}
        for record in journal.records:
            if record["stage"] != "match":
                continue
            matches[record["result"]].append(record["row"])

        def on_result(status, row):
            nonlocal total, revision_count
            # Primero la cola: si muere entre cola y diario, la repetición es
            # idempotente bajo altas.lock y no vuelve a descargar la foto.
            if status == "accepted":
                new, errors = add_accepted(catalog, {"accepted": [row]}, output, today, journal=journal)
                added.extend(new)
                failures.extend(errors)
                total += 1
                if errors:
                    return False
                if journal.resolved("alta").get(row["asin"], {}).get("result") == "revision":
                    review_keys.add((row.get("asin"), row.get("catalogId")))
                    revision_count = len(review_keys)
            elif status == "doubtful":
                try:
                    if add_doubtful(catalog, row, output, today, journal=journal)[0] == "revision":
                        review_keys.add((row.get("asin"), row.get("catalogId")))
                        revision_count = len(review_keys)
                except Exception as exc:  # un dudoso que no se pudo encolar no corta la búsqueda
                    failures.append({"slug": row.get("slug"), "motivo": type(exc).__name__})
                    print(alta_line(row, "descartado", type(exc).__name__, {"text": str(exc)}), flush=True)
            matches[status].append(row)
            if sum(map(len, matches.values())) % 50 == 0:
                publish.write_atomic(output / "match-results.json", matches)
            progress()

        used_slugs = {r["slug"] for r in catalog + pending + review_rows
                      + [r["row"] for r in decided.values()] if r.get("slug")}

        def process(product):
            check_stop()
            asin = product["asin"]
            if asin in decided:
                line("BUSCAR_AMAZON", asin=asin, estado="salteado", motivo="match_resuelto_7_dias")
                return
            if product.get("ml"):
                try:
                    crecer_desde_ml.agregar_identificadores([product], journal=journal)
                except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
                    product["amazonIds"] = {}
                    line("IDENT", asin=asin, estado="error", motivo=str(exc))
                    journal.append("ident_error", asin, "error", str(exc))
            # La ficha ML descargada durante el descubrimiento también se reutiliza.
            matching.match_products([product], mep,
                catalog, on_result=on_result, journal=journal, used_slugs=used_slugs)
            if asin not in decided and asin in journal.resolved("match_error"):
                failures.append({"asin": asin, "motivo": journal.resolved("match_error")[asin]["reason"]})


        # Reanudar también el intervalo entre resolver el producto y encolarlo.
        for record in list(journal.records):
            if record["stage"] == "amazon" and record.get("product"):
                process(record["product"])
            elif record["stage"] == "ml":
                for product in record.get("pairs", []):
                    process(product)
        products = discovery.discover_products(catalog_path, output / "discovery-candidates.json",
            get=scraper.get, existing_asins=existing_asins, failures=failures,
            journal=journal, on_product=process)
        # 07/11 (Alejandro): la fuente es Amazon; ML→Amazon sólo manual (CATALOG_AUTO_DESDE_ML=1).
        if os.getenv("CATALOG_AUTO_DESDE_ML", "0") == "1" and not journal.stop_reason:
            review = read_json(output / "altas-revision.json", [])
            desde_ml = crecer_desde_ml.candidatos(existing_asins | {p["asin"] for p in products},
                {(p.get("ml") or {}).get("catalogId") for p in catalog + pending} |
                {r.get("catalogId") for r in review}, mep, get=scraper.get,
                failures=failures, state=state, journal=journal, on_product=process, progress=progress)
            publish.write_atomic(output / "discovery-desde-ml.json", desde_ml)
    except BuscarStop as exc:
        journal.stop_reason = str(exc)
        line("BUSCAR_FIN", estado="pausado", motivo=str(exc))
    except discovery.PageBudgetExhausted:
        journal.stop_reason = "limite_paginas"
        line("BUSCAR_FIN", estado="pausado", motivo="limite_paginas")
    except Exception as exc:
        failures.append({"motivo": type(exc).__name__, "detalle": str(exc)})
        fatal = True
        line("CATALOGO_ERROR", tipo=type(exc).__name__, motivo=str(exc))
    if scraper and scraper.failures:
        failures.append({"motivo": "paginas_sin_datos", "total": scraper.failures})
        fatal = fatal or scraper.failures > 0.3 * max(1, scraper.pages)
    if "matches" in locals():
        publish.write_atomic(output / "match-results.json", matches)
    # Reconciliar una vez al cerrar: altas.lock pudo podar revisiones vencidas.
    revision_count = len(read_json(output / "altas-revision.json", []))
    state["motivoFin"] = journal.stop_reason or "recorrido_completo"
    state.update(status="failed" if fatal else "ok", motivos=sorted({f["motivo"] for f in failures}))
    progress()
    amazon_prices.write_run_log(output / "amazon-prices.json", today, "catalogo", len(added), total, log_failures=failures)
    marker = "DEPLOY_FAIL" if fatal else "CATALOGO_OK"
    print(f"{marker} catálogo: pendientes={len(added)}, revision={state['revision']}, aceptados={total}, páginas={scraper.pages if scraper else 0}, fallas={len(failures)}.", flush=True)
    return True
