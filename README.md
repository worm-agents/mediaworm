# MediaWorm 🪱

Tablero local para crear carruseles de fotos para TikTok: elegís fotos (por ejemplo, de Pinterest), Claude escribe los textos, MediaWorm arma los slides y Claude in Chrome los publica en tu cuenta cuando vos lo aprobás.

Es parte de [Worm Agents](https://worm-agents.com), una familia de agentes de IA open source.

> **English:** MediaWorm is a local, Windows-only dashboard (Streamlit) that turns pictures (e.g. from Pinterest) into TikTok photo carousels: Claude writes the text through the Claude Code CLI, Playwright renders 1080×1920 slides in TikTok's safe area, and Claude in Chrome uploads them to TikTok Studio in your own browser and reads back the metrics. The UI and prompts are in Spanish.

## Qué hace

- **Biblioteca de fotos**: pegás links de Pinterest (pin, pin.it o i.pinimg.com) y baja la foto en tamaño original. También podés subir archivos.
- **Escribe el carrusel**: le das un tema y Claude escribe el gancho, los slides, el cierre, la descripción y los hashtags, siguiendo el nicho, el tono y las instrucciones de tu cuenta. Después editás todo.
- **Arma los slides**: cada foto a pantalla completa con texto estilo TikTok (cajas blancas, palabras resaltadas con `*asteriscos*`), siempre dentro de la zona que TikTok no tapa. Si un texto no entra, lo achica; si igual no entra, te avisa.
- **Música**: o un sonido de TikTok que Claude busca por nombre en el editor (se publica como carrusel de fotos), o un MP3 tuyo (MediaWorm arma un video con ffmpeg).
- **Publica con Claude in Chrome**: Claude abre TikTok Studio en tu Chrome, sube las fotos, escribe la descripción, pone el sonido y publica. Antes podés hacer un **ensayo** que hace todo menos publicar.
- **Métricas**: Claude lee vistas, me gusta, comentarios y compartidos de TikTok Studio y los muestra en el resumen.

Todo corre en tu computadora. No hay servidor ni cuenta de MediaWorm.

## ⚠️ Antes de usarlo

- **Nada se publica sin tu OK**: hay que tildar la confirmación y tocar **Publicar en TikTok** en cada publicación.
- Claude usa tu Chrome con tu sesión de TikTok. Solo tiene permitidas las herramientas del navegador, trabaja en pestañas propias y tiene instrucciones de no tocar nada más de la cuenta.
- Las fotos de Pinterest son de sus autores. La biblioteca (`data/`) está en `.gitignore` y nunca se sube. Usalas bajo tu responsabilidad.
- Automatizar TikTok puede ir contra sus términos de uso. Publicá con moderación.
- El software se entrega «tal cual» (ver [LICENSE](LICENSE)).

## Requisitos

- Windows 10/11 y Python 3.12 o superior.
- [Claude Code](https://claude.com/claude-code) instalado y con sesión iniciada con tu cuenta de Claude (`claude` en el PATH). Por ahora no funciona con otros modelos.
- Google Chrome con la extensión Claude in Chrome conectada a Claude Code (en Claude Code, `/chrome`), y tu cuenta de TikTok abierta en ese Chrome.
- Opcional: [ffmpeg](https://www.gyan.dev/ffmpeg/builds/) (`winget install Gyan.FFmpeg`), solo para el modo MP3.

## Instalación

```powershell
git clone https://github.com/worm-agents/mediaworm.git
cd mediaworm
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
```

## Abrir el tablero

```powershell
.\start.ps1
```

Abrí `http://127.0.0.1:8502`. El tablero solo escucha en tu computadora. `abrir_tablero.ps1` lo levanta sin ventana si no está corriendo y lo abre; sirve para un acceso directo.

## Cómo se usa

1. **Configuración**: tu usuario de TikTok, el nicho, el tono y, si querés, un cierre que promocione tu marca o tu app.
2. **Imágenes**: pegá links de Pinterest o subí fotos. Mejor verticales, de al menos 1080 px de ancho y con espacio libre donde va el texto.
3. **Crear**: escribí el tema, elegí las fotos en orden y tocá **Crear con Claude**. Claude escribe los textos, MediaWorm arma los slides y el video queda en la cola.
4. **Resumen**: **Subir video** te deja elegir uno de la cola y el sonido, y lo publica. **Actualizar métricas** trae los números de toda la cuenta desde TikTok Studio.
5. **Publicaciones**: la automatización. Cuántas por día, a qué hora, qué días, la lista de sonidos y cómo rotan, y la cola. Para que publique sola, prendé **Publicar solo** e instalá la tarea de Windows (corre `automation.py` cada 10 minutos mientras tu sesión está abierta; Chrome tiene que estar abierto).

Publicar tarda unos minutos y corre en segundo plano: podés seguir usando el tablero. Dejá Chrome abierto mientras tanto. Lo que pasó queda en `data/publicador.log` y, para la automatización, en **Publicaciones → Actividad** y `data/automatizacion.log`.

## Configuración

Se guarda en `config.json` (en `.gitignore`); los valores por defecto están en `config.example.json`.

| Opción | Qué hace |
| --- | --- |
| `account.tiktok_handle` | Tu usuario. Claude comprueba que sea la cuenta abierta antes de publicar. |
| `account.niche`, `tone`, `instructions` | Lo que Claude tiene en cuenta al escribir. |
| `carousel.slides` | Cantidad de slides (3–10): gancho, desarrollo y cierre. |
| `carousel.text_position` | Dónde va el texto por defecto: `top`, `center` o `bottom`. |
| `carousel.fixed_hashtags` | Hashtags que van en todas las publicaciones. |
| `carousel.closing` | Si el último slide promociona algo: `brand` y el `link` que se muestra. |
| `music.mode` | `tiktok` (sonido de TikTok por nombre) o `mp3` (video con `mp3` de `data/musica/`). |
| `music.sounds`, `rotation` | Los sonidos de TikTok y cómo rotan: `order` (el que hace más que no se usa), `random` o `fixed`. |
| `automation` | `enabled`, `times` (horarios), `days` (0 = lunes) y `metrics_every_hours`. |
| `music.seconds_per_slide` | Duración de cada slide en el video (modo MP3). |
| `publishing.visibility` | `everyone` o `self` (solo vos, para probar). |
| `models.writer`, `models.browser` | Modelo de Claude para escribir y para usar Chrome. |

## Archivos

| Archivo | Para qué |
| --- | --- |
| `app.py` | El tablero (Streamlit). |
| `create.py` | Crea un carrusel en un paso: Claude escribe los textos (o también elige el tema y las fotos), se guarda la publicación y se arman los slides, así queda en la cola. |
| `writer.py` | Los prompts para que Claude escriba el carrusel o elija tema y fotos, y cómo su respuesta se vuelve un carrusel. |
| `deck.py` | Reglas del carrusel: tipos de slide, límites de caracteres, hashtags. |
| `render.py` | Arma los PNG con Playwright y el video con ffmpeg (`python render.py <id>`). |
| `pinterest.py` | Baja fotos de Pinterest. |
| `publisher.py` | Publica, ensaya y lee métricas en TikTok. |
| `jobs.py` | Los trabajos en segundo plano (crear videos, leer métricas, publicar, ensayar): los lanza, guarda su estado en `data/` y se da cuenta si un proceso se cortó (`python jobs.py publish <id>`, `python jobs.py rehearse <id>`, `python jobs.py create [cantidad]`, `python jobs.py metrics`). |
| `tiktok.py` | TikTok Studio: subir una publicación y leer métricas. Con Claude in Chrome (los prompts viven acá) o con un TikTok falso para los tests. |
| `automation.py` | Publica la cola en los horarios y rota los sonidos (lo corre la tarea de `install_task.ps1`). |
| `lifecycle.py` | Los estados de una publicación (borrador, lista, publicando, publicada, error), los reintentos y la cola. |
| `settings.py` | Ordena la configuración al leerla: pasa el sonido único de configuraciones viejas a la lista de sonidos, limita la cantidad de slides y corrige valores que no existen. |
| `store.py` | Guarda todo en `config.json` y `data/`. |

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest
```

## Licencia

[MIT](LICENSE).
