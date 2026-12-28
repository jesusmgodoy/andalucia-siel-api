# Lee el ZIP de una elección y lo deja en dos tablas:
#   registros: una fila por mesa o registro CERA, con sus cifras de participación
#   votos:     una fila por registro y candidatura de su provincia
# La tabla larga de la fuente omite los registros sin escrutinio, y la ancha pone
# un cero a las candidaturas que no se presentaban en la provincia. Por eso los
# registros salen de la ancha y los votos, de la larga.

clave_fuente <- c("record_type", "province_code", "municipality_code",
                  "district_code", "section_code", "station")

cifras <- c(
  censo = "electorate", votantes = "voters", abstenciones = "abstentions",
  votos_validos = "valid_votes", votos_blancos = "blank_votes",
  votos_nulos = "null_votes", votos_candidaturas = "party_list_votes"
)

calidades <- c(
  ok = "correcta", corrected = "corregida",
  official_confirmed = "confirmada_oficial", official_zero = "cero_oficial",
  inconsistent = "incoherente", incomplete = "incompleta"
)

leer_zip <- function(zip) {
  carpeta <- tempfile()
  on.exit(unlink(carpeta, recursive = TRUE))
  contenido <- utils::unzip(zip, list = TRUE)$Name
  tablas <- vapply(c("results_wide.csv.gz", "results_long.csv.gz"), function(nombre) {
    utils::unzip(zip, contenido[basename(contenido) == nombre], exdir = carpeta)
  }, "")
  ancha <- leer_csv(tablas[[1]], c(
    clave_fuente, "election", "province_name", "municipality_name",
    "quality_status", "quality_issues", "correction", "official_check", cifras
  ))
  larga <- leer_csv(tablas[[2]], c(clave_fuente, "party_list", "votes"))
  preparar(ancha, larga)
}

leer_csv <- function(ruta, columnas) {
  cabecera <- names(utils::read.csv(ruta, nrows = 1, check.names = FALSE, encoding = "UTF-8"))
  clases <- ifelse(cabecera %in% columnas, "character", "NULL")
  utils::read.csv(ruta, check.names = FALSE, colClasses = clases,
                  na.strings = "", encoding = "UTF-8")
}

preparar <- function(ancha, larga) {
  anno <- as.integer(ancha$election[1]) %/% 100L
  cera <- ancha$record_type == "cera"
  nota <- ancha$correction
  nota[is.na(nota)] <- ancha$official_check[is.na(nota)]
  nota[is.na(nota)] <- ancha$quality_issues[is.na(nota)]

  registros <- data.frame(
    anno = anno,
    mes = as.integer(ancha$election) %% 100L,
    codigo_provincia = codigo(ancha$province_code, 2),
    provincia = ancha$province_name,
    codigo_municipio = codigo(ancha$municipality_code, 3),
    municipio = ancha$municipality_name,
    codigo_distrito = codigo(ancha$district_code, 2),
    codigo_seccion = codigo(ancha$section_code, 3),
    codigo_mesa = ancha$station,
    entero(ancha[cifras], names(cifras)),
    calidad = unname(calidades[ancha$quality_status]),
    nota_calidad = nota
  )
  stopifnot(!anyNA(registros$calidad))

  # Como en los ficheros del Ministerio del Interior, el CERA es el municipio 999.
  registros$codigo_municipio[cera] <- "999"
  registros$municipio[cera] <- "CERA"
  registros$codigo_mesa[cera] <- NA
  falta <- is.na(registros$municipio)
  registros$municipio[falta] <- municipios_sin_nombre$municipio[match(
    paste0(registros$codigo_provincia, registros$codigo_municipio)[falta],
    municipios_sin_nombre$codigo
  )]

  partidos <- candidaturas(anno)
  votos <- data.frame(
    registro = match(pegar(larga[clave_fuente]), pegar(ancha[clave_fuente])),
    lista = match(larga$party_list, partidos$candidatura),
    votos = as.integer(larga$votes)
  )
  stopifnot(!anyNA(votos$registro), !anyNA(votos$lista))

  # Cero oficial: todas las candidaturas de la provincia tienen cero votos.
  ceros <- setdiff(which(registros$calidad == "cero_oficial"), votos$registro)
  provincia <- registros$codigo_provincia
  votos <- do.call(rbind, c(list(votos), lapply(ceros, function(i) {
    de_la_provincia <- provincia[votos$registro] == provincia[i]
    data.frame(registro = i, lista = unique(votos$lista[de_la_provincia]), votos = 0L)
  })))

  list(registros = registros, votos = votos)
}

entero <- function(columnas, nombres) {
  names(columnas) <- nombres
  as.data.frame(lapply(columnas, as.integer))
}

# Con el paquete delante, para que funcione también sin library().
candidaturas <- function(anno) {
  todas <- eleccionesandalucia::partidos_andalucia
  todas[todas$anno == anno, ]
}

codigo <- function(x, cifras) {
  ifelse(is.na(x), NA_character_, formatC(as.integer(x), width = cifras, flag = "0"))
}

pegar <- function(columnas) do.call(paste, c(unname(columnas), sep = "|"))
