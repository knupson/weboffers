# Seguimiento

- [x] 1. Contrato: esquema, políticas, categorías y dry-run definidos en SPEC.md.
- [x] 2. Vendor: origen, licencia y dependencias verificables.
- [x] 3. Envío compartido: compatibilidad amazon-ar y fixtures ES.
- [x] 4. Tasas diarias y refinamientos cacheados probados.
- [x] 5. Páginas Amazon: filtros, evidencia y avance probados.
- [x] 6. ML: lookup desde Amazon del día, ofertas locales nuevas y reanudación probados (decisión 07/11).
- [x] 7. Estado: atomicidad, reanudación y lock probados.
- [x] 8. Runner: bloqueo aislado y variantes persistidas probados.
- [x] 9. Servicio y herramienta: configuración y pruebas locales; build VM pendiente.
- [x] 11. Fixtures y suite completa local.
- [ ] 11/A6. Aceptación real en VM: US, ES, reinicio y comparación tarjeta/ficha.
- [ ] 10. Integración: fuera del alcance autorizado.

## Mejoras pendientes

- [ ] 12. (21/12, pedido de Alejandro) Una corrida de `amazon_us` con 0 productos no puede terminar en `complete` ni en `PASO_OK alta:barrido_amazon`: tiene que salir con alerta (`BARRIDO_VACIO`) y código distinto de 0. Caso real: el 18, 19 y 20/12 cada página devolvió `http 200` con `productos: 0` (45 pedidos contra 2.361 el 17/12 y 2.396 el 21/12; `barrido-2026-12-18.log` 04:28–04:29) y la cadena lo dio por bueno. Causa de las páginas vacías sin verificar: falta guardar el HTML de una página vacía para ver qué devolvió Amazon.
- [ ] 13. (26/12, pedido de Alejandro, menor) Las etiquetas `motivo=` de `PUBLICACION_CAMBIO` no siempre dicen la causa real de la salida. Caso: `cadena-2026-12-26.log` 04:35:14 dice `envio_gratis` para el set LEGO Harry Potter 6588720 (Chrome leyó «Currently unavailable», `motivo=sin_stock`) y `envia_ar` para `samsung-990-evo-plus-2tb` (Chrome leyó «See All Buying Options», `sin_oferta_ar`). La etiqueta parece tomar el primer control en `FALLA` del `PRODUCTO …` y no el motivo de la lectura (no verificado en el código).
