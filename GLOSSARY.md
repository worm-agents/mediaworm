# Glosario

Las palabras que usa MediaWorm, en la app y en el código. Si un concepto tiene nombre acá, usá este nombre.

## El gusano

- **Gusano** (`worm.py`): el agente que maneja la cuenta solo. Tiene un **estado** y habla en primera persona ("Estoy durmiendo. A las 19:00 publico…"). No es un proceso que queda corriendo: vive en las **pasadas**.
- **Estado del gusano**: qué está haciendo ahora. `durmiendo` (esperando lo próximo), `creando` (armando un post, por **etapas**), `buscando` (revisando tableros de Pinterest), `publicando`, `midiendo` (leyendo métricas), `pausado` y `con_problema`. Se guarda en `data/gusano.json`.
- **Etapa**: el paso de un post en creación: `tema`, `fotos`, `texto`, `slides`.
- **Problema**: algo que el gusano no puede resolver solo y te pide (que Claude Code tenga sesión, que conectes Chrome…). Mientras hay uno, el estado es `con_problema`; se borra solo cuando lo que faltaba vuelve a andar. Un error que puede salir bien al reintentar no es un problema: solo se anota en la actividad.
- **Actividad** (o "Lo que hice"): el registro de lo que hizo el gusano y lo que hiciste vos, en `data/actividad.jsonl`.
- **Pausa**: el gusano en pausa no publica ni crea nada; las pasadas no hacen nada. Arranca en pausa.

## El trabajo

- **Pasada** (`automation.tick`): una vuelta de trabajo del gusano. La corre la **tarea de Windows** cada `worm.pass_every_minutes` minutos. En orden: publica si llegó un **horario**, crea un post si la cola está bajo el **colchón**, revisa los **tableros** que tocan y lee las métricas si pasó el tiempo. Nunca corren dos a la vez (`data/pasada.lock`).
- **Tarea de Windows**: la tarea programada "MediaWorm - Automatizacion" que corre las pasadas. Sin ella el gusano no hace nada solo.
- **Trabajo** (`jobs.py`): una tarea larga en segundo plano (crear, publicar, ensayar, leer métricas), con su estado en `data/`.

## Lo que dirigís

- **Perillas**: lo que controla al gusano desde la pantalla Gusano: los **horarios**, los días, el **rumbo** y el **colchón**. El resto de la configuración está en Ajustes.
- **Horario**: una hora del día en que sale un post (`worm.times`), en los días elegidos (`worm.days`, 0 = lunes). Si la compu estaba apagada, publica igual hasta un rato tarde; después saltea ese horario.
- **Rumbo** (`worm.rumbo`): hacia dónde querés que vayan los temas ahora. Pesa más que el nicho al elegir tema.
- **Colchón** (`worm.buffer`): cuántos posts listos mantiene en la cola. Si baja, el gusano arma más; si alcanza, no crea nada.
- **Nicho** y **contexto**: de qué va la cuenta y a quién le habla. Junto con el tono y las instrucciones, es lo que Claude tiene en cuenta siempre.

## Los posts

- **Post** (o publicación): un carrusel con su tema, sus fotos, su **deck** y sus slides renderizados, en `data/posts/<id>/`.
- **Deck**: los textos de un post: los slides (gancho, puntos, cierre), la descripción y los hashtags.
- **Cola**: los posts listos para publicar, del más viejo al más nuevo. Es el orden en que salen.
- **Línea de tiempo** (`/api/timeline`): lo que viene (el post que se está creando y la cola con la hora de cada uno), lo que salió y lo que hay que revisar.
- **Para revisar**: posts cuya publicación falló o quedó cortada. Hay que mirar en TikTok Studio si salieron antes de volverlos a la cola.
- **Rehacer**: escribir de nuevo los textos de un post con las mismas fotos y enfoque.
- **Meter uno mío**: un post con tu tema y tus fotos, que entra a la cola como cualquier otro.

## Las fotos

- **Biblioteca**: las fotos en `data/imagenes/`. El índice `data/fotos.json` guarda de dónde salió cada una (link, tablero o búsqueda), su pin y su descripción.
- **Tablero**: un tablero de Pinterest que el gusano revisa una vez por día para bajar los pines nuevos a la biblioteca.
- **Búsqueda automática** (`photos.auto_search`): para cada tema, el gusano busca fotos en Pinterest con tu Chrome (sin repetir pines que ya publicó) y completa con la biblioteca. Apagada, elige solo de la biblioteca.
- **Foto usada**: la que ya está en algún post. Al elegir, el gusano prefiere las que no usó.
