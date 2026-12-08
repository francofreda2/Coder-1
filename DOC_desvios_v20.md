# Desvíos · NOC · v20

Es el mockup aprobado el 08/12/2026, construido en Grafana. Está pensado para que lo lea
cualquiera (también la dirección), no solo el NOC: arriba dice en una frase qué pasa y todo
se compara con **lo normal**. La lógica de desvíos es la de las alertas, sin cambios (ver
`DOC_desvios_v19.md`): lo normal es la mediana de D-7 · D-14 · D-21 sin feriados, con los
mismos umbrales y el mismo z.

Usa el mismo uid `payway-desvios`, así que se importa encima de la v19.

## Cómo se lee

| Sección | Qué muestra |
|---|---|
| **¿Qué está pasando?** | Una franja con la conclusión en una frase y su color (rojo crítico, amarillo atención, verde normal, azul más tráfico, gris sin evaluar). Debajo, cinco indicadores: Transacciones, Aceptación, Denegadas, Reversos y Datos hasta. Cada uno con su valor normal al lado. |
| **1 · ¿Estamos dentro de lo normal?** | Un gráfico de líneas con tres botones: **Aceptación**, **Denegadas** y **Transacciones totales**. Muestra hoy (azul), lo normal (punteada), el rango normal (banda gris) y las líneas de **atención** (amarilla) y **crítico** (roja) de las alertas. |
| **2 · ¿Por qué se rechaza?** | Los motivos principales en el tiempo (dónde empieza el salto) y una tabla con los últimos 5 minutos contra lo normal de cada motivo. |
| **3 · ¿Dónde?** | Gateways: transacciones y aceptación por gateway, y el estado de cada uno. |
| **4 · ¿El sistema responde bien?** | Transacciones por minuto, tiempo de respuesta (mediana y el 5 % más lento) y volumen contra lo normal. |
| **5 · ¿Qué marca?** | Aceptación por marca. |
| Detalle (colapsado) | Aceptación del rango, Fondos insuficientes / Do Not Honor, por marca, por producto, bancos y BINes. Solo consultan Athena cuando se abren. |

Ejemplos de la franja:

- *La aceptación bajó a 69,1 %. Lo normal a esta hora es 91,2 %. Motivo que más creció:
  91 · El emisor no responde — 6,8 por minuto; lo normal es 0,0.*
- *No están entrando transacciones. Lo normal a esta hora es 10,0 por minuto.*
- *Todo dentro de lo normal: 35 transacciones por minuto y 90,7 % de aceptación (lo normal:
  89,9 %).*
- Con más de 30 minutos de atraso de la ABT: *El dato está atrasado N minutos: puede faltar
  tráfico que todavía no se cargó, no necesariamente es una caída.*

## Umbrales (los de las alertas)

| Métrica | Atención | Crítico | Además |
|---|---|---|---|
| Aceptación | 1,5 puntos menos que lo normal | 4 puntos menos | z ≤ −2 |
| Denegadas | 2 veces lo normal | 4 veces | z ≥ 3 y al menos 2 por minuto de más |
| Transacciones | 30 % menos | 60 % menos | z ≤ −2 |
| Reversos | 3 veces lo normal | 6 veces | z ≥ 3 y al menos 1 por minuto de más |
| Cada motivo de rechazo | 2 veces lo normal | 4 veces | z ≥ 3 y al menos 2 por minuto de más |

El gráfico de la sección 1 dibuja las líneas de umbral. El estado (franja, indicadores y
tablas) además exige que la diferencia no sea casualidad (z), como las alertas.

El panel **Diferencia de aceptación contra lo normal** (detalle) pasa de una línea en
−3 puntos a las de las alertas: −1,5 (atención) y −4 (crítico). El panel de aceptación del
rango ya no dibuja las líneas fijas de 85 % y 80 %.

## Qué cambió respecto de la v19

| v19 | v20 |
|---|---|
| 8 indicadores con jerga (Δ, pp, ×, z) | Franja con la conclusión y 5 indicadores en palabras («69,1 % · normal 91,2 %») |
| Sin vista de la métrica contra sus umbrales | Gráfico «¿Estamos dentro de lo normal?» con botones Aceptación / Denegadas / Transacciones |
| Rechazos por cuadrante («quién rechaza») | Se saca hasta que la clasificación esté revisada. Quedan los motivos (gráfico y tabla) |
| Tabla de gateways con «z vol», «Δ acept. pp», «Deneg. ×» | Columnas en palabras: «Lo normal por min», «Diferencia (puntos)», «Denegadas (veces lo normal)» |
| Actualización cada 1 minuto | **Cada 5 minutos**, igual que la ventana de evaluación |
| 12 consultas al abrir | **8** |

Los botones cambian una variable oculta (`metrica`) y conservan el rango y todos los
filtros. Los indicadores Transacciones, Aceptación y Denegadas también llevan a su vista
con un clic. La consulta calcula solo la métrica elegida y las columnas se llaman igual para
las tres (Hoy, Lo normal, Atención, Crítico), así la leyenda no cambia. La unidad va en el
título: «Aceptación (%)», «Denegadas (por minuto)», «Transacciones totales (por minuto)».

La ventana de 5 minutos es la de por defecto. La de 15 minutos sigue disponible para
segmentos chicos.

## Corrección de un error de la v19

En «Procesamiento», la banda gris usaba `element_at(ar, cardinality(ar))`. Cuando un bucket
no tiene ningún día de referencia válido (feriados, madrugada, un segmento nuevo), eso pide
el elemento 0 y Athena corta la consulta con error. DuckDB devuelve NULL, por eso el test no
lo veía. Ahora usa `array_min` / `array_max`, que devuelven NULL. También está corregido en
`desvios_v19.json`.

## Cómo se validó

- `test_desvios_noc.py`: ejecuta el SQL real sobre 4 semanas sintéticas con incidentes
  conocidos (caída total, Decidir caído, Pos Legacy caído, aceptación de Paystore al 60 %
  con rechazos 91, reversos). Todo OK. Entre otras cosas verifica:
  - la frase de la franja en cada caso;
  - el motivo que más creció (91);
  - las líneas de atención y crítico de las tres métricas;
  - que la tabla de motivos marque el 91 crítico y el 51 normal;
  - que sin días de referencia no haya error;
  - **la carga cada 5 minutos:** con 5 minutos más de datos en la ABT, la ventana pasa de
    12:30–12:35 a 12:35–12:40 y el gráfico avanza un bucket.
  - 164 ejecuciones (41 consultas × 4 resoluciones) sin error. La v19 también pasa.
- `check_desvios_v20.py`: 41/41. Incluye:
  - el orden de las secciones;
  - que no se superpongan paneles;
  - la variable oculta y los links que la conservan;
  - los umbrales;
  - que toda consulta dependa del rango: cada actualización es una consulta nueva, el reuso
    de resultados de Athena (5 min) no sirve datos viejos.
- `trino_check/run.sh desvios_v20.json`: 84/84 en Trino 446 (Athena v3).
- **Grafana 10.4.7 real** con el resultado del SQL sintético. Se probó:
  - la franja, los indicadores y sus colores;
  - los tres botones (cambian la variable y el título, y conservan rango y filtros);
  - las tres vistas del gráfico con su leyenda;
  - la apertura de los detalles;
  - sin errores en la consola.

No se probó contra Athena con datos reales: tiempos y volúmenes se confirman al importarlo.
