# Apuntes: métricas de recuperación

## Por qué medir la recuperación
En un sistema RAG la calidad de la respuesta depende totalmente de la relevancia de los documentos recuperados. Conectar una base vectorial no alcanza: hay que medir si se está entregando contexto útil o ruido al modelo de lenguaje. Sin métricas, cualquier cambio de chunking, de modelo de embeddings o de pesos del recuperador es una opinión. Con métricas se puede comparar dos configuraciones con números sobre las mismas preguntas.

## Precisión y recall
La precisión mide cuánto de lo que recuperó el sistema es realmente relevante: evita los resultados irrelevantes. El recall mide qué proporción de todos los documentos relevantes que existen fue encontrada: evita dejar información útil afuera. Ambas son críticas en un sistema RAG. Un recall bajo provoca alucinaciones por falta de contexto, porque el modelo no recibe el dato que necesita. Una precisión baja introduce ruido que confunde al modelo y desperdicia tokens.

## Precision@k
Precision@k es la fracción de los k primeros resultados recuperados que son relevantes. Si se recuperan cinco fragmentos y dos provienen del documento correcto, la Precision@5 es 0,4. Es una métrica de limpieza del resultado. Conviene definir con claridad qué significa relevante: puede ser que el fragmento provenga del documento esperado o que contenga la respuesta. Si el documento esperado solo tiene tres fragmentos, la Precision@5 nunca puede superar 0,6 al nivel de fragmentos, por lo que hay que interpretar el valor con ese techo en mente.

## Recall@k
Recall@k mide si al menos un documento relevante está incluido entre los primeros k resultados recuperados. Con una sola respuesta esperada por pregunta, el Recall@5 de cada pregunta es 1 si el documento esperado aparece entre los cinco recuperados y 0 si no, y el promedio sobre todas las preguntas es el Recall@5 del sistema. Es la métrica reina para saber si el sistema es capaz de entregar de manera consistente el contexto necesario al modelo de lenguaje.

## F1-Score
El F1-Score es la media armónica entre precisión y recall. Resume el rendimiento en un único número y es especialmente útil cuando no se puede permitir ni demasiada relevancia baja ni demasiada omisión de datos. Como es una media armónica, un valor muy bajo en cualquiera de las dos métricas arrastra el resultado hacia abajo, a diferencia de un promedio simple.

La fórmula es F1 = 2 × precisión × recall / (precisión + recall). Con precisión 0,50 y recall 0,50 el F1 vale 0,50, y si cualquiera de las dos es 0 el F1 vale 0.

## El golden set
Para calcular las métricas hace falta un conjunto de referencia, llamado golden set. Es una lista pequeña de preguntas de prueba, cada una con el identificador del documento fuente que debería aparecer, conocido de antemano. Se suele guardar en un archivo JSON con pares como pregunta y documento_id_esperado. Un golden set útil tiene preguntas variadas: algunas formuladas con las mismas palabras del documento, otras con paráfrasis, y otras que dependen de un término técnico exacto. Cinco preguntas es el mínimo para una demostración y más preguntas dan resultados más estables.

## Tamaño del corpus y significado de las métricas
Las métricas solo dicen algo si el corpus es bastante más grande que k. Si el corpus tiene diez fragmentos y se recuperan cinco, el sistema recupera la mitad de todo y el recall será alto sin importar la calidad de la búsqueda. Con decenas o cientos de fragmentos, las diferencias entre un recuperador y otro se vuelven visibles. Por eso se evalúa sobre un dataset de varios documentos con temas bien distintos entre sí.

## Cómo reportar los resultados
El reporte debe imprimirse en la consola y resumirse en el README. Conviene mostrar una tabla con una fila por modo de recuperación, solo vectorial, solo BM25 e híbrido, y las columnas de Recall@5 y Precision@5, y listar las preguntas en las que falló cada modo. Reportar también las preguntas que fallaron enseña más que el promedio: indica si el problema es el chunking, la terminología o el modelo de embeddings. Si el modo híbrido no mejora, es un resultado válido que hay que documentar con honestidad.

## Errores comunes
- Evaluar con un corpus tan chico que cualquier recuperador acierta.
- Definir relevante de forma ambigua y comparar valores que no se pueden comparar.
- Armar el golden set después de ver los resultados, ajustando las preguntas para que salgan bien.
- Mirar solo el promedio y no las preguntas puntuales que fallan.
- Cambiar varias cosas a la vez y no saber cuál produjo la mejora.

## Síntesis
La precisión y el recall miden dos fallas distintas, ruido y omisión. Recall@k indica si el contexto necesario llega al modelo, Precision@k indica cuánta basura lo acompaña y el F1-Score resume ambos. Un golden set honesto, con un corpus más grande que k, permite comparar solo vectorial, solo BM25 e híbrido con números.
