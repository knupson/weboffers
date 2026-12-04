import json
import re

import pytest

from tools import refresh_ahora


@pytest.mark.parametrize("paso", ["amazon", "ml"])
def test_refresh_forzado_con_dailylog_y_traceback(tmp_path, monkeypatch, paso):
    worker = refresh_ahora.worker
    monkeypatch.setenv("OUTPUT_PATH", str(tmp_path / "offers.json"))
    monkeypatch.setenv("AMAZON_PRICES_PATH", str(tmp_path / "amazon-prices.json"))
    monkeypatch.setenv("ML_PRICES_PATH", str(tmp_path / "ml-prices.json"))
    monkeypatch.setattr(worker, "load_catalog", lambda *a: [])
    monkeypatch.setattr(worker.rates, "get_rates", lambda: {})
    module = worker.amazon_prices if paso == "amazon" else worker.ml_prices

    def refresh(catalog, target, *args, **kwargs):
        assert kwargs["force"] is True
        target.write_text(json.dumps({"date": refresh_ahora.datetime.now(module.ART).date().isoformat(),
                                      "items": {"producto": {"amount": 150}}}))

    monkeypatch.setattr(module, "maybe_refresh", refresh)
    with monkeypatch.context() as streams:
        streams.setattr(refresh_ahora.sys, "stdout", refresh_ahora.sys.stdout)
        streams.setattr(refresh_ahora.sys, "stderr", refresh_ahora.sys.stderr)
        assert refresh_ahora.main(paso) == 0

    def fail(*a, **kw):
        raise RuntimeError("error simulado")

    monkeypatch.setattr(module, "maybe_refresh", fail)
    with monkeypatch.context() as streams:
        streams.setattr(refresh_ahora.sys, "stdout", refresh_ahora.sys.stdout)
        streams.setattr(refresh_ahora.sys, "stderr", refresh_ahora.sys.stderr)
        assert refresh_ahora.main(paso) == 1
    text = next((tmp_path / "logs").glob("worker-*.log")).read_text(encoding="utf-8")
    assert f"REFRESH_INICIO {paso}" in text and f"REFRESH_OK {paso}" in text
    assert f"REFRESH_FAIL {paso}" in text and "Traceback" in text and "error simulado" in text
    assert all(re.match(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} ", line) for line in text.splitlines())


@pytest.mark.parametrize("modo,codigo", [("alta", 0), ("verificacion", 1)])
def test_alta_ml_no_cuenta_fallas_heredadas_de_la_verificacion(tmp_path, monkeypatch, modo, codigo):
    # 04/12 07:33: alta:ml falló con «consultas pendientes» por 15 fallas de verificacion:ml (15 de 145 > 10 %).
    worker = refresh_ahora.worker
    monkeypatch.setenv("OUTPUT_PATH", str(tmp_path / "offers.json"))
    monkeypatch.setenv("AMAZON_PRICES_PATH", str(tmp_path / "amazon-prices.json"))
    monkeypatch.setenv("ML_PRICES_PATH", str(tmp_path / "ml-prices.json"))
    monkeypatch.setenv("PUBLICACION_MODO", modo)
    monkeypatch.setattr(worker, "load_catalog", lambda *a: [])
    monkeypatch.setattr(worker.rates, "get_rates", lambda: {})
    hoy = refresh_ahora.datetime.now(worker.ml_prices.ART).date().isoformat()
    viejos = [f"viejo-{i}" for i in range(3)]
    entrada = {"desde": hoy, "hasta": None, "intentos": 0, "ultimoIntento": None, "motivo": "ml_presente", "asin": "B0"}
    (tmp_path / "publicacion.json").write_text(json.dumps(
        {s: {**entrada, "situacion": "republicacion"} for s in viejos}))

    def refresh(catalog, target, *args, **kwargs):
        target.write_text(json.dumps({"date": hoy, "items": {"nuevo": {"price": 1}, "otro": {"price": 1}},
                                      "failed": viejos}))

    monkeypatch.setattr(worker.ml_prices, "maybe_refresh", refresh)
    with monkeypatch.context() as streams:
        streams.setattr(refresh_ahora.sys, "stdout", refresh_ahora.sys.stdout)
        streams.setattr(refresh_ahora.sys, "stderr", refresh_ahora.sys.stderr)
        assert refresh_ahora.main("ml") == codigo
    text = next((tmp_path / "logs").glob("worker-*.log")).read_text(encoding="utf-8")
    assert ("ML_FALLAS_HEREDADAS 3" in text) == (modo == "alta")


def test_alta_ml_sigue_fallando_por_fallas_propias_del_alta(tmp_path, monkeypatch):
    # Las fallas de productos del alta (sin estado de publicación) siguen contando para el 10 %.
    worker = refresh_ahora.worker
    monkeypatch.setenv("OUTPUT_PATH", str(tmp_path / "offers.json"))
    monkeypatch.setenv("AMAZON_PRICES_PATH", str(tmp_path / "amazon-prices.json"))
    monkeypatch.setenv("ML_PRICES_PATH", str(tmp_path / "ml-prices.json"))
    monkeypatch.setenv("PUBLICACION_MODO", "alta")
    monkeypatch.setattr(worker, "load_catalog", lambda *a: [])
    monkeypatch.setattr(worker.rates, "get_rates", lambda: {})
    hoy = refresh_ahora.datetime.now(worker.ml_prices.ART).date().isoformat()
    (tmp_path / "publicacion.json").write_text("{}")

    def refresh(catalog, target, *args, **kwargs):
        target.write_text(json.dumps({"date": hoy, "items": {"uno": {"price": 1}}, "failed": ["alta-nueva"]}))

    monkeypatch.setattr(worker.ml_prices, "maybe_refresh", refresh)
    with monkeypatch.context() as streams:
        streams.setattr(refresh_ahora.sys, "stdout", refresh_ahora.sys.stdout)
        streams.setattr(refresh_ahora.sys, "stderr", refresh_ahora.sys.stderr)
        assert refresh_ahora.main("ml") == 1
    text = next((tmp_path / "logs").glob("worker-*.log")).read_text(encoding="utf-8")
    assert "consultas pendientes: alta-nueva" in text and "ML_FALLAS_HEREDADAS" not in text
