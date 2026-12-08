#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Chequeos de estructura de desvios_v20.json (no ejecuta SQL; eso es test_desvios_noc.py).

    python3 check_desvios_v20.py [tablero.json]
"""
import json
import re
import sys

ARCH = sys.argv[1] if len(sys.argv) > 1 else "desvios_v20.json"
d = json.load(open(ARCH, encoding="utf-8"))
top = d["panels"]
todos = [x for q in top for x in [q] + (q.get("panels") or [])]
P = {p["id"]: p for p in todos}
visibles = [p for p in top if p["type"] != "row"]
fallas, n = [], 0


def check(cond, msg):
    global n
    n += 1
    print(("  OK  " if cond else "  XX  ") + msg)
    if not cond:
        fallas.append(msg)


def sqls(p):
    return [t["rawSQL"] for t in p.get("targets") or [] if t.get("rawSQL")]


TODO_SQL = [s for p in todos for s in sqls(p)]
VARS = {v["name"]: v for v in d["templating"]["list"]}

print("Tablero")
check(d["uid"] == "payway-desvios", "uid estable payway-desvios")
check(d.get("refresh") == "5m", "se actualiza cada 5 minutos")
check("5m" in d.get("timepicker", {}).get("refresh_intervals", []), "5m entre los intervalos de actualización")
check(VARS["ventana"]["current"]["value"] == "5", "ventana de 5 minutos por defecto")
m = VARS.get("metrica", {})
check(m.get("hide") == 2 and m.get("current", {}).get("value") == "taa"
      and [o["value"] for o in m.get("options", [])] == ["taa", "den", "total"],
      "variable oculta metrica (taa/den/total), por defecto aceptación")

print("Layout")
filas = [p for p in top if p["type"] == "row"]
titulos = [f["title"] for f in filas]
check(titulos[0] == "¿Qué está pasando?" and titulos[1].startswith("1 · ¿Estamos dentro de lo normal?")
      and titulos[2].startswith("2 · ¿Por qué se rechaza?") and titulos[3].startswith("3 · ¿Dónde?")
      and titulos[4].startswith("4 · ¿El sistema responde bien?") and titulos[5].startswith("5 · ¿Qué marca?"),
      "secciones en el orden del mockup")
check(all(f["collapsed"] for f in filas[6:]) and not any(f["collapsed"] for f in filas[:6]),
      "detalles colapsados (%d), secciones principales abiertas" % len(filas[6:]))
quitar = {20, 23, 24, 25, 26, 310, 1000, 1001, 1002, 1003, 1004, 1005, 1006, 1007}
check(not (quitar & set(P)), "sin «quién rechaza» (cuadrantes) ni los indicadores de la v19")
check(not any("cuadrante" in (p.get("title") or "").lower() for p in todos), "ningún título habla de cuadrantes")
ocup = set()
solapa = False
for p in visibles:
    g = p["gridPos"]
    for x in range(g["x"], g["x"] + g["w"]):
        for y in range(g["y"], g["y"] + g["h"]):
            solapa |= (x, y) in ocup
            ocup.add((x, y))
check(not solapa and all(p["gridPos"]["x"] + p["gridPos"]["w"] <= 24 for p in todos), "sin paneles superpuestos")
check([p["id"] for p in visibles][:6] == [1020, 1021, 1022, 1023, 1024, 1025]
      and P[1020]["gridPos"]["w"] == 24, "franja a todo el ancho y cinco indicadores debajo")
check(sum(len(sqls(p)) for p in top) == 8, "8 consultas al abrir (%d; la v19 tenía 12)" % sum(len(sqls(p)) for p in top))

print("Franja e indicadores")
check(len(sqls(P[1020])) == 1 and all(P[i]["targets"][0].get("panelId") == 1020 for i in range(1021, 1026)),
      "una sola consulta (1020) para la franja y los indicadores")
campos = {"resumen_txt", "tot_txt", "acep_txt", "deneg_txt", "rever_txt", "datos_txt"}
check(all(re.search(r'AS %s\b' % c, sqls(P[1020])[0]) for c in campos), "la consulta trae los seis textos")
check(all(any(m_["options"]["pattern"].startswith("^C") for m_ in P[i]["fieldConfig"]["defaults"]["mappings"])
          for i in range(1020, 1026)), "colores por severidad en franja e indicadores")
check(P[1020]["options"]["colorMode"] == "background_solid", "franja con fondo del color del estado")
for pid, met in ((1021, "total"), (1022, "taa"), (1023, "den")):
    urls = [l["url"] for l in P[pid]["fieldConfig"]["defaults"].get("links", [])]
    check(len(urls) == 1 and "var-metrica=%s" % met in urls[0] and "${__url_time_range}" in urls[0],
          "indicador %s lleva al gráfico con metrica=%s" % (P[pid]["title"], met))

print("¿Estamos dentro de lo normal? (1040) y botones (1030)")
t40 = P[1040]["targets"]
s40 = t40[0]["rawSQL"]
check(len(t40) == 1, "una sola consulta")
check(s40.count("CASE COALESCE(NULLIF('${metrica:raw}',''),'taa') WHEN 'den'") == 6,
      "calcula solo la métrica elegida (hoy, normal, rango y umbrales)")
check(all('AS "%s"' % c in s40 for c in ("Hoy", "Lo normal", "Mínimo normal", "Máximo normal", "Atención", "Crítico")),
      "columnas con el mismo nombre para las tres métricas (leyenda fija)")
check("normal - 1.5" in s40 and "normal - 4" in s40 and "normal * 2" in s40 and "normal * 4" in s40
      and "normal * 0.7" in s40 and "normal * 0.4" in s40, "umbrales de las alertas en las tres métricas")
ovs = {o["matcher"]["options"]: o for o in P[1040]["fieldConfig"]["overrides"]}
check(set(ovs) == {"Hoy", "Lo normal", "Mínimo normal", "Máximo normal", "Atención", "Crítico"},
      "estilos para hoy, lo normal, rango y umbrales")
check(any(p_["id"] == "custom.fillBelowTo" and p_["value"] == "Mínimo normal"
          for p_ in ovs["Máximo normal"]["properties"]), "banda gris del rango normal")
check([o["text"] for o in VARS["metrica"]["options"]] == ["Aceptación (%)", "Denegadas (por minuto)",
                                                          "Transacciones totales (por minuto)"],
      "la unidad va en el nombre de la métrica (título del gráfico)")
html = P[1030]["options"]["content"]
check(P[1030]["type"] == "text" and P[1030]["options"]["mode"] == "html"
      and all("var-metrica=%s" % x in html for x in ("taa", "den", "total"))
      and html.count("${__url_time_range}") == 3, "tres botones que cambian la métrica con el mismo rango")
otros = ["plataforma", "marca", "producto", "modalidad", "cuit", "establecimiento", "banco",
         "motivo_emisor", "motivo_adqte", "ventana", "resolucion"]
check(all(html.count("${%s:queryparam}" % v) == 3 for v in otros), "los botones conservan todos los filtros")

print("Motivos (1050, 1051)")
check("ORDER BY MAX(n) DESC" in sqls(P[1050])[0] and "LIMIT 6" in sqls(P[1050])[0],
      "gráfico: los 6 motivos con el pico más alto del rango")
s51 = sqls(P[1051])[0]
check("'C|✖ Crítico'" in s51 and ">= 4 THEN 'crit'" in s51 and ">= 2 THEN 'warn'" in s51 and ">= 3" in s51,
      "tabla: regla de denegadas de las alertas (×2 / ×4, z ≥ 3)")
lk = [p_ for o in P[1051]["fieldConfig"]["overrides"] if o["matcher"]["options"] == "Motivo"
      for p_ in o["properties"] if p_["id"] == "links"]
check(lk and "var-${__data.fields.var}=${__data.fields.cod}" in lk[0]["value"][0]["url"],
      "clic en un motivo filtra el tablero")
check("91','91 · El emisor no responde'" in s51, "nombres de motivos en palabras")

print("Umbrales y SQL")
p11 = P[11]["fieldConfig"]["defaults"]
check([s_["value"] for s_ in p11["thresholds"]["steps"]] == [None, -4, -1.5], "panel 11 con −4 / −1,5 (alertas)")
check(P[10]["fieldConfig"]["defaults"]["custom"]["thresholdsStyle"]["mode"] == "off", "panel 10 sin las líneas fijas 85/80")
check(not any("element_at(ar, cardinality" in s for s in TODO_SQL), "sin element_at(…, 0) cuando no hay días de referencia")
check(all("$__timeTo()" in s or "$__timeFrom()" in s for s in TODO_SQL),
      "toda consulta depende del rango: cada actualización es una consulta nueva (sin reuso viejo)")
check(not any("COALESCE(NULLIF('${cuit:raw}',''),'-1')='-1'" in s for s in TODO_SQL), "CUIT acepta $__all en todas")
check(not any(re.search(r"\bD-1\b", (p.get("title") or "") + (p.get("description") or "")) for p in todos)
      and not any("Baseline D-1" in s for s in TODO_SQL), "sin D-1")
refs = set(re.findall(r"\$\{(\w+)(?::\w+)?\}", json.dumps(d)))
refs -= {"__url_time_range", "__field", "__data", "__all_variables"}
check(not any("minutos minutos" in json.dumps(p.get("title", "") + p.get("description", ""), ensure_ascii=False)
              .replace("$ventana", "5 minutos").replace("${ventana}", "5 minutos") for p in todos), "sin «minutos minutos»")
check(refs <= set(VARS), "toda variable referenciada existe (%s)" % sorted(refs - set(VARS)))

urls = re.findall(r'"url": "(/d/payway-desvios/\?[^"]*)"', json.dumps(d, ensure_ascii=False))
check(urls and all("metrica" in u for u in urls), "los %d links al tablero conservan la métrica" % len(urls))

print("\n%d/%d checks OK" % (n - len(fallas), n))
sys.exit(1 if fallas else 0)
