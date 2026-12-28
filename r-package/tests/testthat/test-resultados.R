test_that("una mesa conserva sus cifras, sus códigos y su calidad", {
  local_cache()
  ecija <- and_mesas(1982)
  expect_equal(unique(ecija$municipio), "ECIJA")
  expect_equal(unique(ecija$id_seccion), "4103901004")
  a <- ecija[ecija$codigo_mesa == "A", ]
  expect_equal(unique(a$censo), 238L)
  expect_equal(unique(a$votantes), 476L)
  expect_equal(unique(a$calidad), "incompleta")
  expect_equal(a$votos[a$partido == "PSOE-A"], 278L)
  expect_false(is.unsorted(-a$votos))
})

test_that("el CERA solo aparece si se pide y es el municipio 999", {
  local_cache()
  expect_false("999" %in% and_mesas(2008)$codigo_municipio)
  mesas <- and_mesas(2008, cera = TRUE)
  cera <- mesas[mesas$codigo_municipio == "999", ]
  expect_setequal(cera$codigo_provincia, c("14", "29"))
  expect_true(all(is.na(cera$id_seccion)) && all(is.na(cera$codigo_mesa)))

  con <- and_provincias(2008)
  sin <- and_provincias(2008, cera = FALSE)
  expect_equal(sum(con$votos) - sum(sin$votos), sum(cera$votos))
  expect_equal(con$mesas[1], sin$mesas[1])
})

test_that("un CERA desconocido queda como NA y se avisa al sumar", {
  local_cache()
  cera <- subset(and_mesas(1982, cera = TRUE), codigo_municipio == "999")
  expect_equal(nrow(cera), 1L)
  expect_true(is.na(cera$votos) && is.na(cera$partido) && is.na(cera$censo))
  expect_warning(p <- and_provincias(1982), "CERA de 1982")
  expect_equal(sum(p$votos), sum(and_mesas(1982)$votos))
})

test_that("cero oficial son ceros; un escrutinio que falta es NA", {
  local_cache()
  mesas <- and_mesas(1986)
  cero <- mesas[mesas$calidad == "cero_oficial", ]
  expect_gt(nrow(cero), 1L)
  expect_true(all(cero$votos == 0L))
  falta <- mesas[mesas$calidad == "incompleta", ]
  expect_equal(unique(falta$municipio), "ARCHIDONA")
  expect_true(all(is.na(falta$votos)))

  archidona <- subset(and_municipios(1986), municipio == "ARCHIDONA")
  expect_equal(unique(archidona$mesas_dudosas), 1L)
  expect_false(anyNA(archidona$votos))
})

test_that("todos los niveles suman lo mismo", {
  local_cache()
  mesas <- and_mesas(1986)
  territorio <- c("codigo_provincia", "codigo_municipio", "codigo_distrito", "codigo_seccion")
  votos <- sum(mesas$votos, na.rm = TRUE)
  censo <- sum(por_registro(mesas, c(territorio, "codigo_mesa"))$censo)
  niveles <- list(
    list(and_secciones(1986), territorio),
    list(and_municipios(1986, distritos = TRUE), territorio[1:3]),
    list(and_municipios(1986), territorio[1:2]),
    list(and_provincias(1986, cera = FALSE), territorio[1])
  )
  for (nivel in niveles) {
    expect_equal(sum(nivel[[1]]$votos, na.rm = TRUE), votos)
    expect_equal(sum(por_registro(nivel[[1]], nivel[[2]])$censo), censo)
    expect_false(anyDuplicated(nivel[[1]][c(nivel[[2]], "siglas", "denominacion")]) > 0)
  }
})

test_that("partido une las grafías de una misma elección", {
  local_cache()
  pp <- subset(and_provincias(2008), partido == "PP")
  expect_setequal(pp$siglas, c("PP", "P.P."))
  expect_setequal(pp$codigo_provincia, c("14", "29"))
})

test_that("se da nombre a los municipios que la fuente deja sin él", {
  local_cache()
  expect_true("CUEVAS BAJAS" %in% and_municipios(2008)$municipio)
  expect_false(anyNA(and_municipios(2008)$municipio))
})

test_that("varias elecciones se apilan y los años repetidos no se duplican", {
  local_cache()
  dos <- and_municipios(c(1986, "2008", 1986))
  expect_equal(unique(dos$anno), c(1986L, 2008L))
  expect_equal(dos, rbind(and_municipios(1986), and_municipios(2008)))
})

test_that("los argumentos inválidos dan un error claro", {
  expect_error(and_mesas(2020), "2020.*1982")
  expect_error(and_mesas("abc"), "abc")
  expect_error(and_mesas(NA), "NA")
  expect_error(and_mesas(numeric()), "disponibles")
  expect_error(and_mesas(2022, cera = NA), "cera")
  expect_error(and_municipios(2022, distritos = "si"), "distritos")
})
