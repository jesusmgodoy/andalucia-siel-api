# Solicitud de acceso a información pública (versión actualizada, 21-12-2026)

**Destinatario:** Consejería competente en materia electoral de la Junta de Andalucía (Sistema de Información Electoral, SIEL), con traslado, si procede, a las Juntas Electorales Provinciales o a los archivos que custodien la documentación electoral. Se presenta a través del Portal de Transparencia de la Junta de Andalucía.

**Fundamento:** Ley 1/2014, de 24 de junio, de Transparencia Pública de Andalucía, y Ley 19/2013, de 9 de diciembre.

**Solicitante:** [nombre y apellidos] · [DNI] · [correo electrónico para notificaciones]

---

## Exposición

El servicio web público del SIEL (`https://ws040.juntadeandalucia.es/siel-api`) publica los resultados de las elecciones al Parlamento de Andalucía desde 1982, por mesa electoral. Tras contrastarlo con los resultados oficiales del escrutinio general publicados en el BOJA, quedan estas cuestiones (relación completa en `mesas_revisadas.csv`):

1. **40 mesas con cero votos**: 32 de 1986, 2 de 2015, 2 de 2018 y 4 de 2022. Su censo figura en el censo oficial, pero el SIEL no les atribuye votos y la consulta de su escrutinio devuelve siempre HTTP 500. En 36 de ellas tampoco los recoge el resultado proclamado en el BOJA; en las 4 de Málaga de 1986 (Archidona 2/0001/A, Fuengirola 1/0001/B, Marbella 1/0014/A y 1/0019/A) el BOJA procede de otro recuento y no permite saberlo.
2. **183 mesas de 1990** en las que los votos por candidatura no suman los votos a candidaturas del resumen de la mesa.
3. **7 mesas de 1982 con más votantes que electores** (Ubrique 3/0002/A, Pozoblanco 4/0001/A, Rute 2/0001/A, Baeza 1/0001/B, Rus 2/0001/B, Écija 1/0004/A y Guadalcanal 1/0001/B), con un patrón compatible con votos de dos mesas anotados en una.
4. **Voto de los residentes ausentes (CERA) de 1982** por provincia, que el SIEL no devuelve (HTTP 500).

## Solicito

1. Para las 40 mesas del punto 1, que se indique si **no llegaron a constituirse, si su acta se extravió o si su votación fue anulada**, y, si hubo votación, sus datos de escrutinio (votantes, nulos, blancos y votos de cada candidatura) o copia del acta.
2. Para las mesas de los puntos 2 y 3, los datos de las actas de escrutinio de mesa (censo, votantes, nulos, blancos y votos de cada candidatura) y, en el caso de 1982, la relación de mesas efectivamente constituidas en esas secciones.
3. Los datos del voto CERA de 1982 por provincia, con el mismo desglose.
4. Cuando algo de lo anterior no conste en formato electrónico, copia de las actas o indicación del archivo que las conserva.

**Formato preferido:** CSV u hoja de cálculo; en su defecto, copia digital de las actas.

[lugar y fecha]

[firma]
