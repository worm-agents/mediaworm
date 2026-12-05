# Un video es una lista de escenas con tipo, cortada al ritmo de su sonido

Fecha: 2026-11-27 · Estado: aceptada (la mezcla la reemplazó la rotación de formatos, ver 0002)

## Contexto

El gusano solo armaba carruseles. Queremos que vaya hacia un gusano que genera contenido y marketing solo, subiendo
estilos distintos (carruseles, videos de varios tipos), pero de a poco para que no se descontrole. El primer video
copia el formato de las cuentas de frases (referencia: @coldnofu, «Destruye tu zona de confort»). Es cuadrado y dura unos
11 segundos. Arranca con un gancho tipeado palabra por palabra sobre fondo claro, sigue con frases cortas sobre imágenes
en blanco y negro y cierra con la marca. Cada corte cae en un beat de la música.

## Decisión

- El video es un **post** más, con `format: "video"`. Usa la misma cola, los mismos horarios y el mismo gusano. La
  **mezcla** (`worm.video_mix`, que empieza en 30 %) decide qué formato arma la pasada.
- El deck de un video es una **lista de escenas con tipo** (`tipeado`, `frase_imagen`, `cierre`), no una estructura
  fija. Sumar un tipo nuevo (el próximo es `dibujo`: una ilustración o animación SVG diseñada por Claude) es agregarlo a
  `video.py` y `render_video.py`, sin tocar la cola, la publicación ni el resto.
- El tiempo lo decide Python (`video.plan`) sobre los **golpes** del sonido (cada momento en que la música pega, con su
  fuerza), medidos por `sonido.py` y guardados en `data/sonidos/<nombre>.json`. Las frases arrancan en el **drop** y
  cada corte cae en uno de los golpes más fuertes; los golpes dentro de una frase hacen saltar la foto. La página del
  render solo muestra el estado en el tiempo t. Así cada render es igual y se puede testear sin navegador.
  Al principio usamos una grilla de beats pareja, pero después del drop la música pega en bombos de a pares y no
  en beats parejos: los cortes caían en golpes flojos y el drop salía 0,12 s tarde. Se notaba desincronizado.
- El audio va **adentro del MP4** y en TikTok Studio no se elige sonido. Elegirlo en Studio no deja controlar desde dónde
  arranca, así que los cortes se desincronizarían. Riesgo aceptado: si TikTok detecta el audio como de otra cuenta,
  puede silenciar el video. En ese caso, pasamos a elegirlo en Studio.
- Hoy todos los videos usan el sonido del original. Para sumar otro alcanza con `python sonido.py <audio> <nombre>`.
- Se renderiza con Playwright cuadro por cuadro (30 fps) más ffmpeg, igual que los slides, en vez de sumar una librería de
  video.

## Consecuencias

- Las fotos de un video se piden «en blanco y negro, dramáticas» y al renderizar se pasan a blanco y negro con contraste,
  así que el look es parejo aunque las fotos vengan de la misma búsqueda de Pinterest.
- El sonido no está en el repo (es público y el audio es de terceros): una instalación nueva tiene que poner el suyo en
  `data/sonidos/`.
- Cada post guarda su formato, así que después se pueden comparar las métricas de carruseles y videos y mover la mezcla
  sola.
