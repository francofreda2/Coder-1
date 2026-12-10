#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Ejecuta el SQL de la vista simple (desvios_v21.json) sobre la misma ABT0 sintetica de
test_desvios_noc.py (4 semanas, incidentes conocidos; ver su docstring).

    python3 test_desvios_v21.py [tablero.json]
"""
import json
import sys

ARCH = sys.argv[1] if len(sys.argv) > 1 else "desvios_v21.json"
sys.argv = [sys.argv[0], ARCH]
exec(open("test_desvios_noc.py", encoding="utf-8").read().split("fallas = []")[0])  # noqa: S102 (arma la ABT0)

fallas = []


def check(cond, msg):
    print(("  OK  " if cond else "  XX  ") + msg)
    if not cond:
        fallas.append(msg)


def fila(cols, row):
    return dict(zip(cols, row))


def estado(**kw):
    c, r = run(2000, **kw)
    return fila(c, r[0])


def donde(**kw):
    c, r = run(2020, **kw)
    return [fila(c, x) for x in r]


print("Estado (OK / NO OK)")
e = estado()
check(e["estado_txt"] == "C|✖ NO OK", "ahora: NO OK (Paystore al 60 %%): %s" % e["estado_txt"])
check(e["frase_txt"].startswith("C|La aceptación está ") and "Motivo principal: 91 · El emisor no responde." in e["frase_txt"],
      "frase: %s" % e["frase_txt"])
check(e["trx_txt"] == "N|✔ 35 por minuto · normal 35", "transacciones OK: %s" % e["trx_txt"])
check(e["acep_txt"].startswith("C|✖ ") and "· normal" in e["acep_txt"], "aceptación NO OK: %s" % e["acep_txt"])
check(e["ventana_txt"] == "12:30 a 12:35", "últimos 5 minutos: 12:30 a 12:35")
e = estado(plataforma="8002")
check(e["estado_txt"] == "N|✔ OK" and e["frase_txt"].startswith("N|Todo dentro de lo normal: entran 10 transacciones"),
      "Gateway = Decidir: OK · %s" % e["frase_txt"])
e = estado(to="2026-09-24 13:20:00", plataforma="8002")
check(e["estado_txt"] == "C|✖ NO OK" and e["frase_txt"].startswith("C|No están entrando transacciones"),
      "Decidir caído a las 13:20: %s" % e["frase_txt"])
e = estado(to="2026-09-24 14:30:00", plataforma="7001")
check(e["estado_txt"] == "C|✖ NO OK" and "No están entrando" in e["frase_txt"],
      "Pos Legacy caído (segmento chico, regla de 30'): %s" % e["frase_txt"])
e = estado(to="2026-09-24 11:00:00")
check(e["estado_txt"] == "N|✔ OK", "11:00 sin incidente: OK · %s" % e["frase_txt"])
e = estado(to="2026-09-24 17:00:00", ahora="2026-09-24 17:00:00")
check(e["estado_txt"] == "D|— SIN DATOS" and e["frase_txt"].startswith("D|El dato está atrasado 68 minutos"),
      "ABT atrasada 68': %s" % e["frase_txt"])
e = estado(to="2026-09-24 11:00:00", plataforma="7001")
check(e["estado_txt"] == "D|— SIN DATOS" and e["frase_txt"].startswith("D|Poco movimiento para comparar: 25"),
      "Pos Legacy normal (25 tx en 5'): %s" % e["frase_txt"])
check(estado(to="2026-09-24 11:00:00", cuit="$__all")["act_t"] == 175, "CUIT '$__all' = todos")
check(estado(to="2026-09-24 11:00:00", **{"marca:text": "Marcas Privadas", "marca:sqlstring": "'PRIVADAS'"})["act_t"] == 25,
      "filtro Marca = Marcas Privadas")

print("¿Dónde no está OK?")
d = donde()
nombres = [x["Dónde"] for x in d]
check("C|✖ Gateway Paystore (0001)" in nombres and "C|✖ Marca Visa" in nombres and "C|✖ Modalidad Presente" in nombres
      and not any("Decidir" in n or "Privadas" in n for n in nombres), "ahora: %s" % nombres)
ps = [x for x in d if "Paystore" in x["Dónde"]][0]
check(ps["Qué pasa"].startswith("aceptación ") and "puntos abajo" in ps["Qué pasa"]
      and ps["filtro"].startswith("var-plataforma=0001&"), "Paystore: %s (filtro %s)" % (ps["Qué pasa"], ps["filtro"]))
vi = [x for x in d if "Visa" in x["Dónde"]][0]
check(vi["filtro"].startswith("var-marca=VISA&"), "Visa filtra por marca=VISA (%s)" % vi["filtro"])
pr = [x for x in d if x["Dónde"] == "C|✖ Producto Crédito"]
check(len(pr) == 1 and pr[0]["filtro"].startswith("var-producto=Crédito&")
      and not any("Marcas Privadas" in x["Dónde"] for x in d),
      "producto Crédito NO OK (Paystore y Decidir usan VC); Marcas Privadas no aparece")
check(estado(producto="Crédito")["estado_txt"] == "C|✖ NO OK" and estado(producto="Marcas Privadas", to="2026-09-24 11:00:00")["act_t"] == 25,
      "filtro Tipo de producto: Crédito NO OK; Marcas Privadas trae las PC")
d = donde(to="2026-09-24 11:00:00")
check([x["Dónde"] for x in d] == ["N|✔ Todo OK en este filtro"], "11:00: Todo OK en este filtro")
d = donde(to="2026-09-24 13:20:00")
check(any("Decidir" in x["Dónde"] and x["Qué pasa"] == "no entran transacciones" for x in d),
      "13:20: Decidir, no entran transacciones")

print("Motivos de rechazo")
c, r = run(2031)
m = [fila(c, x) for x in r]
check(m[0]["Motivo"] == "C|✖ 91 · El emisor no responde" and m[0]["Ahora (por min)"] > 5,
      "91 primero y NO OK (%s por min, normal %s)" % (m[0]["Ahora (por min)"], m[0]["Lo normal (por min)"]))
f51 = [x for x in m if "51 · Fondos insuficientes" in x["Motivo"]][0]
check(f51["Motivo"].startswith("N|✔ "), "51 Fondos insuficientes OK (%s contra %s)" % (f51["Ahora (por min)"], f51["Lo normal (por min)"]))
check([fila(c, x)["Motivo"] for x in run(2031, to="2026-09-24 11:00:00")[1]] == ["N|✔ 51 · Fondos insuficientes"],
      "11:00: solo 51, OK")
c, r = run(2030, res="15")
ser = {}
for x in r:
    f_ = fila(c, x)
    ser.setdefault(f_["metric"], {})[str(x[0])[11:16]] = f_["por_min"]
m91 = ser.get("91 · El emisor no responde", {})
check(all(v == 0 for t_, v in m91.items() if t_ < "15:00") and m91.get("15:15", 0) > 3,
      "gráfico: el 91 en cero hasta las 15:00 y salta después")

print("Modalidad")
c, r = run(2040)
mo = {fila(c, x)["Modalidad"]: fila(c, x) for x in r}
check(list(mo) == ["C|✖ Presente", "N|✔ E-commerce"],
      "Presente NO OK (Paystore + Pos Legacy), E-commerce OK (Decidir): %s" % list(mo))
check(mo["N|✔ E-commerce"]["Transacciones por minuto"] == "10,0 (normal 10,0)"
      and mo["C|✖ Presente"]["filtro"].startswith("var-modalidad=Presente&"),
      "E-commerce 10 por minuto (normal 10); clic filtra modalidad=Presente")
check(any(x["Dónde"] == "C|✖ Modalidad Presente" for x in donde()), "¿Dónde no está OK? incluye la modalidad Presente")
check(estado(modalidad="E-commerce")["estado_txt"] == "N|✔ OK" and estado(modalidad="Presente")["estado_txt"] == "C|✖ NO OK",
      "filtro Modalidad: E-commerce OK, Presente NO OK")

print("Gráficos hoy contra lo normal")
c, r = run(2010, res="1", frm="2026-09-24 13:00:00", to="2026-09-24 13:14:00")
s = {str(x[0])[11:16]: fila(c, x) for x in r}
t = s["13:06"]
check(c == ["time", "Hoy", "Lo normal", "Mínimo normal", "Máximo normal"] and t["Hoy"] == 0 and t["Lo normal"] == 35
      and t["Mínimo normal"] == 35 and t["Máximo normal"] == 75, "transacciones 13:06: hoy 0, normal 35, rango 35-75")
c, r = run(2011, res="15")
h = {str(x[0])[11:16]: fila(c, x) for x in r}
check(85 <= h["11:00"]["Lo normal"] <= 95 and abs(h["11:00"]["Hoy"] - h["11:00"]["Lo normal"]) < 4
      and h["15:15"]["Hoy"] < h["15:15"]["Lo normal"] - 10, "aceptación: normal a las 11:00, muy abajo a las 15:15")
c, r = run(2010, res="15", frm="2026-09-24 03:00:00", to="2026-09-24 05:00:00")
check(all(fila(c, x)["Lo normal"] is None for x in r), "madrugada sin días de referencia: sin error")

print("La carga de 5 minutos más mueve la ventana")
con.execute("INSERT INTO payway_poststage_prod_db.abt0_ctx_livemonitoring SELECT * REPLACE "
            "(minuto_utc + INTERVAL 5 MINUTE AS minuto_utc) FROM payway_poststage_prod_db.abt0_ctx_livemonitoring "
            "WHERE minuto_utc >= TIMESTAMPTZ '2026-09-24 15:48:00+00' AND minuto_utc < TIMESTAMPTZ '2026-09-24 15:53:00+00'")
check(estado(to="2026-09-24 16:05:00", ahora="2026-09-24 16:05:00")["ventana_txt"] == "12:35 a 12:40",
      "ABT hasta 15:57: los últimos 5 minutos pasan a 12:35 a 12:40")
c, r = run(2011, res="5", to="2026-09-24 16:05:00")
check(str(r[-1][0])[11:16] == "15:40", "el gráfico avanza hasta el bucket de las 15:40")
con.execute("DELETE FROM payway_poststage_prod_db.abt0_ctx_livemonitoring WHERE minuto_utc >= TIMESTAMPTZ '2026-09-24 15:53:00+00'")

print("Todas las consultas")
n = esperadas = 0
for p in json.load(open(ARCH, encoding="utf-8"))["panels"]:
    for ti, t in enumerate(p.get("targets") or []):
        if not t.get("rawSQL"):
            continue
        esperadas += 4
        for res in ("0", "1", "15", "60"):
            try:
                run(p["id"], ti, res=res)
                n += 1
            except Exception as ex:
                fallas.append("panel %s res %s: %s" % (p["id"], res, str(ex)[:300]))
check(n == esperadas, "%d ejecuciones sin error (%d consultas x 4 resoluciones)" % (n, esperadas // 4))

print("\n%s" % ("TODO OK" if not fallas else "FALLAS: %d" % len(fallas)))
for x in fallas:
    print("  -", x)
sys.exit(1 if fallas else 0)
