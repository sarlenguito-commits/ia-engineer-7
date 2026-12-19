# Apuntes: Chunking y limpieza de documentos

## Por qué hay que fragmentar
En una arquitectura RAG, la calidad de la respuesta del modelo de lenguaje no depende solo del modelo, sino sobre todo de la calidad de los datos que se recuperan. Por eso el chunking es crítico. Los modelos de lenguaje y, todavía más, los modelos de embeddings tienen límites de ventana de contexto. Si se intenta convertir un PDF de 50 páginas en un solo vector, se pierden todos los matices y detalles. El resultado es un promedio semántico tan diluido que no sirve para encontrar respuestas específicas.

El objetivo del chunking es crear unidades de información atómicas y semánticamente coherentes: cada fragmento debería poder entenderse por sí mismo y responder una pregunta concreta.

## El proceso de limpieza
Antes de dividir hay que limpiar. Los documentos reales, como PDFs o páginas HTML, suelen traer ruido de distintos tipos:
- Encabezados y pies de página que se repiten en cada hoja.
- Saltos de línea dobles o triples.
- Caracteres especiales que quedan de una mala extracción de tablas.
- Rutas de archivos o metadatos basura.

Esto importa porque, si un chunk contiene un pie de página en medio de una frase importante, el modelo de embeddings captura ese ruido y la similitud semántica se ve afectada. La regla práctica es que basura entra, basura sale: un fragmento mal preprocesado reduce la precisión de toda la búsqueda vectorial.

## Estrategias de chunking
La primera estrategia es el tamaño fijo, o fixed-size. Divide el texto cada cierta cantidad de caracteres o de tokens. Es el método más simple y también el más peligroso, porque puede cortar una oración o un concepto por la mitad.

La segunda es Recursive Character Splitting, considerada el estándar de la industria y el enfoque preferido en LangChain. En la práctica se usa la clase RecursiveCharacterTextSplitter. Intenta dividir el texto usando una jerarquía de separadores, en este orden:
1. Párrafos, con doble salto de línea.
2. Saltos de línea simples.
3. Espacios.
4. Caracteres individuales, como último recurso.

Con esa jerarquía se garantiza que, en la medida de lo posible, los párrafos y las oraciones se mantengan unidos. Solo si un párrafo no entra en el tamaño pedido se baja al siguiente separador, y así sucesivamente.

## El solapamiento, u overlap
Al dividir, se permite que el final del primer chunk sea el comienzo del segundo. A ese mecanismo se lo llama overlap. La motivación es simple: puede pasar que un concepto clave se explique en una frase que queda justo en el límite entre dos fragmentos. El solapamiento asegura que el contexto se preserve en ambos, y facilita la recuperación sin importar por dónde se cortó el texto.

Los parámetros que se configuran son chunk_size, el tamaño máximo de cada fragmento, y chunk_overlap, la cantidad que se repite entre fragmentos vecinos. Un valor de overlap razonable es una fracción pequeña del tamaño del chunk. En los trabajos del curso se pide como mínimo 500 tokens por fragmento con 50 de solapamiento.

## Caracteres contra tokens
Un error muy común es medir el tamaño en caracteres. Los modelos cobran y limitan por tokens, no por caracteres, y la relación entre ambos cambia según el idioma y el contenido. Por eso conviene validar los chunks con un tokenizador real, por ejemplo tiktoken en el ecosistema de OpenAI, o el tokenizador propio del modelo de embeddings cuando se usa un modelo local.

Si el fragmento supera el límite del modelo de embeddings, el modelo lo trunca y la parte final del texto no influye en el vector. Medir con el tokenizador correcto evita ese truncamiento silencioso y permite estimar cuántos fragmentos va a generar cada documento.

## Errores comunes
1. Chunks demasiado pequeños. Generan ruido y pierden el contexto global. El modelo de lenguaje tiene dificultades para entender de qué trata un fragmento que quedó sin contexto, y la búsqueda devuelve piezas sueltas que no alcanzan para responder.
2. Chunks demasiado grandes. Diluyen la precisión del embedding, porque un solo vector tiene que representar demasiados temas distintos y se parece un poco a todos. Un rango de entre 500 y 800 tokens suele ser un punto medio razonable.
3. Ignorar los límites de tokens. Medir solo en caracteres y no validar con un tokenizador real.
4. No limpiar el texto antes de dividirlo, de modo que el ruido termina dentro de los vectores.

## Síntesis
Un buen chunking es un equilibrio entre tres cosas, y no existe un tamaño ideal para todos los casos:
1. Granularidad: fragmentos pequeños para ganar precisión.
2. Contexto: fragmentos lo bastante grandes, o con overlap, para ser comprensibles por sí solos.
3. Limpieza: datos normalizados para que los embeddings sean precisos.

Después de elegir los valores conviene revisar a mano algunos fragmentos reales y comprobar que se lean completos. Una buena práctica es dejar los parámetros de fragmentación en la configuración y no en el código, para poder ajustarlos al cambiar de modelo de embeddings o de tipo de documento. También conviene registrar cuántos fragmentos produjo cada archivo, porque ese dato permite detectar de inmediato un documento que se cargó mal o que quedó vacío después de la limpieza.

Cuando los documentos tienen estructura, como títulos y secciones en Markdown, el RecursiveCharacterTextSplitter aprovecha los saltos de línea dobles entre secciones para cortar en lugares naturales. Eso hace que cada fragmento conserve una idea completa y que el texto recuperado se pueda mostrar como cita sin que quede cortado a la mitad de una frase.
