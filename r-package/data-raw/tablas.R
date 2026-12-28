# Genera data/*.rda y R/sysdata.rda a partir de una edición de datos.
# Uso, desde la carpeta del paquete:
#   Rscript data-raw/tablas.R ../data-release-2026-12-21/release
# Al publicar otra edición de datos, repetir y subir la versión del paquete.

carpeta <- commandArgs(TRUE)[1]
catalogo <- jsonlite::fromJSON(file.path(carpeta, "catalog.json"), simplifyVector = FALSE)

campo <- function(x, nombre) vapply(x, function(e) e[[nombre]], if (nombre %in% c("url", "sha256", "filename")) "" else 0)
suma <- function(x, estados) {
  vapply(x, function(e) sum(0L, unlist(e$station_quality[estados])), 0)
}
el <- catalogo$elections[order(campo(catalogo$elections, "election"))]
convocatoria <- as.integer(campo(el, "election"))
dias <- as.integer(sub(" .*", "", vapply(el, function(e) e$label, "")))

elecciones_andalucia <- data.frame(
  anno = convocatoria %/% 100L,
  mes = convocatoria %% 100L,
  fecha = as.Date(sprintf("%d-%02d-%02d", convocatoria %/% 100L, convocatoria %% 100L, dias)),
  mesas = as.integer(campo(el, "stations")),
  mesas_corregidas = as.integer(suma(el, "corrected")),
  mesas_dudosas = as.integer(suma(el, c("inconsistent", "incomplete")))
)
stopifnot(!anyDuplicated(elecciones_andalucia$anno))

ficheros <- data.frame(
  anno = convocatoria %/% 100L,
  convocatoria = convocatoria,
  url = campo(el, "url"),
  sha256 = campo(el, "sha256")
)
edicion <- catalogo$version

# Tablas de todas las elecciones -------------------------------------------
leer <- function(convocatoria, fichero, columnas) {
  zip <- file.path(carpeta, sprintf("andalusia-parliament-%d.zip", convocatoria))
  tmp <- tempfile()
  on.exit(unlink(tmp, recursive = TRUE))
  ruta <- utils::unzip(zip, sprintf("elections/5-%d/%s", convocatoria, fichero), exdir = tmp)
  utils::read.csv(ruta, check.names = FALSE, na.strings = "", encoding = "UTF-8",
                  colClasses = "character")[columnas]
}

# Municipios a los que el SIEL no pone nombre: se toma el del distrito.
ultimo <- leer(max(convocatoria), "results_long.csv.gz",
               c("record_type", "province_code", "municipality_code", "municipality_name", "district_name"))
ultimo <- unique(ultimo[ultimo$record_type == "station", ])
sin_nombre <- ultimo[is.na(ultimo$municipality_name), ]
municipios_sin_nombre <- unique(data.frame(
  codigo = sprintf("%02d%03d", as.integer(sin_nombre$province_code), as.integer(sin_nombre$municipality_code)),
  municipio = sub(" [0-9]+$", "", sin_nombre$district_name)
))
stopifnot(!anyDuplicated(municipios_sin_nombre$codigo))
rownames(municipios_sin_nombre) <- NULL

# Candidaturas ---------------------------------------------------------------
listas <- do.call(rbind, lapply(convocatoria, function(k) {
  d <- leer(k, "results_long.csv.gz", c("party_list", "votes"))
  v <- tapply(as.numeric(d$votes), d$party_list, sum)
  data.frame(anno = k %/% 100L, candidatura = names(v), votos = as.vector(v))
}))
Encoding(listas$candidatura) <- "UTF-8"

# "SIGLAS - DENOMINACIÓN", salvo cuando las propias siglas llevan un guion.
siglas_con_guion <- c("ANDALUCISTAS - PA", "RECORTES CERO - IZQP", "RECORTES CERO - M+J - GV")
listas$siglas <- sub(" - .*", "", listas$candidatura)
for (s in siglas_con_guion) {
  listas$siglas[startsWith(listas$candidatura, paste0(s, " - "))] <- s
}
listas$denominacion <- substring(listas$candidatura, nchar(listas$siglas) + 4L)
listas$denominacion <- gsub('"', "", listas$denominacion, fixed = TRUE)

# partido: une las grafías de una misma formación y separa las siglas que
# comparten formaciones distintas. No une coaliciones ni partidos sucesores.
# Nación Andaluza es "N.A." para que no se lea como un dato ausente.
grafias <- list(
  "PP" = "P.P.", "PSOE-A" = "PSOE de A", "Cs" = "C's", "UPyD" = "UPYD",
  "PCPA" = "P.C.P.A.", "PCOE" = "P.C.O.E.", "N.A." = "NA", "PSDA" = "P.S.D.A.",
  "IR" = "I.R.", "PNdeA" = "P.N.de A.", "PCE (ML)" = "PCE-(M.L.)",
  "FE de las JONS" = "FE-JONS", "EB" = c("Eb", "ESCAÑOS EN BLANCO"),
  "PUM+J" = "MUNDO+JUSTO", "IA" = "IAN", "LOS VERDES" = "VERDES",
  "LA FALANGE" = "FE", "CONECTA" = "ConecAnd",
  "ADELANTE ANDALUCÍA" = "ADELANTE ANDALUCÍA-ANDALUCISTAS",
  "RECORTES CERO" = paste("RECORTES CERO", c("ALMERÍA", "CÓRDOBA", "GRANADA", "HUELVA", "JAÉN", "MÁLAGA", "SEVILLA"))
)
listas$partido <- listas$siglas
for (p in names(grafias)) listas$partido[listas$siglas %in% grafias[[p]]] <- p
listas$partido[listas$siglas == "PSA" & listas$anno == 1982] <- "PSA-PA"
listas$partido[listas$siglas == "ADELANTE ANDALUCÍA" & listas$anno == 2018] <- "ADELANTE ANDALUCÍA (2018)"
stopifnot(all(unlist(grafias) %in% listas$siglas))

partidos_andalucia <- listas[order(listas$anno, -listas$votos),
                             c("anno", "partido", "siglas", "denominacion", "candidatura", "votos")]
rownames(partidos_andalucia) <- NULL
for (v in c("partido", "siglas", "denominacion", "candidatura")) {
  partidos_andalucia[[v]] <- enc2utf8(partidos_andalucia[[v]])
}

save(elecciones_andalucia, file = "data/elecciones_andalucia.rda", version = 3, compress = "xz")
save(partidos_andalucia, file = "data/partidos_andalucia.rda", version = 3, compress = "xz")
save(ficheros, edicion, municipios_sin_nombre, file = "R/sysdata.rda", version = 3, compress = "xz")
