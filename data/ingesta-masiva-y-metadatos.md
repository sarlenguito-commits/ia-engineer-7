# Apuntes: ingesta masiva y metadatos avanzados

## No basta con subir archivos
En un sistema RAG de producción, la precisión depende de cómo se estructuran los datos en el momento de la ingesta. Cuando se pasa de 100 documentos a un millón, el procesamiento por lotes y el filtrado por metadatos dejan de ser un extra y se vuelven requisitos de arquitectura. Una ingesta bien diseñada carga, limpia, fragmenta, calcula los embeddings, adjunta los metadatos y sube todo a la base vectorial de forma repetible.

## Batch upsert
Subir los vectores de a uno es ineficiente por el costo de red y por los límites de la API de Pinecone. La estrategia correcta es el batch upsert, que agrupa muchos vectores en cada llamada. Un lote reduce la latencia de red y aprovecha el paralelismo interno de la base vectorial. El tamaño habitual de un lote está entre 100 y 200 vectores, que es el punto dulce entre velocidad y estabilidad: lotes muy chicos pierden el beneficio y lotes muy grandes pueden chocar con el tamaño máximo de la petición.

## Qué lleva cada registro
Cada registro que se sube a Pinecone tiene tres partes: un id, el vector de valores y un diccionario de metadatos. El id debe ser determinista, por ejemplo un identificador armado con el nombre del archivo y el número de fragmento, o un hash del contenido. Con ids deterministas, volver a ejecutar la ingesta actualiza los registros existentes en lugar de duplicarlos, porque el upsert reemplaza el registro cuando el id ya existe. Con ids aleatorios cada ejecución crea duplicados y no hay forma de actualizar un fragmento puntual.

## El texto dentro de los metadatos
Pinecone no guarda el texto original: guarda vectores. Para evitar consultas adicionales a una base de datos relacional, el patrón es guardar el texto del fragmento dentro de los metadatos, en un campo como text, junto con la fuente, la página y la categoría. Así, cuando la búsqueda devuelve los vecinos más cercanos, cada resultado ya trae el contenido que hay que pasarle al modelo de lenguaje y la información para citar la fuente. Hay un límite de tamaño por registro de metadatos, por lo que los fragmentos no deben ser enormes.

## Metadatos como índice selectivo
Si se busca la factura de Amazon en millones de documentos, la búsqueda semántica pura puede devolver facturas de Azure o recibos de otra empresa, porque son semánticamente parecidos. Los metadatos permiten aplicar un filtro rígido, llamado hard filter, antes o durante la búsqueda. En Pinecone los filtros se escriben con operadores parecidos a los de las consultas SQL, como el operador de igualdad y el de pertenencia a una lista. Un filtro típico limita la búsqueda a una categoría, por ejemplo category igual a legal, y a ciertos estados, por ejemplo status dentro de reviewed y final.

## Casos de uso de los filtros
- Multi-tenancy: filtrar por user_id o por org_id para asegurar que un usuario nunca vea datos de otro.
- Temporalidad: filtrar por un año mayor que 2023 para evitar información obsoleta.
- Categorización: limitar el contexto a un departamento, por ejemplo legal.
- Fuente: restringir la búsqueda a un solo documento cuando el usuario lo pide.
Aplicar el filtro reduce el espacio de búsqueda, mejora la latencia y elimina el ruido de las categorías irrelevantes.

## Schema drift
Un error común es no estandarizar los metadatos. Si un proceso guarda la fecha como ingest_date y otro como date_created, los filtros fallan sin avisar, porque el filtro por un campo ignora a los registros que tienen otro nombre. Por eso un arquitecto define una interfaz de metadatos estricta, por ejemplo con un modelo de Pydantic configurado con extra igual a forbid, que rechace campos inesperados y que valide los tipos antes de subir nada.

## Ingesta idempotente y detección de cambios
Una ingesta repetible no debería volver a procesar todo cada vez. Una técnica es guardar en los metadatos un hash del contenido de cada fragmento. En la siguiente ejecución se compara el hash nuevo con el guardado y solo se vuelve a calcular el embedding y a subir lo que cambió. Los fragmentos de documentos eliminados se borran con delete usando sus ids. Así el costo de actualizar el índice es proporcional a lo que cambió y no al tamaño total del corpus.

## Costos y control de la ingesta
Calcular embeddings de millones de fragmentos tiene un costo de tiempo y, con modelos de pago, de dinero. Por eso conviene medir cuánto tarda cada etapa, registrar en los logs la cantidad de fragmentos y de lotes subidos, y manejar los errores por lote: si falla un lote, se reintenta ese lote y no toda la ingesta. Los embeddings locales eliminan el costo por llamada, pero siguen necesitando tiempo de cómputo, por lo que se calculan por lotes y se reutilizan.

## Errores comunes
- Subir un vector por vez en lugar de usar lotes.
- Usar ids aleatorios y generar duplicados en cada ejecución.
- No guardar el texto en los metadatos y tener que consultar otra base.
- Metadatos sin esquema fijo, con nombres distintos para el mismo concepto.
- No esperar la consistencia eventual antes de consultar.

## Síntesis
La ingesta masiva se apoya en lotes de entre 100 y 200 vectores, ids deterministas, el texto original dentro de los metadatos y una interfaz de metadatos estricta. Los filtros por metadatos permiten búsquedas seguras y precisas, y un hash por fragmento hace que actualizar el índice sea barato.
