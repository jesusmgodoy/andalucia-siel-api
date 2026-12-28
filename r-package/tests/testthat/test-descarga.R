test_that("borrar la caché respeta los ficheros ajenos", {
  carpeta <- local_cache()
  file.create(file.path(carpeta, "mio.txt"))
  dir.create(file.path(carpeta, "data-raw"))
  and_borrar_cache()
  expect_setequal(list.files(carpeta), c("mio.txt", "data-raw"))
})

test_that("un fichero alterado se rechaza y no se guarda", {
  carpeta <- tempfile("cache")
  anterior <- options(eleccionesandalucia.cache = carpeta)
  on.exit(options(anterior))
  local_mocked_bindings(descargar = function(url, destino, anno) writeLines("x", destino))
  expect_error(cargar_eleccion(2022), "SHA-256")
  expect_false(dir.exists(carpeta))
})

test_that("sin conexión el error es claro", {
  expect_error(
    suppressMessages(descargar("http://127.0.0.1:9/no.zip", tempfile(), 2022)),
    "conexi"
  )
})

test_that("la descarga real de 2022 coincide con el BOJA en Sevilla", {
  skip_on_cran()
  skip_if_not(identical(Sys.getenv("ELECCIONES_TEST_RED"), "true"), "ELECCIONES_TEST_RED no es true")
  carpeta <- tempfile("cache")
  dir.create(file.path(carpeta, "data-2000-01-01"), recursive = TRUE)
  anterior <- options(eleccionesandalucia.cache = carpeta)
  on.exit({
    options(anterior)
    unlink(carpeta, recursive = TRUE)
  })
  expect_message(p <- and_provincias(2022), "Descargando")
  expect_no_message(and_provincias(2022))
  expect_equal(list.files(carpeta), edicion) # la edición anterior se borra

  # BOJA núm. 132, de 12 de julio de 2022
  sevilla <- subset(p, codigo_provincia == "41")
  expect_equal(unique(sevilla$votantes), 927838L)
  votos <- sevilla$votos[match(c("PP", "PSOE-A", "VOX"), sevilla$partido)]
  expect_equal(votos, c(367561L, 243885L, 104759L))
})
