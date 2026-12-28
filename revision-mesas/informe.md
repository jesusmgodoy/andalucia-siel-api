# Revisión de las mesas pendientes contra el escrutinio oficial

Revisión del 21 de diciembre de 2026 sobre la edición `data-2026-12-20` (Parlamento de Andalucía). Alcance: las 231 mesas marcadas como `incomplete` o `inconsistent` y los 9 registros CERA de 1982.

> **Corrección del 24 de diciembre de 2026.** Las 4 mesas de Málaga 1986 (Archidona 2/0001/A, Fuengirola 1/0001/B, Marbella 1/0014/A y 1/0019/A) vuelven a `sin_resolver`: el BOJA da allí 7.898 votantes y 12.042 electores menos que el SIEL, así que es otro recuento y no prueba nada sobre ellas. Quedan explicadas **37 de 240** entradas (36 ceros oficiales y Almería 2004). En Huelva 1986 faltaba transcribir la Mesa para la Unidad de los Comunistas (2.881 votos). Donde el texto de abajo diga 40 o 41, vale esta nota; `mesas_revisadas.csv` ya está corregido. La edición publicada es `data-2026-12-21`.

## Resultado

La vía nueva ha sido comparar el SIEL con el **escrutinio general oficial** que la Junta Electoral de Andalucía publica en el BOJA a partir de las actas de las Juntas Electorales Provinciales. Es una fuente independiente del sistema informático del SIEL y no se había contrastado para estas incidencias.

| Caso | Entradas | Resultado | Estado revisado |
|---|---:|---|---|
| Mesas sin votos (HTTP 500) de 2015, 2018 y 2022 | 8 | **Resuelto**: el resultado oficial de Sevilla coincide voto a voto con el SIEL sin esas mesas | `cero_oficial` (solidez exacta) |
| Mesas sin votos de 1986 | 32 | **Resuelto**: en todas las provincias afectadas el oficial queda igual o por debajo del SIEL, sin hueco para los ~16.000 votantes que faltarían | `cero_oficial` (2 exactas, 30 por totales) |
| Almería 2004, 7/0003/A (más votantes que electores) | 1 | **Confirmado**: electores y votantes oficiales de Almería coinciden exactamente con el SIEL | `confirmado_oficial` |
| 1990: candidaturas ≠ resumen | 183 | Sin resolver: el BOJA de 1990 procede de otro recuento y no permite arbitrar mesa a mesa | `sin_resolver` |
| 1982: más votantes que electores | 7 | Sin resolver: patrón de dos mesas anotadas en una, sin cifra externa por mesa | `sin_resolver` |
| 1982: voto CERA | 9 | Sin resolver: ninguna fuente oficial consultada lo desglosa | `sin_resolver` |

**41 de 240 entradas quedan explicadas con fuente oficial.** Ninguna cifra se ha inventado ni repartido: los ceros eran ya el resultado oficial y en Almería 2004 se confirma que lo publicado es lo proclamado.

## Las 40 mesas "sin votos" no son datos perdidos del SIEL

El SIEL declara cero votos en esas mesas y su escrutinio devuelve HTTP 500 (reintentado hoy: las 40 siguen en 500). Hasta ahora se trataban como votos que el SIEL había perdido. El contraste muestra que **el resultado proclamado oficialmente tampoco los contiene**, mientras que su censo sí está incluido en el censo oficial.

| Elección | Provincia | Mesas sin votos | Votantes que habrían aportado* | Votantes BOJA − SIEL | Partidos idénticos |
|---|---|---:|---:|---:|---|
| 2022 | Sevilla | 4 | ≈1.390 | 0 | 5 de 5 (todos los que obtuvieron escaño) |
| 2018 | Sevilla | 2 | ≈670 | 0 | 5 de 5 |
| 2015 | Sevilla | 2 | ≈740 | −3.315** | 16 de 16 (todos) |
| 1986 | Cádiz | 16 | ≈7.930 | −31 | 0 de 10, suma de diferencias −63 |
| 1986 | Sevilla | 8 | ≈4.170 | −12 | 5 de 10, suma de diferencias −10 |
| 1986 | Málaga | 4 | ≈2.620 | −7.898 | 0 de 10 |
| 1986 | Granada | 2 | ≈520 | −99 | 11 de 11 |
| 1986 | Huelva | 1 | ≈380 | 0 | 8 de 9 |
| 1986 | Córdoba | 1 | ≈350 | −563 | 1 de 10, suma de diferencias +5 |

\* Censo de la mesa por la participación del resto de su municipio.
\** Errata interna del BOJA de 2015: su fila de Sevilla da 981.506 votos a candidaturas, pero sus propios partidos suman 984.821, igual que el SIEL.

En 2015, 2018 y 2022 la coincidencia es exacta. En 1986 los totales oficiales difieren un poco del SIEL en ambos sentidos, pero nunca hay un excedente oficial ni remotamente parecido a los votos que faltarían. Las mesas hermanas tienen participación normal (por ejemplo, Castillo de las Guardas 1/1/B, 55,7 %, igual que su municipio), así que los votos tampoco se anotaron en otra mesa.

**Qué significa:** esas mesas computaron cero votos en el escrutinio oficial, ya fuera porque no se constituyeron, porque se perdió el acta o porque se anuló. Ningún otro registro público les atribuye votos. Para el análisis:

- El cero es el dato oficial; no es un valor desconocido.
- Para participación o voto real, excluirlas: su cero no mide comportamiento electoral.
- La causa concreta solo la puede dar la Junta Electoral Provincial. No se ha encontrado prensa sobre incidencias en ellas.

## Almería 2004

BOJA núm. 62 de 2004: Almería, 427.305 electores y 306.943 votantes, exactamente la suma del SIEL incluida la mesa 7/0003/A (553 electores y 562 votantes). Las cifras de la mesa son, por tanto, las proclamadas. Que haya 9 votantes más que electores es legalmente posible: los interventores votan en la mesa donde actúan y en 2004 coincidieron generales y autonómicas, lo que duplicó los interventores. Aun así, la participación casi total de esa mesa (la hermana B vota al 77,7 %) es anómala. El arbitraje definitivo sería el censo de la misma mesa en las generales de ese día (Ministerio del Interior), cuya descarga está protegida por un desafío de Cloudflare que no se ha sorteado.

## Lo que sigue abierto y por qué

- **1990 (183 mesas).** Diferencias de 1 a 6 votos entre la suma por candidatura y el resumen, que cuadra consigo mismo. Es el desajuste típico entre la lista de votantes y las papeletas contadas. Los totales provinciales del BOJA de 1990 (núm. 69, 14 de agosto) no coinciden con la suma de mesas del SIEL en casi ningún partido (por ejemplo, PP en Córdoba: 72.959 oficial frente a 72.907), porque vienen del escrutinio general y las mesas de la noche electoral. No sirven para decidir qué mitad de cada mesa es la buena. Para Almería, el BOJA indica además que se excluyeron 5 mesas anuladas por sentencia y repetidas.
- **1982 (7 mesas).** Los votos de cada mesa son coherentes; falla el censo. En Écija 1/0004/A los votantes son exactamente el doble del censo (476 frente a 238); Ubrique 3/0002/A tiene 2.208 votantes para 1.029 electores, mientras sus 12 vecinas votan al 73–81 %. Todo apunta a votos de dos mesas anotados en una, pero los totales oficiales de 1982 proceden de otro recuento (Málaga: 664.149 electores oficiales frente a 572.581 en las mesas) y no permiten asignarlos.
- **CERA 1982 (9 registros).** Sin fuente.

## Archivos

| Archivo | Contenido |
|---|---|
| `mesas_revisadas.csv` | Las 240 entradas con estado original, estado revisado, solidez, dictamen y fuente |
| `contraste_boja_provincias.csv` | Comparación provincial BOJA frente a SIEL (electores, votantes, candidaturas, nulos, blancos y partidos) |
| `boja_oficial.json` | Cifras oficiales transcritas, con boletín, página y URL |
| `build_revision.py` | Regenera los dos CSV: `python3 -I build_revision.py <carpeta de la edición descomprimida> .` |
| `solicitud_actualizada.md` | Solicitud de acceso a información pública ajustada a lo que queda abierto |

Las cifras de 1986 y 2004 se han leído en escaneos y se han contrastado con OCR. Antes de publicarlas conviene una segunda lectura humana de `boja_oficial.json`. Los datos de la edición y el repositorio no se han modificado.
