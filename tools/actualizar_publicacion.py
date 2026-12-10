#!/usr/bin/env python3
"""Actualiza la situación de cada producto con el desglose del deploy."""
import argparse
from collections import Counter
from datetime import datetime
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "worker"))
import alta_state
import ml_prices
import publicacion
import worker
from requisitos import modo_actual


def log(mensaje):
    print(f"{datetime.now(publicacion.ART):%Y-%m-%d %H:%M:%S} {mensaje}", flush=True)


def _sin_lectura(output, today):
    try:
        prices = json.loads((output / "ml-prices.json").read_text(encoding="utf-8"))
        if not isinstance(prices, dict) or not isinstance(prices.get("failed", []), list):
            raise ValueError("ml-prices.json inválido")
        if prices.get("date") != today or not prices.get("failed"):
            return frozenset()
        chrome = json.loads(ml_prices.ruta_chrome(output, today).read_text(encoding="utf-8"))
        if not isinstance(chrome, dict) or not isinstance(chrome.get("items"), dict):
            raise ValueError("archivo de Chrome inválido")
        catalog = worker.load_catalog(
            worker.resolve_path(os.environ.get("CATALOG_PATH", "../data/catalog.json")),
            output / "catalog-auto.json")
        failed, salida = set(prices["failed"]), set()
        for product in catalog:
            slug = product.get("slug")
            cid = (product.get("ml") or {}).get("catalogId")
            if slug not in failed or not cid:
                continue
            if cid not in chrome["items"]:
                salida.add(slug)
                continue
            item = chrome["items"][cid]
            motivo = item.get("motivo", "")
            # 02/12 (revisor): toda duda de Chrome es «no leí» (verificacion_ml, pagina_repetida…); sólo estas dos son
            # respuesta real de ML: el catálogo sin ofertas o redirigido a otro catálogo.
            real = motivo == "sin_items" or motivo.startswith("pagina_de_otro_catalogo")
            if item.get("results") is None and not real:
                salida.add(slug)
        return frozenset(salida)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        log(f"PUBLICACION_SIN_LECTURA_DESCONOCIDA {exc}")
        return frozenset()


SALTEOS_AMAZON = frozenset({"amazon_fuera_de_rango", "sin_precio_amazon_hoy"})


def _motivo_real(desglose, output, today):
    """10/12: ML no consulta un producto que ya falló en Amazon (ml_prices.motivo_salteo_ml) y el desglose
    marca primero ml_presente. Si el «skipped» de ml-prices.json de hoy dice que fue por Amazon, ese es el motivo."""
    try:
        prices = json.loads((output / "ml-prices.json").read_text(encoding="utf-8"))
        salteos = prices.get("skipped") if isinstance(prices, dict) and prices.get("date") == today else None
    except (OSError, ValueError):
        salteos = None
    if not isinstance(salteos, dict):
        return desglose
    return {slug: ((resultado, salteos[slug], asin)
                   if resultado == "FILTRADO" and motivo.startswith("ml_") and salteos.get(slug) in SALTEOS_AMAZON
                   else (resultado, motivo, asin))
            for slug, (resultado, motivo, asin) in desglose.items()}


def actualizar(texto, output, today=None):
    """Lee y guarda bajo el mismo lock que la confirmación de altas."""
    desglose = publicacion.parse_desglose(texto)
    if not desglose:
        raise ValueError("El desglose no tiene ninguna línea PRODUCTO válida; el estado queda igual.")
    output = Path(output)
    today = today or datetime.now(publicacion.ART).date().isoformat()
    desglose = _motivo_real(desglose, output, today)

    def operation():
        estado = publicacion.cargar(output)
        nuevo, cuentas = publicacion.transicion(estado, desglose, today, modo_actual(),
                                               sin_lectura=_sin_lectura(output, today))
        publicacion.guardar(output, nuevo)
        motivos = Counter(datos[1] for slug, datos in desglose.items()
                          if estado.get(slug, {}).get("situacion") == "publicado" and datos[0] == "FILTRADO")
        for slug, item in nuevo.items():
            previo = estado.get(slug)
            if previo == item:
                continue
            antes = previo["situacion"] if previo else "ausente"
            despues = item["situacion"]
            log(f"PUBLICACION_CAMBIO {slug} {antes}->{despues} motivo={item['motivo']}")
        if cuentas["salieron"] > publicacion.ALERTA_SALIDAS:
            detalle = ",".join(f"{motivo}:{cantidad}" for motivo, cantidad in sorted(motivos.items()))
            log(f"PUBLICACION_ALERTA salieron={cuentas['salieron']} motivos={detalle}")
        totales = Counter(item["situacion"] for item in nuevo.values())
        log(f"PUBLICACION_OK publicados={totales['publicado']} "
            f"republicacion={totales['republicacion']} no_revisar={totales['no_revisar']} "
            f"salieron={cuentas['salieron']} republicados={cuentas['republicados']} "
            f"sin_lectura={cuentas['sin_lectura']}")
        return nuevo, cuentas

    return alta_state.update_state([], output / "altas.json", operation)


def main():
    import worker

    parser = argparse.ArgumentParser(description=__doc__)
    entrada = parser.add_mutually_exclusive_group(required=True)
    entrada.add_argument("--desglose", help="Archivo de desglose o - para leer stdin")
    entrada.add_argument("--verificar-estado", action="store_true", help="Valida el estado antes de arrancar la cadena")
    args = parser.parse_args()
    output = worker.resolve_path(os.environ.get("OUTPUT_PATH", "output/offers.json")).parent
    sys.stdout = worker.DailyLog(output / "logs", sys.stdout)
    sys.stderr = worker.DailyLog(output / "logs", sys.stderr)
    try:
        if args.verificar_estado:
            publicacion.cargar(output)
            log("PUBLICACION_ESTADO_OK")
            return 0
        texto = sys.stdin.read() if args.desglose == "-" else Path(args.desglose).read_text(encoding="utf-8")
        actualizar(texto, output)
    except (OSError, ValueError) as error:
        log(f"PUBLICACION_ERROR {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
