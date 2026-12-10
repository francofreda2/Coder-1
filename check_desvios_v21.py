#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Chequeos de estructura de desvios_v21.json, la vista simple (el SQL lo ejecuta test_desvios_v21.py).

    python3 check_desvios_v21.py [tablero.json]
"""
import json
import re
import sys

ARCH = sys.argv[1] if len(sys.argv) > 1 else "desvios_v21.json"
d = json.load(open(ARCH, encoding="utf-8"))
P = {p["id"]: p for p in d["panels"]}
VARS = {v["name"]: v for v in d["templating"]["list"]}
TEXTO = json.dumps(d, ensure_ascii=False)
SQL = [t["rawSQL"] for p in d["panels"] for t in p.get("targets") or [] if t.get("rawSQL")]
fallas, n = [], 0


def check(cond, msg):
    global n
    n += 1
    print(("  OK  " if cond else "  XX  ") + msg)
    if not cond:
        fallas.append(msg)


print("Tablero")
check(d["uid"] == "payway-desvios" and d["title"] == "Desvíos · Payway", "reemplaza a la v20 (mismo uid)")
check(d["refresh"] == "5m" and d["time"] == {"from": "now-6h", "to": "now"}, "se actualiza cada 5 minutos, últimas 6 horas")
check(all(p["type"] != "row" for p in d["panels"]) and len(d["panels"]) == 10, "10 paneles, sin secciones")
check(len(SQL) == 7, "7 consultas")
visibles = [v["name"] for v in d["templating"]["list"] if v.get("hide", 0) != 2]
check(visibles == ["plataforma", "marca", "producto", "modalidad", "cuit"], "filtros visibles: Gateway, Marca, Tipo de producto, Modalidad y Cliente (%s)" % visibles)
check([VARS[v]["label"] for v in visibles] == ["Gateway", "Marca", "Tipo de producto", "Modalidad", "Cliente (CUIT)"], "con nombres simples")
check(VARS["ventana"]["current"]["value"] == "5" and "metrica" not in VARS, "ventana fija de 5 minutos (oculta)")
check([l["title"] for l in d["links"]] == ["Volver a todos"], "un solo link: Volver a todos")

print("Sin alertas")
for palabra in ("Atención", "atención", "Crítico", "crítico", "alerta", "z ≥", "z ≤", "pp", "habitual"):
    visto = [p["id"] for p in d["panels"] if palabra in (p.get("title", "") + p.get("description", ""))]
    check(not visto, "ningún título ni descripción dice «%s»" % palabra)
check(not re.search(r'"(Atención|Crítico)"', TEXTO), "sin líneas de atención ni crítico en los gráficos")
check(not any(s_["value"] is not None for p in d["panels"]
              for s_ in p["fieldConfig"]["defaults"].get("thresholds", {}).get("steps", [])), "sin umbrales dibujados")

print("Paneles")
check(P[2000]["targets"][0].get("rawSQL") and all(P[i]["targets"][0].get("panelId") == 2000 for i in (2001, 2002, 2003)),
      "una consulta para el estado, la frase y las dos tarjetas")
s0 = P[2000]["targets"][0]["rawSQL"]
check(all(x in s0 for x in ("'✔ OK'", "'✖ NO OK'", "'— SIN DATOS'")), "estado OK / NO OK / SIN DATOS")
check("e.st = 'crit'" in s0 and "sev_vol = 'crit'" in s0 and "sev_taa = 'crit'" in s0,
      "NO OK = desvío grande y real (el umbral mayor de la lógica de desvíos)")
mp = P[2000]["fieldConfig"]["defaults"]["mappings"]
check([m["options"]["pattern"] for m in mp] == ["^N\\|(.*)$", "^C\\|(.*)$", "^D\\|(.*)$"]
      and [m["options"]["result"]["color"] for m in mp] == ["#22C55E", "#CF4360", "#8b93a7"], "verde, rojo y gris")
for pid in (2010, 2011):
    s = P[pid]["targets"][0]["rawSQL"]
    check(all('AS "%s"' % c in s for c in ("Hoy", "Lo normal", "Mínimo normal", "Máximo normal")),
          "%s: hoy, lo normal y rango normal" % P[pid]["title"])
check(P[2011]["fieldConfig"]["defaults"]["unit"] == "percent" and P[2010]["fieldConfig"]["defaults"]["unit"] == "short",
      "aceptación en %, transacciones por minuto")
s20 = P[2020]["targets"][0]["rawSQL"]
check(all("'%s' AS var" % x in s20 for x in ("plataforma", "marca", "producto", "modalidad"))
      and "Todo OK en este filtro" in s20, "¿Dónde no está OK?: gateways, marcas, productos y modalidades, o «Todo OK»")
lk = [p_ for o in P[2020]["fieldConfig"]["overrides"] if o["matcher"]["options"] == "Dónde"
      for p_ in o["properties"] if p_["id"] == "links"][0]["value"][0]["url"]
check("${__data.fields.filtro}" in lk and "${__url_time_range}" in lk
      and not any("${%s:queryparam}" % v in lk for v in ("plataforma", "marca", "producto", "modalidad"))
      and "'var-' || var || '=' || cod || '&'" in s20 and "url_encode" not in s20
      and "WHEN 'plataforma' THEN '${marca:queryparam}&${producto:queryparam}&${modalidad:queryparam}'" in s20
      and "WHEN 'modalidad' THEN '${plataforma:queryparam}&${marca:queryparam}&${producto:queryparam}'" in s20,
      "clic: filtra por ese gateway, marca, producto o modalidad, sin repetir ni perder filtros")
s40 = P[2040]["targets"][0]["rawSQL"]
check(P[2040]["gridPos"] == {"h": 6, "w": 24, "x": 0, "y": 31} and P[2040]["title"] == "Modalidad · últimos 5 minutos",
      "panel Modalidad después de los motivos de rechazo")
check("'modalidad' AS var" in s40 and "Débito Automático" in s40 and "'C|✖ '" in s40, "modalidad: OK / NO OK con la misma regla")

s31 = P[2031]["targets"][0]["rawSQL"]
check("CASE m.st WHEN 'crit' THEN 'C|✖ ' ELSE 'N|✔ ' END" in s31 and "'warn'" not in s31.split("SELECT CASE m.st")[1],
      "motivos: ✔ OK / ✖ NO OK por motivo (sin atención)")
check("ORDER BY MAX(n) DESC" in P[2030]["targets"][0]["rawSQL"], "gráfico de motivos: los 6 con el pico más alto")
check(not P[2030]["fieldConfig"]["defaults"].get("links") and not any(
      p_["id"] == "links" for o in P[2031]["fieldConfig"]["overrides"] for p_ in o["properties"]),
      "los motivos no filtran el tablero (filtrar por un motivo dejaría la aceptación en 0)")
ys = [(P[i]["gridPos"]["y"], P[i]["gridPos"]["x"]) for i in (2020, 2030, 2031)]
check(ys == [(15, 0), (23, 0), (23, 12)], "¿Dónde no está OK? y debajo los motivos")

print("SQL")
check(all("$__timeTo()" in s or "$__timeFrom()" in s for s in SQL), "cada actualización es una consulta nueva")
check(not any("element_at(ar, cardinality" in s for s in SQL), "sin element_at(…, 0)")
check(not any("COALESCE(NULLIF('${cuit:raw}',''),'-1')='-1'" in s for s in SQL), "CUIT acepta $__all")
refs = set(re.findall(r"\$\{(\w+)(?::\w+)?\}", TEXTO)) - {"__url_time_range", "__data", "__field"}
check(refs <= set(VARS), "toda variable referenciada existe (%s)" % sorted(refs - set(VARS)))

print("\n%d/%d checks OK" % (n - len(fallas), n))
sys.exit(1 if fallas else 0)
