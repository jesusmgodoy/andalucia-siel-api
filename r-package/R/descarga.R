# Descarga y caché. Cada elección se descarga una vez, se comprueba su SHA-256
# y se guarda ya leída (menos de medio MB) en una carpeta por edición de datos.

carpeta_cache <- function() {
  getOption(
    "eleccionesandalucia.cache",
    tools::R_user_dir("eleccionesandalucia", "cache")
  )
}

#' Borrar los datos descargados
#'
#' El paquete guarda cada elección que descarga para no repetir la descarga.
#' Esta función borra esos ficheros. Los de ediciones de datos anteriores se
#' borran solos cuando se descarga una elección con una versión nueva del
#' paquete.
#'
#' @return La ruta de la carpeta, de forma invisible.
#' @export
#' @examplesIf interactive()
#' and_borrar_cache()
and_borrar_cache <- function() {
  carpeta <- carpeta_cache()
  unlink(ediciones_en_cache(carpeta), recursive = TRUE)
  invisible(carpeta)
}

# Solo las carpetas que crea el paquete: la opción puede apuntar a una carpeta
# con otros ficheros del usuario.
ediciones_en_cache <- function(carpeta) {
  list.files(carpeta, pattern = "^data-[0-9]{4}-[0-9]{2}-[0-9]{2}$", full.names = TRUE)
}

cargar_eleccion <- function(anno) {
  fichero <- ficheros[ficheros$anno == anno, ]
  carpeta <- file.path(carpeta_cache(), edicion)
  rds <- file.path(carpeta, paste0(fichero$convocatoria, ".rds"))
  if (file.exists(rds)) {
    datos <- tryCatch(readRDS(rds), error = function(e) NULL)
    if (!is.null(datos)) return(datos)
  }

  zip <- tempfile(fileext = ".zip")
  on.exit(unlink(zip))
  descargar(fichero$url, zip, anno)
  if (!identical(digest::digest(file = zip, algo = "sha256"), fichero$sha256)) {
    stop("El fichero descargado de ", anno, " no coincide con su SHA-256. ",
         "Vuelve a intentarlo.", call. = FALSE)
  }
  datos <- leer_zip(zip)

  dir.create(carpeta, recursive = TRUE, showWarnings = FALSE)
  anteriores <- ediciones_en_cache(carpeta_cache())
  unlink(anteriores[basename(anteriores) != edicion], recursive = TRUE)
  # Se escribe aparte y se renombra: una interrupción no deja un fichero a medias.
  parcial <- tempfile(tmpdir = carpeta)
  saveRDS(datos, parcial)
  file.rename(parcial, rds)
  datos
}

descargar <- function(url, destino, anno) {
  message("Descargando las elecciones de ", anno, "...")
  anterior <- options(timeout = max(600, getOption("timeout")))
  on.exit(options(anterior))
  error <- function(e) {
    stop("No se han podido descargar los datos de ", anno,
         ". Comprueba la conexi\u00f3n a internet.\n", conditionMessage(e), call. = FALSE)
  }
  tryCatch(
    utils::download.file(url, destino, mode = "wb", quiet = TRUE),
    error = error, warning = error
  )
}
