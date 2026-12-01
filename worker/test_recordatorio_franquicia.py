"""Controles de publicación sin enviar mensajes ni consultar la red."""
from datetime import datetime
import json

import pytest
from tools import recordatorio_franquicia as reminder


def download(state):
    def get(url):
        if url.endswith("estado.json"):
            return json.dumps(state)
        return '"2026-11-03"' + '"@type":"ListItem"' * 100
    return get


@pytest.mark.parametrize("mode", ["sitio", "sitio13"])
@pytest.mark.parametrize("prices", [None, "2026-11-02"])
def test_estado_requires_today_prices(mode, prices):
    now = datetime.fromisoformat("2026-11-03T15:30:00-03:00")
    text = reminder.control(mode, now, download({"preciosDe": prices, "amazon": {}}), revision=lambda: 0)
    assert "estado.json no tiene los precios de hoy" in text


def test_missing_worker_data_alerts_even_with_hundred_products():
    now = datetime.fromisoformat("2026-11-03T07:30:00-03:00")
    assert "sin datos del worker" in reminder.control("sitio", now, download({"preciosDe": "2026-11-03", "amazon": None}), revision=lambda: 0)
    assert not reminder.control("sitio", now, download({"preciosDe": "2026-11-03", "amazon": {}}), revision=lambda: 0)


def test_extra_check_skips_regular_days_and_checks_minimum():
    assert not reminder.control("sitio13", datetime.fromisoformat("2026-11-05T15:30:00-03:00"),
                                lambda _: pytest.fail("No debe consultar"))
    now = datetime.fromisoformat("2026-11-03T15:30:00-03:00")
    assert "mínimo 100" in reminder.control("sitio13", now, lambda url: json.dumps(
        {"preciosDe": "2026-11-03", "amazon": {}}) if url.endswith(".json") else '"2026-11-03"')


def test_lunes_no_avisa_por_la_busqueda_semanal_retirada():
    # 16/11: catalogo.week quedó en 2026-W45 «running» desde el 09/11; el lunes no debe avisar «no corrió».
    now = datetime.fromisoformat("2026-11-16T07:30:00-03:00")
    estado = {"preciosDe": "2026-11-16", "amazon": {}, "catalogo": {"week": "2026-W45", "status": "running", "revision": 5}}
    texto = reminder.control("sitio", now, download(estado), revision=lambda: 0)
    assert "domingo" not in texto


def test_calendario_sin_vencimiento_despues_de_noviembre():
    """El esqueleto semanal sigue en diciembre (antes vencía el 30/11)."""
    import datetime as _dt
    assert "armá el carrusel" in reminder.mensaje(_dt.date(2027, 1, 11))  # lunes (el 7/12 es puente)


def test_diciembre_carrusel_corrido_por_el_puente_y_especiales():
    import datetime as _dt
    lunes7 = reminder.mensaje(_dt.date(2026, 12, 7))
    assert "armá el carrusel" not in lunes7 and "miércoles 9" in lunes7
    assert "regalos que llegan antes de Navidad" in reminder.mensaje(_dt.date(2026, 12, 9))
    assert "Reel especial del aguinaldo" in reminder.mensaje(_dt.date(2026, 12, 18))
    lunes14 = reminder.mensaje(_dt.date(2026, 12, 14))
    assert lunes14.count("armá el carrusel") == 1 and "menos de USD 100" in lunes14


def test_lunes_pide_el_lote_de_historias_y_el_resto_de_la_semana_no():
    # 19/11 (Alejandro, opción 1): historias con sticker en lote semanal por Business Suite, cada lunes.
    import datetime as _dt
    assert "armá el lote de historias de la semana" in reminder.mensaje(_dt.date(2026, 11, 23))  # lunes
    for dia in range(24, 30):
        assert "lote de historias" not in reminder.mensaje(_dt.date(2026, 11, dia))


def test_el_recordatorio_ya_no_pide_el_reel_del_dia():
    # 13/11: el Reel sale solo (cron 18:15 en la VM); ningún día de la semana se pide a mano.
    import datetime as _dt
    for dia in range(7, 14):  # lunes 07/12 a domingo 13/12
        assert "Reel del día" not in reminder.mensaje(_dt.date(2026, 12, dia))


@pytest.mark.parametrize("dia", range(16, 23))  # lunes 16/11 a domingo 22/11
def test_reel19_controla_todos_los_dias(monkeypatch, dia):
    # 13/11: Reel diario; el control de las 19:10 consulta Meta los 7 días (antes sólo mar-jue).
    import datetime as _dt
    monkeypatch.setattr(reminder, "leer_meta_env", lambda: (_ for _ in ()).throw(RuntimeError("se consultó Meta")))
    ahora = _dt.datetime(2026, 11, dia, 19, 10, tzinfo=reminder.ART)
    assert "no pude comprobar el Reel" in reminder.control("reel19", ahora)


def test_no_manda_whatsapp_antes_de_las_7(monkeypatch):
    # Alejandro, 07/11: ningún WhatsApp antes de las 7. El vigía guarda el aviso como pendiente y sale a las 07:00.
    llamados = []
    monkeypatch.setattr(reminder.urllib.request, "urlopen", lambda *a, **k: llamados.append(a))
    with pytest.raises(SystemExit):
        reminder.enviar("aviso", "prueba", ahora=datetime.fromisoformat("2026-11-07T06:59:00-03:00"))
    assert llamados == []


def test_manda_whatsapp_desde_las_7(monkeypatch):
    class Resp:
        def read(self):
            return b"{}"
    llamados = []
    monkeypatch.setattr(reminder, "leer_env", lambda: {"WAHA_URL": "https://waha", "WA_NOTIFY_CHAT_ID": "chat"})
    monkeypatch.setattr(reminder.urllib.request, "urlopen", lambda *a, **k: llamados.append(a) or Resp())
    reminder.enviar("aviso", "prueba", ahora=datetime.fromisoformat("2026-11-07T07:00:00-03:00"))
    assert len(llamados) == 1


def test_cola_de_revision_pide_revisar_las_altas_solo_a_las_0730():
    now = datetime.fromisoformat("2026-11-03T07:30:00-03:00")
    base = {"preciosDe": "2026-11-03", "amazon": {}, "catalogo": {"revision": 5}}  # el número viejo de estado.json no cuenta
    assert not reminder.control("sitio", now, download(base), revision=lambda: 0)
    assert "«revisá las altas»" in reminder.control("sitio", now, download(base), revision=lambda: 2)
    assert "no pude leer la cola de altas" in reminder.control("sitio", now, download(base), revision=lambda: None)
    assert "revisá las altas" not in reminder.control("sitio13", now, download(base), revision=lambda: 2)


def _estado(amazon):
    return lambda url: json.dumps({"amazon": amazon})


def test_causa_amazon_informa_lo_que_falta_tras_los_reintentos():
    """08/11: el aviso decía «Amazon dejó 39 sin precio» cuando el reintento de las 05:04 ya había recuperado 36."""
    run = {"fallas": 39, "motivos": {"sin_stock": 23, "sin_precio_ni_vendedor": 15, "precio_inverosimil": 1},
           "reintento": {"recuperados": 36, "pendientes": 1},
           "faltan": {"total": 1, "motivos": {"precio_inverosimil": 1}}}
    texto = reminder.causa_amazon(_estado(run))
    assert "faltan 1 sin precio de Amazon (1 precio_inverosimil)" in texto
    assert "la corrida dejó 39" in texto and "los reintentos recuperaron 36" in texto
    assert "Amazon dejó 39" not in texto


def test_causa_amazon_sin_faltantes_dice_que_no_es_amazon():
    run = {"fallas": 5, "motivos": {"sin_stock": 5}, "reintento": {"recuperados": 5}, "faltan": {"total": 0, "motivos": {}}}
    texto = reminder.causa_amazon(_estado(run))
    assert "no faltan precios de Amazon" in texto


def test_causa_amazon_formato_viejo_sigue_andando():
    run = {"fallas": 3, "motivos": {"sin_stock": 3}}
    assert "Amazon dejó 3 sin precio" in reminder.causa_amazon(_estado(run))
