# Uso: python tools/entregas_amazon.py ar-chrome-AAAA-MM-DD.json publicados.txt (líneas PRODUCTO … PUBLICADO del desglose) salida.json <año de enero>
"""Arma {slug: {texto, desde, hasta, crudo}} con la entrega GRATIS que leyó Chrome en Amazon (ar-chrome-<fecha>.json)."""
import json, re, sys
from datetime import date

MESES = {m: i for i, m in enumerate(['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August',
                                     'September', 'October', 'November', 'December'], 1)}
ar, pub, salida, anio = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])  # anio de enero


def fecha(mes, dia):
    m = MESES[mes]
    return date(anio if m < 12 else anio - 1, m, int(dia))


def parsear(t):
    # La fecha gratis: «FREE delivery <fecha>» o «FREE delivery to Argentina Delivery <fecha>». Nunca la «fastest» (paga).
    m = re.search(r'FREE delivery (?:to Argentina Delivery )?(?:[A-Z][a-z]+day, )?([A-Z][a-z]+) (\d{1,2})(?: - (?:([A-Z][a-z]+) )?(\d{1,2}))?', t)
    if not m or m.group(1) not in MESES:
        return None
    d = fecha(m.group(1), m.group(2))
    h = fecha(m.group(3) or m.group(1), m.group(4)) if m.group(4) else d
    return d, h


items = json.load(open(ar, encoding='utf8'))['items']
out = {}
for l in open(pub, encoding='utf8'):
    slug, asin = re.search(r'PRODUCTO (\S+) asin=(\S+)', l).groups()
    it = items.get(asin) or {}
    if not (it.get('ships') and it.get('free')):
        continue
    r = parsear(it.get('text') or '')
    if not r:
        continue
    d, h = r
    f = lambda x: f'{x.day}/{x.month:02d}'
    texto = f'llega el {f(d)}' if d == h else f'llega del {f(d)} al {f(h)}'
    out[slug] = dict(texto=texto, desde=d.isoformat(), hasta=h.isoformat(), crudo=it['text'][:120], leido=it.get('leido'))
json.dump(out, open(salida, 'w', encoding='utf8'), ensure_ascii=False, indent=1)
print(len(out), 'con fecha;', sum(1 for v in out.values() if v['hasta'] <= f'{anio}-01-06'), 'llegan a más tardar el 6/01')
