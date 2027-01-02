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

## 12. Guardado automático de diagnósticos en Downloads (2027-01-02)

Se incorpora un espejo continuo de los registros propios de PavoHorizon hacia la carpeta pública `Download/HorizonAndroid` en Android 5.1/API 22. La app conserva su copia privada como fuente primaria y, una vez disponible el contexto JNI de la actividad, activa el espejo desde un hilo de preparación separado; el envío del evento al escritor no bloquea el hilo de UI ni se pierde por una colisión momentánea de `try_lock`.

- `diagnostic.log`: registros `INFO`, `WARN` y `ERROR` de la app, incluidos los errores gestionados y las fases/operaciones que añada la instrumentación de Play. Se conserva un máximo aproximado de 4 MiB más un archivo rotado `diagnostic-previous.log`.
- `current-session.json`: fase, contexto, métricas y último error estructurado de la sesión.
- `android-error.txt`: se copia cuando existe y el escritor procesa una actualización de sesión.
- `previous-diagnostic.log` y `previous-session.json`: copia de los archivos privados de la sesión anterior cuando se activa el espejo.
- Los registros se escriben también en el almacenamiento privado; un fallo al crear o escribir el espejo no debe detener el juego ni borrar la copia privada. Las líneas ERROR fuerzan `sync_data()` en ambos destinos.

El directorio público se resuelve mediante `Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS)`, no con una ruta `/sdcard` codificada. Android 5/API 22 concede el permiso `WRITE_EXTERNAL_STORAGE` declarado en el manifiesto al instalar la app. Esta ruta directa se limita deliberadamente a API 22: en versiones posteriores, el modelo de almacenamiento/permiso es distinto y se conserva el registro privado hasta implementar el espejo mediante MediaStore/SAF.

La prueba del patcher, su idempotencia y la integración real en el árbol generado pasan: se reprodujeron en un clon limpio fijado al commit upstream las 63 invocaciones de patchers previas al diagnóstico, luego el parche de diagnóstico, el overlay FPS/CPU/RAM y el espejo Downloads. También pasan los round-trips de aplicación directa, el checker de diagnóstico y el test de Descargas. El audit de source-map cierra con PASS. **Pendiente:** ejecutar el workflow de GitHub sobre el commit publicado, compilar el APK API-22 y comprobar en el dispositivo que los archivos aparecen y se actualizan en Downloads. No se ha instalado ni probado todavía una APK con este cambio; tampoco se recopila el logcat global de Android, solo los registros y metadatos propios de PavoHorizon.

## 8. Documentación externa

- Rust `std::io::ErrorKind::PermissionDenied`: https://doc.rust-lang.org/std/io/enum.ErrorKind.html — la operación carece de privilegios necesarios.
- Linux man-pages `errno`: https://www.kernel.org/doc/man-pages/ — `EACCES` es errno 13; `ENOSPC` es un código distinto.
- Android Open Source Project, Storage: https://source.android.com/docs/core/storage — permisos de almacenamiento externo, directorios específicos de la app y el modelo de permisos en tiempo de ejecución desde Android 6.0/API 23.
- Android Developers, Storage Access Framework / Document providers: https://developer.android.com/guide/topics/providers/document-provider — SAF está disponible desde API 19; selección de directorios desde API 21.

## 9. Estado y siguiente acción

Repositorio inspeccionado en `43483e528fb4d217844d69f5b02180e7a6ee5f26`. La implementación se conserva como parche idempotente y se aplica al checkout upstream generado por GitHub Actions; el árbol vendorizado fijado permanece intacto para que la comprobación de identidad upstream siga siendo válida. No se compiló APK, no se instaló nada y no se tocó la TV ni el emulador. La causa raíz permanece abierta hasta que el workflow valide el parche y podamos recuperar el ZIP o reproducir una vez el fallo con esta instrumentación.


## 10. Addendum forense — 2027-01-02

### 10.1. Última base de compilación confirmada

- GitHub Actions run **#2189**, ID `53142514177`, terminó con **success** sobre el commit `540871b22f33c42814bb0abf9b6a46bac7cb14cf`.
- El job Android 5 API-22 source integration and optional ARMv7/x86 library builds terminó correctamente. Su log confirma `BUILD_ARMV7_APK=true`, `minSdk=22`, GLES 2.0 y ABI ARMv7; se publicó el artefacto `pavohorizon-android5-api22-gles2-540871b22f33c42814bb0abf9b6a46bac7cb14cf` (32.665.968 bytes).
- Digest del ZIP de Actions: `sha256:3b5e2cac7828637053f2cf1cf9a097fae630883c6e89b85dbbc53753cbfad7dc`. El artefacto seguía disponible al inspeccionar el repositorio el 2027-01-02.
- Esta evidencia confirma una compilación APK ARMv7/API-22/GLES2 satisfactoria en esa revisión. No demuestra que el error EACCES se hubiera resuelto ni que el APK entrara a un mundo.

### 10.2. Estado actual y separación de fallos

- HEAD de `port/android-5-low-end`: `1712fcf22a02fa867f8bc336b87602daa6bcecee`.
- Workflow #2230, ID `53246871477`, sobre ese HEAD, terminó **failure**. El job host de auditoría terminó **success**; el job Android falló en el paso `Apply and test nonblocking Android 5 Play diagnostics`, antes del overlay de métricas y antes de cualquier compilación ARMv7/Gradle/APK.
- El log de ese paso informa que los hunks de `catalog.rs`, `game_launch.rs` y `android_resources.rs` se aplicaron directamente; el hunk de `diagnostics.rs` falla en la línea 19. Git también informa `repository lacks the necessary blob to perform 3-way merge` para otros archivos y el proceso termina en `git apply --3way --check`.
- El índice del parche para `diagnostics.rs` declara como base `2eb28402f`. La API Git del commit upstream fijado confirma que el blob completo de `crates/horizon-client/src/android/diagnostics.rs` es `2eb28402fc823bf4fa79ca171eeaca033310aa25`: la base declarada por ese hunk coincide con el blob upstream fijado.
- Esto delimita un fallo de integración del parche. No demuestra que la compilación que funcionó en #2189 haya dejado de funcionar, y tampoco aporta evidencia nueva sobre el errno 13 de la TV. Aún no está demostrado por qué el contenido de trabajo de `diagnostics.rs` no acepta el hunk directo ni qué objeto concreto falta en cada uno de los otros hunks; no atribuirlo sin reproducir la secuencia exacta.


- Comparación adicional de texto: el bloque antiguo del primer hunk de `diagnostics.rs` coincide byte por byte con el contenido del archivo upstream obtenido desde el commit fijado. Por tanto, el fallo de línea 19 no se explica por un contexto mal escrito en el parche ni por una diferencia del archivo upstream publicado; el archivo presente en el checkout generado al ejecutar el paso no es idéntico a ese upstream en esa zona. Falta identificar qué paso previo lo modifica o qué estado real recibe el instalador.

### 10.3. Qué hace y qué no hace el parche de diagnóstico

- El parche no concede permisos, no cambia el sandbox y no intenta corregir EACCES por ensayo y error.
- Su objetivo es asociar el error propagado con fase, nombre de operación, ruta redactada, `ErrorKind`, `raw_os_error()` y cadena de causas; también exporta `android-error.txt` desde el directorio privado raíz.
- La captura solo será concluyente para operaciones que estén instrumentadas y cuyo error se propague por esos límites. Un mensaje plano `Permission denied (os error 13)` sin esos campos no permite identificar la operación.
- La instrumentación debe conservar las colas no bloqueantes del hilo Android. No sustituir `try_send` por envíos bloqueantes.

### 10.4. Plan de corrección acotado

1. Reproducir en CI, sobre el checkout Horizon 0.7.8 exacto, el estado de los siete archivos del parche inmediatamente antes del paso de diagnóstico. Registrar hashes de blobs y diferencias respecto al upstream; no tocar renderer, recursos ni el pipeline de APK.
2. Corregir el instalador para que integre los cambios de diagnóstico de forma determinista y falle cerrado si un archivo no coincide con el estado esperado. No usar `--reject`, éxito parcial ni `continue-on-error`.
3. Ejecutar las pruebas del parche sobre esa secuencia real de overlays, no solo sobre un repositorio artificial de un archivo. Después comprobar rustfmt y compilación con la misma configuración ARMv7/API-22 que #2189.
4. Solo cuando la instrumentación esté integrada y el APK esté validado, obtener un informe nuevo de una reproducción controlada autorizada. Conservar primero los datos de diagnóstico existentes; no limpiar datos de la app, mundos ni emuladores.
5. Decidir el arreglo de permisos únicamente con la pareja `operation + path` y el `raw_os_error=13` de la operación que realmente falla. Si aparece otra causa (por ejemplo `ENOSPC`, `ENOENT` o error SAF/Java), tratarla por separado.

**Estado al cerrar este addendum:** compilación base histórica confirmada; causa raíz del EACCES aún abierta; parche de diagnóstico aún no integrado; ninguna nueva compilación ni prueba en TV/emulador realizada durante esta revisión.


## 11. Investigación de casos similares y segundo síntoma: exportación/entrega del registro — 2027-01-02

### 11.1. Casos públicos comparables

1. **SELinux Android bloquea `link(2)` aunque el archivo esté dentro del directorio privado de la app.** En la discusión de mise #14782, un usuario Android real observó `Permission denied (os error 13)` al publicar un archivo temporal mediante `std::fs::hard_link()`. El análisis de la discusión identifica una denegación SELinux sobre `link()` en el directorio de datos de la aplicación y propone crear/publicar el archivo sin hard link. La discusión informa que el cambio fue aceptado por el mantenedor. Fuente: https://github.com/jdx/mise/discussions/14782 (20-oct-2026). Es un caso muy relevante por compartir Rust, Android, almacenamiento privado y errno 13; no prueba que nuestro flujo Play use esa syscall.
2. **La política de hard links cambia entre versiones Android.** Un caso de Android 5.0.2 frente a Android M documentó que `link()` funcionaba en 5.0.2 y pasaba a devolver EACCES en M, acompañado por AVC `denied { link }`. Fuente: https://stackoverflow.com/questions/32365690/is-android-m-not-allowing-hard-links/32424087. Esto impide extrapolar el comportamiento de un Android moderno a API 22 sin comprobar el kernel/SELinux real del Philips.
3. **Rust `std::fs` puede fallar en almacenamiento USB/removible aunque la app tenga permisos de almacenamiento.** El caso del foro Rust reporta `create_dir` con errno 13 en algunos OEM, mientras el almacenamiento interno sí funciona; la respuesta apunta a las APIs de acceso mediado/SAF para almacenamiento fuera del sandbox. Fuente: https://users.rust-lang.org/t/permission-denied-on-android-kind-permissiondenied-message-permission-denied/99828. Es comparable solo si la ruta afectada está en USB/SD/shared storage; nuestro home de Play está bajo `getFilesDir()`, por lo que no es la hipótesis principal.
4. **EACCES puede ser de red y no de archivos.** En `messense/if-addrs#21`, Android registró AVC `denied { bind }` sobre `netlink_route_socket`, que provocaba `PermissionDenied` desde Rust al consultar interfaces. Fuente: https://github.com/messense/if-addrs/issues/21. No parece el primer candidato del preflight de Play, pero demuestra que errno 13 aislado no identifica un problema de filesystem.
5. **Compartir un archivo por SAF/FileProvider es un permiso URI distinto del permiso POSIX.** Android exige entregar un `content://` URI y conceder acceso temporal de lectura en el Intent; usar una ruta `file://` o no transferir la concesión puede producir `SecurityException: Permission Denial` en la app receptora. Fuentes oficiales: https://developer.android.com/training/secure-file-sharing/share-file y https://developer.android.com/reference/androidx/core/content/FileProvider. Ese fallo Java/URI no debe etiquetarse automáticamente como el mismo EACCES Rust.

### 11.2. Contraste con el código fijado de Horizon 0.7.8

- El recorrido Android de Play inspeccionado contiene creación de directorios, escritura de temporales, `rename`, `set_current_dir`, lectura de argumentos y preparación de wardrobe. En los archivos Android específicos del recorrido no aparece una llamada a `hard_link()`.
- Hay una excepción relevante fuera de Play: `crates/horizon-client/src/android/document_store.rs::rename_new()` contiene una rama `cfg(target_os = "android")` que evita expresamente `fs::hard_link` por la política SELinux y usa `renameat2(RENAME_NOREPLACE)`; la rama hard-link está limitada a plataformas no Android. Esto muestra que Horizon ya reconoce esa incompatibilidad en operaciones del proveedor documental, pero no atribuye el fallo de Play.
- `crates/horizon-client-render/src/packs.rs` usa hard link solo en la rama `cfg(not(unix))`; Android es Unix y usa la ruta de symlink. `crates/horizon-world/src/region.rs` sí publica regiones con hard link, pero esa operación corresponde al guardado de mundo, no al preflight anterior a entrar al juego. No tocarla sin evidencia de que el error aparece al guardar.
- El exportador de diagnósticos escribe el ZIP en `home/performance/`: `create_dir_all`, `File::create` del temporal, lectura de logs/metadata, escritura ZIP y `rename` final. No usa hard links. Actualmente devuelve un texto de error plano; si falla al exportar, no identifica cuál de esas operaciones devolvió EACCES.
- El `HorizonDocumentsProvider` abre archivos usando `getContext().getFilesDir()` y el descriptor nativo. La navegación SAF es un segundo camino separado del exportador. En la versión fuente fijada todavía existe una declaración de `findDocumentPath()` que referencia `DocumentsContract.Path` (API 26); el patcher Android 5 la elimina para API 22. No asumir que este método explica el errno 13 sin el stack Java exacto.

### 11.3. Consecuencias para el diagnóstico

- **Permiso de almacenamiento general:** baja prioridad para Play en API 22. Android 5.1 es API 22; el modelo de permisos peligrosos en tiempo de ejecución comienza en API 23. Además, el home está en el almacenamiento privado de la app. Fuentes: https://developer.android.com/guide/topics/permissions/requesting y https://developer.android.com/training/data-storage/app-specific.
- **Hard link/SELinux:** patrón real y documentado en Android, pero no se encontró una llamada hard-link dentro del preflight Android de Play. Mantenerlo como hipótesis condicionada a la ruta real o a una operación posterior de mundo/mods, no como arreglo especulativo.
- **Exportación del ZIP:** si el errno 13 ocurre al pulsar Export/Send, el objetivo inmediato cambia: registrar por separado la operación de creación de ZIP, lectura de cada archivo, publicación final y apertura SAF. El error del exportador no debe reemplazar ni sobrescribir el último error de Play.
- **Entrega SAF:** si el ZIP se crea pero falla al abrir/copiar/compartirlo, registrar el URI, autoridad, operación del provider y excepción Java; no intentar solucionar esto concediendo `WRITE_EXTERNAL_STORAGE` a ciegas.
- **Red:** investigar solo si el stack apunta a sockets/netlink; no agregar permisos de red ni cambiar el descubrimiento LAN por el mero texto EACCES.

### 11.4. Observación nueva comunicada por el usuario

El usuario confirmó que observa el error 13 en ambos caminos: al pulsar Play Minecraft y al exportar/enviar el registro. Esto confirma dos síntomas, no que compartan una causa raíz. El ZIP/SAF sigue siendo un camino distinto del preflight de Play; por eso se incorpora un espejo automático a Downloads para no depender de exportar o compartir el ZIP para recuperar los registros.

**Próxima evidencia discriminante:** recuperar `diagnostic.log`, `current-session.json` y los informes previos directamente desde Downloads. Para Play, usar `phase + operation + path + raw_os_error`; para exportación/SAF, conservar además la excepción Java y la operación del provider si vuelve a fallar.

**Estado:** casos similares investigados y contrastados con el código fijado; causa raíz del EACCES de Play y del fallo de entrega del registro siguen abiertas; no se cambió el runtime ni se hizo build/dispositivo en esta investigación.
