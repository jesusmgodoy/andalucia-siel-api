# Deja en una caché temporal tres elecciones recortadas (data-raw/fixtures.R),
# para que las funciones públicas trabajen sin red.
local_cache <- function(env = parent.frame()) {
  carpeta <- tempfile("cache")
  dir.create(file.path(carpeta, edicion), recursive = TRUE)
  for (k in c("198205", "198606", "200803")) {
    saveRDS(leer_zip(test_path("fixtures", paste0(k, ".zip"))),
            file.path(carpeta, edicion, paste0(k, ".rds")))
  }
  anterior <- options(eleccionesandalucia.cache = carpeta)
  do.call(on.exit, list(bquote({
    options(.(anterior))
    unlink(.(carpeta), recursive = TRUE)
  }), add = TRUE), envir = env)
  carpeta
}

por_registro <- function(tabla, columnas) tabla[!duplicated(tabla[columnas]), ]
