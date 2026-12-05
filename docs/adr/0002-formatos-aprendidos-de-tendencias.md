# Los formatos se aprenden de videos que pegan en TikTok y los dibuja una plantilla que escribe Claude

Fecha: 2026-12-03 · Estado: aceptada

## Contexto

El gusano armaba dos cosas: carruseles y el video de frases, en la proporción de la **mezcla**. Queremos más
dinamismo: que mire qué está pegando en el nicho (temas, apps parecidas a la nuestra, cuentas que andan bien) y arme
posts parecidos, sin que nadie tenga que diseñar cada formato a mano.

## Decisión

- Un **formato** es la receta de un post. Hay dos de fábrica (`carrusel` y `frases`, hechos en código) y los
  **aprendidos**. Cada uno está en rotación o apagado; el gusano los usa por turnos (uno nuevo primero, después el que
  hace más que no sale). La mezcla desaparece: lo que controla qué sale es qué formatos están prendidos.
- Un formato aprendido es un JSON Schema de su contenido más una **plantilla HTML** que lo dibuja. La plantilla tiene un
  contrato chico (`window.DATA` → `seek(t)` o `show(i)`, determinista) y se renderiza igual que los videos de frases:
  Playwright cuadro por cuadro y ffmpeg con el sonido. Así Claude puede inventar cualquier estilo sin que sumemos un
  tipo de escena por cada uno, y el resto (cola, publicación, rehacer) no cambia.
- Buscar: Claude in Chrome lee la búsqueda de TikTok (no hay API) y yt-dlp lee los números reales (la búsqueda
  muestra los me gusta, no las vistas), baja el video, y ffmpeg saca 10 cuadros y el audio. Claude (opus) mira los
  cuadros y diseña, o dice que no se puede (una persona hablando a cámara, metraje filmado).
- Antes de entrar en la rotación, el formato se prueba con su contenido de ejemplo: si la plantilla falla, Claude la
  corrige una vez; después mira el resultado al lado del original y la corrige si se ve mal. Si nada anda, no se guarda.
- La caza corre en la pasada, después de crear y revisar tableros (publicar y mantener el colchón van primero), cada
  `trends.every_days` días, y no caza si ya hay 3 formatos aprendidos sin usar. Un formato aprendido se retira solo
  después de `trends.max_uses` posts: las tendencias se gastan.
- La música: un video aprendido puede usar el audio del original (medido con `sonido.py`), igual que en el ADR 0001.
  Un carrusel aprendido se publica con el sonido del original elegido por nombre en TikTok Studio, si tiene nombre.

## Consecuencias

- Una plantilla es código que escribió Claude y corre en un Chromium sin interfaz en tu compu, solo para sacar
  capturas. No toca archivos ni tu Chrome.
- Copiar el audio puede hacer que TikTok silencie un video. Se apaga con `trends.copy_sound`.
- No usamos todavía Gemini para generar imágenes ni capturas de la app de LifePrime: un formato solo pide fotos de
  Pinterest. Es el próximo paso si los formatos aprendidos las piden.
- Aprender un formato gasta bastante uso de Claude (opus mira imágenes y escribe la plantilla dos o tres veces).
  Por eso la caza es cada pocos días y aprende uno por vez.
- Cada post guarda su formato: después se pueden comparar las métricas por formato y retirar o mantener según cómo
  les va (hoy se retiran por cantidad de usos).
