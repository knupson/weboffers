#!/usr/bin/env python3
"""Vigía de Franquicia 400: corre cada 15 min en la VM docker y avisa por WhatsApp SÓLO si algo falla (05/11).

Nació porque las fallas aparecían de casualidad: la VM sin internet, errores en el log del worker
que nadie leía, contenedores caídos, precios que no se actualizaban. Cada problema se avisa una vez
por día; si el aviso no sale (p. ej. sin internet) queda pendiente y se reintenta en la pasada siguiente.

Cron (VM docker, hora ART):
  */15 * * * * /usr/bin/python3 /opt/docker/blackseam/soporte/vigia_franquicia.py >> /home/claude/logs/vigia_franquicia.log 2>&1
Desde las 05:30 ART controla también el resumen de la cadena iniciada a las 03:30.
Logs: VIGIA_OK / VIGIA_AVISO <claves> / VIGIA_PENDIENTE (no se pudo mandar).
"""
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import recordatorio_franquicia as rf  # noqa: E402  (enviar, pedir, ART, MINIMO_PRODUCTOS)

ESTADO = os.path.join(HERE, "estado_vigia.json")
WORKER = "franquicia400-weboffers-worker-1"
DEPLOYER = "franquicia400-weboffers-deployer-1"
CONTENEDORES = [WORKER, DEPLOYER, "franquicia400-weboffers-amazon-ar-1", "franquicia400-weboffers-amazon-scraper-1"]
LOGS_WORKER = "/opt/docker/franquicia400/worker/output/logs"
# Líneas del log del worker que son fallas reales (no ruido esperado).
MARCAS_FALLA = re.compile(r"Falló|DEPLOY_FAIL|DEPLOY_ALERT caída|AMAZON_SCRAPER_FAIL|Traceback|corrida incompleta|MENOS_DE_100|VARIANTE_DISTINTA|TELEGRAM_INCIERTO|PUBLICACION_ALERTA|PUBLICACION_SIN_ESTADO|PUBLICACION_ESTADO_INVALIDO")
DUDOSO_PAR = re.compile(r"DUDOSO_PARA_ALEJANDRO par=(\S+)")
ML_FALLAS_TOLERADAS = 3  # "no se pudo consultar" sueltas por día antes de avisar
SIN_LATIDO_MIN = 75      # el worker imprime al menos una vez por hora
# 05/12: «/» de la VM llegó al 100 % (41 MB libres) y el build del Reel de las 19 falló sin ningún aviso.
DISCO_RUTA = "/"
DISCO_MAX_PCT = 90


MOTIVO_MAX = 400  # tope del motivo de un paso de la cadena dentro del aviso


def sh(*cmd, timeout=30):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout


def hay_internet():
    for url in ("https://api.mercadolibre.com/sites/MLA", "https://www.google.com/generate_204"):
        try:
            urllib.request.urlopen(url, timeout=10)
            return True
        except urllib.error.HTTPError:
            return True  # respondió (aunque sea 403): hay salida
        except Exception:
            continue
    return False


def ip_publica():
    with urllib.request.urlopen("https://api.ipify.org", timeout=10) as r:
        return r.read().decode().strip()


def chequear_umami_ip(sh=sh, ip=ip_publica):
    """07/11: la IP de casa cambió y Umami contaba como público las visitas propias. Avisa si vuelve a pasar."""
    try:
        code, out = sh("docker", "inspect", "umami", "--format", "{{range .Config.Env}}{{println .}}{{end}}")
    except Exception:  # noqa: BLE001
        return {}
    valores = [linea.split("=", 1)[1] for linea in (out or "").splitlines() if linea.startswith("IGNORE_IP=")]
    if code != 0 or not valores:
        return {}
    try:
        actual = ip()
    except Exception:  # noqa: BLE001
        return {}
    permitidas = {x.strip().strip('"') for x in valores[0].split(",")}
    if actual and actual not in permitidas:
        return {"umami-ip": "la IP de casa cambió y Umami volvió a contar tus visitas, actualizá IGNORE_IP"}
    return {}


def chequear_disco(disco=shutil.disk_usage, ruta=DISCO_RUTA):
    try:
        uso = disco(ruta)
    except OSError as e:
        return {"disco": f"no se pudo medir el disco {ruta} ({type(e).__name__})"}
    pct = uso.used * 100 // uso.total
    if pct > DISCO_MAX_PCT:
        libres = uso.free / 2**30
        return {"disco": f"el disco {ruta} de la VM docker está al {pct} % ({libres:.1f} GB libres); "
                         "probá «docker builder prune» y revisá qué creció"}
    return {}


def leer_json_contenedor(contenedor, ruta):
    code, out = sh("docker", "exec", contenedor, "cat", ruta)
    return json.loads(out) if code == 0 and out.strip() else None


def chequeos(ahora, **kw):
    """Devuelve {clave: texto} con cada problema; si un chequeo explota, eso también es un problema (no tumba al resto)."""
    try:
        return _chequeos(ahora, **kw)
    except Exception as e:  # noqa: BLE001
        return {"vigia-error": f"el vigía falló al revisar ({type(e).__name__}: {str(e)[:80]})"}


def _chequeos(ahora, internet=hay_internet, sh=sh, leer=leer_json_contenedor, bajar=rf.bajar, logs_dir=LOGS_WORKER, cadena_dir="/home/claude/logs",
              disco=shutil.disk_usage):
    """Devuelve {clave: texto} con cada problema encontrado ahora."""
    hoy = ahora.date().isoformat()
    problemas = chequear_disco(disco)  # antes que internet: un disco lleno rompe todo aunque no haya salida
    if (ahora.hour, ahora.minute) >= (5, 30):
        problemas.update(chequear_cadena(hoy, cadena_dir))
    if not internet():
        problemas["internet"] = "la VM docker no tiene salida a internet, revisá la ruta por defecto"
        return problemas  # sin internet el resto da falsos positivos
    problemas.update(chequear_umami_ip(sh))

    try:
        code, out = sh("docker", "ps", "--format", "{{.Names}}")
    except Exception as e:  # noqa: BLE001
        code, out = 1, ""
        problemas["docker"] = f"docker no responde ({type(e).__name__})"
    vivos = set(out.split()) if code == 0 else set()
    caidos = [c for c in CONTENEDORES if c not in vivos]
    if caidos:
        problemas["contenedores:" + ",".join(caidos)] = f"contenedores caídos: {', '.join(caidos)}"

    log = os.path.join(logs_dir, f"worker-{hoy}.log")
    lineas = open(log, encoding="utf-8", errors="replace").read().splitlines() if os.path.exists(log) else []
    for linea in lineas:
        if MARCAS_FALLA.search(linea):
            texto = linea.split(" ", 1)[-1][:160]
            # 16/11: la clave llevaba la hora y la misma falla (Telegram 12:01:03 y 13:01:01) salía como dos
            # alertas. Sin la hora es una sola; el texto dice la última vez que pasó.
            m = re.match(r"(\d\d:\d\d):\d\d (.*)", texto)
            sin_hora, cuando = (m.group(2), m.group(1)) if m else (texto, "")
            problemas["log:" + sin_hora[:80]] = f"el worker registró: {sin_hora}" + (f" (última {cuando})" if cuando else "")
    # 12/11: cada DUDOSO_PARA_ALEJANDRO salía como una falla aparte (17 pares en 4 WhatsApp de a 6). Es trabajo
    # pendiente, no una falla: un solo resumen con la cantidad de pares, cuando la cadena ya no corre y el
    # conteo dejó de crecer. Si después aparecen más, la clave cambia y sale un resumen nuevo con el total.
    dudosos = {m.group(1) for m in map(DUDOSO_PAR.search, lineas) if m}
    if dudosos and not cadena_en_curso(cadena_dir):
        # 13/11: no se afirma por qué: también llegan votos inválidos y aprobados sin categoría para aplicar.
        problemas[f"dudosos:{len(dudosos)}"] = f"{len(dudosos)} pares dudosos esperan tu revisión"
    # 26/11: las 4 fallas de ML de 04:20 (anteriores al DEPLOY_OK de 04:23) salían cada 6 h todo el día. Sólo cuentan
    # las posteriores al último DEPLOY_OK de hoy, y la clave lleva la cantidad: el mismo total no se repite en el día
    # (EVENTOS_DEL_DIA); si aparecen fallas nuevas cambia la clave y sale un aviso con el total nuevo.
    deploy_ok = ultimo_deploy_ok(hoy, cadena_dir)
    ml_fallas = [l for l in lineas if "Mercado Libre: no se pudo consultar" in l and despues_de(l, deploy_ok)]
    if len(ml_fallas) > ML_FALLAS_TOLERADAS:
        desde = f" después del deploy de las {deploy_ok[:5]}" if deploy_ok else " hoy"
        problemas[f"ml-fallas:{len(ml_fallas)}"] = (
            f"Mercado Libre: {len(ml_fallas)} consultas fallidas{desde} (ver log del worker)")
    if WORKER in vivos:
        # Desde el 05/11 el log lleva la fecha adelante («AAAA-MM-DD HH:MM:SS texto»); se aceptan los dos formatos.
        horas = (re.match(r"(?:\d{4}-\d{2}-\d{2} )?(\d\d:\d\d:\d\d) LATIDO worker$", l) for l in reversed(lineas))
        ultima = next((m.group(1) for m in horas if m), None)
        if ultima is None and ahora.hour >= 2:
            problemas["latido"] = "el worker no escribió LATIDO worker en el log de hoy"
        elif ultima is not None:
            h = datetime.datetime.combine(ahora.date(), datetime.time.fromisoformat(ultima), rf.ART)
            if (ahora - h).total_seconds() > SIN_LATIDO_MIN * 60:
                problemas["latido"] = f"el worker no da señales desde las {ultima[:5]}"

    try:
        code, out = sh("docker", "exec", DEPLOYER, "cat", f"/state/logs/deployer-{hoy}.log")
    except Exception:  # noqa: BLE001
        code, out = 1, ""
    for linea in (out.splitlines() if code == 0 else []):
        if "DEPLOY_FAIL" in linea or "DEPLOY_ALERT caída" in linea:
            problemas["deploy:" + linea[25:90]] = f"el despliegue registró: {linea[25:180]}"

    if (ahora.hour, ahora.minute) >= (4, 30):
        # Relevamiento del envío AR con Chrome (cadena 03:30): sin él no se confirman envíos (REGLA 0).
        try:
            envio = leer(WORKER, f"/app/output/ar-chrome-{hoy}.json")
        except Exception:  # noqa: BLE001
            envio = None
        items = (envio or {}).get("items") or {}
        if not items:
            problemas["envio-chrome"] = "no corrió el relevamiento del envío a Argentina con Chrome (cadena 03:30)"
        elif sum(1 for x in items.values() if isinstance(x, dict) and x.get("ships") is True) == 0:
            problemas["envio-chrome-cero"] = f"el relevamiento con Chrome no confirmó ningún envío ({len(items)} productos)"

    if (ahora.hour, ahora.minute) >= (7, 30):
        for nombre in ("ml-prices.json", "amazon-prices.json"):
            try:
                data = leer(WORKER, f"/app/output/{nombre}")
            except Exception:  # noqa: BLE001
                data = None
            if not data or data.get("date") != hoy:
                problemas["fresco:" + nombre] = f"{nombre} no tiene la fecha de hoy"
        # Fecha, mínimo de productos y sitio caído los controla `recordatorio_franquicia.py --control sitio`
        # a las 7:30 con más detalle; repetirlos acá mandaba dos WhatsApp por lo mismo (06/11).
    return problemas


HORA_LINEA = re.compile(r"(?:\d{4}-\d{2}-\d{2} )?(\d\d:\d\d:\d\d) ")


def ultimo_deploy_ok(hoy, cadena_dir):
    """Hora («HH:MM:SS») del último DEPLOY_OK de hoy en cadena-<hoy>.log, o None si no hubo."""
    try:
        lineas = open(os.path.join(cadena_dir, f"cadena-{hoy}.log"), encoding="utf-8", errors="replace").read().splitlines()
    except OSError:
        return None
    horas = [m.group(1) for m in map(HORA_LINEA.match, lineas) if m and "DEPLOY_OK" in m.string]
    return max(horas) if horas else None


def despues_de(linea, hora):
    """True si la línea es posterior a «hora»; sin hora de corte o sin hora en la línea, cuenta (no se esconde)."""
    m = HORA_LINEA.match(linea)
    return hora is None or m is None or m.group(1) > hora


def cadena_en_curso(logs_dir):
    """El archivo puede existir siempre; importa si flock está tomado."""
    try:
        import fcntl
    except ImportError:
        return False  # El host de la cadena usa Linux.
    try:
        with open(os.path.join(logs_dir, "cadena.lock"), "rb") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            fcntl.flock(lock, fcntl.LOCK_UN)
    except FileNotFoundError:
        pass
    return False


def chequear_cadena(hoy, logs_dir):
    """Lee el resumen local del host; detecta también una cadena interrumpida."""
    if cadena_en_curso(logs_dir):
        return {}
    try:
        with open(os.path.join(logs_dir, f"cadena-{hoy}.json"), encoding="utf-8") as fh:
            resumen = json.load(fh)
        if not isinstance(resumen, dict) or resumen.get("fecha") != hoy or not isinstance(resumen.get("pasos"), list):
            raise ValueError("resumen inválido")
        if any(not isinstance(p, dict) or not isinstance(p.get("paso"), str) for p in resumen["pasos"]):
            raise ValueError("pasos inválidos")
    except (OSError, ValueError, TypeError) as exc:
        return {"cadena": f"falta el resumen válido de la cadena de madrugada ({exc})"}
    problemas = {}
    if not resumen.get("fin"):
        activos = ", ".join(p["paso"] for p in resumen["pasos"] if p.get("estado") == "en_curso")
        return {"cadena-interrumpida": f"la cadena se interrumpió desde {resumen.get('inicio')}; paso en_curso={activos or 'sin paso registrado'}"}
    pasos = {p["paso"]: p for p in resumen["pasos"]}
    obligatorios = [f"verificacion:{p}" for p in ("offers", "chrome", "amazon", "ml", "fichas", "deploy", "estado")]
    obligatorios += [f"alta:{p}" for p in ("barrido_amazon", "barrido_ml", "barrido_altas", "dudosos", "chrome", "altas")]
    for nombre in dict.fromkeys(obligatorios + list(pasos)):
        paso = pasos.get(nombre, {})
        if paso.get("estado") != "ok":
            motivo = str(paso.get("motivo") or paso.get("estado") or "paso sin ejecutar")
            if len(motivo) > MOTIVO_MAX:  # 12/11: un motivo de 11.222 caracteres salió entero por WhatsApp.
                motivo = motivo[:MOTIVO_MAX - 1] + "…"
            problemas[f"cadena:{nombre}"] = f"la cadena de madrugada falló en {nombre} ({motivo})"
    return problemas


REPETIR_CADA_HORAS = 6  # 16/11 (Alejandro): la misma alerta, como mucho una vez cada 6 h mientras siga abierta.


def cargar_estado(hoy):
    try:
        estado = json.load(open(ESTADO, encoding="utf-8"))
    except Exception:
        estado = {}
    if estado.get("fecha") != hoy:
        # Lo pendiente de ayer (no enviado) se conserva. El último aviso de cada clave también: antes del 16/11
        # se olvidaba a medianoche y una falla abierta volvía a salir cada día.
        estado = {"fecha": hoy, "pendientes": estado.get("pendientes", {}),
                  "ultimo_aviso": estado.get("ultimo_aviso", {}),
                  "sin_internet_desde": estado.get("sin_internet_desde")}
    estado.setdefault("ultimo_aviso", {})
    # Estado del formato anterior (lista «avisados» del día, claves de log con hora): lo ya avisado hoy no se repite.
    for k in estado.pop("avisados", None) or []:
        estado["ultimo_aviso"].setdefault(re.sub(r"^log:\d\d:\d\d:\d\d ", "log:", k), f"{hoy}T00:00:00-03:00")
    return estado


# Alertas que salen de una línea del log del día: la línea queda aunque ya se haya resuelto, así que van una vez por día.
# 17/11: «cadena:» también: el resumen de la corrida de madrugada no cambia en el día y el aviso de
# alta:barrido_ml salía a las 05:30 y otra vez a las 11:30. Un paso que el reintento recuperó queda «ok» y no avisa.
# «cadena» cubre las tres claves de chequear_cadena: «cadena» (falta el resumen), «cadena-interrumpida» y
# «cadena:<paso>»; todas corresponden a la corrida diaria de las 03:30 (Alejandro, 17/11).
EVENTOS_DEL_DIA = ("log:", "dudosos:", "deploy:", "cadena", "ml-fallas:")


def toca_avisar(clave, estado, ahora):
    ultimo = estado["ultimo_aviso"].get(clave)
    if not ultimo:
        return True
    try:
        cuando = datetime.datetime.fromisoformat(ultimo)
    except (TypeError, ValueError):
        return True
    if clave.startswith(EVENTOS_DEL_DIA):
        return cuando.date() != ahora.date()
    return (ahora - cuando).total_seconds() >= REPETIR_CADA_HORAS * 3600


def main(ahora=None, enviar=rf.enviar):
    ahora = ahora or datetime.datetime.now(rf.ART)
    hoy = ahora.date().isoformat()
    estado = cargar_estado(hoy)
    problemas = chequeos(ahora)

    if "internet" in problemas:
        estado.setdefault("sin_internet_desde", None)
        estado["sin_internet_desde"] = estado["sin_internet_desde"] or ahora.strftime("%d/%m %H:%M")
    elif estado.get("sin_internet_desde"):
        problemas["internet-volvio"] = (f"la VM docker estuvo sin internet desde {estado['sin_internet_desde']} "
                                        f"hasta las {ahora.strftime('%H:%M')}; revisá qué no corrió")
        estado["sin_internet_desde"] = None

    nuevos = {k: v for k, v in problemas.items() if k not in estado["pendientes"] and toca_avisar(k, estado, ahora)}
    estado["pendientes"].update(nuevos)
    # Se cerró el incidente: si vuelve a pasar, avisa enseguida.
    for k in [k for k in estado["ultimo_aviso"] if k not in problemas]:
        estado["ultimo_aviso"].pop(k)
    if estado["pendientes"] and "internet" not in problemas:
        # Hasta 6 por mensaje; sólo se marcan como avisados los que salieron (el resto va en la pasada siguiente).
        lote = list(estado["pendientes"])[:6]
        texto = rf.pedir([estado["pendientes"][k] for k in lote])
        try:
            enviar(texto, f"vigia {hoy}")
            for k in lote:
                estado["ultimo_aviso"][k] = ahora.isoformat()
                estado["pendientes"].pop(k)
            print("VIGIA_AVISO", ",".join(lote))
        except SystemExit:
            print("VIGIA_PENDIENTE", len(estado["pendientes"]))
    elif "internet" in problemas:
        print("VIGIA_PENDIENTE sin internet")
    else:
        print("VIGIA_OK", hoy, ahora.strftime("%H:%M"))
    json.dump(estado, open(ESTADO, "w", encoding="utf-8"), ensure_ascii=False)
    latido("sin-internet" if "internet" in problemas else "ok")


def latido(texto):
    """Le avisa a la pi3 que este vigía está vivo (vigía externo, 05/11). La llave sólo puede escribir el latido."""
    clave = os.path.expanduser("~/.ssh/vigia_pi3")
    if not os.path.exists(clave):
        return
    try:
        subprocess.run(["ssh", "-i", clave, "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
                        "-o", "StrictHostKeyChecking=accept-new", "claude@192.168.3.254"],
                       input=texto, text=True, capture_output=True, timeout=20)
    except Exception:  # noqa: BLE001
        pass  # si no llega, el vigía externo lo detecta y avisa


if __name__ == "__main__":
    main()
