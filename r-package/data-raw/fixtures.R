# Recorta de una edición de datos unos pocos municipios para los tests.
# Uso: Rscript data-raw/fixtures.R ../data-release-2026-12-21/release
carpeta <- normalizePath(commandArgs(TRUE)[1])
destino <- normalizePath("tests/testthat/fixtures")
recortes <- list(
  # Sección de Écija con más votantes que censo, y CERA sin datos
  "198205" = c("41|39|1|4", "41||"),
  # Cero oficial en Granada e incompleta en Archidona (Málaga)
  "198606" = c("18|", "29|17|"),
  # Municipio sin nombre en la fuente (Cuevas Bajas), y "P.P." (Málaga) frente a "PP" (Córdoba)
  "200803" = c("29|47|", "29||", "14|1|", "14||")
)
for (k in names(recortes)) {
  tmp <- tempfile(); dir.create(tmp)
  utils::unzip(file.path(carpeta, sprintf("andalusia-parliament-%s.zip", k)), exdir = tmp)
  sub <- file.path(tmp, "elections", paste0("5-", k))
  for (f in c("results_wide.csv.gz", "results_long.csv.gz")) {
    d <- utils::read.csv(file.path(sub, f), check.names = FALSE, colClasses = "character", encoding = "UTF-8")
    clave <- paste(d$province_code, d$municipality_code, d$district_code, d$section_code, sep = "|")
    d <- d[Reduce(`|`, lapply(recortes[[k]], function(r) startsWith(paste0(clave, "|"), r))), ]
    if (k == "198606") {
      # De Granada, solo los municipios con mesas de cero oficial
      if (f == "results_wide.csv.gz") {
        granada <- unique(d$municipality_code[d$quality_status == "official_zero"])
        granada <- granada[1]
      }
      d <- d[d$province_code == "29" | d$municipality_code == granada, ]
    }
    con <- gzfile(file.path(sub, f), "w", encoding = "UTF-8")
    utils::write.csv(d, con, row.names = FALSE, na = "", quote = TRUE)
    close(con)
    cat(k, f, nrow(d), "\n")
  }
  unlink(file.path(destino, paste0(k, ".zip")))
  old <- setwd(tmp)
  utils::zip(file.path(destino, paste0(k, ".zip")),
             file.path("elections", paste0("5-", k), c("results_wide.csv.gz", "results_long.csv.gz")), flags = "-qX")
  setwd(old)
}
