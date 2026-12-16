---
name: logs-cadena
description: Mapa verificado de los logs de Franquicia 400 (cadena 03:30 con bloques verificación y alta, estado de publicación, worker, deployer, vigías, Chrome de envío, Meta) en la VM docker y pi3, con un script que resume el día en una llamada. Usar ANTES de afirmar la causa de cualquier error de la cadena, del catálogo o del deploy, y cuando Alejandro pregunte qué pasó en una corrida.
---

# Logs de la cadena (Franquicia 400)

La regla 2 de errores de `AGENTS.md` dice que la causa sale de un log leído, citando línea y hora. Esta skill dice dónde está cada log. Rutas verificadas el 07/11/2026 en la VM `docker`.

## Primero: resumen del día en una llamada

```bash
bash .claude/skills/logs-cadena/resumen.sh            # hoy (ART)
bash .claude/skills/logs-cadena/resumen.sh 2026-11-06 # otro día
```

Imprime los pasos de la cadena y de tras-alta, el lock, las últimas líneas del worker, el deployer y los vigías, el estado de los contenedores y el vigía externo de pi3. Después, profundizar sólo en el log que corresponda.

## Mapa

| Qué | Dónde | Cómo se lee | Hora |
|---|---|---|---|
| Cadena nocturna (`tools/cadena.py`, cron 03:30): pasos `chrome → altas → amazon → ml → deploy` | VM `/home/claude/logs/cadena-AAAA-MM-DD.log` + `.json` (inicio, fin, segundos y estado de cada paso) | `ssh docker 'grep -v PASO_SIGUE /home/claude/logs/cadena-<F>.log'` | ART |
| Estado de publicación (09/11: publicado / republicación / no revisar) | worker `/app/output/publicacion.json` | `docker exec franquicia400-weboffers-worker-1 python -c …` | ART |
| (Retirado 09/11) tras-alta: la unidad `franquicia-tras-alta.path` está deshabilitada; el alta es el bloque `alta:*` de la cadena | — | — | — |
| Lock (cadena en curso) | VM `/home/claude/logs/cadena.lock` | `ls -l` | — |
| Worker (precios, altas `ALTAS_OK`, auditoría) | VM `/opt/docker/franquicia400/worker/output/logs/worker-AAAA-MM-DD.log`, `auditoria-pares.log` (= `/app/output/logs` en los contenedores worker y deployer) | `ssh docker 'tail -50 …'` | ART |
| Barrido Amazon US/ES y lookup ML (también dry-run; implementación pendiente de validar/desplegar) | VM `/opt/docker/franquicia400/worker/output/logs/barrido-AAAA-MM-DD.log`; último latido en `…/output/barrido/latido.json` | Dentro del contenedor: `python -m barrido.logs --fecha AAAA-MM-DD --desde HH:MM`; operación detallada en `docs/barrido/OPERACION.md` | ART |
| Deployer (deploys, `DEPLOY_MANUAL`, próximo previsto) | volumen `franquicia400_deployer-state` → `/state/logs/deployer-AAAA-MM-DD.log` | `ssh docker 'docker exec franquicia400-weboffers-deployer-1 tail -50 /state/logs/deployer-<F>.log'` | ART (verificado 17/11: `DEPLOY_OK` 03:49:52 en el log = `deployedAt` 06:48Z en `/state/last-deploy.json`). El sha desplegado está en `/state/last-deploy.json` → `version.sha` |
| Desglose de publicación (por qué entra o no cada producto) | `/state/logs/desglose-AAAA-MM-DD-HHMM.log` en el deployer | `docker exec … ls -t /state/logs` | ART en el nombre |
| Vigía (cron cada 15 min) | VM `/home/claude/logs/vigia_franquicia.log` | `tail` | ART |
| Chrome de envío AR | VM `/home/claude/logs/envio_ar_chrome.log` | `tail` | ART |
| Controles de WhatsApp (7:30 sitio, 12:20/20:20 Telegram, 19:10 reel, 15:30 sitio13) | VM `/home/claude/logs/recordatorio_franquicia.log` | `tail` | ART |
| Publicación en Meta (cron cada 5 min) | VM `/home/claude/logs/meta_franquicia.log`, `meta_publicar.log` | `tail` | ART |
| Scraper de Amazon / servidor AR | contenedores `franquicia400-weboffers-amazon-scraper-1`, `…-amazon-ar-1` | `ssh docker 'docker logs --since 2h <contenedor>'` | — |
| Vigía externo (pi3, cron cada 10 min, avisa por Telegram) | pi3 `/home/claude/vigia_externo.log` | `ssh pi3 'tail -20 /home/claude/vigia_externo.log'` | ART |
| Estado público del build | `https://ofertas.knunet.com/estado.json` | `curl -s` | — |

Desde el 05/12/2026 `/opt/docker/franquicia400/worker/output` es un bind mount de `/data/franquicia400/output` (línea en `/etc/fstab`; `docker.service` lo espera por el drop-in `docker.service.d/franquicia400-output.conf`). Las rutas de esta tabla siguen valiendo; el espacio sale de `/data`, no de `/`. `findmnt /opt/docker/franquicia400/worker/output` confirma que está montado.

Los crons están en `ssh docker 'crontab -l'` (una sola línea: `cadena.py` 03:30). La unidad `franquicia-tras-alta.path` quedó deshabilitada el 09/11.

## Marcadores útiles para grep

- Cadena: `PASO_INICIO`, `PASO_OK`, `PASO_SIGUE` (latido; filtrarlo), y cualquier otro `PASO_*` que no sea OK; desde 09/11 los pasos llevan bloque (`verificacion:deploy`, `alta:estado`). También `FILTRO <motivo> fallas=N`, `ALTA_SIN_DEPLOY`, `PUBLICACION_SIN_ESTADO`.
- ML por Chrome (desde 02/12): `ML_CHROME_PESTANA_COLGADA` (pestaña que no responde a `Runtime.evaluate`; no se usa de abridor), `ML_CHROME_PESTANA_CERRADA` (si era `/p/MLA…`), motivo `chrome_falla` en `ml-chrome-AAAA-MM-DD.json` (catálogo sin leer porque se agotaron las reconexiones). `ML_CHROME_TOPE <s> s; quedan N sin leer` = se agotó el plazo (salida código 3); desde 03/12 sale también cuando el corte llega a mitad de un catálogo (`motivo=presupuesto_agotado`). Un `TimeoutError` de CDP ahora dice el método.
- ML sin ofertas (desde 12/12): `Mercado Libre: <slug> sin ofertas en ML (sin_items)` y `ML_PRODUCTO … motivo=sin_items` (o `reintento_sin_items`) = Chrome leyó el catálogo y ML no tiene ofertas: respuesta real, no falla. Siguen en `failed` de `ml-prices.json` (no se publican) y además en `sinItems`; `refresh_ahora` los informa con `ML_SIN_ITEMS N … (slugs)` y no los cuenta para el tope del 10 % ni para `corrida incompleta`; si ellos solos superan el 10 % sale `ML_SIN_ITEMS_MASIVO` y el paso falla (puede ser Chrome leyendo mal). Una falla de lectura de verdad sigue diciendo `no se pudo consultar <slug> (<Tipo>: <mensaje>)`.
- Estado de publicación: `PUBLICACION_SIN_LECTURA <slug>` (falló ML sin lectura real de Chrome: no pasa a no_revisar ni gasta intento; `PUBLICACION_OK … sin_lectura=N`), `PUBLICACION_CAMBIO <slug> <antes>-><después>`, `PUBLICACION_OK`, `PUBLICACION_ALERTA` (>10 salidas), `PUBLICACION_ALERTA_MASIVA` (>50 %, no avanza intentos), `PUBLICACION_ESTADO_INVALIDO`, `PUBLICACION_SIN_CAMBIOS`.
- Dudosos (NVIDIA): `DUDOSO_DECISION par=… votos=…`, `DUDOSO_PARA_ALEJANDRO`, `DUDOSOS_OK`, `DUDOSOS_SIN_CLAVE`. Desde 16/12: `DUDOSO_VOLTAJE par=… control=rechazar|no_aprobar motivo=…` (control en código: `rechazar` = cruce 110/120 V contra 220/230 V, se rechaza sin votar y la decisión sale con `votos=sin_votar`; `no_aprobar` = ML 220/230 V y Amazon sin voltaje, nunca se aprueba solo).
- Worker: `LATIDO worker` cada hora (sólo Telegram corre por hora).
- Worker: `ALTAS_OK promovidas=… rechazadas=… siguen_pendientes=…`.
- Barrido: `BARRIDO_HTTP_INICIO/FIN` (mismo request ID), `BARRIDO_ESPERA`, `BARRIDO_DESCARTE`, `BARRIDO_ETAPA_INICIO/FIN`, `BARRIDO_LATIDO`, `BARRIDO_SIN_AVANCE` (pila principal), `BARRIDO_EXCEPCION`, `BARRIDO_CORTADO`. ML (desde 12/11): `BARRIDO_ML_REINTENTO_RED` (reintento por corte/timeout/5xx), `BARRIDO_ML_CORTE_RED` (5 productos seguidos con red agotada: etapa cortada, código 1), `BARRIDO_ML_ERRORES_TOLERADOS` (`partial` que sale en 0 por estar bajo el tope). El lector consulta PID sólo en el contenedor de origen; un latido vencido no confirma identidad aunque el PID exista.
- Deployer: `DEPLOY_FASE <fase> ok|…`, `DEPLOY_OK publicado con precios del …` (trae la ruta del desglose), `DEPLOY_MANUAL ok`, `Próximo despliegue previsto`.
- WARP (desde 17/11): en la cadena `WARP_OK <motivo>`, `WARP_REINICIO` (no respondía el proxy `socks5h://weboffers-warp:1080`, se reinició el contenedor), `WARP_FALLA` (no volvió), `WARP_FALLA_INICIO` (al arrancar; la verificación sigue), `BARRIDO_ML_REINTENTO_WARP` (barrido_ml cayó por SOCKS5/ProxyError y se relanzó una vez). En `docker logs franquicia400-weboffers-warp-1`: `WARP_SVC_CAIDO` (murió warp-svc y el contenedor sale para que Docker lo reinicie). Un OOM de warp-svc se ve en `sudo journalctl -k | grep "Killed process.*warp-svc"`.
- Chrome de envío: `ENVIO_AR_CHROME_REINICIO` (no había CDP y se reinició `chrome-claude`), `ENVIO_AR_CHROME_RECONEXION intento=N/3 pendientes=…` (desde 18/11: Chrome se colgó a mitad y se reconectó), `ENVIO_AR_CHROME_IP ip=…` (IP pública del contenedor al empezar; comparar con los `ubicacion_no_ar` «Delivering to Nashville 37217» del 15/11 y 18/11 03:30). La hora en que Chrome se cae queda en `docker logs chrome-claude | grep "CDP caido"` (desde el 08/11).
- Vigías y controles: `VIGIA_OK`, `VIGIA_EXTERNO_OK`, `FRANQUICIA_CONTROL_OK`, `ENVIO_AR_CHROME_OK`; cualquier variante sin `_OK` es la que hay que mirar.

## Reglas al citar

- Citar archivo, línea textual y hora: «`cadena-2026-11-07.log` 03:54:03 `PASO_OK deploy 90.5s`».
- Si el log no alcanza para saber la causa, se agrega el log primero (regla 2) y no se afirma nada.
- Si una ruta de esta tabla no existe, la tabla está vieja: relevar de nuevo (`ssh docker 'ls -t /home/claude/logs'`, `docker inspect … Mounts`) y actualizar esta skill en el mismo turno.
