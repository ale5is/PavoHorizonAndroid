# Investigación de migración correcta del renderer Android 5 / GLES2

Fecha: 2026-12-30
Rama objetivo: `port/android-5-low-end`
Horizon upstream fijado: `68a2c4dd1b9a9e511ad3758a79ab772b6f9e5b29`
Estado del repo al investigar: `3e0411a1b1a6ffd90b51d190235f124c8a934850`, sincronizado con `origin`, worktree limpio.

## Conclusión ejecutiva

El port ya no es un prototipo de terreno desconectado: el patch chain instala el backend GLES2 en Launcher/Loading/Game, transfiere un único Runtime EGL en el hilo de eventos y entrega los frames reales de Game a un submit-prefix síncrono. Sin embargo, no es correcto describirlo como un renderer C++ que ya consume por sí mismo los 71 campos. La arquitectura real es híbrida y debe seguir siéndolo donde corresponda:

1. Rust/Game produce el `Frame` original y prepara datos CPU derivados.
2. `FrameArena` valida/serializa el contrato Frame v1 de 71 campos; sus vistas prestadas solo son válidas durante la llamada síncrona.
3. Rust Runtime valida capacidades, calcula matrices/fog/visibilidad, conserva caches CPU, reserva memoria y prepara/sube recursos antes del clear.
4. C++ GLES2 posee programas, VBOs, texturas y ejecuta los draws nativos en el orden de pases.
5. El `EglOwner` mantiene la propiedad de EGL, ventana, generaciones, suspensión/reanudación y presentación en el hilo de eventos.

Por tanto, **no hay que trasladar a C++ toda la lógica de `Frame` ni reescribir el juego**. Hay que completar el contrato de cada pase para que cada dato activo tenga un consumidor real, preservar las decisiones de simulación/CPU de Horizon y no fingir soporte de familias WGPU que todavía no existen en GLES2.

## Evidencia del pipeline actual

### Producción y descriptor Frame v1

- `renderer-frame-v1-abi.py` genera `FrameArena`, el descriptor `PavoGles2FrameV1`, las 71 entradas y las aserciones de layout ARMv7/i686.
- El descriptor contiene identidad de frame, generación de ventana, dimensiones y tabla de campos. La ABI se comprueba contra `android5-frame-v1-wire-schema.json`.
- El C++ `FrameViewV1::read_all_fields` valida la tabla y construye vistas prestadas. El bridge no debe guardar punteros ni vistas de Frame después de retornar al productor.
- La validación del descriptor de 71 campos no significa que C++ interprete/renderice semánticamente cada campo. Muchos campos se decodifican en Rust y llegan como parámetros o buffers preparados; algunos inputs siguen rechazándose antes del clear.

### Transacción y eventos

`gles2_frame_submit_prefix.h` define la secuencia síncrona y fail-stop. El orden actual es:

`cache identity → celestial → stars → dark disc → opaque terrain → default entities → text → translucent item → opaque crumbling → shadow → water mask → lightning → energy swirl → additive → early outline/debug/translucent terrain → translucent particles → deferred outline → translucent crumbling → clouds → weather → border → see-through → hand → glowing outline → screen effects → crosshair → HUD → EGL present`.

Los eventos nativos del dispatcher C++ son **2, 3, 5, 6, 7, 8, 9, 10 y 11**. Los eventos **1, 4, 12 y 13** llaman al callback Rust síncrono. Esto describe quién orquesta el evento, no necesariamente quién hace las llamadas GL.

### Hallazgo clave: eventos 1 y 4 ya dibujan en C++

No se debe interpretar que el terreno sigue renderizándose con WGPU ni que los eventos 1/4 sean draws Rust:

- Evento **1 / opaque terrain**: el callback `frame_prefix_opaque_terrain_barrier` llama `Runtime::draw_sections_parts(..., true, false)`. Ese helper hace bookkeeping de LOD/recovery y llama al wrapper Rust `Backend::draw_sections`, que cruza el C ABI `pavo_gles2_draw_sections` y termina en `Gles2TerrainRenderer::draw_sections` C++. El draw GLES2 ya es nativo; lo que sigue en Rust es la orquestación y el estado de cache.
- Evento **4 / post-Additive barrier**: el callback dibuja outline temprano y las dos listas de debug mediante `Backend::draw_lines` → `pavo_gles2_draw_lines` → `Gles2LineRenderer` C++; después llama `Runtime::draw_sections_parts(..., false, true)` para el terreno translúcido, que también termina en `pavo_gles2_draw_sections` C++.
- El helper Rust calcula bytes de LOD expirados, actualiza `retiring_lods` y `recovery_cache_bytes` solo después de que el draw de secciones devuelve éxito. Si se elimina el callback, esa contabilidad/commit no puede desaparecer ni ejecutarse antes de que el draw haya sido aceptado.

Conclusión: migrar 1/4 al dispatcher nativo es una mejora de propiedad/orquestación, no el primer requisito para conseguir terreno GLES2. Debe hacerse solo con un contrato explícito de parámetros y un protocolo de confirmación que mantenga coherente el estado CPU de LOD/recovery con la residencia C++.

### Eventos 12 y 13

- **12 / HUD**: el callback Rust llama `Backend::draw_hud`, que delega el draw a `Gles2HudRenderer` C++. Rust también mantiene `hud_ready`, reserva/actualiza el estado de animación y confirma los estados solo después de que el draw termina correctamente. Los parches de atlas y recursos dinámicos deben prepararse antes del clear.
- **13 / present**: el callback Rust comprueba que la superficie sigue adjunta, que el HUD de ese frame terminó y que la generación del contexto no cambió; consume el token de frame y llama `EglOwner::present`. Debe permanecer bajo el propietario EGL mientras esa sea la autoridad de ciclo de vida. No conviene mover `eglSwapBuffers` a C++ solo para que el dispatcher parezca enteramente nativo.

La transacción puede seguir siendo C++-orchestrated con callbacks síncronos Rust para commits CPU y EGL. El objetivo correcto es un único orden de frame, sin doble submit ni owners EGL/GL paralelos, no eliminar Rust por estética.

## Qué debe significar “consumir Frame v1 completo”

No significa que C++ tenga que decodificar los 71 campos. Significa que cada campo activo tenga una ruta semántica verificable hasta su efecto final:

- `native-read`: C++ lee una vista prestada validada durante el evento.
- `Rust-prepared/native-drawn`: Rust valida y prepara CPU data; C++ la dibuja con el contrato exacto.
- `vanilla-inert`: la semántica upstream demuestra que no afecta a ese frame vanilla; se documenta y se prueba.
- `unsupported`: la capacidad se rechaza antes de clear, sin no-op ni falso éxito.

Los campos no se pueden ignorar por parecer opcionales. Las rutas shader-pack, spans/shadow maps, OIT/HDR, water-plane/reflection, post-effects/menu blur y familias de materiales/partículas no soportadas deben continuar cerradas hasta tener sus recursos, estados, orden y pruebas reales.

## Diseño recomendado para completar 1 y 4

### Evento 1: paquete de terreno opaco

Separar la preparación CPU del draw. Antes del clear, Runtime debe dejar un paquete inmutable con generación EGL, MVP, cámara f64, fog, distancia, `chunk_fade_ms`, `detail_min_y`, conjunto de secciones visibles/occlusion y flags de fase. C++ debe validar el paquete y ejecutar la fase opaca/cutout usando sus secciones residentes. El protocolo de resultado debe permitir que Rust confirme la poda de `retiring_lods` y los bytes de recovery únicamente cuando la fase nativa correspondiente haya terminado correctamente.

No mover a C++ la lógica de `Occlusion` ni la política de streaming sin una razón medida: Horizon ya tiene la graph traversal y el scheduling. El C++ renderer ya aplica culling geométrico, distancia, visibilidad, fade y selección de batches; no crear un segundo selector incompatible.

### Evento 4: paquete de overlays tempranos + terreno translúcido

Preparar antes del clear los vértices de outline/debug ya validados y los parámetros exactos de depth/fog/width. El evento nativo debe mantener este orden: outline temprano condicional, debug-lines con depth test, debug-lines-on-top sin depth test, y luego terreno translúcido. El terreno translúcido debe usar la misma generación, cámara, visibilidad y política de LOD que el evento 1. No combinar los lotes ni alterar el orden de composición.

### Regla común para ambos

- Ningún `GLuint`, EGL handle, puntero prestado de Frame o recurso de contexto se mueve a workers.
- No guardar punteros del `FrameArena` en el handle C++; usar solo durante la llamada síncrona.
- Validar tamaños, strides, overflow, finitud, generación y límites antes del clear.
- Reservar memoria/staging antes del clear; después del clear no debe aparecer una asignación que pueda fallar dejando un frame parcial.
- Restaurar todos los estados GL modificados y propagar el error hasta el stage exacto; si falla, no enviar fases posteriores ni presentar.
- El commit de caches CPU debe corresponder al éxito del draw que las consume; no liberar meshes/recovery antes de tiempo.

## Secuencia de migración recomendada

1. Mantener el pin `68a2c4dd...`; generar siempre sobre un checkout upstream limpio mediante el workflow. `upstream/horizon-078` es un snapshot de trabajo con overlays: el manifiesto registra 50 archivos propios y 68 modificados, por lo que no sirve como raíz limpia para todos los verificadores.
2. Mantener `FrameArena` como contrato CPU único. Completar una matriz por campo que indique productor, validador, preparación, consumidor, etapa, límite, fallback y prueba negativa.
3. No reescribir terreno ni crear otra cola de meshes. Mantener un único camino de producción `TerrainVertexV1`/`HorizonTerrainVertex` de 24 bytes → conversión C++ → VBO GLES2 de 60 bytes. No confundirlo con el modelo Rust de 48 bytes que queda solo para tests.
4. Consolidar eventos 1/4 como fases nativas usando paquetes explícitos; mantener en Rust la preparación y commits de LOD/occlusion/recovery hasta que exista un contrato nativo equivalente y probado.
5. Mantener HUD y EGL present bajo sus owners actuales mientras se termina la paridad. Migrar el evento 12 solo si se define el token de HUD/animación; no mover el 13 sin migrar formalmente `EglOwner` completo.
6. Cerrar por familias, no por nombres de campos: terrain/LOD; entities/block entities; sky/weather/clouds; particles/lightning; hand; HUD/screen effects; water/post-processing; shader packs/OIT/HDR. Cada familia requiere shaders GLSL ES 1.00, texturas/atlas, blend/depth/cull, límites, recuperación de contexto y comparación contra WGPU.
7. Ejecutar primero tests CPU/ABI/orden/fallo y host C++; luego el clean-source Android workflow y ARMv7/API-22 link. Solo después, con autorización, instalar el artefacto del SHA exacto en el único AVD autorizado y validar entrada a mundo; finalmente hardware real Mali-450. CI no equivale a prueba visual ni a FPS.

## Validaciones realizadas en esta investigación

- `tools/check_android5_frame_v1_abi.py`: PASS, 71 campos y layouts ARMv7/i686.
- `tools/test_android5_gles2_game_backend_patcher.py`: PASS, fixture e idempotencia.
- `tools/check_android5_crumbling_pass.py`: PASS, overlays 11/12 y orden.
- `patches/horizon-078/test_gles2_outline_debug.py`: PASS, 2/2 tests.
- `tools/check_android5_audit_closure.py --upstream-root upstream/horizon-078`: no válido como auditoría de fuente limpia; el snapshot contiene `game/stream_upload.rs` como overlay port-only y el checker esperaba 324 archivos upstream, encontrando 325. No se debe “arreglar” el conteo sin usar el checkout upstream limpio. El host audit 29/29 de GitHub #2179 sí corrió en su clean checkout.
- No se compiló, no se generó APK y no se abrió ningún emulador durante esta investigación.

## Bloqueos reales después de esta investigación

1. Completar la matriz semántica de los 71 campos y las familias/pases aún fail-closed.
2. Definir el paquete y commit transaccional para eventos 1/4 sin duplicar la lógica de streaming/occlusion ni desincronizar caches.
3. Completar los materiales/pases restantes y el reemplazo de atlas/recurso en vivo con presupuesto de memoria real.
4. Validar HUD/log persistente y entrada a mundo en ejecución; después, prueba física y medición de FPS/RAM/temperatura.
5. Persistir una clave de firma de CI compatible antes de entregar APKs actualizables sobre instalaciones existentes.

Esta investigación no declara terminado el port ni habilita por sí sola una nueva APK.
