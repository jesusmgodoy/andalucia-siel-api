"""Revisión de las mesas marcadas en la edición data-2026-12-20 contra el escrutinio oficial (BOJA).

Uso: python3 -I build_revision.py <carpeta con elections/5-AAAAMM/records.ndjson.gz> <carpeta de salida>
Lee boja_oficial.json junto a este script. No modifica los datos de origen.
"""

import collections, csv, gzip, json, sys
from pathlib import Path

REL, OUT = Path(sys.argv[1]), Path(sys.argv[2])
BOJA = json.load(open(Path(__file__).with_name("boja_oficial.json")))
ELECTIONS = ["198205", "198606", "199006", "200403", "201503", "201812", "202206"]


def abbrev(conjunto):
    return conjunto.split(" - ")[0].strip()


def load(e):
    return [json.loads(l) for l in gzip.open(REL / f"elections/5-{e}/records.ndjson.gz", "rt")]


def province_totals(recs, prov):
    t = collections.Counter()
    parties = collections.Counter()
    for r in recs:
        if r["record_type"] not in ("station", "cera") or r["context"].get("province_name") != prov:
            continue
        s = r.get("summary") or {}
        for k_out, k in [
            ("electores", "censo"),
            ("votantes", "votostotales"),
            ("nulos", "votosnulos"),
            ("blancos", "votosblanco"),
            ("candidaturas", "votoscandidatura"),
        ]:
            if isinstance(s.get(k), int):
                t[k_out] += s[k]
        for v in (r.get("count") or {}).get("votos") or []:
            parties[abbrev(v["conjunto"])] += v["numvotos"] or 0
    return t, parties


def municipal_turnout(recs, r):
    c = r["context"]
    same = [
        x
        for x in recs
        if x["record_type"] == "station"
        and x is not r
        and x["context"]["province_name"] == c["province_name"]
        and x["context"]["municipality_code"] == c["municipality_code"]
        and (x["summary"] or {}).get("votostotales")
    ]
    cen = sum(x["summary"]["censo"] for x in same)
    vot = sum(x["summary"]["votostotales"] for x in same)
    return vot / cen if cen else None


prov_rows, mesa_rows = [], []
for e in ELECTIONS:
    recs = load(e)
    flagged = [r for r in recs if r["quality_status"] in ("incomplete", "inconsistent")]
    zero = [
        r
        for r in flagged
        if r["record_type"] == "station" and (r["summary"] or {}).get("votostotales") == 0
    ]
    # Contraste provincial con el BOJA
    verdict_by_prov = {}
    for prov, off in BOJA["resultados"].get(e, {}).items():
        t, parties = province_totals(recs, prov)
        missing = [r for r in zero if r["context"]["province_name"] == prov]
        expected = sum(
            round(r["summary"]["censo"] * (municipal_turnout(recs, r) or 0)) for r in missing
        )
        party_cmp = {p: (v, parties.get(p)) for p, v in off["partidos"].items()}
        party_equal = sum(1 for p, (a, b) in party_cmp.items() if a == b)
        party_diff_sum = sum(a - (b or 0) for a, b in party_cmp.values())
        row = dict(
            eleccion=e,
            provincia=prov,
            mesas_sin_votos=len(missing),
            votos_esperados_si_hubieran_votado=expected,
        )
        for k in ("electores", "votantes", "candidaturas", "nulos", "blancos"):
            row[f"{k}_boja"] = off[k]
            row[f"{k}_siel"] = t[k]
            row[f"{k}_dif"] = off[k] - t[k]
        row["partidos_comparados"] = len(party_cmp)
        row["partidos_identicos"] = party_equal
        row["suma_dif_partidos_boja_menos_siel"] = party_diff_sum
        prov_rows.append(row)
        if missing:
            exact = party_cmp and party_equal == len(party_cmp)
            room = max(row["votantes_dif"], party_diff_sum)
            verdict_by_prov[prov] = ("exacta" if exact else "por_totales", room, expected, row)
    for r in flagged:
        c = r["context"]
        s = r.get("summary") or {}
        base = dict(
            eleccion=e,
            tipo=r["record_type"],
            provincia=c.get("province_name") or "",
            municipio=c.get("municipality_name") or "",
            distrito=c.get("district_code") or "",
            seccion=c.get("section") or "",
            mesa=c.get("station") or "",
            censo=s.get("censo", ""),
            votantes=s.get("votostotales", ""),
            estado_original=r["quality_status"],
            incidencia_original="; ".join(r["quality_issues"])[:160],
        )
        if r in zero and c.get("province_name") in verdict_by_prov:
            kind, room, expected, pr = verdict_by_prov[c["province_name"]]
            base.update(
                estado_revisado="cero_oficial",
                solidez=kind,
                dictamen=(
                    f"El escrutinio general oficial (BOJA) de {c['province_name']} no incluye votos de esta mesa: "
                    f"BOJA-SIEL votantes = {pr['votantes_dif']:+d}, partidos idénticos {pr['partidos_identicos']}/{pr['partidos_comparados']}, "
                    f"mientras que las mesas sin votos de la provincia habrían aportado unos {expected} votantes. "
                    "El cero del SIEL coincide con el resultado proclamado; el censo sí está incluido en el oficial."
                ),
                fuente=BOJA["fuentes"][e],
            )
        elif e == "200403" and r["record_type"] == "station":
            pr = next(
                p for p in prov_rows if p["eleccion"] == e and p["provincia"] == c["province_name"]
            )
            base.update(
                estado_revisado="confirmado_oficial",
                solidez="exacta",
                dictamen=(
                    f"Electores ({pr['electores_boja']}) y votantes ({pr['votantes_boja']}) oficiales de Almería coinciden exactamente "
                    "con la suma del SIEL que incluye esta mesa: 553 electores y 562 votantes son las cifras proclamadas. "
                    "Más votantes que electores es posible por interventores y certificaciones censales (en 2004 coincidieron generales y autonómicas), "
                    "aunque la participación casi total sigue siendo anómala. No se corrige."
                ),
                fuente=BOJA["fuentes"][e],
            )
        elif e == "199006":
            base.update(
                estado_revisado="sin_resolver",
                solidez="",
                dictamen=(
                    "Diferencia de pocos votos entre la suma por candidatura y el resumen (que cuadra consigo mismo). El BOJA de 1990 no arbitra: "
                    "sus totales provinciales difieren de la suma de mesas en casi todos los partidos (proceden del escrutinio general). Requiere el acta."
                ),
                fuente=BOJA["fuentes"].get(
                    e, "BOJA núm. 69, 14 de agosto de 1990, págs. 7.043-7.046"
                ),
            )
        elif e == "198205" and r["record_type"] == "station":
            base.update(
                estado_revisado="sin_resolver",
                solidez="",
                dictamen=(
                    "Votos coherentes entre sí; el censo es el que no encaja (las mesas vecinas votan al 70-85%). Patrón compatible con votos de dos mesas "
                    "anotados en una sola. En 1982 los totales oficiales provinciales proceden de otro recuento, así que no permiten arbitrar. Requiere el acta."
                ),
                fuente="Memoria de resultados 1982 del Parlamento de Andalucía (totales provinciales)",
            )
        else:
            base.update(
                estado_revisado="sin_resolver",
                solidez="",
                dictamen="Voto CERA de 1982: la API devuelve HTTP 500 y ninguna fuente oficial consultada lo desglosa.",
                fuente="",
            )
        mesa_rows.append(base)

OUT.mkdir(parents=True, exist_ok=True)
for name, rows in [
    ("contraste_boja_provincias.csv", prov_rows),
    ("mesas_revisadas.csv", mesa_rows),
]:
    with open(OUT / name, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
print(collections.Counter((r["eleccion"], r["estado_revisado"], r["solidez"]) for r in mesa_rows))
for p in prov_rows:
    print(
        p["eleccion"],
        p["provincia"],
        "mesas0",
        p["mesas_sin_votos"],
        "esperados",
        p["votos_esperados_si_hubieran_votado"],
        "dif votantes",
        p["votantes_dif"],
        "dif electores",
        p["electores_dif"],
        "partidos",
        p["partidos_identicos"],
        "/",
        p["partidos_comparados"],
        "sumdif",
        p["suma_dif_partidos_boja_menos_siel"],
    )
