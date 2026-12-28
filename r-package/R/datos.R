#' Elecciones al Parlamento de Andalucía disponibles
#'
#' Las 13 elecciones que ofrece el paquete, con el recuento de mesas de la
#' edición de datos que descarga.
#'
#' @format Un `data.frame` con una fila por elección:
#' \describe{
#'   \item{anno, mes}{Año y mes de la elección.}
#'   \item{fecha}{Día de la votación.}
#'   \item{mesas}{Número de mesas electorales.}
#'   \item{mesas_corregidas}{Mesas con un error conocido de la fuente que se ha
#'     corregido y verificado.}
#'   \item{mesas_dudosas}{Mesas cuyas cifras no cuadran o están incompletas.}
#' }
#' @source <https://github.com/jesusmgodoy/andalucia-siel-api>
"elecciones_andalucia"

#' Candidaturas al Parlamento de Andalucía
#'
#' Todas las candidaturas de cada elección, con unas siglas armonizadas para
#' comparar resultados a lo largo del tiempo.
#'
#' La fuente escribe de varias formas las siglas de un mismo partido, a veces
#' en una misma elección: en 2008 el Partido Popular es "PP" en unas provincias
#' y "P.P." en otras. La columna `partido` une esas grafías. Además separa las
#' formaciones distintas que comparten siglas: el PSA de 1982 (`"PSA-PA"`) y el
#' de 2004 (`"PSA"`), y la coalición Adelante Andalucía de 2018
#' (`"ADELANTE ANDALUCÍA (2018)"`), que incluía a Podemos e Izquierda Unida, y
#' el partido del mismo nombre que se presenta desde 2022.
#'
#' Nación Andaluza aparece como `"N.A."`, porque sus siglas ("NA") se confunden
#' con un dato ausente al guardar y volver a leer un CSV.
#'
#' `partido` no une coaliciones ni partidos sucesores: AP, AP-PDP-PL y PP son
#' tres valores distintos, igual que IU-CA, IULV-CA y PorA.
#'
#' @format Un `data.frame` con una fila por elección y candidatura:
#' \describe{
#'   \item{anno}{Año de la elección.}
#'   \item{partido}{Siglas armonizadas.}
#'   \item{siglas, denominacion}{Siglas y nombre, según la fuente.}
#'   \item{candidatura}{Texto literal de la fuente.}
#'   \item{votos}{Votos en toda Andalucía, incluido el voto CERA.}
#' }
#' @source <https://github.com/jesusmgodoy/andalucia-siel-api>
"partidos_andalucia"
