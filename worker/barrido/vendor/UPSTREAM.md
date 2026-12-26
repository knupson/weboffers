# Procedencia del scraper

- Repositorio: https://github.com/omkarcloud/amazon-scraper
- Commit: `8ffd4f976c705d009ec06d8e4e3e15fc77e35cee`.
- Recuperado el 07/11/2026 por archivo ZIP de ese commit desde
  `https://codeload.github.com/omkarcloud/amazon-scraper/zip/8ffd4f976c705d009ec06d8e4e3e15fc77e35cee`.
- El clon con git falló: `schannel: AcquireCredentialsHandle failed: SEC_E_NO_CREDENTIALS (0x8009030e)`.
- La copia temporal suministrada carecía de LICENSE, requirements.txt, schema_fields.py y
  scraper_errors.py. Se recuperaron los cuatro desde el archivo del commit; no quedan pendientes.
- Licencia MIT original conservada: Copyright (c) 2026 Chetan Jain.
- Sólo se copiaron los módulos de ejecución de amazon/, config.py, scraper_errors.py,
  schema_fields.py, LICENSE y requirements.txt.
  No se copiaron secretos, cachés, pruebas con red ni ejecutables del servidor original.

Se excluyeron test_endpoints.py, test_parsers.py y las capturas upstream de amazon/fixtures/;
el primero consulta la red si AMAZON_BASE está definido. La suite de esta entrega usa sólo fixtures
propios y bloquea tanto requests como curl_cffi durante sus tests.

`upstream-hashes.json` contiene SHA-256 de cada archivo original incluido. `local-hashes.json` contiene los
hashes finales de archivos modificados. Las diferencias locales son:

- amazon/fetch.py: observador optativo que envuelve cada request de curl antes de enviarlo.
  El adaptador registra inicio/fin, ID local de sesión, intento, ubicación AR, método, ruta,
  parámetros permitidos, HTTP, bytes, milisegundos y motivo de bloqueo. Incluye calentamiento,
  ubicación e intersticiales, rotación con causa y esperas internas con motivo.
  Los IDs de sesión son aleatorios locales: nunca son cookies de Amazon.
  Sin observador conserva el comportamiento original. No registra headers, cookies ni credenciales.

Fuera del vendor: bootstrap fija salida directa, timeout y ubicación AR compartida, y reduce
RETRIES=0/BLOCK_RETRIES=1 para que el runner gobierne backoff y N sin multiplicar sesiones ocultas.
26/12/2026: único cambio al parser upstream: `_outside_unit_price()` saltea los precios dentro de
`#promoMessaging` («Includes $1.99 Amazon discount» se tomaba como precio de B0BC7B8H1J; captura en
../fixtures/amazon_dp_B0BC7B8H1J_promo.html.gz). Los Dockerfile del scraper y de amazon-ar copian este parsers.py.
Fuera de eso se conserva HTML de tarjetas en el adaptador y se amplían patrones ES
en amazon_shipping.py. No se llama al wrapper upstream que descubre filtros por cada página.

requirements.txt de este directorio es el original sin pins. ../requirements.txt fija las versiones
consultadas en los metadatos públicos de PyPI el 07/11/2026 para el servicio independiente.
