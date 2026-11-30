"""Compara la variante de Amazon (salida de auditar_variantes.py) con la ficha de ML de cada par publicado (30/11).

Uso: python tools/comparar_variantes.py variantes.jsonl catalog.json ml-fichas.json
Marca SOSPECHA cuando, con datos de los dos lados:
  - color: las familias de color de ML y de Amazon no se tocan;
  - modelo: el «Modelo» de ML (con algún dígito) no aparece en el título/variante/tabla de Amazon;
  - medida: un número con unidad del título de ML (GB, TB, mm, L, W, pulgadas…) no aparece en Amazon.
Una sospecha no es una falla: se revisa a mano en las dos páginas antes de tocar el catálogo.
"""
import json
import re
import sys
import unicodedata

FAMILIAS = {
    'negro': 'black', 'black': 'black', 'midnight': 'black', 'onyx': 'black', 'ebony': 'black', 'graphite': 'gray',
    'blanco': 'white', 'white': 'white', 'ivory': 'white', 'marfil': 'white', 'cream': 'white', 'crema': 'white',
    'gris': 'gray', 'gray': 'gray', 'grey': 'gray', 'grafito': 'gray', 'charcoal': 'gray', 'gunmetal': 'gray', 'carbon': 'gray',
    'plateado': 'silver', 'plata': 'silver', 'silver': 'silver', 'acero': 'silver', 'stainless': 'silver', 'chrome': 'silver',
    'dorado': 'gold', 'oro': 'gold', 'gold': 'gold', 'champagne': 'gold',
    'azul': 'blue', 'blue': 'blue', 'navy': 'blue', 'celeste': 'blue', 'cyan': 'blue', 'teal': 'blue', 'turquesa': 'blue',
    'rojo': 'red', 'red': 'red', 'bordo': 'red', 'burgundy': 'red', 'maroon': 'red', 'crimson': 'red',
    'verde': 'green', 'green': 'green', 'olive': 'green', 'oliva': 'green', 'khaki': 'green', 'caqui': 'green', 'sage': 'green',
    'violeta': 'purple', 'purple': 'purple', 'lila': 'purple', 'lilac': 'purple', 'mauve': 'purple', 'pashmina': 'purple',
    'lavanda': 'purple', 'lavender': 'purple', 'morado': 'purple', 'violet': 'purple', 'plum': 'purple',
    'rosa': 'pink', 'pink': 'pink', 'rose': 'pink', 'fucsia': 'pink', 'magenta': 'pink', 'blush': 'pink',
    'amarillo': 'yellow', 'yellow': 'yellow', 'naranja': 'orange', 'orange': 'orange', 'coral': 'orange',
    'marron': 'brown', 'brown': 'brown', 'cafe': 'brown', 'chocolate': 'brown', 'tan': 'brown', 'beige': 'brown',
    'camel': 'brown', 'coyote': 'brown', 'arena': 'brown', 'sand': 'brown', 'bronce': 'brown', 'bronze': 'brown',
    'camuflaje': 'camo', 'camo': 'camo', 'mossy': 'camo', 'multicam': 'camo',
    'multicolor': 'multi', 'iridiscente': 'multi', 'iridescent': 'multi', 'rgb': 'multi',
    'transparente': 'clear', 'clear': 'clear', 'cristal': 'clear',
}
UNIDAD = re.compile(r'(\d+(?:[.,]\d+)?)\s*(tb|gb|mm|cm|ml|l|w|v|mah|hz|pulgadas|"|in|inch|oz|kg|g)\b', re.I)


def norm(t):
    t = unicodedata.normalize('NFKD', str(t or '')).encode('ascii', 'ignore').decode().lower()
    return t


def familias(texto):
    return {FAMILIAS[w] for w in re.findall(r'[a-z]+', norm(texto)) if w in FAMILIAS}


def compacto(t):
    return re.sub(r'[^a-z0-9]', '', norm(t))


def medidas(t):
    out = set()
    for n, u in UNIDAD.findall(norm(t)):
        u = {'pulgadas': 'in', '"': 'in', 'inch': 'in'}.get(u, u)
        out.add((n.replace(',', '.').rstrip('0').rstrip('.') if '.' in n.replace(',', '.') else n, u))
    return out


def main(var_path, cat_path, fichas_path):
    cat = {p['slug']: p for p in json.load(open(cat_path, encoding='utf-8'))}
    fichas = json.load(open(fichas_path, encoding='utf-8'))['items']
    filas = [json.loads(l) for l in open(var_path, encoding='utf-8') if l.strip().startswith('{')]
    errores = [f for f in filas if f.get('error') or f.get('captcha') or not f.get('titulo')]
    print(f'leidos={len(filas)} sin_lectura={len(errores)}')
    for f in errores:
        print('SIN_LECTURA', f['slug'], f['asin'], f.get('error') or ('captcha' if f.get('captcha') else 'sin titulo'))
    for f in filas:
        if f in errores:
            continue
        p = cat[f['slug']]
        ficha = fichas.get(p.get('ml', {}).get('catalogId')) or {}
        attrs = dict((k, v) for k, v in ficha.get('attributes', []))
        ml_nombre = ' '.join([p.get('name', ''), p.get('ml', {}).get('name', ''), ficha.get('name', '')])
        ml_color = attrs.get('Color', '')
        az_dims = ' '.join(f"{v}" for v in f.get('dims', {}).values())
        az_tabla = ' '.join(f"{k} {v}" for k, v in f.get('tabla', {}).items())
        az_color = ' '.join(v for k, v in f.get('dims', {}).items() if 'color' in k) + ' ' + f.get('tabla', {}).get('Color', '')
        az_todo = ' '.join([f['titulo'], az_dims, az_tabla])
        motivos = []
        fm, fa = familias(ml_color or ml_nombre), familias(az_color if az_color.strip() else f['titulo'])
        if fm and fa and not (fm & fa) and 'multi' not in fm | fa:
            motivos.append(f'color ML={sorted(fm)} ({ml_color or "nombre"}) AZ={sorted(fa)} ({az_color.strip() or "titulo"})')
        modelo = attrs.get('Modelo', '')
        if re.search(r'\d', modelo) and len(compacto(modelo)) >= 4 and compacto(modelo) not in compacto(az_todo):
            motivos.append(f'modelo ML={modelo!r} no está en Amazon')
        faltan = {m for m in medidas(ml_nombre) if m not in medidas(az_todo)}
        if faltan and medidas(az_todo):
            motivos.append(f'medida ML={sorted(faltan)} AZ={sorted(medidas(az_todo))}')
        if motivos:
            print(f"SOSPECHA {f['slug']} {f['asin']} ML={p.get('ml', {}).get('catalogId')} | " + ' ; '.join(motivos))
            print(f"    ML: {ml_nombre[:160]}\n    AZ: {f['titulo'][:160]} | dims={f.get('dims')}")


if __name__ == '__main__':
    main(*sys.argv[1:4])
