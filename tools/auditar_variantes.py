"""Auditoría de variantes (30/11): lee en Amazon el título y la variante elegida (color, talle, estilo, capacidad) de
cada ASIN publicado, con el mismo Chrome anónimo por CDP que envio_ar_chrome.py. Sólo lectura.

Motivo: el 30/11 aparecieron 2 de 21 pares con el color cruzado (Vortex Crossfire: ML Mossy Oak vs ASIN verde;
Osprey Tempest 30L: ML violeta vs ASIN azul). La comparación contra ML se hace aparte (comparar_variantes.py).

Corre DENTRO del contenedor chrome-claude, junto a envio_ar_chrome.py y article_log.py en /tmp:
  docker exec chrome-claude python3 /tmp/auditar_variantes.py ASIN:slug [ASIN:slug ...] > salida.jsonl
Una línea JSON por ASIN (también si falla), marcadores AUDITAR_* en stderr.
"""
import asyncio
from datetime import datetime
import json
import sys
import urllib.request

import websockets

import envio_ar_chrome as E

LEER_VARIANTE = r"""(() => {const tx=(e)=>e?(e.innerText||e.textContent||'').replace(/\s+/g,' ').trim():'';
const t=document.body.innerText;
const dims={};
document.querySelectorAll('[id^="variation_"]').forEach(d=>{const s=d.querySelector('.selection'); if(s) dims[d.id.replace('variation_','')]=tx(s);});
document.querySelectorAll('[id^="inline-twister-expanded-dimension-text-"]').forEach(d=>{dims[d.id.replace('inline-twister-expanded-dimension-text-','')]=tx(d);});
const tabla={};
document.querySelectorAll('#productOverview_feature_div tr, #productDetails_techSpec_section_1 tr, #productDetails_detailBullets_sections1 tr').forEach(r=>{
  const k=tx(r.querySelector('th, td.a-span3')), v=tx(r.querySelector('td:last-child')); if(k&&v&&k.length<40) tabla[k]=v.slice(0,120);});
return JSON.stringify({titulo:tx(document.getElementById('productTitle')).slice(0,300), dims, tabla,
 opciones:document.querySelectorAll('#twister li, #twister-plus-inline-twister li, [id^="inline-twister-row-"] li').length,
 captcha:/captcha|Enter the characters you see/i.test(t),
 lang:(document.documentElement.lang||'').toLowerCase(),
 intersticial:/Click the button below to continue shopping/i.test(t)&&!document.getElementById('productTitle')});})()"""


async def leer(c, s, asin):
    for intento in range(E.INTENTOS_INTERSTICIAL + 1):
        await c.call("Page.navigate", {"url": f"https://www.amazon.com/dp/{asin}?language=en_US"}, s)
        await asyncio.sleep(E.ESPERA_CARGA)
        r = await c.call("Runtime.evaluate", {"expression": LEER_VARIANTE, "returnByValue": True}, s,
                         timeout=E.TIMEOUT_PRODUCTO)
        if r.get("exceptionDetails"):
            raise RuntimeError(str(r["exceptionDetails"].get("text"))[:200])
        d = json.loads((r.get("result") or {}).get("value") or "{}")
        if not d.get("intersticial") or intento == E.INTENTOS_INTERSTICIAL:
            return d
        await c.call("Runtime.evaluate", {"expression": E.CONTINUAR, "returnByValue": True}, s, timeout=E.TIMEOUT_PRODUCTO)
        await asyncio.sleep(E.ESPERA_CARGA)
        await E.fijar_ingles(c, s)
    return d


async def main(args):
    pares = [a.partition(":")[::2] for a in args]
    ver = json.load(urllib.request.urlopen(E.CDP + "/json/version", timeout=10))
    async with websockets.connect(ver["webSocketDebuggerUrl"], max_size=2**24) as ws:
        c = E.Cdp(ws)
        lector = asyncio.create_task(c.run())
        ctx = (await c.call("Target.createBrowserContext", {"disposeOnDetach": True}))["browserContextId"]
        tid, s = await E.nueva_pestana(c, ctx)
        try:
            for n, (asin, slug) in enumerate(pares):
                if n and n % E.RECICLAR_CADA == 0:
                    await c.call("Target.closeTarget", {"targetId": tid}, timeout=10)
                    tid, s = await E.nueva_pestana(c, ctx)
                try:
                    d = await asyncio.wait_for(leer(c, s, asin), 90)
                except Exception as exc:  # noqa: BLE001 — se anota y se sigue con otra pestaña
                    d = {"error": f"{type(exc).__name__}: {str(exc)[:120]}"}
                    try:
                        await c.call("Target.closeTarget", {"targetId": tid}, timeout=10)
                    except Exception:  # noqa: BLE001
                        pass
                    tid, s = await E.nueva_pestana(c, ctx)
                d.update(asin=asin, slug=slug, leido=datetime.now(E.ART).isoformat(timespec="seconds"))
                print(json.dumps(d, ensure_ascii=False), flush=True)
                marca = "AUDITAR_ERROR" if d.get("error") or d.get("captcha") or not d.get("titulo") else "AUDITAR_OK"
                print(f"{d['leido']} {marca} {n + 1}/{len(pares)} {slug} {asin} dims={d.get('dims')}", file=sys.stderr, flush=True)
        finally:
            try:
                await c.call("Target.closeTarget", {"targetId": tid}, timeout=10)
                await c.call("Target.disposeBrowserContext", {"browserContextId": ctx}, timeout=10)
            except Exception:  # noqa: BLE001
                pass
            lector.cancel()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
