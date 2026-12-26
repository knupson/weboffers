import gzip
from pathlib import Path

import pytest

pytest.importorskip("bs4", reason="dependencias del barrido: correr en su contenedor")
from bs4 import BeautifulSoup

from .bootstrap import load_vendor

FIXTURE = Path(__file__).parent / "fixtures" / "amazon_dp_B0BC7B8H1J_promo.html.gz"


def test_descuento_de_promo_no_es_el_precio():
    # Captura real del 26/12/2026: «Includes $1.99 Amazon discount» en #promoMessaging y el
    # .a-offscreen de priceToPay vacío; el precio de la página es $183.00 (.aok-offscreen).
    load_vendor()
    from amazon import parsers
    doc = BeautifulSoup(gzip.decompress(FIXTURE.read_bytes()).decode("utf-8"), "html.parser")
    assert parsers._price(doc, "USD")["amount"] == 183.0
