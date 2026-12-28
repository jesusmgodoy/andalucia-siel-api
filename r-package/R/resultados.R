#' Resultados por mesa electoral
#'
#' Descarga los resultados de una o varias elecciones al Parlamento de Andalucía
#' con una fila por mesa y candidatura. La primera vez que se pide una elección
#' se descargan entre 7 y 12 MB; después se lee de la copia guardada (véase
#' [and_borrar_cache()]).
#'
#' Las cifras de la mesa (`censo`, `votantes`...) se repiten en cada una de sus
#' candidaturas: para sumarlas hay que quedarse antes con una fila por mesa.
#'
#' @param anno Año de la elección, o vector de años. Los disponibles están en
#'   [elecciones_andalucia]. No hace falta el mes: nunca ha habido dos
#'   elecciones andaluzas en un mismo año.
#' @param cera Si es `TRUE`, incluye el voto de los residentes en el extranjero
#'   (CERA), que solo se conoce por provincia. En `and_mesas()` son filas con
#'   `codigo_municipio` igual a `"999"`; en [and_provincias()] se suma al
#'   resto. El CERA de 1982 no está disponible en la fuente.
#'
#' @return Un `data.frame` ordenado por territorio y número de votos, con estas
#'   columnas:
#' \describe{
#'   \item{anno, mes}{Año y mes de la elección.}
#'   \item{codigo_provincia, provincia, codigo_municipio, municipio}{Códigos
#'     del INE, con ceros a la izquierda, y nombres de la fuente.}
#'   \item{codigo_distrito, codigo_seccion, codigo_mesa}{Distrito y sección
#'     censal, y letra de la mesa (`"U"` si es única).}
#'   \item{id_seccion}{Código de diez cifras de la sección censal (el CUSEC del
#'     INE), para cruzar con cartografía o renta. El seccionado cambia con el
#'     tiempo: usa el del año de la elección.}
#'   \item{censo, votantes, abstenciones}{Participación.}
#'   \item{votos_validos, votos_blancos, votos_nulos, votos_candidaturas}{Votos
#'     por tipo. Los válidos son la suma de los votos en blanco y a
#'     candidaturas.}
#'   \item{calidad, nota_calidad}{Fiabilidad del registro y su explicación;
#'     véase [eleccionesandalucia-package].}
#'   \item{partido}{Siglas armonizadas; véase [partidos_andalucia].}
#'   \item{siglas, denominacion}{Siglas y nombre de la candidatura, según la
#'     fuente.}
#'   \item{votos}{Votos de la candidatura. `NA` significa desconocido, no cero.}
#' }
#' @seealso [and_secciones()], [and_municipios()], [and_provincias()]
#' @export
#' @examplesIf interactive()
#' mesas <- and_mesas(2026)
#'
#' # Solo mesas sin problemas conocidos
#' subset(mesas, calidad %in% c("correcta", "corregida", "confirmada_oficial"))
and_mesas <- function(anno, cera = FALSE) {
  comprobar_logico(cera, "cera")
  por_eleccion(anno, function(datos) {
    registros <- datos$registros
    registros$id_seccion <- id_seccion(registros)
    territorio <- c(columnas_territorio$seccion, "codigo_mesa", "id_seccion")
    registros <- registros[c("anno", "mes", territorio, names(cifras), "calidad", "nota_calidad")]
    usar <- cera | registros$codigo_municipio != "999"
    unir_votos(registros, datos$votos, which(usar))
  })
}

#' Resultados por sección censal, municipio o provincia
#'
#' Suman las mesas de cada territorio y devuelven una fila por territorio y
#' candidatura. Aceptan varias elecciones a la vez.
#'
#' Las sumas parten de las mesas, no de los totales que publica la fuente, que
#' en 1982 y 1990 proceden en parte de otro recuento. Incluyen las mesas
#' dudosas, con los datos que se conocen de ellas; `mesas_dudosas` dice cuántas
#' hay. Solo aparecen en 1982, 1986 y 1990.
#'
#' El voto CERA solo se conoce por provincia, así que las secciones y los
#' municipios nunca lo incluyen.
#'
#' @inheritParams and_mesas
#' @param distritos Si es `TRUE`, `and_municipios()` devuelve los resultados por
#'   distrito municipal en vez de por municipio.
#'
#' @return Un `data.frame` como el de [and_mesas()], con las columnas de
#'   territorio que correspondan y, en lugar de `calidad` y `nota_calidad`:
#' \describe{
#'   \item{mesas}{Número de mesas sumadas.}
#'   \item{mesas_dudosas}{Cuántas de ellas son incoherentes o incompletas.}
#' }
#' @name resultados_agregados
#' @examplesIf interactive()
#' # Evolución del voto por provincia
#' and_provincias(c(2018, 2022, 2026))
#'
#' # Porcentaje sobre voto válido por municipio
#' municipios <- and_municipios(2026)
#' municipios$porcentaje <- 100 * municipios$votos / municipios$votos_validos
#'
#' # Toda la serie
#' and_provincias(elecciones_andalucia$anno)
NULL

#' @rdname resultados_agregados
#' @export
and_secciones <- function(anno) {
  por_eleccion(anno, function(datos) {
    tabla <- agregar(datos, "seccion", cera = FALSE)
    tabla$id_seccion <- id_seccion(tabla)
    delante <- c("anno", "mes", columnas_territorio$seccion, "id_seccion")
    tabla[c(delante, setdiff(names(tabla), delante))]
  })
}

#' @rdname resultados_agregados
#' @export
and_municipios <- function(anno, distritos = FALSE) {
  comprobar_logico(distritos, "distritos")
  nivel <- if (distritos) "distrito" else "municipio"
  por_eleccion(anno, agregar, nivel = nivel, cera = FALSE)
}

#' @rdname resultados_agregados
#' @export
and_provincias <- function(anno, cera = TRUE) {
  comprobar_logico(cera, "cera")
  if (cera && 1982 %in% anno) {
    warning("La fuente no ofrece el voto CERA de 1982: sus totales no lo incluyen.",
            call. = FALSE)
  }
  por_eleccion(anno, agregar, nivel = "provincia", cera = cera)
}

columnas_territorio <- list(provincia = c("codigo_provincia", "provincia"))
columnas_territorio$municipio <- c(columnas_territorio$provincia, "codigo_municipio", "municipio")
columnas_territorio$distrito <- c(columnas_territorio$municipio, "codigo_distrito")
columnas_territorio$seccion <- c(columnas_territorio$distrito, "codigo_seccion")

agregar <- function(datos, nivel, cera) {
  registros <- datos$registros
  es_cera <- registros$codigo_municipio == "999"
  usar <- which(cera | !es_cera)
  registros <- registros[usar, ]
  es_cera <- es_cera[usar]

  clave <- pegar(registros[columnas_territorio[[nivel]]])
  primera <- !duplicated(clave)
  grupo <- match(clave, clave[primera])
  sumar <- function(x) as.integer(rowsum(as.numeric(x), grupo, na.rm = TRUE)[, 1])

  tabla <- registros[primera, c("anno", "mes", columnas_territorio[[nivel]])]
  tabla$mesas <- sumar(!es_cera)
  tabla$mesas_dudosas <- sumar(!es_cera & registros$calidad %in% c("incoherente", "incompleta"))
  tabla[names(cifras)] <- lapply(registros[names(cifras)], sumar)

  votos <- datos$votos
  votos$registro <- grupo[match(votos$registro, usar)]
  votos <- votos[!is.na(votos$registro), ]
  celda <- (votos$registro - 1) * max(votos$lista) + votos$lista
  una <- !duplicated(celda)
  suma <- rowsum(votos$votos, celda, reorder = FALSE)[, 1]
  votos <- votos[una, ]
  votos$votos <- as.integer(suma)
  unir_votos(tabla, votos, seq_len(nrow(tabla)))
}

# Une a cada registro las candidaturas de su provincia. Un registro sin
# candidaturas conocidas conserva una fila, con partido y votos NA.
unir_votos <- function(registros, votos, usar) {
  votos <- votos[votos$registro %in% usar, ]
  sin_votos <- setdiff(usar, votos$registro)
  if (length(sin_votos)) {
    votos <- rbind(votos, data.frame(registro = sin_votos, lista = NA, votos = NA))
  }
  partidos <- candidaturas(registros$anno[1])
  tabla <- cbind(
    registros[votos$registro, ],
    partidos[votos$lista, c("partido", "siglas", "denominacion")],
    votos = votos$votos
  )
  territorio <- intersect(c("codigo_provincia", "codigo_municipio", "codigo_distrito",
                            "codigo_seccion", "codigo_mesa"), names(tabla))
  orden <- do.call(order, c(unname(tabla[territorio]), list(-tabla$votos, votos$lista),
                            method = "radix"))
  tabla[orden, ]
}

id_seccion <- function(x) {
  id <- paste0(x$codigo_provincia, x$codigo_municipio, x$codigo_distrito, x$codigo_seccion)
  id[x$codigo_municipio == "999"] <- NA
  id
}

por_eleccion <- function(anno, funcion, ...) {
  anno <- comprobar_anno(anno)
  tabla <- do.call(rbind, lapply(anno, function(a) funcion(cargar_eleccion(a), ...)))
  rownames(tabla) <- NULL
  tabla
}

comprobar_anno <- function(anno) {
  disponibles <- eleccionesandalucia::elecciones_andalucia$anno
  numero <- suppressWarnings(as.numeric(as.character(anno)))
  malos <- !numero %in% disponibles
  if (!length(numero) || any(malos)) {
    stop("No hay elecciones al Parlamento de Andaluc\u00eda en: ",
         if (length(numero)) paste(anno[malos], collapse = ", ") else "(vac\u00edo)",
         ".\nA\u00f1os disponibles: ", paste(disponibles, collapse = ", "), ".", call. = FALSE)
  }
  unique(as.integer(numero))
}

comprobar_logico <- function(x, nombre) {
  if (!isTRUE(x) && !isFALSE(x)) {
    stop("`", nombre, "` debe ser TRUE o FALSE.", call. = FALSE)
  }
}
