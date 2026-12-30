# Informe forense APK Android 5 — CI #2179

**Fecha:** 2026-12-30
**Repositorio:** `ale5is/PavoHorizonAndroid`
**Rama:** `port/android-5-low-end`
**Commit probado:** `99b706a780ed50ca02e906a13ed14d2fc7656ff2`
**Horizon upstream:** `68a2c4dd1b9a9e511ad3758a79ab772b6f9e5b29`
**Workflow:** [Android 5 API-22 diagnostic — run #2179](https://github.com/ale5is/PavoHorizonAndroid/actions/runs/52657226351)

## 1. Alcance y conclusión

Se inspeccionó el resultado de CI #2179 y se descargó/analizó el artefacto publicado. No se abrió, reinició, instaló ni utilizó ningún emulador durante esta investigación. Tampoco se compiló localmente.

**Conclusión:** existe una APK real de release para ARMv7/API 22/GLES 2.0, compilada desde el commit indicado y con firma Android v1+v2 válida. El código de traspaso de un único Runtime EGL `Launcher → Loading → Game` está presente en la cadena activa y sus verificadores estáticos pasaron. Sin embargo, `BUILD-INFO.txt` marca expresamente `device_tested=false` y `world_entry_tested=false`: no hay evidencia de instalación, arranque real, entrada a un mundo ni renderizado en el televisor. El consumidor Frame v1 y el grafo GLES2 siguen parciales; las entradas no soportadas deben continuar fallando de forma segura.

La APK no es autónoma con respecto a los recursos originales de Minecraft: solo incluye las tablas generadas del motor. Los assets originales se descargan desde las fuentes oficiales durante la preparación del juego.

## 2. Resultado verificable de GitHub Actions

| Elemento | Resultado |
|---|---|
| Run | `52657226351` / #2179 |
| Estado general | `completed / success` |
| Host audit | 29/29 pasos correctos |
| Integración Android | 107 pasos: 94 `success`, 13 `skipped`, 0 `failure` |
| Live GLES2 integration gate | `PASS: static live-renderer integration gate` |
| Nota del propio gate | requiere todavía validación de gameplay real Android 5.1/Mali-450 |
| APK ARMv7 | construida y publicada |
| APK x86 / smoke CI | no solicitados; omitidos |
| Instalación y entrada a mundo | no realizadas |

Los 13 pasos omitidos son rutas opcionales: build de biblioteca independiente (la compilación nativa sí se ejecuta dentro de `android_build.py` al crear la APK), builds x86, APK x86, smoke x86, publicación independiente de la medición HUD y cargas auxiliares. No se debe interpretar el paso omitido de biblioteca independiente como que la APK carezca de biblioteca nativa: la APK contiene `libhorizon_android.so` y el log confirma su compilación Rust release.

El gate estático pasó; eso comprueba las condiciones de integración del código generado, no la ejecución de EGL/GLES en el televisor. El workflow no ejecutó un emulador ARMv7 ni un dispositivo físico.

## 3. Artefacto y hashes

- Artifact ID: `18204255419`
- Nombre: `pavohorizon-android5-api22-gles2-99b706a780ed50ca02e906a13ed14d2fc7656ff2`
- Tamaño ZIP: `32,648,522` bytes
- SHA-256 ZIP: `94242269de6d4293c58092815fbe56c0dac7b2a8560254445ed472c4d3dad993`
- Retención GitHub: hasta `2027-01-13 02:15:55 UTC`

Contenido del ZIP:

| Archivo | Tamaño | SHA-256 |
|---|---:|---|
| `PavoHorizon-0.7.8-Android5-API22-armeabi-v7a.apk` | 32,704,835 B | `510bb2d0e81199b281d615db28bca0c21ede4edd73ae082fb93d6d03f407f16c` |
| `BUILD-INFO.txt` | 339 B | `0afeb703bb27960361c86126e78bff8dabfc4e58ed79d6b2df14cd3059b33773` |
| `SHA256SUMS.txt` | 115 B | `02870ccd802349f2afffc41c4d7235bd219cb4aaaede0036d3f968f4fb66e926` |
| `armeabi-v7a-badging.txt` | 1,492 B | `7b6ab71f57d74b148093d447bbf528464302be598f60c5cc9f24c67c50a47537` |
| `ANDROID5-HUD-ATLAS-MEASUREMENT.txt` | 7,783 B | `1c072b6dd9822f66e601c290f0308bc97c97d702bd81805670e875336e1c8def` |

## 4. APK metadata y firma

- Package: `dev.horizon.android.dev`
- Label: `PavoHorizon`
- Version code: `3179`
- Version name: `0.7.8-dev.pavo-2179.99b706a780ed`
- `minSdkVersion=22`, `targetSdkVersion=35`, `compileSdkVersion=35`
- Native ABI: solo `armeabi-v7a`
- GLES requerido: `0x20000` (OpenGL ES 2.0)
- Orientación: landscape
- `android.hardware.touchscreen`: opcional
- `android.software.leanback`: opcional; el manifiesto declara `LEANBACK_LAUNCHER` y banner de TV
- `android.hardware.vulkan.level`: opcional; Vulkan no es requisito
- `debuggable=false`
- Auditoría pública de contenido: `passed=true`, 48 entradas, 176,373,886 bytes sin comprimir, `findings=[]`

`apksigner verify --verbose` confirmó firma v1 (JAR) y v2. Esto es importante para Android 5: la firma v1 está presente. No hay firmas v3/v3.1/v4, lo cual no impide la compatibilidad API 22.

### Bloqueo de actualización: certificado distinto en cada run

El workflow genera un `debug.keystore` nuevo en el runner temporal (`keytool -genkeypair`, alias `androiddebugkey`). Se comparó la firma de esta APK con el artefacto anterior #2161:

| APK | SHA-256 del certificado |
|---|---|
| #2161 | `49:80:43:F8:61:6C:DF:2D:C6:85:53:F1:B7:59:6E:B2:04:D0:52:16:3D:9B:BB:83:3D:2D:EF:89:B9:07:63:9E` |
| #2179 | `6A:4D:1F:F2:99:52:E1:12:C2:D0:EE:67:16:0B:5A:7C:B2:8B:42:1C:3C:7F:D2:7A:60:C4:6E:63:CD:5E:9F:9E` |

Son certificados distintos. Android rechazará una actualización `install -r` de una instalación firmada con el certificado anterior (`INSTALL_FAILED_UPDATE_INCOMPATIBLE`). **No desinstalar una instalación que tenga mundos/datos para poder actualizarla.** Antes de instalar en una instancia con datos, hay que establecer una clave persistente privada (por ejemplo, secreto de Actions) y usarla en las siguientes builds; alternativamente, probar solo en un AVD limpio y aislado. El certificado público extraído de una APK no permite reconstruir la clave privada anterior.

Advertencias no bloqueantes observadas: Gradle avisa de APIs/deprecaciones que serán incompatibles con Gradle 9; AGP avisa que `android:extractNativeLibs` no debería declararse en el manifiesto fuente; `apksigner` avisa que `META-INF/com/android/build/gradle/app-metadata.properties` y `META-INF/version-control-info.textproto` no están protegidos por la firma. Deben limpiarse en una revisión de packaging, pero no hicieron fallar la verificación v1/v2 ni la auditoría de APK.

## 5. Biblioteca nativa ARMv7

La ejecución usó:

```text
cargo build -p horizon-android --target armv7-linux-androideabi \
  --profile release --no-default-features --features audio,android5-low-memory
```

Entorno CI observado: Rust 1.95.0, Android NDK `27.2.12479018`, Android Build Tools `35.0.0`, Java 17.0.21, Gradle 8.14, Android API 22, `CARGO_BUILD_JOBS=2`. El build Rust release tardó 11 min 11 s y terminó sin errores; `horizon-android` emitió 28 warnings. Después se ejecutó `llvm-strip` y Gradle `assembleRelease` terminó con `BUILD SUCCESSFUL`.

Inspección binaria directa de la APK:

| Archivo | Tamaño sin comprimir | SHA-256 |
|---|---:|---|
| `lib/armeabi-v7a/libhorizon_android.so` | 39,855,100 B | `262338b0dcdbde3e1ad274e71c001f5291351ac4d0f061af39405f52d6e85878` |
| `lib/armeabi-v7a/libc++_shared.so` | 1,301,936 B | `4df8b2e81690dd1393a94f65c18b41e5b91494b10b21415823a94ab6bb81018a` |

`libhorizon_android.so` es ELF32 little-endian ARM, EABI5, soft-float ABI, ARMv7; sus atributos anuncian Thumb-2, VFPv3 y Advanced SIMD/NEONv1. `DT_NEEDED` incluye `libc++_shared.so`, `libEGL.so`, `libGLESv2.so`, `libandroid.so`, `liblog.so`, `libdl.so`, `libm.so` y `libc.so`. La APK no incluye bibliotecas ARM64 ni requiere Vulkan.

La presencia de NEON en los atributos ELF debe contrastarse con `Features`/`cpuinfo` del equipo real antes de asumir compatibilidad universal con cualquier ARMv7 antiguo. El board MT5593 de referencia usa Cortex-A17, que sí dispone de NEON; aun así, se debe leer el dispositivo y no inferirlo solo del nombre comercial.

## 6. Recursos: qué incluye y qué no

La APK incluye `assets/engine-data.zip`:

- Tamaño comprimido: `9,121,609` bytes
- SHA-256: `d86a2055bb13ac1e0f25d9dd9dd17c39839d354c9ebfa9f2e0abff4880d61b53`
- 33 archivos internos
- 126,067,685 bytes expandidos
- Contiene tablas/configuración generadas del motor: registries, datos de mundo, entidades y definiciones internas.
- No contiene texturas PNG/JPG/WebP, audio OGG/WAV/MP3 ni fuentes TTF/OTF del juego.

El auditor de release lo confirma literalmente: `payload_mode=generated-tables-and-official-downloads`, `bundled_game_resources` solo contiene `assets/engine-data.zip (generated tables)` y `distribution_clearance=Technical payload audit; no legal certification.`

Por tanto, no prometer instalación autónoma ni redistribución de assets originales. El primer uso necesita descargar los recursos oficiales y conservarlos en el almacenamiento persistente de la app. La descarga parcial histórica de Minecraft 26.3 en el emulador anterior se detuvo por DNS del invitado; no se ha probado aún la descarga desde esta APK ni desde el televisor. Las actualizaciones futuras deben preservar datos y caché para no repetir cientos de MiB de descarga.

## 7. Atlas HUD y memoria

La medición adjunta se hizo con el atlas vanilla 26.3 fijado:

- 4,457 imágenes GUI.
- 65,372,080 bytes (62 MiB) RGBA pre-fit.
- 53,244,284 bytes (50 MiB) RGBA post-fit.
- Atlas compartido final: 4096×4096 RGBA = 67,108,864 bytes (64 MiB) de CPU.

El coste GPU de la textura, copias temporales y coexistencia con atlas del mundo no está medido en el dispositivo. En una TV con aproximadamente 1 GiB de RAM disponible para el sistema completo, este atlas es un elemento de presupuesto prioritario. No bajar resolución ni distancia de chunks para esconder el coste; medir PSS/RSS, memoria gráfica si el driver la expone, picos de carga y comportamiento térmico. La medición de CI es estática/host, no memoria real de Mali.

## 8. Estado real del renderer y HUD/log

La cadena activa contiene `renderer-native-game-backend.py`, `renderer-loading-gles2.py`, `renderer-gles2-game-backend.py` y, más adelante, `renderer-loading-game-handoff.py` (workflow step 671). Este último reemplaza el guard intermedio insertado por `renderer-loading-gles2.py`: preflight de assets sobre el Runtime de Loading antes de consumir estado, retención del Runtime hasta que `start_game` devuelve Game, transferencia única a `Game.native_backend` y preservación del owner WGPU de escritorio. Los checks de handoff, guard, hilo de eventos y backend pasaron en CI. No confundir el mensaje intermedio `world handoff remains fail-closed` de `renderer-loading-gles2.py` con el estado final del árbol generado: el patcher posterior instala el traspaso.

La integración de Frame v1 sigue parcial. El mapa de migración tiene 13 dependencias: 2 resueltas y 11 todavía parciales/bloqueadas/optativas. La parte conectada ya cubre terreno/LOD, cielo y panorama, End sky/flash, sol/luna/estrellas, clima/nubes/rayos, borde del mundo, outlines/debug, subconjuntos de entidades/bloques, algunas partículas/mano, quads de pantalla y HUD. Esto es una lista de pases existentes, no paridad completa.

Hay una limitación estructural concreta: el mapa de fuentes no encuentra un consumidor transaccional completo `pavo_gles2_submit_frame_v1`; el bridge tiene validación y primitivas de dibujo separadas/prefix, no una única entrega completa de los 71 campos y todos sus pases. También marca como ausentes los owners completos `gles2_world_renderer`, `gles2_entity_renderer`, `gles2_effect_renderer` y `gles2_resource_cache`. El código mantiene rechazos antes del clear para no dibujar frames parcialmente incompatibles.

Los 11 estados no cerrados son:

1. Consumidor completo de los 71 campos Frame v1 y paridad del grafo de pases; las familias no implementadas se rechazan antes del clear.
2. Materiales completos de entidades/mano, sombras de shader packs, OIT/HDR, reflexión opcional de agua, postprocesado y menu blur.
3. Dependencia de propietario EGL/Game: el movimiento del Runtime está instalado y validado estáticamente, pero el ciclo de vida completo y la aceptación de todos los consumidores Game siguen parciales.
4. Integración total de streaming/LOD con todos los consumidores Game y ciclo de vida de recursos.
5. Recuperación completa de atlas GUI/mundo, glint, portal, texturas de bloques/entidades y reemplazo de resource packs.
6. Cierre del grafo de dependencias Android y verificación en hardware.
7. Input: el código enruta touch, teclado, gamepad y HUD; quedan por probar en vivo el mando/remote D-pad, reconexión, multi-touch, key-up/down, IME y pérdida de foco.
8. Audio: OpenSL ES compila y las pruebas host del mixer/ring/callback pasan; salida física, pausa/reanudación, pérdida de dispositivo, latencia y memoria no están verificadas.
9. Narrator está explícitamente deshabilitado para el perfil vanilla Android 5; no es requisito de primera jugabilidad.
10. Simple Voice Chat sigue bloqueado por procedencia/licencia no demostrada (los README citan LICENSE ausentes) y no es requisito vanilla.
11. Shader packs/OIT continúan fuera del perfil GLES2 soportado y deben rechazarse sin mutar estado.

El overlay de FPS, CPU, RAM, uptime y backend, el control táctil para mostrar/ocultar y los heartbeats de diagnóstico cada cinco segundos están incluidos en el código generado y sus contratos estáticos pasaron. El launcher ya tiene exportación de informes. Pero no hay prueba de que el overlay aparezca durante una partida: `world_entry_tested=false` y no se ha ejecutado el renderer Game en hardware.

## 9. Identificación del televisor Philips QM152E

La evidencia pública apunta a que QM152E es un **televisor Android**, no un teléfono:

- Un registro Geekbench de `PHILIPS QM152E` informa Android 5.1.1, procesador ARM `MT5861`, dos cores, placa `philips_MT5593FHT_EU` y 1.06 GB de memoria: https://browser.geekbench.com/v3/cpu/compare/8441377?baseline=8441377
- El manual de servicio Philips del chasis QM15.2E LA (TP Vision, 2015-09-30) describe el SoC MT5593F/H/U+, dual CA17 (+2 CA7 según variante), GPU Mali-450 MP4 (T624 MP3 en la variante U+), soporte OpenGL ES 1.1/2.0 y eMMC de 8 GB. También enumera paneles FHD y UHD, así que la resolución exacta depende del submodelo: https://www.commentreparer.com/doc/53651/philips-chassis-qm15-2ela-312278519886-pdf.pdf#page=55

El board `MT5593FHT_EU` del registro encaja con la familia F/H y hace probable Mali-450 MP4; el manual contempla variantes distintas. La confirmación final debe venir del propio televisor: `ro.product.model`, `ro.hardware`, `/proc/cpuinfo`, `GL_VENDOR`, `GL_RENDERER`, `GL_VERSION`, extensiones EGL/GLES, `GL_MAX_TEXTURE_SIZE`, límites de framebuffer y resolución real. No asumir T624/Mali-450 ni una resolución concreta solo por el nombre QM152E.

El manifiesto de la APK es compatible con Android TV a nivel de descubrimiento: landscape, Leanback launcher y banner, con touchscreen opcional. Eso no demuestra que el mando del televisor controle correctamente el menú o el juego.

## 10. Emulador y entorno local

- Única instancia asignada para Minecraft: `PavoMinecraft_API22_ARMv7_02`, ADB esperado `emulator-5562`, userdata independiente.
- Su perfil proviene del AVD Android 5 ARMv7 tipo Nexus 5, 1080×1920 y SwiftShader; es útil para compatibilidad API/ABI, no representa la GPU Mali del TV ni su orientación/panel.
- El último chequeo previo a esta investigación no detectaba `emulator-5562` en ADB. En esta investigación no se inició, abrió, reinició, consultó ni instaló nada en ningún emulador, por petición expresa.
- C: tenía `16,029,442,048` bytes libres (aprox. 14.9 GiB), por debajo del piso operativo global de 30 GiB. No se inició ninguna compilación local ni descarga grande.
- Rama y HEAD local/remoto estaban sincronizados en `99b706a780ed50ca02e906a13ed14d2fc7656ff2`; worktree limpio al comenzar la documentación.

## 11. Próximos pasos, en orden seguro

1. Antes de instalar una APK sobre una app existente, fijar una clave de firma privada y estable en CI; no desinstalar apps con mundos/datos para resolver el cambio de certificado.
2. Continuar el cierre del Frame v1 y los pases vanilla obligatorios manteniendo los rechazos fail-closed. No retirar los guardas ni simular soporte con no-ops.
3. Mantener los assets oficiales separados de la APK, probar una única descarga en red Android real y conservar caché/mundos entre actualizaciones.
4. Cuando se autorice abrir el emulador, usar únicamente `PavoMinecraft_API22_ARMv7_02`/`emulator-5562` para instalación, arranque, logs y compatibilidad API22. No usarlo para certificar rendimiento Mali.
5. Después, validar en el Philips QM152E real: EGL/GLES, arranque, entrada a mundo, HUD/diagnósticos, mando/remote, audio, memoria, temperatura y FPS/frametime. Guardar logs/export ZIP y evidencia de cada etapa.
6. Solo entonces decidir qué optimizaciones de memoria/CPU/GPU hacen falta para el objetivo de rendimiento; preservar resolución y distancia de chunks.

**Estado de entrega:** APK ARMv7/API22 construida y auditada en CI; instalación, descarga de assets, entrada a mundo, HUD en gameplay, audio físico, rendimiento y compatibilidad final del Philips QM152E siguen sin probarse.
