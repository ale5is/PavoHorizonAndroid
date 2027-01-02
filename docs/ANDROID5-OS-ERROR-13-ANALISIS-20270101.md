# Análisis forense: `Permission denied (os error 13)` — Android 5

- **Fecha:** 2027-01-01
- **Repositorio:** `ale5is/PavoHorizonAndroid`
- **Rama:** `port/android-5-low-end`
- **HEAD inspeccionado:** `43483e528fb4d217844d69f5b02180e7a6ee5f26`
- **APK observada:** #2189, `dev.horizon.android.dev`, profile 1
- **Dispositivo:** Philips QM152E / Android 5.1 API 22
**Alcance:** análisis de fuentes y documentación; sin compilación, instalación, borrado de datos ni reinicio de TV/emulador.

## 1. Conclusión ejecutiva

El mensaje observado es `Permission denied (os error 13)`. En Linux/Android, errno 13 es `EACCES`; Rust lo clasifica como `std::io::ErrorKind::PermissionDenied`. Describe una operación que no obtuvo acceso suficiente a un objeto/recurso. No identifica la ruta ni la operación concreta.

**La causa raíz todavía no está demostrada.** Corrección importante de esta auditoría: el filtro `if level > log::Level::Info` NO descarta `ERROR` ni `WARN`; la ordenación de `log::Level` hace que conserve `ERROR`, `WARN` e `INFO`, y descarte `DEBUG`/`TRACE`. Por tanto, el logger sí podía guardar el error textual. La carencia real era que no asociaba de forma estructurada ese error a la fase, operación y ruta exactas. Además, el exportador no incluía `android-error.txt` porque solo recorría `performance/` y `crash-reports/`. El ZIP de diagnóstico se generó, pero no se pudo extraer de Reports en la TV; por tanto no se inspeccionó su `current-session.json` ni los logs internos.

No hay evidencia de `ENOSPC` (almacenamiento lleno). El último `df` observado mostró unos 783 MB libres en `/data` y 989 MB en `/cache`; es un margen limitado, pero no demuestra agotamiento. En Linux, `ENOSPC` es distinto de `EACCES` y Rust lo representa como `StorageFull`.

## 2. Hechos comprobados

1. El usuario confirmó que pulsó **Play Minecraft 26.3** antes de ver el error.
2. El resumen de diagnóstico mostró literalmente `Last Error: Permission denied (os error 13)`.
3. El paquete ejecutado es `dev.horizon.android.dev`, versionCode 3189 / APK #2189.
4. El perfil seleccionado es 1. `Config::profile_home()` resuelve ese perfil como `home/profiles/profile-1` (`android/catalog.rs:199-210`).
5. La ruta `home` procede de `AndroidApp::internal_data_path()` (`android_main.rs:217-224`), es decir, el almacenamiento privado interno de la aplicación; no es una ruta pública compartida.
6. `AndroidManifest.xml` declara `WRITE_EXTERNAL_STORAGE` con `maxSdkVersion=28`, pero Android 6.0/API 23 introdujo el modelo de permisos de almacenamiento en tiempo de ejecución. El dispositivo objetivo API 22 usa el modelo anterior de concesión durante instalación.
7. Android 4.4/API 19 ya permite a la app acceder a su propio directorio específico de almacenamiento externo sin el permiso general; el directorio privado interno de `files/` tampoco requiere conceder acceso general a almacenamiento compartido.
8. El logger local conserva `ERROR`, `WARN` e `INFO`; `if level > log::Level::Info` descarta `DEBUG` y `TRACE`, no los errores (`diagnostics.rs:142-150`). El logger global llama a `diagnostics::log_line()` para los registros aceptados (`android_main.rs:180-190`). La cola es acotada y no bloqueante, por lo que puede descartar registros si está llena (`diagnostics.rs:155-166`); el contador `dropped_log_lines` permite detectar pérdidas en heartbeats.
9. `record_error()` conserva el texto de error, fase/contexto ya existente y hora, pero no guarda por sí solo el `Error::source()`, el backtrace, el syscall, ni el path de la operación (`diagnostics.rs:272-279`).
10. `Launcher::fail()` escribe el mensaje plano a `android-error.txt`; `App::exiting()` hace lo mismo con los errores de Loading/Game (`launcher.rs:313-320`, `game.rs:21834-21845`). Antes del cambio de esta tarea, el ZIP no incluía ese archivo de la raíz de `home`.
11. La cola separada de eventos de sesión también está limitada a 128. La primera instrumentación añadió `send()` bloqueante en las rutas de fase/error del hilo de lanzamiento; la revisión detectó ese riesgo. La corrección usa `try_send()`, contabiliza `dropped_session_updates` y añade una prueba con una cola de capacidad cero para evitar que el hilo de Android espere por el escritor.

## 3. Recorrido del botón Play y puntos que pueden devolver EACCES

Con la instalación oficial ya preparada (`official_install::ready(&home)`), la ruta de Play ejecuta estas fases:

| Orden | Operación | Fuente | Evaluación |
|---|---|---|---|
| 1 | `repair_structure_transforms(engine-data.zip, .local/horizon-client/26.3)` | `android/launcher.rs:518-540`; `android_resources.rs:97-220` | Candidato real. Ahora devuelve `StructureTransformRepairError` con operación, path y source; el límite Android registra errno y fase. |
| 2 | Guarda `android-launcher.json` mediante temporal + rename | `android/launcher.rs:545-548`; `android/catalog.rs:190-220` | Candidato instrumentado: serialización, escritura temporal y rename se registran por separado. |
| 3 | Crea el directorio del perfil `home/profiles/profile-1` | `android/launcher.rs:635-647` | `create_dir_all` registra operación, path redactado, `ErrorKind` y `raw_os_error`. |
| 4 | Prepara datos de skin/wardrobe offline | `android/launcher.rs:649-663`; `android/wardrobe.rs:388-402` | Candidato condicionado a que no haya cuenta seleccionada; captura el mensaje de `prepare_game` y el perfil asociado, aunque todavía no desglosa cada archivo interno de la biblioteca. |
| 5 | Inicia grabación de rendimiento, si está activada | `android/launcher.rs:701-725`; `android/performance.rs:29-77` | Candidato condicionado a ajustes. Registra el error y el directorio `performance/`. |
| 6 | Suspende EGL y cambia el directorio de trabajo | `android/launcher.rs:744-762`; `android/game_launch.rs:51-95` | Suspensión EGL, captura del directorio previo y `set_current_dir(game_home)` registran fase y error. |
| 7 | Construye la app Loading | `game.rs:21946-21990` | Lee argumentos/settings y llama `loading_app(...)`; los fallos registran `play_load_resources` y su cadena de fuentes. |
| 8 | Preparación del juego y recursos | `game.rs:20340-20494` y `loading_app` | Incluye carga de assets, texturas, recursos de mundo y workers. Los errores se guardan en `Loading.error` o `GameHost.error`, y ahora `android-error.txt` incorpora fase, contexto, operación y cadena disponible. |

El paso 1 también se intenta en segundo plano al crear el launcher (`launcher.rs:118-135`), pero ese intento ignora el error. Al pulsar Play se vuelve a ejecutar de forma síncrona y el `?` puede hacer que aparezca el mensaje al usuario. Si el archivo de destino ya existe con tamaño mayor que 2 bytes, la función retorna sin abrir el ZIP (`android_resources.rs:98-101`). Por tanto, conocer el estado de ese archivo en la TV es especialmente útil.

### Hipótesis que no deben confundirse

- **No es correcto concluir que falta `WRITE_EXTERNAL_STORAGE`.** El `home` y el perfil se encuentran en almacenamiento privado de la app. No hay una operación de Play mostrada aquí que necesite escribir en `/sdcard`.
- **No es correcto concluir que el disco está lleno.** `EACCES` no es `ENOSPC`; los datos de espacio disponibles tampoco prueban agotamiento.
- **No es correcto atribuir el EACCES de Play al DocumentsProvider solo por el fallo posterior de “Open Reports”.** El provider es una ruta separada. La revisión sí encontró que el Java provider declaraba el método opcional API-26 `findDocumentPath()` con tipo `DocumentsContract.Path`, ausente en API 22. El parche de packaging ahora elimina ese método (la navegación SAF básica sigue usando queryRoots/queryDocument/queryChildDocuments/isChildDocument/openDocument) y añade una prueba que exige que no queden referencias a ese tipo. Esto corrige un riesgo real de carga del provider, pero no demuestra que fuera la causa del EACCES de Play.
- **No es correcto culpar al symlink de `mod_content` sin demostrar que el flujo lo ejecutó.** `Overlay::new()` crea symlinks en Unix (`mod_content.rs:1704-1720`, `1760-1763`), pero `mod_content::build()` solo es relevante si se ejecutó la preparación de contenido/mods. No hay evidencia actual de que sea el origen de este error.

## 4. Causas plausibles, priorizadas para comprobar

1. **Una operación del preflight de Play en `launcher.rs`**: reparación del archivo de transforms, guardado de configuración, creación del directorio del perfil o preparación del wardrobe. Son operaciones inmediatamente anteriores a la transferencia a Loading y algunas propagan `std::io::Error` sin contexto.
2. **`set_current_dir(game_home)`** en `game_launch.rs:54-59`. El path debería estar dentro del sandbox privado y el directorio se crea inmediatamente antes; por ello sería inesperado, pero es una llamada directa que puede devolver EACCES y actualmente no añade contexto.
3. **Una operación durante Loading/Game**. La app puede fallar después de construir Loading; el error se registra al salir (`game.rs:21834-21845`). El texto plano no distingue error de preparación de recursos, carga de contenido o error del host.
4. **Operaciones de filesystem de contenido/mods**. Incluyen la creación del overlay y symlinks. Deben comprobarse solo si el perfil contiene contenido activo y el flujo realmente ejecutó `mod_content::build()`.
5. **Permisos externos/SAF**. Menos probable para el error de Play, porque el perfil usa el almacenamiento privado. El error de Java al abrir Reports es un incidente separado que sí requiere diagnóstico específico del provider y del sistema de archivos SAF de Android TV/API 22.

Esta priorización es una guía de investigación, no una atribución de causa.

## 5. Instrumentación implementada para la siguiente reproducción

No cambiar permisos ni mover datos como primera medida. Corregir primero el diagnóstico, con estas propiedades:

1. El filtro de logging permanece correcto: conserva `ERROR`, `WARN` e `INFO`. Se añadieron aserciones para comprobar que WARN/ERROR aparecen en `diagnostic.log`.
2. Se añadió `set_phase()` y captura estructurada `record_operation_error()` / `record_operation_message()`: fase, operación, ruta redactada, cadena de fuentes, `ErrorKind` y `raw_os_error` cuando existe un `std::io::Error`.
3. Se instrumentaron las fases de Play para reparación de transforms, guardado de configuración, creación del perfil y del directorio de controles, wardrobe offline, lectura de argumentos, grabación de rendimiento, suspensión EGL, cambio/restauración del directorio de trabajo y construcción/carga inicial de Loading.
4. `repair_structure_transforms()` devuelve ahora un error tipado con `operation`, `path` y `source()` conservado. Distingue `stat`, apertura ZIP, búsqueda/lectura de entrada, parseo JSON, creación del directorio, escritura temporal y publicación por rename. `launcher.rs` captura ese error en el límite Android y conserva errno 13. Un error de `metadata()` distinto de NotFound ya no se ignora silenciosamente. La reparación de fondo usa `WARN`/fase `startup`; el intento del botón Play usa la fase `play`, evitando confundir ambos.
5. `Catalog::save()` ahora identifica serialización, escritura del temporal y rename final, sin convertir los errores de I/O antes de capturar errno.
6. El exportador ahora incluye `android-error.txt` desde el directorio privado raíz, manteniendo la lista permitida; se añadió una prueba de contenido.
7. El inicio de un nuevo intento `play_requested` limpia metadatos de error anteriores para evitar atribuir al nuevo intento una operación fallida de la sesión previa.
8. Las actualizaciones críticas de fase y error no bloquean el hilo de Android: se envían con `try_send`; las pérdidas se reflejan en `dropped_session_updates` y en el informe local.
9. Se añadió `android5-error-diagnostics.patch` y su instalador idempotente para reconstruir estos cambios sobre el checkout upstream limpio que usa GitHub Actions; el workflow ejecuta el instalador, su prueba de idempotencia, el checker estático y rustfmt de análisis antes del gate GLES2. No se usa el marcador de APK ni se activa la compilación de APK.

No se añadieron backtraces completos ni metadatos de propietario/mode del filesystem: no son necesarios para obtener el primer dato discriminante y podrían exponer rutas/detalles adicionales. Las rutas almacenadas en el ZIP se redactan.

## 6. Verificación pendiente

Las pruebas del parche cubren el hunk de `android_main.rs` tanto con el event loop directo como con el cierre condicional del probe GLES2; también verifican que no haya `send()` bloqueante para eventos de sesión y que la prueba de cola saturada esté incluida. Las pruebas unitarias Rust cubren errno 13, fase/operación/ruta redactada, WARN/ERROR y exportación de `android-error.txt`; la prueba de cola saturada está añadida al módulo Rust. **Todavía no se ejecutaron**: C: dispone de 16.13 GB libres, por debajo del mínimo operativo de 30 GB establecido en las reglas globales, así que no se inicia una compilación Rust/Gradle/APK en este equipo. Tampoco se reinstaló ni se reprodujo el fallo en la TV. La verificación pendiente debe hacerse en CI GitHub sobre el commit publicado y luego con una única reproducción controlada en el dispositivo.

## 7. Datos que faltan para cerrar la causa raíz

- `current-session.json` del ZIP exportado, especialmente `phase`, `context`, `last_handled_error`, `error_ms` y `source_commit`.
- `diagnostic.log` y `previous-diagnostic.log` sin filtrar errores.
- `previous-error.txt` / `android-error.txt` completos, y cualquier stack/error source asociado.
- Resultado de `stat`/permisos de `engine-data.zip`, `android-launcher.json`, `profiles/profile-1`, `wardrobe/` y `.local/horizon-client/26.3` en el almacenamiento privado de la TV.
- Confirmar si había una cuenta seleccionada, si `record_performance` estaba activado y si el perfil tenía mods/overlays activos.
- En una reproducción futura, logcat desde antes de pulsar Play hasta el fallo, sin limpiar los logs previos.

## 8. Documentación externa

- Rust `std::io::ErrorKind::PermissionDenied`: https://doc.rust-lang.org/std/io/enum.ErrorKind.html — la operación carece de privilegios necesarios.
- Linux man-pages `errno`: https://www.kernel.org/doc/man-pages/ — `EACCES` es errno 13; `ENOSPC` es un código distinto.
- Android Open Source Project, Storage: https://source.android.com/docs/core/storage — permisos de almacenamiento externo, directorios específicos de la app y el modelo de permisos en tiempo de ejecución desde Android 6.0/API 23.
- Android Developers, Storage Access Framework / Document providers: https://developer.android.com/guide/topics/providers/document-provider — SAF está disponible desde API 19; selección de directorios desde API 21.

## 9. Estado y siguiente acción

Repositorio inspeccionado en `43483e528fb4d217844d69f5b02180e7a6ee5f26`. La implementación se conserva como parche idempotente y se aplica al checkout upstream generado por GitHub Actions; el árbol vendorizado fijado permanece intacto para que la comprobación de identidad upstream siga siendo válida. No se compiló APK, no se instaló nada y no se tocó la TV ni el emulador. La causa raíz permanece abierta hasta que el workflow valide el parche y podamos recuperar el ZIP o reproducir una vez el fallo con esta instrumentación.
