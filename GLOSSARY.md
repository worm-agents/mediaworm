# Glosario

Las palabras que usa MediaWorm, en la app y en el código. Si un concepto tiene nombre acá, usá este nombre.

## El gusano

- **Gusano** (`worm.py`): el agente que maneja la cuenta solo. Tiene un **estado** y habla en primera persona ("Estoy durmiendo. A las 19:00 publico…"). No es un proceso que queda corriendo: vive en las **pasadas**.
- **Estado del gusano**: qué está haciendo ahora. `durmiendo` (esperando lo próximo), `creando` (armando un post, por **etapas**), `buscando` (revisando tableros de Pinterest), `investigando` (mirando **tendencias** en TikTok), `publicando`, `midiendo` (leyendo métricas), `pausado` y `con_problema`. Se guarda en `data/gusano.json`.
- **Etapa**: el paso de un post en creación: `tema`, `fotos`, `texto`, `slides` (en un video, `slides` es armar el video).
- **Problema**: algo que el gusano no puede resolver solo y te pide (que Claude Code tenga sesión, que conectes Chrome…). Mientras hay uno, el estado es `con_problema`; se borra solo cuando lo que faltaba vuelve a andar. Un error que puede salir bien al reintentar no es un problema: solo se anota en la actividad.
- **Actividad** (o "Lo que hice"): el registro de lo que hizo el gusano y lo que hiciste vos, en `data/actividad.jsonl`.
- **Pausa**: el gusano en pausa no publica ni crea nada; las pasadas no hacen nada. Arranca en pausa.

## El trabajo

- **Pasada** (`automation.tick`): una vuelta de trabajo del gusano. La corre la **tarea de Windows** cada `worm.pass_every_minutes` minutos. En orden: publica si llegó un **horario**, crea un post si la cola está bajo el **colchón**, revisa los **tableros** que tocan, busca **tendencias** si toca y lee las métricas si pasó el tiempo. Nunca corren dos a la vez (`data/pasada.lock`).
- **Tarea de Windows**: la tarea programada "MediaWorm - Automatizacion" que corre las pasadas. Sin ella el gusano no hace nada solo.
- **Trabajo** (`jobs.py`): una tarea larga en segundo plano (crear, publicar, ensayar, leer métricas), con su estado en `data/`.

## Lo que dirigís

- **Perillas**: lo que controla al gusano desde la pantalla Gusano: los **horarios**, los días, el **rumbo** y el **colchón**. Qué formatos salen se maneja en la pantalla Formatos; el resto, en Ajustes.
- **Horario**: una hora del día en que sale un post (`worm.times`), en los días elegidos (`worm.days`, 0 = lunes). Si la compu estaba apagada, publica igual hasta un rato tarde; después saltea ese horario.
- **Rumbo** (`worm.rumbo`): hacia dónde querés que vayan los temas ahora. Pesa más que el nicho al elegir tema.
- **Colchón** (`worm.buffer`): cuántos posts listos mantiene en la cola. Si baja, el gusano arma más; si alcanza, no crea nada.
- **Nicho** y **contexto**: de qué va la cuenta y a quién le habla. Junto con el tono y las instrucciones, es lo que Claude tiene en cuenta siempre.

## Los posts

- **Post** (o publicación): un carrusel o un video, con su tema, sus fotos, su **deck** y lo renderizado, en `data/posts/<id>/`.
- **Formato** (`formatos.py`, `post.formato`): la receta con la que se arma un post. Dos vienen de fábrica, `carrusel` (el carrusel clásico) y `frases` (el video de frases); los demás son **aprendidos** de videos virales, con su plantilla en `data/formatos/<id>/`. Un formato está **en rotación** o apagado. Los posts sin formato son de antes: `carrusel` o `frases` según su tipo.
- **Tipo** (`post.format`): cómo se sube un post, `carrusel` (fotos) o `video` (un MP4). Lo decide el formato. Los posts sin tipo son de antes de los videos: carruseles.
- **Rotación**: el gusano usa por turnos los formatos prendidos. Un formato aprendido que nunca se usó sale primero; si no, el que hace más que no sale. Un formato aprendido se **retira** (se apaga solo) después de `trends.max_uses` posts.
- **Tendencias** (`tendencias.py`): cada `trends.every_days` días el gusano mira en TikTok qué pega en el nicho (tus búsquedas y @cuentas de `trends.watch`, o las que elige él), lee las vistas reales con yt-dlp y, del mejor video que se pueda hacer sin filmar a nadie, aprende un formato. Los videos que ya miró quedan en `data/tendencias.json` y no los vuelve a estudiar.
- **Referencia** (o video original): el video de TikTok del que salió un formato aprendido. Sus cuadros y su audio quedan en `data/referencias/<id>/`.
- **Marca** (`marca.py`, `config.brand`): cómo se ve lo que es tuyo en todos los formatos: el logo (en `data/marca/`), los colores, las tipografías, el **wordmark** (el nombre con su parte en el acento, «life**prime**») y una guía en palabras para Claude. El nombre y el link salen del cierre (`carousel.closing`); con el cierre apagado, los posts no promocionan nada pero usan los colores. **Aplicar la marca** a un formato aprendido: Claude rehace su plantilla para que siga la marca de ahora y se rehacen sus posts en cola.
- **Plantilla** (`plantilla.html`): la página que dibuja un formato aprendido, escrita por Claude. Recibe `window.DATA` y define `seek(t)` (video) o `show(i)` (carrusel). Ver `render_formato.py`.
- **Deck**: los textos de un post. En un carrusel, los slides (gancho, puntos, cierre); en un video de frases, las **escenas**; en un formato aprendido, su **contenido** (con la forma que pide el formato) y sus fotos. Más la descripción y los hashtags.
- **Video**: un post cuadrado (1080×1080) de unos 11 segundos, hecho de **escenas** cortadas al ritmo de su **sonido**, que va adentro del MP4. Se publica sin elegir sonido en TikTok.
- **Escena**: una parte de un video, con un tipo: `tipeado` (el texto aparece palabra por palabra sobre fondo claro), `frase_imagen` (una frase corta sobre una foto en blanco y negro) o `cierre` (la marca). Ver `docs/adr/0001-video-como-escenas.md`.
- **Estilo** (de una frase): cómo va el texto sobre la foto: `limpio` (blanco, arriba), `resaltado` (con resaltador, al centro) o `foco` (oscuro, en un círculo de luz). Lo elige Claude.
- **Sonido** (de video): el audio de los videos y dónde pega la música, medido por `sonido.py` en `data/sonidos/<nombre>.json` junto al audio. El de los videos de frases es `video.sound` (`coldnofu`); un formato aprendido puede traer el de su original (`tt-<número del video>`). Cada post puede tener el suyo (`post.video_sound`; en un carrusel, `post.tiktok_sound`), elegido en Ver / editar.
- **Golpe**: un momento en que la música pega, con su fuerza (0–1). Los cortes caen en los golpes más fuertes; los golpes que caen dentro de una frase hacen que la foto salte (zoom rápido y flash).
- **Drop**: el primer golpe grande después de un silencio. Ahí arrancan las frases; el gancho tipeado se termina de leer antes.
- **Cola**: los posts listos para publicar, del más viejo al más nuevo. Es el orden en que salen.
- **Línea de tiempo** (`/api/timeline`): lo que viene (el post que se está creando y la cola con la hora de cada uno), lo que salió y lo que hay que revisar.
- **Para revisar**: posts cuya publicación falló o quedó cortada. Hay que mirar en TikTok Studio si salieron antes de volverlos a la cola.
- **Subir ahora**: publicar un post de la cola (o uno que falló) en el momento, sin esperar el horario y aunque el gusano esté en pausa. No gasta ningún horario: la cola corre uno.
- **Rehacer**: escribir de nuevo los textos de un post con las mismas fotos y enfoque.
- **Meter uno mío**: un post con tu tema, tu formato y tus fotos, que entra a la cola como cualquier otro.

## Las fotos

- **Biblioteca**: las fotos en `data/imagenes/`. El índice `data/fotos.json` guarda de dónde salió cada una (link, tablero o búsqueda), su pin y su descripción.
- **Tablero**: un tablero de Pinterest que el gusano revisa una vez por día para bajar los pines nuevos a la biblioteca.
- **Búsqueda automática** (`photos.auto_search`): para cada tema, el gusano busca fotos en Pinterest con tu Chrome (sin repetir pines que ya publicó) y completa con la biblioteca. Apagada, elige solo de la biblioteca.
- **Foto usada**: la que ya está en algún post. Al elegir, el gusano prefiere las que no usó.
