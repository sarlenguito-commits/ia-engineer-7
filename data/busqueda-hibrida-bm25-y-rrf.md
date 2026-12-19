# Apuntes: búsqueda híbrida, BM25 y RRF

## Dos formas de buscar
La búsqueda semántica con embeddings entiende el significado: encuentra un documento sobre restricción de ancho de banda cuando el usuario pregunta por limitar el tráfico de red, aunque no compartan ninguna palabra. Pero tiene un punto débil: con nombres propios, códigos de error, identificadores y términos técnicos muy específicos el vector puede quedar cerca de textos que hablan de algo parecido pero distinto. La búsqueda léxica hace lo contrario: solo encuentra los documentos que contienen realmente las palabras de la consulta.

## Qué es BM25
BM25 es el algoritmo de búsqueda léxica más usado. Puntúa cada documento según la frecuencia con que aparecen en él los términos de la consulta y según la rareza de esos términos en todo el corpus. Una palabra que aparece en casi todos los documentos aporta poco, y una palabra rara que aparece en uno solo aporta mucho. Además normaliza por la longitud del documento, para que un texto largo no gane solo por tener más palabras. Es excelente para encontrar exactamente un nombre propio, un código de error o una función como with_retry, y no necesita embeddings ni una base de datos vectorial.

## Por qué combinar ambas
Los embeddings capturan el significado y la intención, y manejan sinónimos y variaciones del lenguaje que BM25 ignora. BM25 asegura que un término exacto no se pierda. La búsqueda híbrida combina ambas señales para capturar lo mejor de los dos mundos, y es la configuración habitual en los motores de búsqueda modernos y en los sistemas RAG de producción.

## El problema de sumar puntuaciones
El error conceptual más común al implementar una búsqueda híbrida a mano es sumar directamente los scores de BM25 y de la similitud vectorial. No funciona porque las escalas son heterogéneas: un score de 20 en BM25 no equivale a una similitud coseno de 0,8, y BM25 no tiene un máximo fijo. Para combinar hay que normalizar los scores o, mejor, usar un algoritmo de fusión que no dependa de ellos.

## Reciprocal Rank Fusion
El Reciprocal Rank Fusion, abreviado RRF, combina rankings de distintas fuentes usando las posiciones de los documentos y no sus puntuaciones. Cada documento recibe, por cada lista en que aparece, un aporte que es uno dividido por una constante más su posición. Los aportes se suman, y los documentos se ordenan por esa suma. Un documento que aparece bien posicionado en las dos listas queda arriba, y uno que aparece solo en una lista conserva una puntuación razonable. Es robusto porque no necesita normalizar puntuaciones de sistemas con escalas totalmente distintas, y por eso es la estrategia preferida para fusionar resultados.

## Implementación en LangChain
En LangChain la búsqueda léxica se implementa con BM25Retriever, que se construye a partir de una lista de documentos y mantiene el índice en memoria usando la librería rank_bm25. El recuperador vectorial se obtiene del almacén de vectores, por ejemplo con el método as_retriever de PineconeVectorStore. Para combinarlos se usa EnsembleRetriever, que recibe la lista de recuperadores y una lista de pesos, y fusiona sus resultados con RRF ponderado. Con pesos iguales ambos recuperadores cuentan lo mismo, y se pueden ajustar para dar más peso al léxico o al semántico según el tipo de preguntas.

## Detalles prácticos del híbrido
- BM25Retriever necesita los textos en memoria, por lo que el sistema debe tener acceso a los fragmentos además de a Pinecone.
- Los dos recuperadores deben producir documentos con el mismo identificador, para que RRF reconozca cuándo un mismo fragmento aparece en las dos listas y sume sus aportes.
- El parámetro k de cada recuperador controla cuántos candidatos aporta cada lado antes de la fusión.
- La tokenización de BM25 por defecto separa por espacios y no elimina tildes ni signos, lo que puede afectar a los términos con acentos.

## Re-ranking con cross-encoders
Después de la recuperación inicial, un pipeline de alta precisión puede sumar una segunda etapa de re-ranking. Un cross-encoder procesa el par formado por la consulta y el documento de manera conjunta desde el inicio, y por eso entiende interacciones profundas entre las palabras. Es muy preciso, pero demasiado lento para buscar entre millones de documentos, por lo que se reserva para reordenar un grupo pequeño de candidatos, por ejemplo los diez primeros que devolvió la etapa anterior. Permite mayor exactitud sin sacrificar la latencia total.

## Cuándo gana cada uno
Las preguntas con identificadores, nombres de funciones o términos raros suelen resolverse mejor con BM25. Las preguntas formuladas con otras palabras que las del documento, o con la intención más que con los términos, se resuelven mejor con embeddings. Por eso conviene evaluar los tres modos, solo vectorial, solo BM25 e híbrido, sobre el mismo conjunto de preguntas, y verificar con métricas que el híbrido realmente mejora el recall sin empeorar la precisión.

## Síntesis
La búsqueda híbrida combina la precisión léxica de BM25 con el entendimiento semántico de los embeddings. No se suman los scores directamente: se fusionan los rankings con RRF, que es lo que hace EnsembleRetriever. Un re-ranking con cross-encoder puede refinar el resultado final.
