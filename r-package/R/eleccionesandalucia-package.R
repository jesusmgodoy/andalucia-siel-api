#' eleccionesandalucia: resultados de las elecciones al Parlamento de Andalucía
#'
#' Cuatro funciones devuelven los resultados de una o varias elecciones a
#' distinto nivel: [and_mesas()], [and_secciones()], [and_municipios()] y
#' [and_provincias()]. Las elecciones disponibles están en
#' [elecciones_andalucia] y las candidaturas en [partidos_andalucia].
#'
#' @section Calidad de los datos:
#' La API de la Junta contiene errores. La edición de datos que usa el paquete
#' corrige los que se pueden verificar y marca el resto; nunca rellena un dato
#' desconocido. En [and_mesas()] la columna `calidad` toma estos valores:
#'
#' * `"correcta"`: las cifras cuadran entre sí.
#' * `"corregida"`: tenía un error conocido de la fuente, ya corregido.
#' * `"confirmada_oficial"`: las cifras no cuadran, pero coinciden con el
#'   resultado oficial publicado en el BOJA.
#' * `"cero_oficial"`: sin votos, y el resultado oficial tampoco los recoge.
#'   Conviene excluirla al estudiar la participación.
#' * `"incoherente"`: las cifras no cuadran y no se puede saber cuál es buena.
#' * `"incompleta"`: falta algún dato o no es válido.
#'
#' En los demás niveles, `mesas_dudosas` cuenta las mesas incoherentes o
#' incompletas que entran en cada suma.
#'
#' @section Condiciones de uso:
#' Al difundir los datos hay que citar la fuente: "Información obtenida del
#' Portal de la Junta de Andalucía". Este paquete es un proyecto independiente,
#' sin relación con la Junta de Andalucía.
#'
#' @section Opciones:
#' `eleccionesandalucia.cache`: carpeta donde se guardan los datos descargados.
#' Por defecto, la que indica [tools::R_user_dir()].
#'
#' @keywords internal
"_PACKAGE"
