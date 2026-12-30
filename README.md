# Minecraft Horizon Android — port 0.7.8 / Android 5

Port nativo de Minecraft Horizon 0.7.8 para Android 5.1 (API 22), ARMv7 `armeabi-v7a`, OpenGL ES 2.0 / GLSL ES 1.00 y dispositivos de gama baja con Mali-450.

Este es el proyecto Android de Minecraft Horizon. Es independiente de PavoHorizon PC, PvZ Eco Pavo y Crash1. El repositorio Git remoto se conserva como `ale5is/pvz-port-c-unity`; el nombre de la carpeta local no cambia el repositorio ni su historial.

## Fuente y estado

- Repositorio: `ale5is/PavoHorizonAndroid`.
- Rama: `port/android-5-low-end`.
- Base Horizon: 0.7.8, según los pins y reglas del proyecto.
- Trabajo pendiente: completar el consumidor nativo de Frame v1, el grafo de pases GLES2 y los adaptadores de renderizado.
- No declarar APK funcional ni compatibilidad completa hasta validar compilación ARMv7/API 22 e instalación/renderizado en el emulador o dispositivo.

## Estructura local

- `builds/`: compilaciones y validaciones por plataforma/ABI/variante.
- `screenshots/`, `recordings/`: capturas y vídeos.
- `evidence/`, `logs/`, `reports/`: evidencias, diagnósticos e informes.
- `patches/`: parches de auditoría y cambios preservados.
- `references/`, `reference/`, `archive/`: fuentes de consulta y snapshots históricos; no sustituir la fuente activa.
- `upstream/`, `sources/`: fuentes upstream fijadas y submódulos.
- `tools/`: verificadores y herramientas específicas.
- `emulator/`: junction al AVD Minecraft independiente; no borrar userdata/SD ni cambiar orientación sin necesidad.
- `PortableGit/` y `python-runtime/`: junctions a herramientas compartidas; no son copias locales.

## Reglas

Leer `../REGLAS_GLOBALES_TRABAJO.md` y `ANDROID5_CONTINUATION_RULES.md` antes de cada continuación. No mezclar con PavoHorizon PC, PvZ Eco Pavo ni Crash1. Preservar cambios locales y datos del emulador. No compilar APK ni probar en dispositivo sin autorización explícita.
