#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Genera "Desvíos · NOC" v20 a partir de la v19 (mockup aprobado el 08/12/2026).

Pensado para que lo lea cualquiera, no solo el NOC:

- Arriba, una franja que dice en una frase qué pasa ("La aceptación bajó a 80 %. Lo
  normal a esta hora es 91,5 %. Motivo que más creció: 91 · El emisor no responde...")
  y cinco indicadores en palabras: transacciones, aceptación, denegadas, reversos y
  frescura del dato, cada uno con su valor normal al lado.
- 1 · ¿Estamos dentro de lo normal?: un gráfico de líneas con tres botones
  (Aceptación / Denegadas / Transacciones totales). Muestra hoy, lo normal (mediana de
  D-7 · D-14 · D-21 sin feriados), el rango normal y las líneas de atención y crítico
  de las alertas. Los botones cambian una variable oculta (metrica) y la consulta
  calcula solo esa métrica, con columnas de igual nombre (la leyenda no cambia).
- 2 · ¿Por qué se rechaza?: los motivos principales en el tiempo y una tabla de los
  últimos minutos contra lo normal. Se saca la clasificación por cuadrante ("quién
  rechaza") hasta que esté revisada.
- 3 Gateways, 4 ¿El sistema responde bien?, 5 ¿Qué marca? y los detalles colapsados.
- Se actualiza cada 5 minutos, como la ventana de evaluación.

    python3 build_desvios_v20.py
"""

import copy
import json
import sys

import build_desvios_noc as nc
import build_desvios_v18 as v18
import logica_desvios as ld

ENTRADA = "desvios_v19.json"
VARS_ABT = "abt_vars_nuevos.json"
SALIDA = "desvios_v20.json"
UID = v18.UID
ORDEN_VARIABLES = v18.ORDEN_VARIABLES + ["metrica"]
APROB = nc.APROB
SEV = ld.mapeos_severidad()


def n_es(x):
    """Numero para un texto: 1.5 -> '1,5', 4 -> '4'."""
    return ("%g" % x).replace(".", ",")


# ---------------------------------------------------------------------------
# URLs y variable de la metrica
# ---------------------------------------------------------------------------

def otros(*excluir):
    return "&".join("${%s:queryparam}" % v for v in ORDEN_VARIABLES if v not in excluir)


def url_metrica(valor):
    return "/d/%s/?${__url_time_range}&var-metrica=%s&%s" % (UID, valor, otros("metrica"))


def url_motivo(var, cod):
    """Filtra por un motivo (de emisor o adquirente); el otro tipo de motivo vuelve a todos."""
    return "/d/%s/?${__url_time_range}&var-%s=%s&%s" % (
        UID, var, cod, otros("motivo_emisor", "motivo_adqte"))


METRICAS = [("taa", "Aceptación"), ("den", "Denegadas"), ("total", "Transacciones totales")]
TEXTO_METRICA = {"taa": "Aceptación (%)", "den": "Denegadas (por minuto)",
                 "total": "Transacciones totales (por minuto)"}
METRICA = "COALESCE(NULLIF('${metrica:raw}',''),'taa')"

VAR_METRICA = {
    "current": {"selected": True, "text": "Aceptación (%)", "value": "taa"},
    "description": "Qué muestra el gráfico «¿Estamos dentro de lo normal?». Se cambia con sus botones.",
    "hide": 2, "includeAll": False, "label": "Qué mirar", "multi": False, "name": "metrica",
    "options": [{"selected": v == "taa", "text": TEXTO_METRICA[v], "value": v} for v, _ in METRICAS],
    "query": ", ".join("%s : %s" % (TEXTO_METRICA[v], v) for v, _ in METRICAS),
    "queryValue": "", "skipUrlSync": False, "type": "custom",
}

# ---------------------------------------------------------------------------
# Motivos de rechazo
# ---------------------------------------------------------------------------

# Nombres para leer de corrido; los codigos que no estan aca toman el texto de la
# variable "Motivo emisor".
NOMBRES_EMISOR = {
    "51": "Fondos insuficientes", "05": "No autorizada por el banco (Do Not Honor)",
    "54": "Tarjeta vencida", "55": "PIN incorrecto", "57": "Transacción no permitida",
    "59": "Sospecha de fraude", "61": "Excede el límite", "62": "Tarjeta restringida",
    "63": "Violación de seguridad", "65": "Excede la cantidad permitida",
    "83": "Fraude (Mastercard)", "91": "El emisor no responde", "96": "Error del sistema",
    "01": "Llamar al emisor", "14": "Tarjeta inválida", "41": "Tarjeta perdida",
    "43": "Tarjeta robada",
}


def mmap(dash):
    var = [v for v in dash["templating"]["list"] if v["name"] == "motivo_emisor"][0]
    filas = []
    for o in var["options"]:
        if o["value"] == "$__all":
            continue
        cod = o["value"]
        nombre = NOMBRES_EMISOR.get(cod) or o["text"].split(" - ", 1)[-1]
        filas.append("('%s','%s · %s')" % (cod, cod, nombre.replace("'", "''")))
    return "mmap AS (SELECT * FROM (VALUES " + ",".join(filas) + ") AS v(cod, nombre))"


MOT = "COALESCE(nri, ciss_norm, '?')"
MOT_VAR = "IF(nri IS NOT NULL, 'motivo_adqte', 'motivo_emisor')"


def nombre_motivo(t, mm="mm"):
    return ("(CASE WHEN {t}.var = 'motivo_adqte' THEN 'Rechazo interno ' || {t}.mot "
            "WHEN {t}.mot = '?' THEN 'Sin código' "
            "ELSE COALESCE({mm}.nombre, 'Código ' || {t}.mot) END)").format(t=t, mm=mm)


def ctes_motivos():
    """Denegadas por motivo en la ventana de estado y en la misma franja de cada dia de
    referencia. `mx` trae a (ahora), e (lo normal: mediana sin feriados ni dias sin dato),
    x (veces lo normal), z, y el estado con la regla de denegadas de las alertas.
    Necesita lim2 y src (la fila de estado)."""
    casos = ["WHEN ts >= l.fin - l.vent * INTERVAL '1' MINUTE AND ts < l.fin THEN 0"]
    for i, h in enumerate(nc.H, 1):
        casos.append("WHEN ts >= l.fin - l.vent * INTERVAL '1' MINUTE - INTERVAL '%d' HOUR "
                     "AND ts < l.fin - INTERVAL '%d' HOUR THEN %d" % (h, h, i))
    refs = ["IF(s.r%d_t IS NULL, NULL, mp.r%d)" % (i, i) for i in (1, 2, 3)]
    e = ld.med(ld.arr(*refs))
    return (
        "mw AS (SELECT " + MOT + " AS mot, " + MOT_VAR + " AS var, CASE " + " ".join(casos) + " END AS ep\n"
        "  FROM filt CROSS JOIN lim2 l WHERE cmsg<>'1420' AND cr NOT IN" + APROB + "),\n"
        "mp AS (SELECT mot, var, SUM(IF(ep = 0, 1, 0)) AS a, SUM(IF(ep = 1, 1, 0)) AS r1,\n"
        "  SUM(IF(ep = 2, 1, 0)) AS r2, SUM(IF(ep = 3, 1, 0)) AS r3\n"
        "  FROM mw WHERE ep IS NOT NULL GROUP BY 1, 2),\n"
        "mx0 AS (SELECT mp.mot, mp.var, mp.a, " + e + " AS e, s.vent FROM mp CROSS JOIN src s),\n"
        "mx AS (SELECT mx0.*, a - COALESCE(e, 0) AS exc, a / GREATEST(COALESCE(e, 0), 1) AS x,\n"
        "  (a - COALESCE(e, 0)) / sqrt(2 * GREATEST(COALESCE(e, 0), 1)) AS z,\n"
        "  CASE WHEN a - COALESCE(e, 0) >= 2 * vent AND (a - COALESCE(e, 0)) / sqrt(2 * GREATEST(COALESCE(e, 0), 1)) >= " + str(ld.Z_DEN) + "\n"
        "       THEN CASE WHEN a / GREATEST(COALESCE(e, 0), 1) >= " + str(ld.DEN_X[1]) + " THEN 'crit'\n"
        "                 WHEN a / GREATEST(COALESCE(e, 0), 1) >= " + str(ld.DEN_X[0]) + " THEN 'warn' ELSE 'ok' END\n"
        "       ELSE 'ok' END AS st\n"
        "  FROM mx0)"
    )


def estado_base():
    """CTEs comunes del estado: ultimo minuto, ventana, datos, sumas y la fila src."""
    return (
        "WITH " + nc.GM + ",\n" + nc.LIM_ESTADO + ",\n"
        + nc.base(nc.V_ESTADO) + ",\n"
        "agg AS (SELECT\n  " + nc.sumas_estado() + "\n  FROM filt CROSS JOIN lim2 l),\n"
        "src AS (SELECT " + nc.src_estado() + " FROM agg a CROSS JOIN lim2 l),\n"
    )


# ---------------------------------------------------------------------------
# Indicadores y franja "¿Qué está pasando?"
# ---------------------------------------------------------------------------

def sql_resumen(dash):
    v = "e.vent"

    def pm(x, dec=1):
        return ld.num("1.0 * (%s) / %s" % (x, v), dec)

    def con_normal(sev, ahora, normal, sufijo="", sufijo_normal=""):
        return ld.con_sev(sev, ahora + " || '" + sufijo + " · normal ' || COALESCE(" + normal + " || '" + sufijo_normal + "', 'sin referencia')")

    lag = "date_diff('minute', l.gm, CAST(current_timestamp AT TIME ZONE 'UTC' AS timestamp))"
    atrasado = "COALESCE(l.gm < " + nc.FIN_RANGO + " - INTERVAL '" + str(ld.LAG_ALERTA_MIN) + "' MINUTE, true)"
    motivo = ("COALESCE(' Motivo que más creció: ' || " + nombre_motivo("t") + " || ' — ' || "
              + ld.num("1.0 * t.a / t.vent") + " || ' por minuto; lo normal es ' || "
              + ld.num("COALESCE(t.e, 0) / t.vent") + " || '.', '')")
    frase = (
        "CASE\n"
        "    WHEN e.tipo = 'rech' AND e.bt0 THEN 'La aceptación bajó a ' || " + ld.num("e.taa_act") +
        " || ' %. Lo normal a esta hora es ' || " + ld.num("e.taa_esp") + " || ' %.'\n"
        "    WHEN e.tipo = 'rech' THEN 'Suben las denegadas: ' || " + pm("e.act_d") +
        " || ' por minuto, ' || " + ld.num("e.x_d") + " || ' veces lo normal (' || " + pm("e.esp_d") + " || ').'\n"
        "    WHEN e.tipo = 'rev' THEN 'Suben los reversos: ' || " + pm("e.act_r") +
        " || ' por minuto, ' || " + ld.num("e.x_r") + " || ' veces lo normal (' || " + pm("e.esp_r") + " || ').'\n"
        "    WHEN e.tipo = 'cero' THEN 'No están entrando transacciones. Lo normal a esta hora es ' || "
        "COALESCE(" + ld.num("IF(e.chica, e.esp_30 / " + str(ld.CHICA_MIN) + ".0, e.esp_t / " + v + ")") + ", '?') || ' por minuto.'\n"
        "    WHEN e.tipo = 'vol' THEN 'Entran menos transacciones que lo normal: ' || "
        "IF(e.chica, " + ld.num("1.0 * e.act30 / " + str(ld.CHICA_MIN)) + ", " + pm("e.act_t") + ") || ' por minuto contra ' || "
        "IF(e.chica, " + ld.num("e.esp_30 / " + str(ld.CHICA_MIN) + ".0") + ", " + pm("e.esp_t") + ") || ' (' || "
        + ld.con_signo("e.dvol_v", 0) + " || ' %).'\n"
        "    WHEN e.tipo = 'info' THEN 'Entran más transacciones que lo normal: ' || " + pm("e.act_t") +
        " || ' por minuto' || COALESCE(' contra ' || " + pm("e.esp_t") + " || ' (' || " + ld.con_signo("e.dvol_v", 0) + " || ' %)', '') || '.'\n"
        "    WHEN e.tipo = 'nd' THEN 'Hay poco volumen para evaluar en ' || CAST(" + v + " AS varchar) || "
        "' minutos (menos de " + str(ld.PISO) + " transacciones): ' || " + pm("e.act_t") + " || ' por minuto.'\n"
        "    ELSE 'Todo dentro de lo normal: ' || " + pm("e.act_t", 0) + " || ' transacciones por minuto y ' || "
        "COALESCE(" + ld.num("e.taa_act") + " || ' % de aceptación', 'sin aprobadas') || "
        "COALESCE(' (lo normal: ' || " + ld.num("e.taa_esp") + " || ' %)', '') || '.'\n"
        "  END"
    )
    return (
        "-- Franja \"¿Qué está pasando?\" e indicadores: los ultimos $ventana minutos cerrados contra\n"
        "-- lo normal (mediana de " + ld.REF_TXT + " sin feriados), con la logica de las alertas.\n"
        + estado_base()
        + ld.estado_ctes("src") + ",\n"
        + mmap(dash) + ",\n"
        + ctes_motivos() + ",\n"
        "top1 AS (SELECT * FROM mx WHERE st IN ('crit', 'warn') ORDER BY exc DESC LIMIT 1)\n"
        "SELECT\n"
        "  CASE WHEN " + atrasado + " THEN 'W|⏱ El dato está atrasado ' || CAST(" + lag + " AS varchar) || "
        "' minutos: puede faltar tráfico que todavía no se cargó, no necesariamente es una caída.'\n"
        "       ELSE " + ld.con_sev("e.st", frase + " || IF(e.st IN ('crit', 'warn'), " + motivo + ", '')") + " END AS resumen_txt,\n"
        "  " + con_normal("e.sev_vol", pm("e.act_t", 0), pm("e.esp_t", 0), " por min") + " AS tot_txt,\n"
        "  " + con_normal("e.sev_taa", ld.num("e.taa_act"), ld.num("e.taa_esp"), " %", " %") + " AS acep_txt,\n"
        "  " + con_normal("e.sev_den", pm("e.act_d"), pm("e.esp_d"), " por min") + " AS deneg_txt,\n"
        "  " + con_normal("e.sev_rev", pm("e.act_r"), pm("e.esp_r"), " por min") + " AS rever_txt,\n"
        "  (CASE WHEN " + lag + " >= " + str(ld.LAG_ALERTA_MIN) + " THEN 'C|' WHEN " + lag + " >= 15 THEN 'W|' ELSE 'N|' END)"
        " || date_format(l.m - INTERVAL '1' MINUTE - INTERVAL '3' HOUR, '%H:%i') || ' hs · ' || "
        "CAST(" + lag + " AS varchar) || ' min de atraso' AS datos_txt,\n"
        "  date_format(l.fin - l.vent * INTERVAL '1' MINUTE - INTERVAL '3' HOUR, '%H:%i') || ' a '"
        " || date_format(l.fin - INTERVAL '3' HOUR, '%H:%i') AS ventana_txt,\n"
        "  " + lag + " AS atraso_min,\n"
        "  e.st, e.causa, e.tipo, e.vent, e.n_ref, e.act_t, e.act_d, e.act_r, ROUND(e.esp_t, 1) AS esp_t,\n"
        "  ROUND(e.dvol_v, 1) AS dvol, ROUND(e.z_vol, 2) AS z_vol, ROUND(e.taa_act, 2) AS taa_act,\n"
        "  ROUND(e.taa_esp, 2) AS taa_esp, ROUND(e.dtaa, 2) AS dtaa, ROUND(e.z_taa, 2) AS z_taa,\n"
        "  ROUND(e.x_d, 2) AS x_d, ROUND(e.x_r, 2) AS x_r, t.mot AS mot_top, t.var AS mot_var\n"
        "FROM est e CROSS JOIN lim2 l\n"
        "LEFT JOIN top1 t ON true\n"
        "LEFT JOIN mmap mm ON mm.cod = t.mot AND t.var = 'motivo_emisor'"
    )


def sql_motivos_estado(dash):
    return (
        "-- Motivos de rechazo: los ultimos $ventana minutos cerrados contra lo normal de cada\n"
        "-- motivo (mediana de " + ld.REF_TXT + " sin feriados). Regla de denegadas de las\n"
        "-- alertas: x" + str(ld.DEN_X[0]) + " atencion, x" + str(ld.DEN_X[1]) + " critico, con exceso de al menos 2 por minuto y z >= " + str(ld.Z_DEN) + ".\n"
        + estado_base()
        + mmap(dash) + ",\n"
        + ctes_motivos() + "\n"
        "SELECT " + nombre_motivo("m") + " AS \"Motivo\",\n"
        "  ROUND(1.0 * m.a / m.vent, 1) AS \"Ahora (por min)\",\n"
        "  ROUND(m.e / m.vent, 1) AS \"Lo normal (por min)\",\n"
        "  ROUND(100.0 * m.a / NULLIF(SUM(m.a) OVER (), 0), 0) AS \"Del total\",\n"
        "  CASE m.st WHEN 'crit' THEN 'C|✖ Crítico' WHEN 'warn' THEN 'W|● Atención' ELSE 'N|✔ Normal' END AS \"Estado\",\n"
        "  m.mot AS cod, m.var\n"
        "FROM mx m LEFT JOIN mmap mm ON mm.cod = m.mot AND m.var = 'motivo_emisor'\n"
        "WHERE m.a > 0 OR COALESCE(m.e, 0) >= m.vent\n"
        "ORDER BY CASE m.st WHEN 'crit' THEN 0 WHEN 'warn' THEN 1 ELSE 2 END, m.exc DESC, m.a DESC\n"
        "LIMIT 10"
    )


def sql_motivos_series(dash):
    return (
        "-- Rechazos por minuto de los 6 motivos con el pico mas alto del rango: un motivo que\n"
        "-- salta (aunque sea raro el resto del dia) entra. Buckets sin rechazos en cero.\n"
        "WITH " + nc.GM + ",\n" + nc.LIM_RANGO + ",\n"
        + nc.base(nc.V_RANGO) + ",\n"
        + mmap(dash) + ",\n"
        "x AS (SELECT ts, " + MOT + " AS mot, " + MOT_VAR + " AS var FROM filt CROSS JOIN lim l\n"
        "  WHERE ts >= l.t0 AND ts < l.t1 AND cmsg<>'1420' AND cr NOT IN" + APROB + "),\n"
        "agg AS (SELECT " + nc.bucket("ts") + " AS time, mot, var, COUNT(*) AS n FROM x GROUP BY 1, 2, 3),\n"
        "top AS (SELECT mot, var FROM agg GROUP BY 1, 2 ORDER BY MAX(n) DESC, SUM(n) DESC LIMIT 6),\n"
        + nc.GRID + "\n"
        "SELECT g.time, " + nombre_motivo("t") + " AS metric, t.mot AS cod, t.var AS var,\n"
        "  ROUND(1.0 * COALESCE(a.n, 0) / NULLIF(" + nc.MINUTOS + ", 0), 2) AS por_min\n"
        "FROM grid g CROSS JOIN lim l CROSS JOIN top t\n"
        "LEFT JOIN agg a ON a.time = g.time AND a.mot = t.mot AND a.var = t.var\n"
        "LEFT JOIN mmap mm ON mm.cod = t.mot AND t.var = 'motivo_emisor'\n"
        "ORDER BY 1"
    )


# ---------------------------------------------------------------------------
# ¿Estamos dentro de lo normal? (una sola consulta: calcula solo la metrica elegida)
# ---------------------------------------------------------------------------

def umbrales_txt(k):
    """(atencion, critico) en palabras para cada metrica."""
    if k == "taa":
        return ("%s puntos menos" % n_es(ld.LIM_TAA[0]), "%s puntos menos" % n_es(ld.LIM_TAA[1]))
    if k == "den":
        return ("%s veces lo normal" % n_es(ld.DEN_X[0]), "%s veces lo normal" % n_es(ld.DEN_X[1]))
    return ("%s %% menos" % n_es(ld.LIM_VOL[0]), "%s %% menos" % n_es(ld.LIM_VOL[1]))


def sql_normal():
    """Hoy, lo normal (mediana del mismo bucket en los dias de referencia sin feriados), el
    rango normal y las lineas de atencion y critico, para la metrica de $metrica. Las
    columnas se llaman igual para las tres metricas, asi la leyenda no cambia."""
    joins, cols = nc.pivote_refs("agg", ["total", "aprob"])
    k = (1, 2, 3)
    a_taa = ld.arr(*["IF(r%d_total >= 5, 100.0 * r%d_aprob / r%d_total)" % (i, i, i) for i in k])
    a_den = ld.arr(*["r%d_total - r%d_aprob" % (i, i) for i in k])
    a_tot = ld.arr(*["r%d_total" % i for i in k])
    pm = " / NULLIF(mins, 0)"

    def segun(taa, den, tot):
        return "CASE " + METRICA + " WHEN 'den' THEN " + den + " WHEN 'total' THEN " + tot + " ELSE " + taa + " END"
    hoy = segun("IF(total > 0, 100.0 * aprob / total)", "1.0 * (total - aprob)" + pm, "1.0 * total" + pm)
    normal = segun(ld.med("a_taa"), "(" + ld.med("a_den") + pm + ")", "(" + ld.med("a_tot") + pm + ")")
    minimo = segun("array_min(a_taa)", "array_min(a_den)" + pm, "array_min(a_tot)" + pm)
    maximo = segun("array_max(a_taa)", "array_max(a_den)" + pm, "array_max(a_tot)" + pm)
    aten = segun("normal - %s" % ld.LIM_TAA[0], "normal * %s" % ld.DEN_X[0], "normal * %s" % (1 - ld.LIM_VOL[0] / 100))
    crit = segun("normal - %s" % ld.LIM_TAA[1], "normal * %s" % ld.DEN_X[1], "normal * %s" % (1 - ld.LIM_VOL[1] / 100))
    return (
        "-- ¿Estamos dentro de lo normal? para la metrica elegida con los botones ($metrica: aceptacion,\n"
        "-- denegadas por minuto o transacciones por minuto). Hoy contra lo normal (mediana del mismo\n"
        "-- bucket en " + ld.REF_TXT + " sin feriados), el rango normal (minimo y maximo de esos dias)\n"
        "-- y las lineas de atencion y critico de las alertas.\n"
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
        "r AS (SELECT piv.*, " + a_taa + " AS a_taa,\n  " + a_den + " AS a_den,\n  " + a_tot + " AS a_tot FROM piv),\n"
        "n AS (SELECT r.*, " + normal + " AS normal FROM r)\n"
        "SELECT time,\n"
        "  ROUND(" + hoy + ", 2) AS \"Hoy\",\n"
        "  ROUND(normal, 2) AS \"Lo normal\",\n"
        "  ROUND(" + minimo + ", 2) AS \"Mínimo normal\",\n"
        "  ROUND(" + maximo + ", 2) AS \"Máximo normal\",\n"
        "  ROUND(" + aten + ", 2) AS \"Atención\",\n"
        "  ROUND(" + crit + ", 2) AS \"Crítico\"\n"
        "FROM n ORDER BY 1"
    )


# ---------------------------------------------------------------------------
# Paneles
# ---------------------------------------------------------------------------

def stat_txt(pid, title, field, grid, desc, fuente=1020, links=None, size=None, color_mode="value"):
    p = nc.stat(pid, title, field, 0, 0, desc, fuente=fuente, mappings=SEV)
    p["gridPos"] = grid
    p["options"]["colorMode"] = color_mode
    if size:
        p["options"]["text"] = {"valueSize": size}
    if links:
        p["fieldConfig"]["defaults"]["links"] = links
    return p


def link(titulo, url):
    return v18.data_link(titulo, url)


def panel_normal():
    def prop(i, v):
        return {"id": i, "value": v}

    def fijo(c):
        return prop("color", {"fixedColor": c, "mode": "fixed"})

    def ovn(nombre, *props):
        return {"matcher": {"id": "byName", "options": nombre}, "properties": list(props)}
    oculto = prop("custom.hideFrom", {"legend": True, "tooltip": False, "viz": False})
    gris = "#8b93a7"
    discont = prop("custom.lineStyle", {"dash": [8, 4], "fill": "dash"})
    ov = [ovn("Hoy", fijo("#5794F2"), prop("custom.lineWidth", 3)),
          ovn("Lo normal", fijo("#c4c7d0"), prop("custom.lineWidth", 2),
              prop("custom.lineStyle", {"dash": [2, 4], "fill": "dot"})),
          ovn("Máximo normal", prop("custom.fillBelowTo", "Mínimo normal"), prop("custom.lineWidth", 0),
              prop("custom.fillOpacity", 18), fijo(gris), oculto),
          ovn("Mínimo normal", prop("custom.lineWidth", 0), fijo(gris), oculto),
          # la zona de atencion (amarilla) va entre las dos lineas
          ovn("Atención", fijo("#E7B432"), prop("custom.lineWidth", 1), discont,
              prop("custom.fillBelowTo", "Crítico"), prop("custom.fillOpacity", 12)),
          ovn("Crítico", fijo("#CF4360"), prop("custom.lineWidth", 1), discont)]
    det = "; ".join("%s: atención %s y crítico %s" % ((t.lower(),) + umbrales_txt(k)) for k, t in METRICAS)
    return nc.timeseries(
        1040, "${metrica:text} · hoy contra lo normal",
        "Hoy (azul) contra el mismo horario de las últimas 3 semanas (" + ld.REF_TXT + ", sin feriados). "
        "«Lo normal» (punteada) es la mediana de esos días; la banda gris va del mínimo al máximo. Las "
        "líneas amarilla y roja son los umbrales de las alertas (" + det + "). Las alertas además piden "
        "que la diferencia no sea casualidad (z): ese estado está en la franja de arriba y en las tablas. "
        "Se cambia de métrica con los botones de arriba.",
        {"h": 10, "w": 24, "x": 0, "y": 0},
        [nc.target(sql_normal())], "none",
        overrides=ov, legend_calcs=["lastNotNull"], extra_defaults={"decimals": 1})


def panel_botones():
    estilo = ("display:inline-block;padding:7px 16px;margin:0 6px 0 0;border-radius:4px;"
              "background:#3d71d9;color:#ffffff;text-decoration:none;font-weight:500")
    botones = "".join('<a href="%s" style="%s">%s</a>' % (url_metrica(v), estilo, t) for v, t in METRICAS)
    html = ('<div style="display:flex;flex-wrap:wrap;align-items:center;gap:8px">'
            '<span style="margin-right:8px">Mostrando <b>${metrica:text}</b>. Ver:</span>%s</div>' % botones)
    return {"id": 1030, "type": "text", "title": "", "gridPos": {"h": 2, "w": 24, "x": 0, "y": 0},
            "options": {"mode": "html", "content": html,
                        "code": {"language": "plaintext", "showLineNumbers": False, "showMiniMap": False}},
            "transparent": True, "pluginVersion": "10.4.7"}


def panel_motivos_series(dash):
    p = nc.timeseries(
        1050, "Motivos principales · rechazos por minuto",
        "Rechazos por minuto de los 6 motivos con el pico más alto del rango, así un motivo que "
        "salta aparece aunque el resto del día sea raro. Los buckets sin rechazos valen 0. Clic en "
        "una línea para filtrar el tablero por ese motivo.",
        {"h": 9, "w": 24, "x": 0, "y": 0},
        [nc.target(sql_motivos_series(dash))], "short",
        transformations=[nc.filtro_campos(["time", "metric", "cod", "var", "por_min"]),
                         {"id": "partitionByValues",
                          "options": {"fields": ["metric", "cod", "var"], "keepFields": False,
                                      "naming": {"asLabels": True}}}],
        extra_defaults={"displayName": "${__field.labels.metric}", "decimals": 1,
                        "links": [link("Filtrar el tablero por ${__field.labels.metric}",
                                       url_motivo("${__field.labels.var}", "${__field.labels.cod}"))]},
        legend_calcs=["lastNotNull", "max"], legend_table=True, custom={"axisSoftMin": 0})
    return p


def panel_motivos_tabla(dash):
    def colu(nombre, *props):
        return {"matcher": {"id": "byName", "options": nombre}, "properties": list(props)}
    return {
        "datasource": dict(nc.DS),
        "description": (
            "Cada motivo en los últimos $ventana minutos contra lo normal de ese motivo a esta hora "
            "(mediana de " + ld.REF_TXT + " sin feriados). Atención desde %s veces lo normal y crítico "
            "desde %s, si además sobran al menos 2 rechazos por minuto y la diferencia no es casualidad "
            "(z ≥ %d), como en las alertas. «Del total» es la parte de los rechazos de ahora. Clic en un "
            "motivo para filtrar el tablero." % (n_es(ld.DEN_X[0]), n_es(ld.DEN_X[1]), ld.Z_DEN)),
        "fieldConfig": {
            "defaults": {"custom": {"align": "auto", "cellOptions": {"type": "auto"}, "inspect": False,
                                    "filterable": False, "minWidth": 90},
                         "mappings": [], "thresholds": nc.thr(("green", None))},
            "overrides": [
                colu("Estado", {"id": "mappings", "value": SEV},
                     {"id": "custom.cellOptions", "value": {"type": "color-background", "mode": "basic"}},
                     {"id": "custom.width", "value": 130}),
                colu("Del total", {"id": "unit", "value": "percent"}, {"id": "decimals", "value": 0}),
                colu("Ahora (por min)", {"id": "decimals", "value": 1}),
                colu("Lo normal (por min)", {"id": "decimals", "value": 1}),
                colu("cod", {"id": "custom.hidden", "value": True}),
                colu("var", {"id": "custom.hidden", "value": True}),
                colu("Motivo", {"id": "custom.width", "value": 340},
                     {"id": "links", "value": [link("Filtrar el tablero por ${__data.fields.Motivo}",
                                                    url_motivo("${__data.fields.var}", "${__data.fields.cod}"))]}),
            ]},
        "gridPos": {"h": 9, "w": 24, "x": 0, "y": 0},
        "id": 1051,
        "options": {"cellHeight": "sm", "footer": {"show": False, "reducer": ["sum"], "countRows": False,
                                                   "fields": ""}, "showHeader": True},
        "pluginVersion": "10.4.7",
        "targets": [nc.target(sql_motivos_estado(dash))],
        "title": "Motivos · últimos ${ventana} contra lo normal (primero los que más crecieron)",
        "type": "table",
    }


def paneles_resumen(dash):
    v_txt = (" Se evalúan los últimos $ventana minutos cerrados (hasta «Datos») contra la mediana "
             "de la misma franja en " + ld.REF_TXT + " sin feriados, con la lógica de las alertas.")
    franja = stat_txt(
        1020, "¿Qué está pasando? · últimos ${ventana} evaluados", "resumen_txt",
        {"h": 3, "w": 24, "x": 0, "y": 0},
        "Conclusión en una frase, con el estado de las alertas: rojo crítico, amarillo atención, "
        "verde normal, azul más tráfico, gris sin evaluar. Si sube algún motivo de rechazo, dice "
        "cuál." + v_txt, size=20, color_mode="background_solid")
    franja["datasource"] = dict(nc.DS)
    franja["targets"] = [nc.target(sql_resumen(dash))]
    franja["options"]["justifyMode"] = "center"
    ind = [
        (1021, "Transacciones", "tot_txt", 0, 5, "total",
         "Transacciones por minuto (sin reversos) y lo normal. Atención si caen %s %% y crítico si caen %s %%. Clic para verlas en el gráfico." % (n_es(ld.LIM_VOL[0]), n_es(ld.LIM_VOL[1]))),
        (1022, "Aceptación", "acep_txt", 5, 5, "taa",
         "Porcentaje de transacciones aprobadas y lo normal. Atención si baja %s puntos y crítico si baja %s. Clic para verla en el gráfico." % (n_es(ld.LIM_TAA[0]), n_es(ld.LIM_TAA[1]))),
        (1023, "Denegadas", "deneg_txt", 10, 5, "den",
         "Denegadas por minuto y lo normal. Atención desde %s veces lo normal y crítico desde %s. Clic para verlas en el gráfico." % (n_es(ld.DEN_X[0]), n_es(ld.DEN_X[1]))),
        (1024, "Reversos", "rever_txt", 15, 4, None,
         "Reversos (1420) por minuto y lo normal: respuestas que no llegaron a tiempo. Atención desde %s veces lo normal y crítico desde %s." % (n_es(ld.REV_X[0]), n_es(ld.REV_X[1]))),
        (1025, "Datos hasta", "datos_txt", 19, 5, None,
         "Último minuto que se evalúa (hora Argentina) y minutos de atraso de la carga de ABT0. "
         "Los últimos %d minutos que carga el ETL llegan incompletos y no se miran. Con más de %d "
         "minutos de atraso, la franja avisa que el dato está atrasado." % (ld.ASENTAMIENTO_MIN, ld.LAG_ALERTA_MIN)),
    ]
    P = [franja]
    for pid, titulo, campo, x, w, metrica, desc in ind:
        links = [link("Ver %s en el gráfico" % titulo.lower(), url_metrica(metrica))] if metrica else None
        P.append(stat_txt(pid, titulo, campo, {"h": 4, "w": w, "x": x, "y": 3}, desc + v_txt, links=links, size=22))
    return P


def tabla_gateways(p):
    """Columnas en palabras; sin la columna z (el estado ya la usa)."""
    sql = p["targets"][0]["rawSQL"]
    sql = sql.replace('  ROUND(e.z_vol, 1) AS "z vol",\n', "")
    ren = [("TRX/min", "Transacciones por min"), ("Habitual/min", "Lo normal por min"),
           ("Δ vol %", "Diferencia de volumen"), ("Acept.", "Aceptación"),
           ("Acept. hab.", "Aceptación normal"), ("Δ acept. pp", "Diferencia (puntos)"),
           ("Deneg. ×", "Denegadas (veces lo normal)"), ("Revers. ×", "Reversos (veces lo normal)"),
           ("Último tráfico", "Última transacción")]
    for viejo, nuevo in ren:
        assert ('AS "%s"' % viejo) in sql, viejo
        sql = sql.replace('AS "%s"' % viejo, 'AS "%s"' % nuevo)
    p["targets"][0]["rawSQL"] = sql
    nuevos = dict(ren)
    ovs = []
    for o in p["fieldConfig"]["overrides"]:
        n = o["matcher"].get("options")
        if n == "z vol":
            continue
        if n in nuevos:
            o["matcher"]["options"] = nuevos[n]
            for pr in o["properties"]:
                if pr["id"] == "unit" and pr["value"] == "suffix: pp":
                    pr["value"] = "none"
                if pr["id"] == "unit" and pr["value"] == "prefix:×":
                    pr["value"] = "suffix: veces"
        ovs.append(o)
    p["fieldConfig"]["overrides"] = ovs
    p["title"] = "Estado de cada gateway · últimos ${ventana} (los críticos arriba)"
    p["description"] = p["description"].replace("«z vol» dice si la diferencia de volumen es ruido (|z| < 2) o real. ", "")


SECCIONES = [
    (900, "¿Qué está pasando?", False, [1020, 1021, 1022, 1023, 1024, 1025]),
    (950, "1 · ¿Estamos dentro de lo normal?  —  hoy contra el mismo horario de las últimas 3 semanas", False, [1030, 1040]),
    (960, "2 · ¿Por qué se rechaza?  —  motivos principales", False, [1050, 1051]),
    (1100, "3 · ¿Dónde?  —  gateways  (clic en un gateway para filtrar el tablero)", False, [1101, 1102, 1103]),
    (970, "4 · ¿El sistema responde bien?  —  transacciones, tiempo de respuesta y volumen", False, [1010, 1012, 1011]),
    (400, "5 · ¿Qué marca?  —  clic en una marca para filtrar el tablero", False, [30]),
    (200, "Detalle · aceptación del rango, contra lo normal y diferencia en puntos", True, [5, 10, 11]),
    (300, "Detalle · Fondos insuficientes, Do Not Honor y otros motivos", True, [21, 22]),
    (420, None, True, None),
    (430, None, True, None),
    (720, None, True, None),
    (710, None, True, None),
]
QUITAR = {1000, 1001, 1002, 1003, 1004, 1005, 1006, 1007, 20, 310, 23, 24, 25, 26}

TAMANOS = {
    1101: (12, 9), 1102: (12, 9), 1103: (24, 11),
    1010: (8, 9), 1012: (8, 9), 1011: (8, 9),
    30: (24, 8), 5: (24, 3), 10: (16, 8), 11: (8, 8), 21: (12, 7), 22: (12, 7),
}

TITULOS = {
    1010: "Transacciones por minuto · hoy, lo normal, aprobadas, denegadas y reversos",
    1011: "Volumen contra lo normal (%)",
    1012: "Tiempo de respuesta (ms) · mediana y el 5 % más lento",
    1101: "Transacciones por minuto por gateway",
    1102: "Aceptación por gateway (%)",
    30: "Aceptación por marca (%)",
    10: "Aceptación del rango contra lo normal, con volumen",
    11: "Diferencia de aceptación contra lo normal (puntos)",
}


def ubicar(paneles, y0):
    """Acomoda paneles de izquierda a derecha y de arriba hacia abajo desde y0."""
    x, y, alto = 0, y0, 0
    for p in paneles:
        w = p["gridPos"]["w"]
        if x + w > 24:
            x, y, alto = 0, y + alto, 0
        p["gridPos"]["x"], p["gridPos"]["y"] = x, y
        x += w
        alto = max(alto, p["gridPos"]["h"])
    return y + alto


def todos(panels):
    for p in panels:
        yield p
        for c in p.get("panels") or []:
            yield c


def links_con_metrica(obj):
    """Los links que vuelven a este tablero conservan la metrica elegida."""
    n = 0
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "url" and isinstance(v, str) and v.startswith("/d/%s/?" % UID) and "metrica" not in v:
                obj[k] = v + "&${metrica:queryparam}"
                n += 1
            else:
                n += links_con_metrica(v)
    elif isinstance(obj, list):
        for v in obj:
            n += links_con_metrica(v)
    return n


def main():
    dash = json.load(open(ENTRADA, encoding="utf-8"))
    por_id = {p["id"]: p for p in todos(dash["panels"])}
    filas = {p["id"]: p for p in dash["panels"] if p["type"] == "row"}
    hijos_colapsados = {fid: f.get("panels") or [] for fid, f in filas.items() if f.get("collapsed")}

    n_links = links_con_metrica(dash["panels"])
    for p in paneles_resumen(dash) + [panel_botones(), panel_normal(), panel_motivos_series(dash),
                                      panel_motivos_tabla(dash)]:
        por_id[p["id"]] = p

    # CUIT: aceptar '$__all' tambien en las consultas nuevas (llega asi desde One page)
    for p in por_id.values():
        for t in p.get("targets") or []:
            if t.get("rawSQL"):
                t["rawSQL"] = t["rawSQL"].replace(v18.CUIT_ALL_VIEJO, v18.CUIT_ALL_NUEVO)

    tabla_gateways(por_id[1103])
    for pid, (w, h) in TAMANOS.items():
        por_id[pid]["gridPos"].update(w=w, h=h)
    for pid, t in TITULOS.items():
        por_id[pid]["title"] = t
    # Latencia con nombres en palabras
    for o in por_id[1012]["fieldConfig"]["overrides"]:
        nombre = {"Latencia p95 (ms)": "El 5 % más lento (p95)",
                  "Latencia p50 (ms)": "Mediana (p50)"}.get(o["matcher"]["options"])
        if nombre:
            o["properties"].append({"id": "displayName", "value": nombre})
    # Panel 10 sin las lineas fijas de 85 % / 80 %; panel 11 con los umbrales de las alertas
    por_id[10]["fieldConfig"]["defaults"]["custom"]["thresholdsStyle"] = {"mode": "off"}
    p11 = por_id[11]["fieldConfig"]["defaults"]
    p11["thresholds"] = nc.thr(("red", None), ("#E7B432", -ld.LIM_TAA[1]), ("#73bf69", -ld.LIM_TAA[0]))
    p11["custom"]["thresholdsStyle"] = {"mode": "line+area"}
    por_id[11]["description"] = (
        "Aceptación de hoy menos la normal del mismo bucket (mediana de " + ld.REF_TXT + " sin "
        "feriados), en puntos. Las líneas son los umbrales de las alertas: amarilla en −%s "
        "(atención) y roja en −%s (crítico)." % (n_es(ld.LIM_TAA[0]), n_es(ld.LIM_TAA[1])))

    panels, y = [], 0
    for fid, titulo, colapsada, ids in SECCIONES:
        if fid in filas:
            fila = filas[fid]
        else:
            fila = nc.row(fid, titulo, y)
        if titulo:
            fila["title"] = titulo
        hijos = [por_id[i] for i in ids] if ids is not None else hijos_colapsados[fid]
        fila.update(collapsed=colapsada, gridPos={"h": 1, "w": 24, "x": 0, "y": y})
        panels.append(fila)
        fin = ubicar(hijos, y + 1)
        if colapsada:
            fila["panels"] = hijos
            y += 1
        else:
            fila["panels"] = []
            panels.extend(hijos)
            y = fin
    dash["panels"] = panels

    quedan = {p["id"] for p in todos(panels)}
    assert not (quedan & QUITAR), quedan & QUITAR

    lista = dash["templating"]["list"]
    if not any(v["name"] == "metrica" for v in lista):
        lista.append(copy.deepcopy(VAR_METRICA))
    ventana = [v for v in lista if v["name"] == "ventana"][0]
    ventana["current"] = {"selected": True, "text": "5 minutos", "value": "5"}
    for o in ventana["options"]:
        o["selected"] = o["value"] == "5"

    # El texto de la variable ventana ya dice "minutos" ("5 minutos")
    for p in todos(panels):
        for k in ("title", "description"):
            if p.get(k):
                p[k] = p[k].replace("$ventana minutos", "$ventana").replace("${ventana} minutos", "${ventana}")

    dash["refresh"] = "5m"
    dash.setdefault("timepicker", {})["refresh_intervals"] = ["1m", "5m", "15m"]
    dash.update(uid=UID, version=1)
    dash.pop("id", None)
    dash["description"] = (
        "v20. Arriba, qué está pasando en una frase y cinco indicadores. Después: 1 ¿Estamos "
        "dentro de lo normal? (aceptación, denegadas o transacciones contra lo normal, con los "
        "umbrales de las alertas) 2 ¿Por qué se rechaza? 3 ¿Dónde? 4 ¿El sistema responde bien? "
        "5 ¿Qué marca? Lo normal es la mediana de " + ld.REF_TXT + " sin feriados. Se actualiza "
        "cada 5 minutos.")

    salida = json.dumps(dash, ensure_ascii=False, indent=2)
    json.loads(salida)
    open(SALIDA, "w", encoding="utf-8").write(salida)

    visibles = sum(1 for p in panels for t in (p.get("targets") or []) if t.get("rawSQL"))
    total = sum(1 for p in todos(panels) for t in (p.get("targets") or []) if t.get("rawSQL"))
    print("OK")
    print("  consultas al abrir:   %d (de %d en total)" % (visibles, total))
    print("  links con la métrica: %d" % n_links)
    print("  salida:               %s" % SALIDA)


if __name__ == "__main__":
    sys.exit(main())
