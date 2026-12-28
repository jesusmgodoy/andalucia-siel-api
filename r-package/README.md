# eleccionesandalucia

Paquete de R con los resultados de las 13 elecciones al Parlamento de Andalucía
(1982–2026), por mesa electoral, sección censal, municipio o provincia.

Sigue el estilo de [infoelectoral](https://cran.r-project.org/package=infoelectoral),
que cubre las elecciones generales, europeas y municipales pero no las
autonómicas. Los datos salen de las
[ediciones publicadas](https://github.com/jesusmgodoy/andalucia-siel-api/releases)
de este mismo repositorio.

## Instalación

```r
# install.packages("remotes")
remotes::install_github("jesusmgodoy/andalucia-siel-api", subdir = "r-package")
```

## Uso

```r
library(eleccionesandalucia)

elecciones_andalucia                  # las elecciones disponibles

and_mesas(2026)                       # por mesa
and_secciones(2026)                   # por sección censal
and_municipios(2026)                  # por municipio (distritos = TRUE, por distrito)
and_provincias(c(2018, 2022, 2026))   # por provincia, varias elecciones a la vez
```

Todas devuelven un `data.frame` con una fila por territorio y candidatura. Por
ejemplo, los votos de tres partidos en toda Andalucía:

```r
p <- and_provincias(c(2018, 2022, 2026))
p <- p[p$partido %in% c("PP", "PSOE-A", "VOX"), ]
xtabs(votos ~ anno + partido, p)
#>       partido
#> anno        PP  PSOE-A     VOX
#>   2018  750778 1010889  396607
#>   2022 1589272  888325  496618
#>   2026 1744728  955584  580293
```

La primera vez que se pide una elección se descargan entre 7 y 12 MB; después se
lee de una copia local. `and_borrar_cache()` la elimina.

## Antes de analizar

- **Las cifras de participación se repiten** en cada candidatura. Para sumar el
  censo o los votantes, quédate antes con una fila por territorio.
- **`NA` significa desconocido, no cero.**
- **Revisa la calidad.** En `and_mesas()`, la columna `calidad`; en los demás
  niveles, `mesas_dudosas`. Solo hay mesas dudosas en 1982 (7), 1986 (4) y
  1990 (183).
- **El voto CERA** solo se conoce por provincia. `and_provincias()` lo suma
  salvo que pidas `cera = FALSE`; los demás niveles no lo incluyen. El de 1982
  no está disponible.
- **`partido`** une las distintas grafías de unas mismas siglas para comparar
  elecciones, pero no une coaliciones ni partidos sucesores. La tabla completa
  está en `partidos_andalucia`.
- **`id_seccion`** es el código CUSEC del INE, para cruzar con cartografía o
  renta. El seccionado cambia: usa el del año de la elección.

## Mantenimiento

Cada versión del paquete usa una edición de datos fija, de modo que un análisis
se puede repetir. Tras publicar otra edición, desde esta carpeta:

```sh
Rscript data-raw/tablas.R <carpeta de la edición>
```

y sube la versión en `DESCRIPTION` y `NEWS.md`.

## Fuente y licencia

El código tiene licencia MIT. Al difundir los datos, cita la fuente:
*«Información obtenida del Portal de la Junta de Andalucía»*. Es un proyecto
independiente, sin relación con la Junta de Andalucía.
