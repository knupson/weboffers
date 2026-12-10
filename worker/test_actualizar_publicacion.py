"""Contrato de la CLI posterior al deploy, sin servicios externos."""
from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import pytest

from publicacion import ART


ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("item,saltear", [
    (None, True),
    ({"results": None, "motivo": "chrome_falla"}, True),
    ({"results": None, "motivo": "timeout_catalogo"}, True),
    ({"results": None, "motivo": "error:TimeoutError"}, True),
    ({"results": None, "motivo": "sin_items"}, False),
    ({"results": None, "motivo": "pagina_de_otro_catalogo:MLA9"}, False),
    ({"results": [], "motivo": "ok"}, False),
    ({"results": [], "motivo": "chrome_falla"}, False),
    ({"results": None, "motivo": "verificacion_ml"}, True),
    ({"results": None, "motivo": "pagina_repetida"}, True),
])
@pytest.mark.parametrize("origen", ["repo", "auto"])
def test_actualizar_sin_lectura(tmp_path, monkeypatch, capsys, item, saltear, origen):
    sys.path.insert(0, str(ROOT / "tools"))
    import actualizar_publicacion as cli

    today = "2026-12-02"
    catalog = tmp_path / "catalog.json"
    productos = [{"slug": "nuevo", "ml": {"catalogId": "MLA123"}}]
    catalog.write_text(json.dumps(productos if origen == "repo" else []), encoding="utf-8")
    (tmp_path / "catalog-auto.json").write_text(
        json.dumps(productos if origen == "auto" else []), encoding="utf-8")
    monkeypatch.setenv("CATALOG_PATH", str(catalog))
    monkeypatch.setenv("PUBLICACION_MODO", "alta")
    (tmp_path / "publicacion.json").write_text("{}", encoding="utf-8")
    (tmp_path / "ml-prices.json").write_text(
        json.dumps({"date": today, "failed": ["nuevo"]}), encoding="utf-8")
    (tmp_path / f"ml-chrome-{today}.json").write_text(
        json.dumps({"date": today, "items": {} if item is None else {"MLA123": item}}), encoding="utf-8")
    nuevo, cuentas = cli.actualizar(producto("nuevo", "FILTRADO", "ml_presente"), tmp_path, today)
    assert ("nuevo" not in nuevo) == saltear
    assert cuentas["sin_lectura"] == int(saltear)
    assert ("PUBLICACION_SIN_LECTURA nuevo" in capsys.readouterr().out) == saltear


@pytest.mark.parametrize("caso", [
    "prices_ausente", "prices_roto", "chrome_ausente", "chrome_roto", "catalogo_ausente",
    "catalogo_roto", "prices_forma", "chrome_forma", "catalogo_auto_roto",
    "prices_ayer", "no_failed",
])
def test_sin_lectura_desconocida_conserva_comportamiento(tmp_path, monkeypatch, capsys, caso):
    sys.path.insert(0, str(ROOT / "tools"))
    import actualizar_publicacion as cli

    today = "2026-12-02"
    catalog = tmp_path / "catalog.json"
    prices = tmp_path / "ml-prices.json"
    chrome = tmp_path / f"ml-chrome-{today}.json"
    catalog.write_text(json.dumps([{"slug": "nuevo", "ml": {"catalogId": "MLA123"}}]), encoding="utf-8")
    prices.write_text(json.dumps({"date": today, "failed": ["nuevo"]}), encoding="utf-8")
    chrome.write_text(json.dumps({"date": today, "items": {}}), encoding="utf-8")
    monkeypatch.setenv("CATALOG_PATH", str(catalog))
    monkeypatch.setenv("PUBLICACION_MODO", "alta")
    (tmp_path / "publicacion.json").write_text("{}", encoding="utf-8")
    if caso.endswith("ausente"):
        {"prices_ausente": prices, "chrome_ausente": chrome, "catalogo_ausente": catalog}[caso].unlink()
    elif caso.endswith("roto"):
        {"prices_roto": prices, "chrome_roto": chrome, "catalogo_roto": catalog,
         "catalogo_auto_roto": tmp_path / "catalog-auto.json"}[caso].write_text("{", encoding="utf-8")
    elif caso.endswith("forma"):
        (prices if caso == "prices_forma" else chrome).write_text("[]", encoding="utf-8")
    else:
        prices.write_text(json.dumps({"date": "2026-12-01" if caso == "prices_ayer" else today,
                                      "failed": [] if caso == "no_failed" else ["nuevo"]}), encoding="utf-8")
    nuevo, cuentas = cli.actualizar(producto("nuevo", "FILTRADO", "ml_presente"), tmp_path, today)
    assert nuevo["nuevo"]["situacion"] == "no_revisar"
    assert cuentas["sin_lectura"] == 0
    if caso not in {"prices_ayer", "no_failed"}:
        assert "PUBLICACION_SIN_LECTURA_DESCONOCIDA" in capsys.readouterr().out


@pytest.mark.parametrize("fecha_prices,esperado", [
    ("2026-12-10", {"reloj": "amazon_fuera_de_rango", "caro": "sin_precio_amazon_hoy",
                    "envio": "ml_presente", "leido": "ml_presente", "pagado": "envia_ar"}),
    ("2026-12-09", {"reloj": "ml_presente", "caro": "ml_presente",
                    "envio": "ml_presente", "leido": "ml_presente", "pagado": "envia_ar"}),
])
def test_ml_salteado_por_amazon_registra_el_motivo_de_amazon(tmp_path, monkeypatch, capsys,
                                                              fecha_prices, esperado):
    """10/12: bulova (USD 500) y osprey (USD 99.95) salieron con motivo=ml_presente, pero ML no se consultó
    por amazon_fuera_de_rango. El motivo sale del «skipped» de ml-prices.json de hoy, sólo para Amazon."""
    sys.path.insert(0, str(ROOT / "tools"))
    import actualizar_publicacion as cli

    today = "2026-12-10"
    monkeypatch.setenv("PUBLICACION_MODO", "verificacion")
    monkeypatch.setenv("CATALOG_PATH", str(tmp_path / "catalog.json"))
    (tmp_path / "catalog.json").write_text("[]", encoding="utf-8")
    state = {s: entrada() for s in esperado}
    state.update({f"sano{i}": entrada() for i in range(len(esperado))})
    (tmp_path / "publicacion.json").write_text(json.dumps(state), encoding="utf-8")
    (tmp_path / "ml-prices.json").write_text(json.dumps({
        "date": fecha_prices, "failed": [],
        "skipped": {"reloj": "amazon_fuera_de_rango", "caro": "sin_precio_amazon_hoy",
                    "envio": "sin_oferta_ar_chrome", "pagado": "envio_pago_chrome"}}), encoding="utf-8")
    texto = "\n".join([
        *(producto(s, "FILTRADO", "ml_presente") for s in ("reloj", "caro", "envio", "leido")),
        producto("pagado", "FILTRADO", "envia_ar"),
        *(producto(f"sano{i}") for i in range(len(esperado))),
    ])
    nuevo, cuentas = cli.actualizar(texto, tmp_path, today)
    assert {s: nuevo[s]["motivo"] for s in esperado} == esperado
    assert cuentas["salieron"] == len(esperado)
    out = capsys.readouterr().out
    for slug, motivo in esperado.items():
        assert f"PUBLICACION_CAMBIO {slug} publicado->republicacion motivo={motivo}\n" in out


def test_estado_corrupto_no_se_pisa(tmp_path):
    path = tmp_path / "publicacion.json"
    original = b'{"historia":'
    path.write_bytes(original)
    result = correr(tmp_path, producto("nuevo"))
    assert result.returncode == 1
    assert path.read_bytes() == original
    assert "PUBLICACION_ESTADO_INVALIDO" in result.stdout


def test_cli_verificacion_no_renueva_vencidos(tmp_path):
    state = {"vencido": {**entrada("no_revisar"), "hasta": "2026-11-01"}}
    path = tmp_path / "publicacion.json"
    path.write_text(json.dumps(state), encoding="utf-8")
    result = correr(tmp_path, producto("vencido", "FILTRADO", "ml_hoy"), modo="verificacion")
    assert result.returncode == 0, result.stderr
    assert json.loads(path.read_text(encoding="utf-8")) == state


def test_falla_masiva_conserva_historia_y_registra_motivos(tmp_path):
    state = {f"p{i}": entrada() for i in range(12)}
    path = tmp_path / "publicacion.json"
    path.write_text(json.dumps(state), encoding="utf-8")
    result = correr(tmp_path, "\n".join(producto(s, "FILTRADO", "ml_hoy") for s in state), modo="verificacion")
    assert result.returncode == 0, result.stderr
    assert json.loads(path.read_text(encoding="utf-8")) == state
    assert "PUBLICACION_ALERTA_MASIVA" in result.stdout
    assert "motivos=ml_hoy:12" in result.stdout


def producto(slug, resultado="PUBLICADO", motivo=""):
    return (f"PRODUCTO {slug} asin=B{slug} origen=repo {resultado} "
            + (f"{motivo}=FALLA(dato ausente)" if motivo else ""))


def entrada(situacion="publicado"):
    return dict(situacion=situacion, desde="2026-11-01", hasta=None,
                intentos=0, ultimoIntento=None, motivo="", asin="Bprevio")


def correr(tmp_path, texto, *args, modo="alta"):
    return subprocess.run(
        [sys.executable, str(ROOT / "tools/actualizar_publicacion.py"),
         "--desglose", *(args or ["-"])],
        input=texto, text=True, encoding="utf-8", capture_output=True,
        cwd=ROOT / "worker",
        env={**os.environ, "OUTPUT_PATH": str(tmp_path / "offers.json"),
             "PYTHONIOENCODING": "utf-8", "PUBLICACION_MODO": modo},
    )


def test_cli_escribe_estado_y_resumen(tmp_path):
    (tmp_path / "publicacion.json").write_text("{}", encoding="utf-8")
    antes = datetime.now(ART).date().isoformat()
    result = correr(tmp_path, "\n".join([
        producto("uno"), producto("dos"), producto("tres", "FILTRADO", "envio")]))
    assert result.returncode == 0, result.stderr
    state = json.loads((tmp_path / "publicacion.json").read_text(encoding="utf-8"))
    assert {s: i["situacion"] for s, i in state.items()} == {
        "uno": "publicado", "dos": "publicado", "tres": "no_revisar"}
    assert state["uno"]["asin"] == "Buno"
    assert state["uno"]["desde"] in {antes, datetime.now(ART).date().isoformat()}
    assert "PUBLICACION_CAMBIO uno ausente->publicado motivo=" in result.stdout
    assert "PUBLICACION_CAMBIO tres ausente->no_revisar motivo=envio" in result.stdout
    assert "PUBLICACION_OK publicados=2 republicacion=0 no_revisar=1 salieron=0 republicados=0 sin_lectura=0" in result.stdout
    assert all(re.match(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d ", line)
               for line in result.stdout.splitlines())
    assert "PUBLICACION_OK" in next((tmp_path / "logs").glob("worker-*.log")).read_text(encoding="utf-8")


@pytest.mark.parametrize("existe", [True, False])
def test_cli_desglose_vacio_no_toca_estado(tmp_path, existe):
    path = tmp_path / "publicacion.json"
    original = json.dumps({"previo": entrada()}).encode()
    if existe:
        path.write_bytes(original)
    result = correr(tmp_path, "sin productos\nPRODUCTO incompleto\n")
    assert result.returncode == 1
    assert "PUBLICACION_OK" not in result.stdout
    assert path.read_bytes() == original if existe else not path.exists()


@pytest.mark.parametrize("cantidad", [10, 11])
def test_alerta_mas_de_10(tmp_path, cantidad):
    state = {f"p{i}": entrada() for i in range(cantidad)}
    state.update({f"sano{i}": entrada() for i in range(cantidad)})
    (tmp_path / "publicacion.json").write_text(json.dumps(state), encoding="utf-8")
    result = correr(tmp_path, "\n".join(
        producto(s, "FILTRADO", "envio" if i < 6 else "precio")
        for i, s in enumerate(list(state)[:cantidad])), modo="verificacion")
    assert result.returncode == 0, result.stderr
    alertas = [l for l in result.stdout.splitlines() if "PUBLICACION_ALERTA " in l]
    if cantidad == 11:
        assert len(alertas) == 1
        assert "PUBLICACION_ALERTA salieron=11 motivos=envio:6,precio:5" in alertas[0]
    else:
        assert alertas == []
    assert f"PUBLICACION_OK publicados={cantidad} republicacion={cantidad} no_revisar=0 salieron={cantidad} republicados=0" in result.stdout


def test_cli_lee_archivo_y_no_registra_cambios_inexistentes(tmp_path):
    (tmp_path / "publicacion.json").write_text(json.dumps({"previo": entrada()}), encoding="utf-8")
    path = tmp_path / "desglose.log"
    path.write_text(producto("previo"), encoding="utf-8")
    result = correr(tmp_path, "", str(path))
    assert result.returncode == 0, result.stderr
    assert "PUBLICACION_CAMBIO" not in result.stdout
    assert "PUBLICACION_OK publicados=1" in result.stdout


def test_lectura_y_escritura_bajo_lock_compartido(tmp_path):
    from alta_state import update_state

    path = tmp_path / "publicacion.json"
    desglose = tmp_path / "desglose.log"
    desglose.write_text(producto("uno"), encoding="utf-8")
    # El aviso sale despu?s de importar la CLI, antes de entrar al lock real.
    script = (
        "from tools import actualizar_publicacion as cli; "
        "print('LISTO', flush=True); raise SystemExit(cli.main())"
    )
    process = None

    def bajo_lock():
        nonlocal process
        process = subprocess.Popen(
            [sys.executable, "-c", script, "--desglose", str(desglose)],
            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8",
            env={**os.environ, "OUTPUT_PATH": str(tmp_path / "offers.json"),
                 "PYTHONIOENCODING": "utf-8", "PUBLICACION_MODO": "alta"},
        )
        assert process.stdout.readline().strip() == "LISTO"
        with pytest.raises(subprocess.TimeoutExpired):
            process.communicate(timeout=1)
        assert not path.exists(), "La CLI escribi? mientras altas.lock estaba tomado"
        # Si leyera antes del lock, perder?a esta entrada al guardar.
        path.write_text(json.dumps({"previo": entrada()}), encoding="utf-8")

    try:
        # confirmar_altas usa exactamente update_state([], output / "altas.json", ...).
        # El decorador locked_refresh adquiere altas.lock (flock o msvcrt).
        update_state([], tmp_path / "altas.json", bajo_lock)
        stdout, stderr = process.communicate(timeout=15)
        assert process.returncode == 0, stderr
        state = json.loads(path.read_text(encoding="utf-8"))
        assert state["uno"]["situacion"] == "publicado"
        assert state["previo"] == entrada()
        assert "PUBLICACION_OK publicados=2" in stdout
    finally:
        if process is not None:
            if process.poll() is None:
                process.kill()
            process.communicate(timeout=15)
