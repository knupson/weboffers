"""Precios de ML leídos con Chrome (24/11): lectura de la página y uso desde ml_prices."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import ml_chrome  # noqa: E402
import ml_prices  # noqa: E402

# Forma real leída de /p/MLA17332828/s el 24/11 10:20 (recortada): la primera oferta es internacional.
PAGINA = {
    "items": [
        {"item_id": "MLA4201472256", "price": 415182.71, "currency_id": "ARS", "condition": "new"},
        {"item_id": "MLA1104507026", "price": 1026899, "currency_id": "ARS", "condition": "new"},
        {"item_id": "MLA1848139213", "price": 700000, "currency_id": "ARS", "condition": "new"},
    ],
    "ofertas": [
        {"ids": ["MLA4201472256"], "cbt": True},
        {"ids": ["MLA1104507026"], "cbt": False},
        {"ids": ["MLA1848139213"], "cbt": False},
    ],
    "hayResultados": True,
}


def test_la_internacional_no_cuenta_y_gana_la_local_mas_barata():
    results, motivo = ml_chrome.interpretar([PAGINA])
    assert motivo == "ok"
    assert ml_prices.cheapest_new(results) == (700000, "MLA1848139213")


def test_oferta_sin_fila_visible_o_sin_condicion_es_falla():
    # Revisión de Codex 24/11: no se adivina si es internacional ni si es nueva.
    pagina = {**PAGINA, "ofertas": PAGINA["ofertas"][1:]}
    assert ml_chrome.interpretar([pagina]) == (None, "oferta_sin_fila_visible")
    items = [{**PAGINA["items"][0], "condition": None}] + PAGINA["items"][1:]
    assert ml_chrome.interpretar([{**PAGINA, "items": items}])[0] is None


def test_pagina_de_otro_catalogo_o_vacia_es_falla():
    assert ml_chrome.interpretar([{**PAGINA, "catalogo": "MLA999"}], "MLA17332828")[1].startswith("pagina_de_otro_catalogo")
    assert ml_chrome.interpretar([{**PAGINA, "catalogo": "MLA17332828"}], "MLA17332828")[1] == "ok"
    assert ml_chrome.interpretar([{"items": [], "ofertas": [], "hayResultados": True}]) == (None, "sin_items")
    assert ml_chrome.interpretar([PAGINA, {"items": [], "ofertas": []}]) == (None, "pagina_siguiente_vacia")
    assert ml_chrome.interpretar([PAGINA, PAGINA]) == (None, "pagina_repetida")


def test_verificacion_o_pagina_rota_es_falla_no_ausencia():
    assert ml_chrome.interpretar([{"verificacion": True}]) == (None, "verificacion_ml")
    assert ml_chrome.interpretar([{"error": "TypeError: x"}])[0] is None
    assert ml_chrome.interpretar([PAGINA, {"verificacion": True}]) == (None, "pagina_siguiente_sin_leer")
    assert ml_chrome.interpretar([]) == (None, "sin_lectura")


def test_varias_paginas_se_unen():
    otra = {"items": [{"item_id": "MLA999", "price": 650000, "currency_id": "ARS", "condition": "new"}],
            "ofertas": [{"ids": ["MLA999"], "cbt": False}], "hayResultados": True}
    results, motivo = ml_chrome.interpretar([PAGINA, otra])
    assert motivo == "ok"
    assert ml_prices.cheapest_new(results) == (650000, "MLA999")


def escribir(tmp_path, today, items):
    (tmp_path / f"ml-chrome-{today}.json").write_text(json.dumps({"date": today, "items": items}), encoding="utf-8")


def test_chrome_results_solo_de_hoy(tmp_path):
    escribir(tmp_path, "2026-11-23", {"MLA1": {"results": []}})
    assert ml_prices.chrome_results("MLA1", tmp_path, "2026-11-24") is None
    escribir(tmp_path, "2026-11-24", {"MLA1": {"results": [{"price": 1}]}, "MLA2": {"results": None, "motivo": "verificacion_ml"}})
    assert ml_prices.chrome_results("MLA1", tmp_path, "2026-11-24") == [{"price": 1}]
    assert ml_prices.chrome_results("MLA3", tmp_path, "2026-11-24") is None
    with pytest.raises(ValueError, match="verificacion_ml"):
        ml_prices.chrome_results("MLA2", tmp_path, "2026-11-24")


def test_fetch_items_usa_chrome_antes_que_la_api(tmp_path, monkeypatch):
    today = ml_prices.datetime.now(ml_prices.ART).date().isoformat()
    escribir(tmp_path, today, {"MLA17332828": {"results": ml_chrome.interpretar([PAGINA])[0]}})
    monkeypatch.setenv("ML_PRICES_PATH", str(tmp_path / "ml-prices.json"))
    monkeypatch.setattr(ml_prices, "get_json", lambda *a, **k: pytest.fail("no debe llamar a la API"))
    assert ml_prices.cheapest_new(ml_prices.fetch_items("MLA17332828")) == (700000, "MLA1848139213")


def test_sin_sesion_ml_corta_con_codigo_2(monkeypatch, capsys):
    # 28/11: si ningún perfil tiene la sesión de ML no se lee en otro perfil; se corta como una verificación.
    import asyncio

    async def sin_sesion(cids, items):
        raise ml_chrome.SinSesionML()
    monkeypatch.setattr(ml_chrome, "sesion", sin_sesion)
    assert asyncio.run(ml_chrome.main(["MLA17332828"])) == 2
    assert json.loads(capsys.readouterr().out)["items"] == {}


def test_solo_paginas_de_usuario_abren_pestanas():
    assert ml_chrome._es_pagina_de_usuario({"type": "page", "url": "https://www.mercadolibre.com.ar/"})
    assert not ml_chrome._es_pagina_de_usuario({"type": "page", "url": "chrome-extension://abc/x.html"})
    assert not ml_chrome._es_pagina_de_usuario({"type": "service_worker", "url": "https://x"})


def test_nueva_pestana_usa_solo_la_que_abrio_el_abridor(monkeypatch):
    # Revisión del 28/11: una pestaña ajena que aparece a la vez (Ctrl+T, otra sesión) no se toma ni se cierra.
    import asyncio

    class CdpFalso:
        def __init__(self):
            self.targets = [{"targetId": "A", "type": "page", "url": "https://www.mercadolibre.com.ar/"}]

        async def call(self, method, params=None, session=None, timeout=30):
            if method == "Target.getTargets":
                return {"targetInfos": list(self.targets)}
            if method == "Target.attachToTarget":
                return {"sessionId": "s-" + params["targetId"]}
            if method == "Network.getCookies":
                return {"cookies": [{"name": "ssid", "value": "x"}, {"name": "orguseridp", "value": "1"}]}
            if method == "Runtime.evaluate" and params["expression"] != "1":
                self.targets += [{"targetId": "AJENA", "type": "page", "url": "chrome://newtab/"},
                                 {"targetId": "MIA", "type": "page", "url": "about:blank", "openerId": "A"}]
                return {"result": {"value": True}}
            return {}

    monkeypatch.setattr(ml_chrome, "_abridor", None)
    monkeypatch.setattr(ml_chrome, "_propias", set())
    tid, s = asyncio.run(ml_chrome.nueva_pestana(CdpFalso(), None))
    assert (tid, s) == ("MIA", "s-MIA")
    assert ml_chrome._propias == {"MIA"}


@pytest.mark.parametrize("cacheado", [False, True])
@pytest.mark.parametrize("url,cerrar", [
    ("https://www.mercadolibre.com.ar/p/MLA123/s", True),
    ("https://www.mercadolibre.com.ar/", False),
    ("https://otro.com/p/MLA123/s", False),
])
def test_abridor_colgado_se_salta(monkeypatch, capsys, cacheado, url, cerrar):
    import asyncio

    class CdpFalso:
        def __init__(self):
            self.cerradas, self.detach = [], []

        async def call(self, method, params=None, session=None, timeout=30):
            if method == "Target.getTargets":
                return {"targetInfos": [
                    {"targetId": "COLGADA", "type": "page", "url": url},
                    {"targetId": "SANA", "type": "page", "url": "https://www.mercadolibre.com.ar/"},
                ]}
            if method == "Target.attachToTarget":
                return {"sessionId": params["targetId"]}
            if method == "Network.getCookies":
                return {"cookies": [{"name": n, "value": "1"} for n in ml_chrome.COOKIES_SESION_ML]}
            if method == "Runtime.evaluate":
                assert params["expression"] == "1"
                assert timeout <= 5
                if session == "COLGADA":
                    raise TimeoutError("renderer colgado")
                return {"result": {"value": 1}}
            if method == "Target.detachFromTarget":
                self.detach.append(params["sessionId"])
                if params["sessionId"] == "COLGADA":
                    assert timeout <= 5
                    raise TimeoutError("detach colgado")
            if method == "Target.closeTarget":
                assert timeout <= 5
                self.cerradas.append(params["targetId"])
            return {}

    c = CdpFalso()
    monkeypatch.setattr(ml_chrome, "_abridor", "COLGADA" if cacheado else None)
    monkeypatch.setattr(ml_chrome, "_propias", set())
    assert asyncio.run(ml_chrome.buscar_abridor(c)) == "SANA"
    assert c.cerradas == (["COLGADA"] if cerrar else [])
    assert "COLGADA" in c.detach
    assert ml_chrome._abridor == "SANA"
    err = capsys.readouterr().err
    assert f"ML_CHROME_PESTANA_COLGADA target=COLGADA url={url}" in err
    assert ("ML_CHROME_PESTANA_CERRADA" in err) == cerrar


def test_timeout_cdp_tiene_metodo_y_plazo():
    import asyncio

    class WsFalso:
        async def send(self, msg):
            pass

    with pytest.raises(TimeoutError, match="CDP Runtime.evaluate sin respuesta en 0.001s"):
        asyncio.run(ml_chrome.Cdp(WsFalso()).call("Runtime.evaluate", timeout=.001))


def test_reconexiones_agotadas_marcan_pendientes(monkeypatch, capsys):
    import asyncio
    from datetime import datetime

    class CdpFalso:
        async def call(self, *args, **kwargs):
            raise TimeoutError("CDP Runtime.evaluate sin respuesta en 5s")

    leido = datetime.now(ml_chrome.ART).isoformat(timespec="seconds")
    previo = {"results": [], "motivo": "ok", "paginas": 1, "leido": leido}

    async def falla(cids, items):
        items["MLA1"] = previo
        await CdpFalso().call("Runtime.evaluate")

    monkeypatch.setattr(ml_chrome, "sesion", falla)
    monkeypatch.setattr(ml_chrome, "ESPERA_RECONEXION", 0)
    assert asyncio.run(ml_chrome.main(["MLA1", "MLA2", "MLA3"])) == 1
    items = json.loads(capsys.readouterr().out)["items"]
    assert items["MLA1"] == previo
    for cid in ("MLA2", "MLA3"):
        assert items[cid] == {"results": None, "motivo": "chrome_falla", "paginas": 0,
                              "leido": items[cid]["leido"]}
        fecha = datetime.fromisoformat(items[cid]["leido"])
        assert fecha.date() == datetime.now(ml_chrome.ART).date()
        assert fecha.utcoffset() == ml_chrome.ART.utcoffset(None)
        assert fecha.microsecond == 0


def test_reconexion_no_duerme_pasado_el_tope_e_imprime_lo_leido(monkeypatch, capsys):
    # 09/12: la espera creciente (20/80/180 s) no puede comerse los 90 s entre el TOPE y el KILL externo.
    import asyncio
    sesiones = []

    async def falla(cids, items):
        sesiones.append(list(cids))
        items["MLA1"] = {"results": [], "motivo": "ok", "paginas": 1, "leido": "x"}
        raise TimeoutError("CDP Target.createTarget sin respuesta en 30s")

    monkeypatch.setattr(ml_chrome, "sesion", falla)
    monkeypatch.setattr(ml_chrome, "ESPERA_RECONEXION", 1000)
    monkeypatch.setattr(ml_chrome, "TOPE", 0.05)
    monkeypatch.setattr(ml_chrome, "INICIO", ml_chrome.time.monotonic())
    inicio = ml_chrome.time.monotonic()
    assert asyncio.run(ml_chrome.main(["MLA1", "MLA2"])) == 3
    assert ml_chrome.time.monotonic() - inicio < 5
    assert len(sesiones) == 1
    salida = capsys.readouterr()
    assert json.loads(salida.out)["items"]["MLA1"]["motivo"] == "ok"
    assert "ML_CHROME_TOPE" in salida.err


def test_timeout_catalogo_conserva_leido(monkeypatch):
    import asyncio
    from datetime import datetime

    async def timeout(*args):
        raise TimeoutError()

    monkeypatch.setattr(ml_chrome, "leer_catalogo", timeout)
    monkeypatch.setattr(ml_chrome, "PAUSA_MIN", 0)
    monkeypatch.setattr(ml_chrome, "PAUSA_MAX", 0)
    monkeypatch.setattr(ml_chrome, "INICIO", ml_chrome.time.monotonic())
    items = {}
    asyncio.run(ml_chrome.recorrer(None, None, "t", "s", ["MLA1"], items))
    assert items["MLA1"]["motivo"] == "timeout_catalogo"
    assert items["MLA1"]["leido"].startswith(datetime.now(ml_chrome.ART).date().isoformat())


def test_presupuesto_agotado_por_timeout_deja_ml_chrome_tope(monkeypatch, capsys):
    # 03/12 07:19:23: el catálogo MLA37689144 se cortó por el plazo global (asyncio.TimeoutError con el presupuesto
    # vencido) y salió código 3 sin la línea ML_CHROME_TOPE: no quedó cuántos catálogos faltaban leer.
    import asyncio

    async def lento(*args):
        ml_chrome.INICIO = ml_chrome.time.monotonic() - ml_chrome.TOPE - 1
        raise asyncio.TimeoutError()

    monkeypatch.setattr(ml_chrome, "leer_catalogo", lento)
    monkeypatch.setattr(ml_chrome, "INICIO", ml_chrome.time.monotonic())
    with pytest.raises(ml_chrome.TopeML):
        asyncio.run(ml_chrome.recorrer(None, None, "t", "s", ["MLA1", "MLA2", "MLA3"], {}))
    err = capsys.readouterr().err
    assert "motivo=presupuesto_agotado" in err
    assert "ML_CHROME_TOPE" in err and "quedan 3 sin leer" in err


def test_respuesta_real_no_se_relee_y_la_lectura_fallida_si(tmp_path, monkeypatch, capsys):
    # 19/12: MLA76153524 (razer-seiren-v3-pro-negro) quedó en verificacion_ml y nadie lo volvió a leer.
    import io
    import ml_chrome_listar
    assert ml_chrome_listar.respuesta_real({"results": []})
    assert ml_chrome_listar.respuesta_real({"results": None, "motivo": "sin_items"})
    assert ml_chrome_listar.respuesta_real({"results": None, "motivo": "pagina_de_otro_catalogo:MLA9"})
    assert not ml_chrome_listar.respuesta_real({"results": None, "motivo": "verificacion_ml"})
    assert not ml_chrome_listar.respuesta_real(None)
    hoy = ml_prices.datetime.now(ml_prices.ART).date().isoformat()
    leido = hoy + "T04:00:25-03:00"
    monkeypatch.setattr(ml_chrome_listar, "salida", lambda: tmp_path)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"generado": leido, "items": {
        "MLA1": {"results": [], "leido": leido},
        "MLA2": {"results": None, "motivo": "sin_items", "leido": leido},
        "MLA3": {"results": None, "motivo": "verificacion_ml", "leido": leido}}})))
    ml_chrome_listar.guardar()
    out = capsys.readouterr().out
    assert "ML_CHROME_RELEER n=1 (MLA3)" in out
    # Una segunda pasada que lee bien MLA3 ya no pide relectura.
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"generado": leido, "items": {
        "MLA3": {"results": [], "leido": leido}}})))
    ml_chrome_listar.guardar()
    assert "ML_CHROME_RELEER" not in capsys.readouterr().out
