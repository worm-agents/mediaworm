# MediaWorm 🪱

Un gusano que maneja solo tu cuenta de TikTok de carruseles de fotos. Elige el tema, consigue las fotos (de tu biblioteca o de Pinterest), Claude escribe los textos, MediaWorm arma los slides y Claude in Chrome los publica en tu cuenta en los horarios que le digas. Vos lo dirigís con unas pocas perillas y mirás qué hace.

Es parte de [Worm Agents](https://worm-agents.com), una familia de agentes de IA open source.

> **English:** MediaWorm is a local, Windows-only app (FastAPI + a plain JS page) that runs a TikTok photo-carousel account on autopilot: a scheduled "pass" picks topics, gets pictures (library or Pinterest), has Claude write the text through the Claude Code CLI, renders 1080×1920 slides with Playwright in TikTok's safe area, and publishes them with Claude in Chrome in your own browser at the times you set, keeping a buffer of ready posts and reading back the metrics. The UI and prompts are in Spanish.

## Qué hace

- **Trabaja solo**: cada pocos minutos el gusano hace una **pasada**. Publica si llegó un horario, arma posts nuevos si la cola bajó del **colchón**, revisa tus tableros de Pinterest y lee las métricas.
- **Elige el tema**: según tu nicho, el contexto de la cuenta, el **rumbo** que le marques y sin repetir lo que ya publicó.
- **Consigue las fotos**: elige de tu biblioteca (prefiere las que no usó) o, con la búsqueda automática prendida, busca en Pinterest con tu Chrome, salteando los pines que ya publicó. Los tableros que le pases los revisa una vez por día y baja los pines nuevos.
- **Escribe y arma los slides**: el gancho, los slides, el cierre, la descripción y los hashtags, siguiendo tu tono e instrucciones. Cada foto a pantalla completa con texto estilo TikTok (cajas blancas, palabras resaltadas con `*asteriscos*`), siempre dentro de la zona que TikTok no tapa.
- **Arma videos cortos**: cuadrados, de unos 11 segundos, al estilo de las cuentas de frases: un gancho que se tipea palabra por palabra y frases cortas sobre fotos en blanco y negro, con cada corte en el beat del audio. Los posts salen por turnos entre los **formatos** en rotación.
- **Aprende formatos nuevos de lo que pega**: cada pocos días mira TikTok con tu Chrome (tus búsquedas y @cuentas, o las que elige por el nicho), lee las vistas reales de los videos con yt-dlp y, de los que pegan y se pueden hacer sin filmar a nadie, baja el video, mira sus cuadros y diseña un **formato** propio inspirado en él (una plantilla HTML que dibuja Claude), con la música del original si conviene. Lo prueba, lo revisa y lo mete en la rotación; después de unos usos lo retira. Ver `docs/adr/0002-formatos-aprendidos-de-tendencias.md`.
- **Publica con Claude in Chrome**: abre TikTok Studio en tu Chrome, sube las fotos, escribe la descripción, pone el sonido (rotándolos) y publica. También puede ir como video con un MP3 tuyo (con ffmpeg).
- **Te cuenta qué hace**: en primera persona ("Estoy armando un video nuevo: escribiendo los textos"), con un registro de todo y avisos cuando necesita algo de vos (por ejemplo, que conectes Chrome).

Todo corre en tu computadora. No hay servidor ni cuenta de MediaWorm.

## ⚠️ Antes de usarlo

- **Cuando lo reanudás, publica solo** en tus horarios. Arranca en pausa. Para probar, poné la visibilidad en **Solo yo** en Ajustes.
- Claude usa tu Chrome con tu sesión de TikTok (y de Pinterest, si buscás fotos). Solo tiene permitidas las herramientas del navegador, trabaja en pestañas propias y tiene instrucciones de no tocar nada más de la cuenta.
- Las fotos de Pinterest son de sus autores. La biblioteca (`data/`) está en `.gitignore` y nunca se sube. Usalas bajo tu responsabilidad.
- Automatizar TikTok puede ir contra sus términos de uso. Publicá con moderación.
- El software se entrega «tal cual» (ver [LICENSE](LICENSE)).

## Requisitos

- Windows 10/11 y Python 3.12 o superior.
- [Claude Code](https://claude.com/claude-code) instalado y con sesión iniciada con tu cuenta de Claude (`claude` en el PATH). Por ahora no funciona con otros modelos.
- Google Chrome con la extensión Claude in Chrome conectada a Claude Code (en Claude Code, `/chrome`), y tu cuenta de TikTok abierta en ese Chrome.
- Opcional: [ffmpeg](https://www.gyan.dev/ffmpeg/builds/) (`winget install Gyan.FFmpeg`), para los videos, el modo MP3 y aprender formatos de videos de TikTok.

## Instalación

```powershell
git clone https://github.com/worm-agents/mediaworm.git
cd mediaworm
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
```

## Abrir la app

```powershell
.\start.ps1
```

Abrí `http://127.0.0.1:8502`. La app solo escucha en tu computadora. `abrir_tablero.ps1` la levanta sin ventana si no está corriendo y la abre en el navegador; sirve para un acceso directo. Desde **Ajustes → App** podés reiniciarla (para que tome cambios del código) o apagarla; el gusano sigue igual, porque lo corre la tarea de Windows.

Para que el gusano trabaje solo hace falta la tarea de Windows que corre las pasadas: instalala desde **Ajustes → Ritmo** (o con `.\install_task.ps1`). Corre mientras tu sesión de Windows está abierta. Si Chrome está cerrado cuando le toca usarlo, lo abre solo.

## Cómo se usa

1. **Ajustes**: tu usuario de TikTok, el nicho, el contexto de la cuenta, el tono y, si querés, un cierre que promocione tu marca. También los sonidos de TikTok y cómo rotan, la visibilidad, la cuenta y los modelos de Claude y cada cuánto pasa el gusano. Instalá la tarea de Windows.
2. **Fotos**: subí fotos, pegá links de Pinterest o agregá tableros. Si querés que busque fotos solo en Pinterest para cada tema, prendé la **búsqueda automática**.
3. **Gusano**: la pantalla principal.
   - Arriba, qué está haciendo y qué sigue, y el botón para **pausarlo o reanudarlo**.
   - **Lo que viene**: el post que está armando (tema, fotos, texto, slides) y la cola con la hora en que sale cada uno. Podés verlo y editar sus textos, pedirle que lo **rehaga** o **descartarlo** (arma otro para mantener el colchón). Con **Meter uno mío** elegís el tema y las fotos vos.
   - **Perillas**: los horarios, los días, el rumbo y el colchón.
   - **Para revisar**: los posts cuya publicación falló. Revisá en TikTok Studio que no hayan salido y volvelos a la cola o descartalos.
   - **Lo que hice**: el registro de todo.
4. **Resultados**: las vistas, los me gusta y la interacción de toda la cuenta según TikTok Studio, y las métricas de cada video. **Actualizar métricas** las lee en el momento.

Lo que pasa queda también en `data/actividad.jsonl`, `data/automatizacion.log` (las pasadas) y `data/publicador.log` (los trabajos en segundo plano).

## Configuración

Se guarda en `config.json` (en `.gitignore`); los valores por defecto están en `config.example.json`. Todo se cambia desde la app.

| Opción | Qué hace |
| --- | --- |
| `account.tiktok_handle` | Tu usuario. Claude comprueba que sea la cuenta abierta antes de publicar. |
| `account.niche`, `context`, `tone`, `instructions` | Lo que Claude tiene en cuenta al elegir temas y escribir. |
| `carousel.slides` | Cantidad de slides (3–10): gancho, desarrollo y cierre. |
| `carousel.text_position` | Dónde va el texto por defecto: `top`, `center` o `bottom`. |
| `carousel.fixed_hashtags` | Hashtags que van en todas las publicaciones. |
| `carousel.closing` | Si el último slide promociona algo: `brand` y el `link` que se muestra. |
| `brand.logo`, `colors`, `fonts` | La marca que usan todos los formatos: el logo (archivo en `data/marca/`), los colores (`background`, `surface`, `text`, `muted`, `accent`, `accent_light`) y las tipografías de Google Fonts (`display`, `text`, `mono`). |
| `brand.wordmark_accent`, `guide` | La parte del nombre que va en el acento («prime») y cómo se usa la marca, en palabras, para Claude. |
| `music.mode` | `tiktok` (sonido de TikTok por nombre) o `mp3` (video con `mp3` de `data/musica/`). |
| `music.sounds`, `rotation` | Los sonidos de TikTok y cómo rotan: `order` (el que hace más que no se usa), `random` o `fixed`. |
| `music.seconds_per_slide` | Duración de cada slide en el video (modo MP3). |
| `publishing.visibility`, `allow_comments` | `everyone` o `self` (solo vos, para probar), y si se permiten comentarios. |
| `models.writer`, `models.browser` | Modelo de Claude para escribir y para usar Chrome. |
| `models.claude_profile` | La carpeta del perfil de Claude Code cuya cuenta se usa (por ejemplo `~/.claude-personal`). Vacío: la que tenga Windows en `CLAUDE_CONFIG_DIR`. Ajustes lista los perfiles con sesión iniciada. |
| `worm.paused` | Si el gusano está en pausa (arranca así). |
| `worm.times`, `days` | Los horarios de publicación y los días (0 = lunes). |
| `worm.rumbo` | Hacia dónde querés que vayan los temas ahora. |
| `worm.buffer` | El colchón: cuántos posts listos mantiene en la cola. |
| `worm.pass_every_minutes` | Cada cuánto corre la pasada (la tarea de Windows). |
| `worm.metrics_every_hours` | Cada cuánto lee las métricas solo (`0` = solo a mano). |
| `trends.enabled`, `every_days` | Si busca tendencias en TikTok para aprender formatos, y cada cuántos días. |
| `trends.watch` | Qué mira: búsquedas, #hashtags o @cuentas (por ejemplo apps parecidas). Vacío: elige por el nicho. |
| `trends.period`, `min_views` | De qué fecha y con cuántas vistas tiene que ser un video para estudiarlo. |
| `trends.max_uses`, `copy_sound` | Cuántos posts arma con un formato aprendido antes de retirarlo, y si usa la música del original. |
| `models.designer` | El modelo que diseña los formatos nuevos (por defecto opus). |
| `video.sound` | El sonido de los videos: `data/sonidos/<nombre>.json` y su audio. Para sumar uno: subilo en Ajustes → Música o `python sonido.py <audio> <nombre>`, que mide dónde pega la música. Cada post puede cambiarlo en Ver / editar. No viene con el repo: es audio de terceros y vive en `data/`. |
| `video.phrases` | Cuántas frases sobre foto lleva cada video (1–4). |
| `photos.auto_search`, `boards` | Si busca fotos en Pinterest para cada tema, y los tableros que revisa. |

## Archivos

| Archivo | Para qué |
| --- | --- |
| `web.py` | La app: un servidor FastAPI con la API JSON que usa la página. |
| `web/` | La página: `index.html`, `app.js` (pantalla Gusano), `screens.js` (Resultados, Fotos y Ajustes) y `app.css`. |
| `automation.py` | La pasada del gusano: publicar en horario, mantener el colchón, revisar tableros y leer métricas (lo corre la tarea de `install_task.ps1`). |
| `worm.py` | El estado del gusano, sus problemas, lo que dice en primera persona y el registro de actividad. |
| `create.py` | Crea un post: elige el formato que toca, el tema y las fotos (si no se los das), Claude escribe los textos, se guarda y se renderiza. También rehacer y editar textos. |
| `marca.py` | La marca: lo que reciben las plantillas (logo, colores, tipografías, wordmark) y cómo se le describe a Claude. |
| `formatos.py` | Los formatos: los dos de fábrica y los aprendidos (`data/formatos/<id>/`), cuál sale después y cuándo se retira uno. |
| `tendencias.py` | La búsqueda de tendencias: Claude in Chrome busca en TikTok, yt-dlp lee las vistas y baja el video, Claude diseña el formato, se prueba y se revisa. |
| `render_formato.py` | Dibuja un post de un formato aprendido: su plantilla con el contenido, cuadro por cuadro (video) o slide por slide (carrusel). |
| `writer.py` | Los prompts para que Claude elija tema y fotos y escriba el carrusel o el video, y cómo su respuesta se vuelve un deck. |
| `photos.py` | De dónde salen las fotos: biblioteca, búsqueda en Pinterest y tableros, y cuáles se usaron. |
| `pinterest.py` | Baja fotos de Pinterest y lee tableros y búsquedas con Claude in Chrome (o con un Pinterest falso para los tests). |
| `deck.py` | Reglas del carrusel: tipos de slide, límites de caracteres, hashtags. |
| `render.py` | Arma los PNG de un carrusel con Playwright (y el video con MP3, con ffmpeg) (`python render.py <id>`). |
| `video.py` | Reglas de los videos: tipos de escena, límites de palabras y la línea de tiempo sobre los golpes del sonido. |
| `sonido.py` | Mide un audio para los videos: el drop, dónde tipear y los golpes con su fuerza (`python sonido.py <audio> <nombre>`). |
| `render_video.py` | Arma un video: Playwright saca cada cuadro de una página con todas las escenas y ffmpeg los une con el sonido (`python render_video.py <id>`). |
| `publisher.py` | Publica, ensaya y lee métricas en TikTok. |
| `tiktok.py` | TikTok Studio: subir una publicación y leer métricas. Con Claude in Chrome (los prompts viven acá) o con un TikTok falso para los tests. |
| `jobs.py` | Los trabajos en segundo plano (crear videos, leer métricas, publicar, ensayar): los lanza, guarda su estado en `data/` y se da cuenta si un proceso se cortó (`python jobs.py publish <id>`, `python jobs.py rehearse <id>`, `python jobs.py create [cantidad]`, `python jobs.py metrics`, `python jobs.py hunt`, `python jobs.py rebrand <formato>`). |
| `lifecycle.py` | Los estados de una publicación (borrador, lista, publicando, publicada, error), los reintentos y la cola. |
| `settings.py` | Ordena la configuración al leerla: migra configuraciones viejas, limita valores y corrige los que no existen. |
| `store.py` | Guarda todo en `config.json` y `data/`. |
| `start.ps1`, `abrir_tablero.ps1`, `launcher.pyw` | Levantan la app: con ventana, o sin ventana y abriendo el navegador. `launcher.pyw` espera a que el puerto se libere, así sirve también para reiniciar. |
| `install_task.ps1` | Instala la tarea de Windows que corre las pasadas. |

Las palabras del dominio (gusano, pasada, colchón, rumbo…) están en [GLOSSARY.md](GLOSSARY.md).

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest
```

## Licencia

[MIT](LICENSE).
