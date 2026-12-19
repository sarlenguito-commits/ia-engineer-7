# Apuntes: Embeddings y similitud

## Qué es un embedding
Un embedding es una representación numérica densa de un objeto en un espacio vectorial de alta dimensionalidad. Lo más común es que el objeto sea un texto, pero también puede ser una imagen o un audio. En términos sencillos, es una lista de números, un vector, que captura el significado de un fragmento de texto.

La motivación aparece cuando se compara con la búsqueda por palabras clave. Si alguien busca exactamente "limitar tráfico" pero el documento habla de "restricción de ancho de banda" o de rate-limiting, un buscador tradicional probablemente no lo encuentre. Ese es el problema de la rigidez terminológica. Con embeddings, el texto se convierte en geometría y se puede medir qué tan cerca están dos ideas aunque no compartan ninguna palabra.

## Del one-hot al vector denso
Antes de los embeddings modernos se usaba One-Hot Encoding: cada palabra era una posición dentro de un vector gigante lleno de ceros. Con un vocabulario de 50.000 palabras, la palabra "perro" era un vector de 50.000 elementos con un solo 1. El problema es que la distancia matemática entre "perro" y "canino" era la misma que entre "perro" y "microprocesador". No existía ninguna noción de significado.

Los embeddings son vectores densos. En los modelos modernos de OpenAI suelen tener entre 1536 y 3072 dimensiones, y cada dimensión representa una característica abstracta que el modelo aprendió durante su entrenamiento. Una analogía útil es un mapa en dos dimensiones, donde la distancia entre dos ciudades refleja su cercanía geográfica. Un embedding hace lo mismo en miles de dimensiones y ubica "Rey" cerca de "Hombre" y "Reina" cerca de "Mujer".

## La geometría de la similitud
Para decidir qué tan parecidos son dos vectores existen tres medidas principales.

- Similitud coseno: mide el coseno del ángulo entre dos vectores. Captura la dirección, no la magnitud, así que no importa si un texto es más largo que otro; importa que apunten hacia el mismo concepto. Va de menos 1 a 1, y en embeddings de texto suele moverse entre 0 y 1, donde 1 es identidad total. Es el estándar en RAG porque ignora la longitud del texto.
- Distancia euclídea, también llamada L2: mide la distancia en línea recta entre dos puntos. Su problema es que es muy sensible a la magnitud. Si un vector representa un párrafo y otro una oración, la distancia puede ser grande aunque traten del mismo tema. Ese problema se reduce mucho cuando los vectores fueron normalizados previamente, y es en ese caso cuando se la usa de forma común.
- Producto punto, o dot product: multiplica las magnitudes y el coseno del ángulo. Es muy común en sistemas de recomendación, donde la intensidad o importancia de un vector, es decir su magnitud, es relevante.

Hay una regla de oro de ingeniería: la mayoría de las bases de datos vectoriales permiten elegir la métrica. Si se trabaja con modelos de OpenAI o de HuggingFace, la similitud coseno es casi siempre la elección correcta cuando los vectores no se normalizaron.

## De los modelos estáticos a los contextuales
No todos los embeddings son iguales. La evolución tecnológica cambió la forma de extraer el significado.

Los modelos estáticos, como Word2Vec y GloVe, asignaban un único vector a cada palabra. La palabra "banco" para sentarse y "banco" como entidad financiera tenían el mismo embedding, por lo que el sistema era ciego al contexto.

Los modelos contextuales, como BERT, Ada o Voyage, generan vectores distintos para la misma palabra según las palabras que la rodean. El modelo entiende que en "me senté en el banco" la palabra se refiere a mobiliario urbano.

Como desarrollador, normalmente se interactúa con estos modelos a través de APIs. El modelo text-embedding-3-small de OpenAI recibe un string y devuelve una lista de 1536 números de punto flotante. En un ejemplo conceptual, el texto "El sistema de archivos está lleno" y el texto "No queda espacio en el disco duro" deberían dar una similitud coseno cercana a 0,85, mientras que contra "Me gusta comer manzanas" la similitud sería cercana a 0,15.

## Aplicaciones en el mundo real
- Búsqueda semántica: empresas como Notion o GitHub usan embeddings en sus buscadores. Si un usuario busca "problemas de pagos", el sistema puede recuperar documentos que mencionen "error en la pasarela de Stripe" o "transacción declinada", aunque no compartan ninguna palabra clave.
- Deduplicación diferida: en sistemas de soporte técnico, como Zendesk, se agrupan tickets que preguntan lo mismo, por ejemplo "cómo cambio mi clave" y "procedimiento para resetear password", comparando sus embeddings. Así se evita que los agentes respondan lo mismo varias veces.
- Clasificación zero-shot: permite clasificar texto sin entrenar un modelo. Si existen categorías como URGENTE, SOLICITUD y SPAM, se calcula el embedding de cada etiqueta y el del correo entrante. El correo pertenece a la categoría cuyo embedding esté más cerca.
- Memoria a largo plazo: la capacidad de buscar por cercanía de significado es la base de la memoria de cualquier sistema de IA moderno. En la arquitectura RAG, los embeddings son el motor que busca la información relevante.

## Errores comunes y mejores prácticas
Estas son las trampas más frecuentes.

1. Tratar los embeddings como comprensión total. Los modelos de embeddings capturan correlaciones estadísticas, no lógica pura. Pueden confundir la negación: "Hay stock" y "No hay stock" pueden quedar cerca porque ambos tratan sobre disponibilidad.
2. Ignorar el límite de tokens. Cada modelo de embeddings tiene una ventana de contexto. Si se intenta embeber un PDF de 100 páginas de una vez, el modelo trunca el texto o pierde precisión. Para eso existe el chunking, que divide los documentos antes de vectorizarlos.
3. Mezclar modelos. Nunca se debe comparar un embedding generado con OpenAI con uno generado con un modelo local de HuggingFace. Viven en espacios vectoriales distintos, con dimensiones diferentes, y no hay relación matemática entre ellos.
4. No considerar el domain shift. Un modelo entrenado con textos generales de internet puede fallar al medir similitudes en lenguaje médico muy especializado o en código fuente muy técnico.

## Síntesis
Se pasó de ver el texto como una secuencia de caracteres a verlo como un punto en un espacio geométrico. Los embeddings son la traducción del lenguaje a coordenadas numéricas, y la similitud coseno es la herramienta para medir qué tan cerca están dos ideas. El paso siguiente en un sistema real es dividir los documentos en fragmentos adecuados, porque antes de buscar en miles de documentos hace falta trocearlos de forma inteligente para que no se pierda el sentido al traducirlos a geometría.
