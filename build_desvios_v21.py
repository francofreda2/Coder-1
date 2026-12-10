#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Genera "Desvíos · Payway" v21: la vista simple (mockup aprobado el 09/12/2026). Reemplaza a
la v20 en el mismo uid (payway-desvios).

Pensada para ver en pocos clics, con filtros, si está todo OK:

- Filtros: Gateway, Marca, Tipo de producto, Modalidad, Cliente (CUIT) y el período (selector de tiempo de Grafana).
  El resto de las variables quedan ocultas en "todos".
- Estado grande: OK / NO OK, con una frase que explica por qué.
- Transacciones por minuto y Aceptación: ahora contra lo normal, y un gráfico de línea
  de hoy contra lo normal (mediana de D-7 · D-14 · D-21 sin feriados, con su rango).
- ¿Dónde no está OK?: los gateways, marcas, tipos de producto y modalidades con problema. Clic para filtrar.
- Motivos de rechazo: los principales en el tiempo y los ultimos 5 minutos contra lo normal.
- Modalidad: cada una (Presente, E-commerce, Debito Automatico) contra lo normal.

Sin niveles de alerta. NO OK es un desvío grande y real (los umbrales "crítico" de la
lógica de desvíos, logica_desvios.py, con su prueba estadística); un desvío chico es OK.

    python3 build_desvios_v21.py
"""

import copy
import json
import sys

import build_desvios_abt as abt
import build_desvios_noc as nc
import build_desvios_v18 as v18
import build_desvios_v20 as v20
import logica_desvios as ld

ENTRADA = "desvios_v20.json"
SALIDA = "desvios_v21.json"
UID = v18.UID
TITULO = "Desvíos · Payway"
APROB = nc.APROB
VISIBLES = ["plataforma", "marca", "producto", "modalidad", "cuit"]
ETIQUETAS = {"plataforma": "Gateway", "marca": "Marca", "producto": "Tipo de producto",
             "modalidad": "Modalidad", "cuit": "Cliente (CUIT)"}
DIMS = ("plataforma", "marca", "producto", "modalidad")  # lo que filtra «¿Dónde no está OK?»
# Columna de filt con el valor de cada dimension (prod_f y mod_f se agregan en dims_base)
COL_DIM = {"plataforma": "gw", "marca": "marca_f", "producto": "prod_f", "modalidad": "mod_f"}
MODALIDADES = ["Presente", "E-commerce", "Débito Automático", "Indeterminado"]
ORDEN = v18.ORDEN_VARIABLES  # el resto queda oculto en "todos"

# Colores: los textos llevan delante la letra del estado y Grafana la saca y pinta.
COLORES = [("N", "#22C55E"), ("C", "#CF4360"), ("D", "#8b93a7")]
MAPEOS = [{"type": "regex", "options": {"pattern": "^%s\\|(.*)$" % l, "result": {"text": "$1", "color": c, "index": i}}}
          for i, (l, c) in enumerate(COLORES)]


def url_filtrar():
    """Este tablero filtrado por el gateway, la marca, el producto o la modalidad de la fila.
    El SQL arma el pedazo del filtro (columna `filtro`: el valor de la fila mas los otros
    filtros como estan), asi el link no repite ni pierde variables."""
    otros = "&".join("${%s:queryparam}" % v for v in ORDEN if v not in DIMS)
    return "/d/%s/?${__url_time_range}&${__data.fields.filtro}&%s" % (UID, otros)


# ---------------------------------------------------------------------------
# SQL
# ---------------------------------------------------------------------------

def sql_estado(dash):
    """Una fila: estado OK / NO OK / SIN DATOS, la frase y los textos de las dos tarjetas."""
    v = "e.vent"

    def pm(x, dec=1):
        return ld.num("1.0 * (%s) / %s" % (x, v), dec)
    lag = "date_diff('minute', l.gm, CAST(current_timestamp AT TIME ZONE 'UTC' AS timestamp))"
    atrasado = "COALESCE(l.gm < " + nc.FIN_RANGO + " - INTERVAL '" + str(ld.LAG_ALERTA_MIN) + "' MINUTE, true)"
    motivo = ("COALESCE(' Motivo principal: ' || " + v20.nombre_motivo("t") + " || '.', '')")
    no_ok = (
        "CASE\n"
        "      WHEN e.tipo = 'rech' AND e.bt1 THEN 'La aceptación está ' || " + ld.num("-e.dtaa") +
        " || ' puntos por debajo de lo normal: se aprueba el ' || " + ld.num("e.taa_act") +
        " || ' % (lo normal es ' || " + ld.num("e.taa_esp") + " || ' %).' || " + motivo + "\n"
        "      WHEN e.tipo = 'rech' THEN 'Se rechazan ' || " + ld.num("e.x_d") + " || ' veces más transacciones "
        "que lo normal (' || " + pm("e.act_d") + " || ' por minuto; lo normal es ' || " + pm("e.esp_d") + " || ').' || " + motivo + "\n"
        "      WHEN e.tipo = 'rev' THEN 'Hay ' || " + ld.num("e.x_r") + " || ' veces más reversos que lo normal (' || "
        + pm("e.act_r") + " || ' por minuto): respuestas que no llegan a tiempo.'\n"
        "      WHEN e.tipo = 'cero' THEN 'No están entrando transacciones. Lo normal a esta hora es ' || "
        "COALESCE(" + ld.num("IF(e.chica, e.esp_30 / " + str(ld.CHICA_MIN) + ".0, e.esp_t / " + v + ")") + ", '?') || ' por minuto.'\n"
        "      ELSE 'Entran ' || " + ld.num("-e.dvol_v", 0) + " || ' % menos transacciones que lo normal (' || "
        "IF(e.chica, " + ld.num("1.0 * e.act30 / " + str(ld.CHICA_MIN)) + ", " + pm("e.act_t") + ") || ' por minuto; lo normal es ' || "
        "IF(e.chica, " + ld.num("e.esp_30 / " + str(ld.CHICA_MIN) + ".0") + ", " + pm("e.esp_t") + ") || ').'\n"
        "    END")
    ok = ("'Todo dentro de lo normal: entran ' || " + pm("e.act_t", 0) + " || ' transacciones por minuto' || "
          "COALESCE(' y se aprueba el ' || " + ld.num("e.taa_act") + " || ' %', '') || "
          "COALESCE(' (lo normal: ' || " + ld.num("e.taa_esp") + " || ' %)', '') || '.'")
    sin_datos = ("CASE WHEN " + atrasado + " THEN 'El dato está atrasado ' || CAST(" + lag + " AS varchar) || "
                 "' minutos: lo que se ve puede no estar completo.'\n"
                 "    ELSE 'Poco movimiento para comparar: ' || CAST(e.act_t AS varchar) || "
                 "' transacciones en los últimos ' || CAST(" + v + " AS varchar) || ' minutos.' END")
    clase = ("CASE WHEN " + atrasado + " OR (e.st = 'nd' AND NOT e.chica) THEN 'D' "
             "WHEN e.st = 'crit' THEN 'C' ELSE 'N' END")
    return (
        "-- Estado de la vista simple: los ultimos $ventana minutos cerrados contra lo normal (mediana\n"
        "-- de " + ld.REF_TXT + " sin feriados). NO OK = desvio grande y real (umbral critico de\n"
        "-- logica_desvios.py con su z). Sin datos si la ABT esta atrasada o hay poco movimiento.\n"
        + v20.estado_base()
        + ld.estado_ctes("src") + ",\n"
        + v20.mmap(dash) + ",\n"
        + v20.ctes_motivos() + ",\n"
        "top1 AS (SELECT * FROM mx WHERE exc > 0 ORDER BY exc DESC LIMIT 1),\n"
        "z AS (SELECT e.*, l.gm, l.fin, " + clase + " AS clase, t.mot, t.var,\n"
        "  CASE WHEN " + atrasado + " OR (e.st = 'nd' AND NOT e.chica) THEN " + sin_datos + "\n"
        "       WHEN e.st = 'crit' THEN " + no_ok + "\n"
        "       ELSE " + ok + " END AS frase0\n"
        "  FROM est e CROSS JOIN lim2 l\n"
        "  LEFT JOIN top1 t ON true\n"
        "  LEFT JOIN mmap mm ON mm.cod = t.mot AND t.var = 'motivo_emisor')\n"
        "SELECT\n"
        "  clase || '|' || CASE clase WHEN 'N' THEN '✔ OK' WHEN 'C' THEN '✖ NO OK' ELSE '— SIN DATOS' END AS estado_txt,\n"
        "  clase || '|' || frase0 AS frase_txt,\n"
        "  CASE WHEN clase = 'D' THEN 'D|' WHEN sev_vol = 'crit' THEN 'C|✖ ' ELSE 'N|✔ ' END || "
        + ld.num("1.0 * act_t / vent", 0) + " || ' por minuto · normal ' || COALESCE(" + ld.num("esp_t / vent", 0) + ", '—') AS trx_txt,\n"
        "  CASE WHEN clase = 'D' THEN 'D|' WHEN sev_taa = 'crit' THEN 'C|✖ ' ELSE 'N|✔ ' END || "
        "COALESCE(" + ld.num("taa_act") + " || ' %', '—') || ' · normal ' || COALESCE(" + ld.num("taa_esp") + " || ' %', '—') AS acep_txt,\n"
        "  date_format(fin - vent * INTERVAL '1' MINUTE - INTERVAL '3' HOUR, '%H:%i') || ' a ' || "
        "date_format(fin - INTERVAL '3' HOUR, '%H:%i') AS ventana_txt,\n"
        "  st, tipo, clase, mot AS mot_top, ROUND(taa_act, 2) AS taa_act, ROUND(taa_esp, 2) AS taa_esp, act_t, esp_t\n"
        "FROM z"
    )


def filtro_sql(var="var", cod="cod"):
    """Pedazo de URL de la fila: su valor y los demas filtros (sin codificar: Grafana codifica)."""
    casos = " ".join("WHEN '%s' THEN '%s'" % (d, "&".join("${%s:queryparam}" % o for o in DIMS if o != d))
                     for d in DIMS)
    return "'var-' || %s || '=' || %s || '&' || CASE %s %s END" % (var, cod, var, casos)


def dims_estado(dims):
    """CTEs del estado (logica de desvios) por cada valor de cada dimension de `dims`. Deja `est`
    con var, cod y las columnas del estado."""
    extra = (", " + v18.lm.producto("a.instrmtyp") + " AS prod_f, (" + abt.modalidad() + ") AS mod_f ")
    union = "\n  UNION ALL ".join("SELECT '%s' AS var, %s AS cod, ts, cr, cmsg FROM filt" % (d, COL_DIM[d]) for d in dims)
    return (
        "WITH " + nc.GM + ",\n" + nc.LIM_ESTADO + ",\n"
        + nc.base(nc.V_ESTADO).replace("a.latencia_ms AS lat ", "a.latencia_ms AS lat" + extra, 1) + ",\n"
        "dim AS (" + union + "),\n"
        "agg AS (SELECT var, cod,\n  " + nc.sumas_estado() + "\n  FROM dim CROSS JOIN lim2 l GROUP BY var, cod),\n"
        "src AS (SELECT " + nc.src_estado("a.var, a.cod, ") + " FROM agg a CROSS JOIN lim2 l),\n"
        + ld.estado_ctes("src")
    )


def sql_donde(dash):
    """Gateways, marcas, tipos de producto y modalidades NO OK en los ultimos $ventana minutos
    (o una fila "Todo OK")."""
    texto = (
        "CASE WHEN e.tipo = 'rech' AND e.bt1 THEN 'aceptación ' || " + ld.num("-e.dtaa") + " || ' puntos abajo (' || "
        + ld.num("e.taa_act") + " || ' % contra ' || " + ld.num("e.taa_esp") + " || ' %)'\n"
        "     WHEN e.tipo = 'rech' THEN 'rechazos ' || " + ld.num("e.x_d") + " || ' veces lo normal'\n"
        "     WHEN e.tipo = 'rev' THEN 'reversos ' || " + ld.num("e.x_r") + " || ' veces lo normal'\n"
        "     WHEN e.tipo = 'cero' THEN 'no entran transacciones'\n"
        "     ELSE 'entran ' || " + ld.num("-e.dvol_v", 0) + " || ' % menos transacciones' END")
    marcas = ", ".join("('%s','%s')" % (val, txt) for val, txt in v18.lm.MARCAS)
    return (
        "-- ¿Dónde no está OK? Cada gateway, marca, tipo de producto y modalidad en los ultimos\n"
        "-- $ventana minutos contra lo normal, con la misma regla que el estado. Si no hay ninguno,\n"
        "-- una fila \"Todo OK\".\n"
        + dims_estado(DIMS) + ",\n"
        + nc.gw_values(json.load(open(nc.VARS_ABT, encoding="utf-8"))) + ",\n"
        "mnom AS (SELECT * FROM (VALUES " + marcas + ") AS v(cod, nombre)),\n"
        "malos AS (SELECT CASE e.var WHEN 'plataforma' THEN 'Gateway ' || " + nc.GW_NOMBRE % ("e.cod", "e.cod") + "\n"
        "            WHEN 'marca' THEN 'Marca ' || COALESCE(mn.nombre, e.cod)\n"
        "            WHEN 'producto' THEN 'Producto ' || e.cod\n"
        "            ELSE 'Modalidad ' || e.cod END AS donde,\n"
        "  " + texto + " AS que, e.cod, e.var\n"
        "  FROM est e\n"
        "  LEFT JOIN gwmap gm_ ON gm_.cod = e.cod AND e.var = 'plataforma'\n"
        "  LEFT JOIN mnom mn ON mn.cod = e.cod AND e.var = 'marca'\n"
        "  WHERE e.st = 'crit')\n"
        "SELECT 'C|✖ ' || donde AS \"Dónde\", que AS \"Qué pasa\", cod, var,\n"
        "  " + filtro_sql() + " AS filtro\n"
        "FROM malos\n"
        "UNION ALL\n"
        "SELECT 'N|✔ Todo OK en este filtro', '', '', '', '" + "&".join("${%s:queryparam}" % d for d in DIMS) + "'\n"
        "WHERE NOT EXISTS (SELECT 1 FROM malos)\n"
        "ORDER BY 1, 2"
    )


def sql_modalidad():
    """Una fila por modalidad: transacciones y aceptacion de ahora contra lo normal, y su estado."""
    orden = " ".join("WHEN '%s' THEN %d" % (m, i) for i, m in enumerate(MODALIDADES))

    def pm(x, dec):
        return ld.num("1.0 * (%s) / e.vent" % x, dec)
    return (
        "-- Modalidad: cada una en los ultimos $ventana minutos contra lo normal (mediana de\n"
        "-- " + ld.REF_TXT + " sin feriados), con la misma regla OK / NO OK que el estado.\n"
        + dims_estado(["modalidad"]) + "\n"
        "SELECT CASE WHEN e.st = 'crit' THEN 'C|✖ ' WHEN e.st = 'nd' AND NOT e.chica THEN 'D|— ' ELSE 'N|✔ ' END\n"
        "         || e.cod AS \"Modalidad\",\n"
        "  " + pm("e.act_t", 1) + " || ' (normal ' || COALESCE(" + pm("e.esp_t", 1).replace("1.0 * (e.esp_t)", "(e.esp_t)") + ", '—') || ')' AS \"Transacciones por minuto\",\n"
        "  COALESCE(" + ld.num("e.taa_act") + " || ' %', '—') || ' (normal ' || COALESCE(" + ld.num("e.taa_esp") + " || ' %', '—') || ')' AS \"Aceptación\",\n"
        "  CASE WHEN e.st = 'crit' THEN 'NO OK' WHEN e.st = 'nd' AND NOT e.chica THEN 'poco movimiento para comparar' ELSE 'OK' END AS \"Estado\",\n"
        "  " + filtro_sql("e.var", "e.cod") + " AS filtro\n"
        "FROM est e\n"
        "WHERE e.act_t > 0 OR COALESCE(e.esp_t, 0) > 0\n"
        "ORDER BY CASE e.cod " + orden + " ELSE 9 END"
    )


def sql_serie(k):
    """Hoy contra lo normal por bucket, con el rango normal: k = 'total' (por minuto) o 'taa' (%)."""
    joins, cols = nc.pivote_refs("agg", ["total", "aprob"])
    i3 = (1, 2, 3)
    if k == "taa":
        ar = ld.arr(*["IF(r%d_total >= 5, 100.0 * r%d_aprob / r%d_total)" % (i, i, i) for i in i3])
        hoy, div = "IF(total > 0, 100.0 * aprob / total)", ""
    else:
        ar = ld.arr(*["r%d_total" % i for i in i3])
        hoy, div = "1.0 * total / NULLIF(mins, 0)", " / NULLIF(mins, 0)"
    return (
        "-- " + ("Aceptación" if k == "taa" else "Transacciones por minuto") + ": hoy contra lo normal (mediana del\n"
        "-- mismo bucket en " + ld.REF_TXT + " sin feriados) y el rango normal (minimo y maximo).\n"
        "WITH " + nc.GM + ",\n" + nc.LIM_RANGO + ",\n"
        + nc.base(nc.V_RANGO_REF) + ",\n"
        "x AS (SELECT ep, ts + ep * INTERVAL '1' HOUR AS tsa, cr FROM (\n"
        "  SELECT f.*, " + nc.epoca_de("l.t0", "l.t1") + " AS ep FROM filt f CROSS JOIN lim l)\n"
        "  WHERE ep IS NOT NULL AND cmsg<>'1420'),\n"
        "agg AS (SELECT " + nc.bucket("tsa") + " AS time, ep, COUNT(*) AS total,\n"
        "  SUM(CASE WHEN cr IN" + APROB + " THEN 1 ELSE 0 END) AS aprob FROM x GROUP BY 1, 2),\n"
        "hay AS (SELECT DISTINCT ep FROM agg),\n"
        + nc.GRID + ",\n"
        "piv AS (SELECT g.time, " + nc.MINUTOS + " AS mins,\n"
        "  COALESCE(a.total, 0) AS total, COALESCE(a.aprob, 0) AS aprob,\n  " + ",\n  ".join(cols) + "\n"
        "  FROM grid g CROSS JOIN lim l\n"
        "  LEFT JOIN agg a ON a.time = g.time AND a.ep = 0\n  " + "\n  ".join(joins) + "),\n"
        "r AS (SELECT piv.*, " + ar + " AS ar FROM piv)\n"
        "SELECT time,\n"
        "  ROUND(" + hoy + ", 2) AS \"Hoy\",\n"
        "  ROUND(" + ld.med("ar") + div + ", 2) AS \"Lo normal\",\n"
        "  ROUND(array_min(ar)" + div + ", 2) AS \"Mínimo normal\",\n"
        "  ROUND(array_max(ar)" + div + ", 2) AS \"Máximo normal\"\n"
        "FROM r ORDER BY 1"
    )


# ---------------------------------------------------------------------------
# Paneles
# ---------------------------------------------------------------------------

def target(sql):
    return nc.target(sql)


def stat(pid, title, field, grid, desc, size, fuente=2000):
    p = nc.stat(pid, title, field, 0, 0, desc, fuente=fuente, mappings=MAPEOS)
    p["gridPos"] = grid
    p["options"]["colorMode"] = "background_solid"
    p["options"]["text"] = {"valueSize": size}
    return p


def serie(pid, title, desc, grid, k):
    def prop(i, v):
        return {"id": i, "value": v}

    def ovn(n, *props):
        return {"matcher": {"id": "byName", "options": n}, "properties": list(props)}
    gris = "#8b93a7"
    oculto = prop("custom.hideFrom", {"legend": True, "tooltip": False, "viz": False})
    p = nc.timeseries(
        pid, title, desc, grid, [target(sql_serie(k))], "percent" if k == "taa" else "short",
        overrides=[ovn("Hoy", prop("color", {"fixedColor": "#5794F2", "mode": "fixed"}), prop("custom.lineWidth", 3)),
                   ovn("Lo normal", prop("color", {"fixedColor": "#c4c7d0", "mode": "fixed"}), prop("custom.lineWidth", 2),
                       prop("custom.lineStyle", {"dash": [2, 4], "fill": "dot"})),
                   ovn("Máximo normal", prop("custom.fillBelowTo", "Mínimo normal"), prop("custom.lineWidth", 0),
                       prop("custom.fillOpacity", 18), prop("color", {"fixedColor": gris, "mode": "fixed"}), oculto),
                   ovn("Mínimo normal", prop("custom.lineWidth", 0),
                       prop("color", {"fixedColor": gris, "mode": "fixed"}), oculto)],
        legend_calcs=["lastNotNull"], extra_defaults={"decimals": 1},
        custom={} if k == "taa" else {"axisSoftMin": 0})
    return p


def tabla_donde(dash):
    def colu(n, *props):
        return {"matcher": {"id": "byName", "options": n}, "properties": list(props)}
    return {
        "datasource": dict(nc.DS),
        "description": ("Gateways, marcas, tipos de producto y modalidades que no están OK en los últimos minutos, contra "
                        "lo normal de cada uno a esta hora. Clic en uno para ver solo ese caso. Si todo está "
                        "bien, dice «Todo OK en este filtro»."),
        "fieldConfig": {
            "defaults": {"custom": {"align": "auto", "cellOptions": {"type": "auto"}, "inspect": False,
                                    "filterable": False}, "mappings": [], "thresholds": nc.thr(("green", None))},
            "overrides": [
                colu("Dónde", {"id": "mappings", "value": MAPEOS},
                     {"id": "custom.cellOptions", "value": {"type": "color-text"}},
                     {"id": "custom.width", "value": 380},
                     {"id": "links", "value": [v18.data_link("Ver solo este", url_filtrar())]}),
                colu("cod", {"id": "custom.hidden", "value": True}),
                colu("var", {"id": "custom.hidden", "value": True}),
                colu("filtro", {"id": "custom.hidden", "value": True})]},
        "gridPos": {"h": 8, "w": 24, "x": 0, "y": 15}, "id": 2020,
        "options": {"cellHeight": "md", "footer": {"show": False, "reducer": ["sum"], "countRows": False, "fields": ""},
                    "showHeader": True},
        "pluginVersion": "10.4.7",
        "targets": [target(sql_donde(dash))],
        "title": "¿Dónde no está OK?",
        "type": "table",
    }


def sql_motivos(dash):
    """Cada motivo de rechazo en los ultimos 5 minutos contra lo normal de ese motivo.
    NO OK = la misma regla que el estado para rechazos (umbral mayor de logica_desvios.py)."""
    return (
        "-- Motivos de rechazo: los ultimos $ventana minutos cerrados contra lo normal de cada motivo\n"
        "-- (mediana de " + ld.REF_TXT + " sin feriados). NO OK: " + str(ld.DEN_X[1]) + " veces lo normal o mas,\n"
        "-- al menos 2 rechazos por minuto de mas y z >= " + str(ld.Z_DEN) + " (que no sea casualidad).\n"
        + v20.estado_base()
        + v20.mmap(dash) + ",\n"
        + v20.ctes_motivos() + "\n"
        "SELECT CASE m.st WHEN 'crit' THEN 'C|✖ ' ELSE 'N|✔ ' END || " + v20.nombre_motivo("m") + " AS \"Motivo\",\n"
        "  ROUND(1.0 * m.a / m.vent, 1) AS \"Ahora (por min)\",\n"
        "  ROUND(m.e / m.vent, 1) AS \"Lo normal (por min)\",\n"
        "  ROUND(100.0 * m.a / NULLIF(SUM(m.a) OVER (), 0), 0) AS \"Del total\"\n"
        "FROM mx m LEFT JOIN mmap mm ON mm.cod = m.mot AND m.var = 'motivo_emisor'\n"
        "WHERE m.a > 0 OR COALESCE(m.e, 0) >= m.vent\n"
        "ORDER BY CASE m.st WHEN 'crit' THEN 0 ELSE 1 END, m.a DESC\n"
        "LIMIT 8"
    )


def linea_motivos(dash):
    p = nc.timeseries(
        2030, "Motivos de rechazo · rechazos por minuto",
        "Rechazos por minuto de los 6 motivos con el pico más alto del período: se ve cuándo salta "
        "cada uno. Los minutos sin rechazos valen 0.",
        {"h": 8, "w": 12, "x": 0, "y": 23}, [target(v20.sql_motivos_series(dash))], "short",
        transformations=[nc.filtro_campos(["time", "metric", "cod", "var", "por_min"]),
                         {"id": "partitionByValues",
                          "options": {"fields": ["metric", "cod", "var"], "keepFields": False,
                                      "naming": {"asLabels": True}}}],
        extra_defaults={"displayName": "${__field.labels.metric}", "decimals": 1},
        legend_calcs=["lastNotNull"], custom={"axisSoftMin": 0})
    return p


def tabla_motivos(dash):
    def colu(n, *props):
        return {"matcher": {"id": "byName", "options": n}, "properties": list(props)}
    return {
        "datasource": dict(nc.DS),
        "description": ("Cada motivo de rechazo en los últimos 5 minutos contra lo normal de ese motivo a esta "
                        "hora. ✖ NO OK si se rechaza mucho más que lo normal (%s veces o más) y no es "
                        "casualidad. «Del total» es la parte de los rechazos de ahora." % ld.DEN_X[1]),
        "fieldConfig": {
            "defaults": {"custom": {"align": "auto", "cellOptions": {"type": "auto"}, "inspect": False,
                                    "filterable": False}, "mappings": [], "thresholds": nc.thr(("green", None))},
            "overrides": [
                colu("Motivo", {"id": "mappings", "value": MAPEOS},
                     {"id": "custom.cellOptions", "value": {"type": "color-text"}},
                     {"id": "custom.width", "value": 250}),
                colu("Ahora (por min)", {"id": "decimals", "value": 1}),
                colu("Lo normal (por min)", {"id": "decimals", "value": 1}),
                colu("Del total", {"id": "unit", "value": "percent"}, {"id": "decimals", "value": 0})]},
        "gridPos": {"h": 8, "w": 12, "x": 12, "y": 23}, "id": 2031,
        "options": {"cellHeight": "sm", "footer": {"show": False, "reducer": ["sum"], "countRows": False, "fields": ""},
                    "showHeader": True},
        "pluginVersion": "10.4.7",
        "targets": [target(sql_motivos(dash))],
        "title": "Motivos de rechazo · últimos 5 minutos",
        "type": "table",
    }


def tabla_modalidad():
    def colu(n, *props):
        return {"matcher": {"id": "byName", "options": n}, "properties": list(props)}
    return {
        "datasource": dict(nc.DS),
        "description": ("Cada modalidad en los últimos 5 minutos: transacciones por minuto y aceptación, "
                        "contra lo normal a esta hora. Clic en una para ver solo esa modalidad."),
        "fieldConfig": {
            "defaults": {"custom": {"align": "auto", "cellOptions": {"type": "auto"}, "inspect": False,
                                    "filterable": False}, "mappings": [], "thresholds": nc.thr(("green", None))},
            "overrides": [
                colu("Modalidad", {"id": "mappings", "value": MAPEOS},
                     {"id": "custom.cellOptions", "value": {"type": "color-text"}},
                     {"id": "custom.width", "value": 300},
                     {"id": "links", "value": [v18.data_link("Ver solo esta modalidad", url_filtrar())]}),
                colu("filtro", {"id": "custom.hidden", "value": True})]},
        "gridPos": {"h": 6, "w": 24, "x": 0, "y": 31}, "id": 2040,
        "options": {"cellHeight": "md", "footer": {"show": False, "reducer": ["sum"], "countRows": False, "fields": ""},
                    "showHeader": True},
        "pluginVersion": "10.4.7",
        "targets": [target(sql_modalidad())],
        "title": "Modalidad · últimos 5 minutos",
        "type": "table",
    }


def paneles(dash):
    regla = ("NO OK es un desvío grande y real contra lo normal de esta hora (mediana del mismo horario "
             "en " + ld.REF_TXT + ", sin feriados): la aceptación %s puntos o más por debajo, las "
             "transacciones %s %% o más abajo (o ninguna), o rechazos o reversos varias veces lo normal; "
             "siempre que la diferencia no sea casualidad. Un desvío chico cuenta como OK. Se miran los "
             "últimos 5 minutos completos." % (("%g" % ld.LIM_TAA[1]).replace(".", ","), ld.LIM_VOL[1]))
    estado = stat(2000, "Estado · últimos 5 minutos", "estado_txt", {"h": 4, "w": 5, "x": 0, "y": 0},
                  regla, 34, fuente=None)
    estado["datasource"] = dict(nc.DS)
    estado["targets"] = [target(sql_estado(dash))]
    P = [estado,
         stat(2001, "¿Qué pasa?", "frase_txt", {"h": 4, "w": 19, "x": 5, "y": 0}, regla, 20),
         stat(2002, "Transacciones por minuto", "trx_txt", {"h": 3, "w": 12, "x": 0, "y": 4},
              "Transacciones por minuto en los últimos 5 minutos (sin reversos) y lo normal a esta hora.", 24),
         stat(2003, "Aceptación", "acep_txt", {"h": 3, "w": 12, "x": 12, "y": 4},
              "Porcentaje de transacciones aprobadas en los últimos 5 minutos y lo normal a esta hora.", 24),
         serie(2010, "Transacciones por minuto · hoy contra lo normal",
               "Azul: hoy. Punteada: lo normal (mediana del mismo horario en " + ld.REF_TXT + ", sin "
               "feriados). Banda gris: entre el mínimo y el máximo de esos días.",
               {"h": 8, "w": 12, "x": 0, "y": 7}, "total"),
         serie(2011, "Aceptación · hoy contra lo normal",
               "Azul: hoy. Punteada: lo normal (mediana del mismo horario en " + ld.REF_TXT + ", sin "
               "feriados). Banda gris: entre el mínimo y el máximo de esos días.",
               {"h": 8, "w": 12, "x": 12, "y": 7}, "taa"),
         tabla_donde(dash),
         linea_motivos(dash),
         tabla_motivos(dash),
         tabla_modalidad()]
    P[6]["gridPos"]["y"] = 15
    return P


def main():
    dash = json.load(open(ENTRADA, encoding="utf-8"))
    nuevos = paneles(dash)
    # CUIT: aceptar '$__all' tambien aca
    for p in nuevos:
        for t in p.get("targets") or []:
            if t.get("rawSQL"):
                t["rawSQL"] = t["rawSQL"].replace(v18.CUIT_ALL_VIEJO, v18.CUIT_ALL_NUEVO)
    dash["panels"] = nuevos

    lista = []
    for v in dash["templating"]["list"]:
        v = copy.deepcopy(v)
        if v["name"] == "metrica":
            continue
        if v["name"] in VISIBLES:
            v["hide"] = 0
            v["label"] = ETIQUETAS[v["name"]]
        else:
            v["hide"] = 2  # oculta: queda en "todos" (o 5 minutos / resolucion automatica)
        lista.append(v)
    orden = {n: i for i, n in enumerate(VISIBLES)}
    lista.sort(key=lambda v: orden.get(v["name"], 99))
    dash["templating"]["list"] = lista

    dash["links"] = [{"asDropdown": False, "icon": "sync", "includeVars": False, "keepTime": True, "tags": [],
                      "targetBlank": False, "title": "Volver a todos",
                      "tooltip": "Saca los filtros y mantiene el período", "type": "link", "url": "/d/%s/" % UID}]
    dash["refresh"] = "5m"
    dash["time"] = {"from": "now-6h", "to": "now"}
    dash.setdefault("timepicker", {})["refresh_intervals"] = ["1m", "5m", "15m"]
    dash.update(uid=UID, title=TITULO, version=1)
    dash.pop("id", None)
    dash["description"] = ("¿Está todo OK? Estado OK / NO OK de los últimos 5 minutos contra lo normal a esta "
                           "hora, transacciones y aceptación de hoy contra lo normal, y dónde no está OK. "
                           "Filtros: gateway, marca, tipo de producto, modalidad, cliente y período. Se actualiza cada 5 minutos.")

    salida = json.dumps(dash, ensure_ascii=False, indent=2)
    json.loads(salida)
    open(SALIDA, "w", encoding="utf-8").write(salida)
    n = sum(1 for p in nuevos for t in p.get("targets") or [] if t.get("rawSQL"))
    print("OK")
    print("  paneles:   %d (%d consultas)" % (len(nuevos), n))
    print("  filtros:   %s" % ", ".join(ETIQUETAS[v] for v in VISIBLES))
    print("  salida:    %s" % SALIDA)


if __name__ == "__main__":
    sys.exit(main())
