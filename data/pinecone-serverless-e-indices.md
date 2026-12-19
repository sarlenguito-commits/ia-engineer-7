# Apuntes: Pinecone Serverless e índices

## Por qué pasar de ChromaDB local a Pinecone
ChromaDB en modo local persistente es ideal para prototipar y para aplicaciones privadas, pero cuando un sistema de IA pasa a producción aparecen problemas de escalabilidad, de persistencia distribuida y de alta disponibilidad. Pinecone es una base de datos vectorial nativa de la nube, pensada para manejar millones de vectores con latencias de milisegundos. En lugar de guardar los datos en una carpeta de la máquina, los datos viven en la infraestructura administrada de Pinecone y sobreviven aunque el contenedor o el servidor local desaparezca.

## Arquitectura Serverless
En el modelo Serverless no hay que gestionar nodos ni memoria. Se paga por lo que se usa y el almacenamiento se escala automáticamente. Además, Pinecone separa la computación del almacenamiento, de modo que las búsquedas siguen siendo rápidas sin importar cuántos datos haya guardados. Para un desarrollador esto significa que crear un índice es una llamada al SDK de Python y no un trabajo de infraestructura.

## Los tres objetos fundamentales
Antes de programar conviene entender los objetos que maneja Pinecone:
- Index (índice): es el contenedor principal. Define la dimensión de los vectores, que debe coincidir con la del modelo de embeddings, y la métrica de similitud, que puede ser coseno, producto punto o euclídea.
- Namespace (nombre de espacio): permite dividir un solo índice en varias particiones lógicas. Sirve para multi-tenancy, es decir, separar los datos de distintos clientes, y también para separar entornos como dev, staging y prod dentro del mismo índice.
- Metadatos: información en formato JSON adjunta a cada vector, que permite filtrar durante la búsqueda y recuperar datos junto con el resultado.

## La dimensión del índice
La dimensión es la decisión más importante al crear el índice, porque no se puede cambiar después: hay que crear otro índice. Si el modelo de embeddings produce vectores de 768 dimensiones, el índice se crea con dimension igual a 768. Si se usa text-embedding-3-small de OpenAI, que devuelve 1536 flotantes, el índice se crea con 1536. Intentar insertar un vector de 1536 dimensiones en un índice configurado para 768 lanza un error inmediato. Un error más silencioso es consultar con un modelo distinto del que se usó para indexar aunque las dimensiones coincidan: los resultados son ruido, porque cada modelo vive en su propio espacio vectorial.

## La métrica de similitud
La métrica también se fija al crear el índice. La regla práctica es elegir la que usó el modelo durante su entrenamiento. Para casi todos los modelos de OpenAI y de HuggingFace se usa coseno. Elegir similitud euclídea cuando el modelo fue entrenado para optimizar el coseno es un error de configuración frecuente, y degrada la calidad de la recuperación sin dar ningún aviso.

## Crear el índice desde Python
El SDK de Python permite automatizar la infraestructura. El patrón recomendado es un script de inicialización que primero verifica si el índice existe y lo crea solo si es necesario. Así se puede ejecutar muchas veces sin efectos secundarios, que es lo que se llama idempotencia. Para el modo Serverless se indica la nube y la región mediante una especificación serverless. Después de crear el índice puede pasar un tiempo hasta que queda listo, por lo que el script debe esperar a que el estado sea ready antes de empezar a subir vectores.

## Namespaces en la práctica
Ignorar los namespaces es uno de los errores de arquitectura más comunes. Mezclar datos de prueba con datos de producción, o datos de diferentes usuarios, en el mismo espacio lógico compromete la seguridad y la claridad de los resultados, y vuelve la búsqueda ruidosa y lenta. Una buena práctica es usar un namespace por entorno o por cliente, y pasar siempre el namespace explícito tanto al subir con upsert como al consultar con query. Un namespace vacío o equivocado en la consulta devuelve cero resultados aunque los datos existan.

## Consistencia eventual
Pinecone es un servicio distribuido. Después de un upsert, los vectores nuevos pueden tardar unos segundos en aparecer en las consultas. Por eso un script que sube datos y consulta inmediatamente puede encontrar el índice vacío. La solución es consultar las estadísticas del índice con describe_index_stats hasta que el conteo de vectores coincida con lo subido, o esperar unos segundos antes de la primera consulta.

## Claves y configuración
Las credenciales de Pinecone, igual que las de cualquier proveedor, nunca van en el código. Se leen de variables de entorno, normalmente desde un archivo .env que está en el .gitignore, y se documentan en un .env.example con valores de ejemplo. Además de la clave PINECONE_API_KEY, conviene que el nombre del índice sea configurable, por ejemplo con una variable INDEX_NAME, para poder apuntar a distintos índices sin tocar el código.

## Errores comunes de arquitectura
- Mismatch de dimensiones: el vector tiene una cantidad de dimensiones distinta de la del índice.
- Ignorar los namespaces: datos mezclados entre entornos o clientes.
- Métrica equivocada: usar euclídea con un modelo entrenado para coseno.
- Consultar sin esperar la consistencia eventual: el índice parece vacío justo después de subir.
- Crear el índice sin verificar si ya existe: el script falla en la segunda ejecución.

## Síntesis
Pinecone Serverless permite pasar de un prototipo local a una base vectorial persistente y escalable sin administrar servidores. El índice fija la dimensión y la métrica, el namespace segmenta los datos y los metadatos habilitan el filtrado. Un buen script de inicialización es idempotente, espera a que el índice esté listo y lee su configuración del entorno.
