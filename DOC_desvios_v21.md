# Desvíos · Payway · v21 (vista simple)

Reemplaza a la v20 en el mismo uid (`payway-desvios`). Sirve para ver en pocos clics, con
filtros, **si está todo OK o no**. No muestra niveles de alerta.

## Cómo se usa

1. Arriba, los filtros: **Gateway**, **Marca**, **Tipo de producto**, **Modalidad**,
   **Cliente (CUIT)** y el período (selector de tiempo de Grafana, por defecto las últimas 6 horas).
2. **Estado**: **✔ OK** (verde), **✖ NO OK** (rojo) o **— SIN DATOS** (gris). Al lado, una
   frase que dice por qué. Por ejemplo:
   - *La aceptación está 22,1 puntos por debajo de lo normal: se aprueba el 69,1 % (lo
     normal es 91,2 %). Motivo principal: 91 · El emisor no responde.*
   - *No están entrando transacciones. Lo normal a esta hora es 10,0 por minuto.*
   - *Todo dentro de lo normal: entran 35 transacciones por minuto y se aprueba el 89,1 % (lo
     normal: 90,9 %).*
3. **Transacciones por minuto** y **Aceptación**: el valor de ahora contra lo normal, en
   verde o rojo. Debajo, un gráfico de línea de hoy contra lo normal.
4. **¿Dónde no está OK?**: los gateways, las marcas, los tipos de producto y las modalidades
   con problema. Un clic filtra todo el tablero a ese caso. Si no hay ninguno, dice «Todo OK en este filtro».
5. **Motivos de rechazo**:
   - un gráfico de línea de los motivos principales por minuto, para ver cuándo salta cada uno;
   - una tabla de los últimos 5 minutos: cada motivo ahora contra lo normal, con ✔ / ✖ y la
     parte que representa de los rechazos.

   Un motivo es ✖ si se rechaza 4 veces lo normal o más y no es casualidad.
6. **Modalidad**: Presente, E-commerce y Débito Automático. Para cada una:
   transacciones por minuto y aceptación de ahora contra lo normal, con ✔ OK o ✖ NO OK. Un
   clic filtra a esa modalidad.
7. **Volver a todos** (arriba a la derecha) saca los filtros y mantiene el período.

Se actualiza solo cada 5 minutos.

## Qué es "lo normal" y cuándo es NO OK

- **Lo normal** es el mismo horario del mismo día de las últimas 3 semanas (D-7, D-14,
  D-21), sin feriados: la mediana, y una banda gris entre el mínimo y el máximo.
- **NO OK** es un desvío grande y real en los últimos 5 minutos:
  - la aceptación 4 puntos o más por debajo de lo normal;
  - las transacciones 60 % o más abajo, o ninguna;
  - los rechazos o los reversos varias veces lo normal.

  En todos los casos, además, la diferencia no puede ser casualidad. Un desvío chico cuenta
  como OK.
- **SIN DATOS** aparece si la carga de la ABT está atrasada más de 30 minutos o si hay muy
  poco movimiento para comparar (menos de 50 transacciones en 5 minutos).

Es la misma lógica de desvíos de las versiones anteriores (`logica_desvios.py`), mostrada
solo como OK / NO OK.

## Qué se fue respecto de la v20

- Niveles de atención y crítico, umbrales dibujados, la franja larga.
- Los botones de métrica.
- Las secciones de gateways, sistema y marcas, y los detalles colapsados. Los motivos de
  rechazo volvieron en versión simple (ver arriba).

Banco, motivos, ventana y resolución quedan ocultos en «todos» (5
minutos, resolución automática).

El tablero detallado sigue en el repo (`desvios_v20.json`, guía `DOC_desvios_v20.md`). Si el
NOC lo quiere, se puede importar con otro uid para que conviva con esta vista.

## Cómo se validó

- `test_desvios_v21.py`: ejecuta el SQL sobre la ABT0 sintética de 4 semanas
  (`test_desvios_noc.py`). Todo OK. Verifica:
  - NO OK por aceptación con el motivo 91;
  - Decidir OK;
  - Decidir y Pos Legacy caídos ("No están entrando transacciones");
  - SIN DATOS por atraso y por poco movimiento;
  - «¿Dónde no está OK?» con Paystore, Visa y Crédito, y «Todo OK» cuando corresponde;
  - el filtro Tipo de producto (Crédito NO OK; Marcas Privadas trae las tarjetas PC);
  - la modalidad: Presente NO OK y E-commerce OK, en su panel, en «¿Dónde no está OK?» y como filtro;
  - los motivos de rechazo: el 91 ✖ y el 51 ✔, y en el gráfico el 91 saltando a las 15:00;
  - los gráficos;
  - que con 5 minutos más de datos la ventana avance.

  28 ejecuciones (7 consultas × 4 resoluciones) sin error.
- `check_desvios_v21.py`: 38/38. Entre otras cosas, que ningún título ni descripción hable
  de atención, crítico ni alertas.
- `trino_check/run.sh desvios_v21.json`: 14/14 en Trino 446 (Athena v3).
- **Grafana 10.4.7 real** con datos simulados. Se probó:
  - la vista general NO OK y la vista Decidir OK;
  - el clic en «Gateway Paystore», «Producto Crédito» y la modalidad «E-commerce»: cada uno
    deja ese filtro puesto y conserva los demás y el período;
  - sin errores en la consola.

No se probó contra Athena con datos reales.
